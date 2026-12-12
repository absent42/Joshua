# SPDX-License-Identifier: MIT
"""JSEND (build\\JSEND) against a scripted Pi that reads and answers the page from the harness clock."""
import binascii
import json
from pathlib import Path
from typing import NamedTuple

import pytest

from harness import CYCLES_PER_MS, PORT_NR_DATA, PORT_NR_SELECT, STACK_TOP, NextMachine
from test_jspi_proto import parse_inc

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / "build" / "JSEND"
ORG = 0x2000

J, _ = parse_inc("protocol/jspi_proto.inc")
VEC = {v["name"]: v for v in json.loads((ROOT / "protocol" / "jspi_vectors.json").read_text())}
MAGIC = b"JOSHSPI1"
HELLO, NAME, DATA, END, ABANDON = (J["JS_STEP_" + s] for s in ("HELLO", "NAME", "DATA", "END", "ABANDON"))
BLOCK = J["JS_BLOCK_MAX"]
RC = {k[6:]: v for k, v in J.items() if k.startswith("JS_RC_")}

# esxDOS hooks and the NextZXOS IDE_BANK call (NextZXOS API)
F_OPEN, F_CLOSE, F_READ, F_FSTAT = 0x9A, 0x9B, 0x9D, 0xA1
M_P3DOS, IDE_BANK = 0x94, 0x01BD
HANDLE = 7
ESX_ENOENT, ESX_EIO = 5, 6
RC_INUSE = 0x24

VARS_SYS = 23627            # sysvar VARS
VARS_AT = 0x5D00
BORDCR = 0x5C48             # sysvar: bits 3-5 the border colour
BORDCR_ENTRY = 0x6A         # bright, border 5 (cyan), ink 2
BORDER_ENTRY = 5
STRIPES = {1, 6}            # blue and yellow
SCR_CT = 0x5C8C             # sysvar: scrolls left before the scroll? prompt
PAGE = 0x6000               # SP 0xFF00 is above 0xA000, so the dot maps MMU3
MMU_REG = 0x53
MMU_ENTRY = 11              # nextreg.txt 0x53: soft reset 11
STACK_LOW = 0x9F00          # below 0xA000: the dot maps MMU5
PAGE_LOW = 0xA000
MMU5_REG = 0x55
MMU5_ENTRY = 5              # nextreg.txt 0x55: soft reset 5
PAGE_NO = 40
A_NAME = b"c:/jsend/test.bin"
X_NAME = b"/ram/jin/0"
KEY_CAPS, KEY_SPACE, KEY_ENTER = 0xFEFE, 0x7FFE, 0xBFFE


def crc16(data):
    """CRC-16/CCITT-FALSE: polynomial 0x1021, start 0xFFFF, no reflection, no final XOR."""
    return binascii.crc_hqx(bytes(data), 0xFFFF)


def hdr_good(h):
    return h[:8] == MAGIC and crc16(h[8:20]) == h[25] | h[26] << 8


class Step(NamedTuple):
    header: bytes
    block: bytes
    ms: float

    step = property(lambda s: s.header[10])
    seq = property(lambda s: s.header[11])
    length = property(lambda s: s.header[12] | s.header[13] << 8)
    flen = property(lambda s: int.from_bytes(s.header[14:18], "little"))
    bcrc = property(lambda s: s.header[18] | s.header[19] << 8)
    hcrc = property(lambda s: s.header[25] | s.header[26] << 8)
    page = property(lambda s: s.header + s.block)


def var_str(letter, text):
    return bytes([0x40 + ord(letter) - 0x60]) + len(text).to_bytes(2, "little") + text


# Variables ahead of a$ and x$, one of each other kind (number, long-named number, FOR,
# number array, character array a$(), string b$).
OTHER_VARS = (bytes([0x60 + 14]) + bytes(5)
              + bytes([0xA0 + 3, ord("o"), ord("u") | 0x80]) + bytes(5)
              + bytes([0xE0 + 9]) + bytes(18)
              + bytes([0x80 + 4]) + (4).to_bytes(2, "little") + bytes([1, 1, 0, 0])
              + bytes([0xC0 + 1]) + (5).to_bytes(2, "little") + bytes([1, 2, 0, 0x41, 0x42])
              + var_str("b", b"zz"))


