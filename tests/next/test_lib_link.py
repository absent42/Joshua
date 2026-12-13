# SPDX-License-Identifier: MIT
import pytest

from harness import parse_sym
from libhelp import (LIB_BIN, P, PAYLOAD_ADDR, PiModel, bring_up, drain, machine, say, sent_bytes, start, state,
                     tick, ticks, wire_ok)

SPEAK, STATUS, SELECT, VOICE, PARAM, HELLO = (P["JP_CMD_" + c]
                                              for c in ("SPEAK", "STATUS", "SELECT", "VOICE", "PARAM", "HELLO"))
NOLINK, NOROM, TIMEOUT, NOENGINE, INVALID = (P["JP_ST_" + c]
                                             for c in ("NOLINK", "NOROM", "TIMEOUT", "NOENGINE", "INVALID"))

SYM = parse_sym(LIB_BIN.with_suffix(".sym"))


def SP(name):
    return SYM[name]


CMD_LINK = SP("SP_CMD_LINK")


@pytest.fixture
def m():
    return machine()


@pytest.fixture
def up_m():
    m = machine()
    pi = PiModel(m)
    bring_up(m, pi)
    return m, pi


def test_heartbeat_every_quarter_limit(up_m):            # idle 10: a STATUS every 2500 ms
    m, pi = up_m
    n0 = len(pi.reqs)
    ticks(m, 500)                                        # 10 s
    hb = [r for r in pi.reqs[n0:]]
    assert all(r.cmd == STATUS for r in hb) and 3 <= len(hb) <= 4
    assert len(pi.cmdlines) == 1 and state(m)[0] == SP("SP_UP")


def test_no_heartbeat_with_limit_0(m):
    pi = PiModel(m)
    bring_up(m, pi, idle=0)
    n0 = len(pi.reqs)
    ticks(m, 1000)
    assert len(pi.reqs) == n0


def test_heartbeat_counts_from_last_reply(up_m):
    m, pi = up_m
    ticks(m, 100)                                        # 2 s of silence
    say(m, b"hi")
    drain(m)
    ticks(m, 15)                                         # the poll after the SPEAK has seen it finished
    n0 = len(pi.reqs)
    ticks(m, 100)                                        # 2 s after the SPEAK reply: not yet due
    assert len(pi.reqs) == n0
    ticks(m, 40)
    assert [r.cmd for r in pi.reqs[n0:]] == [STATUS]


def test_poll_while_speaking_and_done_flag(up_m):
    m, pi = up_m
    pi.speaking, pi.used, pi.done = 1, 1, 0              # done counter held behind the ticket
    say(m, b"long speech")
    drain(m)
    assert state(m)[1] & 0b010                           # bit 1 from the accepted SPEAK
    ticks(m, 15)                                         # 300 ms: the first STATUS reply sets bit 2
    assert state(m)[1] & 0b110 == 0b110
    n0 = len(pi.reqs)
    ticks(m, 50)                                         # 1 s
    assert 4 <= len([r for r in pi.reqs[n0:] if r.cmd == STATUS]) <= 6
    pi.speaking, pi.used, pi.done = 0, 0, None
    ticks(m, 15)
    assert state(m)[1] & 0b110 == 0


def test_refresh(up_m):
    m, pi = up_m
    pi.engine = 3
    n0 = len(pi.reqs)
    assert m.call(m.sym["speech_refresh"]).carry is False
    assert state(m)[1] & 1
    ticks(m, 3)
    assert [r.cmd for r in pi.reqs[n0:]] == [STATUS]
    assert m.peek(m.call(m.sym["speech_status"]).hl, 5)[3] == 3


MARK = P.get("JP_CMD_MARK", 0x0E)


def test_mark_asks_and_reads(up_m):
    m, pi = up_m
    pi.mark = bytes([3, 7, 0, 4, 1])
    n0 = len(pi.reqs)
    assert m.peek(m.call(m.sym["speech_mark"]).hl, 5) == bytes(5)   # nothing answered yet
    assert state(m)[1] & 1
    ticks(m, 3)
    assert [r.cmd for r in pi.reqs[n0:]] == [MARK]
    assert m.peek(m.call(m.sym["speech_mark"]).hl, 5) == bytes([3, 7, 0, 4, 1])


def test_mark_and_refresh_both_go(up_m):
    m, pi = up_m
    n0 = len(pi.reqs)
    m.call(m.sym["speech_mark"])
    m.call(m.sym["speech_refresh"])
    ticks(m, 4)
    assert sorted(r.cmd for r in pi.reqs[n0:]) == [STATUS, MARK]


