# SPDX-License-Identifier: MIT
"""speech_list and speech_listed: LIST through the tick, the reply in the caller's buffer."""
from libhelp import P, PAYLOAD_ADDR, PiModel, bring_up, drain, machine, say, start, state, ticks

LIST, SELECT = P["JP_CMD_LIST"], P["JP_CMD_SELECT"]
NOLINK, INVALID, NOENGINE, TIMEOUT, NOROOM = (P["JP_ST_" + s] for s in
                                              ("NOLINK", "INVALID", "NOENGINE", "TIMEOUT", "NOROOM"))
NONE, PENDING, READY, FAIL = 0, 1, 2, 3
BUF, OLD, ISR, SEEN = 0xC400, 0xC600, 0xC800, 0xC900
NAMES = ["en", "en-us", "fr"]
PAGE = b"\x00en\x00en-us\x00fr\x00"
FULL = [chr(0x41 + i % 26) for i in range(127)]          # a 255-byte payload

assert PAYLOAD_ADDR + 0x400 <= BUF                      # BUF and OLD clear of the say() payload


def ask(m, kind=0, index=0, buf=BUF):
    return m.call(m.sym["speech_list"], a=kind, de=index, hl=buf)


def listed(m):
    r = m.call(m.sym["speech_listed"])
    return r.a, r.bc >> 8, r.hl


def up(lists=None):
    m = machine()
    pi = PiModel(m)
    pi.lists = lists if lists is not None else {0: NAMES}
    bring_up(m, pi)
    return m, pi


def lists_sent(pi):
    return [q.payload for q in pi.reqs if q.cmd == LIST]


def errn(m):
    return m.peek(m.sym["sp_errn"], 1)[0]


def error(m):
    """speech_error, then speech_error_cmd: (status, command)."""
    return m.call(m.sym["speech_error"]).a, m.call(m.sym["speech_error_cmd"]).a


def until_list_out(m):
    """Tick one at a time until the LIST awaits its reply."""
    for _ in range(50):
        if m.peek(m.sym["sp_xstate"], 1)[0] and m.peek(m.sym["sp_xcmd"], 1)[0] == LIST:
            return
        ticks(m, 1)
    raise AssertionError("LIST never sent")


def test_one_page():
    m, pi = up()
    r = ask(m, 0, 0)
    assert not r.carry and r.a == 0
    drain(m)
    assert listed(m) == (READY, len(PAGE), BUF)
    assert m.peek(BUF, len(PAGE)) == PAGE
    assert lists_sent(pi) == [b"\x00\x00\x00"]
    assert not state(m)[1] & 1


def test_index_and_kind_on_the_wire():
    m, pi = up()
    assert not ask(m, 1, 0x0102).carry
    drain(m)
    assert lists_sent(pi) == [b"\x01\x02\x01"]
    assert listed(m)[:2] == (READY, 1)
    assert m.peek(BUF, 1) == b"\x00"


def test_long_reply_slow_ticks():
    m, pi = up({0: FULL})
    assert not ask(m).carry
    ticks(m, 12, ms=200)
    assert listed(m)[:2] == (READY, 255)
    assert m.peek(BUF, 255) == b"\x00" + b"".join(n.encode() + b"\x00" for n in FULL)
    assert m.call(m.sym["speech_error"]).a == 0
    assert len(pi.cmdlines) == 1


def test_reply_cut_short():
    m, pi = up({0: FULL})
    pi.list_fault_once = "cut_short"
    n = errn(m)
    assert not ask(m).carry
    drain(m, 600)
    assert errn(m) - n == 1 and error(m) == (TIMEOUT, LIST)
    assert len(pi.cmdlines) == 2 and len(lists_sent(pi)) == 2
    assert listed(m)[:2] == (READY, 255)


def test_ok_reply_with_no_payload():
    m, pi = up()
    pi.list_fault_once = "empty_ok"
    n = errn(m)
    assert not ask(m).carry
    for _ in range(600):
        assert listed(m)[:2] != (READY, 0)
        if not state(m)[1] & 1:
            break
        ticks(m, 1)
    assert errn(m) - n == 1 and m.call(m.sym["speech_error"]).a == TIMEOUT
    assert len(lists_sent(pi)) == 2
    assert listed(m)[:2] == (READY, len(PAGE))


def test_bad_xor_sent_again():
    m, pi = up()
    pi.list_fault_once = "bad_xor"
    assert not ask(m).carry
    drain(m, 600)
    assert len(lists_sent(pi)) == 2
    assert listed(m)[0] == READY and m.peek(BUF, len(PAGE)) == PAGE


def test_select_goes_first():
    m, pi = up()
    assert not m.call(m.sym["speech_select"], a=3).carry
    assert not ask(m).carry
    drain(m)
    cmds = [q.cmd for q in pi.reqs]
    assert cmds.index(SELECT) < cmds.index(LIST)


def test_refused():
    m, pi = up()
    pi.list_status = NOENGINE
    assert not ask(m).carry
    drain(m)
    assert listed(m)[:2] == (FAIL, 0)
    assert error(m) == (NOENGINE, LIST)
    assert not state(m)[1] & 1


def test_second_while_pending():
    m, pi = up()
    assert not ask(m, buf=BUF).carry
    r = ask(m, buf=OLD)
    assert r.carry and r.a == INVALID
    drain(m)
    assert listed(m) == (READY, len(PAGE), BUF)
    assert len(lists_sent(pi)) == 1


def test_off_and_open_utterance():
    m = machine()
    r = ask(m)
    assert r.carry and r.a == NOLINK
    assert listed(m) == (NONE, 0, 0)
    m, pi = up()
    say(m, b"ab", name="speech_add")
    r = ask(m)
    assert r.carry and r.a == INVALID
    assert listed(m) == (NONE, 0, 0)


