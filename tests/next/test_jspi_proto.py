# SPDX-License-Identifier: MIT
import binascii
import json
import re
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

WANT = {
    "JS_HDR": 32, "JS_BLOCK_MAX": 8160,
    "JS_OFF_SESSION": 8, "JS_OFF_STEP": 10, "JS_OFF_SEQ": 11, "JS_OFF_LEN": 12,
    "JS_OFF_FLEN": 14, "JS_OFF_BCRC": 18,
    "JS_OFF_ECHO": 20, "JS_OFF_ASEQ": 22, "JS_OFF_ANS": 23, "JS_OFF_TICK": 24, "JS_OFF_HCRC": 25,
    "JS_STEP_HELLO": 1, "JS_STEP_NAME": 2, "JS_STEP_DATA": 3, "JS_STEP_END": 4, "JS_STEP_ABANDON": 5,
    "JS_ANS_GOOD": 1, "JS_ANS_FAILED": 2,
    "JS_RC_OK": 1, "JS_RC_OPEN": 0x20, "JS_RC_READ": 0x21,
    "JS_RC_NOPAGE": 0x30, "JS_RC_HELLO": 0x31, "JS_RC_STEP": 0x32, "JS_RC_FAILED": 0x33,
    "JS_RC_ARGS": 0x34, "JS_RC_BREAK": 0x40,
    "JS_HELLO_MS": 5000, "JS_STEP_MS": 10000, "JS_TICK_MS": 10, "JS_ABANDON_MS": 2000,
    "JS_RELEASE_MS": 5000,
}
MAGIC = "JOSHSPI1"


def _num(s):
    return int(s, 0)


def parse_h(path):
    nums, strs = {}, {}
    for line in (ROOT / path).read_text().splitlines():
        m = re.match(r'\s*#define\s+(JS_\w+)\s+"([^"]*)"', line)
        if m:
            strs[m.group(1)] = m.group(2)
            continue
        m = re.match(r"\s*#define\s+(JS_\w+)\s+(\S+)", line)
        if m:
            nums[m.group(1)] = _num(m.group(2).rstrip("uUlL"))
    return nums, strs


def parse_inc(path):
    nums, strs = {}, {}
    for line in (ROOT / path).read_text().splitlines():
        m = re.match(r'\s*(?:DEFINE\s+)?(JS_\w+)\s+(?:EQU\s+)?"([^"]*)"', line)
        if m:
            strs[m.group(1)] = m.group(2)
            continue
        m = re.match(r"\s*(JS_\w+)\s+EQU\s+(\$[0-9A-Fa-f]+|0x[0-9A-Fa-f]+|\d+)", line)
        if m:
            v = m.group(2)
            nums[m.group(1)] = int(v[1:], 16) if v.startswith("$") else _num(v)
    return nums, strs


def pack(session, step, seq, flen, block):
    page = bytearray(32)
    page[0:8] = MAGIC.encode()
    struct.pack_into("<HBBHI", page, 8, session, step, seq, len(block), flen)
    struct.pack_into("<H", page, 18, binascii.crc_hqx(block, 0xFFFF))
    struct.pack_into("<H", page, 25, binascii.crc_hqx(bytes(page[8:20]), 0xFFFF))
    return bytes(page) + block


def test_constants_match():
    for nums, strs in (parse_h("protocol/jspi_proto.h"), parse_inc("protocol/jspi_proto.inc")):
        assert {k: nums.get(k) for k in WANT} == WANT
        assert strs.get("JS_MAGIC") == MAGIC


def test_vectors_self_consistent():
    vectors = json.loads((ROOT / "protocol/jspi_vectors.json").read_text())
    assert [v["name"] for v in vectors] == ["hello", "name", "data_short", "data_full", "end", "abandon"]
    for v in vectors:
        block = bytes.fromhex(v["block_hex"])
        assert v["session"] != 0
        assert bytes.fromhex(v["page_hex"]) == pack(v["session"], v["step"], v["seq"], v["flen"], block), v["name"]


HELLO_PAGE = ("4a4f534853504931"    # magic JOSHSPI1
              "3412"                # session 0x1234
              "01"                  # step hello
              "01"                  # seq 1
              "0000"                # block length 0
              "00000000"            # file length 0
              "ffff"                # block CRC of no bytes
              "00000000"            # echo, answered seq, answer
              "00"                  # tick
              "3abc"                # header CRC 0xBC3A over bytes 8-19
              "0000000000")         # bytes 27-31


def test_hello_vector_literal():
    v = json.loads((ROOT / "protocol/jspi_vectors.json").read_text())[0]
    assert v["name"] == "hello" and (v["session"], v["seq"]) == (0x1234, 1)
    assert len(bytes.fromhex(HELLO_PAGE)) == 32 and v["page_hex"] == HELLO_PAGE


def test_pack_offsets():
    nums, _ = parse_inc("protocol/jspi_proto.inc")
    block = b"\xa5" * 3
    page = pack(0xBEEF, 0x5A, 0xC3, 0x11223344, block)

    def field(name, n):
        at = nums["JS_OFF_" + name]
        return int.from_bytes(page[at:at + n], "little")
    assert field("SESSION", 2) == 0xBEEF and field("STEP", 1) == 0x5A and field("SEQ", 1) == 0xC3
    assert field("LEN", 2) == 3 and field("FLEN", 4) == 0x11223344
    assert field("BCRC", 2) == binascii.crc_hqx(block, 0xFFFF)
    assert field("HCRC", 2) == binascii.crc_hqx(page[nums["JS_OFF_SESSION"]:nums["JS_OFF_ECHO"]], 0xFFFF)
    assert page[nums["JS_OFF_ECHO"]:nums["JS_OFF_HCRC"]] == bytes(5)
    assert page[nums["JS_OFF_HCRC"] + 2:nums["JS_HDR"]] == bytes(5) and page[nums["JS_HDR"]:] == block


def test_vector_blocks():
    vectors = {v["name"]: v for v in json.loads((ROOT / "protocol/jspi_vectors.json").read_text())}
    most = parse_inc("protocol/jspi_proto.inc")[0]["JS_BLOCK_MAX"]
    assert bytes.fromhex(vectors["data_full"]["block_hex"]) == bytes(i % 251 for i in range(most))
    assert all(len(bytes.fromhex(v["block_hex"])) <= most for v in vectors.values())


def test_crc_check_value():
    assert binascii.crc_hqx(b"123456789", 0xFFFF) == 0x29B1
