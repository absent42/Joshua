# SPDX-License-Identifier: GPL-3.0-or-later
import json
import os
import re
import struct
import subprocess
from pathlib import Path

import pytest

from daemon import *  # noqa: F401,F403 - constants, helpers and the d / reap_daemons fixtures

DUMP = ROOT / "build" / "pi-host" / "tms5220_dump"
VOICES = ["5220", "5200"]
KBITS = [5, 5, 4, 4, 4, 4, 4, 3, 3, 3]
_tables = {}


def tables():
    if not _tables:
        _tables.update(json.loads(subprocess.run([str(DUMP), "tables"], capture_output=True, check=True).stdout))
    return _tables


def pack(frames, stop=True, tail=b""):
    """Frame fields to a Speak External stream: each field highest bit first, bytes filled lowest bit first."""
    bits = []

    def put(v, n):
        bits.extend((v >> i) & 1 for i in range(n - 1, -1, -1))

    for f in frames:
        put(f["e"], 4)
        if f["e"] in (0, 15):
            continue
        put(f.get("rep", 0), 1)
        put(f["p"], 6)
        if f.get("rep", 0):
            continue
        for i in range(4 if f["p"] == 0 else 10):
            put(f["k"][i], KBITS[i])
    if stop:
        put(15, 4)
    out = bytearray((len(bits) + 7) // 8)
    for i, b in enumerate(bits):
        out[i >> 3] |= b << (i & 7)
    return bytes(out) + tail


def reference(c, data):
    """MAME tms5220_device::process, Speak External: the samples made while TALKD is set."""
    energy, pitch, kt, kbits, chirp, interp = (c[n] for n in ("energy", "pitch", "k", "kbits", "chirp", "interp"))
    nbits = len(data) * 8
    s = dict(pos=0, TALK=1, SPEN=1, zpar=1, uvz=1, ne=0, np=0)
    nk = [0, 0, 0, 0, 15, 15, 15, 7, 7, 7]

    def bits(n):
        v = 0
        for _ in range(n):
            p = s["pos"]
            v = (v << 1) | ((data[p >> 3] >> (p & 7)) & 1 if p < nbits else 0)
            s["pos"] = p + 1
        if s["pos"] >= nbits:
            s["TALK"] = s["SPEN"] = 0
        return v

    def empty():
        return s["pos"] >= nbits

    def parse():
        s["zpar"] = s["uvz"] = 0
        if empty():
            return
        s["ne"] = bits(4)
        if empty() or s["ne"] in (0, 15):
            return
        rep = bits(1)
        s["np"] = bits(6)
        s["uvz"] = 1 if s["np"] == 0 else 0
        if empty() or rep:
            return
        for i in range(4):
            nk[i] = bits(kbits[i])
            if empty():
                return
        if s["np"] == 0:
            return
        for i in range(4, 10):
            nk[i] = bits(kbits[i])
            if empty():
                return

    def mm(a, b):
        while a > 511:
            a -= 1024
        while a < -512:
            a += 1024
        while b > 16383:
            b -= 32768
        while b < -16384:
            b += 32768
        return (a * b) >> 9

    TALKD = 0
    OLDE = OLDP = 1
    ce = cp = prev_e = 0
    ck = [0] * 10
    inhibit, sub, PC, IP, pcount, pzero, RNG = 1, 0, 0, 0, 0, 0, 0x1FFF
    u = [0] * 11
    x = [0] * 10
    out = []
    while True:
        talking = TALKD
        if talking:
            if IP == 0 and PC == 12 and sub == 1:
                parse()
                if s["ne"] == 15:
                    s["TALK"] = s["SPEN"] = 0
                nu, ns = s["np"] == 0, s["ne"] == 0
                inhibit = 1 if ((not OLDP and nu) or (OLDP and not nu) or (OLDE and not ns) or (OLDP and ns)) else 0
            elif sub == 2:
                keep = 0 if (inhibit and IP != 0) else 1
                sh = interp[IP]
                if PC == 0:
                    if IP == 0:
                        pzero = 0
                    ce = (ce + (((energy[s["ne"]] - ce) * keep) >> sh)) * (1 - s["zpar"])
                elif PC == 1:
                    cp = (cp + (((pitch[s["np"]] - cp) * keep) >> sh)) * (1 - s["zpar"])
                elif PC <= 11:
                    i = PC - 2
                    z = s["zpar"] if i < 4 else s["uvz"]
                    ck[i] = (ck[i] + (((kt[i][nk[i]] - ck[i]) * keep) >> sh)) * (1 - z)
            if OLDP:
                exc = -64 if RNG & 1 else 64
            else:
                exc = ((chirp[min(pcount, 51)] & 0xFF) ^ 0x80) - 0x80
            for _ in range(20):
                bit = ((RNG >> 12) ^ (RNG >> 3) ^ (RNG >> 2) ^ RNG) & 1
                RNG = ((RNG << 1) | bit) & 0xFFFF
            u[10] = mm(prev_e, exc << 6)
            for i in range(9, -1, -1):
                u[i] = u[i + 1] - mm(ck[i], x[i])
            for i in range(9, 0, -1):
                x[i] = x[i - 1] + mm(ck[i - 1], u[i - 1])
            x[0] = u[0]
            prev_e = ce & 0xFFFF
            v = u[0]
            while v > 16383:
                v -= 32768
            while v < -16384:
                v += 32768
            v = max(-2048, min(2047, v)) & ~0xF
            out.append((v << 4) | ((v & 0x7F0) >> 3) | ((v & 0x400) >> 10))
        sub += 1
        if sub == 2 and PC == 12:
            if talking and IP == 7 and inhibit:
                pzero = 1
            if IP == 7:
                if talking:
                    OLDE, OLDP = s["ne"] == 0, s["np"] == 0
                TALKD = s["TALK"]
                if not s["TALK"] and s["SPEN"]:
                    s["TALK"] = 1
            sub, PC, IP = 1, 0, (IP + 1) & 7
        elif sub == 3:
            sub, PC = 1, PC + 1
        if talking:
            pcount += 1
            if pcount >= cp or pzero:
                pcount = 0
            pcount &= 0x1FF
            if not TALKD:
                return out


def dump(voice, data, speed=128):
    p = subprocess.run([str(DUMP), voice, str(speed), data.hex()], capture_output=True, timeout=30)
    assert p.returncode == 0, p.stderr
    rate = int(re.search(rb"rate (\d+)", p.stderr).group(1))
    return [v for (v,) in struct.iter_unpack("<h", p.stdout)], rate


V1 = {"e": 8, "p": 20, "k": [12, 18, 8, 9, 7, 8, 6, 4, 3, 4]}
V2 = {"e": 11, "p": 33, "k": [20, 9, 11, 5, 9, 4, 8, 2, 5, 3]}
U1 = {"e": 6, "p": 0, "k": [22, 14, 6, 10]}
REP = {"e": 9, "rep": 1, "p": 25}
SIL = {"e": 0}
STREAMS = {
    "voiced": pack([V1, V1, V2, V2]),
    "unvoiced": pack([U1, U1, U1]),
    "repeat": pack([V1, REP, REP, V2]),
    "silence_between": pack([V1, V1, SIL, SIL, V2]),
    "transitions": pack([V1, U1, V2, U1, SIL, U1, V1]),
    "no_stop": pack([V1, V2, V1], stop=False),
    "cut_mid_frame": pack([V1, V2, V1], stop=False)[:-3],
    "bytes_after_stop": pack([V1, V2], tail=b"\xa5\x5a\xff\x00"),
    "stop_only": pack([]),
    "one_byte": b"\x5a",
}


def test_tables_shape():
    t = tables()
    for v in VOICES:
        c = t[v]
        assert len(c["energy"]) == 16 and len(c["pitch"]) == 64 and len(c["chirp"]) == 52 and len(c["interp"]) == 8
        assert c["kbits"] == KBITS and [len(r) for r in c["k"]] == [1 << b for b in KBITS]
        assert c["energy"][0] == 0 and c["energy"][15] == 0 and c["pitch"][0] == 0
    assert t["5220"]["pitch"] != t["5200"]["pitch"] or t["5220"]["k"] != t["5200"]["k"]


@pytest.mark.parametrize("voice", VOICES)
@pytest.mark.parametrize("name", sorted(STREAMS))
def test_samples_match_reference(voice, name):
    got, rate = dump(voice, STREAMS[name])
    assert rate == 8000 and got == reference(tables()[voice], STREAMS[name])


def test_streams_make_sound():
    c = tables()["5220"]
    for name in ("voiced", "unvoiced", "repeat", "transitions", "no_stop"):
        ref = reference(c, STREAMS[name])
        assert len(ref) >= 400 and max(abs(v) for v in ref) > 1000, name
    assert len(reference(c, STREAMS["bytes_after_stop"])) == len(reference(c, pack([V1, V2])))


def test_same_request_same_samples():
    assert dump("5220", STREAMS["transitions"])[0] == dump("5220", STREAMS["transitions"])[0]


@pytest.mark.parametrize("speed,rate", [(0, 4000), (128, 8000), (255, 15914)])
def test_rate_from_speed(speed, rate):
    got, r = dump("5220", STREAMS["voiced"], speed)
    assert r == rate and got == reference(tables()["5220"], STREAMS["voiced"])


def test_unknown_voice_fails():
    assert subprocess.run([str(DUMP), "5100", "128", "5a"], capture_output=True).returncode == 1


def test_list_voices(d):
    c = Client(d.sock)
    assert c.req(SELECT, b"\x04")[0] == OK
    assert list_all(c, 0)[0] == VOICES
    assert list_all(c, 1)[0] == []


def test_allophone_names_refused(d):
    c = Client(d.sock)
    assert c.req(SELECT, b"\x04")[0] == OK
    assert c.req(PHONEME, b"\xffHH1 EH")[0] == INVALID
    assert c.req(PHONEME, b"\xfe")[0] == OK


TALKIE = env_dir("TALKIE_DIR")


def test_env_dir_is_none_for_a_missing_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("JL_DIR", str(tmp_path / "none"))
    assert env_dir("JL_DIR") is None
    monkeypatch.setenv("JL_DIR", str(tmp_path))
    assert env_dir("JL_DIR") == str(tmp_path)
    monkeypatch.delenv("JL_DIR")
    assert env_dir("JL_DIR") is None


def talkie_words():
    for f in sorted(Path(TALKIE).rglob("*.ino")):
        text = f.read_text(errors="replace")
        for name, body in re.findall(r"uint8_t\s+(\w+)\s*\[\]\s*PROGMEM\s*=\s*\{([^}]*)\}", text):
            data = bytes(int(h, 16) for h in re.findall(r"0x[0-9A-Fa-f]{1,2}", body))
            if len(data) <= 1024:
                yield f.stem, name, data


@pytest.mark.skipif(not TALKIE, reason="TALKIE_DIR not set or not a folder")
def test_talkie_words_match_reference():
    seen = {}
    for sketch, name, data in talkie_words():
        n = seen.get(sketch, 0)
        if n >= 3:
            continue
        seen[sketch] = n + 1
        for voice in VOICES:
            assert dump(voice, data)[0] == reference(tables()[voice], data), (sketch, name, voice)
    assert len(seen) >= 5


def reaches_stop(data):
    """Walk frames (bits taken low bit first, fields MSB first); True on a stop frame."""
    bits = [(b >> i) & 1 for b in data for i in range(8)]
    pos = 0

    def field(n):
        nonlocal pos
        if pos + n > len(bits):
            return None
        v = 0
        for b in bits[pos:pos + n]:
            v = v << 1 | b
        pos += n
        return v

    while True:
        energy = field(4)
        if energy is None:
            return False
        if energy == 15:
            return True
        if energy == 0:
            continue
        rep, pitch = field(1), field(6)
        if pitch is None:
            return False
        if rep:
            continue
        widths = (5, 5, 4, 4) + ((4, 4, 4, 3, 3, 3) if pitch else ())
        for w in widths:
            if field(w) is None:
                return False


@pytest.mark.skipif(not TALKIE, reason="TALKIE_DIR not set or not a folder")
def test_talkie_words_reach_a_stop_frame():
    count = 0
    for sketch, name, data in talkie_words():
        assert reaches_stop(data), (sketch, name)
        count += 1
    assert count > 0


PITCH, VOLUME, UNASSIGNED = 1, 5, 3
LONG = pack([V1, V2] * 30)


def sel4(d):
    c = Client(d.sock)
    assert c.req(SELECT, b"\x04")[0] == OK
    return c


def want_frames(voice, data, rate=8000):
    return len(reference(tables()[voice], data)) * 44100 / rate


def test_hello_lists_engine(d):
    assert Client(d.sock).req(HELLO, HELLO_REQ)[1][3] & 0x10


def test_speaks(d):
    c = sel4(d)
    wait_done(c, c.req(PHONEME, STREAMS["voiced"])[1][0], 10)
    assert abs(frames_in(d.file_out) - want_frames("5220", STREAMS["voiced"])) < 100 and peak(d.file_out) > 1000


def test_text_is_invalid(d):
    assert sel4(d).req(SPEAK, b"hello")[0] == INVALID


def test_voices(d):
    c = sel4(d)
    assert c.req(VOICE, b"5200")[0] == OK and c.req(VOICE, b"5220")[0] == OK
    assert c.req(VOICE, b"5100")[0] == INVALID and c.req(VOICE, b"en")[0] == INVALID


def test_voice_changes_the_sound(tmp_path):
    out = []
    for i, v in enumerate([b"5220", b"5200"]):
        (tmp_path / str(i)).mkdir()
        d = start_daemon(tmp_path / str(i))
        c = sel4(d)
        assert c.req(VOICE, v)[0] == OK
        wait_done(c, c.req(PHONEME, STREAMS["voiced"])[1][0], 10)
        out.append(samples(d.file_out))
    assert out[0] != out[1]


def test_pitch_and_speed_are_one_value(d):
    c = sel4(d)
    assert d.session_dump(c)["param"] == [0, 128, 128, 0, 0, 255]
    assert c.req(PARAM, bytes([PARAM_SPEED, 40]))[0] == OK
    assert d.session_dump(c)["param"][1:3] == [40, 40]
    assert c.req(PARAM, bytes([PITCH, 200]))[0] == OK
    assert d.session_dump(c)["param"][1:3] == [200, 200]
    assert c.req(PARAM, bytes([VOLUME, 100]))[0] == OK and c.req(PARAM, bytes([UNASSIGNED, 1]))[0] == INVALID


@pytest.mark.parametrize("speed,rate", [(0, 4000), (255, 15914)])
def test_length_follows_rate(d, speed, rate):
    c = sel4(d)
    assert c.req(PARAM, bytes([PARAM_SPEED, speed]))[0] == OK
    wait_done(c, c.req(PHONEME, STREAMS["voiced"])[1][0], 10)
    assert abs(frames_in(d.file_out) - want_frames("5220", STREAMS["voiced"], rate)) < 100


@pytest.mark.parametrize("name", ["one_byte", "stop_only", "cut_mid_frame"])
def test_short_or_broken_streams_finish(d, name):
    c = sel4(d)
    st, p = c.req(PHONEME, STREAMS[name])
    assert st == OK
    wait_done(c, p[0], 5)
    assert c.req(HELLO, HELLO_REQ)[0] == OK
    n = frames_in(d.file_out) if os.path.exists(d.file_out) else 0
    assert abs(n - want_frames("5220", STREAMS[name])) < 100


def test_empty_payload_invalid(d):
    assert sel4(d).req(PHONEME, b"")[0] == INVALID


def test_stop_ends_a_long_stream(tmp_path):
    d = start_daemon(tmp_path, pace=1)          # real time: 8 jobs of about 1.5 s each
    c = sel4(d)
    for _ in range(8):
        assert c.req(PHONEME, LONG)[0] == OK
    assert c.req(STOP)[0] == OK
    wait_until(lambda: c.req(STATUS)[1][:2] == bytes([0, 0]), 1.0)
    assert frames_in(d.file_out) < 2 * 44100