def test_mark_takes_turns_with_the_queue(up_m):
    m, pi = up_m
    say(m, b"y" * 600)
    for _ in range(40):
        m.call(m.sym["speech_mark"])
        tick(m)
    assert pi.spoken == [(SPEAK, b"y" * 600)]
    assert [r.cmd for r in pi.reqs].count(MARK) >= 10


def test_mark_every_tick_keeps_the_status_poll(up_m):
    m, pi = up_m
    pi.speaking, pi.used, pi.done = 1, 1, 0
    say(m, b"long speech")
    drain(m)
    assert state(m)[1] & 0b010
    pi.speaking, pi.used, pi.done = 0, 0, None           # the Pi has finished it
    for _ in range(15):                                  # 300 ms, MARK asked before every tick
        m.call(m.sym["speech_mark"])
        tick(m)
    assert state(m)[1] & 0b110 == 0


def test_mark_when_off_sends_nothing(m):
    pi = PiModel(m)
    assert m.peek(m.call(m.sym["speech_mark"]).hl, 5) == bytes(5)
    bring_up(m, pi)
    ticks(m, 3)
    assert MARK not in [r.cmd for r in pi.reqs]


def test_late_tick_with_reply_waiting_is_not_a_timeout(up_m):
    m, pi = up_m
    m.call(m.sym["speech_refresh"])
    tick(m)                                              # STATUS goes out
    m.run_idle(5000)                                     # the program was busy; the reply sits in Rx
    m.call(m.sym["speech_tick"], a=255)
    assert state(m)[0] == SP("SP_UP") and len(pi.cmdlines) == 1


def test_link_lost_during_appends_resends_from_0(up_m):
    m, pi = up_m
    say(m, b"y" * 300)
    ticks(m, 4)
    pi.kill()
    ticks(m, 150)
    assert len(pi.cmdlines) == 2 and state(m)[0] == SP("SP_UP")
    assert pi.spoken == [(SPEAK, b"y" * 300)]
    assert all(b not in pi.shell_junk for b in b"\n\r;")


def test_link_lost_with_speak_in_flight_not_resent(up_m):
    m, pi = up_m
    pi.drop = {SPEAK}
    say(m, b"once")
    ticks(m, 80)                                         # 1 s reply wait runs out, reopen
    pi.drop = set()
    ticks(m, 150)
    assert state(m)[0] == SP("SP_UP") and pi.spoken == []
    assert [r.cmd for r in pi.reqs].count(SPEAK) == 1 and len(pi.cmdlines) == 2
    assert m.call(m.sym["speech_error"]).a == TIMEOUT


@pytest.mark.parametrize("fault", ["bad_xor", "wrong_seq", "wrong_cmd", "badframe_status", "nodaemon_status",
                                   "long_reply"])
def test_bad_reply_reopens(up_m, fault):
    m, pi = up_m
    pi.fault_once = fault
    m.call(m.sym["speech_refresh"])
    ticks(m, 150)
    assert len(pi.cmdlines) == 2 and state(m)[0] == SP("SP_UP")


def test_settings_replayed_after_reopen(up_m):
    m, pi = up_m
    m.call(m.sym["speech_select"], a=3)
    m.poke(0xC400, b"al2")
    m.call(m.sym["speech_voice"], hl=0xC400, bc=3 << 8)
    m.call(m.sym["speech_param"], a=2, de=5)             # speed
    m.call(m.sym["speech_param"], a=5, de=200)           # volume
    m.call(m.sym["speech_param"], a=1, de=7)             # pitch, after speed
    drain(m)
    pi.settings.clear()
    pi.kill()
    m.call(m.sym["speech_refresh"])
    ticks(m, 200)
    assert pi.settings == [(SELECT, b"\x03"), (VOICE, b"al2"), (PARAM, b"\x02\x05"),
                           (PARAM, b"\x05\xc8"), (PARAM, b"\x01\x07")]
    assert state(m)[0] == SP("SP_UP")


def test_replay_speed_last_when_it_was_set_last(up_m):
    m, pi = up_m
    m.call(m.sym["speech_param"], a=1, de=7)
    m.call(m.sym["speech_param"], a=2, de=5)
    drain(m)
    pi.settings.clear()
    pi.kill()
    m.call(m.sym["speech_refresh"])
    ticks(m, 200)
    assert pi.settings == [(PARAM, b"\x01\x07"), (PARAM, b"\x02\x05")]


