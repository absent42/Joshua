# SPDX-License-Identifier: MIT
"""Currah stand-in body (build\\currah\\body.bin): link layer, send, drain, s$ and key requests."""
from pathlib import Path

import pytest

import localenv
from currah_standin import INC
from harness import CYCLES_PER_MS, TX_DEPTH, parse_sym
from libhelp import P, Req, ReqReader, frame_req, frame_req_plain, rep, unescape, wire_ok
from zx48 import VARS, ZX48, durations
from zxbasic import program

ROOT = Path(__file__).resolve().parents[2]
BODY_BIN = ROOT / "build" / "currah" / "body.bin"
ROM_PATH = localenv.zx48_rom()

pytestmark = pytest.mark.skipif(not ROM_PATH.exists(), reason="48K ROM not found: set NEXTZXOS_DIR or ZX48_ROM")

BODY_PAGE = 40
BODY_ARMED = 0x0080
BODY_STACK_TOP = 0x0600
BODY_ENTRY = 0x0600
RAMTOP = 23730
NEW_RAMTOP = 0xFE57
PAYLOAD = 0x8000

WS_HEAD = 0xFF51
WS_PTR = 0xFF54
WS_FLAGS = 0xFF57

KSTATE = 23552
LAST_K = 23560
REPDEL = 23561
REPPER = 23562
ERR_NR = 23610
FLAGS = 23611
ERR_SP = 23613
MAIN_1 = 0x12A9

PHONEME = P["JP_CMD_PHONEME"]
STOP = P["JP_CMD_STOP"]
CURRAH = P["JP_CMD_CURRAH"]
STATUS = P["JP_CMD_STATUS"]
OK = P["JP_ST_OK"]


def nextreg(m, reg, value):
    m._port_out(0x243B, reg)
    m._port_out(0x253B, value)


def body_machine(hello=False) -> ZX48:
    """body.bin in page 40, armed, with the workspace seeded as the handover does. Unless `hello`,
    as after its HELLO was answered: the HELLO tests below take the body's first request."""
    m = ZX48(ROM_PATH.read_bytes())
    m.sym.update(parse_sym(BODY_BIN.with_suffix(".sym")))
    page = m.pages[BODY_PAGE]
    data = BODY_BIN.read_bytes()
    page[:len(data)] = data
    page[BODY_ARMED] = 1
    if not hello:
        page[m.sym["cb_hello_due"]] = 0
    nextreg(m, 0xA0, 0x30)      # the Pi UART is routed to the pins
    m.poke(RAMTOP, NEW_RAMTOP.to_bytes(2, "little"))
    m.poke(NEW_RAMTOP, b"\x3e")
    m.poke(0xFF51, bytes([0, 0, 0, 0x51, 0xFF, 0, 0x02]))   # 0xFF51-0xFF57
    m.poke(ERR_NR, b"\xff")                                  # no report
    return m


def map_body(m):
    nextreg(m, 0x50, BODY_PAGE)


def unmap_body(m):
    nextreg(m, 0x50, 0xFF)


CPU_STATE = ("pc", "sp", "a", "f", "bc", "de", "hl", "ix", "iy", "alt_a", "alt_f", "alt_bc",
             "alt_de", "alt_hl", "i", "r", "iff1", "iff2", "halted")


def run_body(m):
    """One body interrupt: page in slot 0, BODY_ENTRY on its own stack, CPU state kept."""
    cpu = m.cpu
    saved = {r: getattr(cpu, r) for r in CPU_STATE}
    select = m.nr_select
    map_body(m)
    m.call(BODY_ENTRY, sp=BODY_STACK_TOP)
    unmap_body(m)
    m._port_out(0x243B, select)
    for r, v in saved.items():
        setattr(cpu, r, v)


def tick(m):
    run_body(m)
    m.run_idle(20)


def mapped():
    m = body_machine()
    map_body(m)
    return m


def call(m, name, **kw):
    return m.call(m.sym[name], sp=BODY_STACK_TOP, **kw)


def byte(m, name):
    return m.peek(m.sym[name], 1)[0]


def set_byte(m, name, value):
    m.poke(m.sym[name], bytes([value]))


def send(m, cmd, payload):
    m.poke(PAYLOAD, payload)
    return call(m, "cb_send", a=cmd, hl=PAYLOAD, bc=len(payload))


def sent(m):
    return bytes(b for b, _ in m.uart.sent)


def feed(m, data):
    m.uart.feed(data)
    m.run_idle(len(data) * 0.1 + 1)


def poll(m):
    """cb_rx_poll with a fresh budget, as cb_rx_take sets it each interrupt."""
    m.poke(m.sym["cb_rx_budget"], m.sym["CB_RX_BUDGET"].to_bytes(2, "little"))
    return call(m, "cb_rx_poll").carry


def reply(m):
    n = byte(m, "cb_rep_len")
    return byte(m, "cb_rep_status"), m.peek(m.sym["cb_rep"], n)


def test_send_frame_bytes():
    m = mapped()
    seq = byte(m, "cb_seq")
    data = b"\x15\x2a\x00"
    assert not send(m, PHONEME, data).carry
    assert not send(m, PHONEME, data).carry
    m.run_idle(5)
    assert sent(m) == (frame_req(PHONEME, data, (seq + 1) & 0xFF)
                       + frame_req(PHONEME, data, (seq + 2) & 0xFF))
    assert byte(m, "cb_seq") == (seq + 2) & 0xFF


def test_requests_have_no_raw_member():
    m = mapped()
    data = b"\x00\x0d\x1f\x3b\x41\x7d"
    seq = byte(m, "cb_seq")
    for _ in range(256):
        assert not send(m, PHONEME, data).carry
        m.run_idle(5)
    wire = sent(m)
    assert wire_ok(wire)
    assert unescape(wire) == b"".join(frame_req_plain(PHONEME, data, (seq + 1 + i) & 0xFF) for i in range(256))


def test_send_256_contiguous():
    m = mapped()
    data = bytes(range(256))
    assert not send(m, PHONEME, data).carry
    queued = len(m.uart.sent) + m.uart.tx_count + (m.uart.pi.tx_byte is not None)
    assert queued == len(frame_req(PHONEME, data, byte(m, "cb_seq"))) > 262
    m.run_idle(60)
    frame = frame_req(PHONEME, data, byte(m, "cb_seq"))
    assert sent(m) == frame
    times = [t for _, t in m.uart.sent]
    step = m.uart.pi.byte_cycles() / CYCLES_PER_MS
    # the escape test can take the CPU past one byte time at 3.5 MHz; no longer pause than that
    assert max(b - a for a, b in zip(times, times[1:])) < step * 1.25


def test_rx_split_reply():
    m = mapped()
    set_byte(m, "cb_seq_out", 7)
    r = rep(CURRAH, 7, OK, b"\x00\x11\x22")
    feed(m, r[:4])
    assert not poll(m)
    feed(m, r[4:])
    assert poll(m)
    assert reply(m) == (OK, b"\x00\x11\x22")
    assert not poll(m)


def test_rx_two_replies_together():
    m = mapped()
    s = 0x20
    set_byte(m, "cb_seq_out", s)
    r1 = rep(CURRAH, s, OK, b"\x00\x41")
    r2 = rep(CURRAH, s + 1, OK, b"\x00\x42")
    assert len(r1) == len(r2) == 8
    feed(m, r1 + r2)
    assert poll(m)
    assert reply(m) == (OK, b"\x00\x41")
    assert m.uart.rx_count == 8
    set_byte(m, "cb_seq_out", s + 1)
    assert poll(m)
    assert reply(m) == (OK, b"\x00\x42")
    assert not poll(m)
    assert byte(m, "cb_link_dead") == 0


