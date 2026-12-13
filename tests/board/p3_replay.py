# SPDX-License-Identifier: MIT
"""Replays on the real Pi, over SSH, what install.bas, update.bas and uninstall.bas do
through .p3, and checks every reply, the report and the state the Pi is left in.

  p3_replay.py --host HOST --user USER [--leg N ...] [--version V]   (default: VERSION in pi/Makefile)
  The password is read from the environment variable JOSHUA_PI_PW.

The .p3 command texts are read from next/install/joshua.txt, never retyped here.
tests/board/p3_pty.py is copied to the Pi and plays each leg's steps in one shell
session. Needs build\\release\\joshua-pi-<version>.zip and the four speech ROMs in
roms\\. Leg 0 saves /etc/joshua.conf and the installed ROM files to build\\replay\\ and
must pass before any other leg runs. A run with a leg that removes or replaces Joshua
(3, 5, 6, 7, 8) ends, also when a leg stops early, by installing the package and the four
ROMs again if leg 8 did not, and by putting the conf back. A Pi that held other ROM files
gets them back by hand from build\\replay\\roms. Prints PASS or FAIL per check; exit
status 0 when all pass.

Legs 9 to 13 try the receiver JSPI (build\\release\\JSPI) and leave Joshua as it is:
9 sends it as .p3 /JSPI does and starts it; 10 starts it again while it runs; 11 runs the
path step's command, which stops it; 12 starts it and waits for its idle exit; 13 runs its
self-test over SSH. 10 to 12 need 9 in the same run. The run ends by stopping JSPI and
removing its files from /ram.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "next" / "install" / "joshua.txt"
WORK = ROOT / "build" / "replay"
PUTTY = Path(r"C:\Program Files\PuTTY")
REMOTE = "/ram/replay"
J = "/opt/nextpi/bin/joshua"
SHARE = "/usr/local/share/joshua"
ROMS = [("cts256a.bin", "cts256a"), ("sp0256a-al2.bin", "al2"),
        ("sp0256-012.bin", "012"), ("currah.rom", "currah")]
SPI_LEGS = (9, 10, 11, 12, 13)


def commands():
    """The -a and -e command texts of joshua.txt, by what they do."""
    found = {}
    keys = {"version": "joshua version", "prep": "mkdir -p /ram/jin", "rom": "mv /ram/jrom.bin /ram/jin/",
            "install": "next.sh install", "update": "next.sh update",
            "poll": "cat /ram/joshua.rep", "unprep": "rm -f /ram/joshua.rep; echo ok",
            "purge": "uninstall --purge", "keep": "next.sh uninstall;",
            "spipath": "[ -c /dev/spidev0.0 ]", "spistart": "chmod +x /ram/JSPI"}
    for line in SRC.read_text(encoding="latin-1").splitlines():
        m = re.match(r" *\d+ \.p3 -(?:a s\$|e) (.*)$", line)
        if not m:
            continue
        for name, mark in keys.items():
            if mark in m.group(1):
                assert name not in found, name
                found[name] = m.group(1)
    missing = set(keys) - set(found)
    if missing:
        raise SystemExit("joshua.txt has no command for: " + ", ".join(sorted(missing)))
    return found


class Pi:
    def __init__(self, host, user, pw):
        self.target, self.pw = "%s@%s" % (user, host), pw

    def sh(self, cmd, timeout=120):
        r = subprocess.run([str(PUTTY / "plink.exe"), "-batch", "-ssh", "-pw", self.pw,
                            self.target, cmd],
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout)
        return r.stdout.decode("latin-1").replace("\r\n", "\n")

    def put(self, local, remote):
        r = subprocess.run([str(PUTTY / "pscp.exe"), "-batch", "-pw", self.pw, str(local),
                            "%s:%s" % (self.target, remote)],
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
        if r.returncode:
            raise SystemExit("pscp failed: " + r.stderr.decode("latin-1"))

    def get(self, remote, local):
        r = subprocess.run([str(PUTTY / "pscp.exe"), "-batch", "-pw", self.pw,
                            "%s:%s" % (self.target, remote), str(local)],
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
        return r.returncode == 0

    def play(self, steps):
        plan = WORK / "plan.json"
        plan.write_text(json.dumps(steps))
        self.put(plan, REMOTE + "/plan.json")
        out = self.sh("python3 %s/p3_pty.py %s/plan.json" % (REMOTE, REMOTE), timeout=600)
        try:
            return json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise SystemExit("p3_pty.py gave no result:\n" + out)


class Run:
    def __init__(self, pi, cmds, version):
        self.pi, self.c, self.version, self.failed = pi, cmds, version, 0

    def check(self, name, got, want):
        ok = got == want
        self.failed += not ok
        print("%s %s%s" % ("PASS" if ok else "FAIL", name,
                           "" if ok else ": got %r, want %r" % (got, want)), flush=True)

    def state(self):
        out = self.pi.sh(
            "echo client=$([ -x %s ] && echo yes || echo no);"
            "echo version=$(%s version 2>&1);"
            "echo roms=$(%s rom list 2>/dev/null | awk '$2==\"installed\"{printf \"%%s \", $1}');"
            "echo scripts=$(ls %s/next.sh %s/uninstall.sh 2>/dev/null | wc -l);"
            "echo share=$([ -d %s ] && echo yes || echo no);"
            "echo conf=$([ -f /etc/joshua.conf ] && echo yes || echo no);"
            "echo card=$(grep ' /media/root-ro ' /proc/mounts | awk '{print substr($4,1,2)}');"
            "echo cardclient=$([ -x /media/root-ro%s ] && echo yes || echo no);"
            "echo leftovers=$(ls /ram/jin /ram/jpkg.zip /ram/jun 2>/dev/null | wc -l)"
            % (J, J, J, SHARE, SHARE, SHARE, J))
        return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)

    def install(self, mode, zipfile, roms=(), nopause=()):
        """roms: remote file names in send order; nopause: indexes sent with no pause."""
        steps = [["q"], ["a", self.c["version"]], ["a", self.c["prep"]],
                 ["send", zipfile, "jpkg.zip"], ["pause", 3]]
        for i, f in enumerate(roms):
            steps += [["send", f, "jrom.bin"], ["pause", 0 if i in nopause else 3],
                      ["a", self.c["rom"]]]
        steps += [["e", self.c[mode]], ["poll", self.c["poll"], 20, 3]]
        res = self.pi.play(steps)
        counts = [res[7 + 3 * i].strip() for i in range(len(roms))]
        report = res[-1].split("\r")
        return dict(q=res[0], version=res[1].strip(), prep=res[2].strip(), counts=counts,
                    report=[x for x in report if x and x != "."])

    def uninstall(self, purge):
        steps = [["q"], ["a", self.c["unprep"]],
                 ["e", self.c["purge" if purge else "keep"]], ["poll", self.c["poll"], 20, 3]]
        res = self.pi.play(steps)
        return dict(q=res[0], prep=res[1].strip(),
                    report=[x for x in res[-1].split("\r") if x and x != "."])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--version",
                    default=re.search(r"^VERSION \?= (\S+)$", (ROOT / "pi" / "Makefile").read_text(), re.M).group(1))
    ap.add_argument("--leg", type=int, action="append")
    a = ap.parse_args()
    pw = os.environ.get("JOSHUA_PI_PW")
    if not pw:
        raise SystemExit("set JOSHUA_PI_PW")
    zipfile = ROOT / "build" / "release" / ("joshua-pi-%s.zip" % a.version)
    jspi = ROOT / "build" / "release" / "JSPI"
    legs = a.leg or list(range(0, 14))
    spi = any(n in legs for n in SPI_LEGS)
    if any(n in legs for n in (10, 11, 12)) and 9 not in legs:
        raise SystemExit("legs 10 to 12 need leg 9 in the same run")
    need = [zipfile] + [ROOT / "roms" / f for f, _ in ROMS] + ([jspi] if spi else [])
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        raise SystemExit("missing: " + ", ".join(missing))
    WORK.mkdir(parents=True, exist_ok=True)
    pi = Pi(a.host, a.user, pw)
    run = Run(pi, commands(), a.version)
    v = a.version
    full = "joshua %s daemon %s proto 2" % (v, ".".join(v.split(".")[:2]))

    pi.sh("mkdir -p " + REMOTE)
    if spi:
        pi.put(jspi, REMOTE + "/JSPI")
    pi.put(Path(__file__).with_name("p3_pty.py"), REMOTE + "/p3_pty.py")
    pi.put(zipfile, REMOTE + "/pkg.zip")
    half = WORK / "half.zip"
    half.write_bytes(zipfile.read_bytes()[:zipfile.stat().st_size // 2])
    pi.put(half, REMOTE + "/half.zip")
    for f, _ in ROMS:
        pi.put(ROOT / "roms" / f, REMOTE + "/" + f)
    junk = WORK / "notrom.bin"
    junk.write_bytes(bytes(range(100)))
    pi.put(junk, REMOTE + "/notrom.bin")
    rz = REMOTE + "/pkg.zip"
    four = [REMOTE + "/" + f for f, _ in ROMS]
    conf = WORK / "joshua.conf"

    if 0 in legs:
        (WORK / "roms").mkdir(exist_ok=True)
        ok = pi.get("/etc/joshua.conf", conf)
        for n in pi.sh("ls %s/roms" % SHARE).split():
            pi.get("%s/roms/%s" % (SHARE, n), WORK / "roms" / n)
        s = run.state()
        (WORK / "before.json").write_text(json.dumps(s))
        run.check("0 conf saved", ok and conf.stat().st_size > 0, True)
        run.check("0 starts installed", (s["client"], s["version"]), ("yes", full))
        print("INFO 0 state: %s" % s, flush=True)

    if any(n > 0 for n in legs):
        if run.failed:
            raise SystemExit("leg 0 failed: nothing on the Pi was changed")
        if not (conf.exists() and conf.stat().st_size and (WORK / "before.json").exists()):
            raise SystemExit("run leg 0 first: no saved conf and state in %s" % WORK)
    changed = any(n in legs for n in (3, 5, 6, 7, 8))
    whole = False
    try:
        if 1 in legs:
            r = run.install("install", rz, four + [REMOTE + "/notrom.bin", four[1]], nopause={5})
            run.check("1 q", r["q"], True)
            run.check("1 version reply", r["version"], full)
            run.check("1 prep reply", r["prep"], "ok")
            run.check("1 counts", r["counts"], ["1", "2", "3", "4", "5", "6"])
            run.check("1 report first line", r["report"][:1], ["OK " + v])
            rl = [x for x in r["report"] if x.startswith("R ")]
            run.check("1 R lines", rl, ["R %d installed %s" % (i, n) for i, (_, n) in enumerate(ROMS)]
                      + ["R 4 not a known ROM", "R 5 nothing arrived"])
            run.check("1 was line", "T was " + v in r["report"], True)
            s = run.state()
            run.check("1 state", (s["client"], s["version"], s["scripts"], s["card"], s["leftovers"]),
                      ("yes", full, "2", "ro", "0"))
            run.check("1 roms", s["roms"].split(), ["cts256a", "al2", "012", "currah"])

        if 2 in legs:
            r = run.install("update", rz)
            run.check("2 report", r["report"][:3], ["OK " + v, "T Joshua %s installed" % v, "T was " + v])
            run.check("2 state", (run.state()["version"],), (full,))

        if 3 in legs:
            r = run.uninstall(False)
            run.check("3 prep reply", r["prep"], "ok")
            run.check("3 report", r["report"],
                      ["OK removed", "T Joshua is removed", "T Speech data, settings kept", "END"])
            s = run.state()
            run.check("3 state", (s["client"], s["cardclient"], s["scripts"], s["conf"], s["card"], s["leftovers"]),
                      ("no", "no", "2", "yes", "ro", "0"))
            run.check("3 rom files kept", pi.sh("ls %s/roms | wc -l" % SHARE).strip(), "4")

        if 4 in legs:
            res = pi.play([["q"], ["a", run.c["version"]]])
            run.check("4 version reply with nothing installed", res[1].strip(), "NONE")

        if 5 in legs:
            r = run.install("install", rz)
            run.check("5 version reply", r["version"], "NONE")
            run.check("5 report", r["report"][:2], ["OK " + v, "T Joshua %s installed" % v])
            run.check("5 no was line", any(x.startswith("T was") for x in r["report"]), False)
            s = run.state()
            run.check("5 state", (s["client"], s["version"], s["card"]), ("yes", full, "ro"))

        if 6 in legs:
            r = run.uninstall(True)
            run.check("6 report", r["report"],
                      ["OK removed", "T Joshua is removed", "T Speech data, settings removed", "END"])
            s = run.state()
            run.check("6 state", (s["client"], s["cardclient"], s["share"], s["conf"], s["card"]),
                      ("no", "no", "no", "no", "ro"))

        if 7 in legs:
            r = run.install("install", REMOTE + "/half.zip")
            run.check("7 report", r["report"], ["FAIL Pi script did not finish", "END"])
            s = run.state()
            run.check("7 state", (s["client"], s["cardclient"]), ("no", "no"))

        if 8 in legs:
            r = run.install("install", rz, four)
            run.check("8 report first line", r["report"][:1], ["OK " + v])
            run.check("8 R lines", [x for x in r["report"] if x.startswith("R ")],
                      ["R %d installed %s" % (i, n) for i, (_, n) in enumerate(ROMS)])
            whole = True

        if 9 in legs:
            res = pi.play([["q"], ["a", run.c["spipath"]], ["send", REMOTE + "/JSPI", "JSPI"],
                           ["pause", 3], ["a", run.c["spistart"]], ["a", '"cat /proc/uptime"']])
            run.check("9 q", res[0], True)
            run.check("9 path reply", res[1].strip(), "spi")
            run.check("9 start reply", res[4].strip(), "ok")
            # the next command ran within 2 s of JSPI's start (/proc stat time in 1/100 s)
            # no pid gives no output, not /proc//stat (which is /proc/stat)
            st = pi.sh("p=$(pidof JSPI | cut -d' ' -f1); [ -n \"$p\" ] && cut -d' ' -f22 /proc/$p/stat").strip()
            up = res[5].split()
            gap = float(up[0]) - int(st) / 100.0 if up and st.isdigit() else None
            print("INFO 9 next command %s s after JSPI started" % gap, flush=True)
            run.check("9 shell free", gap is not None and 0 <= gap < 2, True)

        if 10 in legs:
            res = pi.play([["q"], ["a", run.c["spistart"]]])
            run.check("10 start again", res[1].split("\r")[0], "no busy")

        if 11 in legs:
            res = pi.play([["q"], ["a", run.c["spipath"]]])
            run.check("11 path reply", res[1].strip(), "spi")
            run.check("11 JSPI stopped", pi.sh("pidof JSPI || echo none").strip(), "none")

        if 12 in legs:
            res = pi.play([["q"], ["a", run.c["spistart"]], ["pause", 65]])
            run.check("12 start reply", res[1].strip(), "ok")
            run.check("12 JSPI idle exit", pi.sh("pidof JSPI || echo none").strip(), "none")
            print("INFO 12 jspi.log: %s" % pi.sh("tail -n 2 /ram/jspi.log").strip(), flush=True)

        if 13 in legs:
            out = pi.sh("killall -q JSPI; cp -f %s/JSPI /ram/JSPI && chmod +x /ram/JSPI;"
                        " /ram/JSPI -T 16; echo rc=$?" % REMOTE, timeout=300)
            lines = out.strip().splitlines()
            for line in lines:
                print("INFO 13 %s" % line, flush=True)
            run.check("13 pass lines", sum(1 for x in lines if re.match(r"\d+ \d+ [0-9a-f]{4}$", x)), 32)
            run.check("13 long line", any(x.startswith("long ") for x in lines), True)
            run.check("13 exit status", lines[-1:], ["rc=0"])
    finally:
        if spi:
            pi.sh("killall -q JSPI; rm -rf /ram/JSPI /ram/jspi.log /ram/jspi.part /ram/jspi.dir")
        if changed:
            if not whole:
                print("INFO reinstalling after legs that removed Joshua", flush=True)
                try:
                    r = run.install("install", rz, four)
                    run.check("reinstall report first line", r["report"][:1], ["OK " + v])
                except SystemExit as e:
                    run.check("reinstall: %s" % e, False, True)
            pi.put(conf, REMOTE + "/joshua.conf")
            pi.sh("cp %s/joshua.conf /etc/joshua.conf; chmod 644 /etc/joshua.conf;"
                  "if grep -q ' /media/root-ro ' /proc/mounts; then"
                  " mount -o remount,rw /media/root-ro &&"
                  " cp %s/joshua.conf /media/root-ro/etc/joshua.conf &&"
                  " chmod 644 /media/root-ro/etc/joshua.conf; sync;"
                  " mount -o remount,ro /media/root-ro; fi;"
                  "rc-service joshuad restart >/dev/null 2>&1; sleep 2" % (REMOTE, REMOTE))
            want = hashlib.md5(conf.read_bytes()).hexdigest()
            sums = pi.sh("md5sum /etc/joshua.conf /media/root-ro/etc/joshua.conf | awk '{print $1}'").split()
            run.check("conf restored", sums, [want, want])
            s = run.state()
            before = json.loads((WORK / "before.json").read_text())
            run.check("ends as it started", (s["client"], s["version"], s["roms"], s["card"]),
                      (before["client"], before["version"], before["roms"], before["card"]))

    pi.sh("rm -rf " + REMOTE)
    print("%d check(s) failed" % run.failed)
    return 1 if run.failed else 0


if __name__ == "__main__":
    sys.exit(main())