def test_select_and_reset_clear_the_memory(up_m):
    m, pi = up_m
    m.poke(0xC400, b"al2")
    m.call(m.sym["speech_voice"], hl=0xC400, bc=3 << 8)
    m.call(m.sym["speech_param"], a=5, de=9)
    m.call(m.sym["speech_select"], a=4)                  # forgets the voice and the volume
    m.call(m.sym["speech_param"], a=3, de=1)
    m.call(m.sym["speech_param"], a=0, de=0)             # RESET forgets the values
    m.call(m.sym["speech_param"], a=4, de=2)
    drain(m)
    pi.settings.clear()
    pi.kill()
    m.call(m.sym["speech_refresh"])
    ticks(m, 200)
    assert pi.settings == [(SELECT, b"\x04"), (PARAM, b"\x04\x02")]


def test_refused_setting_not_replayed(up_m):
    m, pi = up_m
    pi.setting_status = {VOICE: NOROM}
    m.poke(0xC400, b"al2")
    m.call(m.sym["speech_voice"], hl=0xC400, bc=3 << 8)
    drain(m)
    assert m.call(m.sym["speech_error"]).a == NOROM
    pi.settings.clear()
    pi.kill()
    m.call(m.sym["speech_refresh"])
    ticks(m, 200)
    assert pi.settings == []


def test_replay_goes_on_after_a_refusal(up_m):
    m, pi = up_m
    m.call(m.sym["speech_select"], a=3)
    m.call(m.sym["speech_param"], a=5, de=9)
    drain(m)
    pi.settings.clear()
    pi.setting_status = {SELECT: NOENGINE}
    pi.kill()
    m.call(m.sym["speech_refresh"])
    ticks(m, 200)
    assert pi.settings == [(PARAM, b"\x05\x09")] and state(m)[0] == SP("SP_UP")
    assert m.call(m.sym["speech_error"]).a == NOENGINE


def test_failed_open_drops_speech_keeps_settings(m):
    pi = PiModel(m, present=False)
    start(m, 10)
    m.call(m.sym["speech_select"], a=3)
    say(m, b"stale")
    ticks(m, 200)                                        # attempt failed: WAIT
    r = say(m, b"refused")
    assert r.carry and r.a == NOLINK
    pi.present = True
    ticks(m, 600)
    assert state(m)[0] == SP("SP_UP")
    drain(m)
    assert pi.spoken == [] and pi.settings == [(SELECT, b"\x03")]


def test_flags_clear_when_link_lost(up_m):
    m, pi = up_m
    pi.speaking, pi.used, pi.done = 1, 1, 0
    say(m, b"talk")
    drain(m)
    pi.present = False
    pi.kill()
    ticks(m, 200)
    assert state(m)[0] == SP("SP_WAIT") and state(m)[1] & 0b110 == 0


def test_flapping_link_ends_down(up_m):
    m, pi = up_m
    for _ in range(9):
        pi.kill()
        m.call(m.sym["speech_refresh"])
        ticks(m, 120)
    assert state(m)[0] == SP("SP_DOWN")


def test_noise_flood_while_up(up_m):
    m, pi = up_m
    pi.kill()
    for _ in range(20):
        m.uart.feed(b"[  12.345678] systemd: noise\r\n" * 12)
        t0 = m.now_ms
        m.call(m.sym["speech_tick"], a=20)
        assert m.now_ms - t0 < 3              # bounded work per tick at 3.5 MHz
        m.run_idle(20)
    m.call(m.sym["speech_refresh"])           # stray bytes are dropped; the next request finds the loss
    ticks(m, 150)
    assert len(pi.cmdlines) == 2 and state(m)[0] == SP("SP_UP")


def test_start_again_while_up(up_m):
    m, pi = up_m
    say(m, b"x" * 500)
    tick(m)
    start(m, 10)
    ticks(m, 80)
    assert state(m)[0] == SP("SP_UP") and len(pi.cmdlines) == 2
    drain(m)
    assert pi.spoken == []


STOP = P["JP_CMD_STOP"]


def room(m):
    return m.call(m.sym["speech_room"]).hl


def test_refused_setting_not_remembered_on_the_256th_status(up_m):
    m, pi = up_m
    m.poke(m.sym["sp_errn"], b"\xFF")
    pi.setting_status = {SELECT: NOENGINE}
    m.call(m.sym["speech_select"], a=4)
    drain(m)
    assert m.peek(m.sym["sp_m_have"], 1)[0] == 0