def test_rx_overflow_resync():
    m = mapped()
    set_byte(m, "cb_seq_out", 0x30)
    stream = b"".join(rep(CURRAH, 0x30 + k, OK, b"\x00" + b"\x41" * 254) for k in range(3))
    m.uart.feed(stream[:600])
    m.run_idle(60)
    assert m.uart.rx_count == 513
    assert not poll(m)              # bytes before the loss are discarded
    assert byte(m, "cb_rx_overflow") == 1
    assert byte(m, "cb_rx_resync") == 1
    assert m.uart.rx_count == 0
    feed(m, stream[600:])           # rest of the cut frame
    assert not poll(m)
    assert byte(m, "cb_link_dead") == 0
    assert byte(m, "cb_rx_resync") == 1
    set_byte(m, "cb_seq_out", 0x40)
    feed(m, rep(CURRAH, 0x40, OK, b"\x00\x2a"))
    assert poll(m)
    assert reply(m) == (OK, b"\x00\x2a")
    assert byte(m, "cb_rx_resync") == 0
    assert byte(m, "cb_link_dead") == 0
    feed(m, b"\x41")
    assert not poll(m)
    assert byte(m, "cb_link_dead") == 1


def test_rx_resync_ignores_stray_frame():
    m = mapped()
    set_byte(m, "cb_seq_out", 0x40)
    set_byte(m, "cb_rx_resync", 1)
    stray = rep(0x41, 0x13, 0x41)               # good XOR, SEQ not cb_seq_out, unknown STATUS
    feed(m, stray + b"\x41\x41\x41")            # then the rest of a cut reply
    assert not poll(m)
    assert byte(m, "cb_rx_resync") == 1
    assert byte(m, "cb_link_dead") == 0
    feed(m, rep(CURRAH, 0x40, OK, b"\x00\x2a"))
    assert poll(m)
    assert byte(m, "cb_rx_resync") == 0


def test_rx_skipped_when_link_dead():
    m = mapped()
    set_byte(m, "cb_seq_out", 5)
    set_byte(m, "cb_link_dead", 1)
    feed(m, rep(CURRAH, 5, OK, b"\x00\x01"))
    assert not poll(m)
    assert m.uart.rx_count == 8


def test_rx_wrong_seq_dropped():
    m = mapped()
    set_byte(m, "cb_seq_out", 5)
    feed(m, rep(CURRAH, 6, OK, b"\x00\x01"))
    assert not poll(m)
    feed(m, rep(CURRAH, 4, OK, b"\x00\x02") + rep(CURRAH, 5, OK, b"\x00\x03"))
    assert poll(m)
    assert reply(m) == (OK, b"\x00\x03")
    assert byte(m, "cb_link_dead") == 0


def test_rx_bad_xor_dropped():
    m = mapped()
    set_byte(m, "cb_seq_out", 5)
    bad = rep(CURRAH, 5, OK, b"\x00\x01")
    bad = bad[:-1] + bytes([bad[-1] ^ 1])
    feed(m, bad)
    assert not poll(m)
    feed(m, rep(CURRAH, 5, OK, b"\x00\x02"))
    assert poll(m)
    assert reply(m) == (OK, b"\x00\x02")
    assert byte(m, "cb_link_dead") == 0


def test_link_dead_nodaemon():
    m = mapped()
    set_byte(m, "cb_seq_out", 1)
    feed(m, rep(PHONEME, 1, P["JP_ST_NODAEMON"]))
    assert not poll(m)
    assert byte(m, "cb_link_dead") == 1
    assert send(m, PHONEME, b"\x15").carry
    m.run_idle(5)
    assert sent(m) == b""


def test_link_dead_noise():
    m = mapped()
    feed(m, b"\x41")
    assert not poll(m)
    assert byte(m, "cb_link_dead") == 1


def test_link_dead_tx_stuck():
    m = mapped()
    m.uart.frame = 0x38             # 8N1, flow control on
    m.uart.cts = False
    assert send(m, PHONEME, bytes(256)).carry
    assert byte(m, "cb_link_dead") == 1
    queued = m.uart.tx_count
    assert queued == TX_DEPTH
    assert send(m, PHONEME, b"\x15").carry
    assert m.uart.tx_count == queued
    assert sent(m) == b""


def test_unarmed_does_nothing():
    m = body_machine()
    m.pages[BODY_PAGE][BODY_ARMED] = 0
    before = m.peek(RAMTOP, 2), m.peek(NEW_RAMTOP, 0x10000 - NEW_RAMTOP)
    tick(m)
    assert (m.peek(RAMTOP, 2), m.peek(NEW_RAMTOP, 0x10000 - NEW_RAMTOP)) == before
    assert sent(m) == b""
    assert m.uart.tx_count == 0


# The body's own HELLO when it takes over the link

HELLO = P["JP_CMD_HELLO"]
NODAEMON = P["JP_ST_NODAEMON"]


def page_byte(m, name):
    return m.pages[BODY_PAGE][m.sym[name]]


def hello_sent():
    """A body that has taken over and sent its HELLO; the HELLO's SEQ."""
    m = body_machine(hello=True)
    seq = (page_byte(m, "cb_seq") + 1) & 0xFF
    tick(m)
    return m, seq


def test_takeover_sends_hello():
    m, seq = hello_sent()
    version = bytes([INC["CB_VERSION_MAJOR"], INC["CB_VERSION_MINOR"]])
    assert sent(m).startswith(frame_req(HELLO, bytes([2, P["JP_CLIENT_CURRAH"]]) + version, seq))
    assert page_byte(m, "cb_hello_due") == 0


@pytest.mark.parametrize("status,payload", [(OK, bytes([3, 0, 7, 0x19, 16, 0])),    # dropped protocol 2
                                            (NODAEMON, b""),                       # joshua link: the daemon did not answer
                                            (OK, b"")])                            # LEN 0: no byte 0 to read
def test_hello_refused_ends_link(status, payload):
    m, seq = hello_sent()
    feed(m, rep(HELLO, seq, status, payload))
    tick(m)
    assert page_byte(m, "cb_link_dead") == 1


def test_hello_accepted():
    m, seq = hello_sent()
    feed(m, rep(HELLO, seq, OK, bytes([2, 0, 6, 0x19, 16, 0])))
    tick(m)
    assert page_byte(m, "cb_link_dead") == 0
    feed(m, rep(HELLO, (seq + 0x80) & 0xFF, OK, bytes([3, 0, 7, 0x19, 16, 0])))   # not our HELLO: dropped
    tick(m)
    assert page_byte(m, "cb_link_dead") == 0


# Send and drain

DUR = durations()


def lo(code):
    return DUR[code & 0x3F][0]


def hi(code):
    return DUR[code & 0x3F][1]


def ws_ptr(m):
    return int.from_bytes(m.peek(WS_PTR, 2), "little")


def queue(m, data):
    """Append bytes as a program does: store downward from WS_PTR, then move it."""
    p = ws_ptr(m)
    for b in data:
        m.poke(p, bytes([b]))
        p -= 1
    m.poke(WS_PTR, p.to_bytes(2, "little"))


def rewrite(m, data):
    """Copy a phrase from WS_HEAD down and set WS_PTR, as Pogo does."""
    m.poke(WS_PTR, WS_HEAD.to_bytes(2, "little"))
    queue(m, data)


def frames(m):
    """(cmd, payload) of every request frame sent so far."""
    m.run_idle(30)
    data = unescape(sent(m))
    out = []
    i = 0
    while i < len(data):
        assert data[i] == P["JP_SYNC_REQ"]
        n = data[i + 3] | data[i + 4] << 8
        out.append((data[i + 1], data[i + 5:i + 5 + n]))
        i += 6 + n
    return out


def last_seq(m):
    """SEQ of the last request frame sent."""
    data = unescape(sent(m))
    i = seq = 0
    while i < len(data):
        seq = data[i + 2]
        i += 6 + (data[i + 3] | data[i + 4] << 8)
    return seq


def ticks(m, n, start=1):
    """Run n ticks numbered from start; {tick: byte} for each byte that left the head."""
    left = {}
    for t in range(start, start + n):
        head, p = m.peek(WS_HEAD, 1)[0], ws_ptr(m)
        tick(m)
        if ws_ptr(m) == p + 1:
            left[t] = head
        else:
            assert ws_ptr(m) == p
    return left


def test_new_bytes_sent_once():
    m = body_machine()
    queue(m, b"\x18\x0a\x00")
    tick(m)
    assert frames(m) == [(PHONEME, b"\x18\x0a\x00")]
    tick(m)
    assert frames(m) == [(PHONEME, b"\x18\x0a\x00")]


