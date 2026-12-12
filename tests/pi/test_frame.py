# SPDX-License-Identifier: GPL-3.0-or-later
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VECTORS = ROOT / "protocol" / "vectors.json"
PROG = ROOT / "build" / "pi-host" / "frame_vectors"


def _run(lines):
    r = subprocess.run(
        [str(PROG)], input="\n".join(lines) + "\n",
        capture_output=True, text=True, check=True,
    )
    return r.stdout.split("\n")[:-1]


def _flatten(v):
    status = "-" if v["status"] is None else str(v["status"])
    payload = v["payload_hex"] or "-"
    return " ".join([
        str(v["cmd"]), str(v["seq"]), status, payload,
        v["frame_hex"], v["kind"], "1" if v["valid"] else "0",
    ])


def test_vectors_roundtrip():
    vectors = json.loads(VECTORS.read_text())
    assert len(vectors) >= 7
    out = _run([_flatten(v) for v in vectors])
    assert out == ["ok"] * len(vectors)


def test_parser_resyncs_after_bad_xor():
    vectors = {v["name"]: v for v in json.loads(VECTORS.read_text())}
    bad = vectors["hello_reply_bad_xor"]["frame_hex"]
    good = vectors["speak_reply_ticket"]["frame_hex"]
    out = _run(["seq rep " + bad + " " + good])
    assert out == ["BAD_XOR", "FRAME"]


def test_parser_recovers_after_violation():
    vectors = {v["name"]: v for v in json.loads(VECTORS.read_text())}
    header = vectors["speak_len_1025"]["frame_hex"][:10]  # SYNC CMD SEQ LEN: 1025
    good = vectors["hello_req"]["frame_hex"]
    out = _run(["seq req " + header + " " + good])
    assert out == ["VIOLATION", "FRAME"]


ESC = 0x7D
ESC_SET = set(range(0x20)) | {0x7F, 0x22, 0x24, 0x26, 0x27, 0x28, 0x29, 0x3B, 0x3C, 0x3E, 0x5C, 0x60, 0x7C, 0x7D}


def _enc(cmd, seq, payload):
    return bytes.fromhex(_run(["enc %d %d %s" % (cmd, seq, payload.hex() or "-")])[0])


def _wire_ok(wire):
    """After SYNC, a member of the set appears only as the prefix, followed by 0x80 or above."""
    i = 1
    while i < len(wire):
        if wire[i] in ESC_SET:
            if wire[i] != ESC or i + 1 >= len(wire) or wire[i + 1] < 0x80:
                return False
            i += 1
        i += 1
    return True


def test_escape_every_byte():
    wires = [_enc(3, b, bytes([b])) for b in range(256)]
    assert all(w[0] == 0xAA and _wire_ok(w) for w in wires)
    out = _run(["seq esc " + w.hex() for w in wires])
    assert out == ["FRAME 03 %02x %02x" % (b, b) for b in range(256)]


def test_escape_text_payload():
    for text in (b"x;reboot;", b"a`b$(c)|d&e>f<g'h\"i\\j"):
        w = _enc(3, 0x41, text)
        assert _wire_ok(w) and not set(w[1:]) & (set(b";`$()|&><'\"\\") | {0x0A, 0x0D, 0x04})


def test_escape_bad_follower():
    assert _run(["seq esc aa7d41"])[0] == "VIOLATION"
    assert _run(["seq esc aa7dc1"])[0] == "VIOLATION"


def test_escape_raw_member():
    assert _run(["seq esc aa0301000002"])[0] == "VIOLATION"
    assert _run(["seq esc aa4141413b"])[0] == "VIOLATION"
