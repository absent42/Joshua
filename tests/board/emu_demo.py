# SPDX-License-Identifier: MIT
"""Runs dtest.bas, the test build of demo.bas, from the NextZXOS Browser in jNext and
checks the marker files it saves.

  emu_demo.py [--case NAME] [--jnext EXE] [--image IMG] [--system DIR]

Cases: nopi, item 1 with no Pi fails and the menu draws again; pi6, item 6 runs to its
end with scripts/pcpi.py as the Pi (needs Docker and the joshua-dev image, as
emu_speak.py). BREAK is not covered: a key held from a jNext script does not reach
NextBASIC's BREAK check.
Needs build\\dtest.bas and build\\SPEAK (scripts\\build-next.ps1). dtest.bas saves a
one-byte file dm<n> at the n-th menu, df<item>1 or df<item>2 when a line of an item
fails (no answer from the Pi, or the Pi answered), and dk when item 6 ends. Work files
go to build\\emu\\demo\\<case>\\; <case>.png is the end screen. The card image is never
written (emu_smoke's journal is the base).
Exit status 0 when every case passes, 1 on a FAIL, 2 when something it needs is missing.
"""
import argparse
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emu_smoke  # noqa: E402 - loads local.env
import emu_speak  # noqa: E402

BUILD = emu_smoke.BUILD
W = emu_smoke.EMU / "demo"
# keys: (seconds after the program starts, key); end: seconds after the start
CASES = {
    # item 1 fails twice (about 3 s each) and waits for a key
    "nopi": dict(keys=[(8, "1"), (40, "SPACE")], end=50,
                 want=["dm1", "df11", "dm2"], notwant=["df12", "dm3"]),
    # the speech of item 6 lasts about 7 s at the default speed
    "pi6": dict(pi=True, keys=[(8, "6"), (60, "SPACE")], end=70,
                want=["dm1", "dk", "dm2"], notwant=["df61", "df62", "dm3"]),
}


def run_case(emu, name, c):
    d = W / name
    if d.exists():
        shutil.rmtree(d)
    folder = d / emu_smoke.FOLDER
    folder.mkdir(parents=True)
    shutil.copy(BUILD / "dtest.bas", folder / "dtest.bas")
    journal = d / "card.bin"
    shutil.copy(emu.base(), journal)
    emu.add(journal, folder, emu_smoke.FOLDER)
    emu.add(journal, BUILD / "SPEAK", "dot/SPEAK")
    keys, start = emu_smoke.keys_for(folder, {"prog": "dtest"})
    keys += [(start + s, k) for s, k in c["keys"]]
    args = ["--headless", "--machine", "next"] + (emu_speak.PI_ARGS if c.get("pi") else [])
    for secs, key in keys:
        args += ["--delayed-keypress", str(secs), key]
    end = start + c["end"]
    args += ["--delayed-screenshot", str(W / (name + ".png")), "--delayed-screenshot-time", str(end - 4),
             "--delayed-automatic-exit", str(end)]
    emu.run(journal, *args)
    out = d / "out"
    emu.extract(journal, emu_smoke.FOLDER, out)
    have = {p.name.lower() for p in (out / emu_smoke.FOLDER).glob("*")}
    problems = ["no " + n for n in c["want"] if n not in have]
    problems += ["unexpected " + n for n in c["notwant"] if n in have]
    if problems:
        problems.append("files %s" % sorted(have))
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", action="append")
    ap.add_argument("--jnext", default=os.environ.get("JNEXT", ""), help="default: JNEXT")
    ap.add_argument("--image", default=os.path.expanduser(r"~\.jnext\sdcard\cspect-next-1gb-fixed.img"))
    ap.add_argument("--system", default=os.environ.get("NEXTZXOS_DIR", ""), help="default: NEXTZXOS_DIR")
    a = ap.parse_args()
    names = a.case or list(CASES)
    missing = [p or "(%s not set)" % v for p, v in ((a.jnext, "JNEXT"), (a.image, "--image"),
                                                   (a.system, "NEXTZXOS_DIR")) if not p or not Path(p).exists()]
    missing += [str(BUILD / n) for n in ("dtest.bas", "SPEAK") if not (BUILD / n).exists()]
    if missing:
        print("missing: " + ", ".join(missing))
        return 2
    if any(CASES[n].get("pi") for n in names):
        why = emu_speak.stand_in_pi()
        if why:
            print(why)
            return 2
    emu = emu_smoke.Emu(Path(a.jnext), Path(a.image), Path(a.system))
    failed = 0
    for name in names:
        problems = run_case(emu, name, CASES[name])
        print("%s %s%s" % ("FAIL" if problems else "PASS", name,
                           ": " + "; ".join(problems) if problems else ""), flush=True)
        failed += bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
