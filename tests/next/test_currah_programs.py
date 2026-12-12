# SPDX-License-Identifier: MIT
"""Reference programs: the stand-in (build\\currah\\stub.bin in the patched image, body.bin) against
the Currah unit, both run in the ZX48 harness on the same input."""

import pytest
import z80

import localenv
from currah_standin import (ALT_READ, INC, NR_ALT, NR_SELECT, ROOT, STUB_BIN, currah_rom, load_body,
                            nextreg, standin_zx48)
from harness import FRAME_TICKS
from libhelp import P, peer, rep
from zx48 import ZX48, durations

ROM_PATH = localenv.zx48_rom()
CURRAH_PATH = localenv.currah_rom()
USR0_PATH = localenv.usr0_bin()
PROGRAMS = localenv.programs()
DEMO = PROGRAMS / "Currah MicroSpeech Demonstration - Side A.tzx"
AWP = PROGRAMS / "AUFWEPET.TAP"
POGO = PROGRAMS / "POGO.TAP"
JETMAN = PROGRAMS / "JETMAN.TAP"
WRITER_BIN = ROOT / "build" / "currah" / "writer.bin"

pytestmark = pytest.mark.skipif(not (ROM_PATH.exists() and CURRAH_PATH.exists()),
                                reason="48K ROM or Currah ROM not found: set NEXTZXOS_DIR or ZX48_ROM, and CURRAH_ROM")

PHONEME = P["JP_CMD_PHONEME"]
STOP = P["JP_CMD_STOP"]
CURRAH = P["JP_CMD_CURRAH"]
STATUS = P["JP_CMD_STATUS"]
OK = P["JP_ST_OK"]

BODY_PAGE = 40
BODY_ARMED = INC["BODY_ARMED"]

LAST_K = 23560
ERR_SP = 23613
RAMTOP = 23730
NEW_RAMTOP = INC["NEW_RAMTOP"]
MAIN_1 = 0x12A9

WS_HEAD = INC["WS_HEAD"]
WS_PTR = INC["WS_PTR"]
WS_FLAGS = INC["WS_FLAGS"]
WS_SEED = bytes([0, 0, 0, 0x51, 0xFF, 0, 0x02])          # 0xFF51-0xFF57 as the handover leaves them
POGO_WAIT = 0xE1E8              # Pogo's buffer write; RET poked here if the buffer never drains
RET = 0xC9

WR_ORG = INC["WR_ORG"]
WR_PAGE = INC["WR_PAGE"]
WR_IMAGE = INC["WR_IMAGE"]
USR0_BASE = 61440
ALT_STOCK = 0xA0                # NR 0x8C in NextZXOS 48K mode: stock 48.rom in the alt ROM
SEL_BASIC = 36                  # OUT 9275,36 before the USR

# A gap longer than any allophone's duration ends a phrase
GAP = max(max(lo, hi) for lo, hi, _, _ in durations()) + 1

# LOAD "": interrupt counts after boot, keys
LOAD_KEYS = ((3, "J"), (15, "SS+P"), (27, "SS+P"), (39, "ENTER"))
# Covers the phrase Pogo speaks after the load. Its menu phrase is gated by a random draw seeded
# from FRAMES, so when it comes depends on the interrupt handler's CPU time.
POGO_FRAMES = 200
POGO_SPEECH = bytes([0x2E, 0x47, 0x2D, 0x08, 0x17, 0x10])

# Key schedules: interrupt counts after the last tape block, keys.
# Demo: delay 1 minute, no music.
DEMO_KEYS = ((60, "1"), (75, "ENTER"), (100, "N"), (115, "ENTER"))
DEMO_PHRASES = 9                    # the eighth is a text of 291 characters
DEMO_FRAMES = 13000
# Phrase index 6 is dense in allophones of 181.41 ms, which the duration table rounds up to 10
# interrupts and the unit model paces in ms: drain drift from the phrase start per allophone k.
DEMO_DRIFT = {6: [0, 0, 0, 0, 1, 2, 2, 2, 3, 3, 4, 4, 4, 5, 5, 5, 6, 6, 6, 6, 7, 7, 7, 7, 7, 8, 8, 8,
                  8, 8, 8, 8, 8, 8, 8, 8, 9, 10, 10, 10, 10, 10, 10, 11, 11, 12, 12, 13, 13, 13, 13,
                  13, 13, 13, 13, 14, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15, 16, 16,
                  16, 17, 17, 17, 18, 18, 18, 19, 19, 19, 19, 19, 19, 19, 19, 19]}
