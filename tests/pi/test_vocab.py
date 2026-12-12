# SPDX-License-Identifier: GPL-3.0-or-later
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

from daemon import ROOT, env_dir

DUMP = ROOT / "build" / "pi-host" / "vocab_dump"
TALKIE = env_dir("TALKIE_DIR")

KNOWN = {
    "Demo_Toms_Diner": "diner",
    "Vocab_Soundbites": "soundbites",
    "Vocab_UK_Acorn": "acorn",
    "Vocab_US_Clock": "clock",
    "Vocab_US_Large": "large",
    "Vocab_US_Male": "male",
    "Vocab_US_TI99": "ti99",
    "_1_Getting_Started": "start",
    "Voltmeter": "voltmeter",
    "_2_Voltmeter": "voltmeter",
}
# The chip each known vocabulary plays on by default: by ear on the board.
KNOWN_CHIP = {"diner": "5200", "soundbites": "5220", "acorn": "5220", "clock": "5220",
              "large": "5220", "male": "5220", "ti99": "5200", "start": "5220",
              "voltmeter": "5220"}

SKETCH = """\
#include "talkie.h"
uint8_t spONE[] PROGMEM = {0x01,0x02,0xA5};
// uint8_t spTWO[]      PROGMEM = {0x10, 0x20,
//    0x30,0xff};
uint8_t spBIG[] PROGMEM = {%s};
void setup() {}
""" % ",".join(["0x00"] * 1025)


def dump(*args, check=True):
    return subprocess.run([str(DUMP), *map(str, args)], capture_output=True, text=True, check=check)


def parse(tmp_path, text, name="s.ino"):
    f = tmp_path / name
    f.write_bytes(text.encode() if isinstance(text, str) else text)
    p = dump("parse", f, check=False)
    return p, (json.loads(p.stdout) if p.returncode == 0 else None)


@pytest.mark.parametrize("array,word", [("spONE", "ONE"), ("sp_T", "_T"), ("spT", "T"),
                                        ("sp2_ONE", "ONE"), ("sp_TEEN", "_TEEN"), ("spA_M_", "A_M_")])
def test_word_names(tmp_path, array, word):
    _, j = parse(tmp_path, "uint8_t %s[] PROGMEM = {0x01};\n" % array)
    assert j["words"][0][0] == word


