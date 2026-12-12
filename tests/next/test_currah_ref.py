# SPDX-License-Identifier: MIT
import json
from pathlib import Path

import pytest

import currah_ref
from currah_ref import CURRAH_PATH, ROM_PATH

pytestmark = pytest.mark.skipif(not (ROM_PATH.exists() and CURRAH_PATH.exists()),
                                reason="48K ROM or Currah ROM not found: set NEXTZXOS_DIR or ZX48_ROM, and CURRAH_ROM")


def test_parse_ok():
    data, stamp, bad = currah_ref.parse("HELLO")
    assert data and data[-1] == 0x00
    assert stamp == "*"
    assert bad is None


def test_parse_rejects_leading_stamp():
    with pytest.raises(ValueError):
        currah_ref.parse("*AB")
    with pytest.raises(ValueError):
        currah_ref.parse("?AB")


def test_parse_error():
    text = "AB)CD"
    data, stamp, bad = currah_ref.parse(text)
    assert data == b""
    assert stamp == "?"
    assert bad == text.index(")") + 1


def test_parse_error_last_char():
    text = "AB)"
    data, stamp, bad = currah_ref.parse(text)
    assert data == b""
    assert stamp == "?"
    assert bad == len(text) - 1


def test_brackets_match_table():
    # the Pi parser is held to the same table in tests/pi/test_currah.py
    table = json.loads((Path(__file__).resolve().parents[1] / "currah_brackets.json").read_text())
    for text, want in table.items():
        data, stamp, _ = currah_ref.parse(text)
        if want is None:
            assert (data, stamp) == (b"", "?"), text
        else:
            assert (data.hex(), stamp) == (want, "*"), text


def test_key_letter():
    data = currah_ref.key(ord("A"))
    assert data and data[-1] & 0x80


def test_key_lower_folds():
    assert currah_ref.key(ord("a")) == currah_ref.key(ord("A"))


def test_key_graphics():
    assert currah_ref.key(0x80) == currah_ref.key(0xA4)


def test_command_line_answer():
    assert currah_ref.parses_at_command_line() is False


def test_key_before_enter():
    assert currah_ref.key_echo_before_enter() is False
    assert currah_ref.key_echo_before_enter(enter_first=True) is True
