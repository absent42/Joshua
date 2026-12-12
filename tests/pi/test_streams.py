# SPDX-License-Identifier: GPL-3.0-or-later
"""PIECE: streams of engine data, per-connection stream states, the resampler across pieces."""
import time
from pathlib import Path

import pytest

from daemon import *  # noqa: F401,F403 - constants, helpers and the d / reap_daemons fixtures
from daemon import _P
from test_tms5220 import REP, STREAMS, U1, V1, V2, pack

FIRST = _P["JP_PIECE_FIRST"]
LAST = _P["JP_PIECE_LAST"]
JOB_A = 4410  # frames from one data byte on the test engine: 800 samples at 8000 Hz
LEVEL = 1000  # the test engine's sample value


def piece(c, flags, data):
    return c.req(PIECE, bytes([flags]) + data)


def ticket(r):
    st, p = r
    assert st == OK and len(p) == 1, "status %#x" % st
    return p[0]


def idle(c, timeout=TIMEOUT):
    wait_until(lambda: c.req(STATUS)[1][:2] == b"\x00\x00", timeout)


def test_piece_flags_and_lengths(tmp_path):
    d = start_daemon(tmp_path, pace=1)
    c = sel7(d)
    assert piece(c, 0x04, b"a")[0] == INVALID
    assert piece(c, FIRST, b"")[0] == INVALID
    assert piece(c, FIRST | LAST, b"")[0] == INVALID
    assert piece(c, FIRST, b"a")[0] == OK
    assert piece(c, LAST, b"")[0] == OK
    # flags and 1024 data bytes: pending bytes 1024, payload 1
    assert c.req(APPEND, b"\x00\x00" + bytes([FIRST]) + b"a" * 1021)[0] == OK
    assert c.req(APPEND, b"\xfe\x03" + b"aa")[0] == OK
    assert c.req(PIECE, b"a")[0] == INVALID
    assert c.req(PIECE, bytes([FIRST | LAST]) + b"a" * 1023)[0] == OK
    assert c.req(STOP)[0] == OK


def test_stream_plays_all_pieces(d):
    c = sel7(d)
    t = [ticket(piece(c, FIRST, b"abc")), ticket(piece(c, 0, b"de")), ticket(piece(c, LAST, b"f"))]
    assert [(x - t[0]) & 0xFF for x in t] == [0, 1, 2]
    wait_done(c, t[2])
    assert abs(frames_in(d.file_out) - 6 * JOB_A) <= 2


def test_resampler_carries_across_pieces(d):
    c = sel7(d)
    ticket(piece(c, FIRST, b"abc"))
    ticket(piece(c, 0, b"de"))
    wait_done(c, ticket(piece(c, LAST, b"f")))
    s = samples(d.file_out)[0::2]
    assert len(s) > 1000 and min(s[1000:]) >= 0.9 * LEVEL
    # The same bytes as three streams of one: each job starts from silence.
    n = len(s)
    for data in (b"abc", b"de", b"f"):
        wait_done(c, ticket(piece(c, FIRST | LAST, data)))
    s = samples(d.file_out)[0::2][n:]
    for start in (0, 3 * JOB_A, 5 * JOB_A):
        assert min(s[max(0, start - 5):start + 5]) < 0.9 * LEVEL


def test_defaults_do_not_copy_stream(d):
    a = sel7(d)
    assert piece(a, FIRST, b"a")[0] == OK
    assert a.req(DEFAULTS, b"\x01")[0] == OK
    b = Client(d.sock)
    assert d.session_dump(b)["engine"] == 7
    assert piece(b, 0, b"a")[0] == INVALID


def test_continuing_without_open_invalid(d):
    c = sel7(d)
    assert piece(c, 0, b"a")[0] == INVALID
    assert piece(c, LAST, b"a")[0] == INVALID


