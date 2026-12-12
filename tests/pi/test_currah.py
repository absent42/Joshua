# SPDX-License-Identifier: GPL-3.0-or-later
"""Currah MicroSpeech voice: the string parser, key lookup, the CURRAH command and synthesis at
the unit's two clocks."""
import math
import json
import os
import struct
import subprocess

import pytest

from daemon import *  # noqa: F401,F403 - constants, helpers and the d / reap_daemons fixtures
from daemon import _P

CURRAH_CMD = _P["JP_CMD_CURRAH"]
CUR_PARSE, CUR_KEY = _P["JP_CURRAH_PARSE"], _P["JP_CURRAH_KEY"]
CUR_OK, CUR_BAD, CUR_LONG = _P["JP_CURRAH_OK"], _P["JP_CURRAH_BAD"], _P["JP_CURRAH_LONG"]
CUR_MAX = _P["JP_CURRAH_MAX"]

CURRAH_DUMP = ROOT / "build" / "pi-host" / "currah_dump"
SPV_DUMP = ROOT / "build" / "pi-host" / "spvoice_dump"
CTS, AL2, SP012, CURRAH = "cts256a.bin", "al2.bin", "sp0256-012.bin", "currah.rom"

# Made-up table image: invented keys and values at the offsets the parser reads.
LETTERS = "ZYWVUTSRPONMLKJIHGFEDCBA"  # key entries 0 to 23, reverse alphabetical, no Q or X
SUMS = [0x42, 0x5E, 0x80, 0x5C, 0x42] + list(range(0x90, 0x90 + 22))  # key entries 27 to 53
LAST = {"B": 0x37, "Z": 0x38, "J": 0x39, "L": 0x3A, "N": 0x3B,
        "A": 0x3C, "V": 0x3D, "E": 0x3E, "F": 0x3F}


def code(ch):
    return ord(ch.upper()) - 0x20


# Key map at 1069: 13 codes, then their replacements.
MAP_FROM = [0x09, 0xA5] + list(range(0xE0, 0xEB))
MAP_TO = [0x08, 0x41] + [0xF0] * 11
# Key table at 1095: a lead byte with bit 7, then code, allophones, last with bit 7; code 0 ends.
KEY_ENTRY = {0x80: [0x05, 0x86], 0x08: [0x8B], 0x41: [0x11, 0x22, 0xB3]}
KEY_TABLE = bytes([0xFF] + [b for k, v in KEY_ENTRY.items() for b in [k] + v] + [0x00])


def made_up_image():
    img = bytearray(2048)
    keys = [code(c) for c in LETTERS] + [0x0C, 0x07, 0x00] + SUMS
    assert len(keys) == 54
    img[0x03AF:0x03AF + 54] = bytes(keys)
    img[0x03E5:0x03E5 + 54] = bytes(range(1, 55))
    img[0x041B:0x041B + 9] = bytes(code(c) for c in LAST)
    img[0x0424:0x0424 + 9] = bytes(LAST.values())
    img[1069:1069 + 26] = bytes(MAP_FROM + MAP_TO)
    img[1095:1095 + len(KEY_TABLE)] = KEY_TABLE
    return bytes(img)


def letter_value(ch):
    return LETTERS.index(ch.upper()) + 1


def sum_value(s):
    return SUMS.index(s) + 28  # first match; entry 27 holds value 28


def hi(v, high):
    return v | 0x40 if high else v


@pytest.fixture
def rom(tmp_path):
    p = tmp_path / "made_up.rom"
    p.write_bytes(made_up_image())
    return p


def run(romfile, s):
    return subprocess.run([str(CURRAH_DUMP), str(romfile), s], capture_output=True, timeout=10)


def parse(romfile, s):
    p = run(romfile, s)
    assert p.returncode == 0, (s, p.returncode, p.stdout, p.stderr)
    return list(bytes.fromhex(p.stdout.decode()))


def refused(romfile, s):
    p = run(romfile, s)
    return p.returncode == 1 and p.stdout.decode().strip() == "error"


