# SPDX-License-Identifier: GPL-3.0-or-later
"""Text to allophones through the CTS256A-AL2 ROM on the TMS7000 core, and engine 3 SPEAK."""
import math
import os
import re
import struct
import subprocess
import time

import pytest

from daemon import *  # noqa: F401,F403 - constants, helpers and the d / reap_daemons fixtures

CTS_DUMP = ROOT / "build" / "pi-host" / "cts_dump"
SPV_DUMP = ROOT / "build" / "pi-host" / "spvoice_dump"
CTS, AL2, SP012 = "cts256a.bin", "al2.bin", "sp0256-012.bin"

PANGRAM = ("THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG. " * 23)[:1024]
GAP_LIMIT = 62500        # ordinary text
LONG_RUN_GAP_LIMIT = 125000  # a quarter of the quiet count

# Codes the ROM produces for each text, hex.
EXPECTED = {
    "HELLO": "1B 07 2D 35 02",
    "HELLO WORLD": "1B 07 2D 35 01 2E 33 2D 01 15 02",
    "THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG":
        "12 0F 01 02 08 30 0C 02 29 01 01 1C 27 20 0B 01 28 18 02 29 37 01 01 0A 0F 10 02 09 37 "
        "01 35 23 33 01 12 0F 01 2D 14 2B 13 01 01 21 18 01 22 02",
    "SPECTRUM NEXT": "37 37 02 09 07 02 2A 02 0D 27 0F 10 01 38 07 02 29 37 02 0D 02",
    "1 2 3": "2E 0F 0F 0B 01 02 0D 1F 01 1D 0E 13 02",
    "COMPUTER": "02 08 18 10 02 09 31 16 02 0D 33 02",
    "SPEECH": "37 37 02 09 13 02 32 02",
    "HELLO, WORLD. HOW ARE YOU?": "1B 07 2D 35 03 01 2E 33 2D 01 15 04 04 01 1B 20 01 3B 01 19 1F 04 04 02",
}

_GAP = re.compile(r"^gap (\d+)$")

HELLO_WORLD_CODES = EXPECTED["HELLO WORLD"].replace(" ", "")
FIRST_SOUND_LIMIT = 100000  # the ROM reads the whole text, about 72 instructions a character, first
IDLE_END_LIMIT = 60000
QUIET = 500000
COUNT_RULE = {"JOSHUA_CTS_END": "count"}


def cts_run(*args, env_extra=None, timeout=60):
    env = dict(os.environ)
    env.update(env_extra or {})
    return subprocess.run([str(CTS_DUMP)] + [str(a) for a in args],
                          capture_output=True, timeout=timeout, env=env)


def parse(out):
    """List of (codes bytes, gap) per text from cts_dump output."""
    lines = out.decode().splitlines()
    res = []
    for i in range(0, len(lines), 2):
        m = _GAP.match(lines[i + 1])
        assert m, lines
        res.append((bytes.fromhex(lines[i]), int(m.group(1))))
    return res


def convert(*texts):
    p = cts_run(os.path.join(ROM_DIR, CTS), *texts)
    assert p.returncode == 0, p.stderr
    r = parse(p.stdout)
    assert len(r) == len(texts)
    return r


def convert_file(tmp_path, data):
    f = tmp_path / "text.txt"
    f.write_bytes(data)
    p = cts_run(os.path.join(ROM_DIR, CTS), "-f", f)
    assert p.returncode == 0, p.stderr
    (r,) = parse(p.stdout)
    return r


@needs_roms
@pytest.mark.parametrize("text", sorted(EXPECTED))
def test_expected_codes(text):
    (codes, _), = convert(text)
    assert codes == bytes.fromhex(EXPECTED[text])


@needs_roms
@pytest.mark.parametrize("text,row", [
    ("hello", "HELLO"), ("Hello", "HELLO"),
    ("spectrum next", "SPECTRUM NEXT"), ("Spectrum Next", "SPECTRUM NEXT"),
    ("hello, world. how are you?", "HELLO, WORLD. HOW ARE YOU?"),
    ("Hello, World. How Are You?", "HELLO, WORLD. HOW ARE YOU?"),
])
def test_case_makes_no_difference(text, row):
    (codes, _), = convert(text)
    assert codes == bytes.fromhex(EXPECTED[row])


@needs_roms
def test_repeatable():
    a, b = "HELLO, WORLD. HOW ARE YOU?", "THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG"
    both = convert(a, b)
    assert both[0][0] == convert(a)[0][0]
    assert both[1][0] == convert(b)[0][0]
    assert both[0][0] != both[1][0]