def test_error_survives_a_tick_inside_speech_error():
    """Sweep: the tick that records a refusal lands at every instruction boundary of speech_error.
    The status must come from that call or the next, never be lost."""
    t = 1
    while True:
        m = machine()
        pi = PiModel(m)
        bring_up(m, pi)
        pi.setting_status = {SELECT: NOENGINE}
        m.call(m.sym["speech_select"], a=4)
        for _ in range(50):
            if m.peek(m.sym["sp_xstate"], 1)[0] and m.peek(m.sym["sp_xcmd"], 1)[0] == SELECT:
                break
            tick(m)
        else:
            raise AssertionError("SELECT never sent")
        regs, landed = m.call_interrupted(m.sym["speech_error"], t, m.sym["speech_tick"], isr_a=20)
        if landed is None:
            break
        assert m.peek(m.sym["sp_xstate"], 1)[0] == 0
        assert NOENGINE in (regs.a, m.call(m.sym["speech_error"]).a), landed
        assert m.call(m.sym["speech_error"]).zero
        t = landed + 1
    assert t > 1


def test_error_read_once(up_m):
    m, pi = up_m
    pi.setting_status = {SELECT: NOENGINE}
    m.call(m.sym["speech_select"], a=4)
    drain(m)
    r = m.call(m.sym["speech_error"])
    assert r.a == NOENGINE and not r.zero and not r.carry
    r = m.call(m.sym["speech_error"])
    assert r.a == 0 and r.zero


def err(m):
    """speech_error, then speech_error_cmd: (status, command)."""
    return m.call(m.sym["speech_error"]).a, m.call(m.sym["speech_error_cmd"]).a


def voice(m, name=b"al2"):
    m.poke(0xC400, name)
    m.call(m.sym["speech_voice"], hl=0xC400, bc=len(name) << 8)


def tick_to_error(m, n):
    """Tick until speech_error reports a status; (status, command)."""
    for _ in range(n):
        tick(m)
        st = m.call(m.sym["speech_error"]).a
        if st:
            return st, m.call(m.sym["speech_error_cmd"]).a
    raise AssertionError(f"no status in {n} ticks, state {state(m)}")


def test_error_cmd_refused_setting(up_m):
    m, pi = up_m
    pi.setting_status = {SELECT: NOENGINE}
    m.call(m.sym["speech_select"], a=4)
    drain(m)
    assert err(m) == (NOENGINE, SELECT)


def test_error_cmd_refused_voice_and_text(up_m):
    m, pi = up_m
    pi.setting_status = {VOICE: NOROM}
    voice(m)
    drain(m)
    assert err(m) == (NOROM, VOICE)
    pi.job_status = [INVALID]
    say(m, b"x")
    drain(m)
    assert err(m) == (INVALID, SPEAK)


def test_error_cmd_timeout(up_m):
    m, pi = up_m
    pi.drop_once = {STATUS}
    m.call(m.sym["speech_refresh"])
    assert tick_to_error(m, 100) == (TIMEOUT, STATUS)
    ticks(m, 150)
    assert state(m)[0] == SP("SP_UP")