def test_refusal_ends_stream(d):
    c = sel7(d)
    assert c.req(VOICE, b"a")[0] == OK
    assert piece(c, FIRST, b"a")[0] == OK
    assert c.req(VOICE, b"b")[0] == OK
    assert piece(c, 0, b"a")[0] == INVALID
    assert c.req(VOICE, b"a")[0] == OK
    assert piece(c, 0, b"a")[0] == INVALID
    idle(c)
    assert abs(frames_in(d.file_out) - JOB_A) <= 2


def test_full_keeps_stream(tmp_path):  # pace=1: jobs are synthesised at once and wait in playback
    d = start_daemon(tmp_path, pace=1)
    c = sel7(d)
    t0 = ticket(piece(c, FIRST, b"a"))
    for _ in range(15):
        ticket(piece(c, 0, b"a"))
    assert piece(c, 0, b"a")[0] == FULL
    wait_done(c, t0, 3)
    ticket(piece(c, 0, b"a"))
    wait_until(lambda: piece(c, LAST, b"a")[0] == OK, 3)
    idle(c, 5)
    assert abs(frames_in(d.file_out) - 18 * JOB_A) <= 2


def test_stop_leaves_stopped(tmp_path):
    d = start_daemon(tmp_path, pace=1)
    a, b = sel7(d), Client(d.sock)
    assert piece(a, FIRST, b"a" * 50)[0] == OK
    wait_until(lambda: frames_in(d.file_out) > 0, 2)
    assert b.req(STOP)[0] == OK
    idle(a)
    time.sleep(0.1)
    n = frames_in(d.file_out)
    wait_done(a, ticket(piece(a, 0, b"abc")), 0.5)
    time.sleep(0.3)
    assert frames_in(d.file_out) == n
    wait_done(a, ticket(piece(a, LAST, b"a")), 0.5)
    assert piece(a, 0, b"a")[0] == INVALID
    assert frames_in(d.file_out) == n
    assert d.log_has("ended, piece not played")


def test_stopped_piece_done_in_order(tmp_path):  # pace=1: B's job plays in real time
    d = start_daemon(tmp_path, pace=1)
    a, b = sel7(d), sel7(d)
    assert piece(a, FIRST, b"a" * 50)[0] == OK
    wait_until(lambda: frames_in(d.file_out) > 0, 2)
    assert b.req(STOP)[0] == OK
    idle(a)
    n = frames_in(d.file_out)
    tb = ticket(b.req(SPEAK, b"a" * 5))
    ta = ticket(piece(a, 0, b"abc"))
    done = a.req(STATUS)[1][4]
    assert not ticket_done(done, tb) and not ticket_done(done, ta)
    wait_until(lambda: frames_in(d.file_out) - n >= 2 * JOB_A, 2)
    done = a.req(STATUS)[1][4]
    assert not ticket_done(done, tb) and not ticket_done(done, ta)
    wait_done(b, tb, 2)
    wait_done(a, ta, 0.5)
    assert abs(frames_in(d.file_out) - n - 5 * JOB_A) <= 2


def test_stopped_parked_speak_done_in_turn(tmp_path):  # pace=1: B's job plays in real time
    d = start_daemon(tmp_path, pace=1, log_times=1, test_open_delay_ms=400)
    a, b = sel7(d), sel7(d)
    a.send(frame(SPEAK, b"a"))
    time.sleep(0.1)  # a is parked on the open
    b.send(frame(SPEAK, b"a"))  # parked behind a
    time.sleep(0.1)
    assert Client(d.sock).req(STOP)[0] == OK
    ta = ticket(a.read_reply())
    tb = ticket(b.read_reply())
    tc = ticket(b.req(SPEAK, b"a" * 5))
    assert [(x - ta) & 0xFF for x in (tb, tc)] == [1, 2]
    wait_done(b, tc, 2)
    assert abs(frames_in(d.file_out) - 5 * JOB_A) <= 2
    # The stopped jobs were queued (a req line) and played nothing.
    lines = [ln.split()[2:] for ln in d.log_text().splitlines() if ln.startswith("T ")]
    for t in (ta, tb):
        assert [ev for ev, n in lines if int(n) == t] == ["req"], t
    assert [n for ev, n in lines if ev == "req"] == [str(ta), str(tb), str(tc)]


