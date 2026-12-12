# SPDX-License-Identifier: MIT
"""scripts/nextbas.py: plain-text NextBASIC to a +3DOS BASIC file, as .txt2bas makes it."""
import importlib.util
import subprocess
import sys

import pytest

from libhelp import ROOT

SCRIPT = ROOT / "scripts" / "nextbas.py"
FIXTURES = ROOT / "tests" / "next" / "fixtures"
REF_TXT = FIXTURES / "currah-txt2bas.txt"
REF_BAS = FIXTURES / "currah-txt2bas.bas"     # made by .txt2bas on the Next from REF_TXT
# Each .bas made by .txt2bas on the Next from the .txt beside it.
PAIRS = ["currah-txt2bas", "install-txt2bas", "measure-txt2bas"]

_spec = importlib.util.spec_from_file_location("nextbas", SCRIPT)
nextbas = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nextbas)


@pytest.mark.parametrize("name", PAIRS)
def test_matches_txt2bas(name):
    text = (FIXTURES / (name + ".txt")).read_text(encoding="latin-1")
    assert nextbas.convert(text) == (FIXTURES / (name + ".bas")).read_bytes()


def _records(data):
    """Line records (number, body) after the 128-byte header."""
    out, i = [], 128
    while i < len(data):
        n = int.from_bytes(data[i:i + 2], "big")
        size = int.from_bytes(data[i + 2:i + 4], "little")
        out.append((n, data[i + 4:i + 4 + size]))
        i += 4 + size
    return out


def _compare(name):
    """Line numbers the ROM syntax check refused in <name>-txt2bas.bas; every other line
    must match nextbas byte for byte. -a writes a refused line as "; Syntax error: <text>"."""
    text = (FIXTURES / (name + "-txt2bas.txt")).read_text(encoding="latin-1")
    board = (FIXTURES / (name + "-txt2bas.bas")).read_bytes()
    mine = nextbas.convert(text)
    assert mine[:11] == board[:11] and mine[15] == board[15]
    assert mine[18:20] == board[18:20] == (10).to_bytes(2, "little")
    assert mine[22:127] == board[22:127]
    ours, theirs = _records(mine), _records(board)
    assert [n for n, _ in ours] == [n for n, _ in theirs]
    skipped = set()
    for (n, got), (_, want) in zip(ours, theirs):
        if want.startswith(b"; Syntax error:"):
            skipped.add(n)
        else:
            assert (n, got.hex(" ")) == (n, want.hex(" "))
    return skipped


def test_tokens_lines():
    """Every keyword and syntax form, line by line, against .txt2bas -a on the Next."""
    assert _compare("tokens") == {940, 950, 1520}


def test_tokens2_lines():
    """Numbers and keywords run together, names that start with a keyword, leading and
    trailing spaces, % targets and BIN with no digits, against the NextZXOS .txt2bas -a."""
    assert _compare("tokens2") == {80, 90, 120, 122, 124, 130, 150, 200, 270, 290}


def test_line_endings_ignored():
    text = REF_TXT.read_text().replace("\r\n", "\n")
    assert nextbas.convert(text.replace("\n", "\r\n")) == nextbas.convert(text.replace("\n", "\r"))


def test_header_without_autostart():
    data = nextbas.convert("10 PRINT 1\n")
    prog = bytes([0, 10, 9, 0, 0xF5]) + b"1\x0e\x00\x00\x01\x00\x00\x0d"
    assert data[128:] == prog
    assert data[:11] == b"PLUS3DOS\x1a\x01\x00"
    assert int.from_bytes(data[11:15], "little") == 128 + len(prog)
    assert data[15] == 0 and data[16:18] == data[20:22] == len(prog).to_bytes(2, "little")
    assert data[18:20] == b"\x00\x80"
    assert data[127] == sum(data[:127]) & 0xFF


