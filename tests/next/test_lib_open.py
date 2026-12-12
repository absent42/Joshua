# SPDX-License-Identifier: MIT
import pytest

from harness import PORT_UART_RX, PORT_UART_SEL, parse_sym
from libhelp import (HELLO_PAYLOAD, LIB_BIN, P, PiModel, bring_up, drain, frame_writes, machine, rep, say,
                     sent_bytes, shell, speed_mismatch, start, state, tick, ticks)
from test_proto_files import load_vectors

NODAEMON = P["JP_ST_NODAEMON"]
NOLINK = P["JP_ST_NOLINK"]
OK = P["JP_ST_OK"]
HELLO = P["JP_CMD_HELLO"]
STATUS = P["JP_CMD_STATUS"]
SPEAK = P["JP_CMD_SPEAK"]

SYM = parse_sym(LIB_BIN.with_suffix(".sym"))


def SP(name):
    return SYM[name]


# 115200 prescalers indexed by NR 0x11 AND 7: video timings 0..6 (28.000 to 33.000 MHz); 7 is stored as 0.
SPEC_TABLE = [243, 248, 256, 260, 269, 278, 286, 243]


@pytest.fixture
def m():
    return machine()


def open_old_shell(m, **kw):
    """Open against the scripted shell of libhelp.shell, which types `joshua link 0`."""
    shell(m, **kw)
    start(m, 0)
    ticks(m, 60)
    return state(m)[0]


def attach(m, idle=3):
    return m.call(m.sym["speech_attach"], a=idle)


def ticks_to_up(m, limit_ms):
    """Tick until UP; the milliseconds it took, failing past limit_ms."""
    t0 = m.now_ms
    while state(m)[0] != SP("SP_UP"):
        tick(m)
        assert m.now_ms - t0 < limit_ms, state(m)
    return m.now_ms - t0


def test_attach_uses_a_link_up(m):
    pi = PiModel(m)
    pi.link = True                                  # left up by an earlier program
    r = attach(m)
    assert r.a == 0 and not r.carry
    ticks_to_up(m, 100)
    assert pi.cmdlines == [] and 0x15 not in sent_bytes(m)
    assert [r.cmd for r in pi.reqs] == [HELLO]
    assert m.peek(m.call(m.sym["speech_hello"]).hl, 6) == pi.hello
    assert m.nr_writes == [(0xA0, 0x30), (0xA2, 0xD2)]


def test_attach_opens_when_no_link(m):
    pi = PiModel(m)
    attach(m, 3)
    ticks_to_up(m, 1000)                            # not the 10 s wait of a failed attempt
    assert pi.cmdlines == [b"joshua link 3\n"]
    assert m.call(m.sym["speech_error"]).a == 0


@pytest.mark.parametrize("fault", ["wrong_seq", "wrong_cmd", "bad_xor", "badframe_status", "nodaemon_status"])
def test_attach_bad_reply_opens(m, fault):
    pi = PiModel(m)
    pi.link = True
    pi.fault_once = fault
    attach(m, 3)
    ticks_to_up(m, 1000)
    assert pi.cmdlines == [b"joshua link 3\n"]
    assert m.call(m.sym["speech_error"]).a == 0


def test_attach_drops_stale_reply_in_rx(m):
    pi = PiModel(m)
    pi.link = True
    m.uart.feed(rep(STATUS, 0x37, OK, bytes(5)), after_ms=0)   # left by a program reset mid-exchange
    attach(m, 3)
    ticks_to_up(m, 1000)
    assert pi.cmdlines == [] and [r.cmd for r in pi.reqs] == [HELLO]
    assert m.call(m.sym["speech_error"]).a == 0


def test_attach_stale_reply_before_hello_reply_opens(m):
    pi = PiModel(m)
    pi.link = True
    pi.fault_once = "stale_first"
    attach(m, 3)
    ticks_to_up(m, 1000)
    assert pi.cmdlines == [b"joshua link 3\n"]
    assert m.call(m.sym["speech_error"]).a == 0
    assert m.peek(m.call(m.sym["speech_hello"]).hl, 6) == pi.hello


