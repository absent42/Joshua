# SPDX-License-Identifier: MIT
import os
import re
import subprocess

import pytest

import localenv
from harness import STACK_TOP, NextMachine, parse_sym
from libhelp import (LIB_BIN, LIB_ORG, P, PAYLOAD_ADDR, ROOT, PiModel, bring_up, drain, machine, say, start, state,
                     ticks)

SPEAK, BYE, SELECT, DEFAULTS = (P["JP_CMD_" + c] for c in ("SPEAK", "BYE", "SELECT", "DEFAULTS"))
NOLINK, NOENGINE, INVALID = P["JP_ST_NOLINK"], P["JP_ST_NOENGINE"], P["JP_ST_INVALID"]

PRESC_TABLE_BYTES = 16
Z88DK_DIR = localenv.env_path("Z88DK_DIR") or localenv.unset("Z88DK_DIR")
EXE = ".exe" if os.name == "nt" else ""
needs_z88dk = pytest.mark.skipif(not (Z88DK_DIR / "bin").is_dir(), reason="z88dk not found: set Z88DK_DIR")
HELLO_BIN = ROOT / "build" / "hello.bin"
TICKER_BIN = ROOT / "build" / "ticker.bin"

SYM = parse_sym(LIB_BIN.with_suffix(".sym"))


def SP(name):
    return SYM[name]


@pytest.fixture
def m():
    return machine()



def test_cmd_link_in_headers():
    for path in ("next/lib/speech.h", "next/lib/speech.bas"):
        text = (ROOT / path).read_text()
        assert re.search(r"^#define\s+SP_CMD_LINK\s+255$", text, re.M), path
    assert SP("SP_CMD_LINK") == 0xFF


@pytest.mark.parametrize("hz", [3_500_000, 7_000_000, 14_000_000, 28_000_000])
def test_pump_duration(hz):
    m = machine(cpu_hz=hz)
    t0 = m.now_ms
    m.call(m.sym["speech_pump"], bc=200, max_ms=1000)
    assert 200 <= m.now_ms - t0 <= 260


def test_pump_ignores_243b_selection(m):
    m.nr_select = 0x21
    m.call(m.sym["speech_pump"], bc=5)
    assert m.nr_select == 0x21
    assert not [p for p, _, _ in m.port_log if p in (0x243B, 0x253B)]
    assert not [p for p, _ in m.in_log if p in (0x243B, 0x253B)]


def test_pump_ticks(m):
    pi = PiModel(m)
    start(m, 10)
    m.call(m.sym["speech_pump"], bc=1000, max_ms=3000)
    assert state(m)[0] == SP("SP_UP") and len(pi.cmdlines) == 1


@pytest.mark.parametrize("bc", [0, 65533, 65535])
def test_pump_zero_returns_at_once(bc):
    m = machine()
    pi = PiModel(m)
    bring_up(m, pi)
    t0 = m.now_ms
    r = m.call(m.sym["speech_pump"], bc=bc, max_ms=100)
    assert r.a == 0 and not r.carry and m.now_ms - t0 < 5


def test_wait_sent(m):
    pi = PiModel(m)
    start(m, 10)
    say(m, b"Hello")
    r = m.call(m.sym["speech_wait"], a=0, max_ms=5000)
    assert not r.carry and r.a == 0 and pi.spoken == [(SPEAK, b"Hello")]


def test_wait_spoken(m):
    pi = PiModel(m)
    start(m, 10)
    pi.finish_after_ms = 800               # PiModel: speaking until 800 ms after the SPEAK
    say(m, b"Hello")
    t0 = m.now_ms
    r = m.call(m.sym["speech_wait"], a=1, max_ms=10000)
    assert not r.carry and m.now_ms - t0 >= 800 and state(m)[1] == 0


def test_wait_returns_on_failed_open(m):
    PiModel(m, present=False)
    start(m, 10)
    t0 = m.now_ms
    r = m.call(m.sym["speech_wait"], a=0, max_ms=6000)
    assert r.carry and r.a == NOLINK and m.now_ms - t0 < 3200
    assert state(m)[0] == SP("SP_WAIT")
    assert m.call(m.sym["speech_close"]).carry is False and state(m)[0] == SP("SP_OFF")


