# SPDX-License-Identifier: GPL-3.0-or-later
"""Exact SP0256 (voices al2 and 012) against the reference emulator's output."""
import array
import math
import os
import shutil
import subprocess
import time
import zlib

import pytest

from daemon import *  # noqa: F401,F403 - constants, helpers and the d / reap_daemons fixtures

DUMP = ROOT / "build" / "pi-host" / "spvoice_dump"
AL2, SP012 = "al2.bin", "sp0256-012.bin"
AL2_REV = "sp0256a-al2.bin"
HELLO_CODES = "1b072d35"

# Sample count and CRC-32 of the reference output (S16LE, untrimmed) per input.
AL2_REF = {
    "00": (65, 0xd85e3f02),
    "01": (257, 0x8650d618),
    "02": (449, 0x9539ae8e),
    "03": (961, 0x161d3194),
    "04": (1985, 0xa0cfcc8d),
    "05": (2913, 0x8ac06e1e),
    "06": (1730, 0xce6c3433),
    "07": (547, 0x90909343),
    "08": (769, 0xa16dda9b),
    "09": (1473, 0xc3621bb2),
    "0a": (985, 0x3ad48fa0),
    "0b": (1730, 0x58210b24),
    "0c": (456, 0xccacbe4b),
    "0d": (961, 0x59b3f8c3),
    "0e": (1275, 0xb65e6c3d),
    "0f": (547, 0x7c377300),
    "10": (1821, 0x477840eb),
    "11": (769, 0x24ac1218),
    "12": (1366, 0x2e8594fd),
    "13": (1730, 0x885e490f),
    "14": (2003, 0x11d0f72d),
    "15": (456, 0x24c98ffc),
    "16": (638, 0xf380ad3d),
    "17": (729, 0x7b4e99f0),
    "18": (638, 0x0f9c983a),
    "19": (1275, 0x301f7826),
    "1a": (820, 0x84dadf1f),
    "1b": (897, 0x0beed2c2),
    "1c": (365, 0xe54be5d8),
    "1d": (1281, 0x35277a81),
    "1e": (729, 0xf2d46a0b),
    "1f": (1730, 0xbb036c4d),
    "20": (2549, 0x870c5b44),
    "21": (722, 0xdb4ea9b6),
    "22": (1106, 0xd30cf53c),
    "23": (1275, 0x555178fd),
    "24": (722, 0x98535a5f),
    "25": (1985, 0x06856f38),
    "26": (1342, 0x7a6230a4),
    "27": (820, 0xe1de850e),
    "28": (1089, 0xe152cabf),
    "29": (1345, 0x1af2d740),
    "2a": (1153, 0xb6cca2a0),
    "2b": (1487, 0x77480f55),
    "2c": (2003, 0x51079f27),
    "2d": (820, 0x5e9a047c),
    "2e": (1457, 0x30644e4d),
    "2f": (2458, 0xcd2b077b),
    "30": (1453, 0xca986020),
    "31": (911, 0x142995c4),
    "32": (1473, 0x7432c8b1),
    "33": (1093, 0x334c3b52),
    "34": (2094, 0xdc34089a),
    "35": (1730, 0x58fff69b),
    "36": (1821, 0xa0ef7d37),
    "37": (641, 0xf24ce192),
    "38": (1366, 0x35fff672),
    "39": (1261, 0xf408295e),
    "3a": (2367, 0x6b211ec0),
    "3b": (2003, 0x987350e9),
    "3c": (2458, 0x3b13e808),
    "3d": (695, 0x1bc83c76),
    "3e": (1366, 0xf10354c7),
    "3f": (503, 0x4aade60e),
    "1b072d35": (3991, 0x2ef5e285),
    "2a0f10": (3519, 0x8914d083),
}
SP012_REF = {
    "01": (9857, 0x99bc5f73),
    "02": (4929, 0x2f941af4),
    "03": (1985, 0xa0cfcc8d),
    "04": (961, 0x161d3194),
    "05": (449, 0x9539ae8e),
    "06": (18619, 0x4492b7c7),
    "07": (4504, 0xacd22583),
    "08": (3715, 0xc4c5fece),
    "09": (4031, 0x80037433),
    "0a": (5204, 0x74d8052e),
    "0b": (5397, 0xeda3adc8),
    "0c": (6294, 0x9dce2cb3),
    "0d": (4127, 0x5847c199),
    "0e": (4683, 0x37e54070),
    "0f": (2890, 0x7afed266),
    "10": (4235, 0x8b627a6a),
    "11": (4043, 0x8d1b0108),
    "12": (5296, 0xc702741a),
    "13": (5115, 0x39c319cb),
    "14": (8204, 0x8f57ddbb),
    "15": (8575, 0x89b83e32),
    "16": (8532, 0x13a2c06b),
    "17": (9286, 0x2fe6143a),
    "18": (8939, 0x177306ee),
    "19": (6833, 0x727410c3),
    "1a": (8434, 0x31f4db43),
    "1b": (5228, 0xc0256dcd),
    "1c": (5419, 0x72214956),
    "1d": (6686, 0xd6fac4ef),
    "1e": (6323, 0x62a2b36d),
    "1f": (7397, 0xbd39498d),
    "20": (7050, 0x87ed883e),
    "21": (4496, 0x1f2b2ef6),
    "22": (6545, 0xa4723f88),
    "23": (4534, 0xd4db4bf0),
    "24": (7094, 0x876a1ee6),
    "25": (4264, 0xf80f8fb4),
    "26": (2375, 0xb4ac98ee),
    "27": (3521, 0x80a88899),
    "28": (3693, 0xd80eca72),
    "29": (3861, 0xee50b09a),
    "2a": (3112, 0xab2368fd),
}