# Auf Wiedersehen Pet: any key but J for the keyboard.
AWP_KEYS = ((600, "K"),)
AWP_PHRASES = 2
AWP_FRAMES = 1500
# Drift above 1 + k // 4 here comes from the duration table's lo for 0x1C and 0x06 exceeding the
# unit model's ms pacing: phrase index, drain drift from the phrase start per allophone k.
AWP_DRIFT = {1: [1, 2, 2, 2, 3, 3, 4, 4, 4, 4, 4]}
# Pogo: the load phrase and two menu phrases.
POGO_PHRASES = 3
POGO_RUN_FRAMES = 6000
# Lunar Jetman: interrupt counts after the menu's first key read, keys. 4 selects Kempston and 5
# cursor, each spoken; 6 would start the game, whose speech depends on play.
JETMAN_KEY_READ = 0x803E        # IN A,(0xFE) on row 1-5 in the menu loop
JETMAN_KEYS = ((0, "4"), (300, "5"))
JETMAN_PHRASES = 2
JETMAN_FRAMES = 1000


def need(*paths):
    for p in paths:
        if not p.exists():
            var = "PROGRAMS" if p.parent == PROGRAMS else "NEXTZXOS_DIR or USR0_BIN"
            pytest.skip(f"{p} not found: set {var}")


def w16(m, addr):
    return int.from_bytes(m.peek(addr, 2), "little")


def buffer(m):
    """Bytes queued, head first."""
    ptr = w16(m, WS_PTR)
    n = WS_HEAD - ptr if ptr < WS_HEAD else 0
    return bytes(reversed(m.peek(ptr + 1, n)))


# Run 1: the Currah unit

def unit_machine(rom: bytes) -> ZX48:
    """Stock ROM with the Currah unit, booted; the unit's init has lowered RAMTOP."""
    m = ZX48(rom, CURRAH_PATH.read_bytes())
    m.boot()
    return m


class UnitQueue:
    """The bytes the unit queues for each s$ text and key code, read at its stores of the write
    pointer (low byte, then high byte). A store with no allophone written since the last one and
    bytes queued is an s$ parse (the bytes beyond the count at the last store) or, when the last
    byte has bit 7 set, a key echo (the whole buffer)."""

    def __init__(self, m: ZX48):
        self.m = m
        self.texts: dict[str, bytes] = {}
        self.keys: dict[int, bytes] = {}
        self._count = 0
        self._spoken = 0
        orig = m._mem_write

        def write(addr, value):
            orig(addr, value)
            if addr == WS_PTR + 1:
                self._stored()

        m.cpu.set_write_callback(write)
        m.cpu.mark_addrs(WS_PTR, 2, z80.Z80Machine.WRITE_MARK)

    def _stored(self):
        m = self.m
        data = buffer(m)
        if m.unit_paged and data and len(m.unit_speech) == self._spoken:
            if data[-1] & 0x80:
                self._add(self.keys, m.peek(LAST_K, 1)[0], data)
            else:
                self._add(self.texts, m.get_var("s$"), data[self._count:])
        self._count = len(data)
        self._spoken = len(m.unit_speech)

    @staticmethod
    def _add(table, key, data):
        assert table.setdefault(key, data) == data, (key, table[key], data)


def unit_spoken(m):
    """(frame, byte) for each allophone written to the chip."""
    return [(f, code | high << 6) for f, code, high in m.unit_speech]


# Run 2: the stand-in