def test_single_characters(rom):
    low = "abcdefghijklmnoprstuvwyz"
    assert parse(rom, low) == [letter_value(c) for c in low] + [0]
    assert parse(rom, low.upper()) == [letter_value(c) | 0x40 for c in low] + [0]
    assert parse(rom, "hE") == [letter_value("h"), letter_value("e") | 0x40, 0]


def test_punctuation(rom):
    assert parse(rom, " ,'") == [27 | 0x40, 25 | 0x40, 26 | 0x40, 0]
    assert parse(rom, ".") == [0x04, 0x44, 0]
    assert parse(rom, "a.b") == [letter_value("a"), 0x04, 0x44, letter_value("b"), 0]


def test_bracket_by_sum(rom):
    assert parse(rom, "(dz)") == [sum_value(0x5E), 0]
    assert parse(rom, "(zd)") == [sum_value(0x5E), 0]
    assert parse(rom, "(DZ)") == [sum_value(0x5E) | 0x40, 0]
    assert parse(rom, "(aa)") == [sum_value(0x42), 0]  # first of two 0x42 keys
    assert parse(rom, "(ccz)") == [sum_value(0x80), 0]
    assert parse(rom, "h(dz)e") == [letter_value("h"), sum_value(0x5E), letter_value("e"), 0]


def test_bracket_last_letter_rules(rom):
    # 0x5C is also a main-table key: the last-letter rule comes first
    assert parse(rom, "(zb)") == [LAST["B"], 0]
    assert parse(rom, "(bz)") == [LAST["Z"], 0]
    assert parse(rom, "(zB)") == [LAST["B"] | 0x40, 0]
    assert parse(rom, "(Zb)") == [LAST["B"], 0]
    assert parse(rom, "(zj)") == [LAST["J"], 0]   # 0x64
    assert parse(rom, "(zl)") == [LAST["L"], 0]   # 0x66
    assert parse(rom, "(zn)") == [LAST["N"], 0]   # 0x68
    assert parse(rom, "(aav)") == [LAST["A"], 0]  # 0x78: second-last letter
    assert parse(rom, "(ava)") == [LAST["V"], 0]
    assert parse(rom, "(aVa)") == [LAST["V"] | 0x40, 0]
    assert parse(rom, "(AvA)") == [LAST["V"], 0]


def test_empty_bracket(rom):
    assert parse(rom, "()") == [0x43, 0]


def test_terminator(rom):
    for s in ("", "a", "A", ".", "()", "(dz)", "(zb)", "a b"):
        assert parse(rom, s)[-1] == 0, s


def test_errors(rom):
    for s in ("q", "x", "1", "a)b", "he(ll", "(", "(a1)", "(ab)", "(a,)", "(zzzzmm)", "(zzzzz)"):
        assert refused(rom, s), s


def test_no_read_past_end(rom):
    for s in ("he(ll", "(", "a(", "he(ll)(oo"):
        p = run(rom, s)
        assert p.returncode == 1, (s, p.returncode)
        assert p.stdout.decode().strip() == "error", s


def key(romfile, k):
    p = subprocess.run([str(CURRAH_DUMP), "-k", str(romfile), "%02x" % k],
                       capture_output=True, timeout=10)
    assert p.returncode == 0, (k, p.returncode, p.stdout, p.stderr)
    return list(bytes.fromhex(p.stdout.decode()))


def outcome(romfile, s):
    """currah_dump -e: the bytes, ("bad", N) or "long"."""
    p = subprocess.run([str(CURRAH_DUMP), "-e", str(romfile), s], capture_output=True, timeout=10)
    out = p.stdout.decode().strip()
    if out == "long" or out.startswith("bad "):
        assert p.returncode == 1, (s, p.returncode, out)
        return "long" if out == "long" else ("bad", int(out.split()[1]))
    assert p.returncode == 0, (s, p.returncode, out, p.stderr)
    return list(bytes.fromhex(out))


def test_key_entry(rom):
    assert key(rom, 0x41) == [0x11, 0x22, 0xB3]
    assert key(rom, 0x08) == [0x8B]


