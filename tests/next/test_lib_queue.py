# SPDX-License-Identifier: MIT
import json
import os
from pathlib import Path

import pytest

from harness import parse_sym
from libhelp import (LIB_BIN, P, PAYLOAD_ADDR, PiModel, bring_up, drain, escape, frame_req, machine, one_whole_frame,
                     say, start, state,
                     tick_writes, ticks)

SPEAK, PHONEME, APPEND, VOICE, STOP, BYE, SELECT, PIECE = (P["JP_CMD_" + c] for c in
                                                           ("SPEAK", "PHONEME", "APPEND", "VOICE", "STOP", "BYE",
                                                            "SELECT", "PIECE"))
INVALID, NOLINK, NOROOM, FULL, AUDIOBUSY = (P["JP_ST_" + c] for c in ("INVALID", "NOLINK", "NOROOM", "FULL",
                                                                      "AUDIOBUSY"))

SYM = parse_sym(LIB_BIN.with_suffix(".sym"))


def SP(name):
    return SYM[name]


@pytest.fixture
def m():
    return machine()


@pytest.fixture
def up_m():
    m = machine()
    pi = PiModel(m)
    bring_up(m, pi)
    return m, pi


def test_say_short(up_m):
    m, pi = up_m
    assert say(m, b"Hello").carry is False
    drain(m)
    assert pi.spoken == [(SPEAK, b"Hello")]
    cmds = [(r.cmd, r.payload) for r in pi.reqs[1:]]
    assert cmds == [(APPEND, b"\x00\x00Hello"), (SPEAK, b"")]


@pytest.mark.parametrize("data", [bytes(range(256)) * 4, b"a" * 1024, b";" * 1024])
def test_1024_bytes_in_64_byte_frames(up_m, data):
    m, pi = up_m
    assert say(m, data, "speech_phoneme").carry is False
    writes = tick_writes(m, 400)
    assert pi.spoken == [(PHONEME, data)]
    assert writes and all(one_whole_frame(w) for w in writes)
    offs = [r.payload[0] | r.payload[1] << 8 for r in pi.reqs if r.cmd == APPEND]
    assert offs == sorted(offs) and offs[0] == 0


def test_no_write_while_tx_not_empty(up_m):
    m, pi = up_m
    say(m, b"x" * 300)
    n = 0
    for _ in range(4000):                       # ticks 0.5 ms apart: a 64-byte frame takes about 5.5 ms to leave
        before = m.uart.tx_count                # bytes still in the Tx buffer
        mark = len(m.port_log)
        m.call(m.sym["speech_tick"], a=1)
        w = bytes(v for p, v, _ in m.port_log[mark:] if p == 0x133B)
        if w:
            n += 1
            assert before == 0 and one_whole_frame(w)
        m.run_idle(0.5)
    assert n >= 6 and pi.spoken == [(SPEAK, b"x" * 300)]


def test_zero_ms_ticks_still_send(up_m):
    m, pi = up_m
    say(m, b"Hello")
    for _ in range(50):
        m.call(m.sym["speech_tick"], a=0)
        m.run_idle(5)
    assert pi.spoken == [(SPEAK, b"Hello")]


def test_order_settings_between_utterances(up_m):
    m, pi = up_m
    say(m, b"one")
    m.poke(0xC400, b"en-us")
    assert m.call(m.sym["speech_voice"], hl=0xC400, bc=5 << 8).carry is False
    say(m, b"two")
    drain(m)
    seq = [r.cmd for r in pi.reqs[1:]]
    assert seq == [APPEND, SPEAK, VOICE, APPEND, SPEAK]
    assert pi.spoken == [(SPEAK, b"one"), (SPEAK, b"two")]
    assert pi.settings == [(VOICE, b"en-us")]


def test_add_then_say(up_m):
    m, pi = up_m
    say(m, b"The quick ", "speech_add")
    ticks(m, 5)                            # sending starts before the utterance ends
    assert any(r.cmd == APPEND for r in pi.reqs)
    say(m, b"brown fox")
    drain(m)
    assert pi.spoken == [(SPEAK, b"The quick brown fox")]


def test_settings_refused_inside_utterance(up_m):
    m, pi = up_m
    m.poke(0xC400, b"en")                   # a valid name: INVALID must come from the open utterance
    say(m, b"abc", "speech_add")
    for name, kw in [("speech_select", {"a": 0}), ("speech_param", {"a": 1, "de": 5}),
                     ("speech_voice", {"hl": 0xC400, "bc": 2 << 8}), ("speech_close", {})]:
        r = m.call(m.sym[name], **kw)
        assert r.carry and r.a == INVALID
    say(m, b"def")
    drain(m)
    assert pi.spoken == [(SPEAK, b"abcdef")]