def trap(m, addr, fn):
    """Call fn at addr while the body's page is in slot 0, then run on."""
    def hit():
        if m.mmu[0] == BODY_PAGE:
            fn()
        ft = m.cpu.frame_tick
        m.cpu.step_over_breakpoint()
        m._t += (m.cpu.frame_tick - ft) % FRAME_TICKS             # the frame clock counts the step
    m._traps[addr] = hit
    m.cpu.set_breakpoint(addr)


class StandinLog:
    """Run 2: the body's sends (cmd, payload) and drain steps (frame, byte), in execution order,
    and a link answering PHONEME and STOP with OK and CURRAH from run 1's tables."""

    def __init__(self, m: ZX48, texts=None, keys=None):
        self.m = m
        self.events = []
        self.jobs = []
        self.unknown = []
        texts, keys = texts or {}, keys or {}
        s = m.sym

        def send():
            cpu = m.cpu
            if cpu.a in (PHONEME, STOP):
                self.events.append(("send", cpu.a, m.peek(cpu.hl, cpu.bc)))

        def drain():
            self.events.append(("drain", m.frame_no, m.cpu.c & 0x7F))

        trap(m, s["cb_send"], send)
        trap(m, s["cb_bd_set"], drain)

        self.missed = set()                 # frames that took no interrupt
        taken = [m.frames]

        def hook(mm):
            if mm.frames == taken[0]:
                self.missed.add(mm.frame_no)
            taken[0] = mm.frames

        m.frame_hooks.append(hook)

        def answer(req):
            if req.cmd == STATUS:               # sent after 3000 interrupts without a request
                return rep(STATUS, req.seq, OK, bytes(5))
            if req.cmd != CURRAH:
                self.jobs.append((req.cmd, req.payload))
                return rep(req.cmd, req.seq, OK)
            arg = req.payload[1:]
            if req.payload[0] == P["JP_CURRAH_KEY"]:
                data = keys.get(arg[0])
            else:
                data = texts.get(arg.decode("latin-1"))
            if data is None:
                self.unknown.append(req.payload)
                return rep(CURRAH, req.seq, OK, bytes([P["JP_CURRAH_LONG"]]))
            return rep(CURRAH, req.seq, OK, bytes([P["JP_CURRAH_OK"]]) + data)

        peer(m, answer)

    def spoken(self):
        return [(f, b) for kind, f, b in self.events if kind == "drain"]

    def sends(self):
        return [(cmd, payload) for kind, cmd, payload in self.events if kind == "send"]


def standin_machine(rom: bytes) -> ZX48:
    """Patched image in the alt ROM, body in page 40 run by the stub's interrupt entry; booted, then
    armed by hand with the workspace seeded as the handover does."""
    m = standin_zx48(rom, BODY_PAGE, body=True)
    m.boot()
    m.pages[BODY_PAGE][BODY_ARMED] = 1
    m.poke(RAMTOP, NEW_RAMTOP.to_bytes(2, "little"))
    m.poke(NEW_RAMTOP, b"\x3e")
    m.poke(WS_HEAD, WS_SEED)
    m.poke(ERR_SP, (NEW_RAMTOP - 3).to_bytes(2, "little"))     # SP, ERR_SP, MAIN-1 as the unit's init
    m.cpu.sp = NEW_RAMTOP - 1
    m.cpu.pc = MAIN_1
    m.cpu.halted = False
    return m