def test_bit7_masked():
    m = body_machine()
    queue(m, b"\x8d")
    tick(m)
    assert frames(m) == [(PHONEME, b"\x0d")]


def test_drain_timing():
    m = body_machine()
    queue(m, b"\x18\x0a")
    assert ticks(m, 1) == {1: 0x18}
    assert ws_ptr(m) == WS_HEAD - 1
    assert m.peek(WS_HEAD, 1)[0] == 0x0a
    t0 = 1 + lo(0x18)
    assert ticks(m, t0 - 1, 2) == {t0: 0x0a}
    assert ws_ptr(m) == WS_HEAD
    queue(m, b"\x00")
    t1 = t0 + lo(0x0a)
    assert ticks(m, lo(0x0a) + 3, t0 + 1) == {t1: 0x00}
    assert ws_ptr(m) == WS_HEAD

    for head in (0x58, 0x4a):
        m = body_machine()
        queue(m, bytes([head, 0x00]))
        n = hi(head)
        assert ticks(m, n + 3) == {1: head, 1 + n: 0x00}
    assert hi(0x4a) != lo(0x4a)


def test_drain_runs_when_link_dead():
    m = body_machine()
    m.pages[BODY_PAGE][m.sym["cb_link_dead"]] = 1
    queue(m, b"\x18\x0a\x00")
    t0 = 1 + lo(0x18)
    t1 = t0 + lo(0x0a)
    left = {}
    for t in range(1, t1 + 3):
        left.update(ticks(m, 1, t))
        assert pg(m, "cb_sent_len") == count(m)
    assert left == {1: 0x18, t0: 0x0a, t1: 0x00}
    assert frames(m) == []


def test_append_while_draining():
    m = body_machine()
    queue(m, b"\x18\x0a\x00")
    assert ticks(m, 2) == {1: 0x18}
    queue(m, b"\x2a\x00")
    tick(m)
    assert frames(m) == [(PHONEME, b"\x18\x0a\x00"), (PHONEME, b"\x2a\x00")]
    assert ticks(m, 20, 4) == {1 + lo(0x18): 0x0a, 1 + lo(0x18) + lo(0x0a): 0x00,
                               1 + lo(0x18) + lo(0x0a) + lo(0x00): 0x2a,
                               1 + lo(0x18) + lo(0x0a) + lo(0x00) + lo(0x2a): 0x00}
    assert frames(m) == [(PHONEME, b"\x18\x0a\x00"), (PHONEME, b"\x2a\x00")]


def test_shift_at_248_keeps_the_sentinels():
    m = body_machine()
    queue(m, bytes([0x18] * 248 + [0]))
    # 0xFF54-0xFF55 is the buffer pointer, which the drain moves
    sentinels = m.peek(0xFF52, 2), m.peek(0xFF56, 2), m.peek(0xFE57, 1)
    tick(m)
    assert (m.peek(0xFF52, 2), m.peek(0xFF56, 2), m.peek(0xFE57, 1)) == sentinels
    assert count(m) == 248


def test_bit_7_only_rewrite_not_resent():
    m = body_machine()
    queue(m, b"\x18\x0a\x00")
    tick(m)
    held = bytes(reversed(m.peek(ws_ptr(m) + 1, count(m))))    # head first
    m.poke(WS_HEAD - held.index(0x0a), b"\x8a")
    for _ in range(9):
        tick(m)
    assert frames(m) == [(PHONEME, b"\x18\x0a\x00")]


def test_bit_7_only_rewrite_of_terminator_not_resent():
    m = body_machine()
    queue(m, b"\x18\x0a\x00")
    tick(m)
    held = bytes(reversed(m.peek(ws_ptr(m) + 1, count(m))))
    m.poke(WS_HEAD - held.index(0x00), b"\x80")
    for _ in range(9):
        tick(m)
    assert frames(m) == [(PHONEME, b"\x18\x0a\x00")]


def test_rewrite_longer():
    check_rewrite(b"\x1b\x07\x2d\x35\x00")


def test_rewrite_shorter():
    check_rewrite(b"\x1b\x00")


def check_rewrite(phrase):
    """3 bytes sent, then the phrase copied over them: STOP, then the whole buffer."""
    m = body_machine()
    queue(m, b"\x18\x0a\x00")
    tick(m)
    rewrite(m, phrase)
    tick(m)
    assert frames(m) == [(PHONEME, b"\x18\x0a\x00"), (STOP, b""), (PHONEME, phrase)]
    t0 = 1 + lo(0x18)
    assert ticks(m, t0 - 2, 3) == {t0: phrase[0]}
    assert frames(m) == [(PHONEME, b"\x18\x0a\x00"), (STOP, b""), (PHONEME, phrase)]


def test_rewrite_to_fewer_than_sent():
    m = body_machine()
    queue(m, b"\x18\x0a\x00")
    tick(m)
    rewrite(m, b"\x0a")
    tick(m)
    assert frames(m) == [(PHONEME, b"\x18\x0a\x00"), (STOP, b""), (PHONEME, b"\x0a")]
    rewrite(m, b"")
    tick(m)
    assert frames(m)[3:] == [(STOP, b"")]


def test_interrupts_off_resume():
    m = body_machine()
    queue(m, b"\x18\x0a\x00")
    assert ticks(m, 1) == {1: 0x18}
    m.run_idle(200)
    t0 = 1 + lo(0x18)
    t1 = t0 + lo(0x0a)
    assert ticks(m, t1, 2) == {t0: 0x0a, t1: 0x00}
    assert frames(m) == [(PHONEME, b"\x18\x0a\x00")]


def test_empty_sends_stop():
    m = body_machine()
    queue(m, b"\x18\x0a\x00")
    tick(m)
    map_body(m)
    call(m, "cb_empty")
    unmap_body(m)
    assert ws_ptr(m) == WS_HEAD
    page = m.pages[BODY_PAGE]
    assert page[m.sym["cb_sent_len"]] == 0 and page[m.sym["cb_busy"]] == 0
    queue(m, b"\x0a")
    assert ticks(m, 1, 2) == {2: 0x0a}
    assert frames(m) == [(PHONEME, b"\x18\x0a\x00"), (STOP, b""), (PHONEME, b"\x0a")]


# s$, keys, replies, errors

CURRAH_PATH = localenv.currah_rom()
needs_unit = pytest.mark.skipif(not CURRAH_PATH.exists(), reason="Currah ROM not found: roms/currah.rom or CURRAH_ROM")

# currah_ref.parse results: buffer bytes, or the offset of the ? for a parse error
PARSE = {
    "HELLO": bytes.fromhex("5b476d6d5700"),
    "WORLD": bytes.fromhex("6e57676d5500"),
    "AGAIN": bytes.fromhex("5864584c4b00"),
    "AB": bytes.fromhex("585c00"),
    "BA": bytes.fromhex("5c5800"),
    "ONE": bytes.fromhex("574b4700"),
    "TWO": bytes.fromhex("516e5700"),
    "THREE": bytes.fromhex("515b67474700"),
    "FOUR": bytes.fromhex("68574f6700"),
    "FIVE": bytes.fromhex("684c634700"),
    "SEVEN": bytes.fromhex("774763474b00"),
    "GOOD MORNING TO YOU": bytes.fromhex("64575755435057674b4c4b644351574371574f00"),
    "AB)CD": 3,
    "AB)": 2,
    "SIX": 2,
}
# currah_ref.key results
KEY = {0x41: bytes.fromhex("94"), 0x61: bytes.fromhex("94"),
       0x80: bytes.fromhex("3d2758280ca9"), 0x06: b""}
PA5 = 0x04                      # 11 interrupts at the low clock

CQ_PARSE, CQ_KEY = 1, 2
CQS_WAIT, CQS_STORED, CQS_HELD = 0, 1, 2


