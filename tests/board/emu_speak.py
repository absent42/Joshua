# SPDX-License-Identifier: MIT
"""Runs .speak -w hello in jNext, headless, with scripts/pcpi.py as the Pi, and checks
that the Pi's sound stem is not silent.

  emu_speak.py [--jnext EXE] [--image IMG] [--system DIR]

Needs build\\SPEAK, Docker running and the joshua-dev image (scripts\\pcpi-setup.ps1 run
once). Work files go to build\\emu\\speak\\: end.png is the end screen, stems\\pi.wav the
Pi's sound. The card image is never written (emu_smoke's journal is the base).
Exit status 0 on PASS, 1 on FAIL, 2 when something it needs is missing.
"""
import argparse
import os
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emu_smoke  # noqa: E402 - loads local.env

ROOT = emu_smoke.ROOT
BUILD = emu_smoke.BUILD
W = emu_smoke.EMU / "speak"
PCPI = emu_smoke.EMU / "pcpi"
# The marker file is saved only once .speak has returned without an error.
PROGRAM = '#autostart\n10 .speak -w hello\n20 SAVE "spoke" CODE 16384,1: PRINT "spoke": PAUSE 0\n'
RUN_S = 41               # the program starts (emu_smoke's Browser keys)
END_S = RUN_S + 30


def first_sound(path):
    """Seconds into the file of the first sample other than 0, or None."""
    with wave.open(str(path)) as w:
        data = w.readframes(w.getnframes())
    for i, v in enumerate(struct.unpack("<%dh" % (len(data) // 2), data)):
        if v:
            return i // 2 / 44100
    return None


def stand_in_pi():
    """Sets up scripts/pcpi.py as the Pi in build\\emu\\pcpi. Returns '' when ready, else why not."""
    missing = [] if shutil.which("pwsh") else ["pwsh"]
    try:
        if subprocess.run(["docker", "image", "inspect", "joshua-dev"], capture_output=True).returncode:
            missing.append("the joshua-dev image (run scripts\\pcpi-setup.ps1)")
    except OSError:
        missing.append("docker")
    if missing:
        return "missing: " + ", ".join(missing)
    r = subprocess.run(["pwsh", "-NoProfile", "-File", str(ROOT / "scripts" / "pcpi-setup.ps1"), "-Dir", str(PCPI),
                        "-SkipBuild"], capture_output=True, text=True)
    if r.returncode:
        return "pcpi-setup.ps1 failed:\n" + r.stdout + r.stderr
    # the box runs make at each start: build now so that start is quick in emulated time
    if subprocess.run(["docker", "run", "--rm", "-v", ROOT.as_posix() + ":/src", "-w", "/src", "joshua-dev",
                       "make", "-C", "pi", "host"], capture_output=True).returncode:
        return "make -C pi host failed in the joshua-dev container"
    return ""


# jNext arguments for the stand-in Pi set up by stand_in_pi()
PI_ARGS = ["--nextpi", "--nextpi-dir", str(PCPI), "--nextpi-qemu", str(PCPI / "pcpi.cmd")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jnext", default=os.environ.get("JNEXT", ""), help="default: JNEXT")
    ap.add_argument("--image", default=os.path.expanduser(r"~\.jnext\sdcard\cspect-next-1gb-fixed.img"))
    ap.add_argument("--system", default=os.environ.get("NEXTZXOS_DIR", ""), help="default: NEXTZXOS_DIR")
    a = ap.parse_args()
    missing = [p or "(%s not set)" % v for p, v in ((a.jnext, "JNEXT"), (a.image, "--image"),
                                                   (a.system, "NEXTZXOS_DIR")) if not p or not Path(p).exists()]
    if not (BUILD / "SPEAK").exists():
        missing.append(str(BUILD / "SPEAK"))
    if missing:
        print("missing: " + ", ".join(missing))
        return 2
    why = stand_in_pi()
    if why:
        print(why)
        return 2
    if W.exists():
        shutil.rmtree(W)
    (W / "0J").mkdir(parents=True)
    (W / "speak.txt").write_text(PROGRAM)
    subprocess.run([sys.executable, str(ROOT / "scripts" / "nextbas.py"), str(W / "speak.txt"),
                    str(W / "0J" / "speak.bas")], check=True)
    emu = emu_smoke.Emu(Path(a.jnext), Path(a.image), Path(a.system))
    journal = W / "card.bin"
    shutil.copy(emu.base(), journal)
    emu.add(journal, W / "0J", emu_smoke.FOLDER)
    emu.add(journal, BUILD / "SPEAK", "dot/SPEAK")
    args = ["--headless", "--machine", "next"] + PI_ARGS + ["--wav-record-stems", str(W / "stems")]
    for secs, key in emu_smoke.keys_for(W / "0J", {"prog": "speak"})[0]:
        args += ["--delayed-keypress", str(secs), key]
    args += ["--delayed-screenshot", str(W / "end.png"), "--delayed-screenshot-time", str(END_S - 2),
             "--delayed-automatic-exit", str(END_S)]
    emu.run(journal, *args)
    at = first_sound(W / "stems" / "pi.wav")
    emu.extract(journal, emu_smoke.FOLDER, W / "out")
    returned = any(f.name.lower().startswith("spoke") for f in (W / "out" / emu_smoke.FOLDER).glob("*"))
    if at is None or not returned:
        print("FAIL speak: %s; see %s and %s" % ("pi.wav is silent" if at is None else ".speak did not return",
                                                W / "end.png", PCPI / "qemu.log"))
        return 1
    print("PASS speak: Pi sound from %.2f s" % at)
    return 0


if __name__ == "__main__":
    sys.exit(main())