def test_key_fold_and_map(rom):
    assert key(rom, ord("a")) == KEY_ENTRY[0x41]
    assert key(rom, 0x09) == KEY_ENTRY[0x08]
    assert key(rom, 0x80) == key(rom, 0xA4) == KEY_ENTRY[0x80]
    assert key(rom, 0xA5) == KEY_ENTRY[0x41]


def test_key_missing(rom):
    for k in (0x42, 0x00, 0x7B, 0xFF):
        assert key(rom, k) == [], hex(k)


def test_bad_offsets(rom):
    # '?' goes after the character the parse stopped on, or on it when it is the last
    assert outcome(rom, "aqbcd") == ("bad", 2)
    assert outcome(rom, "abcq") == ("bad", 3)
    assert outcome(rom, "ab)cd") == ("bad", 3)
    assert outcome(rom, "ab)") == ("bad", 2)
    assert outcome(rom, "h(a1)e") == ("bad", 4)       # letter check
    assert outcome(rom, "he(pt)o") == ("bad", 6)      # sum not found: stops on ')'
    assert outcome(rom, "he(zzzzz)o") == ("bad", 8)   # sum over 255: stops on that letter
    assert outcome(rom, "he(ll") == ("bad", 4)        # runs off the end
    assert outcome(rom, "q") == ("bad", 0)


def test_long(rom):
    assert len(outcome(rom, "a" * (CUR_MAX - 1))) == CUR_MAX
    assert outcome(rom, "a" * CUR_MAX) == "long"
    assert outcome(rom, "a" * (CUR_MAX + 1) + "q") == "long"  # overflow comes before the error
    assert outcome(rom, "a" * CUR_MAX + "q") == ("bad", CUR_MAX)


# Design table of results from the real ROM: allophone, L low or H high.
REAL = {
    "he(ll)(oo)": "1B L, 07 L, 3E L, 35 L, 00 L",
    "HE(LL)(OO)": "1B H, 07 H, 3E H, 35 H, 00 L",
    "he(LL)(oo)": "1B L, 07 L, 3E H, 35 L, 00 L",
    "(dth)is is a test": "12 L, 0C L, 37 L, 03 H, 0C L, 37 L, 03 H, 18 L, 03 H, 11 L, 07 L, 37 L, "
                         "11 L, 00 L",
    "sp(ee)(ch)": "37 L, 09 L, 13 L, 32 L, 00 L",
    "(oo)(ee)(aa)": "35 L, 13 L, 14 L, 00 L",
    "one,two.three": "17 L, 0B L, 07 L, 04 H, 11 L, 2E L, 17 L, 04 L, 04 H, 11 L, 1B L, 27 L, "
                     "07 L, 07 L, 00 L",
    "a b": "18 L, 03 H, 1C L, 00 L",
    "a'b": "18 L, 01 H, 1C L, 00 L",
    "(ma)": "29 L, 00 L",
    "(ou)(ow)(ear)(aer)(th)(nn)(tt)(oy)(rr)": "16 L, 20 L, 3C L, 2F L, 1D L, 38 L, 0D L, 05 L, "
                                              "0E L, 00 L",
    "A": "18 H, 00 L",
    "(lL)": "3E H, 00 L",
    "(Ll)": "3E L, 00 L",
    "()": "03 H, 00 L",
}
REAL_ERRORS = ("he(zz)o", "he(ll", "a1b", "a)b", "q", "x")


def expected(row):
    out = []
    for item in row.split(","):
        h, t = item.split()
        out.append(int(h, 16) | (0x40 if t == "H" else 0))
    return out