@pytest.mark.parametrize("text, match", [
    ("10 PRINT 1\n10 PRINT 2\n", "line number duplicated"),
    ("20 PRINT 1\n10 PRINT 2\n", "line number out of order"),
    ("PRINT 1\n", "bad line number"), ("0 PRINT 1\n", "bad line number"),
    ("10000 PRINT 1\n", "bad line number"), (" \n", "bad line number"),
    ("# comment only\n", "no program lines"), ("10 PRINT 1\x01\n", "control character"),
    ("#bank b\n10 PRINT 1\n", "#bank is not supported"),
    ("#bankfile b\n10 PRINT 1\n", "#bankfile is not supported"),
    ("#code 1\n10 PRINT 1\n", "#code is not supported"),
    ("#program p\n#program q\n10 PRINT 1\n", "more than one #program"),
    ("#program\n10 PRINT 1\n", "bad directive"),
    ("#autostart x\n10 PRINT 1\n", "bad directive"),
    ("#autostart 10000\n10 PRINT 1\n", "bad directive"),
    ("#autoline 10,0\nPRINT 1\n", "bad directive"),
    ("10 LET a=BIN 12\n", "malformed number"),
    ("10 LET a=$1.123456789\n", "not exact in 32 bits")])
def test_refuses(text, match):
    with pytest.raises(ValueError, match=match):
        nextbas.convert(text)


def _num(text, value):
    return text.encode() + b"\x0e" + nextbas.number(value)


def _kw(name):
    return bytes([nextbas.KEYWORDS[name]])


@pytest.mark.parametrize("text, want", [
    ("PRINT CHR$65", _kw("PRINT") + _kw("CHR$") + _num("65", 65)),
    ("LET a$=STR$5", _kw("LET") + b"a$=" + _kw("STR$") + _num("5", 5)),
    ("LET a$=USR$32768", _kw("LET") + b"a$=" + _kw("USR") + b"$" + _num("32768", 32768)),
    ("GO TO10", _kw("GO TO") + _num("10", 10)),
    ("FOR i=1TO 5", _kw("FOR") + b"i=" + _num("1", 1) + _kw("TO") + _num("5", 5)),
    ("IF a=1THEN PRINT 1", _kw("IF") + b"a=" + _num("1", 1) + _kw("THEN") + _kw("PRINT")
     + _num("1", 1)),
])
def test_number_and_keyword_adjacent(text, want):
    """A number straight after a token is a number; a keyword straight after a number is a
    keyword. The forms are checked by the tokens2 fixture."""
    assert nextbas.tokenise(text) == want


@pytest.mark.parametrize("text, want", [
    ("LET a=BIN +1", _kw("LET") + b"a=" + _kw("BIN") + _num("", 0) + b"+" + _num("1", 1)),
    ("LET a=BIN .1", _kw("LET") + b"a=" + _kw("BIN") + _num("", 0)
     + b".1\x0e" + bytes.fromhex("7d 4c cc cc cd")),
])
def test_bin_without_digits_then_number(text, want):
    """BIN then + or . hides 0 after the token; the number after it is decimal. Not checked
    on the Next."""
    assert nextbas.tokenise(text) == want


def test_autoline_and_autostart():
    """#autoline numbers whole lines from N by the step; bare #autostart takes the next line."""
    data = nextbas.convert("#autoline 100,5\n#autostart\nPRINT 1\n PRINT 2\n#autoline\n300 STOP\n")
    assert data[18:20] == (100).to_bytes(2, "little")
    assert [n for n, _ in _records(data)] == [100, 105, 300]
    assert data == nextbas.convert("#autostart 100\n100 PRINT 1\n105  PRINT 2\n300 STOP\n")


def test_cli(tmp_path):
    out = tmp_path / "out.bas"
    p = subprocess.run([sys.executable, str(SCRIPT), str(REF_TXT), str(out)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert out.read_bytes() == REF_BAS.read_bytes()