def test_stop_while_parked_leaves_stopped(tmp_path):
    d = start_daemon(tmp_path, test_open_delay_ms=400)
    a, b = sel7(d), Client(d.sock)
    a.send(frame(PIECE, bytes([FIRST]) + b"abc"))
    time.sleep(0.1)  # a is parked on the open
    assert b.req(STOP)[0] == OK
    st, p = a.read_reply()
    assert st == OK and len(p) == 1
    wait_done(a, ticket(piece(a, 0, b"abc")), 0.5)
    time.sleep(0.3)  # a playing job would be written in this time
    assert frames_in(d.file_out) == 0


def test_other_job_ends_held_stream(d):
    a, b = sel7(d), sel7(d)
    wait_done(a, ticket(piece(a, FIRST, b"a")))
    wait_done(b, ticket(b.req(SPEAK, b"a")))  # the test engine's other job kind
    n = frames_in(d.file_out)
    wait_done(a, ticket(piece(a, LAST, b"ab")))
    assert frames_in(d.file_out) == n
    assert d.log_has("ended, piece not played")


def test_other_engine_leaves_stream(tmp_path):
    d = start_daemon(tmp_path, espeak_data=ESPEAK_DATA)
    a, b = sel7(d), Client(d.sock)
    assert b.req(SELECT, b"\x00")[0] == OK
    wait_done(a, ticket(piece(a, FIRST, b"a")))
    wait_done(b, ticket(b.req(SPEAK, b"hi")), 5)
    n = frames_in(d.file_out)
    wait_done(a, ticket(piece(a, LAST, b"ab")))
    assert abs(frames_in(d.file_out) - n - 2 * JOB_A) <= 2
    assert not d.log_has("piece not played")


def test_piece_invalid_on_espeak_and_pico(tmp_path):
    data = Path(tmp_path) / "pico"
    data.mkdir()
    pico_files(data, "en-GB")
    d = start_daemon(tmp_path, espeak_data=ESPEAK_DATA, pico_data=data)
    c = Client(d.sock)
    for eng in (0, 1):
        assert c.req(SELECT, bytes([eng]))[0] == OK
        assert piece(c, FIRST, b"a")[0] == INVALID
        assert piece(c, FIRST | LAST, b"a")[0] == INVALID