def launch_machine(rom: bytes) -> ZX48:
    """The real launch: stock 48.rom in the alt ROM (NR 0x8C = 0xA0) and body.bin in its page as
    the CURRAH dot leaves them, booted; then USR 44544 with the writer, the patched image and the page
    at WR_ORG and the real usr0.bin at 61440, which hand over into LOAD ""."""
    m = ZX48(rom)
    nextreg(m, NR_ALT, ALT_STOCK)
    nextreg(m, 0xA0, 0x30)      # the CURRAH dot's speech_start routed the Pi UART
    load_body(m, BODY_PAGE)
    m.boot()
    image = currah_rom.patch(rom, STUB_BIN.read_bytes())
    m.poke(WR_ORG, WRITER_BIN.read_bytes().ljust(WR_IMAGE - WR_ORG, b"\x00") + image)
    m.poke(WR_PAGE, bytes([BODY_PAGE]))
    m.poke(USR0_BASE, USR0_PATH.read_bytes())
    m.poke(USR0_BASE, b"\x00")                                 # POKE 61440,b: LOAD ""
    m._port_out(NR_SELECT, SEL_BASIC)
    m.cpu.sp = WR_ORG                                           # CLEAR 44543
    m.cpu.pc = WR_ORG
    m.cpu.halted = False
    return m


# Both runs

def insert(m, path):
    if path.suffix.lower() == ".tzx":
        m.insert_tzx(path)
    else:
        m.insert_tap(path)


def type_load(m):
    """LOAD "" typed with LOAD_KEYS."""
    f = m.frames
    for at, keys in LOAD_KEYS:
        m.press(f + at, keys)


def press_after(m, keys):
    f = m.frames
    for at, k in keys:
        m.press(f + at, k)


def run_to_tape_end(m, max_frames=2000):
    """Run until the last tape block has been taken."""
    for _ in range(max_frames):
        if m._tape_pos == len(m._tape):
            return
        m.run_frames(1)
    raise TimeoutError("tape not loaded")


def phrases(spoken):
    """Split (frame, byte) into phrases at gaps longer than GAP."""
    out = []
    for f, b in spoken:
        if not out or f - out[-1][-1][0] > GAP:
            out.append([])
        out[-1].append((f, b))
    return out


def run_spoken(m, spoken, done, max_frames, each=None):
    """Run until done(spoken()) holds with the buffer empty GAP frames after the last allophone,
    or max_frames run."""
    for _ in range(max_frames):
        m.run_frames(1)
        if each:
            each(m)
        s = spoken()
        if s and done(s) and not buffer(m) and m.frame_no - s[-1][0] > GAP:
            return


def check_link(log: StandinLog):
    """The link carried every send, and every byte the drain takes is the next one sent since the
    last STOP, with nothing sent left over."""
    assert log.jobs == log.sends()
    assert log.unknown == []
    pending = []
    for kind, a, b in log.events:
        if kind == "send":
            if a == STOP:
                pending.clear()
            else:
                pending.extend(b)
        else:
            assert pending and pending.pop(0) == b, (a, b, pending[:8])
    assert pending == []