def test_attach_hello_reply_twice(m):
    pi = PiModel(m)
    pi.link = True
    pi.fault_once = "twice"
    attach(m, 3)
    ticks_to_up(m, 100)
    say(m, b"hi")
    drain(m)
    assert pi.cmdlines == [] and pi.spoken == [(SPEAK, b"hi")]
    assert state(m)[0] == SP("SP_UP") and m.call(m.sym["speech_error"]).a == 0


@pytest.mark.parametrize("ms", [20, 17, 1])
def test_open_ok(m, ms):
    pi = PiModel(m)
    start(m, 10)
    assert state(m) == (SP("SP_OPENING"), 1)           # bit 0 is set throughout OPENING
    n = 0
    while state(m)[0] == SP("SP_OPENING"):
        tick(m, ms)
        n += 1
        assert n * ms < 3000
    assert state(m)[0] == SP("SP_UP")
    assert pi.cmdlines == [b"joshua link 10\n"]
    assert [r.cmd for r in pi.reqs] == [HELLO] and pi.reqs[0].seq == 1
    assert m.nr_writes == [(0xA0, 0x30), (0xA2, 0xD2)]
    assert m.peek(m.call(m.sym["speech_hello"]).hl, 6) == bytes([2, 0, 6, 0x19, 16, 0])


def test_open_byte_order_and_quiet(m):
    PiModel(m)
    start(m, 10)
    ticks(m, 40)
    sent = m.uart.sent
    assert bytes(b for b, _ in sent[:2]) == b"\x15\x15"
    assert sent[1][1] - sent[0][1] >= 400
    assert sent[2][1] - sent[1][1] >= 10
    assert b"\n" not in bytes(b for b, _ in sent[:2])


@pytest.mark.parametrize("idle,line", [(0, b"joshua link 0\n"), (7, b"joshua link 7\n"), (255, b"joshua link 255\n")])
def test_idle_limit_typed(m, idle, line):
    pi = PiModel(m)
    start(m, idle)
    ticks(m, 40)
    assert pi.cmdlines == [line]


def test_tick_never_writes_243b(m):
    PiModel(m)
    start(m, 10)
    mark = len(m.port_log)
    ticks(m, 60)
    assert state(m)[0] == SP("SP_UP")
    assert all(p != 0x243B for p, _, _ in m.port_log[mark:])


NR_PORTS = (0x243B, 0x253B)


def nr_port_use(m):
    return [p for p, _, _ in m.port_log if p in NR_PORTS] + [p for p, _ in m.in_log if p in NR_PORTS]


@pytest.mark.parametrize("nr7f", [0x00, 0xFF])
@pytest.mark.parametrize("entry", ["speech_start", "speech_attach"])
def test_start_ignores_243b_selection(m, entry, nr7f):
    m.nr[0x7F] = nr7f
    m.nr_select = 0x44
    m.call(m.sym[entry], a=10)
    assert nr_port_use(m) == [] and m.nr_select == 0x44


def test_start_keeps_other_a0_bits(m):
    m.nr[0xA0] = 0x89
    start(m, 10)
    assert m.nr[0xA0] == 0xB9 and m.nr_writes[0] == (0xA0, 0xB9)


def test_uart_select_restored(m):
    PiModel(m)
    start(m, 10)
    for _ in range(60):
        m._port_out(0x153B, 0x00)          # the program selects the ESP UART
        tick(m)
        assert m.uart.select == 0
    assert state(m)[0] == SP("SP_UP") and not m.uart.esp_sent


def test_off_touches_no_port(m):
    mark = len(m.port_log)
    ticks(m, 5)
    assert len(m.port_log) == mark and state(m) == (SP("SP_OFF"), 0)