def setup(m, a=A_NAME, x=X_NAME, data=b"", page=PAGE_NO, read_fail=None, open_err=None):
    """Variables area with a$ and x$ (None: missing), esxDOS serving data as a$, an IDE_BANK that
    hands out page (None: none left), and build\\JSEND at 0x2000. Returns the call log."""
    v = OTHER_VARS + (var_str("a", a) if a is not None else b"") + (var_str("x", x) if x is not None else b"")
    m.poke(VARS_AT, v + b"\x80")
    m.poke(VARS_SYS, VARS_AT.to_bytes(2, "little"))
    m.poke(BORDCR, bytes([BORDCR_ENTRY]))
    m.poke(SCR_CT, b"\x01")                 # the next scroll would ask scroll?
    m.nr[MMU_REG] = MMU_ENTRY
    m.nr[0x7F] = 0xFF
    log = {"opens": [], "closed": 0, "pos": 0, "reads": [], "read_ms": [], "alloc": 0, "freed": []}

    def f_open(mm):
        addr, s = mm.cpu.hl, bytearray()
        while (c := mm.peek(addr, 1)[0]) != 0:
            s.append(c)
            addr += 1
        log["opens"].append((mm.cpu.a, mm.cpu.bc >> 8, bytes(s)))
        if open_err or bytes(s) != a:
            mm.cpu.a, mm.carry = open_err or ESX_ENOENT, True
            return
        mm.cpu.a, mm.carry = HANDLE, False

    def f_fstat(mm):
        assert mm.cpu.a == HANDLE
        mm.poke(mm.cpu.hl, b"*\x81\x20\x00\x00\x00\x00" + len(data).to_bytes(4, "little"))
        mm.carry = False

    def f_read(mm):
        assert mm.cpu.a == HANDLE
        log["reads"].append((mm.cpu.hl, mm.cpu.bc))
        if read_fail == len(log["reads"]):
            mm.cpu.a, mm.cpu.bc, mm.carry = ESX_EIO, 0, True
            return
        chunk = data[log["pos"]:log["pos"] + mm.cpu.bc]
        mm.poke(mm.cpu.hl, chunk)
        log["pos"] += len(chunk)
        mm.cpu.bc = mm.cpu.de = len(chunk)
        mm.cpu.hl = mm.cpu.hl + len(chunk)
        mm.carry = False
        log["read_ms"].append(mm.now_ms)

    def f_close(mm):
        assert mm.cpu.a == HANDLE
        log["closed"] += 1
        mm.cpu.a, mm.carry = 0, False

    def p3dos(mm):
        c = mm.cpu
        assert c.de == IDE_BANK and c.bc & 0xFF == 7 and c.alt_hl >> 8 == 0
        reason = c.alt_hl & 0xFF
        if reason == 1:
            log["alloc"] += 1
            if page is None:
                c.a, mm.carry = RC_INUSE, False
            else:
                c.de, mm.carry = page, True
        else:
            assert reason == 3
            log["freed"].append(c.alt_de & 0xFF)
            mm.carry = True

    m.esxdos.update({F_OPEN: f_open, F_FSTAT: f_fstat, F_READ: f_read, F_CLOSE: f_close, M_P3DOS: p3dos})
    m.load(BIN, ORG)
    return log


class Pi:
    """The Pi end: at each poll reads the page, records each new step whose header CRC is good and
    answers it after delay(n) ms by writing bytes 20 to 23 in address order.

    answer(n, header) for step n (0 is the hello): an answer byte, None for silence, or a list of
    (ms after the step, offset, bytes) writes. check: test each sample for the step write order.
    on_step(n, step) runs when step n is recorded.
    """

    def __init__(self, m, delay=0.5, answer=None, check=False, on_step=None, base=PAGE):
        self.m = m
        self.base = base
        self.delay = delay if callable(delay) else (lambda n: delay)
        self.answer = answer or (lambda n, h: 1)
        self.check = check
        self.on_step = on_step
        self.steps: list[Step] = []
        self.writes = []            # (ms, offset, data, key)
        self.answered = set()       # (session, seq) the Pi has written to
        self.passed = set()
        self.bad = []
        self.ticks = []             # (ms, tick) at each change
        self._last = None
        self._sample = None

    def poll(self):
        m = self.m
        now = m.now_ms
        while self.writes and self.writes[0][0] <= now:
            _, off, data, key = self.writes.pop(0)
            m.poke(self.base + off, data)
            self.answered.add(key)
        h = m.peek(self.base, 32)
        if self.check:
            self._check(h)
        if not self.ticks or self.ticks[-1][1] != h[24]:
            self.ticks.append((now, h[24]))
        if not hdr_good(h):
            return
        key = (h[8] | h[9] << 8, h[11])
        if key == self._last:
            return
        self._last = key
        n = len(self.steps)
        step = Step(h, m.peek(self.base + 32, h[12] | h[13] << 8), now)
        self.steps.append(step)
        if self.on_step:
            self.on_step(n, step)
        a = self.answer(n, h)
        if a is None:
            return
        if isinstance(a, int):
            a = [(self.delay(n), 20, bytes([h[8], h[9], h[11], a]))]
        self.writes = sorted(self.writes + [(now + ms, off, bytes(d), key) for ms, off, d in a],
                             key=lambda w: w[0])

    def _check(self, h):
        if h == self._sample:
            return
        self._sample = h
        if not hdr_good(h):
            return
        key = (h[8] | h[9] << 8, h[11])
        if key in self.answered or key in self.passed:
            return
        block = self.m.peek(self.base + 32, h[12] | h[13] << 8)
        if h[20:24] == bytes(4) and h[18] | h[19] << 8 == crc16(block):
            self.passed.add(key)
        else:
            self.bad.append((self.m.now_ms, h))

    def data(self):
        return b"".join(s.block for s in self.steps if s.step == DATA)