def test_wait_reports_refused_setting(m):
    pi = PiModel(m)
    pi.setting_status = {SELECT: NOENGINE}
    start(m, 10)
    m.call(m.sym["speech_select"], a=1)
    r = m.call(m.sym["speech_wait"], a=0, max_ms=5000)
    assert r.carry and r.a == NOENGINE
    assert m.call(m.sym["speech_error"]).a == NOENGINE      # still readable


def test_wait_ignores_an_earlier_error(m):
    pi = PiModel(m)
    pi.setting_status = {SELECT: NOENGINE}
    bring_up(m, pi)
    m.call(m.sym["speech_select"], a=1)
    drain(m)
    say(m, b"Hello")
    r = m.call(m.sym["speech_wait"], a=0, max_ms=5000)
    assert not r.carry and pi.spoken == [(SPEAK, b"Hello")]


def test_wait_when_off_returns_at_once(m):
    t0 = m.now_ms
    r = m.call(m.sym["speech_wait"], a=1)
    assert not r.carry and m.now_ms - t0 < 5


@pytest.mark.parametrize("busy", [False, True])
def test_interrupted_calls_never_tear_the_queue(m, busy):
    """Sweep: a tick lands at every instruction boundary inside speech_add and speech_say,
    with the queue empty or holding an utterance. The risk is a record seen half written;
    no smaller test covers each boundary."""
    pi = PiModel(m)
    bring_up(m, pi)
    text = bytes(range(0x41, 0x41 + 26))
    for name in ("speech_add", "speech_say"):
        t = 1
        while True:
            n = len(pi.spoken)
            if busy:
                say(m, b"x" * 60)
            m.poke(PAYLOAD_ADDR, text)
            regs, landed = m.call_interrupted(m.sym[name], t, m.sym["speech_tick"], isr_a=1,
                                              hl=PAYLOAD_ADDR, bc=len(text))
            assert not regs.carry
            if name == "speech_add":
                m.call(m.sym["speech_say"], hl=PAYLOAD_ADDR, bc=0)
            drain(m)
            want = [(SPEAK, b"x" * 60), (SPEAK, text)] if busy else [(SPEAK, text)]
            assert pi.spoken[n:] == want
            if landed is None:
                break
            t = landed + 1


def test_restart_interrupted_by_tick(m):
    """speech_restart while UP, a tick landing at every instruction boundary in turn."""
    pi = PiModel(m)
    bring_up(m, pi)
    t = 1
    while True:
        regs, landed = m.call_interrupted(m.sym["speech_restart"], t, m.sym["speech_tick"], isr_a=1, a=10)
        ticks(m, 80)
        assert state(m)[0] == SP("SP_UP")
        n = len(pi.spoken)
        say(m, b"again")
        drain(m)
        assert pi.spoken[n:] == [(SPEAK, b"again")]
        if landed is None:
            break
        t = landed + 1


def test_interrupted_stop_and_start(m):
    """Sweep, as above, inside speech_stop and speech_start: the risk is a state seen half written."""
    pi = PiModel(m)
    bring_up(m, pi)
    t = 1
    while True:                                # speech_stop with an utterance half sent
        say(m, b"x" * 300)
        ticks(m, 3)
        regs, landed = m.call_interrupted(m.sym["speech_stop"], t, m.sym["speech_tick"], isr_a=1)
        n = len(pi.spoken)
        say(m, b"after")
        drain(m)
        assert pi.spoken[n:] == [(SPEAK, b"after")]
        if landed is None:
            break
        t = landed + 1
    t = 1
    while True:                                # speech_start while UP
        regs, landed = m.call_interrupted(m.sym["speech_start"], t, m.sym["speech_tick"], isr_a=1, a=10)
        ticks(m, 80)
        assert state(m)[0] == SP("SP_UP")
        n = len(pi.spoken)
        say(m, b"again")
        drain(m)
        assert pi.spoken[n:] == [(SPEAK, b"again")]
        if landed is None:
            break
        t = landed + 1


def test_interrupted_attach(m):
    """Sweep, as above, inside speech_attach with a link left up: the risk is the probe state
    seen half written."""
    pi = PiModel(m)
    bring_up(m, pi)
    t = 1
    while True:
        regs, landed = m.call_interrupted(m.sym["speech_attach"], t, m.sym["speech_tick"], isr_a=1, a=3)
        ticks(m, 80)
        assert state(m)[0] == SP("SP_UP")
        n = len(pi.spoken)
        say(m, b"again")
        drain(m)
        assert pi.spoken[n:] == [(SPEAK, b"again")]
        if landed is None:
            break
        t = landed + 1
    assert pi.cmdlines == [b"joshua link 10\n"]       # every attach found the link