def test_parse_matches_lpc_tool(tmp_path):
    spec = importlib.util.spec_from_file_location("lpc_tool", ROOT / "scripts" / "lpc-from-talkie.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    want = [(n, d.hex()) for n, _, d in tool.parse(SKETCH)]
    _, j = parse(tmp_path, SKETCH)
    assert [(n, h) for n, h in j["words"]] == [(n[2:], h) for n, h in want]
    assert [n for n, _ in j["words"]] == ["ONE", "TWO", "BIG"]
    assert j["words"][1][1] == "102030ff" and j["known"] is None


def test_repeats_numbered(tmp_path):
    _, j = parse(tmp_path, "uint8_t spA[] PROGMEM = {1,0x01};\nuint8_t spA[] PROGMEM = {0x02};\n"
                           "uint8_t spB[] PROGMEM = {0x03};\nuint8_t spA[] PROGMEM = {0x04};\n")
    assert [w[0] for w in j["words"]] == ["A", "A_2", "B", "A_3"]
    assert [w[1] for w in j["words"]] == ["01", "02", "03", "04"]


def test_crlf_const_and_tabs(tmp_path):
    text = ("const uint8_t spONE[] PROGMEM = {0x01,0x02};\r\n"
            "static const uint8_t\tspTWO [ ]\tPROGMEM\t=\t{\r\n\t0x03,\r\n\t0x04 // note 0x99\r\n};\r\n"
            "\tuint8_t spTHREE[] PROGMEM = {\r\n0x05,\r\n0x06,\r\n0x07\r\n};\r\n")
    _, j = parse(tmp_path, text)
    assert j["words"] == [["ONE", "0102"], ["TWO", "0304"], ["THREE", "050607"]]


def test_no_arrays_refused(tmp_path):
    p, _ = parse(tmp_path, "void setup() {}\nint x[] = {1};\n")
    assert p.returncode == 1 and "no words" in p.stderr


@pytest.mark.parametrize("name,ok", [("acorn", 1), ("my-words", 1), ("a_1", 1), ("", 0), ("5220", 0), ("5200", 0),
                                     ("Acorn", 0), ("a/b", 0), ("a b", 0), ("x" * 32, 0), ("vocab_~1", 0)])
def test_name_rules(name, ok):
    assert dump("name", name).stdout.strip() == str(ok)


def test_roundtrip(tmp_path):
    f = tmp_path / "s.ino"
    f.write_text(SKETCH)
    out = tmp_path / "r.voc"
    p = dump("roundtrip", f, out)
    assert json.loads(p.stdout) == json.loads(dump("parse", f).stdout)
    assert json.loads(dump("load", out).stdout) == json.loads(p.stdout)


def test_damaged_file_refused(tmp_path):
    f = tmp_path / "s.ino"
    f.write_text(SKETCH)
    out = tmp_path / "r.voc"
    dump("roundtrip", f, out)
    data = out.read_bytes()
    for bad in (data[:-1], data[:10], data[:0], data + b"\0", b"XVOC" + data[4:]):
        cut = tmp_path / "cut.voc"
        cut.write_bytes(bad)
        assert dump("load", cut, check=False).returncode == 1
    assert dump("load", tmp_path / "missing.voc", check=False).returncode == 1


def test_array_with_no_word_name_skipped(tmp_path):
    _, j = parse(tmp_path, "uint8_t sp[] PROGMEM = {0x01};\nuint8_t sp2_[] PROGMEM = {0x02};\n"
                           "uint8_t spONE[] PROGMEM = {0x03};\n")
    assert j["words"] == [["ONE", "03"]]
    p, _ = parse(tmp_path, "uint8_t sp[] PROGMEM = {0x01};\n", "only.ino")
    assert p.returncode == 1 and "no words" in p.stderr


def test_type_must_start_a_word(tmp_path):
    _, j = parse(tmp_path, "xuint8_t spA[] PROGMEM = {0x01};\nuint8_t spB[] PROGMEM = {0x02};\n")
    assert j["words"] == [["B", "02"]]


def voc(name=b"rt", words=((b"A", b"\x01"), (b"B", b"\x02\x03")), count=None, lens=None):
    """A .voc file: words (name, data), with the word count and data lengths overridable."""
    out = b"JVOC" + bytes([1, len(name)]) + name + b"5220"
    out += (len(words) if count is None else count).to_bytes(4, "little")
    for i, (w, data) in enumerate(words):
        n = len(data) if lens is None else lens[i]
        out += bytes([len(w)]) + w + n.to_bytes(4, "little") + data
    return out


@pytest.mark.parametrize("data,ok", [
    (voc(), True),
    (voc(count=1), False),
    (voc(count=3), False),
    (voc(lens=(1, 3)), False),
    (voc(lens=(1, 0xFFFFFFFF)), False),
    (voc(words=((b"A", b"\x01"), (b"a", b"\x02"))), False),
    (voc(name=b"Rt"), False),
    (voc(name=b"5220"), False),
], ids=["good", "count-low", "count-high", "length-high", "length-huge", "duplicate", "upper-name", "chip-name"])
def test_load_checks(tmp_path, data, ok):
    f = tmp_path / "t.voc"
    f.write_bytes(data)
    p = dump("load", f, check=False)
    assert (p.returncode == 0) == ok, p.stderr
    if ok:
        assert json.loads(p.stdout)["words"] == [["A", "01"], ["B", "0203"]]


@pytest.mark.skipif(not TALKIE, reason="TALKIE_DIR not set or not a folder")
def test_talkie_known_names():
    seen = 0
    for f in sorted(Path(TALKIE).rglob("*.ino")):
        if f.stem not in KNOWN:
            continue
        p = dump("parse", f, check=False)
        if p.returncode == 1 and "no words" in p.stderr:
            continue
        j = json.loads(p.stdout)
        assert j["known"] == KNOWN[f.stem], (f.stem, len(j["words"]))
        assert j["chip"] == KNOWN_CHIP[j["known"]], f.stem
        seen += 1
    assert seen >= 1