def run(m, pi=None, slice_ms=0.1, max_ms=30000, sp=STACK_TOP):
    """Call JSEND (no arguments) and poll the Pi every slice_ms of machine time until it returns."""
    m._enter(ORG, 0, 0, 0, 0, sp)
    deadline = m._sync() + round(max_ms * CYCLES_PER_MS)
    while True:
        budget = max(1, round(slice_ms * m.cpu_hz / 1000))
        done, _ = m._run(ORG, deadline, max_ms, budget=budget)
        if pi:
            pi.poll()
        if done:
            return m._regs()


def code(m):
    return m.nr[0x7F]


def lpc(n):
    return bytes((i * 13 + (i >> 8)) & 0xFF for i in range(n))


@pytest.fixture
def m():
    return NextMachine()        # 3.5 MHz on entry: JSEND sets 28 MHz itself


def expected(vec, s):
    """The vector's page with the run's session, sequence and tick, and the header CRC to match."""
    page = bytearray.fromhex(vec["page_hex"])
    page[8:10] = s.header[8:10]
    page[11] = s.seq
    page[24] = s.header[24]
    page[25:27] = crc16(page[8:20]).to_bytes(2, "little")
    return bytes(page)


def test_small_file_steps_match_vectors(m):
    data = lpc(2048)
    setup(m, data=data)
    pi = Pi(m)
    run(m, pi)
    st = pi.steps
    assert [s.step for s in st] == [HELLO, NAME, DATA, END] and [s.seq for s in st] == [1, 2, 3, 4]
    for s, name in ((st[0], "hello"), (st[1], "name"), (st[3], "end")):
        assert s.page == expected(VEC[name], s), name
    d = st[2]
    assert d.block == data and d.length == 2048 and d.flen == 2048
    assert d.bcrc == crc16(data) and d.hcrc == crc16(d.header[8:20])
    assert code(m) == RC["OK"]


def test_small_file_low_stack(m):
    """SP below 0xA000: the page goes in MMU5 at 0xA000, MMU3 is left alone."""
    data = lpc(2048)
    setup(m, data=data)
    m.nr[MMU5_REG] = MMU5_ENTRY
    pi = Pi(m, base=PAGE_LOW)
    run(m, pi, sp=STACK_LOW)
    st = pi.steps
    assert [s.step for s in st] == [HELLO, NAME, DATA, END] and pi.data() == data
    for s, name in ((st[0], "hello"), (st[1], "name"), (st[3], "end")):
        assert s.page == expected(VEC[name], s), name
    assert code(m) == RC["OK"] and m.nr[MMU5_REG] == MMU5_ENTRY and m.nr[MMU_REG] == MMU_ENTRY
    assert m.peek(PAGE_LOW, 32) == bytes(32)


def test_step_write_order(m):
    data = lpc(20000)
    setup(m, data=data)
    pi = Pi(m, check=True)
    run(m, pi, slice_ms=0.002)          # 56 T at 28 MHz: under the 76 T zeroing of 20-23
    assert code(m) == RC["OK"] and pi.data() == data
    assert pi.bad == [] and len(pi.passed) == 6