def test_leave_while_pending():
    m, pi = up()
    assert not ask(m).carry
    m.call(m.sym["speech_leave"])
    assert listed(m)[0] == FAIL


def test_twice_leaves_ready_buffer():
    """The reply sent twice: the copy still in the Rx FIFO at READY is not written to the buffer."""
    m, pi = up({0: FULL})
    pi.list_fault_once = "twice"
    assert not ask(m).carry
    for _ in range(50):
        ticks(m, 1)
        if listed(m)[0] == READY:
            break
    else:
        raise AssertionError("never READY")
    assert m.uart.rx_count
    m.poke(BUF, b"\xEE" * 255)
    ticks(m, 20)
    assert m.peek(BUF, 255) == b"\xEE" * 255
    assert listed(m)[:2] == (READY, 255)


def test_stale_list_reply_to_a_setting():
    """A well-formed LIST reply to SELECT: the buffer is written only for a LIST request in hand."""
    m, pi = up()
    assert not ask(m).carry
    drain(m)
    assert listed(m)[0] == READY
    m.poke(BUF, b"\xEE" * 255)
    pi.fault_once = "stale_list"
    n = errn(m)
    assert not m.call(m.sym["speech_select"], a=3).carry
    drain(m, 600)
    assert errn(m) - n == 1 and error(m) == (TIMEOUT, SELECT)
    assert m.peek(BUF, 255) == b"\xEE" * 255
    assert listed(m)[:2] == (READY, len(PAGE))
    assert (SELECT, b"\x03") in pi.settings


def test_noroom_stores_nothing():
    m, pi = up()
    assert not ask(m, buf=OLD).carry
    drain(m)
    say(m, b"a" * 600)
    say(m, b"b" * m.call(m.sym["speech_room"]).hl)
    tail = m.peek(m.sym["sp_qtail"], 2)
    r = ask(m, buf=BUF)
    assert r.carry and r.a == NOROOM
    assert listed(m) == (READY, len(PAGE), OLD)
    assert m.peek(m.sym["sp_qtail"], 2) == tail


def test_stop_leaves_a_queued_list():
    m, pi = up()
    assert not ask(m).carry
    m.call(m.sym["speech_stop"])
    drain(m)
    assert listed(m) == (READY, len(PAGE), BUF)
    assert m.peek(BUF, len(PAGE)) == PAGE


def test_asked_while_opening():
    m = machine()
    pi = PiModel(m)
    pi.lists = {0: NAMES}
    start(m)
    r = ask(m)
    assert not r.carry and r.a == 0
    drain(m, 300)
    assert listed(m)[0] == READY and m.peek(BUF, len(PAGE)) == PAGE


def test_start_forgets_a_pending_list():
    m, pi = up({0: FULL})
    assert not ask(m).carry
    until_list_out(m)
    start(m)
    m.poke(BUF, b"\xEE" * 255)
    drain(m, 300)
    assert listed(m)[0] == NONE
    assert m.peek(BUF, 255) == b"\xEE" * 255
    assert len(lists_sent(pi)) == 1
    assert state(m)[0] == m.sym["SP_UP"]


def test_unknown_kind():
    m, pi = up()
    assert not ask(m, 9).carry
    drain(m)
    assert listed(m)[:2] == (READY, 1) and m.peek(BUF, 1) == b"\x00"


def poke_isr(m):
    t, l = m.sym["speech_tick"], m.sym["speech_listed"]
    m.poke(ISR, bytes([0xCD, t & 255, t >> 8, 0xCD, l & 255, l >> 8,
                       0x32, SEEN & 255, SEEN >> 8, 0x22, (SEEN + 1) & 255, SEEN >> 8, 0xC9]))


def test_list_interrupted_by_tick():
    """Sweep: a tick, then speech_listed, lands at every instruction boundary of speech_list.
    The risk is a record the tick sees without its buffer address or state, or READY from the
    last list read against the new buffer; no smaller test covers each boundary."""
    m, pi = up()
    poke_isr(m)
    t = 1
    while True:
        pi.lists = {0: NAMES, 1: ["x"]}
        assert not ask(m, 0, 0, OLD).carry
        drain(m)
        assert listed(m) == (READY, len(PAGE), OLD)
        m.poke(SEEN, b"\x00\x00\x00")
        regs, landed = m.call_interrupted(m.sym["speech_list"], t, ISR, isr_a=1, a=1, de=0, hl=BUF)
        assert not regs.carry
        if landed is not None:
            seen = m.peek(SEEN, 3)
            assert not (seen[0] == READY and seen[1] | seen[2] << 8 == BUF), landed
        drain(m)
        assert listed(m) == (READY, 3, BUF)
        assert m.peek(BUF, 3) == b"\x00x\x00"
        if landed is None:
            break
        t = landed + 1
    assert t > 1


def test_listed_interrupted_by_the_reply():
    """Sweep: the tick that takes the LIST reply lands at every instruction boundary of
    speech_listed. The risk is READY with B = 0, or a length without READY; no smaller test
    covers each boundary."""
    t = 1
    while True:
        m, pi = up()
        assert not ask(m).carry
        until_list_out(m)
        regs, landed = m.call_interrupted(m.sym["speech_listed"], t, m.sym["speech_tick"], isr_a=20)
        if landed is None:
            break
        assert (regs.a == READY) == ((regs.bc >> 8) != 0), landed
        assert regs.a in (PENDING, READY), landed
        assert listed(m)[:2] == (READY, len(PAGE))
        t = landed + 1
    assert t > 1