@pytest.mark.parametrize("name", ["speech_say", "speech_phoneme"])
def test_empty_utterance_invalid(up_m, name):
    m, pi = up_m
    r = m.call(m.sym[name], hl=PAYLOAD_ADDR, bc=0)
    assert r.carry and r.a == INVALID


def test_total_over_1024_invalid(up_m):
    m, pi = up_m
    say(m, b"a" * 1024, "speech_add")
    r = say(m, b"b", "speech_add")
    assert r.carry and r.a == INVALID
    say(m, b"", "speech_say")
    drain(m, 400)
    assert pi.spoken == [(SPEAK, b"a" * 1024)]


def test_say_over_1024_discards_the_utterance(up_m):
    m, pi = up_m
    say(m, b"a" * 1000, "speech_add")
    r = say(m, b"b" * 25)
    assert r.carry and r.a == INVALID
    assert say(m, b"next").carry is False
    drain(m, 400)
    assert pi.spoken == [(SPEAK, b"next")]


def test_noroom_keeps_earlier(up_m):
    m, pi = up_m
    assert say(m, b"a" * 600).carry is False   # no tick yet: nothing has left the queue
    r = say(m, b"b" * 600)
    assert r.carry and r.a == NOROOM
    assert m.call(m.sym["speech_room"]).hl < 600
    drain(m, 400)
    assert pi.spoken == [(SPEAK, b"a" * 600)]
    assert m.call(m.sym["speech_room"]).hl >= 1024


@pytest.mark.parametrize("name", [b"", b"x" * 32, b"a;b", b"caf\xc3\xa9"])
def test_voice_refused_locally(up_m, name):
    m, pi = up_m
    m.poke(0xC400, name or b"\x00")
    r = m.call(m.sym["speech_voice"], hl=0xC400, bc=len(name) << 8)
    assert r.carry and r.a == INVALID
    ticks(m, 5)
    assert not any(r.cmd == VOICE for r in pi.reqs)


def test_full_then_ok_spoken_once(up_m):
    m, pi = up_m
    pi.job_status = [FULL, FULL]
    say(m, b"wait for room")
    t0 = m.now_ms
    drain(m, 200)
    speaks = [r for r in pi.reqs if r.cmd == SPEAK]
    assert len(speaks) == 3 and all(r.payload == b"" for r in speaks)
    assert pi.spoken == [(SPEAK, b"wait for room")]
    assert 1000 <= m.now_ms - t0 <= 1300


def test_full_for_10s_gives_up(up_m):
    m, pi = up_m
    pi.job_status = [FULL] * 100
    say(m, b"never")
    ticks(m, 560)
    assert pi.spoken == [] and state(m)[1] & 1 == 0
    assert m.call(m.sym["speech_error"]).a == FULL
    pi.job_status = []
    say(m, b"next")
    drain(m)
    assert pi.spoken == [(SPEAK, b"next")]     # offset 0 restarted the pending text


def test_invalid_discards_utterance(up_m):
    m, pi = up_m
    pi.job_status = [INVALID]
    say(m, b"bad")
    say(m, b"good")
    drain(m)
    assert pi.spoken == [(SPEAK, b"good")] and m.call(m.sym["speech_error"]).a == INVALID


def test_refused_append_discards_later_pieces(up_m):
    m, pi = up_m
    say(m, b"one ", "speech_add")
    ticks(m, 3)
    pi.pending.clear()                         # the next offset is past what the Pi holds: INVALID
    say(m, b"two ", "speech_add")
    ticks(m, 3)
    assert say(m, b"three").carry is False
    say(m, b"fresh")
    drain(m)
    assert pi.spoken == [(SPEAK, b"fresh")] and m.call(m.sym["speech_error"]).a == INVALID


def test_stop_mid_utterance(up_m):
    m, pi = up_m
    say(m, b"x" * 400)
    ticks(m, 3)
    assert m.call(m.sym["speech_stop"]).carry is False
    say(m, b"after")
    drain(m)
    after_stop = pi.reqs[[r.cmd for r in pi.reqs].index(STOP):]
    assert [r.cmd for r in after_stop] == [STOP, APPEND, SPEAK]
    assert after_stop[1].payload[:2] == b"\x00\x00" and pi.spoken == [(SPEAK, b"after")]


