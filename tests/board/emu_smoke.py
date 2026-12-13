# SPDX-License-Identifier: MIT
"""Runs install.bas, update.bas, uninstall.bas and their test builds from the NextZXOS
Browser in jNext, with no Pi, and checks the log each one saves.

  emu_smoke.py [--case NAME] [--jnext EXE] [--image IMG] [--system DIR]

Needs build\\ from scripts\\build-next.ps1 (all targets). Work files go to build\\emu\\;
<case>.png is the end screen of each case. A case with a screen key has its end screen
compared with that case's png; the others are read by eye. The card image is never
written: every jNext call keeps its writes in a journal file. The journal base.bin holds the NextZXOS system
folders from --system over the image and is made once.

The test builds (itest, utest, ntest) take each .p3 -a reply from test/r<k>.dat, a
character array this script writes; every .p3 line still runs and times out.

The spi-* cases run stest (xf=1: the REG 160 test passes, the SPI path is tried) from a
folder holding build\\JSEND and a 16-byte stand-in JSPI. jNext has no Pi SPI slave and no
receiver, so every JSEND that gets to its hello ends with code 49 and the run goes on by
.p3. The package is therefore always the file that fails, and the switch's count branch
for a ROM, Pico or Talkie file (v=c+1 or v=c) is never reached here; the text tests and
the board run cover it. spi-resend compares its end screen with full.png and fails when
that file is not there, so run the full case first. spi-no-package ends with the receiver
started and not stopped, so the end routine stops it (record spistop); the others do not.
Exit status 0 when every case passes, 2 when jNext, the image or the system tree is missing.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import localenv  # noqa: E402

localenv.load()
import probe_read  # noqa: E402

BUILD = ROOT / "build"
EMU = BUILD / "emu"
VERSION = re.search(r"^VERSION \?= (\S+)$", (ROOT / "pi" / "Makefile").read_text(), re.M).group(1)
FOLDER = "0J"            # sorts first in the root, so the Browser starts on it
PROGRAMS = ("install", "update", "uninstall", "itest", "utest", "ntest")
MENU_S = 30              # the NextZXOS menu is up
VER = "joshua 0.6 daemon 0.6 proto 2"
T5 = ["T Joshua 0.6 installed", "T was 0.5", "T ROMs: cts256a al2 012 currah",
      "T  longromname05 longromname06", "T  longromname07 longromname08 ..."]
R8 = ["R %d installed rom%d" % (n, n) for n in range(8)]
REP_FULL = ["OK 0.6"] + T5 + R8 + ["END"]
REP_FIRST = ["OK 0.6", "T Joshua 0.6 installed", "T ROMs: none", "R 0 stray row", "END"]
REP_FAIL = ["FAIL package is missing joshuad", "END"]
REP_UN = ["OK removed", "T Joshua is removed", "T Speech data, settings removed", "END"]
REP_ABSENT = ["FAIL Joshua is not installed", "END"]
REP_UNFAIL = ["FAIL uninstall failed, see log", "END"]


def rep(lines):
    """A poll reply holding a whole report, as .p3 -a stores it."""
    return "\r".join(lines) + "\r.\r"


COUNTS = [str(n) for n in range(1, 9)]
PKG = "joshua-pi-%s.zip" % VERSION
SPI_PATH = ["spi", "ok"]     # the path step's two replies: spidev there, receiver started
# name: program, roms (full or empty), pico files, key after start, canned replies, end time, checks
# spi: JSEND (unless nodot) and a stand-in JSPI in the folder; nopkg: no package zip;
# count: records that must appear that many times; screen: case whose end screen must match
CASES = {
    "nopi": dict(prog="install", roms="empty", replies=[], end=60,
                 has={"roms": "0", "ver": "", "err": "No answer from the Pi."}, hasnot=["speak"]),
    "nopi-un": dict(prog="uninstall", key="n", replies=[], end=60,
                    has={"err": "No answer from the Pi."}, hasnot=["speak"]),
    "first": dict(prog="itest", roms="empty", replies=["NONE", "ok", ".", rep(REP_FIRST)], end=150,
                  nocurrah=True, starts={"currah": "0 "},
                  has={"roms": "0", "rep": "OK 0.6", "speak": "installed"},
                  hasnot=["notsent", "err"], speak="new"),
    "full": dict(prog="itest", roms="full",
                 replies=[VER, "ok"] + COUNTS + [".", rep(REP_FULL)], end=650,
                 has={"roms": "8", "notsent": "2", "currah": "1 ", "rep": "OK 0.6", "speak": "installed"},
                 hasnot=["err", "romcopy", "cat", "pwderr", "js", "spistop"], speak="new"),
    "pico": dict(prog="itest", roms="empty", pico=True,
                 replies=[VER, "ok", "1", "2", ".", rep(REP_FIRST)], end=330,
                 has={"roms": "0", "pico": "2", "rep": "OK 0.6", "speak": "installed"},
                 hasnot=["err", "pcat", "pnotsent", "picocopy"], speak="new"),
    "count": dict(prog="itest", roms="full", replies=[VER, "ok", "1", "2", "7"], end=330,
                  has={"err": "ROM transfer failed."}, hasnot=["rep", "speak"]),
    "fail": dict(prog="itest", roms="full",
                 replies=[VER, "ok"] + COUNTS + [".", rep(REP_FAIL)], end=650,
                 has={"rep": "FAIL package is missing joshuad"}, hasnot=["speak", "err"]),
    "slow": dict(prog="itest", roms="full", replies=[VER, "ok"] + COUNTS + ["."] * 20, end=1080,
                 has={"err": "The Pi did not finish."}, hasnot=["rep", "speak"]),
    "refused": dict(prog="utest", roms="empty", replies=["NONE"], end=60,
                    has={"err": "Joshua is not installed."},
                    hasnot=["a2", "speak"]),
    "un-ok": dict(prog="ntest", key="y", replies=["ok", ".", rep(REP_UN)], end=160,
                  has={"purge": "1", "rep": "OK removed", "speak": "removed"},
                  hasnot=["err"], speak="gone", old_speak=True),
    "un-absent": dict(prog="ntest", key="n", replies=["ok", rep(REP_ABSENT)], end=160,
                      has={"purge": "0", "rep": "FAIL Joshua is not installed", "speak": "removed"},
                      hasnot=["err"], speak="gone", old_speak=True),
    "un-nospeak": dict(prog="ntest", key="n", replies=["ok", ".", rep(REP_UN)], end=160,
                       has={"rep": "OK removed"}, starts={"speak": "absent "},
                       hasnot=["err"], speak="gone"),
    "un-fail": dict(prog="ntest", key="n", replies=["ok", rep(REP_UNFAIL)], end=160,
                    has={"rep": "FAIL uninstall failed, see log", "speak": "kept"},
                    hasnot=["err"], speak="old", old_speak=True),
    "spi-resend": dict(prog="stest", roms="full", spi=True,
                       replies=[VER, "ok"] + SPI_PATH + ["ok"] + COUNTS + [".", rep(REP_FULL)], end=800,
                       has={"spi": "on", "a3": "spi", "a4": "ok", "js": PKG + " 49", "a5": "ok",
                            "roms": "8", "notsent": "2", "currah": "1 ", "rep": "OK 0.6",
                            "speak": "installed"},
                       count={"js": 1}, screen="full",
                       hasnot=["err", "jserr", "romcopy", "cat", "pwderr", "spistop"], speak="new"),
    "spi-no-package": dict(prog="stest", roms="empty", spi=True, nopkg=True,
                           replies=[VER, "ok"] + SPI_PATH, end=150,
                           has={"spi": "on", "js": PKG + " 32", "err": "Cannot copy the package:",
                                "spistop": "1"},
                           count={"js": 1, "spistop": 1}, hasnot=["a5", "jserr", "rep", "speak"]),
    "spi-no-dot": dict(prog="stest", roms="empty", spi=True, nodot=True,
                       replies=[VER, "ok", ".", rep(REP_FIRST)], end=160,
                       has={"spi": "files", "a3": ".", "rep": "OK 0.6", "speak": "installed"},
                       count={"spi": 1}, hasnot=["js", "err", "spistop"], speak="new"),
}
OLD_SPEAK = b"old SPEAK\n"


def chararray(text):
    """A +3DOS character-array file holding text, as SAVE ... DATA r$() writes it."""
    data = text.encode("latin-1")
    body = bytes([1]) + len(data).to_bytes(2, "little") + data
    head = bytearray(128)
    head[0:11] = b"PLUS3DOS\x1a\x01\x00"
    head[11:15] = (128 + len(body)).to_bytes(4, "little")
    head[15] = 2
    head[16:18] = len(body).to_bytes(2, "little")
    head[19] = 0xC0 | (ord("r") - 0x60)
    head[20:22] = (0x8000).to_bytes(2, "little")
    head[127] = sum(head[:127]) & 0xFF
    return bytes(head) + body


def png_pixels(path):
    """The header and decompressed image data of a PNG, None when the file is not there."""
    if not path.exists():
        return None
    data, i, head, idat = path.read_bytes(), 8, b"", b""
    while i + 8 <= len(data):
        n = int.from_bytes(data[i:i + 4], "big")
        kind, body = data[i + 4:i + 8], data[i + 8:i + 8 + n]
        if kind == b"IHDR":
            head = body
        elif kind == b"IDAT":
            idat += body
        i += 12 + n
    return head, zlib.decompress(idat)


class Emu:
    def __init__(self, jnext, image, system):
        self.jnext, self.image, self.system = jnext, image, system

    def run(self, journal, *args, cwd=None, check=True):
        r = subprocess.run(
            [str(self.jnext), "--sdcard", str(self.image), "--sdcard-writes", str(journal), *args],
            capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=cwd, timeout=900)
        if check and r.returncode:
            raise SystemExit("jnext failed: %s\n%s" % (" ".join(args), (r.stdout + r.stderr)[-2000:]))
        return r

    def add(self, journal, src, dest):
        self.run(journal, "--sdcard-file-add", str(src), "--sdcard-file-dest", dest,
                 "--sdcard-file-force")

    def boot(self, journal, keys, end, shot=None, shot_at=None):
        args = ["--headless", "--machine", "next"]
        for secs, key in keys:
            args += ["--delayed-keypress", str(secs), key]
        if shot:
            args += ["--delayed-screenshot", str(shot),
                     "--delayed-screenshot-time", str(shot_at or end - 2)]
        args += ["--delayed-automatic-exit", str(end)]
        self.run(journal, *args)

    def base(self):
        """The journal with the system folders, the video mode chosen and the welcome off."""
        path = EMU / "base.bin"
        if path.exists():
            return path
        tmp = EMU / "base.tmp"
        tmp.unlink(missing_ok=True)
        for d in ("machines", "nextzxos", "dot", "sys"):
            self.add(tmp, self.system / d, d)
        self.boot(tmp, [(4, "ENTER"), (8, "y")], 60)
        self.boot(tmp, [(30, "d"), (40, "ENTER")], 60)
        self.boot(tmp, [], 40, shot=EMU / "base.png")
        tmp.rename(path)
        return path

    def extract(self, journal, path, into):
        into.mkdir(parents=True, exist_ok=True)
        return self.run(journal, "--sdcard-file-extract", path, cwd=into, check=False).returncode == 0


def stage(case, c):
    """The release folder for one case, as the Browser will list it."""
    d = EMU / case / FOLDER
    if d.parent.exists():
        shutil.rmtree(d.parent)
    for sub in ("roms", "pico", "talkie", "currah", "test"):
        (d / sub).mkdir(parents=True)
    if c.get("pico"):
        (d / "pico" / "EN-GB_TA.BIN").write_bytes(b"\x07" * 40960)
        (d / "pico" / "EN-GB_~1.BIN").write_bytes(b"\x08" * 40960)
    shutil.copy(BUILD / "SPEAK", d / "SPEAK")
    for p in PROGRAMS + ((c["prog"],) if c["prog"] not in PROGRAMS else ()):
        shutil.copy(BUILD / (p + ".bas"), d / (p + ".bas"))
    if not c.get("nopkg"):
        (d / PKG).write_bytes(b"PK stand-in for the emulator run\n" * 32)
    if c.get("spi"):
        if not c.get("nodot"):
            shutil.copy(BUILD / "JSEND", d / "JSEND")
        (d / "JSPI").write_bytes(b"JSPI stand-in 16")
    if not c.get("nocurrah"):
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "currah_rom.py"), "pack",
                            str(BUILD / "currah"), str(d / "currah" / "CURRAH")],
                           stdin=subprocess.DEVNULL)
        if r.returncode:
            raise SystemExit("currah_rom.py pack failed")
    if c.get("roms") == "full":
        for n in range(1, 8):
            (d / "roms" / ("A%d.BIN" % n)).write_bytes(bytes([n]) * 2048)
        (d / "roms" / "Long name test.bin").write_bytes(b"\x08" * 2048)
        (d / "roms" / "BIG.BIN").write_bytes(bytes(16384))
        (d / "roms" / "ZZ.BIN").write_bytes(b"\x09" * 2048)
    for k, text in enumerate(c["replies"], 1):
        if not text.endswith("\r"):
            text += "\r"
        (d / "test" / ("r%d.dat" % k)).write_bytes(chararray(text))
    return d


def keys_for(folder, c):
    names = sorted((p.name for p in folder.iterdir()), key=str.lower)
    downs = 2 + names.index(c["prog"] + ".bas")       # past . and ..
    keys = [(MENU_S, "ENTER"), (MENU_S + 4, "ENTER")]
    t = MENU_S + 8
    for _ in range(downs):
        keys.append((t, "caps+6"))
        t += 1
    keys.append((t + 1, "ENTER"))
    if "key" in c:
        keys.append((t + 6, c["key"]))
    return keys, t + 1


def run_case(emu, name, c):
    folder = stage(name, c)
    journal = EMU / name / "card.bin"
    shutil.copy(emu.base(), journal)
    emu.add(journal, folder, FOLDER)
    if c.get("old_speak"):
        old = EMU / name / "SPEAK.old"
        old.write_bytes(OLD_SPEAK)
        emu.add(journal, old, "dot/SPEAK")
    keys, start = keys_for(folder, c)
    end = start + c["end"]
    keys.append((end, "ENTER"))
    emu.boot(journal, keys, end + 6, shot=EMU / (name + ".png"), shot_at=end - 2)

    out = EMU / name / "out"
    problems = []
    emu.extract(journal, FOLDER, out)
    logname = {"i": "install", "s": "install", "u": "update", "n": "uninstall"}[c["prog"][0]]
    if c["prog"] in ("install", "update", "uninstall"):
        logname = c["prog"]
    logfile = out / FOLDER / (logname + ".dat")
    if not logfile.exists():
        return ["no log file " + logname + ".dat"]
    recs = probe_read.record_list(logfile)
    got = {}
    for n, v in recs:
        got.setdefault(n, v.decode("latin-1"))
    if got.get("end") != "1":
        problems.append("no end=1 record")
    for n, want in c["has"].items():
        if got.get(n) != want:
            problems.append("%s: got %r, want %r" % (n, got.get(n), want))
    for n, want in c.get("starts", {}).items():
        if not got.get(n, "").startswith(want):
            problems.append("%s: got %r, want it to start %r" % (n, got.get(n), want))
    for n in c["hasnot"]:
        if n in got:
            problems.append("%s: unexpected record %r" % (n, got[n]))
    for n, want in c.get("count", {}).items():
        have = sum(1 for k, _ in recs if k == n)
        if have != want:
            problems.append("%s: %d records, want %d" % (n, have, want))
    if "screen" in c:
        ref = EMU / (c["screen"] + ".png")
        if not ref.exists():
            problems.append("no %s to compare the end screen with: run the %s case first"
                            % (ref.name, c["screen"]))
        elif png_pixels(EMU / (name + ".png")) != png_pixels(ref):
            problems.append("end screen differs from " + ref.name)
    if "speak" in c:
        sp = EMU / name / "sp"
        have = emu.extract(journal, "dot/SPEAK", sp)
        data = (sp / "SPEAK").read_bytes() if have and (sp / "SPEAK").exists() else None
        want = {"new": (BUILD / "SPEAK").read_bytes(), "old": OLD_SPEAK, "gone": None}[c["speak"]]
        if data != want:
            problems.append("dot/SPEAK on the card is not %s" % c["speak"])
    print("    %s: frames %s, end time %d s" % (name, got.get("frames"), c["end"]), flush=True)
    if problems:
        for n, v in recs:
            print("    %s = %s" % (n, probe_read.show(v)))
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", action="append")
    ap.add_argument("--jnext", default=os.environ.get("JNEXT", ""), help="default: JNEXT")
    ap.add_argument("--image", default=os.path.expanduser(r"~\.jnext\sdcard\cspect-next-1gb-fixed.img"))
    ap.add_argument("--system", default=os.environ.get("NEXTZXOS_DIR", ""), help="default: NEXTZXOS_DIR")
    a = ap.parse_args()
    missing = [p or "(%s not set)" % v for p, v in ((a.jnext, "JNEXT"), (a.image, "--image"),
                                                   (a.system, "NEXTZXOS_DIR")) if not p or not Path(p).exists()]
    names = a.case or list(CASES)
    need = ["SPEAK", "itest.bas", "currah/CURRAH"]
    if any(n.startswith("spi-") for n in names):
        need += ["stest.bas", "JSEND"]
    missing += [str(BUILD / n) for n in need if not (BUILD / n).exists()]
    if missing:
        print("missing: " + ", ".join(missing))
        return 2
    EMU.mkdir(parents=True, exist_ok=True)
    emu = Emu(Path(a.jnext), Path(a.image), Path(a.system))
    failed = 0
    for name in names:
        problems = run_case(emu, name, CASES[name])
        print("%s %s%s" % ("FAIL" if problems else "PASS", name,
                           ": " + "; ".join(problems) if problems else ""), flush=True)
        failed += bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