@needs_roms
def test_non_ascii_is_space(tmp_path):
    (ref, _), = convert("A B")
    (pound, _), = convert("A£B")
    assert pound == ref
    assert convert_file(tmp_path, b"A\x7fB")[0] == ref
    assert convert_file(tmp_path, b"A\rB")[0] == ref
    assert convert_file(tmp_path, b"A\x01B")[0] == ref


@needs_roms
def test_run_split_boundary():
    a, b = convert("A" * 33, "A" * 32 + " A"); assert a[0] == b[0]
    a, b = convert("A" * 31 + " A", "A" * 32 + " A"); assert a[0] != b[0]
    d1 = "A" * 20 + "1"
    a, b = convert(d1 + "A" * 33, d1 + "A" * 32 + " A"); assert a[0] == b[0]
    a, b = convert("A" * 32 + "1", "A" * 32 + " 1"); assert a[0] != b[0]
    a, b = convert("A" * 32, "A" * 32 + " "); assert a[0] != b[0]


@needs_roms
def test_long_run_is_split(tmp_path):
    codes, gap = convert_file(tmp_path, b"A" * 1024)
    assert codes
    assert gap < LONG_RUN_GAP_LIMIT, gap


@needs_roms
def test_cr_only(tmp_path):
    d = start_daemon(tmp_path, rom_dir=Path(ROM_DIR))
    c = Client(d.sock)
    assert c.req(SELECT, b"\x03")[0] == OK
    assert c.req(SPEAK, b"")[0] == INVALID
    (codes, _), = convert(" ")
    assert len(codes) >= 1


@needs_roms
def test_punctuation_only(tmp_path):
    convert_file(tmp_path, b"." * 1024)


@needs_roms
def test_ordinary_gap():
    (codes, gap), = convert(PANGRAM)
    assert len(codes) == 1137
    assert gap < GAP_LIMIT, gap


def spv(*args, env_extra=None, timeout=60):
    env = dict(os.environ)
    env.update(env_extra or {})
    return subprocess.run([str(SPV_DUMP)] + [str(a) for a in args],
                          capture_output=True, timeout=timeout, env=env)


@needs_roms
def test_guard():
    p = spv(ROM_DIR, "table", 128, "text", "HELLO", env_extra={"JOSHUA_CTS_GUARD": "1000"})
    assert p.returncode == 1, p.stderr


def boot(tmp_path, *roms):
    rd = tmp_path / "roms"
    rd.mkdir(parents=True)
    real_roms(rd, *roms)
    d = start_daemon(tmp_path, rom_dir=rd)
    c = Client(d.sock)
    assert c.req(SELECT, b"\x03")[0] == OK
    return d, c, rd


@needs_roms
def test_daemon_text_table_and_al2(tmp_path):
    d, c, _ = boot(tmp_path, CTS, AL2)
    st, p = c.req(SPEAK, b"Hello world")
    assert st == OK
    wait_done(c, p[0], 10)
    spoken = Path(d.file_out).read_bytes()
    assert spoken and any(samples(d.file_out))
    wait_done(c, c.req(PHONEME, bytes.fromhex("1b072d35012e332d011502"))[1][0], 10)
    assert Path(d.file_out).read_bytes() == spoken * 2
    assert c.req(VOICE, b"al2")[0] == OK
    st, p = c.req(SPEAK, b"Hello world")
    assert st == OK
    wait_done(c, p[0], 10)
    s = samples(d.file_out)
    assert len(s) > len(spoken) and any(s[len(spoken):])


@needs_roms
def test_daemon_text_012_invalid(tmp_path):
    d, c, _ = boot(tmp_path, CTS, SP012)
    assert c.req(VOICE, b"012")[0] == OK
    assert c.req(SPEAK, b"hello")[0] == INVALID


@needs_roms
def test_text_voice_rom_first(tmp_path):
    d, c, rd = boot(tmp_path, CTS, AL2)
    assert c.req(VOICE, b"al2")[0] == OK
    (rd / AL2).unlink()
    assert c.req(ROMS)[0] == OK
    assert c.req(SPEAK, b"hello")[0] == NOROM


@needs_roms
def test_hello_bit0(tmp_path):
    d, c, _ = boot(tmp_path, CTS)
    st, p = c.req(HELLO, HELLO_REQ)
    assert st == OK and p[5] & 1


@needs_roms
def test_stop_seen_during_conversion():
    p = spv(ROM_DIR, "table", 128, "text", PANGRAM, "abort")
    assert p.returncode == 3, p.stderr
    m = re.search(rb"aborted (\d+)", p.stderr)
    assert m, p.stderr
    assert int(m.group(1)) <= 200000