def test_tick_counts_up(m):
    setup(m, data=lpc(100))
    pi = Pi(m, delay=lambda n: 200 if n == 1 else 0.5)
    run(m, pi)
    t0 = pi.steps[1].ms
    seen = [t for ms, t in pi.ticks if t0 <= ms <= t0 + 200]
    assert code(m) == RC["OK"] and len(set(seen)) >= 16
    assert all((b - a) & 0xFF == 1 for a, b in zip(seen, seen[1:]))


def test_zero_answer_not_taken(m):
    setup(m, data=lpc(100))

    def answer(n, h):
        if n != 1:
            return 1
        return [(0.5, 20, bytes([h[8], h[9], h[11]])), (1.5, 23, b"\x02")]

    pi = Pi(m, answer=answer)
    run(m, pi)
    assert code(m) == RC["FAILED"] and len(pi.steps) == 2


def test_answer_ff_is_failed(m):
    setup(m, data=lpc(100))
    pi = Pi(m, answer=lambda n, h: 0xFF if n == 1 else 1)
    run(m, pi)
    assert code(m) == RC["FAILED"] and len(pi.steps) == 2


@pytest.mark.parametrize("wrong", ["session", "seq"])
def test_wrong_session_or_sequence_ignored(m, wrong):
    setup(m, data=lpc(100))

    def answer(n, h):
        if n != 1:
            return 1 if n == 0 else None
        echo = bytearray([h[8], h[9], h[11], 1])
        echo[0 if wrong == "session" else 2] ^= 1
        return [(0.5, 20, echo)]

    pi = Pi(m, answer=answer)
    run(m, pi, slice_ms=0.5)
    waited = m.now_ms - pi.steps[1].ms
    assert code(m) == RC["STEP"] and len(pi.steps) == 2 and 9500 <= waited <= 10500


def test_hello_timeout(m):
    log = setup(m, data=lpc(100))
    run(m, None, slice_ms=5)
    assert code(m) == RC["HELLO"] and 4750 <= m.now_ms <= 5250
    assert log["freed"] == [PAGE_NO] and m.peek(PAGE, 32) == bytes(32)


def test_failed_answer(m):
    setup(m, data=lpc(20000))
    pi = Pi(m, answer=lambda n, h: 2 if n == 3 else 1)
    run(m, pi)
    assert code(m) == RC["FAILED"] and [s.step for s in pi.steps] == [HELLO, NAME, DATA, DATA]


def test_read_error_abandons(m):
    log = setup(m, data=lpc(20000), read_fail=2)
    pi = Pi(m)
    run(m, pi)
    assert code(m) == RC["READ"] and [s.step for s in pi.steps] == [HELLO, NAME, DATA, ABANDON]
    ab = pi.steps[-1]
    assert ab.length == 0 and ab.flen == 0 and ab.bcrc == 0xFFFF and log["closed"] == 1


def test_missing_file_is_immediate(m):
    log = setup(m, open_err=ESX_ENOENT)
    run(m)
    assert code(m) == RC["OPEN"] and m.now_ms < 100 and log["alloc"] == 0
    assert log["opens"] == [(ord("*"), 0x01, A_NAME)]


def break_keys(m, from_step, release_ms=None):
    """BREAK keys down when the Pi records step from_step, up release_ms later (None: never)."""
    at = {}

    def key(ms):
        if "ms" not in at or ms < at["ms"]:
            return 0xFF
        return 0xFF if release_ms is not None and ms >= at["ms"] + release_ms else 0xFE

    m.keys = {KEY_CAPS: key, KEY_SPACE: key}

    def on_step(n, step):
        if n == from_step:
            at["ms"] = step.ms
    return at, on_step


def test_break(m):
    setup(m, data=lpc(30000))
    at, on_step = break_keys(m, 3, release_ms=300)
    pi = Pi(m, delay=lambda n: 50 if n == 3 else 0.5, on_step=on_step)
    run(m, pi)
    assert code(m) == RC["BREAK"] and [s.step for s in pi.steps] == [HELLO, NAME, DATA, DATA, ABANDON]
    assert at["ms"] + 300 <= m.now_ms <= at["ms"] + 310


def test_break_held(m):
    setup(m, data=lpc(30000))
    at, on_step = break_keys(m, 3)
    pi = Pi(m, delay=lambda n: 50 if n == 3 else 0.5, on_step=on_step)
    run(m, pi, slice_ms=0.5)
    assert code(m) == RC["BREAK"] and pi.steps[-1].step == ABANDON
    assert 4750 <= m.now_ms - pi.steps[-1].ms <= 5250


