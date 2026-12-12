# SPDX-License-Identifier: MIT
import functools
import json
import operator
import re
from pathlib import Path

from libhelp import frame_req_plain, rep, unescape, wire_ok

ROOT = Path(__file__).resolve().parents[2]


def _num(s):
    return int(s, 0)


def parse_defines(path):
    out = {}
    for line in (ROOT / path).read_text().splitlines():
        m = re.match(r"\s*#define\s+(JP_\w+)\s+(\S+)", line)
        if m:
            out[m.group(1)] = _num(m.group(2).rstrip("uUlL"))
    return out


def parse_equs(path):
    out = {}
    for line in (ROOT / path).read_text().splitlines():
        m = re.match(r"\s*(JP_\w+)\s+EQU\s+(\$[0-9A-Fa-f]+|0x[0-9A-Fa-f]+|\d+)", line)
        if m:
            v = m.group(2)
            out[m.group(1)] = int(v[1:], 16) if v.startswith("$") else _num(v)
    return out


def load_vectors():
    return json.loads((ROOT / "protocol/vectors.json").read_text())


def test_h_and_inc_agree():
    h = parse_defines("protocol/joshua_proto.h")
    inc = parse_equs("protocol/joshua_proto.inc")
    assert h == inc and h["JP_ST_AUDIOLATE"] == 0xF6 and h["JP_CMD_VOICE"] == 0x08


def test_noroom_code():
    assert parse_defines("protocol/joshua_proto.h")["JP_ST_NOROOM"] == 0xF2
    assert parse_equs("protocol/joshua_proto.inc")["JP_ST_NOROOM"] == 0xF2


def test_speed_code():
    assert parse_defines("protocol/joshua_proto.h")["JP_ST_SPEED"] == 0xF3
    assert parse_equs("protocol/joshua_proto.inc")["JP_ST_SPEED"] == 0xF3


def test_hello_len():
    assert parse_equs("protocol/joshua_proto.inc")["JP_HELLO_LEN"] == 6
    assert parse_defines("protocol/joshua_proto.h")["JP_HELLO_LEN"] == 6


def test_hello_req_constants():
    want = {"JP_HELLO_REQ_LEN": 4, "JP_CLIENT_LIB": 0, "JP_CLIENT_LINK": 1, "JP_CLIENT_TOOL": 2,
            "JP_CLIENT_CURRAH": 3, "JP_CLIENT_OTHER": 255}
    for got in (parse_equs("protocol/joshua_proto.inc"), parse_defines("protocol/joshua_proto.h")):
        assert {k: got.get(k) for k in want} == want


def test_stream_constants():
    want = {"JP_CMD_PIECE": 0x0F, "JP_LIST_WORDS": 0x02, "JP_PIECE_FIRST": 0x01,
            "JP_PIECE_LAST": 0x02, "JP_PIECE_MAX": 1023}
    for got in (parse_defines("protocol/joshua_proto.h"), parse_equs("protocol/joshua_proto.inc")):
        assert {k: got.get(k) for k in want} == want


def test_vectors_invalid_have_a_fault():
    bad = [v for v in load_vectors() if not v["valid"]]
    assert {v["name"] for v in bad} == {"hello_reply_bad_xor", "speak_len_1025"}
    for v in bad:
        f = bytes.fromhex(v["frame_hex"])
        n = f[4] if v["kind"] == "rep" else f[3] | f[4] << 8
        assert functools.reduce(operator.xor, f[1:-1]) != f[-1] or n > 1024


def test_vectors_match_the_harness_frames():
    for v in load_vectors():
        if not v["valid"]:
            continue
        f = bytes.fromhex(v["frame_hex"])
        p = bytes.fromhex(v["payload_hex"])
        want = (frame_req_plain(v["cmd"], p, v["seq"]) if v["kind"] == "req"
                else rep(v["cmd"], v["seq"], v["status"], p))
        assert f == want, v["name"]


def test_vectors_xor():
    vectors = load_vectors()
    assert any(v["valid"] for v in vectors)
    for v in vectors:
        if v["valid"]:
            f = bytes.fromhex(v["frame_hex"])
            assert functools.reduce(operator.xor, f[1:-1]) == f[-1]


def load_doc():
    path = ROOT / "docs/protocol.md"
    assert path.exists(), "docs/protocol.md is missing"
    return path.read_text(encoding="utf-8").splitlines()


def test_protocol_doc_lists_constants():
    """Each constant is on a line with its name in backquotes and its value as the line's first number."""
    lines = load_doc()
    missing = []
    for name, value in parse_defines("protocol/joshua_proto.h").items():
        for line in lines:
            if f"`{name}`" not in line:
                continue
            m = re.search(r"\b(0x[0-9A-Fa-f]+|\d+)\b", line)
            if m and _num(m.group(1)) == value:
                break
        else:
            missing.append(f"{name} = {value:#x}")
    assert not missing, missing


def _frame_ok(f):
    if len(f) < 6:
        return False
    n = f[4] if f[0] == 0xA5 else f[3] | f[4] << 8
    return len(f) == 6 + n and functools.reduce(operator.xor, f[1:-1]) == f[-1]


def test_protocol_doc_example_frames():
    """Hex lines in fenced blocks that start AA or A5 are whole frames, plain or as sent on the UART."""
    fenced, frames = False, []
    for line in load_doc():
        if line.startswith("```"):
            fenced = not fenced
        elif fenced and re.fullmatch(r"(AA|A5)( [0-9A-F]{2})+", line.strip()):
            frames.append(bytes.fromhex(line))
    assert len(frames) >= 5
    for f in frames:
        if _frame_ok(f):
            continue
        assert f[0] == 0xAA and wire_ok(f) and _frame_ok(unescape(f)), f.hex(" ")