def speech_timing(unit, log: StandinLog):
    """Per unit phrase: (phrase, intervals compared, skipped, [(k, drift, bound)] cumulative, and
    [(k, du, ds)] intervals beyond one frame). An interval spanning a frame without an interrupt is
    skipped, as the drain counts interrupts and the unit's busy line real time; the cumulative
    anchor then moves to its end. Drift is from the anchor, bound 1 + k // 4."""
    standin = log.spoken()
    out, i = [], 0
    for n, p in enumerate(phrases(unit)):
        compared, skipped, cumulative, steps = 0, 0, [], []
        a = 0
        for k in range(1, len(p)):
            (u0, _), (u1, _) = unit[i + k - 1], unit[i + k]
            (s0, _), (s1, _) = standin[i + k - 1], standin[i + k]
            if not log.missed.isdisjoint(range(s0 + 1, s1 + 1)):
                skipped += 1
                a = k
                continue
            compared += 1
            if abs((s1 - s0) - (u1 - u0)) > 1:
                steps.append((k, u1 - u0, s1 - s0))
            drift = (s1 - standin[i + a][0]) - (u1 - unit[i + a][0])
            cumulative.append((k - a, drift, 1 + (k - a) // 4))
        out.append((n, compared, skipped, cumulative, steps))
        i += len(p)
    return out


def check_speech(unit, log: StandinLog, drift=None):
    """The allophones the unit wrote to the chip are those the drain took, in order and in the
    same phrases. Within each phrase each interval is within one frame of the unit's, and the
    time from the phrase start (or the last skipped interval) within 1 + k // 4 frames after k
    allophones, or exactly the drift profile recorded in `drift` for that phrase; phrase starts
    are not compared. At least 90% of the in-phrase intervals, and one in each phrase of two or
    more allophones, are compared."""
    drift = drift or {}
    standin = log.spoken()
    assert bytes(b for _, b in standin) == bytes(b for _, b in unit)
    assert [len(p) for p in phrases(standin)] == [len(p) for p in phrases(unit)]
    timing = speech_timing(unit, log)
    total = sum(c + s for _, c, s, _, _ in timing)
    assert sum(c for _, c, _, _, _ in timing) >= 0.9 * total, timing
    for n, compared, skipped, cumulative, steps in timing:
        assert compared or not skipped, (n, skipped)
        assert steps == [], (n, steps)
        if n in drift:
            assert [d for _, d, _ in cumulative] == drift[n], (n, cumulative)
        else:
            worst = [(k, d, b) for k, d, b in cumulative if abs(d) > b]
            assert worst == [], (n, worst)


def unit_run(m, n, max_frames):
    """Run 1 until n phrases are spoken; returns the allophones."""
    run_spoken(m, lambda: unit_spoken(m), lambda s: len(phrases(s)) >= n, max_frames)
    speech = unit_spoken(m)
    assert len(phrases(speech)) == n
    return speech


def standin_run(m, log, speech, max_frames, each=None, drift=None):
    """Run 2 until the drain has taken as many allophones as the unit spoke."""
    run_spoken(m, log.spoken, lambda s: len(s) >= len(speech), max_frames, each)
    check_link(log)
    check_speech(speech, log, drift)


def wait_key_read(m, pc, max_frames=200):
    """With pc set, run until the program's key read at pc before the keys start."""
    if pc is not None:
        assert m.run_until(pc, max_frames), f"key read at 0x{pc:04X} not reached"


def unit_tape(rom, path, keys, n, max_frames, key_read=None):
    """Run 1 from boot: LOAD "" typed, keys after the last block (or the key read), n phrases."""
    m = unit_machine(rom)
    queue = UnitQueue(m)
    insert(m, path)
    type_load(m)
    run_to_tape_end(m)
    wait_key_read(m, key_read)
    press_after(m, keys)
    return unit_run(m, n, max_frames), queue


def standin_tape(rom, path, speech, queue, keys, max_frames, each=None, drift=None, key_read=None):
    """Run 2 the real way: the launch, then keys after the last block (or the key read)."""
    m = launch_machine(rom)
    log = StandinLog(m, queue.texts, queue.keys)
    insert(m, path)
    run_to_tape_end(m)
    assert m.pages[BODY_PAGE][BODY_ARMED] == 1
    assert m.nr[NR_ALT] == ALT_READ
    wait_key_read(m, key_read)
    press_after(m, keys)
    standin_run(m, log, speech, max_frames, each, drift)


def test_demo_matches_unit():
    need(DEMO, USR0_PATH)
    rom = ROM_PATH.read_bytes()
    speech, queue = unit_tape(rom, DEMO, DEMO_KEYS, DEMO_PHRASES, DEMO_FRAMES)
    standin_tape(rom, DEMO, speech, queue, DEMO_KEYS, DEMO_FRAMES, drift=DEMO_DRIFT)


def test_awp_matches_unit():
    need(AWP, USR0_PATH)
    rom = ROM_PATH.read_bytes()
    speech, queue = unit_tape(rom, AWP, AWP_KEYS, AWP_PHRASES, AWP_FRAMES)
    standin_tape(rom, AWP, speech, queue, AWP_KEYS, AWP_FRAMES, drift=AWP_DRIFT)


def test_pogo_matches_unit():
    need(POGO, USR0_PATH)
    rom = ROM_PATH.read_bytes()
    speech, queue = unit_tape(rom, POGO, (), POGO_PHRASES, POGO_RUN_FRAMES)
    assert bytes(b for _, b in phrases(speech)[0]) == POGO_SPEECH
    ret_poked = []
    standin_tape(rom, POGO, speech, queue, (), POGO_RUN_FRAMES,
                 each=lambda mm: ret_poked.append(mm.peek(POGO_WAIT, 1)[0] == RET))
    assert not any(ret_poked)


def test_lunar_jetman_matches_unit():
    need(JETMAN, USR0_PATH)
    rom = ROM_PATH.read_bytes()
    speech, queue = unit_tape(rom, JETMAN, JETMAN_KEYS, JETMAN_PHRASES, JETMAN_FRAMES,
                              key_read=JETMAN_KEY_READ)
    standin_tape(rom, JETMAN, speech, queue, JETMAN_KEYS, JETMAN_FRAMES, key_read=JETMAN_KEY_READ)


FLAG_VALUES = (0x7D, 0xFF, 0x3E, 0x80)    # 0x7D: Twin Kingdom Valley's unit check


def flags_after(m, v):
    """The flags byte after one interrupt, from v written at the command line."""
    m.run_frames(50)
    m.poke(WS_FLAGS, bytes([v]))
    m.run_frames(1)
    return m.peek(WS_FLAGS, 1)[0]


TKV = PROGRAMS / "Twin Kingdom Valley.tap"
TKV_SPEECH = 0xF028             # 0xFF when its check found the unit
TKV_FRAMES = 300


def test_tkv_finds_unit():
    """Twin Kingdom Valley writes the flags, waits an interrupt and turns speech on only if
    they changed. N answers its instructions prompt, read with interrupts off, so the press
    starts at the current interrupt count."""
    need(TKV, USR0_PATH)
    m = launch_machine(ROM_PATH.read_bytes())
    log = StandinLog(m)
    insert(m, TKV)
    run_to_tape_end(m)
    m.press(m.frames, "N")
    m.run_frames(TKV_FRAMES)
    assert m.peek(TKV_SPEECH, 1)[0] == 0xFF
    assert any(cmd == PHONEME for cmd, _ in log.jobs)


def test_flags_match_unit():
    rom = ROM_PATH.read_bytes()
    for v in FLAG_VALUES:
        unit = flags_after(unit_machine(rom), v)
        m = standin_machine(rom)
        StandinLog(m)
        assert flags_after(m, v) == unit, (hex(v), hex(unit))


# Task 8: Pogo's buffer path, run 2 armed by hand

def run_pogo(m):
    """Run POGO_FRAMES frames. Returns (interrupt counts at which WS_PTR returned to WS_HEAD,
    whether (POGO_WAIT) became RET)."""
    returns, ret_poked = [], False
    prev = None
    for _ in range(POGO_FRAMES):
        m.run_frames(1)
        ptr = w16(m, WS_PTR)
        if ptr == WS_HEAD and prev not in (None, WS_HEAD):
            returns.append(m.frames)
        prev = ptr
        ret_poked |= m.peek(POGO_WAIT, 1)[0] == RET
    return returns, ret_poked


def test_pogo_buffer_matches_unit():
    need(POGO)
    rom = ROM_PATH.read_bytes()

    unit = unit_machine(rom)
    insert(unit, POGO)
    type_load(unit)
    unit_returns, _ = run_pogo(unit)
    speech = bytes(b for _, b in unit_spoken(unit))
    assert speech == POGO_SPEECH
    assert unit_returns

    m = standin_machine(rom)
    log = StandinLog(m)
    insert(m, POGO)
    type_load(m)
    returns, ret_poked = run_pogo(m)

    sent = b"".join(payload for cmd, payload in log.jobs if cmd == PHONEME)
    assert bytes(b & 0x7F for b in sent) == speech
    assert not ret_poked
    assert len(returns) == len(unit_returns), (returns, unit_returns)
    assert all(abs(a - b) <= 1 for a, b in zip(returns, unit_returns)), (returns, unit_returns)