def test_leave_sends_nothing(m):
    pi = PiModel(m)
    bring_up(m, pi)
    say(m, b"Hello")
    assert not m.call(m.sym["speech_wait"], a=0, max_ms=5000).carry
    n = len(pi.reqs)
    r = m.call(m.sym["speech_leave"])
    assert r.a == 0 and not r.carry and state(m)[0] == SP("SP_OFF")
    ticks(m, 10)
    assert len(pi.reqs) == n and pi.link


def test_defaults_queued(m):
    pi = PiModel(m)
    bring_up(m, pi)
    assert not m.call(m.sym["speech_defaults"], a=1).carry
    assert not m.call(m.sym["speech_wait"], a=0, max_ms=5000).carry
    assert pi.settings[-1] == (DEFAULTS, b"\x01")
    assert m.call(m.sym["speech_error"]).a == 0
    say(m, b"ab", name="speech_add")
    r = m.call(m.sym["speech_defaults"], a=0)
    assert r.carry and r.a == INVALID


def test_defaults_not_sent_again_after_a_reopen(m):
    pi = PiModel(m)
    bring_up(m, pi)
    m.call(m.sym["speech_select"], a=3)
    m.call(m.sym["speech_defaults"], a=1)
    drain(m)
    pi.kill()                                           # the link is gone; the next request fails
    n = len(pi.reqs)
    say(m, b"after")
    m.call(m.sym["speech_wait"], a=0, max_ms=20000)     # reports the lost link
    assert not m.call(m.sym["speech_wait"], a=0, max_ms=20000).carry
    assert state(m)[0] == SP("SP_UP") and len(pi.cmdlines) == 2
    again = [(r.cmd, r.payload) for r in pi.reqs[n:]]
    assert (SELECT, b"\x03") in again and all(c != DEFAULTS for c, _ in again)
    assert all(c != P["JP_CMD_VOICE"] for c, _ in again)


STACK_PROBE = 256
TICK_STACK_MAX = 14            # docs/library.md "Calling convention" states it


def test_tick_stack_depth():
    """Every call's deepest stack use, return address included, through a busy session and a
    lost link, and an open with no Pi. A tick must fit a small interrupt stack (NextBuild's
    ISR has 128 bytes)."""
    deepest = {}

    def measure(m):
        call = m.call

        def measured(addr, *args, **kw):
            sp = kw.get("sp", STACK_TOP)
            m.poke(sp - STACK_PROBE, b"\xA5" * STACK_PROBE)
            r = call(addr, *args, **kw)
            low = next(i for i, b in enumerate(m.peek(sp - STACK_PROBE, STACK_PROBE)) if b != 0xA5)
            deepest[addr] = max(deepest.get(addr, 0), STACK_PROBE - low)
            return r
        m.call = measured
        return m

    m = measure(machine())
    pi = PiModel(m)
    bring_up(m, pi)
    assert not say(m, bytes(range(32, 127)) * 10 + b"!" * 50).carry
    m.call(m.sym["speech_select"], a=3)
    m.call(m.sym["speech_param"], a=P["JP_PARAM_SPEED"], de=0x91)
    m.poke(PAYLOAD_ADDR, b"al2")
    m.call(m.sym["speech_voice"], hl=PAYLOAD_ADDR, bc=0x0300)
    m.call(m.sym["speech_mark"])
    m.call(m.sym["speech_refresh"])
    pi.lists = {0: [chr(0x41 + i % 26) for i in range(127)]}  # a 255-byte LIST payload
    assert not m.call(m.sym["speech_list"], a=0, de=0, hl=0xC400).carry
    drain(m, 600)
    assert pi.spoken == [(SPEAK, bytes(range(32, 127)) * 10 + b"!" * 50)]
    assert [c for c, _ in pi.settings] == [SELECT, P["JP_CMD_PARAM"], P["JP_CMD_VOICE"]]
    pi.kill()                                           # the next exchange fails; the link reopens
    say(m, b"lost")
    drain(m, 1500)
    assert len(pi.cmdlines) == 2 and state(m)[0] == SP("SP_UP")

    m = measure(machine())
    PiModel(m, present=False)
    start(m)
    for _ in range(1500):
        ticks(m, 1)
        if state(m)[0] == SP("SP_WAIT"):
            break
    else:
        raise AssertionError(f"no failed open, state {state(m)}")
    names = {v: k for k, v in m.sym.items() if k.startswith("speech_")}
    depth = {names[a]: d for a, d in deepest.items() if a in names}
    assert depth["speech_tick"] <= TICK_STACK_MAX, depth