@needs_roms
def test_stop_during_exact_speech(tmp_path):
    rd = tmp_path / "roms"
    rd.mkdir(parents=True)
    real_roms(rd, CTS, AL2)
    d = start_daemon(tmp_path, rom_dir=rd, pace=1)  # real time: the text plays for well over a minute
    c = Client(d.sock)
    assert c.req(SELECT, b"\x03")[0] == OK
    assert c.req(VOICE, b"al2")[0] == OK
    st, p = c.req(SPEAK, PANGRAM.encode())
    assert st == OK
    time.sleep(0.3)
    assert c.req(STOP)[0] == OK
    wait_done(c, p[0], 1.0)


def test_bad_image_not_loaded(tmp_path):
    rom = tmp_path / "zeros.bin"
    rom.write_bytes(bytes(4096))
    t0 = time.monotonic()
    p = cts_run(rom, "HELLO", timeout=10)
    assert p.returncode == 1, p.stderr
    assert time.monotonic() - t0 < 5


@needs_roms
def test_end_rules_agree():
    texts = sorted(EXPECTED) + [
        PANGRAM, "A" * 1024, "A" * 32, "A" * 33, "A" * 20 + "1" + "A" * 20,
        "HELLO, WORLD! IT'S 12:30. COST: $5.99 (APPROX).",
        ("0123456789 " * 94)[:1024],
    ]
    rom = os.path.join(ROM_DIR, CTS)
    idle = cts_run(rom, *texts, timeout=300)
    count = cts_run(rom, *texts, env_extra=COUNT_RULE, timeout=300)
    assert idle.returncode == 0, idle.stderr
    assert count.returncode == 0, count.stderr
    assert len(parse(idle.stdout)) == len(texts)
    assert idle.stdout == count.stdout


def instructions(p):
    m = re.search(rb"instructions (\d+)", p.stderr)
    assert m, p.stderr
    return int(m.group(1))


@needs_roms
def test_idle_end_is_early():
    rom = os.path.join(ROM_DIR, CTS)
    p = cts_run(rom, "HELLO")
    assert p.returncode == 0, p.stderr
    assert instructions(p) < IDLE_END_LIMIT, instructions(p)
    p = cts_run(rom, "HELLO", env_extra=COUNT_RULE)
    assert p.returncode == 0, p.stderr
    assert instructions(p) > QUIET, instructions(p)


@needs_roms
@pytest.mark.parametrize("voice", ["table", "al2"])
def test_first_sound_early(voice):
    p = spv(ROM_DIR, voice, 128, "text", PANGRAM)
    assert p.returncode == 0, p.stderr
    m = re.search(rb"first (\d+)", p.stderr)
    assert m, p.stderr
    assert 0 < int(m.group(1)) < FIRST_SOUND_LIMIT, p.stderr


@needs_roms
def test_first_sound_early_long_runs():
    p = spv(ROM_DIR, "table", 128, "text", "A" * 1024)
    assert p.returncode == 0, p.stderr
    m = re.search(rb"first (\d+)", p.stderr)
    assert m, p.stderr
    assert 0 < int(m.group(1)) < 400000, p.stderr


def pcm(out):
    return [s for (s,) in struct.iter_unpack("<h", out)]


@needs_roms
@pytest.mark.parametrize("voice", ["table", "al2"])
def test_streamed_text_matches_codes(voice):
    t = spv(ROM_DIR, voice, 128, "text", "HELLO WORLD")
    k = spv(ROM_DIR, voice, 128, "codes", HELLO_WORLD_CODES)
    assert t.returncode == 0, t.stderr
    assert k.returncode == 0, k.stderr
    a, b = pcm(t.stdout), pcm(k.stdout)
    assert abs(len(a) - len(b)) <= 0.02 * len(b), (len(a), len(b))
    ra = math.sqrt(sum(v * v for v in a) / len(a))
    rb = math.sqrt(sum(v * v for v in b) / len(b))
    assert abs(20 * math.log10(ra / rb)) <= 1.0, (ra, rb)


@needs_roms
def test_guard_in_daemon(tmp_path, monkeypatch):
    monkeypatch.setenv("JOSHUA_CTS_GUARD", "1000")
    d, c, _ = boot(tmp_path, CTS)
    st, p = c.req(SPEAK, b"hello")
    assert st == OK
    wait_done(c, p[0], 10)
    st, h = c.req(HELLO, HELLO_REQ)
    assert st == OK and h[5] & 1
