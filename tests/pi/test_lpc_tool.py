# SPDX-License-Identifier: MIT
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "scripts" / "lpc-from-talkie.py"
SKETCH = """\
#include "talkie.h"
uint8_t spONE[] PROGMEM = {0x01,0x02,0xA5};
// uint8_t spTWO[]      PROGMEM = {0x10, 0x20,
//    0x30,0xff};
uint8_t spBIG[] PROGMEM = {%s};
void setup() {}
""" % ",".join(["0x00"] * 65536)


def run_text(tmp_path, text, *names):
    s = tmp_path / "v.ino"
    s.write_text(text)
    out = tmp_path / "out"
    p = subprocess.run([sys.executable, str(TOOL), str(s), str(out), *names], capture_output=True, text=True)
    return p, out


def run(tmp_path, *names):
    return run_text(tmp_path, SKETCH, *names)


def test_writes_one_file_per_word(tmp_path):
    p, out = run(tmp_path)
    assert p.returncode == 0
    assert sorted(f.name for f in out.iterdir()) == ["spONE.lpc", "spTWO.lpc"]
    assert (out / "spONE.lpc").read_bytes() == b"\x01\x02\xa5"
    assert (out / "spTWO.lpc").read_bytes() == b"\x10\x20\x30\xff"
    assert "spBIG" in p.stdout and "65536" in p.stdout


def test_named_words_only(tmp_path):
    p, out = run(tmp_path, "spTWO")
    assert p.returncode == 0 and [f.name for f in out.iterdir()] == ["spTWO.lpc"]


def test_unknown_name_fails(tmp_path):
    p, _ = run(tmp_path, "spNONE")
    assert p.returncode == 1 and "spNONE" in p.stderr


DUPS = """\
uint8_t spA[] PROGMEM = {0x01,0x02};
uint8_t spB[] PROGMEM = {0x07};
uint8_t spA[] PROGMEM = {0x03,0x04,0x05};
uint8_t spA[] PROGMEM = {0x06};
"""


def test_duplicate_names_all_kept(tmp_path):
    p, out = run_text(tmp_path, DUPS)
    assert p.returncode == 0
    assert sorted(f.name for f in out.iterdir()) == ["spA.lpc", "spA_2.lpc", "spA_3.lpc", "spB.lpc"]
    assert (out / "spA.lpc").read_bytes() == b"\x01\x02"
    assert (out / "spA_2.lpc").read_bytes() == b"\x03\x04\x05"
    assert (out / "spA_3.lpc").read_bytes() == b"\x06"


def test_name_selects_all_copies(tmp_path):
    p, out = run_text(tmp_path, DUPS, "spA")
    assert p.returncode == 0
    assert sorted(f.name for f in out.iterdir()) == ["spA.lpc", "spA_2.lpc", "spA_3.lpc"]


def test_size_limit_boundary(tmp_path):
    text = "uint8_t spOK[] PROGMEM = {%s};\nuint8_t spOVER[] PROGMEM = {%s};\n" % (
        ",".join(["0x11"] * 1025), ",".join(["0x22"] * 65536))
    p, out = run_text(tmp_path, text)
    assert p.returncode == 0
    assert [f.name for f in out.iterdir()] == ["spOK.lpc"]
    assert len((out / "spOK.lpc").read_bytes()) == 1025
    assert "spOVER" in p.stdout


def test_comment_inside_array_body(tmp_path):
    text = "uint8_t spC[] PROGMEM = {0x01, 0x02, // 0x99 not data\n    0x03};\n"
    p, out = run_text(tmp_path, text)
    assert p.returncode == 0
    assert (out / "spC.lpc").read_bytes() == b"\x01\x02\x03"


def test_no_arrays_fails_without_outdir(tmp_path):
    p, out = run_text(tmp_path, "void setup() {}\n")
    assert p.returncode == 1 and p.stderr.strip() and not out.exists()


def test_missing_sketch_fails_cleanly(tmp_path):
    out = tmp_path / "out"
    p = subprocess.run([sys.executable, str(TOOL), str(tmp_path / "nope.ino"), str(out)],
                       capture_output=True, text=True)
    assert p.returncode == 1 and "nope.ino" in p.stderr
    assert "Traceback" not in p.stderr and len(p.stderr.strip().splitlines()) == 1