def test_state_shows_work_or_speech_while_a_speak_is_accepted():
    """Sweep: the tick that takes the SPEAK reply lands at every instruction boundary of
    speech_state. A program polling the flags must never read both clear at that moment."""
    t = 1
    while True:
        m = machine()
        pi = PiModel(m)
        bring_up(m, pi)
        say(m, b"Hello")
        for _ in range(50):
            if m.peek(m.sym["sp_xstate"], 1)[0] and m.peek(m.sym["sp_xcmd"], 1)[0] == SPEAK:
                break
            ticks(m, 1)
        else:
            raise AssertionError("SPEAK never sent")
        regs, landed = m.call_interrupted(m.sym["speech_state"], t, m.sym["speech_tick"], isr_a=20)
        if landed is None:
            break
        assert pi.spoken == [(SPEAK, b"Hello")] and m.peek(m.sym["sp_xstate"], 1)[0] == 0
        assert (regs.bc >> 8) & 3, landed
        t = landed + 1
    assert t > 1


def test_hello_example():
    m = NextMachine()
    m.load(HELLO_BIN, 0x8000)
    pi = PiModel(m)
    regs = m.call(0x8000, max_ms=10000)
    assert regs.bc == 0 and pi.spoken == [(SPEAK, b"Hello from the Spectrum Next.")]
    assert pi.reqs[-1].cmd == BYE and pi.cmdlines == [b"joshua link 10\n"]


def test_hello_example_without_a_pi():
    m = NextMachine()
    m.load(HELLO_BIN, 0x8000)
    PiModel(m, present=False)
    regs = m.call(0x8000, max_ms=10000)
    assert regs.bc == NOLINK


def test_voices_example():
    m = NextMachine()
    m.load(ROOT / "build" / "voices.bin", 0x8000)
    pi = PiModel(m)
    names = ["v%03d" % i for i in range(120)]            # three pages
    pi.lists = {0: names}
    m.poke(0x5C8C, b"\x05")                               # SCR_CT as BASIC left it
    regs = m.call(0x8000, max_ms=20000)
    assert regs.bc == 0
    assert bytes(m.printed) == b"".join(n.encode() + b"\r" for n in names)
    assert m.peek(0x5C8C, 1) == b"\x05" and pi.reqs[-1].cmd == BYE


def test_voices_example_ends_on_an_empty_page():
    """A name too long for a page: the page after the first holds no name and says more remain."""
    m = NextMachine()
    m.load(ROOT / "build" / "voices.bin", 0x8000)
    pi = PiModel(m)
    pi.lists = {0: ["v000", "x" * 254]}
    regs = m.call(0x8000, max_ms=20000)
    assert regs.bc == 0 and bytes(m.printed) == b"v000\r"
    assert [q.payload for q in pi.reqs if q.cmd == P["JP_CMD_LIST"]] == [b"\x00\x00\x00", b"\x00\x01\x00"]


def test_voices_example_page_after_a_reopen():
    """A LIST reply cut short: TIMEOUT is recorded, the link reopens and the LIST answered again is shown."""
    m = NextMachine()
    m.load(ROOT / "build" / "voices.bin", 0x8000)
    pi = PiModel(m)
    names = ["v%03d" % i for i in range(60)]
    pi.lists = {0: names}
    pi.list_fault_once = "cut_short"
    regs = m.call(0x8000, max_ms=20000)
    assert regs.bc == 0 and len(pi.cmdlines) == 2
    assert bytes(m.printed) == b"".join(n.encode() + b"\r" for n in names)


def test_voices_example_last_name_unterminated():
    """A payload whose last name lacks its 0 byte: the payload's end ends the name."""
    m = NextMachine()
    m.load(ROOT / "build" / "voices.bin", 0x8000)
    pi = PiModel(m)
    pi.lists = {0: ["v000", "v001"]}
    pi.list_fault_once = "unterminated"
    regs = m.call(0x8000, max_ms=20000)
    assert regs.bc == 0 and bytes(m.printed) == b"v000\rv001\r"
    assert pi.reqs[-1].cmd == BYE