def test_stop_keeps_settings(up_m):
    m, pi = up_m
    say(m, b"dropped")
    m.call(m.sym["speech_select"], a=3)
    say(m, b"dropped too", "speech_add")
    m.call(m.sym["speech_stop"])
    say(m, b"kept")
    drain(m)
    assert pi.spoken == [(SPEAK, b"kept")] and pi.settings == [(SELECT, b"\x03")]


def test_close_after_say(up_m):
    m, pi = up_m
    say(m, b"bye")
    assert m.call(m.sym["speech_close"]).carry is False
    ticks(m, 40)
    assert [r.cmd for r in pi.reqs[1:]] == [APPEND, SPEAK, BYE]
    assert state(m) == (SP("SP_OFF"), 0)


def test_calls_when_off(m):
    m.poke(PAYLOAD_ADDR, b"a")              # valid arguments; with invalid ones the answer is NOLINK too
    for name in ("speech_add", "speech_say", "speech_select", "speech_voice"):
        r = m.call(m.sym[name], a=0, hl=PAYLOAD_ADDR, bc=0x0101)
        assert r.carry and r.a == NOLINK
    r = m.call(m.sym["speech_voice"], hl=PAYLOAD_ADDR, bc=0)
    assert r.carry and r.a == NOLINK
    for name in ("speech_stop", "speech_close"):
        assert m.call(m.sym[name]).carry is False


def test_queued_while_opening(m):
    pi = PiModel(m)
    start(m, 10)
    say(m, b"early")
    ticks(m, 80)
    assert pi.spoken == [(SPEAK, b"early")]


def test_queue_wraps(up_m):
    m, pi = up_m
    texts = [bytes([0x41 + i]) * 300 for i in range(8)]     # 2400 bytes through an 1100-byte queue
    for t in texts:
        assert say(m, t).carry is False
        drain(m)
    assert pi.spoken == [(SPEAK, t) for t in texts]


def more(m, data):
    return say(m, data, "speech_more")


def phoneme(m, data):
    return say(m, data, "speech_phoneme")


def fold(reqs):
    """(cmd, utterance) of each SPEAK, PHONEME or PIECE with the APPENDs before it, each APPEND at the
    length so far: no utterance sent twice."""
    out, data = [], b""
    for r in reqs:
        if r.cmd == APPEND:
            assert r.payload[0] | r.payload[1] << 8 == len(data)
            data += r.payload[2:]
        elif r.cmd in (SPEAK, PHONEME, PIECE):
            out.append((r.cmd, data + r.payload))
            data = b""
    return out


def utt_reqs(reqs):
    return [r for r in reqs if r.cmd in (APPEND, SPEAK, PHONEME, PIECE)]


def test_more_sends_first_middle_last(up_m):
    m, pi = up_m
    assert more(m, b"abc").carry is False
    assert more(m, b"de").carry is False
    assert phoneme(m, b"f").carry is False
    drain(m)
    pieces = [(PIECE, b"\x01abc"), (PIECE, b"\x00de"), (PIECE, b"\x02f")]
    assert pi.spoken == pieces and fold(pi.reqs) == pieces


def test_add_counts_toward_piece(up_m):
    m, pi = up_m
    say(m, b"a" * 1000, "speech_add")
    r = more(m, b"b" * 24)
    assert r.carry and r.a == INVALID
    drain(m, 400)
    assert pi.spoken == [] and not any(r.cmd == PIECE for r in pi.reqs)
    say(m, b"a" * 1000, "speech_add")
    assert more(m, b"b" * 23).carry is False      # 1023 bytes: a first piece
    drain(m, 400)
    assert pi.spoken == [(PIECE, b"\x01" + b"a" * 1000 + b"b" * 23)]


def test_more_full_retries_without_limit(up_m):
    m, pi = up_m
    pi.job_status = [FULL] * 60                  # 30 s of retries, 500 ms apart
    more(m, b"abc")
    t0 = m.now_ms
    drain(m, 2000)
    assert pi.spoken == [(PIECE, b"\x01abc")] and m.now_ms - t0 >= 30000
    assert sum(r.cmd == PIECE for r in pi.reqs) == 61 and m.call(m.sym["speech_error"]).a == 0