class Pi:
    """The link: CURRAH answered from PARSE and KEY (any other text is too long), PHONEME and STOP
    with OK. CURRAH replies come after delay(n) ms for the nth request, or are held for release()."""

    def __init__(self, m, delay=0.1, hold=False):
        self.m = m
        self.reqs: list[tuple[int, Req]] = []       # (interrupt count, request)
        self.held: list[bytes] = []
        self.delay = delay
        self.hold = hold
        self.replies = {}                           # text: reply payload, overriding PARSE
        reader = ReqReader()

        def on_byte(b, _t):
            req = reader.feed(b)
            if req is not None:
                self._answer(req)

        m.uart.on_byte = on_byte

    def _answer(self, req):
        self.reqs.append((self.m.frames, req))
        if req.cmd == HELLO:
            self.m.uart.feed(rep(HELLO, req.seq, OK, bytes([2, 0, 6, 0x19, 16, 0])), after_ms=0.1)
            return
        if req.cmd != CURRAH:
            self.m.uart.feed(rep(req.cmd, req.seq, OK), after_ms=0.1)
            return
        r = rep(CURRAH, req.seq, OK, self.outcome(req.payload))
        if self.hold:
            self.held.append(r)
            return
        n = len(self.currah()) - 1
        self.m.uart.feed(r, after_ms=self.delay(n) if callable(self.delay) else self.delay)

    def outcome(self, payload):
        if payload[0] == P["JP_CURRAH_KEY"]:
            return bytes([P["JP_CURRAH_OK"]]) + KEY[payload[1]]
        text = payload[1:].decode("latin-1")
        if text in self.replies:
            return self.replies[text]
        r = PARSE.get(text)
        if r is None:
            return bytes([P["JP_CURRAH_LONG"]])
        if isinstance(r, int):
            return bytes([P["JP_CURRAH_BAD"], r & 0xFF, r >> 8])
        return bytes([P["JP_CURRAH_OK"]]) + r

    def release(self, n=None, idle_ms=5):
        """Feed n held replies (all when None) together."""
        n = len(self.held) if n is None else n
        out, self.held = self.held[:n], self.held[n:]
        self.m.uart.feed(b"".join(out), after_ms=0.1)
        self.m.run_idle(idle_ms)
        return out

    def cmds(self):
        return [r.cmd for _, r in self.reqs]

    def currah(self):
        return [r.payload for _, r in self.reqs if r.cmd == CURRAH]

    def keys(self):
        return [p for p in self.currah() if p[0] == P["JP_CURRAH_KEY"]]

    def phonemes(self):
        return b"".join(r.payload for _, r in self.reqs if r.cmd == PHONEME)


def parse_req(text):
    return bytes([P["JP_CURRAH_PARSE"]]) + text.encode("latin-1")


def key_req(code):
    return bytes([P["JP_CURRAH_KEY"], code])


def spoken(*texts):
    return b"".join(bytes(b & 0x7F for b in PARSE[t]) for t in texts)


def basic_machine() -> ZX48:
    """Booted BASIC with the body in page 40 armed and the workspace seeded as the handover does,
    CPU at MAIN-1 below the new RAMTOP."""
    m = ZX48(ROM_PATH.read_bytes())
    m.sym.update(parse_sym(BODY_BIN.with_suffix(".sym")))
    data = BODY_BIN.read_bytes()
    page = m.pages[BODY_PAGE]
    page[:len(data)] = data
    page[BODY_ARMED] = 1
    page[m.sym["cb_hello_due"]] = 0     # as after its HELLO was answered, as body_machine
    m.boot()
    nextreg(m, 0xA0, 0x30)      # the Pi UART is routed to the pins
    m.poke(RAMTOP, NEW_RAMTOP.to_bytes(2, "little"))
    m.poke(NEW_RAMTOP, b"\x3e")
    m.poke(WS_HEAD, bytes([0, 0, 0, 0x51, 0xFF, 0, 0x02]))     # 0xFF51-0xFF57
    m.poke(ERR_SP, (NEW_RAMTOP - 3).to_bytes(2, "little"))
    m.cpu.sp = NEW_RAMTOP - 1
    m.cpu.pc = MAIN_1
    m.cpu.halted = False
    return m


def set_bits(m, addr, on=0, off=0):
    m.poke(addr, bytes([(m.peek(addr, 1)[0] | on) & ~off & 0xFF]))


def running(m):
    """A program's state: not syntax checking, no report."""
    set_bits(m, FLAGS, on=0x80)
    m.poke(ERR_NR, b"\xff")


def speech(**kw):
    m = basic_machine()
    running(m)
    return m, Pi(m, **kw)


def set_s(m, text):
    m.set_var("s$", text)


def get_s(m):
    return m.get_var("s$")


def press(m, code):
    """A new key, as KEYBOARD leaves it."""
    m.poke(LAST_K, bytes([code]))
    set_bits(m, FLAGS, on=0x20)


def key_taken(m):
    set_bits(m, FLAGS, off=0x20)


def pg(m, name):
    return m.pages[BODY_PAGE][m.sym[name]]


def q(m):
    """Queue entries oldest first: (kind, state, outcome)."""
    page, s = m.pages[BODY_PAGE], m.sym
    head, out = page[s["cb_q_head"]], []
    for i in range(page[s["cb_q_n"]]):
        a = s["cb_q"] + ((head + i) % s["CQ_MAX"]) * s["CQ_SIZE"]
        out.append((page[a + s["CQ_KIND"]], page[a + s["CQ_STATE"]], page[a + s["CQ_STATUS"]]))
    return out


def count(m):
    return WS_HEAD - ws_ptr(m)


def body_hook():
    """Frame hook running the body once per interrupt, before the ROM's handler."""
    seen = []

    def hook(m):
        if seen and seen[-1] == m.frames:
            return
        seen[:] = [m.frames]
        run_body(m)
    return hook


def run_program(m, lines):
    m.set_program(program(lines))
    m.press(m.frames + 3, "R")
    m.press(m.frames + 15, "ENTER")


def pause1_line(texts, last_pause=100):
    """PAUSE 1 first, so each LET runs just after an interrupt."""
    return "PAUSE 1: " + "".join(f'LET s$="{t}": PAUSE 1: ' for t in texts[:-1]) + \
        f'LET s$="{texts[-1]}": PAUSE {last_pause}'


def test_s_requested_and_stamped():
    m, pi = speech()
    set_s(m, "HELLO")
    tick(m)
    assert pi.currah() == [parse_req("HELLO")]
    assert get_s(m) == "HELLO"
    tick(m)
    assert get_s(m) == "*ELLO"
    assert pi.cmds() == [CURRAH, PHONEME]
    assert pi.phonemes() == spoken("HELLO")
    data = PARSE["HELLO"]
    assert count(m) == len(data) - 1           # the drain took the head byte
    assert m.peek(ws_ptr(m) + 1, count(m)) == bytes(reversed(data[1:]))


def test_s_requested_behind_hello():
    """The body's HELLO takes a SEQ ahead of the first request; that request's reply is still matched."""
    m, pi = speech()
    m.pages[BODY_PAGE][m.sym["cb_hello_due"]] = 1
    set_s(m, "HELLO")
    tick(m)
    tick(m)
    assert pi.cmds() == [HELLO, CURRAH, PHONEME]
    assert get_s(m) == "*ELLO" and pi.phonemes() == spoken("HELLO")
    assert m.pages[BODY_PAGE][m.sym["cb_link_dead"]] == 0


def test_s_bad():
    m, pi = speech()
    set_s(m, "AB)CD")
    tick(m)
    tick(m)
    assert get_s(m) == "?B)?D"
    for _ in range(3):
        tick(m)
    assert pi.currah() == [parse_req("AB)CD")]
    assert ws_ptr(m) == WS_HEAD
    assert pi.phonemes() == b""


def test_s_changed_before_reply():
    m, pi = speech(hold=True)
    set_s(m, "HELLO")
    tick(m)
    set_s(m, "WORLD")
    tick(m)
    assert pi.currah() == [parse_req("HELLO"), parse_req("WORLD")]
    pi.release(1)
    tick(m)
    assert pi.phonemes() == spoken("HELLO")
    assert get_s(m) == "WORLD"
    pi.release(1)
    tick(m)
    assert pi.phonemes() == spoken("HELLO", "WORLD")
    assert get_s(m) == "*ORLD"
    assert len(pi.currah()) == 2