def test_voices_example_without_a_pi():
    m = NextMachine()
    m.load(ROOT / "build" / "voices.bin", 0x8000)
    PiModel(m, present=False)
    assert m.call(0x8000, max_ms=10000).bc == NOLINK


def test_chip_example():
    m = NextMachine()
    m.load(ROOT / "build" / "chip.bin", 0x8000)
    pi = PiModel(m)
    regs = m.call(0x8000, max_ms=20000)
    piece, phon = P["JP_CMD_PIECE"], P["JP_CMD_PHONEME"]
    assert regs.bc == 0
    assert pi.settings == [(SELECT, b"\x03"), (P["JP_CMD_VOICE"], b"table"), (P["JP_CMD_PARAM"], b"\x02\x8c")]
    assert [c for c, _ in pi.spoken] == [phon, piece, piece, piece]
    assert [d[0] for _, d in pi.spoken[1:]] == [1, 0, 2]
    assert all(b <= 0x5C for cmd, d in pi.spoken for b in d[1 if cmd == piece else 0:])
    assert pi.reqs[-1].cmd == BYE


def test_ticker_example():
    m = NextMachine()
    m.load(TICKER_BIN, 0x8000)
    m.poke(0x0038, b"\xC9")                    # stands in for the ROM's interrupt routine
    # the stack is kept below the program, as BASIC has it after CLEAR 32767
    pi = PiModel(m)
    m.nr[0x05] = 0x04                          # 60 Hz
    m.nr_select = 0x33
    m.call(0x8000, sp=0x7F00)
    assert m.peek(m.sym["tick_ms"], 1) == b"\x11"
    assert m.sym["tick_ms"] == 0x8012
    assert m.nr_select == 0x33 and m.peek(0xBE00, 257) == b"\xBD" * 257 and m.peek(0xBDBD, 1) == b"\xC3"
    assert m.call(0x800C, sp=0x7F00).bc == SP("SP_OPENING") | 0x100

    def frames(n):
        for _ in range(n):
            mark = len(m.port_log)
            m.call(0xBDBD, sp=0x7F00)
            assert all(p != 0x243B for p, _, _ in m.port_log[mark:])
            m.run_idle(16)

    frames(60)
    assert m.call(0x800C, sp=0x7F00).bc == SP("SP_UP") and pi.cmdlines == [b"joshua link 10\n"]
    assert m.call(0x8003, sp=0x7F00).bc == 0
    frames(200)
    assert len(pi.spoken) == 1 and len(pi.spoken[0][1]) == 1000
    m.nr[0x05] = 0x00                          # 50 Hz: the entry is called again
    m.call(0x8000, sp=0x7F00)
    assert m.peek(m.sym["tick_ms"], 1) == b"\x14" and m.call(0x800C, sp=0x7F00).bc == SP("SP_OPENING") | 0x100


GAME = b"Shall we play a game?"
GAME_WORDS = [(i + 1, len(w)) for i, w in ((t.start(), t.group()) for t in re.finditer(rb"[A-Za-z]+", GAME))]