def test_tickets_and_volume_per_piece(tmp_path):
    d = start_daemon(tmp_path, pace=1)
    c = sel7(d)
    t1 = ticket(piece(c, FIRST, b"a" * 5))
    assert c.req(PARAM, bytes([PARAM_VOLUME, 100]))[0] == OK
    t2 = ticket(piece(c, LAST, b"a" * 5))
    assert t2 == (t1 + 1) & 0xFF
    wait_until(lambda: c.req(MARK)[1] == bytes([t1, 0, 0, 0, 1]), 2)
    assert not ticket_done(c.req(STATUS)[1][4], t1)
    wait_until(lambda: c.req(MARK)[1] == bytes([t2, 0, 0, 0, 1]), 2)
    done = c.req(STATUS)[1][4]
    assert ticket_done(done, t1) and not ticket_done(done, t2)
    wait_done(c, t2, 3)
    s = samples(d.file_out)[0::2]
    assert set(s[10:5 * JOB_A - 10]) == {LEVEL}
    assert set(s[5 * JOB_A + 10:10 * JOB_A - 10]) == {LEVEL * 100 // 255}


def test_old_phoneme_unchanged(d):
    c4 = Client(d.sock)
    assert c4.req(SELECT, b"\x04")[0] == OK
    wait_done(c4, ticket(c4.req(PHONEME, STREAMS["voiced"])), 10)
    alone = samples(d.file_out)
    a = sel7(d)
    wait_done(a, ticket(piece(a, FIRST, b"a")))
    n = len(samples(d.file_out))
    wait_done(c4, ticket(c4.req(PHONEME, STREAMS["voiced"])), 10)
    assert samples(d.file_out)[n:] == alone
    n = frames_in(d.file_out)
    wait_done(a, ticket(piece(a, LAST, b"a")))
    assert abs(frames_in(d.file_out) - n - JOB_A) <= 2


TMS_VOICES = ["5220", "5200"]


def tms_out(tmp_path, name, voice, jobs, speed=128):
    """out.raw of a fresh daemon on the TMS5220 after the jobs, (command, payload) pairs in order."""
    base = Path(tmp_path) / name
    base.mkdir()
    d = start_daemon(base)
    c = Client(d.sock)
    assert c.req(SELECT, b"\x04")[0] == OK
    assert c.req(VOICE, voice.encode())[0] == OK
    assert c.req(PARAM, bytes([PARAM_SPEED, speed]))[0] == OK
    t = [ticket(c.req(cmd, p)) for cmd, p in jobs]
    wait_done(c, t[-1], 10)
    out = Path(d.file_out).read_bytes()
    d.stop()
    return out


def pieces(parts):
    """PIECE jobs for the parts: the first, any continuing, the last."""
    flags = [FIRST] + [0] * (len(parts) - 2) + [LAST]
    return [(PIECE, bytes([f]) + p) for f, p in zip(flags, parts)]


def frame_bits(f):
    if f["e"] in (0, 15):
        return 4
    if f.get("rep", 0):
        return 11
    return 29 if f["p"] == 0 else 50


@pytest.mark.parametrize("voice", TMS_VOICES)
def test_tms_two_pieces_every_offset(tmp_path, voice):
    data = STREAMS["voiced"]
    whole = tms_out(tmp_path, "whole", voice, [(PHONEME, data)])
    assert len(whole) > 1000
    for k in range(1, len(data)):
        assert tms_out(tmp_path, str(k), voice, pieces([data[:k], data[k:]])) == whole, k


@pytest.mark.parametrize("voice", TMS_VOICES)
def test_tms_three_pieces(tmp_path, voice):
    data = STREAMS["voiced"]
    a, b = len(data) // 3, 2 * len(data) // 3
    whole = tms_out(tmp_path, "whole", voice, [(PHONEME, data)])
    assert tms_out(tmp_path, "three", voice, pieces([data[:a], data[a:b], data[b:]])) == whole


def test_tms_empty_last_piece(tmp_path):
    data = STREAMS["voiced"]
    whole = tms_out(tmp_path, "whole", "5220", [(PHONEME, data)])
    assert tms_out(tmp_path, "pieces", "5220", pieces([data, b""])) == whole


@pytest.mark.parametrize("speed", [77, 200])
def test_tms_pieces_at_other_speed(tmp_path, speed):
    data = STREAMS["voiced"]
    whole = tms_out(tmp_path, "whole", "5220", [(PHONEME, data)], speed)
    assert whole != tms_out(tmp_path, "normal", "5220", [(PHONEME, data)])
    k = len(data) // 2
    assert tms_out(tmp_path, "pieces", "5220", pieces([data[:k], data[k:]]), speed) == whole


def test_tms_frame_ends_at_piece_end(tmp_path):
    frames = [U1, REP, V1, V2]
    ends, n = [], 0
    for f in frames[:-1]:
        n += frame_bits(f)
        ends.append(n)
    k = next(e // 8 for e in ends if e % 8 == 0)
    data = pack(frames)
    whole = tms_out(tmp_path, "whole", "5220", [(PHONEME, data)])
    assert tms_out(tmp_path, "pieces", "5220", pieces([data[:k], data[k:]])) == whole


def test_tms_stop_frame_ends_stream(tmp_path):
    first = pack([V1, V2], tail=b"\x00")
    alone = tms_out(tmp_path, "alone", "5220", [(PHONEME, first)])
    more = STREAMS["voiced"]
    assert tms_out(tmp_path, "stream", "5220", pieces([first, more, more])) == alone


def test_tms_names_piece_invalid(d):
    c = Client(d.sock)
    assert c.req(SELECT, b"\x04")[0] == OK
    assert piece(c, FIRST, b"\xffHELLO")[0] == INVALID
    assert piece(c, FIRST | LAST, b"\xffHELLO")[0] == INVALID
    # Raw data may hold 0xFF anywhere after the first piece's first byte.
    data = STREAMS["voiced"]
    ticket(piece(c, FIRST, data[:4]))
    wait_done(c, ticket(piece(c, LAST, b"\xff" + data[4:])), 10)


# Per SP0256 voice: the ROM files it needs, and codes in its range.
SP_HELLO = bytes.fromhex("1b072d35031b072d3503")
SP_VOICES = {
    "table": ((), SP_HELLO),
    "al2": (("al2.bin",), SP_HELLO),
    "012": (("sp0256-012.bin",), bytes(range(0x07, 0x11))),
    # bit 6 set on some codes: the high clock, so the glide and resampler carry over pieces
    "currah": (("al2.bin", "currah.rom"), bytes.fromhex("1b476d35035b072d7543")),
}


def sp_out(tmp_path, name, voice, jobs):
    """out.raw of a fresh daemon on the SP0256 voice after the jobs, (command, payload) pairs in order."""
    roms = SP_VOICES[voice][0]
    if roms and not ROM_DIR:
        pytest.skip("ROM_DIR not set or not a folder")
    base = Path(tmp_path) / name
    rd = base / "roms"
    rd.mkdir(parents=True)
    real_roms(rd, *roms)
    d = start_daemon(base, rom_dir=rd)
    c = Client(d.sock)
    assert c.req(SELECT, b"\x03")[0] == OK
    assert c.req(VOICE, voice.encode())[0] == OK
    t = [ticket(c.req(cmd, p)) for cmd, p in jobs]
    wait_done(c, t[-1], 10)
    out = Path(d.file_out).read_bytes()
    d.stop()
    return out


@pytest.mark.parametrize("voice", list(SP_VOICES))
def test_sp_two_pieces_every_offset(tmp_path, voice):
    data = SP_VOICES[voice][1]
    whole = sp_out(tmp_path, "whole", voice, [(PHONEME, data)])
    assert len(whole) > 1000
    for k in range(1, len(data)):
        assert sp_out(tmp_path, str(k), voice, pieces([data[:k], data[k:]])) == whole, k


@pytest.mark.parametrize("voice", list(SP_VOICES))
def test_sp_three_pieces(tmp_path, voice):
    data = SP_VOICES[voice][1]
    whole = sp_out(tmp_path, "whole", voice, [(PHONEME, data)])
    assert sp_out(tmp_path, "three", voice, pieces([data[:3], data[3:7], data[7:]])) == whole


@pytest.mark.parametrize("voice", list(SP_VOICES))
def test_sp_empty_last_piece(tmp_path, voice):
    data = SP_VOICES[voice][1]
    whole = sp_out(tmp_path, "whole", voice, [(PHONEME, data)])
    assert sp_out(tmp_path, "pieces", voice, pieces([data, b""])) == whole


def test_sp_names_pieces(tmp_path):
    whole = sp_out(tmp_path, "whole", "table", [(PHONEME, b"\xffHH1 EH LL OW")])
    assert len(whole) > 1000
    assert sp_out(tmp_path, "pieces", "table", pieces([b"\xffHH1 EH", b"\xffLL OW"])) == whole