def spv(voice, kind, arg, speed=128):
    p = subprocess.run([str(SPV_DUMP), ROM_DIR, voice, str(speed), kind, arg],
                       capture_output=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return len(p.stdout) // 2, int(p.stderr.decode().split()[-1])


@needs_roms
def test_real_strings():
    romfile = os.path.join(ROM_DIR, CURRAH)
    for s, row in REAL.items():
        assert parse(romfile, s) == expected(row), s
    for s in REAL_ERRORS:
        assert refused(romfile, s), s


# Results of the real unit's ROM, run in the ZX48 harness.
REAL_KEYS = {
    ord("A"): "94",
    ord("a"): "94",
    ord("0"): "38 3a 8d",
    ord(","): "08 17 10 98",
    0x80: "3d 27 58 28 0c a9",
    0xF5: "09 27 4c 0b 91",  # PRINT
}
REAL_BAD = {"a1bcd": 2, "abc1": 3, "he(zz)o": 6}


@needs_roms
def test_real_single_letter_bracket():
    # the bracket sum is looked up in every key, so one letter gives its own allophone
    romfile = os.path.join(ROM_DIR, CURRAH)
    assert parse(romfile, "(a)") == [0x18, 0x00]
    assert parse(romfile, "(A)") == [0x58, 0x00]
    assert parse(romfile, "(z)") == [0x2B, 0x00]
    assert parse(romfile, "h(e)y") == [0x1B, 0x07, 0x31, 0x00]
    assert parse(romfile, "(pt)") == [0x0D, 0x00]  # last-letter rule; the real table holds T


@needs_roms
def test_real_brackets():
    # the same table the real ROM is run against in tests/next/test_currah_ref.py
    romfile = os.path.join(ROM_DIR, CURRAH)
    table = json.loads((ROOT / "tests" / "currah_brackets.json").read_text())
    for s, want in table.items():
        if want is None:
            assert refused(romfile, s), s
        else:
            assert parse(romfile, s) == list(bytes.fromhex(want)), s


@needs_roms
def test_real_key_values():
    romfile = os.path.join(ROM_DIR, CURRAH)
    for k, row in REAL_KEYS.items():
        assert key(romfile, k) == list(bytes.fromhex(row)), hex(k)


@needs_roms
def test_real_bad_offsets():
    romfile = os.path.join(ROM_DIR, CURRAH)
    for s, at in REAL_BAD.items():
        assert outcome(romfile, s) == ("bad", at), s


@needs_roms
def test_upper_is_shorter():
    upper, _ = spv("currah", "text", "HE(LL)(OO)")
    lower, _ = spv("currah", "text", "he(ll)(oo)")
    assert 0 < upper < lower


@needs_roms
def test_slower_than_al2():
    n_c, rate_c = spv("currah", "text", "he(ll)(oo)")
    n_a, rate_a = spv("al2", "codes", "1b073e3500")
    ratio = (n_c / rate_c) / (n_a / rate_a)
    # measured 1.24: the lower clock, and each byte waiting for a frame
    assert 1.15 <= ratio <= 1.32, ratio


FRAME_S = 0.02


@needs_roms
def test_bytes_wait_for_frames():
    # PA1 is shorter than a frame, so each byte waits for the next frame
    # boundary, and so does the PA1 the sender adds after the last byte
    n = 20
    codes = "00" * n
    n_c, rate_c = spv("currah", "codes", codes)
    n_a, rate_a = spv("al2", "codes", codes)
    assert n * FRAME_S <= n_c / rate_c < (n + 1) * FRAME_S, n_c
    assert n_a / rate_a < (n - 1) * FRAME_S, n_a


def spv_pcm(voice, kind, arg):
    p = subprocess.run([str(SPV_DUMP), ROM_DIR, voice, "128", kind, arg],
                       capture_output=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return [v for (v,) in struct.iter_unpack("<h", p.stdout)]


@needs_roms
def test_byte_waits_for_the_one_before():
    # /AA/ lasts 65 ms: the next byte is written at the 80 ms frame, not
    # while it sounds, so 15 of them take 15 times 4 frames at either clock
    k = 15
    low, rate = spv("currah", "codes", "18" * k)
    high, _ = spv("currah", "codes", "58" * k)
    frames = k * 4 * FRAME_S * rate
    assert frames <= low <= frames + 1.5 * FRAME_S * rate, low
    assert abs(high - low) <= 0.01 * low, (low, high)


def trace(hexcodes):
    """currah_dump -t lines as ("W", frame, code) or ("E", ms)."""
    p = subprocess.run([str(CURRAH_DUMP), "-t", ROM_DIR, hexcodes],
                       capture_output=True, timeout=60)
    assert p.returncode == 0, (hexcodes, p.returncode, p.stderr)
    out = []
    for line in p.stdout.decode().split("\n"):
        f = line.split()
        if not f:
            continue
        out.append(("W", int(f[1]), int(f[2], 16)) if f[0] == "W" else ("E", float(f[1])))
    return out


@needs_roms
def test_trace_frames():
    t = trace("18")
    assert len(t) == 4, t
    assert t[0] == ("W", 0, 0x18)
    assert t[1][0] == "E" and 64.00 <= t[1][1] <= 66.50, t
    assert t[2] == ("W", 4, 0x00)
    assert t[3][0] == "E", t
    w = [e for e in trace("5858") if e[0] == "W"]
    assert w[1][1] == 4, w


DURATIONS = ROOT / "next" / "currah" / "durations.inc"


def durations():
    """(lo, hi, ms_lo, ms_hi) per code from the DB lines of durations.inc."""
    out = []
    for line in DURATIONS.read_text().splitlines():
        if line.startswith("DB "):
            frames, comment = line[3:].split(";")
            lo, hi = (int(v) for v in frames.split(","))
            f = comment.split()
            assert int(f[0], 16) == len(out), line
            out.append((lo, hi, float(f[2]), float(f[3])))
    assert len(out) == 64
    return out


def in_context(c, high):
    """(frames, ms) of code c behind each code p in one job of p c pairs, every byte high or not."""
    h = 0x40 if high else 0
    t = trace("".join("%02x%02x" % (p | h, c | h) for p in range(64)))
    writes = []
    for e in t:
        if e[0] == "W":
            writes.append([e[1], None])
        else:
            assert writes and writes[-1][1] is None, (c, high, t)
            writes[-1][1] = e[1]
    assert len(writes) == 129, (c, high, len(writes))
    frames = sum(writes[2 * p + 2][0] - writes[2 * p + 1][0] for p in range(64)) / 64
    ms = sum(writes[2 * p + 1][1] - writes[2 * p + 1][0] * 20 for p in range(64)) / 64
    return max(1, math.floor(frames + 0.5)), math.floor(ms * 100 + 0.5) / 100


@needs_roms
def test_durations_match_voice():
    table = durations()
    assert table[0x18][0] == table[0x18][1] == 4
    for c, (lo, hi, ms_lo, ms_hi) in enumerate(table):
        for high, frames, ms in ((0, lo, ms_lo), (1, hi, ms_hi)):
            got = in_context(c, high)
            assert got[0] == frames and abs(got[1] - ms) <= 0.01, (c, high, got, frames, ms)


# Auf Wiedersehen Pet's first phrase and the unit's buffer bytes for it
AWP_PHRASE = "b(ii) bob C(ar)"
AWP_CODES = list(bytes.fromhex("1c06431c171c43483b00"))


@needs_roms
@pytest.mark.parametrize("s", ["HELLO", "he(ll)(oo)", "HE(LL)(OO)", AWP_PHRASE])
def test_durations_in_a_phrase(s):
    table = durations()
    romfile = os.path.join(ROM_DIR, CURRAH)
    codes = parse(romfile, s)
    if s == AWP_PHRASE:
        assert codes == AWP_CODES
    w = [e[1] for e in trace(bytes(codes).hex()) if e[0] == "W"]
    assert len(w) == len(codes) + 1, (s, w)
    at = 0
    for k, frame in enumerate(w):
        assert abs(frame - at) <= 1 + k // 4, (s, codes, w, k, at)
        if k < len(codes):
            lo, hi = table[codes[k] & 0x3F][:2]
            at += hi if codes[k] & 0x40 else lo


@needs_roms
def test_last_sound_is_held():
    # the chip keeps sounding the end of /AA/ (637 samples) until the PA1
    # written at the 80 ms frame (sample 782) is taken
    pcm = spv_pcm("currah", "codes", "18")
    assert max(abs(v) for v in pcm[650:770]) > 10000
    assert max(abs(v) for v in pcm[820:]) < 4000
    assert 782 + 64 <= len(pcm) <= 782 + 91 + 64 + 2, len(pcm)


def pitch(pcm, at, rate=9776, n=400):
    """Fundamental of pcm[at:at + n] in Hz, between 100 and 122, by autocorrelation."""
    f = pcm[at:at + n]
    m = sum(f) / n
    f = [v - m for v in f]
    ac = {k: sum(f[i] * f[i + k] for i in range(n - k)) for k in range(79, 99)}
    k = max(range(80, 98), key=lambda q: ac[q])
    d = ac[k - 1] - 2 * ac[k] + ac[k + 1]
    return rate / (k + (0.5 * (ac[k - 1] - ac[k + 1]) / d if d else 0))


@needs_roms
def test_clock_glides():
    # The clock moves to a new setting over about 0.1 s. Eight /AA/ low then
    # eight high: the change is written at 8 times 4 frames.
    pcm = spv_pcm("currah", "codes", "18" * 8 + "58" * 8)
    change = int(8 * 4 * FRAME_S * 9776)
    low = pitch(pcm, change - 1500)
    high = pitch(pcm, change + 5500)
    assert abs(low - 107.4) < 0.4, low
    assert abs(high / low - 326 / 305) < 0.004, (low, high)
    # measured 110.0 and 112.2; an instant change gives the high pitch at both
    early = pitch(pcm, change + 400)
    later = pitch(pcm, change + 1200)
    assert low + 1.5 < early < high - 3.5, (low, early, high)
    assert early + 1.0 < later < high - 1.5, (early, later, high)


@needs_roms
def test_clock_follows_each_byte():
    low, rate = spv("currah", "text", "momomo")
    high, _ = spv("currah", "text", "MOMOMO")
    mixed, _ = spv("currah", "text", "MoMoMo")
    assert low - high > FRAME_S * rate, (low, high)
    assert high < mixed < low, (low, high, mixed)


@needs_roms
def test_rate():
    assert spv("currah", "codes", "1b")[1] == 9776


def boot(tmp_path, *roms):
    rd = tmp_path / "roms"
    rd.mkdir(parents=True)
    real_roms(rd, *roms)
    d = start_daemon(tmp_path, rom_dir=rd)
    c = Client(d.sock)
    assert c.req(SELECT, b"\x03")[0] == OK
    return d, c


@needs_roms
def test_daemon_currah(tmp_path):
    d, c = boot(tmp_path, CTS, AL2, SP012, CURRAH)
    assert c.req(HELLO, HELLO_REQ)[1][5] == 0x1B
    assert c.req(VOICE, b"currah")[0] == OK
    st, p = c.req(SPEAK, b"he(ll)(oo)")
    assert st == OK
    wait_done(c, p[0], 10)
    n1 = len(samples(d.file_out))
    assert n1 > 0 and any(samples(d.file_out))
    assert c.req(SPEAK, b"he(zz)o")[0] == INVALID
    st, p = c.req(PHONEME, bytes.fromhex("1b473e3500"))
    assert st == OK
    wait_done(c, p[0], 10)
    s = samples(d.file_out)
    assert len(s) > n1 and any(s[n1:])


@needs_roms
def test_text_needs_no_cts(tmp_path):
    d, c = boot(tmp_path, AL2, CURRAH)
    assert c.req(VOICE, b"currah")[0] == OK
    st, p = c.req(SPEAK, b"he(ll)(oo)")
    assert st == OK
    wait_done(c, p[0], 10)
    assert any(samples(d.file_out))


def currah_client(tmp_path, *roms):
    """A client of a daemon holding the named ROMs; the command needs no SELECT."""
    rd = tmp_path / "roms"
    rd.mkdir(parents=True)
    real_roms(rd, *roms)
    d = start_daemon(tmp_path, rom_dir=rd)
    return Client(d.sock)


def parse_req(c, text):
    return c.req(CURRAH_CMD, bytes([CUR_PARSE]) + text)


@needs_roms
def test_daemon_currah_parse_ok(tmp_path):
    c = currah_client(tmp_path, CURRAH)
    assert parse_req(c, b"HELLO") == (OK, bytes([CUR_OK]) + bytes.fromhex("5b476d6d5700"))
    assert parse_req(c, b"A") == (OK, bytes([CUR_OK, 0x58, 0x00]))
    st, p = parse_req(c, b"A" * (CUR_MAX - 1))
    assert st == OK and p == bytes([CUR_OK]) + b"\x58" * (CUR_MAX - 1) + b"\x00"


@needs_roms
def test_daemon_currah_bad(tmp_path):
    c = currah_client(tmp_path, CURRAH)
    assert parse_req(c, b"AB)CD") == (OK, bytes([CUR_BAD, 3, 0]))
    assert parse_req(c, b"AB)") == (OK, bytes([CUR_BAD, 2, 0]))


@needs_roms
def test_daemon_currah_text_over_255(tmp_path):
    c = currah_client(tmp_path, CURRAH)
    romfile = os.path.join(ROM_DIR, CURRAH)
    text = "(oo)" * 70                      # 280 characters, well under CUR_MAX bytes
    want = outcome(romfile, text)
    assert isinstance(want, list) and len(want) < CUR_MAX
    assert parse_req(c, text.encode()) == (OK, bytes([CUR_OK] + want))
    kind, at = outcome(romfile, text + ")")
    assert kind == "bad" and at > 255
    assert parse_req(c, (text + ")").encode()) == (OK, bytes([CUR_BAD, at & 0xFF, at >> 8]))


@needs_roms
def test_daemon_currah_long(tmp_path):
    c = currah_client(tmp_path, CURRAH)
    assert parse_req(c, b"A" * CUR_MAX) == (OK, bytes([CUR_LONG]))
    assert parse_req(c, b"A" * 255) == (OK, bytes([CUR_LONG]))
    assert parse_req(c, b"A" * 1023) == (OK, bytes([CUR_LONG]))     # the longest text a request holds
    assert parse_req(c, b"A" * (CUR_MAX + 1) + b"1") == (OK, bytes([CUR_LONG]))
    assert parse_req(c, b"A" * CUR_MAX + b"1") == (OK, bytes([CUR_BAD, CUR_MAX & 0xFF, CUR_MAX >> 8]))


@needs_roms
def test_daemon_currah_key(tmp_path):
    c = currah_client(tmp_path, CURRAH)
    for k, row in ((ord("A"), "94"), (ord("a"), "94"), (0x80, "3d2758280ca9"), (0xA4, "3d2758280ca9"),
                   (13, "47070b000d9a"), (0x0C, "214c2d1391")):
        assert c.req(CURRAH_CMD, bytes([CUR_KEY, k])) == (OK, bytes([CUR_OK]) + bytes.fromhex(row)), k


@needs_roms
def test_daemon_currah_invalid_shapes(tmp_path):
    c = currah_client(tmp_path, CURRAH)
    for payload in (b"", bytes([2]) + b"A", bytes([CUR_KEY]), bytes([CUR_KEY, 0x41, 0x41]),
                    bytes([CUR_PARSE])):
        assert c.req(CURRAH_CMD, payload) == (INVALID, b""), payload[:4]
    assert parse_req(c, b"A")[0] == OK


@needs_roms
def test_guard_currah():
    p = subprocess.run([str(SPV_DUMP), ROM_DIR, "currah", "128", "codes", "18"],
                       capture_output=True, timeout=60,
                       env=dict(os.environ, JOSHUA_SPX_GUARD="100"))
    assert p.returncode == 1 and b"no progress after 100 samples" in p.stderr


def test_daemon_currah_norom(tmp_path):
    c = currah_client(tmp_path)
    assert c.req(ROMS) == (OK, b"\x00")
    assert parse_req(c, b"A") == (NOROM, b"")
    assert c.req(CURRAH_CMD, bytes([CUR_KEY, 0x41])) == (NOROM, b"")
