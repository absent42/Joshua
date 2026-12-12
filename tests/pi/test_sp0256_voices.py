# SPDX-License-Identifier: GPL-3.0-or-later
"""Engine 3 voices and the request-check order."""
import math
import re
import struct
import subprocess
import zlib

import pytest

from daemon import *  # noqa: F401,F403 - constants, helpers and the d / reap_daemons fixtures

CTS, AL2, SP012, CURRAH = "cts256a.bin", "al2.bin", "sp0256-012.bin", "currah.rom"
HELLO_CODES = bytes.fromhex("1b072d35")
SPV_DUMP = ROOT / "build" / "pi-host" / "spvoice_dump"
OUT_RATE = 44100
# CRC-32 of the test engine's file_out for the request in test_other_engines_gain_unchanged,
# taken from the daemon before engine gain existed.
TEST_ENGINE_CRC = 0xC2A5C8C2


def boot(tmp_path, *roms):
    """Daemon with the named real ROMs in its rom_dir, and a session on engine 3."""
    rd = tmp_path / "roms"
    rd.mkdir(parents=True)
    if roms:
        real_roms(rd, *roms)
    d = start_daemon(tmp_path, rom_dir=rd)
    c = Client(d.sock)
    assert c.req(SELECT, b"\x03")[0] == OK
    return d, c, rd


def test_voice_table_and_empty(tmp_path):
    d, c, _ = boot(tmp_path)
    wait_done(c, c.req(PHONEME, HELLO_CODES)[1][0], 10)
    one = frames_in(d.file_out)
    assert one > 0
    assert c.req(VOICE, b"table")[0] == OK
    wait_done(c, c.req(PHONEME, HELLO_CODES)[1][0], 10)
    assert frames_in(d.file_out) == 2 * one


def test_voice_unknown(tmp_path):
    d, c, _ = boot(tmp_path)
    assert c.req(VOICE, b"nope")[0] == INVALID


def test_voice_needs_rom(tmp_path):
    d, c, _ = boot(tmp_path)
    for v in (b"al2", b"012", b"currah"):
        assert c.req(VOICE, v)[0] == NOROM


def test_text_no_rom(tmp_path):
    d, c, _ = boot(tmp_path)
    assert c.req(SPEAK, b"hello")[0] == NOROM
    assert c.req(SPEAK, b"he\x01llo")[0] == NOROM


def test_table_codes(tmp_path):
    d, c, _ = boot(tmp_path)
    assert c.req(PHONEME, bytes([92]))[0] == OK
    assert c.req(PHONEME, bytes([93]))[0] == INVALID
    assert c.req(PHONEME, b"")[0] == INVALID


def test_other_engines_unchanged(tmp_path):
    d, c, _ = boot(tmp_path)
    assert c.req(SELECT, b"\x04")[0] == OK
    assert c.req(VOICE, b"5200")[0] == OK
    assert c.req(VOICE, b"nope")[0] == INVALID
    # engine 0 (eSpeak) is absent in this build; the test engine takes the same path
    assert c.req(SELECT, b"\x07")[0] == OK
    assert c.req(SPEAK, b"he\x01llo")[0] == INVALID


def test_list_without_roms(tmp_path):
    d, c, _ = boot(tmp_path)
    assert list_all(c, 0)[0] == ["table"]
    assert list_all(c, 1)[0] == []


@needs_roms
def test_list_follows_roms(tmp_path):
    d, c, rd = boot(tmp_path, SP012)
    assert list_all(c, 0)[0] == ["table", "012"]
    real_roms(rd, AL2, CURRAH)
    assert c.req(ROMS)[0] == OK
    assert list_all(c, 0)[0] == ["table", "al2", "012", "currah"]


@needs_roms
def test_voice_ok_with_roms(tmp_path):
    d, c, _ = boot(tmp_path, AL2, SP012, CURRAH)
    for v in (b"al2", b"012", b"currah"):
        assert c.req(VOICE, v)[0] == OK


@needs_roms
def test_currah_needs_both(tmp_path):
    d, c, _ = boot(tmp_path / "a", CURRAH)
    assert c.req(VOICE, b"currah")[0] == NOROM
    d, c, _ = boot(tmp_path / "b", AL2)
    assert c.req(VOICE, b"currah")[0] == NOROM