def test_no_pi_first_attempt(m):
    PiModel(m, present=False)
    start(m, 10)
    t = 0
    while state(m)[0] == SP("SP_OPENING"):
        tick(m)
        t += 20
        assert t < 4000
    assert state(m)[0] == SP("SP_WAIT") and 2400 <= t <= 2700
    assert m.call(m.sym["speech_error"]).a == NOLINK
    assert m.call(m.sym["speech_error"]).zero
    assert m.nr_writes == [(0xA0, 0x30)]


def test_nodaemon_first_attempt(m):
    PiModel(m, daemon=False)
    start(m, 10)
    ticks(m, 60)
    assert state(m)[0] == SP("SP_WAIT") and m.call(m.sym["speech_error"]).a == NODAEMON


def test_nodaemon_vector_ends_the_attempt(m):
    vec = {v["name"]: v["frame_hex"] for v in load_vectors()}
    assert open_old_shell(m, hello=bytes.fromhex(vec["hello_reply_nodaemon"])) == SP("SP_WAIT")
    assert m.call(m.sym["speech_error"]).a == NODAEMON


def test_wrong_proto_is_down(m):
    pi = PiModel(m, proto=3)                        # a later daemon that has dropped protocol 2
    start(m, 10)
    ticks(m, 60)
    assert state(m)[0] == SP("SP_DOWN") and m.call(m.sym["speech_error"]).a == NOLINK
    assert len(pi.cmdlines) == 1


def test_attach_wrong_proto_is_down(m):
    pi = PiModel(m, proto=3)
    pi.link = True
    attach(m, 3)
    ticks(m, 10)
    assert state(m)[0] == SP("SP_DOWN") and m.call(m.sym["speech_error"]).a == NOLINK
    assert pi.cmdlines == []                        # from the probe's reply, not a fallback open


def test_hello_carries_version(m):
    pi = PiModel(m)
    start(m, 10)
    ticks_to_up(m, 1000)
    hellos = [r.payload for r in pi.reqs if r.cmd == HELLO]
    assert hellos == [bytes([2, P["JP_CLIENT_LIB"], SP("SP_LIB_MAJOR"), SP("SP_LIB_MINOR")])]


def test_scan_accepts_newer_link(m):
    later = rep(HELLO, 0, P["JP_ST_OK"], bytes([3, 0, 7, 0x19, 16, 0]))   # a later joshua link's own HELLO
    assert open_old_shell(m, hello=later) == SP("SP_UP")