def test_s_pause1_sequence():
    texts = ("HELLO", "WORLD", "AGAIN")
    m = basic_machine()
    pi = Pi(m, delay=30)
    m.frame_hooks.append(body_hook())
    run_program(m, [(10, pause1_line(texts))])
    m.run_frames(80)
    reqs = [(f, r.payload) for f, r in pi.reqs if r.cmd == CURRAH]
    assert [p for _, p in reqs] == [parse_req(t) for t in texts]
    f0 = reqs[0][0]
    assert [f for f, _ in reqs] == [f0, f0 + 1, f0 + 2]
    first_phoneme = next(f for f, r in pi.reqs if r.cmd == PHONEME)
    assert first_phoneme >= f0 + 2              # HELLO unanswered when WORLD was requested
    assert pi.phonemes() == spoken(*texts)
    assert get_s(m) == "*GAIN"


def test_s_pause1_behind_audio_open():
    texts = ("HELLO", "WORLD", "AGAIN", "ONE", "TWO", "THREE")
    m = basic_machine()
    pi = Pi(m, delay=lambda n: 750 if n == 0 else 0.1)
    m.frame_hooks.append(body_hook())
    run_program(m, [(10, pause1_line(texts))])
    m.run_frames(80)
    reqs = [(f, r.payload) for f, r in pi.reqs if r.cmd == CURRAH]
    assert [p for _, p in reqs] == [parse_req(t) for t in texts]
    f0 = reqs[0][0]
    assert [f for f, _ in reqs] == list(range(f0, f0 + 6))
    first_phoneme = next(f for f, r in pi.reqs if r.cmd == PHONEME)
    assert first_phoneme > reqs[-1][0]          # all six requested before the first reply
    assert first_phoneme >= f0 + 30             # behind the 750 ms hold
    assert pi.phonemes() == spoken(*texts)
    assert get_s(m) == "*HREE"