@needs_roms
def test_order_rows(tmp_path):
    d, c, rd = boot(tmp_path, AL2, SP012)
    assert c.req(VOICE, b"012")[0] == OK
    assert c.req(SPEAK, b"hello")[0] == NOROM
    real_roms(rd, CTS)
    assert c.req(ROMS)[0] == OK
    assert c.req(SPEAK, b"hello")[0] == INVALID
    assert c.req(VOICE, b"al2")[0] == OK
    assert c.req(PHONEME, bytes([70]))[0] == INVALID
    (rd / AL2).unlink()
    assert c.req(ROMS)[0] == OK
    assert c.req(PHONEME, bytes([70]))[0] == NOROM
    assert c.req(PHONEME, bytes([5]))[0] == NOROM


@needs_roms
def test_text_payload_checks(tmp_path):
    d, c, _ = boot(tmp_path, CTS, AL2)
    for v in (b"table", b"al2"):
        assert c.req(VOICE, v)[0] == OK
        assert c.req(SPEAK, b"he\x01llo")[0] == INVALID
        assert c.req(SPEAK, b"")[0] == INVALID


@needs_roms
def test_currah_text_without_cts(tmp_path):
    d, c, _ = boot(tmp_path, AL2, CURRAH)
    assert c.req(VOICE, b"currah")[0] == OK
    assert c.req(SPEAK, b"hello")[0] == OK


@needs_roms
def test_ranges(tmp_path):
    d, c, _ = boot(tmp_path, AL2, SP012, CURRAH)
    assert c.req(VOICE, b"al2")[0] == OK
    assert c.req(PHONEME, bytes([63]))[0] == OK
    assert c.req(PHONEME, bytes([64]))[0] == INVALID
    assert c.req(VOICE, b"012")[0] == OK
    assert c.req(PHONEME, bytes([0]))[0] == INVALID
    assert c.req(PHONEME, bytes([1]))[0] == OK
    assert c.req(PHONEME, bytes([42]))[0] == OK
    assert c.req(PHONEME, bytes([43]))[0] == INVALID
    assert c.req(VOICE, b"currah")[0] == OK
    assert c.req(PHONEME, bytes([0x7F]))[0] == OK
    assert c.req(PHONEME, bytes([0x80]))[0] == INVALID


def spoken(tmp_path, data, *roms, voice=None):
    """Output file bytes of one PHONEME on a fresh daemon."""
    d, c, _ = boot(tmp_path, *roms)
    if voice:
        assert c.req(VOICE, voice)[0] == OK
    st, p = c.req(PHONEME, data)
    assert st == OK
    wait_done(c, p[0], 10)
    return Path(d.file_out).read_bytes()


def test_names_equal_codes(tmp_path):
    names = spoken(tmp_path / "a", b"\xffHH1 EH LL OW")
    assert len(names) > 0 and names == spoken(tmp_path / "b", HELLO_CODES)


def test_names_case_and_numbers(tmp_path):
    names = spoken(tmp_path / "a", b"\xff hh1  eh 45 #forty 92 ")
    assert names == spoken(tmp_path / "b", bytes([0x1B, 0x07, 0x2D, 0x55, 0x5C]))
    assert spoken(tmp_path / "c", b"\xff92 #FORTY") == spoken(tmp_path / "d", b"\x5c\x55")


def test_names_unknown_invalid(tmp_path):
    d, c, _ = boot(tmp_path)
    for data in (b"\xffHH1 XX", b"\xff#ZERO", b"\xff93", b"\xff", b"\xff   ", b"\xff#",
                 b"\xffHH1\x00", b"\xff092x", b"\xffHH12"):
        assert c.req(PHONEME, data)[0] == INVALID, data


@needs_roms
def test_names_refused_by_currah_and_012(tmp_path):
    d, c, _ = boot(tmp_path, AL2, SP012, CURRAH)
    for v in (b"currah", b"012"):
        assert c.req(VOICE, v)[0] == OK
        assert c.req(PHONEME, b"\xffPA1")[0] == INVALID