def test_ticker_words():
    """Entry 0x8013 says GAME and colours the word the Pi reports heard on line 0, word by word."""
    m = NextMachine()
    m.load(TICKER_BIN, 0x8000)
    m.poke(0x0038, b"\xC9")
    pi = PiModel(m)
    m.call(0x8000, sp=0x7F00)

    def frame():
        m.call(0xBDBD, sp=0x7F00)
        m.run_idle(16)

    def heard(now):                                      # 100 ms before the first word, then 200 ms a word
        if not pi.spoken:
            return b"\xff\x00\x00\x00\x00"
        k = int((now - pi._job_ms - 100) // 200)
        if now - pi._job_ms < 100:
            return bytes([pi.ticket, 0, 0, 0, 1])
        if k >= len(GAME_WORDS):
            return b"\xff\x00\x00\x00\x00"
        pos, n = GAME_WORDS[k]
        return bytes([pi.ticket, pos, 0, n, 1])

    for _ in range(60):
        frame()
    pi.mark = heard
    assert m.call(0x8013, sp=0x7F00).bc == 0
    assert m.peek(0x8017, 1) == b"\x01"
    seen = []
    for _ in range(150):
        frame()
        coloured = [i for i, a in enumerate(m.peek(0x5800, 32)) if a == 0x0F]
        if coloured and (not seen or seen[-1] != coloured):
            seen.append(coloured)
        if m.peek(0x8017, 1) == b"\x00":
            break
    assert pi.spoken == [(SPEAK, GAME)]
    assert seen == [list(range(p - 1, p - 1 + n)) for p, n in GAME_WORDS]
    assert m.peek(0x8016, 2) == b"\x05\x00"
    assert set(m.peek(0x5800, 32)) == {0x38}


def ticker_up():
    m = NextMachine()
    m.load(TICKER_BIN, 0x8000)
    m.poke(0x0038, b"\xC9")
    pi = PiModel(m)
    m.call(0x8000, sp=0x7F00)

    def frame():
        m.call(0xBDBD, sp=0x7F00)
        m.run_idle(16)

    for _ in range(60):
        frame()
    return m, pi, frame


def test_ticker_words_only_its_own_sentence():
    """A job with the ticket held before the sentence was accepted, then another program's job: nothing coloured."""
    m, pi, frame = ticker_up()
    pi.mark = lambda now: bytes([0, 1, 0, 5, 1])         # ticket 0: what the library holds before any job
    assert m.call(0x8013, sp=0x7F00).bc == 0
    for _ in range(30):
        frame()
    assert pi.spoken == [(SPEAK, GAME)]
    assert m.peek(m.sym["sp_mark"] + 5, 1) == b"\x01"    # HL+5 of speech_mark: the last ticket accepted
    pi.mark = lambda now: bytes([0x77, 1, 0, 5, 1])      # another program's job
    for _ in range(20):
        frame()
    assert set(m.peek(0x5800, 32)) == {0x38} and m.peek(0x8016, 2) == b"\x00\x01"


def test_ticker_words_refused_while_own_speech_plays():
    m, pi, frame = ticker_up()
    pi.speaking, pi.used, pi.done = 1, 1, 0
    assert m.call(0x8003, sp=0x7F00).bc == 0
    for _ in range(80):
        frame()
    assert m.call(0x800C, sp=0x7F00).bc & 0x200          # flag bit 1: own speech not finished
    assert m.call(0x8013, sp=0x7F00).bc == 0xFFFE
    assert all(t != GAME for _, t in pi.spoken) and m.peek(0x8017, 1) == b"\x00"


def test_ticker_words_link_down():
    m = NextMachine()
    m.load(TICKER_BIN, 0x8000)
    m.poke(0x0038, b"\xC9")
    m.call(0x8000, sp=0x7F00)                            # no Pi: the link is still opening
    assert m.call(0x8013, sp=0x7F00).bc == 0xFFFF and m.peek(0x8017, 1) == b"\x00"


def test_size():
    sym = machine().sym
    size = sym["sp_code_end"] - sym["sp_code_start"]
    assert sym["sp_presc_end"] - sym["sp_presc_table"] == PRESC_TABLE_BYTES
    print(f"speech library code: {size} bytes, plus the {PRESC_TABLE_BYTES}-byte prescaler table")
    assert size < 3940


def _z88dk_env():
    env = dict(os.environ)
    env["ZCCCFG"] = str(Z88DK_DIR / "lib" / "config") + os.sep
    env["PATH"] = str(Z88DK_DIR / "bin") + os.pathsep + env.get("PATH", "")
    return env


@needs_z88dk
def test_assemblers_agree():
    out = ROOT / "build" / "z80asm"
    out.mkdir(parents=True, exist_ok=True)
    wrap = out / "speech_z80asm.asm"
    inc = (ROOT / "protocol" / "joshua_proto.inc").as_posix()
    lib = (ROOT / "next" / "lib" / "speech.asm").as_posix()
    wrap.write_text(f'SP_QUEUE_SIZE EQU 1100\n        INCLUDE "{inc}"\n        INCLUDE "{lib}"\n')
    binf = out / "speech_z80asm.bin"
    if binf.exists():
        binf.unlink()
    res = subprocess.run([str(Z88DK_DIR / "bin" / ("z88dk-z80asm" + EXE)), "-b", f"-r=0x{LIB_ORG:04X}", f"-o={binf}", str(wrap)],
                         capture_output=True, text=True, env=_z88dk_env())
    assert res.returncode == 0, res.stdout + res.stderr
    sjasm = LIB_BIN.read_bytes()
    z80asm = binf.read_bytes()
    sym = machine().sym
    code = sym["sp_presc_end"] - LIB_ORG
    assert len(sjasm) == len(z80asm) and z80asm[:code] == sjasm[:code]


def _zcc(source, name):
    """Build a C program with the library; returns the path of its code, org 0x8000."""
    out = ROOT / "build" / "c"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob(name + "*"):
        f.unlink()
    cmd = [str(Z88DK_DIR / "bin" / ("zcc" + EXE)), "+zxn", "-vn", "-clib=sdcc_iy", "-I" + str(ROOT / "next" / "lib"),
           str(source), str(ROOT / "next" / "lib" / "speech_z88dk.asm"), "-o", str(out / name), "-create-app"]
    res = subprocess.run(cmd, cwd=out, capture_output=True, text=True, env=_z88dk_env())
    assert res.returncode == 0, res.stdout + res.stderr
    return out / (name + "_CODE.bin")


@needs_z88dk
def test_c_example_builds():
    _zcc(ROOT / "next" / "examples" / "hello.c", "hello")


@needs_z88dk
def test_c_example_speaks():
    m = NextMachine()
    m.load(_zcc(ROOT / "next" / "examples" / "hello.c", "hello"), 0x8000)
    pi = PiModel(m)
    r = m.call(0x8000, max_ms=20000, sp=0x7F00)
    assert r.hl == 0 and pi.spoken == [(SPEAK, b"Hello from the Spectrum Next.")]
    assert pi.cmdlines == [b"joshua link 10\n"] and pi.reqs[-1].cmd == BYE


@needs_z88dk
def test_c_entries_pass_their_arguments():
    """Every C entry is called once by tests/next/shims.c; what reaches the Pi shows the arguments."""
    m = NextMachine()
    m.load(_zcc(ROOT / "tests" / "next" / "shims.c", "shims"), 0x8000)
    pi = PiModel(m)
    pi.engine = 3
    pi.mark = bytes([9, 1, 0, 5, 1])
    r = m.call(0x8000, max_ms=20000, sp=0x7F00)
    assert r.hl == 0
    assert pi.cmdlines == [b"joshua link 7\n"] * 2 + [b"joshua link 42\n"]   # speech_attach after BYE finds no link; speech_restart
    assert pi.settings == [(SELECT, b"\x03"), (P["JP_CMD_PARAM"], b"\x02\x91"), (P["JP_CMD_VOICE"], b"al2"),
                           (DEFAULTS, b"\x01")]
    assert pi.spoken == [(SPEAK, b"abcd"), (P["JP_CMD_PHONEME"], b"\x1b\x07")]
    cmds = [q.cmd for q in pi.reqs]
    bye = cmds.index(BYE)
    assert P["JP_CMD_STATUS"] in cmds and cmds[bye - 1] == P["JP_CMD_STOP"]
    assert cmds[bye + 1:] == [P["JP_CMD_HELLO"]] * 2 and pi.link     # attached, left, restarted
    assert m.nr_writes[-1] == (0xA2, 0xD2)
    assert (P["JP_CMD_LIST"], b"\x01\x02\x01") in [(q.cmd, q.payload) for q in pi.reqs]


MORE_C = """#include "speech.h"
static const unsigned char d[] = { 0x41, 0x42, 0x43 };
int main(void)
{
    speech_start(7);
    if (speech_wait(0)) return 1;
    if (speech_more(d, 3)) return 2;
    if (speech_phoneme(d, 1)) return 3;
    if (speech_wait(0)) return 4;
    return 0;
}
"""


@needs_z88dk
def test_c_speech_more():
    src = ROOT / "build" / "c" / "t_more.c"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(MORE_C)
    m = NextMachine()
    m.load(_zcc(src, "more"), 0x8000)
    pi = PiModel(m)
    r = m.call(0x8000, max_ms=20000, sp=0x7F00)
    piece = P["JP_CMD_PIECE"]
    assert r.hl == 0 and pi.spoken == [(piece, b"\x01ABC"), (piece, b"\x02A")]


@pytest.mark.parametrize("hz", [3_500_000, 28_000_000])
def test_pump_duration_while_up(hz):
    m = machine(cpu_hz=hz)
    pi = PiModel(m)
    bring_up(m, pi, idle=0)
    t0 = m.now_ms
    m.call(m.sym["speech_pump"], bc=1000, max_ms=3000)
    assert 990 <= m.now_ms - t0 <= 1080