def test_close_ends_full_retry(up_m):
    m, pi = up_m
    pi.job_status = [FULL] * 1000
    more(m, b"abc")
    assert m.call(m.sym["speech_close"]).carry is False
    t0 = m.now_ms
    drain(m, 1000)
    assert pi.spoken == [] and pi.reqs[-1].cmd == BYE and state(m) == (SP("SP_OFF"), 0)
    assert m.now_ms - t0 <= 11000 and m.call(m.sym["speech_error"]).a == FULL


def test_more_audiobusy_gives_up_after_10s(up_m):
    m, pi = up_m
    pi.job_status = [AUDIOBUSY] * 100
    assert more(m, b"abc").carry is False
    ticks(m, 560)
    assert pi.spoken == [] and state(m)[1] & 1 == 0
    assert m.call(m.sym["speech_error"]).a == AUDIOBUSY
    pi.job_status = []
    n = len(pi.reqs)
    assert more(m, b"de").carry is False
    assert phoneme(m, b"f").carry is False
    ticks(m, 20)
    assert utt_reqs(pi.reqs[n:]) == [] and pi.spoken == []


def test_empty_phoneme_ends_stream(up_m):
    m, pi = up_m
    more(m, b"abc")
    assert phoneme(m, b"").carry is False
    drain(m)
    assert pi.spoken == [(PIECE, b"\x01abc"), (PIECE, b"\x02")]
    r = phoneme(m, b"")
    assert r.carry and r.a == INVALID


def test_empty_phoneme_ends_dropped_stream(up_m):
    m, pi = up_m
    pi.job_status = [INVALID]
    more(m, b"abc")
    drain(m)
    assert pi.spoken == [] and m.call(m.sym["speech_error"]).a == INVALID
    n = len(pi.reqs)
    assert phoneme(m, b"").carry is False
    assert phoneme(m, b"hello").carry is False
    drain(m)
    assert pi.spoken == [(PHONEME, b"hello")] and not any(r.cmd == PIECE for r in pi.reqs[n:])


def test_stop_ends_stream(up_m):
    m, pi = up_m
    more(m, b"abc")
    drain(m)
    assert m.call(m.sym["speech_stop"]).carry is False
    more(m, b"de")
    phoneme(m, b"f")
    drain(m)
    assert pi.spoken == [(PIECE, b"\x01abc"), (PIECE, b"\x01de"), (PIECE, b"\x02f")]


def test_reopen_drops_stream(up_m):
    m, pi = up_m
    more(m, b"abc")
    drain(m)
    pi.kill()                                   # the next exchange fails; the link reopens
    m.call(m.sym["speech_refresh"])
    for _ in range(1500):
        ticks(m, 1)
        if len(pi.cmdlines) == 2 and state(m)[0] == SP("SP_UP"):
            break
    else:
        raise AssertionError(f"no reopen, state {state(m)}")
    n = len(pi.reqs)
    assert more(m, b"de").carry is False
    assert phoneme(m, b"f").carry is False
    ticks(m, 20)
    assert utt_reqs(pi.reqs[n:]) == [] and pi.spoken == [(PIECE, b"\x01abc")]


def reopen(m, pi, n=2):
    for _ in range(1500):
        ticks(m, 1)
        if len(pi.cmdlines) == n and state(m)[0] == SP("SP_UP"):
            return
    raise AssertionError(f"no reopen, state {state(m)}")


@pytest.mark.parametrize("at", [b"\x00\x00\x01", b"\x01\x00"], ids=["flags", "after_flags"])
def test_reopen_in_flags_resend(up_m, at):
    """A piece begun with speech_add: the link fails on the APPEND of its flags, or on the APPEND after
    them. After the reopen the flags go first again, then the whole utterance."""
    m, pi = up_m
    answer, hit = pi._request, []

    def request(req):
        if not hit and req.cmd == APPEND and req.payload.startswith(at):
            hit.append(req)
            pi.fault_once = "bad_xor"
        answer(req)
    pi._request = request
    say(m, b"abc", "speech_add")
    assert more(m, b"de").carry is False
    reopen(m, pi)
    n = len(pi.reqs)
    drain(m)
    assert hit and pi.spoken == [(PIECE, b"\x01abcde")]
    after = utt_reqs(pi.reqs[n:])
    assert after[0].payload == b"\x00\x00\x01" and fold(after) == [(PIECE, b"\x01abcde")]