@needs_roms
def test_names_on_al2_in_range(tmp_path):
    d, c, _ = boot(tmp_path, AL2)
    assert c.req(VOICE, b"al2")[0] == OK
    assert c.req(PHONEME, b"\xffHH1 EH")[0] == OK
    assert c.req(PHONEME, b"\xff#ONE")[0] == INVALID


def to_out_rate(x, rate):
    """Linear interpolation from rate to OUT_RATE, as the daemon resamples."""
    step = rate / OUT_RATE
    out, pos, n = [], 0.0, len(x)
    while pos < n:
        i = int(pos)
        a = x[i - 1] if i else 0
        out.append(a + (x[i] - a) * (pos - i))
        pos += step
    return out


def rms(x):
    return math.sqrt(sum(v * v for v in x) / len(x))


def test_engine_gain(tmp_path):
    d, c, rd = boot(tmp_path)
    p = subprocess.run([str(SPV_DUMP), str(rd), "table", "128", "codes", HELLO_CODES.hex()],
                       capture_output=True, timeout=60)
    assert p.returncode == 0, p.stderr
    rate = int(re.search(rb"rate (\d+)", p.stderr).group(1))
    dump = [s for (s,) in struct.iter_unpack("<h", p.stdout)]
    ref = rms(to_out_rate(dump, rate))

    wait_done(c, c.req(PHONEME, HELLO_CODES)[1][0], 10)
    full = samples(d.file_out)[0::2]
    assert 30000 <= max(abs(s) for s in full) <= 32767
    assert -32767 <= min(full)
    assert 24576 < max(full) <= 32767
    assert min(full) < -24576
    # measured 1.81: the limiter holds this word's peaks
    assert 1.75 <= rms(full) / ref <= 2.0, rms(full) / ref

    assert c.req(PARAM, b"\x05\x40")[0] == OK  # volume 64
    wait_done(c, c.req(PHONEME, HELLO_CODES)[1][0], 10)
    low = samples(d.file_out)[0::2][len(full):]
    assert len(low) == len(full)
    assert 1.95 <= rms(low) / (ref * 64 / 255) <= 2.05, rms(low) / (ref * 64 / 255)


@needs_roms
def test_gain_012(tmp_path):
    d, c, rd = boot(tmp_path, SP012)
    assert c.req(VOICE, b"012")[0] == OK
    p = subprocess.run([str(SPV_DUMP), str(rd), "012", "128", "codes", "06"],
                       capture_output=True, timeout=60)
    assert p.returncode == 0, p.stderr
    rate = int(re.search(rb"rate (\d+)", p.stderr).group(1))
    dump = [s for (s,) in struct.iter_unpack("<h", p.stdout)]
    ref = rms(to_out_rate(dump, rate))

    assert c.req(PARAM, b"\x05\x40")[0] == OK  # volume 64
    wait_done(c, c.req(PHONEME, b"\x06")[1][0], 10)
    low = samples(d.file_out)[0::2]
    assert 1.22 <= rms(low) / (ref * 64 / 255) <= 1.28, rms(low) / (ref * 64 / 255)

    assert c.req(PARAM, b"\x05\xff")[0] == OK  # volume 255
    wait_done(c, c.req(PHONEME, b"\x06")[1][0], 10)
    full = samples(d.file_out)[0::2][len(low):]
    # peak follows 1.25x through the soft limit (knee 24576, span 8191)
    want = max(abs(v) for v in to_out_rate(dump, rate)) * 1.25
    if want > 24576:
        want = 24576 + 8191 * (want - 24576) / (want - 24576 + 8191)
    peak = max(abs(s) for s in full)
    assert 0.97 <= peak / want <= 1.03, (peak, want)


def test_other_engines_gain_unchanged(tmp_path):
    d = start_daemon(tmp_path)
    c = sel7(d)
    assert c.req(PARAM, b"\x05\xc8")[0] == OK  # volume 200
    st, p = c.req(SPEAK, b"abc")
    assert st == OK
    wait_done(c, p[0], 10)
    crc = zlib.crc32(Path(d.file_out).read_bytes())
    assert crc == TEST_ENGINE_CRC, "%08x" % crc