def test_retries_then_down(m):
    pi = PiModel(m, present=False)
    start(m, 10)
    ticks(m, 8 * (2600 + 10000) // 20 + 50)
    assert state(m)[0] == SP("SP_DOWN") and len(pi.cmdlines) == 8


def down(m):
    """No Pi: eight failed attempts, then DOWN."""
    pi = PiModel(m, present=False)
    start(m, 10)
    ticks(m, 8 * (2600 + 10000) // 20 + 50)
    assert state(m)[0] == SP("SP_DOWN")
    return pi


def test_restart_touches_no_port(m):
    down(m)
    outs, ins = len(m.port_log), len(m.in_log)
    m.call(SP("speech_restart"), a=7)
    assert (len(m.port_log), len(m.in_log)) == (outs, ins)
    assert state(m)[0] == SP("SP_OPENING") and m.peek(SP("sp_cmdline"), 14) == b"joshua link 7\n"


def test_restart_from_down_reaches_up(m):
    pi = down(m)
    pi.present = True
    frame, prescaler = m.uart.frame, m.uart.prescaler
    m.call(SP("speech_restart"), a=10)
    ticks(m, 600)
    assert state(m)[0] == SP("SP_UP") and pi.cmdlines[-1] == b"joshua link 10\n"
    assert (m.uart.frame, m.uart.prescaler) == (frame, prescaler)


def test_restart_in_place_of_a_tick(m):
    """A frame handler that calls speech_restart in DOWN and speech_tick otherwise."""
    pi = PiModel(m, present=False)
    start(m, 10)
    for _ in range(8 * 640 + 700):
        if state(m)[0] == SP("SP_DOWN"):
            pi.present = True
            m.call(SP("speech_restart"), a=10)
            m.run_idle(20)
        else:
            tick(m)
        if state(m)[0] == SP("SP_UP"):
            break
    assert state(m)[0] == SP("SP_UP") and pi.cmdlines[-1] == b"joshua link 10\n"


def test_restart_from_up_reopens(m):
    pi = PiModel(m)
    bring_up(m, pi)
    say(m, b"x" * 500)
    tick(m)
    m.call(SP("speech_restart"), a=10)
    ticks(m, 80)
    assert state(m)[0] == SP("SP_UP") and len(pi.cmdlines) == 2
    drain(m)
    assert pi.spoken == []


ERR_BYTES = [(b"\x41" * 20, True)]
GOOD_BYTES = [(b"\x42" * 40, False)]


def speed():
    return P["JP_ST_SPEED"]


def attempt(m, limit_ms=15000):
    """Tick through the open attempt under way, or the next one: (state after it, speech_error)."""
    t = 0
    while state(m)[0] != SP("SP_OPENING"):
        tick(m)
        t += 20
        assert t < limit_ms
    while state(m)[0] == SP("SP_OPENING"):
        tick(m)
        t += 20
        assert t < limit_ms
    return state(m)[0], m.call(m.sym["speech_error"]).a


def mismatch(m, parts, **kw):
    pi = PiModel(m, **kw)
    speed_mismatch(m, pi, parts)
    start(m, 10)
    return pi


def test_speed_on_flagged_bytes(m):
    mismatch(m, [[(b"\x41", True), (b"\x42", False)] * 40], present=False)
    assert attempt(m) == (SP("SP_WAIT"), speed())
    got = [attempt(m) for _ in range(7)]
    assert got == [(SP("SP_WAIT"), speed())] * 6 + [(SP("SP_DOWN"), speed())]


def test_speed_with_no_byte_delivered(m):
    mismatch(m, [ERR_BYTES], present=False)
    assert attempt(m) == (SP("SP_WAIT"), speed())


def test_clean_noise_still_nolink(m):
    mismatch(m, [GOOD_BYTES], present=False)
    assert attempt(m) == (SP("SP_WAIT"), NOLINK)


def test_flagged_then_hello_opens(m):
    mismatch(m, [ERR_BYTES])
    assert attempt(m)[0] == SP("SP_UP")


def test_speed_keeps_nodaemon(m):
    mismatch(m, [ERR_BYTES], daemon=False)
    assert attempt(m) == (SP("SP_WAIT"), NODAEMON)


def test_speed_keeps_timeout(m):
    pi = mismatch(m, [ERR_BYTES])
    pi.drop = {HELLO}
    assert attempt(m) == (SP("SP_WAIT"), P["JP_ST_TIMEOUT"])


def test_overflow_is_not_speed(m):
    """A Pi at the right speed that floods the Rx FIFO: flagged bytes after the overflow, no framing error."""
    mismatch(m, [[(b"\x42" * 1500, False)]], present=False)
    assert attempt(m) == (SP("SP_WAIT"), NOLINK)


def test_scan_tick_cost(m):
    """T-states at 3.5 MHz: the dearest open tick, the HELLO scan of a Pi that prints 400 bytes."""
    mismatch(m, [GOOD_BYTES * 10], present=False)
    worst = 0
    for _ in range(200):
        t0 = m.now_ms
        m.call(m.sym["speech_tick"], a=20)
        worst = max(worst, (m.now_ms - t0) * 3500)
        m.run_idle(20)
    print(f"dearest open tick: {worst:.0f} T")
    assert worst < 29000


def test_speed_flag_cleared_each_attempt(m):
    mismatch(m, [ERR_BYTES, GOOD_BYTES], present=False)
    assert attempt(m) == (SP("SP_WAIT"), speed())
    assert attempt(m) == (SP("SP_WAIT"), NOLINK)


def test_retry_succeeds_when_pi_appears(m):
    pi = PiModel(m, present=False)
    start(m, 10)
    ticks(m, 200)                          # first attempt has failed
    pi.present = True
    ticks(m, 600)
    assert state(m)[0] == SP("SP_UP") and len(pi.cmdlines) == 2


def test_zero_ms_ticks(m):
    PiModel(m)
    start(m, 10)
    ticks(m, 500, ms=0)
    assert state(m)[0] == SP("SP_OPENING")  # the 400 ms quiet time has not passed
    ticks(m, 60)
    assert state(m)[0] == SP("SP_UP")


def test_tx_stuck_fails_attempt(m):
    m.uart.frame = 0x38                    # flow control on
    m.uart.cts = False
    pi = PiModel(m)
    m.nr[0x7F] = 0x00                      # UART left as found
    start(m, 10)
    ticks(m, 60)
    assert state(m)[0] == SP("SP_WAIT")
    m.uart.cts = True                      # the held-back bytes were thrown away, not sent late
    m.run_idle(100)
    assert pi.cmdlines == [] and not pi.shell_junk and m.uart.sent == []


def test_audio_off_and_on(m):
    m.call(m.sym["speech_audio"], a=0)
    m.call(m.sym["speech_audio"], a=1)
    assert m.nr_writes == [(0xA2, 0x02), (0xA2, 0xD2)]
    assert all(p != 0x243B for p, _, _ in m.port_log)


def test_nr_a0_preserves_other_bits(m):
    m.nr[0xA0] = 0x02
    start(m, 10)
    assert m.nr[0xA0] == 0x32


def test_leaves_prescaler_when_p3_ran(m):
    m.nr[0x7F] = 0x03
    m.uart.prescaler = 124
    m.uart.frame = 0x38
    assert open_old_shell(m) == SP("SP_UP")
    assert m.uart.prescaler == 124 and m.uart.frame == 0x38
    assert frame_writes(m) == [0xB8, 0x38] and not [p for p, _, _ in m.port_log if p == PORT_UART_RX]


@pytest.mark.parametrize("nr11", range(8))
def test_sets_115200_when_never_probed(m, nr11):
    expect = SPEC_TABLE[nr11]
    m.nr[0x7F] = 0xFF
    m.nr[0x11] = nr11
    m.uart.prescaler = 124
    m.uart.frame = 0x38
    start(m, 10)
    assert m.uart.prescaler == expect and m.uart.frame == 0x18 and frame_writes(m) == [0x18]
    writes = [(p, v) for p, v, _ in m.port_log if p in (PORT_UART_RX, PORT_UART_SEL)]
    assert writes == [(PORT_UART_SEL, 0x40), (PORT_UART_RX, expect & 0x7F), (PORT_UART_RX, 0x80 | (expect >> 7)),
                      (PORT_UART_SEL, 0x50), (PORT_UART_SEL, 0x00)]


def test_table_matches_spec(m):
    raw = m.peek(m.sym["sp_presc_table"], 8 * 2)
    words = [raw[i] | (raw[i + 1] << 8) for i in range(0, len(raw), 2)]
    assert words == SPEC_TABLE


def test_hello_found_after_noise_with_a5(m):
    assert open_old_shell(m, noise=b"SUP> \xa5\x00\x00\xa5junk\r\n") == SP("SP_UP")


def test_hello_found_inside_false_candidate(m):
    assert open_old_shell(m, noise=b"\xa5\x00\x00\x00\x06", echo=False) == SP("SP_UP")
    assert m.peek(m.call(m.sym["speech_hello"]).hl, 6) == HELLO_PAYLOAD


def test_bring_up_helper(m):
    pi = PiModel(m)
    bring_up(m, pi)
    assert state(m)[0] == SP("SP_UP")