def test_reopen_sends_queued_first_piece(up_m):
    """Pieces queued behind a job whose reply never comes: after the reopen the first piece and the
    continuing piece behind it are sent; the calls' stream is dropped, so the last piece is not stored."""
    m, pi = up_m
    pi.drop_once = {SPEAK}
    say(m, b"one")
    more(m, b"abc")
    more(m, b"de")
    reopen(m, pi)
    drain(m)
    assert pi.spoken == [(PIECE, b"\x01abc"), (PIECE, b"\x00de")]
    n = len(pi.reqs)
    assert phoneme(m, b"f").carry is False
    ticks(m, 20)
    assert utt_reqs(pi.reqs[n:]) == []


def test_close_ends_stream(up_m):
    m, pi = up_m
    more(m, b"abc")
    drain(m)
    assert m.peek(SP("sp_stream"), 1)[0] == SP("SP_S_OPEN")
    assert m.call(m.sym["speech_close"]).carry is False
    assert m.peek(SP("sp_stream"), 1)[0] == 0
    ticks(m, 40)
    assert pi.reqs[-1].cmd == BYE and state(m) == (SP("SP_OFF"), 0)


def test_close_noroom_ends_stream(up_m):
    """speech_close with no room for BYE returns NOROOM, the link stays up and the stream is ended:
    the next piece is a first."""
    m, pi = up_m
    more(m, b"abc")
    drain(m)
    say(m, b"a" * 600)
    say(m, b"b" * m.call(m.sym["speech_room"]).hl)
    r = m.call(m.sym["speech_close"])
    assert r.carry and r.a == NOROOM
    drain(m, 400)
    more(m, b"de")
    drain(m)
    assert pi.spoken[-1] == (PIECE, b"\x01de") and state(m)[0] == SP("SP_UP")


@pytest.mark.parametrize("name", ["speech_more", "speech_phoneme"])
def test_dropped_stream_aborts_added_utterance(up_m, name):
    """With the stream dropped, a piece begun with speech_add is given up (an ABORT record): its bytes
    are never played, and the next utterance is spoken alone."""
    m, pi = up_m
    pi.job_status = [INVALID]
    more(m, b"abc")
    drain(m)
    say(m, b"xyz", "speech_add")
    ticks(m, 5)                                 # its APPEND goes before the end
    assert any(r.cmd == APPEND and r.payload == b"\x00\x00xyz" for r in pi.reqs)
    assert say(m, b"de", name).carry is False
    if name == "speech_more":
        assert phoneme(m, b"").carry is False   # ends the dropped stream
    n = len(pi.reqs)
    assert phoneme(m, b"hello").carry is False
    drain(m)
    assert pi.spoken == [(PHONEME, b"hello")] and not any(r.cmd == PIECE for r in pi.reqs[n:])


def test_tick_cost(up_m):
    """T-states at 3.5 MHz: a tick with nothing to send, and the dearest tick of a 1024-byte text."""
    m, pi = up_m
    t0 = m.now_ms
    m.call(m.sym["speech_tick"], a=20)
    assert (m.now_ms - t0) * 3500 < 1600
    say(m, b"x" * 1024)
    worst = 0
    for _ in range(200):
        if not state(m)[1] & 1:
            break
        t0 = m.now_ms
        m.call(m.sym["speech_tick"], a=20)
        worst = max(worst, (m.now_ms - t0) * 3500)
        m.run_idle(20)
    print(f"dearest tick: {worst:.0f} T")
    assert pi.spoken == [(SPEAK, b"x" * 1024)] and worst < 26000


def test_tick_cost_escaped(up_m):
    """T-states at 3.5 MHz: the dearest tick of 1024 bytes that are all sent escaped."""
    m, pi = up_m
    text = b"(;)" * 341 + b"("
    say(m, text)
    worst = 0
    for _ in range(400):
        if not state(m)[1] & 1:
            break
        t0 = m.now_ms
        m.call(m.sym["speech_tick"], a=20)
        worst = max(worst, (m.now_ms - t0) * 3500)
        m.run_idle(20)
    print(f"dearest tick: {worst:.0f} T")
    assert pi.spoken == [(SPEAK, text)] and worst < 22000


WIRE_GOLDEN = Path(__file__).with_name("wire_golden.json")
STATUS = P["JP_CMD_STATUS"]