def test_s_queue_full():
    texts = ("HELLO", "WORLD", "AGAIN", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SEVEN")
    m, pi = speech(hold=True)
    for t in texts:
        set_s(m, t)
        tick(m)
    assert pi.currah() == [parse_req(t) for t in texts[:8]]
    tick(m)
    assert len(pi.currah()) == 8
    pi.release(1)
    tick(m)
    assert pi.currah() == [parse_req(t) for t in texts]


def test_s_same_text_while_pending():
    m, pi = speech(hold=True)
    set_s(m, "HELLO")
    tick(m)
    set_s(m, "HELLO")
    tick(m)
    tick(m)
    pi.release()
    tick(m)
    tick(m)
    assert pi.currah() == [parse_req("HELLO")]
    assert pi.phonemes() == spoken("HELLO")
    assert get_s(m) == "*ELLO"


def test_s_changed_text_that_does_not_fit_is_dropped():
    m, pi = speech(hold=True)
    queue(m, bytes([PA5]) * 240)
    set_s(m, "GOOD MORNING TO YOU")
    tick(m)
    set_s(m, "HELLO")
    tick(m)
    assert pi.currah() == [parse_req("GOOD MORNING TO YOU"), parse_req("HELLO")]
    pi.release()
    assert count(m) + len(PARSE["GOOD MORNING TO YOU"]) > 249
    tick(m)
    assert get_s(m) == "*ELLO"
    assert pi.phonemes() == bytes([PA5]) * 240 + spoken("HELLO")
    assert q(m) == []


def test_s_held_then_changed():
    # The next text is requested only once the held entry is gone: step 2 runs before step 4.
    text = "GOOD MORNING TO YOU"
    m, pi = speech()
    queue(m, bytes([PA5]) * 240)
    set_s(m, text)
    tick(m)
    tick(m)
    assert q(m) == [(CQ_PARSE, CQS_HELD, P["JP_CURRAH_OK"])]
    set_s(m, "HELLO")
    tick(m)
    assert [e[:2] for e in q(m)] == [(CQ_PARSE, CQS_WAIT)]
    assert pi.currah() == [parse_req(text), parse_req("HELLO")]
    assert pi.phonemes() == bytes([PA5]) * 240
    tick(m)
    assert get_s(m) == "*ELLO"
    assert q(m) == []
    assert pi.phonemes() == bytes([PA5]) * 240 + spoken("HELLO")


def add_array(m):
    """Numeric array d(3) at the end of the variables."""
    rec = bytes([0x84]) + (18).to_bytes(2, "little") + bytes([1]) + (3).to_bytes(2, "little") \
        + bytes(15)
    _, end = m._var_area()
    m._splice(end, 0, rec, keep=(VARS,))


def test_s_found_among_variables():
    m, pi = speech()
    m.set_var("a", 5)
    m.set_var("abc", 7)
    m.set_var("t$", "WORLD")
    add_array(m)
    set_s(m, "HELLO")
    m.set_var("keys", 0)
    start, end = m._var_area()
    names = [name for _, _, name in m._scan_vars()]
    assert names == ["a", "abc", "t$", "d()", "s$", "keys"]
    text_at = next(a for a, _, name in m._scan_vars() if name == "s$") + 3 - start
    before = m.peek(start, end - start)
    tick(m)
    assert pi.currah() == [parse_req("HELLO")]
    assert m.peek(WS_FLAGS, 1)[0] & 0x02 == 0   # keys found after s$
    tick(m)
    assert get_s(m) == "*ELLO"
    after = m.peek(start, end - start)
    assert [i for i in range(len(after)) if after[i] != before[i]] == [text_at]
    set_s(m, "AB)CD")
    before = m.peek(start, end - start)
    tick(m)
    tick(m)
    assert get_s(m) == "?B)?D"
    after = m.peek(start, end - start)
    assert [i for i in range(len(after)) if after[i] != before[i]] == [text_at, text_at + 3]


def test_s_replies_in_burst():
    texts = ("AB)CD", "SIX", "AB)")
    m, pi = speech(hold=True)
    for t in texts:
        set_s(m, t)
        tick(m)
    assert len(pi.currah()) == 3
    out = pi.release()
    assert [len(r) for r in out] == [9, 9, 9]
    tick(m)
    assert q(m) == []
    assert get_s(m) == "?B?"


def test_overflow_resumes_speech():
    texts = ("HELLO", "WORLD", "AGAIN", "ONE")
    m, pi = speech(hold=True)
    pi.replies = {t: b"\x00" + bytes([PA5]) * 159 + b"\x00" for t in texts}
    for t in texts:
        set_s(m, t)
        tick(m)
    pi.replies = {}
    out = pi.release(idle_ms=80)                # no tick while they arrive
    assert sum(len(r) for r in out) > 600
    tick(m)
    assert pg(m, "cb_link_dead") == 0
    assert pi.currah() == [parse_req(t) for t in texts] + [parse_req("ONE")]
    assert q(m) == [(CQ_PARSE, CQS_WAIT, q(m)[0][2])]
    assert pi.phonemes() == b""
    pi.release()
    tick(m)
    assert pi.phonemes() == spoken("ONE")
    assert get_s(m) == "*NE"
    assert pg(m, "cb_link_dead") == 0


# Body T-states in one interrupt at most while replies stream in: the Rx budget (384 bytes) at
# 90 T per payload byte, two 256-byte replies completed in it (each copied twice, about 13,000 T),
# and 6,000 T for header and XOR bytes and the other steps.
RX_BUDGET_T = 384 * 90 + 2 * 13_000 + 6_000


def test_rx_burst_bounded_per_interrupt():
    texts = ("HELLO", "WORLD", "AGAIN", "ONE", "TWO", "THREE", "FOUR", "FIVE")
    m, pi = speech(hold=True)
    data = {t: bytes([0x01 + k]) * 248 + b"\x00" for k, t in enumerate(texts)}
    pi.replies = {t: b"\x00" + d for t, d in data.items()}
    for t in texts:
        set_s(m, t)
        tick(m)
    assert len(pi.held) == 8 and all(len(r) == 256 for r in pi.held)
    set_bits(m, FLAGS, off=0x80)                # replies wait at the head: Rx alone in the body
    m.uart.feed(b"".join(pi.held) + b"\x41" * 256, after_ms=0.1)
    pi.held = []
    start, spent, left = m.now_ms, [], []
    for i in range(14):
        m.run_idle(max(0.0, start + 35 + 20 * i - m.now_ms))     # 35 ms: over the budget waiting
        t = m.now_ms
        run_body(m)
        spent.append(round((m.now_ms - t) * m.cpu_hz / 1000))
        left.append(m.uart.rx_count)
    assert max(spent) <= RX_BUDGET_T, spent
    assert left[0] > 0                          # the budget, not the FIFO, ended the first read
    assert pg(m, "cb_link_dead") == 1           # the trailing noise
    assert max(spent[-3:]) < 2_000 and left[-1] == 255         # dead: the rest of the noise stays
    assert q(m) == [(CQ_PARSE, CQS_STORED, OK)] * 8
    s, page, head = m.sym, m.pages[BODY_PAGE], pg(m, "cb_q_head")
    for i, t in enumerate(texts):
        a = s["cb_q"] + ((head + i) % s["CQ_MAX"]) * s["CQ_SIZE"]
        assert page[a + s["CQ_LEN"]] == 249
        assert bytes(page[a + s["CQ_DATA"]:a + s["CQ_DATA"] + 249]) == data[t]
    set_bits(m, FLAGS, on=0x80)
    tick(m)
    assert q(m) == [(CQ_PARSE, CQS_HELD, OK)]   # FIVE waits for room behind HELLO's bytes
    assert m.peek(ws_ptr(m) + 1, count(m)) == bytes(reversed(data["HELLO"][1:]))


def test_s_stamped_when_link_dead():
    m, pi = speech()
    m.pages[BODY_PAGE][m.sym["cb_link_dead"]] = 1
    set_s(m, "HELLO")
    tick(m)
    assert get_s(m) == "*ELLO"
    for text in ("?AB", "*AB", ""):
        set_s(m, text)
        tick(m)
        assert get_s(m) == text
    assert pi.reqs == [] and sent(m) == b""
    assert ws_ptr(m) == WS_HEAD


def test_s_waits_while_basic_busy():
    m, pi = speech(hold=True)
    set_s(m, "HELLO")
    tick(m)
    set_bits(m, FLAGS, off=0x80)                # syntax checking
    pi.release()
    tick(m)
    tick(m)
    assert ws_ptr(m) == WS_HEAD
    assert get_s(m) == "HELLO"
    assert [e[:2] for e in q(m)] == [(CQ_PARSE, CQS_STORED)]
    set_bits(m, FLAGS, on=0x80)
    tick(m)
    assert get_s(m) == "*ELLO"
    assert pi.phonemes() == spoken("HELLO")
    assert pi.currah() == [parse_req("HELLO")]


def test_s_anagram_requested():
    m, pi = speech(hold=True)
    set_s(m, "AB")
    tick(m)
    set_s(m, "BA")
    tick(m)
    assert pi.currah() == [parse_req("AB"), parse_req("BA")]


def test_s_changed_bad_ignored():
    m, pi = speech(hold=True)
    set_s(m, "AB)CD")
    tick(m)
    set_s(m, "ZZZZZ")
    tick(m)
    pi.release(1)
    tick(m)
    assert get_s(m) == "ZZZZZ"
    assert ws_ptr(m) == WS_HEAD
    assert pi.phonemes() == b""
    assert pi.currah() == [parse_req("AB)CD"), parse_req("ZZZZZ")]


def test_workspace_unprotected():
    m, pi = speech()
    queue(m, b"\x18\x0a\x00")
    set_s(m, "HELLO")
    press(m, 0x41)
    m.poke(RAMTOP, (0xFF60).to_bytes(2, "little"))
    m.poke(ERR_NR, b"\x14")
    before = m.peek(0xFE58, 0x10000 - 0xFE58)
    state = m.peek(RAMTOP, 2), m.peek(ERR_SP, 2), m.cpu.pc, m.cpu.sp
    tick(m)
    tick(m)
    assert m.peek(0xFE58, 0x10000 - 0xFE58) == before
    assert (m.peek(RAMTOP, 2), m.peek(ERR_SP, 2), m.cpu.pc, m.cpu.sp) == state
    assert get_s(m) == "HELLO"
    assert pi.reqs == [] and sent(m) == b""


def test_pointer_below_ramtop_empties():
    m, pi = speech()
    m.poke(RAMTOP, (0xFF00).to_bytes(2, "little"))
    m.poke(WS_PTR, (0xFEF0).to_bytes(2, "little"))
    tick(m)
    assert ws_ptr(m) == WS_HEAD
    assert pi.cmds() == [STOP]
    tick(m)
    tick(m)
    assert pi.cmds() == [STOP]


def boot_state(m):
    m.run_frames(30)


def new_state(m):
    m.run_frames(30)
    m.press(m.frames + 3, "A")                  # NEW in K mode
    m.press(m.frames + 15, "ENTER")
    m.run_frames(250)


def report_state(m):
    m.set_program(program([(10, "STOP")]))
    m.run_frames(30)
    m.press(m.frames + 3, "R")
    m.press(m.frames + 15, "ENTER")
    m.run_frames(40)


def enter_state(m):
    m.run_frames(30)
    m.press(m.frames + 3, "ENTER")
    m.run_frames(30)


@needs_unit
def test_key_silent_before_enter():
    import currah_ref
    want = currah_ref.key_echo_before_enter()
    for setup in (boot_state, new_state, report_state, enter_state):
        m = basic_machine()
        setup(m)
        pi = Pi(m)
        press(m, 0x41)
        tick(m)
        tick(m)
        expect = True if setup is enter_state else want
        assert bool(pi.keys()) == expect, setup.__name__


def test_s_same_text_again():
    m, pi = speech()
    set_s(m, "HELLO")
    tick(m)
    tick(m)
    assert get_s(m) == "*ELLO"
    set_s(m, "HELLO")
    for _ in range(5):
        tick(m)
    assert pi.currah() == [parse_req("HELLO")] * 2
    assert pi.phonemes() == spoken("HELLO", "HELLO")
    assert get_s(m) == "*ELLO"


def test_s_held_until_room():
    text = "GOOD MORNING TO YOU"
    n = len(PARSE[text])
    m, pi = speech()
    queue(m, bytes([PA5]) * 240)
    set_s(m, text)
    tick(m)
    tick(m)
    assert q(m) == [(CQ_PARSE, CQS_HELD, P["JP_CURRAH_OK"])]
    assert get_s(m) == text
    press(m, 0x41)
    tick(m)
    assert pi.keys() == []
    held = 3
    while True:
        assert held < 300
        assert q(m) == [(CQ_PARSE, CQS_HELD, P["JP_CURRAH_OK"])]
        before = count(m)                       # as the apply sees it, before the drain
        tick(m)
        if get_s(m) != text:
            break
        assert before + n > 249
        held += 1
    assert before + n <= 249
    assert held > 100                           # longer than the timeout
    assert get_s(m) == "*" + text[1:]
    assert q(m) == []
    assert pi.phonemes() == bytes([PA5]) * 240 + spoken(text)
    assert pi.currah() == [parse_req(text)]


def test_s_long_not_repeated():
    text = "HELLO " * 40
    m, pi = speech()
    set_s(m, text)
    for _ in range(3):
        tick(m)
    assert pi.currah() == [parse_req(text)]
    assert q(m) == []
    for _ in range(100):
        tick(m)
    assert pi.currah() == [parse_req(text)]
    assert get_s(m) == text
    set_s(m, "HELLO")
    tick(m)
    assert pi.currah() == [parse_req(text), parse_req("HELLO")]


T1 = "HELLO " * 46 + "BSPATFPEBKBNZEAFZDRSHEDQ"            # 300 chars, sum 0xF6BD
T2 = "GOOD MORNING TO YOU, AND GOOD EVENING TO YOU"         # 44 chars, sum 0xF6BD


def rot_sum(text):
    """cb_find_s's sum: rotate left one bit, then add the character, 16 bits."""
    h = 0
    for c in text.encode("latin-1"):
        h = ((h << 1) | (h >> 15)) & 0xFFFF
        h = (h + c) & 0xFFFF
    return h


def test_s_long_record_keeps_the_whole_length():
    assert len(T1) == 300 and len(T2) == 44
    assert rot_sum(T1) == rot_sum(T2) == 0xF6BD
    m, pi = speech()
    pi.replies[T2] = bytes([P["JP_CURRAH_OK"], 0x17, 0x00])
    set_s(m, T1)
    [tick(m) for _ in range(3)]
    set_s(m, T2)
    tick(m)
    tick(m)
    assert pi.currah() == [parse_req(T1), parse_req(T2)]
    assert get_s(m)[0] == "*"


def test_s_256_zero_bytes_is_requested():
    m, pi = speech()
    set_s(m, "\x00" * 256)
    tick(m)
    assert pi.currah() == [parse_req("\x00" * 256)]


LONG_TEXT = "(OO) " * 58 + "A"          # 291 characters, as the longest phrase of the demo tape


def test_s_over_255_sent_whole():
    m, pi = speech()
    data = bytes([0x17, 0x57] * 40) + b"\x00"
    pi.replies[LONG_TEXT] = bytes([P["JP_CURRAH_OK"]]) + data
    set_s(m, LONG_TEXT)
    tick(m)
    assert pi.currah() == [parse_req(LONG_TEXT)]
    tick(m)
    assert get_s(m) == "*" + LONG_TEXT[1:]
    for _ in range(3):
        tick(m)
    assert pi.currah() == [parse_req(LONG_TEXT)]
    assert pi.phonemes()[:len(data)] == bytes(b & 0x7F for b in data)


def test_s_bad_past_255():
    m, pi = speech()
    pi.replies[LONG_TEXT] = bytes([P["JP_CURRAH_BAD"], 280 & 0xFF, 280 >> 8])
    set_s(m, LONG_TEXT)
    tick(m)
    tick(m)
    want = list(LONG_TEXT)
    want[0] = want[280] = "?"
    assert get_s(m) == "".join(want)


def test_s_bad_offset_past_the_text_ignored():
    m, pi = speech()
    pi.replies[LONG_TEXT] = bytes([P["JP_CURRAH_BAD"], 291 & 0xFF, 291 >> 8])
    set_s(m, LONG_TEXT)
    before = m.peek(*[(a, e - a) for a, e in [m._var_area()]][0])
    tick(m)
    tick(m)
    assert get_s(m) == "?" + LONG_TEXT[1:]
    after = m.peek(*[(a, e - a) for a, e in [m._var_area()]][0])
    assert sum(1 for x, y in zip(before, after) if x != y) == 1


def test_s_same_length_low_byte_is_a_new_text():
    # 35 and 291 characters share the low byte of the length; the sums differ.
    m, pi = speech()
    short = LONG_TEXT[:35]
    pi.replies[short] = bytes([P["JP_CURRAH_OK"], 0x17, 0x00])
    pi.replies[LONG_TEXT] = bytes([P["JP_CURRAH_OK"], 0x57, 0x00])
    set_s(m, short)
    tick(m)
    tick(m)
    set_s(m, LONG_TEXT)
    tick(m)
    tick(m)
    assert pi.currah() == [parse_req(short), parse_req(LONG_TEXT)]
    assert get_s(m)[0] == "*"


def test_s_over_1023_not_sent():
    m, pi = speech()
    set_s(m, "A" * 1024)
    for _ in range(3):
        tick(m)
    assert pi.currah() == []
    assert get_s(m) == "A" * 1024
    set_s(m, "A" * 1023)
    tick(m)
    assert pi.currah() == [parse_req("A" * 1023)]


@needs_unit
def test_s_at_command_line():
    import currah_ref
    want = currah_ref.parses_at_command_line()
    m = basic_machine()
    enter_state(m)
    pi = Pi(m)
    set_s(m, "HELLO")
    for _ in range(3):
        tick(m)
    assert bool(pi.currah()) == want


def test_timeout_rerequests():
    m, pi = speech(hold=True)
    set_s(m, "HELLO")
    tick(m)                                     # tick 1
    set_s(m, "WORLD")
    tick(m)
    for _ in range(3, 101):
        tick(m)
    assert len(pi.currah()) == 2
    tick(m)                                     # tick 101
    assert pi.currah() == [parse_req("HELLO"), parse_req("WORLD"), parse_req("WORLD")]
    assert [e[:2] for e in q(m)] == [(CQ_PARSE, CQS_WAIT)]
    pi.release(2)                               # the abandoned SEQs
    tick(m)
    assert pi.phonemes() == b""
    assert get_s(m) == "WORLD"
    assert [e[:2] for e in q(m)] == [(CQ_PARSE, CQS_WAIT)]
    pi.release()
    tick(m)
    assert pi.phonemes() == spoken("WORLD")
    assert get_s(m) == "*ORLD"


def test_timeout_counts_from_progress():
    m, pi = speech(hold=True)
    set_s(m, "HELLO")
    tick(m)                                     # tick 1
    set_s(m, "WORLD")
    tick(m)
    for _ in range(3, 90):
        tick(m)
    pi.release(1)
    tick(m)                                     # tick 90
    assert pi.phonemes() == spoken("HELLO")
    for _ in range(91, 190):
        tick(m)
    assert len(pi.currah()) == 2
    assert [e[:2] for e in q(m)] == [(CQ_PARSE, CQS_WAIT)]
    tick(m)                                     # tick 190
    assert pi.currah() == [parse_req("HELLO"), parse_req("WORLD"), parse_req("WORLD")]


def test_key_into_empty():
    m, pi = speech()
    press(m, 0x41)
    tick(m)
    assert pi.currah() == [key_req(0x41)]
    tick(m)
    assert pi.cmds() == [CURRAH, PHONEME]
    assert pi.phonemes() == bytes(b & 0x7F for b in KEY[0x41])


def test_key_replaces_key():
    m, pi = speech()
    press(m, 0x80)
    tick(m)
    key_taken(m)
    tick(m)
    assert pi.phonemes() == bytes(b & 0x7F for b in KEY[0x80])
    press(m, 0x41)
    tick(m)
    assert count(m) == len(KEY[0x80]) - 1      # the 0x80 echo, less its head byte
    tick(m)
    assert pi.currah() == [key_req(0x80), key_req(0x41)]
    assert pi.cmds() == [CURRAH, PHONEME, CURRAH, STOP, PHONEME]
    assert pi.reqs[-1][1].payload == bytes(b & 0x7F for b in KEY[0x41])
    # emptied, then the one-byte echo queued and taken at once by the drain (busy was cleared)
    assert count(m) == 0
    assert pg(m, "cb_busy") == lo(KEY[0x41][0])
    assert pg(m, "cb_sent_len") == 0
    assert lo(KEY[0x41][0]) not in {lo(b) for b in KEY[0x80][1:]}


@needs_unit
def test_key_no_entry_reference():
    import currah_ref
    assert currah_ref.key(0x06) == KEY[0x06] == b""
    assert not currah_ref.key_empties_echo(0x06)
    assert currah_ref.key_empties_echo(0x41)


def test_key_no_entry_keeps_echo():
    m, pi = speech()
    press(m, 0x80)
    tick(m)
    key_taken(m)
    tick(m)
    n = count(m)
    press(m, 0x06)
    tick(m)
    key_taken(m)
    tick(m)
    assert pi.currah() == [key_req(0x80), key_req(0x06)]
    assert pi.cmds() == [CURRAH, PHONEME, CURRAH]
    assert n - 1 <= count(m) <= n
    assert m.peek(WS_HEAD - count(m) + 1, count(m)) == bytes(reversed(KEY[0x80][-count(m):]))


def test_key_dropped_behind_speech():
    m, pi = speech()
    set_s(m, "HELLO")
    tick(m)
    tick(m)
    assert count(m) > 0
    press(m, 0x41)
    tick(m)
    tick(m)
    assert pi.currah() == [parse_req("HELLO")]


def test_key_held_one_echo():
    m = basic_machine()
    pi = Pi(m)
    m.frame_hooks.append(body_hook())
    run_program(m, [(10, "GO TO 10")])
    m.run_frames(40)
    m.poke(REPDEL, bytes([10]))
    m.poke(REPPER, bytes([3]))
    repeats = []
    m.frame_hooks.append(lambda mm: repeats.append(mm.peek(KSTATE + 6, 1)[0]))
    m.press(m.frames + 2, "A", 30)
    m.run_frames(40)
    assert sum(1 for a, b in zip(repeats, repeats[1:]) if a == 1 and b == 3) >= 3
    assert pi.keys() == [key_req(0x61)]
    assert pi.phonemes() == bytes(b & 0x7F for b in KEY[0x61])


def test_key_off():
    m, pi = speech()
    m.set_var("keys", 0)
    tick(m)
    assert m.peek(WS_FLAGS, 1)[0] & 0x02 == 0
    press(m, 0x41)
    tick(m)
    assert pi.keys() == []
    key_taken(m)
    m.set_var("keys", 1)
    tick(m)
    assert m.peek(WS_FLAGS, 1)[0] & 0x02
    press(m, 0x41)
    tick(m)
    assert pi.keys() == [key_req(0x41)]


def test_flags_bits_7_2_cleared():
    """Each interrupt leaves flag bits 7 and 2 clear, as the unit's handler does; programs detect
    the unit by writing the flags and reading them back after an interrupt."""
    m = body_machine()
    for v in (0x7D, 0x80, 0x04, 0xFD, 0x01):
        m.poke(WS_FLAGS, bytes([v]))
        run_body(m)
        assert m.peek(WS_FLAGS, 1)[0] == v & 0x7B, hex(v)


def test_flags_untouched_unprotected():
    m = body_machine()
    m.poke(RAMTOP, (0xFF57).to_bytes(2, "little"))
    m.poke(WS_FLAGS, b"\x7d")
    run_body(m)
    assert m.peek(WS_FLAGS, 1)[0] == 0x7D


def test_break_stops_once():
    m, pi = speech()
    queue(m, b"\x18\x0a\x00")
    tick(m)
    assert pi.cmds() == [PHONEME]
    m.poke(ERR_NR, b"\x14")                     # L BREAK into program
    tick(m)
    assert ws_ptr(m) == WS_HEAD
    assert pi.cmds() == [PHONEME, STOP]
    for _ in range(3):
        tick(m)
    assert pi.cmds() == [PHONEME, STOP]
    assert pg(m, "cb_err") == 0x14


def test_heartbeat_after_3000_idle_interrupts():
    m = body_machine()
    map_body(m)
    ticks(m, 2999)
    assert frames(m) == []
    ticks(m, 1)
    assert frames(m) == [(STATUS, b"")]
    feed(m, rep(STATUS, last_seq(m), OK, bytes(5)))
    ticks(m, 2)
    queue(m, bytes([lo(1)]))                   # the next speech request still works
    ticks(m, 3)
    assert frames(m)[-1][0] == PHONEME


def test_heartbeat_counts_from_last_request():
    m = body_machine()
    map_body(m)
    ticks(m, 2000)
    queue(m, bytes([lo(1)]))
    ticks(m, 2500)
    assert [c for c, _ in frames(m)].count(STATUS) == 0
    ticks(m, 600)
    assert [c for c, _ in frames(m)].count(STATUS) == 1


def test_no_heartbeat_when_link_dead():
    m = body_machine()
    map_body(m)
    set_byte(m, "cb_link_dead", 1)
    ticks(m, 3100)
    assert frames(m) == []


def test_late_heartbeat_reply_leaves_the_next_currah_request_alone():
    m, pi = speech(hold=True)
    for _ in range(3000):
        tick(m)
    assert pi.cmds() == [STATUS]
    set_s(m, "HELLO")
    tick(m)
    assert pi.cmds() == [STATUS, CURRAH]
    pi.release()                               # the STATUS reply first, then the CURRAH reply
    tick(m)
    tick(m)
    assert get_s(m) == "*ELLO" and pi.phonemes() == spoken("HELLO")


E_LINE = 23641
VAR_T = 140                         # per variable and interrupt; the unit takes about 137


def body_t(m):
    t = m.now_ms
    run_body(m)
    spent = round((m.now_ms - t) * m.cpu_hz / 1000)
    m.run_idle(20)
    return spent


def scan_t(names, keys):
    """Idle interrupt with these numeric variables ahead of a stamped s$."""
    m, pi = speech()
    if keys:
        m.set_var("keys", 0)
    for n in names:
        m.set_var(n, 1)
    set_s(m, "*ELLO")
    spent = body_t(m)
    assert pi.cmds() == []
    return spent


@pytest.mark.parametrize("keys", [True, False])
def test_variable_scan_cost(keys):
    names = [chr(c) for c in range(ord("a"), ord("y"))]
    assert scan_t(names, keys) - scan_t([], keys) <= len(names) * VAR_T


def test_keys_before_s_and_similar_names():
    m, pi = speech()
    m.set_var("kite", 3)
    m.set_var("key", 1)
    m.set_var("keysx", 1)
    m.set_var("k", 1)
    m.set_var("keys", 1)
    m.set_var("ab", 2)
    set_s(m, "HELLO")
    tick(m)
    assert m.peek(WS_FLAGS, 1)[0] & 0x02
    assert pi.currah() == [parse_req("HELLO")]
    tick(m)
    assert get_s(m) == "*ELLO"
    m.set_var("keys", 0)
    tick(m)
    assert m.peek(WS_FLAGS, 1)[0] & 0x02 == 0


def test_for_variable_and_string_array_skipped():
    m, pi = speech()
    _, end = m._var_area()
    loop = bytes([0xE0 | 9]) + bytes(18)                                   # FOR i
    chars = bytes([0xC0 | 3]) + (8).to_bytes(2, "little") + bytes([1, 5, 0]) + b"S\x05\x00XX"   # c$(5)
    m._splice(end, 0, loop + chars, keep=(VARS,))
    set_s(m, "HELLO")
    tick(m)
    tick(m)
    assert pi.currah() == [parse_req("HELLO")] and get_s(m) == "*ELLO"


def test_s_past_the_variables_ignored():
    m, pi = speech()
    m.set_var("a", 1)
    _, end = m._var_area()
    e_line = int.from_bytes(m.peek(E_LINE, 2), "little")
    assert m.peek(e_line - 1, 1) == b"\x80"
    m.poke(e_line - 1, bytes([0x61]))                   # the end marker reads as a number
    m.poke(e_line + 5, b"\x53\x05\x00HELLO\x80")
    tick(m)
    tick(m)
    assert pi.cmds() == [] and m.peek(e_line + 8, 5) == b"HELLO"


def test_wrapping_string_length_ends_the_scan():
    m, pi = speech()
    m.set_var("t$", "X")
    set_s(m, "HELLO")
    at = next(a for a, _, name in m._scan_vars() if name == "t$")
    m.poke(at + 1, (0xFFFD).to_bytes(2, "little"))
    assert body_t(m) < 3000
    assert pi.cmds() == []


FULL = bytes([0x18] * 199 + [0x00])     # 200 allophones waiting, the first lasting several interrupts
CMP_T = 2600                            # an idle interrupt with a full buffer over one with 3 bytes


def test_full_buffer_compare_cost():
    def idle_t(data):
        m = body_machine()
        queue(m, data)
        tick(m)
        assert lo(data[0]) > 2
        return body_t(m)
    assert idle_t(FULL) - idle_t(FULL[:2] + b"\x00") <= CMP_T


@pytest.mark.parametrize("at", [1, 100, 198])
def test_full_buffer_same_length_rewrite_found(at):
    m = body_machine()
    queue(m, FULL)
    tick(m)
    m.poke(WS_HEAD - at, b"\x2a")
    left = len(FULL)
    for _ in range(8):
        tick(m)
        left = WS_HEAD - ws_ptr(m)
        sent = frames(m)
        if len(sent) > 1:
            break
    want = bytes(b & 0x7F for b in reversed(m.peek(ws_ptr(m) + 1, left)))
    assert 0x2a in want
    assert sent[:2] == [(PHONEME, FULL), (STOP, b"")] and len(sent) == 3
    resent = sent[2][1]                  # the drain may take the head in the interrupt that sends
    assert sent[2][0] == PHONEME and resent[-len(want):] == want and len(resent) - len(want) in (0, 1)
    for _ in range(8):
        tick(m)
    assert len(frames(m)) == 3
