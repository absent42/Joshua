# SPDX-License-Identifier: MIT
"""Installer probe, PC side.

  probe_read.py --make DIR   write the probe's test files into DIR (p24.bin, p2k.bin, roms/)
  probe_read.py DIR          read the last probeN.dat in DIR, print every record, then
                             each prediction as SAME or DIFF
  probe_read.py --log FILE   print the records of one saved log (install.dat, update.dat,
                             uninstall.dat, probeN.dat)

A probeN.dat is a NextBASIC character array saved with SAVE ... DATA: a 128-byte +3DOS
header, one dimension byte, the length, then records "name=value" each ended by 0x1E.
"""
import hashlib
import re
import sys
from pathlib import Path

PAUSES = (0, 50, 100, 150, 200)


def pattern(n):
    return bytes((i * 7 + 3) & 255 for i in range(n))


def make(dst):
    dst = Path(dst)
    (dst / "roms").mkdir(parents=True, exist_ok=True)
    (dst / "p24.bin").write_bytes(pattern(24))
    (dst / "p2k.bin").write_bytes(pattern(2048))
    (dst / "roms" / "A.BIN").write_bytes(pattern(2048))
    (dst / "roms" / "B.ROM").write_bytes(pattern(24))
    (dst / "roms" / "Long name test.bin").write_bytes(pattern(2048))


def record_list(path):
    """Every record in file order, as (name, value)."""
    raw = Path(path).read_bytes()
    if raw[:8] == b"PLUS3DOS":
        raw = raw[128:]
    if raw[0] != 1:
        raise SystemExit(f"{path}: not a one-dimension character array")
    data = raw[3:3 + int.from_bytes(raw[1:3], "little")]
    out = []
    for rec in data.split(b"\x1e"):
        if b"=" in rec:
            name, value = rec.split(b"=", 1)
            out.append((name.decode("ascii", "replace"), value))
    return out


def records(path):
    return dict(record_list(path))


def log(path):
    for name, value in record_list(path):
        print(f"  {name} = {show(value)}")


def show(value):
    return "".join(chr(b) if 32 <= b < 127 else f"<{b:02X}>" for b in value)


def text(recs, name):
    return recs.get(name, b"<no record>").decode("latin-1")


def main(folder):
    folder = Path(folder)
    files = sorted(folder.glob("probe*.dat"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0))
    if not files:
        raise SystemExit(f"no probe*.dat in {folder}")
    recs = records(files[-1])
    print(f"file {files[-1].name}, {len(recs)} records")
    for name, value in recs.items():
        print(f"  {name} = {show(value)}")
    print()

    md5 = {hashlib.md5(pattern(24)).hexdigest(): "whole", hashlib.md5(pattern(2048)).hexdigest(): "whole",
           hashlib.md5(b"").hexdigest(): "empty"}
    checks = []

    def check(name, got, want, ok=None):
        same = (got == want) if ok is None else ok
        checks.append(f"{'SAME' if same else 'DIFF'} {name}: got {got!r}, predicted {want!r}")

    for size in ("24", "2k"):
        for p in PAUSES:
            v = text(recs, f"a{size}p{p}")
            got = md5.get(v[:32], "other: " + show(v.encode("latin-1"))[:60])
            if p == 0:
                check(f"send {size} pause {p}", got, "empty")
            elif p >= 100:
                check(f"send {size} pause {p}", got, "whole")
            else:
                checks.append(f"INFO send {size} pause {p}: got {got!r}, no prediction")
    w = text(recs, "w")
    check("folder after the sends (pwd1)", text(recs, "pwd1").upper(), "|C:/")
    check("CD back (cdw)", text(recs, "cdw"), "")
    check("folder after CD (pwd2)", text(recs, "pwd2").upper(), "|" + w.upper())
    for name in ("catfull", "catrel", "catrelc"):
        v = text(recs, name)
        check(f"listing {name}", sorted(re.findall(r"(?m)^(\S+ *\.\S+) *\x17", v.replace("\r", "\n"))),
              ["A       .BIN", "B       .ROM", "LONGNA~1.BIN"])
    check("COPY by full path (copyfull)", text(recs, "copyfull"), "")
    check("scroll count after COPY (scrcopy)", text(recs, "scrcopy"), "23")
    check("OPEN # on a missing file (openmiss)", text(recs, "openmiss")[:2], "E ")
    check("v> string too short (voflow)", text(recs, "voflow")[:2], "E ")
    check("v> string too short keeps the start", text(recs, "voflow").split("|")[-1], "0123456789")
    check("v> on a simple string (vsimple)", text(recs, "vsimple")[:2], "E ")
    check("missing dot command trapped (nodot)", text(recs, "nodot")[:2], "E ")
    check("ran to the end", text(recs, "end"), "1")
    print("\n".join(checks))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--make":
        make(sys.argv[2])
    elif len(sys.argv) == 3 and sys.argv[1] == "--log":
        log(sys.argv[2])
    elif len(sys.argv) == 2:
        main(sys.argv[1])
    else:
        raise SystemExit(__doc__)