def _wire_scenario(m, name):
    if name == "x":
        say(m, b"x" * 1024)
    elif name == "bytes":
        say(m, bytes(range(256)) * 4, "speech_phoneme")
    elif name == "wrap":
        for i in range(8):                  # test_queue_wraps' set-up
            say(m, bytes([0x41 + i]) * 300)
            drain(m)
        end = SP("sp_q_end")
        tail = int.from_bytes(m.peek(SP("sp_qtail"), 2), "little")
        filler = end - tail - 120           # the escaped text starts about 110 bytes before the end
        if filler < 1:
            filler += SP("sp_q_end") - SP("sp_q")
        say(m, b"f" * filler)
        drain(m)
        before = int.from_bytes(m.peek(SP("sp_qtail"), 2), "little")
        say(m, WRAP_TEXT)
        after = int.from_bytes(m.peek(SP("sp_qtail"), 2), "little")
        assert after < before               # the text crossed the ring end
        text_at = before + m.peek(before, 16).find(WRAP_TEXT[:6])
        drain(m)
        return end - text_at                # text bytes before the ring end
    elif name == "select":
        m.call(m.sym["speech_select"], a=3)
    drain(m)


WRAP_TEXT = b"(;)" * 100                  # every byte escaped: two wire bytes each


def _check_wrap_crossing(reqs, k):
    """The piece holding text bytes k - 1 and k, either side of the ring end, stops at 48 payload wire
    bytes: the escaped byte after it does not fit as the 49th."""
    pieces = [q.payload[2:] if q.cmd == APPEND else q.payload for q in reqs if q.cmd in (APPEND, SPEAK)]
    pieces = [t for t in pieces if t and set(t) <= set(WRAP_TEXT)]
    assert b"".join(pieces) == WRAP_TEXT
    a = 0
    for t in pieces:
        if a < k < a + len(t):
            assert len(escape(b"\x00" + t)) - 1 == 48 and a + len(t) < len(WRAP_TEXT)
            return
        a += len(t)
    raise AssertionError(f"no piece crosses the ring end at text byte {k}")


@pytest.mark.parametrize("name", ["x", "bytes", "wrap", "select"])
def test_wire_unchanged(name):
    """Each request on the wire is the reference frame of what the Pi decoded, and the requests other than
    STATUS are those recorded in wire_golden.json before the request build was rewritten. Set
    WIRE_GOLDEN_WRITE=1 to record them."""
    m = machine()
    pi = PiModel(m)
    bring_up(m, pi)
    mark_w, mark_r = len(m.uart.sent), len(pi.reqs)
    k = _wire_scenario(m, name)
    reqs = pi.reqs[mark_r:]
    if name == "wrap":
        _check_wrap_crossing(reqs, k)
    wire = bytes(b for b, _ in m.uart.sent[mark_w:])
    assert wire == b"".join(frame_req(q.cmd, q.payload, q.seq) for q in reqs)
    got = [[q.cmd, q.payload.hex()] for q in reqs if q.cmd != STATUS]
    golden = json.loads(WIRE_GOLDEN.read_text()) if WIRE_GOLDEN.exists() else {}
    if os.environ.get("WIRE_GOLDEN_WRITE") == "1":
        golden[name] = got
        WIRE_GOLDEN.write_text(json.dumps(golden, indent=1) + "\n")
    assert got == golden[name]


def at_queue_end(m, back):
    """Empty queue, with the next record starting back bytes before the end."""
    addr = SP("sp_q_end") - back
    for name in ("sp_qhead", "sp_qtail", "sp_cur"):
        m.poke(SP(name), addr.to_bytes(2, "little"))


@pytest.mark.parametrize("back", [2, 4, 5, 103, 104, 105, 300])
def test_copy_at_queue_end(up_m, back):
    """100 bytes after a 4-byte header: the header split, the bytes split at each edge, ending on the last byte."""
    m, pi = up_m
    at_queue_end(m, back)
    text = bytes(range(0x41, 0x41 + 100))
    assert say(m, text).carry is False
    drain(m)
    assert pi.spoken == [(SPEAK, text)]


def test_one_byte_on_last_queue_byte(up_m):
    """The 4-byte header fills the queue to its last byte, which takes the one data byte."""
    m, pi = up_m
    at_queue_end(m, 5)
    assert say(m, b"Q").carry is False
    drain(m)
    assert pi.spoken == [(SPEAK, b"Q")]


def test_say_cost(up_m):
    """T-states at 3.5 MHz to queue 480 bytes."""
    m, pi = up_m
    t0 = m.now_ms
    assert say(m, b"x" * 480).carry is False
    cost = (m.now_ms - t0) * 3500
    print(f"speech_say, 480 bytes: {cost:.0f} T")
    assert cost < 13100