def run_dump(romdir, voice, hexcodes, speed=128, env_extra=None):
    env = dict(os.environ)
    env.update(env_extra or {})
    p = subprocess.run([str(DUMP), str(romdir), voice, str(speed), "codes", hexcodes],
                       capture_output=True, timeout=60, env=env)
    return p


def dump(voice, hexcodes, speed=128):
    p = run_dump(ROM_DIR, voice, hexcodes, speed)
    assert p.returncode == 0, p.stderr
    return p.stdout, p.stderr


def pcm(data):
    a = array.array("h")
    a.frombytes(data)
    return a


def rms(a):
    return math.sqrt(sum(x * x for x in a) / len(a))


@needs_roms
@pytest.mark.parametrize("code", sorted(AL2_REF))
def test_al2_matches_reference(code):
    out, _ = dump("al2", code)
    n, crc = AL2_REF[code]
    assert (len(out) // 2, zlib.crc32(out)) == (n, crc)


@needs_roms
@pytest.mark.parametrize("code", sorted(SP012_REF))
def test_012_matches_reference(code):
    out, _ = dump("012", code)
    n, crc = SP012_REF[code]
    assert (len(out) // 2, zlib.crc32(out)) == (n, crc)


@needs_roms
def test_either_bit_order(tmp_path):
    shutil.copyfile(os.path.join(ROM_DIR, AL2_REV), tmp_path / AL2_REV)
    p = run_dump(tmp_path, "al2", HELLO_CODES)
    assert p.returncode == 0, p.stderr
    ref, _ = dump("al2", HELLO_CODES)
    assert p.stdout == ref
    assert (len(p.stdout) // 2, zlib.crc32(p.stdout)) == AL2_REF[HELLO_CODES]


@needs_roms
def test_levels_agree():
    ex = pcm(dump("al2", HELLO_CODES)[0])
    tb = pcm(dump("table", HELLO_CODES)[0])
    assert abs(len(ex) - len(tb)) <= 1  # the chip's halt check adds one sample
    db = 20 * math.log10(rms(ex) / rms(tb))
    assert abs(db) <= 1.0, db


@needs_roms
def test_rate_follows_speed():
    rates = [dump("al2", "1b", speed)[1].decode().split()[-1] for speed in (0, 128, 255)]
    assert rates == ["5000", "10000", "19892"]


@needs_roms
def test_guard():
    p = run_dump(ROM_DIR, "012", "06", env_extra={"JOSHUA_SPX_GUARD": "100"})
    assert p.returncode == 1, p.stderr
    assert b"no progress after 100 samples" in p.stderr


def boot(tmp_path, *roms, **config):
    rd = tmp_path / "roms"
    rd.mkdir(parents=True)
    real_roms(rd, *roms)
    d = start_daemon(tmp_path, rom_dir=rd, **config)
    c = Client(d.sock)
    assert c.req(SELECT, b"\x03")[0] == OK
    return d, c, rd


@needs_roms
def test_guard_in_daemon(tmp_path, monkeypatch):
    monkeypatch.setenv("JOSHUA_SPX_GUARD", "100")
    d, c, _ = boot(tmp_path, SP012)
    assert c.req(VOICE, b"012")[0] == OK
    st, p = c.req(PHONEME, b"\x06")
    assert st == OK
    wait_done(c, p[0], 10)
    assert c.req(HELLO, HELLO_REQ)[0] == OK and d.log_has("no progress after 100 samples")


@needs_roms
def test_daemon_al2_and_012(tmp_path):
    d, c, _ = boot(tmp_path, AL2, SP012)
    assert c.req(VOICE, b"al2")[0] == OK
    wait_done(c, c.req(PHONEME, bytes.fromhex(HELLO_CODES))[1][0], 10)
    n1 = len(samples(d.file_out))
    assert n1 > 0 and any(samples(d.file_out))
    assert c.req(VOICE, b"012")[0] == OK
    wait_done(c, c.req(PHONEME, b"\x06")[1][0], 10)
    s = samples(d.file_out)
    assert len(s) > n1 and any(s[n1:])


@needs_roms
def test_rom_removed_mid_queue(tmp_path):
    d, c, rd = boot(tmp_path, SP012, pace=1)  # each job is about 1.86 s
    assert c.req(VOICE, b"012")[0] == OK
    last = None
    t_start = time.monotonic()
    for _ in range(4):
        st, p = c.req(PHONEME, b"\x06")
        assert st == OK
        last = p[0]
    time.sleep(0.3)
    assert not ticket_done(c.req(STATUS)[1][4], last)
    (rd / SP012).unlink()
    t0 = time.monotonic()
    assert c.req(ROMS)[0] == OK
    assert time.monotonic() - t0 < 0.5
    wait_done(c, last, 6)
    assert time.monotonic() - t_start < 4 * 1.86 - 2
    assert d.log_has("ROM bit")
    assert d.log_has("is not held")
    assert c.req(HELLO, HELLO_REQ)[0] == OK


@needs_roms
def test_roms_while_playing(tmp_path):
    d, c, _ = boot(tmp_path, SP012, pace=1)
    assert c.req(VOICE, b"012")[0] == OK
    t = c.req(PHONEME, b"\x06")[1][0]
    wait_until(lambda: frames_in(d.file_out) > 0, 5)
    assert not ticket_done(c.req(STATUS)[1][4], t)
    t0 = time.monotonic()
    assert c.req(ROMS)[0] == OK
    assert time.monotonic() - t0 < 0.5
    assert not ticket_done(c.req(STATUS)[1][4], t)
    wait_done(c, t, 5)
    assert c.req(HELLO, HELLO_REQ)[0] == OK