def test_error_cmd_no_pi(m):
    PiModel(m, present=False)
    start(m)
    assert tick_to_error(m, 13000 // 20)[1] == CMD_LINK


def test_error_cmd_failed_confirming_hello(m):
    pi = PiModel(m)
    pi.drop = {HELLO}
    start(m)
    assert tick_to_error(m, 13000 // 20) == (TIMEOUT, CMD_LINK)


def test_error_cmd_latched(up_m):
    m, pi = up_m
    pi.setting_status = {SELECT: NOENGINE}
    m.call(m.sym["speech_select"], a=4)
    drain(m)
    assert m.call(m.sym["speech_error"]).a == NOENGINE
    pi.job_status = [INVALID]
    say(m, b"x")
    drain(m)
    assert m.call(m.sym["speech_error_cmd"]).a == SELECT
    assert err(m) == (INVALID, SPEAK)


def test_error_cmd_none(m):
    pi = PiModel(m)
    start(m)
    assert m.call(m.sym["speech_error_cmd"]).a == CMD_LINK
    bring_up(m, pi)
    pi.setting_status = {SELECT: NOENGINE}
    m.call(m.sym["speech_select"], a=4)
    drain(m)
    assert err(m) == (NOENGINE, SELECT)
    assert err(m) == (0, CMD_LINK)
    m.call(m.sym["speech_select"], a=4)
    drain(m)
    assert m.call(m.sym["speech_error"]).a == NOENGINE
    start(m)
    assert m.call(m.sym["speech_error_cmd"]).a == CMD_LINK


def test_error_cmd_pair_survives_a_tick():
    """Sweep: with a refused VOICE unread, the tick that records a refused SELECT lands at every
    instruction boundary of speech_error. Each status comes with its own command, never the other's."""
    pairs = {(NOROM, VOICE), (NOENGINE, SELECT)}
    t = 1
    while True:
        m = machine()
        pi = PiModel(m)
        bring_up(m, pi)
        pi.setting_status = {VOICE: NOROM, SELECT: NOENGINE}
        voice(m)
        drain(m)
        m.call(m.sym["speech_select"], a=4)
        for _ in range(50):
            if m.peek(m.sym["sp_xstate"], 1)[0] and m.peek(m.sym["sp_xcmd"], 1)[0] == SELECT:
                break
            tick(m)
        else:
            raise AssertionError("SELECT never sent")
        regs, landed = m.call_interrupted(m.sym["speech_error"], t, m.sym["speech_tick"], isr_a=20)
        if landed is None:
            break
        first = (regs.a, m.call(m.sym["speech_error_cmd"]).a)
        second = err(m)
        assert first in pairs, (landed, first)
        assert second in pairs | {(0, CMD_LINK)}, (landed, second)
        assert (NOENGINE, SELECT) in (first, second), landed
        t = landed + 1
    assert t > 1


def test_stop_sent_again_when_its_exchange_fails(up_m):
    m, pi = up_m
    pi.speaking, pi.used, pi.done = 1, 1, 0
    say(m, b"talking")
    drain(m)
    pi.drop_once = {STOP}
    m.call(m.sym["speech_stop"])
    ticks(m, 150)
    assert state(m)[0] == SP("SP_UP") and len(pi.cmdlines) == 2
    assert [r.cmd for r in pi.reqs].count(STOP) == 2
    say(m, b"after")
    drain(m)
    assert pi.spoken[-1] == (SPEAK, b"after")


def test_close_in_wait_leaves_no_work(m):
    PiModel(m, present=False)
    start(m, 10)
    ticks(m, 200)
    assert state(m)[0] == SP("SP_WAIT")
    m.call(m.sym["speech_select"], a=3)
    assert state(m)[1] & 1
    m.call(m.sym["speech_close"])
    assert state(m) == (SP("SP_OFF"), 0)


def test_room_comes_back_after_a_failed_open(m):
    PiModel(m, present=False)
    start(m, 10)
    empty = room(m)
    say(m, b"z" * 1000)
    assert room(m) < empty - 1000
    ticks(m, 200)
    assert state(m)[0] == SP("SP_WAIT") and room(m) == empty


def _ticks_to_wait():
    m = machine()
    PiModel(m, present=False)
    start(m, 10)
    n = 0
    while state(m)[0] == SP("SP_OPENING"):
        tick(m)
        n += 1
    return n


@pytest.mark.parametrize("name", ["speech_say", "speech_add"])
def test_call_interrupted_by_the_failing_open_tick_is_dropped(name):
    """Sweep: the tick that fails the open attempt lands at every instruction boundary of an
    utterance call. Whatever the call queued must be dropped with the rest, not spoken later and
    not joined to the next utterance."""
    n = _ticks_to_wait()
    t = 1
    while True:
        m = machine()
        pi = PiModel(m, present=False)
        start(m, 10)
        ticks(m, n - 1)
        assert state(m)[0] == SP("SP_OPENING")
        m.poke(PAYLOAD_ADDR, b"late")
        regs, landed = m.call_interrupted(m.sym[name], t, m.sym["speech_tick"], isr_a=20, hl=PAYLOAD_ADDR, bc=4)
        if landed is None:
            break
        assert state(m)[0] == SP("SP_WAIT")
        pi.present = True
        ticks(m, 600)
        assert state(m)[0] == SP("SP_UP")
        r = say(m, b"next")
        if r.carry:                                      # it continued the dropped speech_add piece
            assert name == "speech_add" and r.a == NOLINK
            assert not say(m, b"next").carry
        drain(m)
        assert pi.spoken == [(SPEAK, b"next")], landed
        t = landed + 1
    assert t > 1


def test_queue_is_served_between_status_polls_with_slow_ticks(up_m):
    m, pi = up_m
    pi.speaking, pi.used, pi.done = 1, 1, 0
    say(m, b"one")
    drain(m)
    say(m, b"two")
    ticks(m, 12, ms=250)
    assert [t for _, t in pi.spoken] == [b"one", b"two"]


def test_queue_is_served_with_a_refresh_every_tick(up_m):
    m, pi = up_m
    say(m, b"hello")
    for _ in range(20):
        m.call(m.sym["speech_refresh"])
        tick(m)
    assert pi.spoken == [(SPEAK, b"hello")]


def test_own_speech_flag_kept_through_a_reopen(up_m):
    m, pi = up_m
    pi.speaking, pi.used, pi.done = 1, 1, 0
    say(m, b"long speech")
    drain(m)
    assert state(m)[1] & 0b010
    pi.kill()
    ticks(m, 150)
    assert state(m)[0] == SP("SP_UP") and len(pi.cmdlines) == 2
    assert state(m)[1] & 0b010
    pi.speaking, pi.used, pi.done = 0, 0, None
    ticks(m, 15)
    assert state(m)[1] & 0b110 == 0


def test_own_speech_flag_clears_when_the_daemon_has_nothing(up_m):
    m, pi = up_m
    pi.speaking, pi.used, pi.done = 1, 1, 0
    say(m, b"long speech")
    drain(m)
    pi.speaking, pi.used, pi.done = 0, 0, 200            # a restarted daemon: counters unrelated
    ticks(m, 15)
    assert state(m)[1] & 0b010 == 0


def test_every_seq_value_goes_and_wraps(up_m):            # the confirming HELLO is SEQ 1
    m, pi = up_m
    for _ in range(300):
        m.call(m.sym["speech_refresh"])
        drain(m)
    seqs = [r.seq for r in pi.reqs]
    assert seqs[:300] == [(i + 1) & 0xFF for i in range(300)]
    raw = sent_bytes(m)
    assert wire_ok(raw[raw.index(b"\n") + 1:])
    assert len(pi.cmdlines) == 1 and state(m)[0] == SP("SP_UP")


def test_reopen_keeps_the_prescaler():
    m = machine()
    m.nr[0x7F] = 3                                       # not 0xFF: the UART is left as found
    m.uart.prescaler = 124
    pi = PiModel(m)
    start(m, 10)
    ticks(m, 60)
    assert state(m)[0] == SP("SP_UP")
    mark = len(m.port_log)
    pi.kill()
    m.call(m.sym["speech_refresh"])
    ticks(m, 150)
    assert len(pi.cmdlines) == 2 and m.uart.prescaler == 124
    assert not [v for p, v, _ in m.port_log[mark:] if p == 0x143B or (p == 0x153B and v & 0x10)]


def test_setting_answered_late_is_no_error(up_m):
    m, pi = up_m
    pi.late_once = {SELECT: 100}
    m.call(m.sym["speech_select"], a=3)
    m.call(m.sym["speech_param"], a=2, de=5)
    drain(m)
    assert pi.settings == [(SELECT, b"\x03"), (PARAM, b"\x02\x05")] and len(pi.cmdlines) == 1
    assert m.call(m.sym["speech_error"]).a == 0


def test_setting_unanswered_by_daemon_goes_again(up_m):
    m, pi = up_m
    pi.late_once = {SELECT: 400}                         # the link answers NODAEMON and exits
    m.call(m.sym["speech_select"], a=3)
    m.call(m.sym["speech_param"], a=2, de=5)
    ticks(m, 200)
    # the daemon took the first SELECT; the library sends it again after the reopen
    assert pi.settings == [(SELECT, b"\x03"), (SELECT, b"\x03"), (PARAM, b"\x02\x05")]
    assert len(pi.cmdlines) == 2
    assert state(m)[0] == SP("SP_UP")
    assert m.call(m.sym["speech_error"]).a == P["JP_ST_NODAEMON"]
    assert m.call(m.sym["speech_error_cmd"]).a == SELECT


def test_model_link_waits_match_the_link():
    import re
    from libhelp import ROOT
    src = (ROOT / "pi" / "client" / "link.c").read_text()
    waits = {k: int(v) for k, v in re.findall(r"#define (FAST|SLOW)_TIMEOUT_MS (\d+)", src)}
    assert waits == {"FAST": PiModel.LINK_FAST_MS, "SLOW": PiModel.LINK_SLOW_MS}
