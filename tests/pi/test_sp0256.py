# SPDX-License-Identifier: GPL-3.0-or-later
import os
import re
import time
import struct
import subprocess

import pytest

from daemon import *  # noqa: F401,F403 - constants, helpers and the d / reap_daemons fixtures

TABLE = ROOT / "pi" / "src" / "sp0256_al.h"
DUMP = ROOT / "build" / "pi-host" / "sp0256_dump"
OY, SS, PA3, ONE = 5, 55, 2, 64
HELLO_CODES = [27, 7, 45, 53]           # HH1 EH LL OW


def table():
    text = TABLE.read_text()
    rows = re.findall(r"\{\s*(\d+),\s*(\d+),\s*(\d+),\s*\{([^}]*)\},\s*\{([^}]*)\}\}", text)
    s16 = lambda t: [(int(x, 16) ^ 0x8000) - 0x8000 for x in t.split(",")]
    voice = [(int(n), int(t), int(v), s16(a), s16(b)) for n, t, v, a, b in rows]
    body = text[text.index("al_ptr[]"):]
    ptr = [int(x) for x in re.findall(r"^\s*(\d+)(?:,|\};)?\s*(?://.*)?$", body, re.M)]
    return voice, ptr


def reference(codes):
    voice, ptr = table()
    out, rnd, idl = [], 1, 0
    for al in codes:
        dly = [[0] * 6, [0] * 6]
        i, stp = ptr[al], ptr[al + 1] - ptr[al]
        ncy, tim, vol, fa, fb = voice[i]
        cyc, cnt = ncy, tim or 64
        while True:
            if tim == 0:
                v, lsb = vol, rnd & 1
                rnd >>= 1
                if lsb:
                    rnd ^= 0x4001
                    v = -v
            elif cnt == tim:
                v = vol
            else:
                v = 0
            for k in range(6):
                v += ((fa[k] * dly[idl][k]) >> 8) + ((fb[k] * dly[1 - idl][k]) >> 9)
                dly[1 - idl][k] = v
            idl = 1 - idl
            out.append(max(-2047, min(2047, v)) * 16)
            cnt -= 1
            if cnt == 0:
                cyc -= 1
                if cyc == 0:
                    stp -= 1
                    if stp == 0:
                        break
                    i += 1
                    ncy, tim, vol, fa, fb = voice[i]
                    cyc = ncy
                cnt = tim or 64
    return out


def dump(codes, speed=128):
    p = subprocess.run([str(DUMP), str(speed), bytes(codes).hex()], capture_output=True, timeout=30)
    assert p.returncode == 0, p.stderr
    rate = int(re.search(rb"rate (\d+)", p.stderr).group(1))
    return [s for (s,) in struct.iter_unpack("<h", p.stdout)], rate


def test_table_shape():
    voice, ptr = table()
    assert len(ptr) == 94 and ptr[0] == 0 and ptr[-1] == len(voice)
    assert all(b > a for a, b in zip(ptr, ptr[1:]))
    assert voice[ptr[SS]][1] == 0 and voice[ptr[OY]][1] != 0 and voice[ptr[PA3]][2] == 0


@pytest.mark.parametrize("codes", [[OY], [SS], [PA3], [ONE], HELLO_CODES, [SS, SS], [92]])
def test_samples_match_reference(codes):
    got, rate = dump(codes)
    assert rate == 10000 and got == reference(codes)


def test_same_request_same_samples():
    assert dump([SS, OY])[0] == dump([SS, OY])[0]


@pytest.mark.parametrize("speed,rate", [(0, 5000), (128, 10000), (255, 19892)])
def test_rate_from_speed(speed, rate):
    got, r = dump([OY], speed)
    assert r == rate and got == reference([OY])


PITCH = 1
VOLUME, UNASSIGNED = 5, 3


def sel3(d):
    c = Client(d.sock)
    assert c.req(SELECT, b"\x03")[0] == OK
    return c


def test_hello_lists_engine(d):
    assert Client(d.sock).req(HELLO, HELLO_REQ)[1][3] & 0x08


def test_speaks(d):
    c = sel3(d)
    wait_done(c, c.req(PHONEME, bytes(HELLO_CODES))[1][0], 10)
    want = len(reference(HELLO_CODES)) * 44100 / 10000
    assert abs(frames_in(d.file_out) - want) < 100 and peak(d.file_out) > 1000


@pytest.mark.parametrize("payload", [b"\x5d", b"\xff", bytes([OY, 93, OY]), b""])
def test_bad_codes_invalid(d, payload):
    c = sel3(d)
    assert c.req(PHONEME, payload)[0] == INVALID and c.req(STATUS)[1][1] == 0
    time.sleep(0.2)
    assert not os.path.exists(d.file_out) and not d.log_has("audio open")


def test_text_is_norom(d):
    assert sel3(d).req(SPEAK, b"hello")[0] == NOROM


def test_pitch_and_speed_are_one_value(d):
    c = sel3(d)
    o = sel7(d)
    assert d.session_dump(c)["param"] == [0, 128, 128, 0, 0, 255]
    assert c.req(PARAM, bytes([PARAM_SPEED, 40]))[0] == OK
    assert d.session_dump(c)["param"][1:3] == [40, 40]
    assert c.req(PARAM, bytes([PITCH, 200]))[0] == OK
    assert d.session_dump(c)["param"][1:3] == [200, 200]
    assert c.req(PARAM, b"\x00\x00")[0] == OK
    assert d.session_dump(c)["param"][1:3] == [128, 128]
    assert o.req(PARAM, bytes([PARAM_SPEED, 9]))[0] == OK
    assert d.session_dump(o)["param"][1:3] == [128, 9]


def test_other_settings(d):
    c = sel3(d)
    assert c.req(PARAM, bytes([VOLUME, 100]))[0] == OK
    assert c.req(PARAM, bytes([UNASSIGNED, 1]))[0] == INVALID and c.req(VOICE, b"en")[0] == INVALID


@pytest.mark.parametrize("speed,rate", [(0, 5000), (255, 19892)])
def test_length_follows_rate(d, speed, rate):
    c = sel3(d)
    assert c.req(PARAM, bytes([PARAM_SPEED, speed]))[0] == OK
    wait_done(c, c.req(PHONEME, bytes(HELLO_CODES))[1][0], 10)
    want = len(reference(HELLO_CODES)) * 44100 / rate
    assert abs(frames_in(d.file_out) - want) < 100


def test_stop_ends_a_long_sequence(tmp_path):
    d = start_daemon(tmp_path, pace=1)          # real time: 1000 x PA5 is about 198 s
    c = sel3(d)
    assert c.req(PHONEME, b"\x04" * 1000)[0] == OK
    assert c.req(STOP)[0] == OK
    wait_until(lambda: c.req(STATUS)[1][:2] == bytes([0, 0]), 1.0)