@pytest.mark.parametrize("keys", [{KEY_ENTER: 0xFE, KEY_SPACE: 0xF7},     # ENTER and N down
                                  {KEY_CAPS: 0xFE},                       # CAPS SHIFT alone
                                  {KEY_SPACE: 0xFE}],                     # SPACE alone
                         ids=["enter-n", "caps", "space"])
def test_other_keys_ignored(m, keys):
    data = lpc(20000)
    setup(m, data=data)
    m.keys = keys
    pi = Pi(m)
    run(m, pi)
    assert code(m) == RC["OK"] and pi.data() == data


@pytest.mark.parametrize("size", [0, BLOCK, 2 * BLOCK])
def test_exact_block_multiple(m, size):
    data = lpc(size)
    setup(m, data=data)
    pi = Pi(m)
    run(m, pi)
    steps = [s.step for s in pi.steps]
    assert code(m) == RC["OK"] and steps == [HELLO, NAME] + [DATA] * (size // BLOCK) + [END]
    assert all(s.length == BLOCK for s in pi.steps if s.step == DATA)
    assert pi.steps[-1].flen == size and pi.data() == data


def test_long_path(m):
    name = b"c:/" + b"d" * 252
    log = setup(m, a=name, data=lpc(10))
    run(m, Pi(m))
    assert code(m) == RC["OK"] and log["opens"][0][2] == name
    for kw in ({"a": name + b"e"}, {"x": None}, {"a": None}, {"x": b""}):
        mm = NextMachine()
        log = setup(mm, **kw)
        run(mm)
        assert code(mm) == RC["ARGS"] and log["opens"] == [] and log["alloc"] == 0, kw


@pytest.mark.parametrize("page", [10, 11, 14])
def test_bad_page_refused(m, page):
    log = setup(m, data=lpc(10), page=page)
    run(m, Pi(m))
    assert code(m) == RC["NOPAGE"] and log["freed"] == [page] and log["closed"] == 1


def nr_written(m):
    """Next registers written through ports 0x243B / 0x253B and NEXTREG opcodes."""
    sel, out = None, set()
    for port, value, _ in m.port_log:
        if port == PORT_NR_SELECT:
            sel = value
        elif port == PORT_NR_DATA:
            out.add(sel)
    return out | {r for r, _ in m.nr_writes}


EXITS = {
    "ok": ({}, {}, None, "OK", 1, [PAGE_NO]),
    "args": ({"x": None}, None, None, "ARGS", 0, []),
    "open": ({"open_err": ESX_ENOENT}, None, None, "OPEN", 0, []),
    "nopage": ({"page": None}, None, None, "NOPAGE", 1, []),
    "badpage": ({"page": 14}, None, None, "NOPAGE", 1, [14]),
    "hello": ({}, None, None, "HELLO", 1, [PAGE_NO]),
    "step": ({}, {"answer": lambda n, h: 1 if n == 0 else None}, None, "STEP", 1, [PAGE_NO]),
    "failed": ({}, {"answer": lambda n, h: 2 if n == 2 else 1}, None, "FAILED", 1, [PAGE_NO]),
    "read": ({"read_fail": 1}, {}, None, "READ", 1, [PAGE_NO]),
    "break": ({}, {"delay": lambda n: 50 if n == 2 else 0.5}, 2, "BREAK", 1, [PAGE_NO]),
}


@pytest.mark.parametrize("exit_", list(EXITS))
def test_state_restored(m, exit_):
    kw, pi_kw, brk, rc, closes, frees = EXITS[exit_]
    log = setup(m, data=lpc(20000), **kw)
    entry_07 = m.nr[0x07]
    if brk is not None:
        _, on_step = break_keys(m, brk, release_ms=100)
        pi_kw = dict(pi_kw, on_step=on_step)
    pi = Pi(m, **pi_kw) if pi_kw is not None else None
    r = run(m, pi, slice_ms=0.1 if pi else 5)
    assert code(m) == RC[rc]
    assert m.nr[0x07] == entry_07 and m.cpu_hz == 3_500_000 and m.nr[MMU_REG] == MMU_ENTRY
    assert log["closed"] == closes and log["freed"] == frees
    assert not r.carry and r.a == 0
    assert nr_written(m) <= {0x07, MMU_REG, 0x7F} and m.nr_writes == []
    fe = borders(m)
    assert fe and fe[-1] == BORDER_ENTRY and all(v & 0x18 == 0 for v in fe)


def borders(m):
    """Values written to the ULA port (A0 low, zxnext.vhd:2916), in order."""
    return [v for port, v, _ in m.port_log if port & 1 == 0]


@pytest.mark.parametrize("case", ["ok", "hello", "break"])
def test_border_stripes(m, case):
    """Blue and yellow while it works, never MIC or EAR, the entry border last."""
    setup(m, data=lpc(20000))
    pi = None
    if case == "ok":
        pi = Pi(m)
    elif case == "break":
        _, on_step = break_keys(m, 2, release_ms=100)
        pi = Pi(m, delay=lambda n: 50 if n == 2 else 0.5, on_step=on_step)
    run(m, pi, slice_ms=0.1 if pi else 5)
    assert code(m) == RC[{"ok": "OK", "hello": "HELLO", "break": "BREAK"}[case]]
    fe = borders(m)
    assert STRIPES <= set(fe[:-1]) and set(fe) <= STRIPES | {BORDER_ENTRY}
    assert all(v & 0x18 == 0 for v in fe)
    assert fe[-1] == BORDER_ENTRY


def test_break_border_before_release_wait(m):
    """BREAK held: the entry border is back long before the release wait ends."""
    setup(m, data=lpc(30000))
    at, on_step = break_keys(m, 3)
    pi = Pi(m, delay=lambda n: 50 if n == 3 else 0.5, on_step=on_step)
    run(m, pi, slice_ms=0.5)
    assert code(m) == RC["BREAK"]
    writes = [(v, ms) for port, v, ms in m.port_log if port & 1 == 0]
    assert len(writes) >= 2 and writes[-1][0] == BORDER_ENTRY
    assert writes[-2][0] == BORDER_ENTRY and writes[-2][1] <= writes[-1][1] - 4000


@pytest.mark.parametrize("case", ["ok", "read"])
def test_scr_ct_restored(m, case):
    """SCR_CT after JSEND equals its value before, with dots and the new line printed."""
    setup(m, data=lpc(300000), read_fail=25 if case == "read" else None)
    run(m, Pi(m), max_ms=60000)
    assert code(m) == RC["OK" if case == "ok" else "READ"]
    assert m.printed.startswith(b".") and m.printed.endswith(b"\r")
    assert m.peek(SCR_CT, 1)[0] == 1


def test_copy_stripes(m):
    """The block's CRC pass changes the border too, not only the answer waits."""
    log = setup(m, data=lpc(BLOCK))
    pi = Pi(m)
    run(m, pi, slice_ms=0.005)
    first = next(s for s in pi.steps if s.step == DATA)
    during = {v for port, v, ms in m.port_log if port & 1 == 0 and log["read_ms"][0] <= ms <= first.ms}
    assert code(m) == RC["OK"] and during == STRIPES


def test_crc_cost(m):
    log = setup(m, data=lpc(2 * BLOCK))
    pi = Pi(m)
    run(m, pi, slice_ms=0.005)
    first = next(s for s in pi.steps if s.step == DATA)
    per_byte = (first.ms - log["read_ms"][0]) * CYCLES_PER_MS / BLOCK
    print(f"T-states a byte, F_READ return to header CRC: {per_byte:.1f}")
    assert code(m) == RC["OK"] and per_byte <= 70


def test_progress_dots(m):
    data = lpc(300000)
    setup(m, data=data)
    pi = Pi(m)
    run(m, pi, max_ms=60000)
    assert code(m) == RC["OK"] and m.printed == b"..\r" and pi.data() == data
    small = NextMachine()
    setup(small, data=lpc(100))
    run(small, Pi(small))
    assert code(small) == RC["OK"] and small.printed == b""


def test_print_no_scroll_prompt(m):
    """SCR_CT is set before each RST 0x10, so the ROM never asks scroll? for JSEND's output."""
    setup(m, data=lpc(300000))
    seen = []
    rst10 = m._rst10

    def rec():
        seen.append(m.peek(SCR_CT, 1)[0])
        rst10()
    m._rst10 = rec
    run(m, Pi(m), max_ms=60000)
    assert code(m) == RC["OK"] and m.printed == b"..\r"
    assert len(seen) == 3 and all(v > 1 for v in seen), seen


def test_size():
    size = BIN.stat().st_size
    print(f"JSEND: {size} bytes")
    assert size <= 8192
