# SPDX-License-Identifier: MIT
"""A 48K ZX Spectrum on the NextMachine harness: ROM, 8K MMU pages, alt ROM, frame interrupts,
keyboard, the two Z80N opcodes usr0.bin uses, and BASIC program and variable setup.

Limits of the model:
- The alt ROM covers the 48K half (16K) only. NR 0x8C bit 7 enables it, bit 6 makes it
  write-only; writes are dropped otherwise.
- Contention, the ULA and the tape are not modelled. Port 0xFE reads the keyboard; bit 6 is `ear`.
- Z80N opcodes are found by scanning memory for ED xx before each run chunk and breaking at them.
  The scan is repeated after each MMU or alt ROM register write. Only ED 34 (ADD HL,nn) and
  ED 8A (PUSH nn) execute; any other Z80N opcode raises. Stale marks are dropped when hit.
  Limit: code written by the CPU into RAM mid-chunk is not seen until the next scan, so an ED xx
  created and executed inside one chunk of up to 50000 T runs as plain Z80 (a NOP pair).
- Tape: insert_tap / insert_tzx queue standard blocks and trap LD-BYTES (0x0556) with a breakpoint
  of its own, so other traps can share the machine. The trap follows LD-BYTES: A flag, IX address,
  DE length, carry set loads and clear verifies; it returns to the caller with carry set on
  success and EI as the ROM does, or, when the block overwrote the return LD-BYTES pushes below
  the caller's, to the loaded word with interrupts off. Each call consumes the next block; a flag
  mismatch returns carry clear at once (IX and DE unchanged), the caller does the searching.
  At the end of the tape it returns with carry clear.
- load_z80 does not apply the border. poke below 0x4000 while the unit is paged writes the
  visible image.
- RAM slots 2-7 live in cpu.memory; `pages` is refreshed from them on remap and by `flush()`.
- A RAM page is mapped in one slot at a time, so a direct swap of two slots' pages raises in either order.
- run_until resuming a frame that a stop cut short counts that partial frame as one of max_frames.
- Currah unit (`currah` given): any memory read, write or fetch at 0x0038, or port in/out at 0x0038,
  toggles it. While paged it owns 0x0000-0x3FFF whatever the MMU holds: 0x0000-0x0FFF the 2K ROM
  mirrored, 0x1000-0x1FFF reads busy in bit 0 (other bits 1) and takes allophone writes, 0x2000-0x3FFF
  reads 0xFF, 0x3000-0x3FFF writes set the intonation latch from address bit 0. Busy lasts ms_lo or
  ms_hi of durations.inc from the start of the write's frame, scaled 20 ms to one frame. Traps and
  run_until stops on 0x0000-0x3FFF fire only while the Spectrum ROM is visible.
"""
import re
from pathlib import Path
from typing import Callable

import z80

from harness import (CYCLES_PER_MS, FRAME_TICKS, NextMachine, PORT_NR_DATA, RET_TRAP, RST10, RST8,
                     RUN_CHUNK, STACK_TOP, Regs)

T_PER_FRAME = 69888
INT_HOLD = 32                   # T-states the ULA holds INT low

LD_BYTES = 0x0556
SA_LD_RET = 0x053F

UNIT_TOGGLE = 0x0038
UNIT_ROM_SIZE = 0x0800
WS_PTR = 0xFF54
DURATIONS = Path(__file__).resolve().parents[2] / "next" / "currah" / "durations.inc"

PAGE = 0x2000
ROM_SIZE = 0x4000
ROM_SLOT = 0xFF

NR_MMU = 0x50
NR_ALT = 0x8C

# system variables
VARS = 23627
PROG = 23635
E_LINE = 23641
K_CUR = 23643
CH_ADD = 23645
X_PTR = 23647
WORKSP = 23649
STKBOT = 23651
STKEND = 23653
_POINTERS = (VARS, E_LINE, K_CUR, CH_ADD, X_PTR, WORKSP, STKBOT, STKEND)

# Z80N second bytes after ED
Z80N_OPS = bytes([0x23, 0x24, 0x27, 0x28, 0x29, 0x2A, 0x2B, 0x2C, 0x30, 0x31, 0x32, 0x33, 0x34,
                  0x35, 0x36, 0x8A, 0x90, 0x91, 0x92, 0x93, 0x94, 0x95, 0x98, 0xA4, 0xA5, 0xAC,
                  0xB4, 0xB7, 0xBC])
_Z80N_RE = re.compile(b"(?=\xed[" + b"".join(b"\\x%02x" % b for b in Z80N_OPS) + b"])", re.DOTALL)

KEY_ROWS = {
    0xFE: ("CS", "Z", "X", "C", "V"),
    0xFD: ("A", "S", "D", "F", "G"),
    0xFB: ("Q", "W", "E", "R", "T"),
    0xF7: ("1", "2", "3", "4", "5"),
    0xEF: ("0", "9", "8", "7", "6"),
    0xDF: ("P", "O", "I", "U", "Y"),
    0xBF: ("ENTER", "L", "K", "J", "H"),
    0x7F: ("SPACE", "SS", "M", "N", "B"),
}
KEY_ALIASES = {"CAPS": "CS", "SYM": "SS", "RETURN": "ENTER"}

FONT_BASE = 0x3D00 - 32 * 8     # character set address in the ROM, character code 32 first


def _xor(block: bytes) -> int:
    x = 0
    for b in block:
        x ^= b
    return x


def _rle(data: bytes, size: int) -> bytes:
    """Expand .z80 ED ED n b runs; stops at size bytes, before any 00 ED ED 00 end marker."""
    out, i = bytearray(), 0
    while i < len(data) and len(out) < size:
        if data[i] == 0xED and data[i + 1:i + 2] == b"\xed":
            out += bytes([data[i + 3]]) * data[i + 2]
            i += 4
        else:
            out.append(data[i])
            i += 1
    return bytes(out)


def durations() -> list[tuple[int, int, float, float]]:
    """(lo, hi, ms_lo, ms_hi) per code from the DB lines of durations.inc."""
    out = []
    for line in DURATIONS.read_text().splitlines():
        if not line.startswith("DB "):
            continue
        frames, comment = line[3:].split(";")
        lo, hi = (int(v) for v in frames.split(","))
        f = comment.split()
        if int(f[0], 16) != len(out):
            raise ValueError(f"durations.inc out of order: {line}")
        out.append((lo, hi, float(f[2]), float(f[3])))
    if len(out) != 64:
        raise ValueError("durations.inc must have 64 entries")
    return out


class _Pages(dict):
    def __missing__(self, key):
        page = self[key] = bytearray(PAGE)
        return page


def _key_set(keys: str) -> frozenset[str]:
    out = set()
    for k in keys.upper().split("+"):
        k = KEY_ALIASES.get(k.strip(), k.strip())
        if not any(k in row for row in KEY_ROWS.values()):
            raise ValueError(f"unknown key {k!r}")
        out.add(k)
    return frozenset(out)


class ZX48(NextMachine):
    def __init__(self, rom: bytes, currah: bytes | None = None, cpu_hz=3_500_000):
        if len(rom) != ROM_SIZE:
            raise ValueError("48K ROM must be 16384 bytes")
        if currah is not None and len(currah) != UNIT_ROM_SIZE:
            raise ValueError("Currah ROM must be 2048 bytes")
        super().__init__(cpu_hz=cpu_hz)
        for addr in (RST8, RST10):          # ROM code lives at these addresses
            self.cpu.clear_breakpoint(addr)
        self.rom = bytes(rom)
        self.alt = bytearray(rom)
        self.pages = _Pages()
        self.mmu = [ROM_SLOT, ROM_SLOT, 10, 11, 4, 5, 0, 1]
        for slot, page in enumerate(self.mmu):
            self.nr[NR_MMU + slot] = page
        self.nr[NR_ALT] = 0
        self.frames = 0                     # interrupts taken
        self.frame_no = 0                   # frames run
        self.frame_hooks: list[Callable[[ZX48], None]] = []
        self.ear = 0
        self._presses: list[tuple[int, int, frozenset[str]]] = []
        self._t = 0
        self._frame_t0 = 0
        self._stop_pcs: set[int] = set()
        self._hit = False
        self._resume = False
        self._ret = False
        self._n_marks: set[int] = set()
        self._traps: dict[int, Callable[[], None]] = {}
        self._tape: list[bytes] = []
        self._tape_pos = 0
        self._chunk_ft0 = self.cpu.frame_tick
        self.unit = currah is not None
        self.unit_paged = False
        self.unit_high = 0
        self.unit_busy_until = 0.0          # T-state count at which busy clears
        self.unit_speech: list[tuple[int, int, int]] = []
        if self.unit:
            self._unit_image = (bytes(currah) * 2 + b"\xff" * (ROM_SIZE - 2 * UNIT_ROM_SIZE))
            self._unit_ms = [(e[2], e[3]) for e in durations()]
            self.cpu.set_read_callback(self._mem_read)
            self.cpu.mark_addrs(UNIT_TOGGLE, 1, z80.Z80Machine.READ_MARK)
        self.cpu.set_write_callback(self._mem_write)
        self.cpu.mark_addrs(0, ROM_SIZE, z80.Z80Machine.WRITE_MARK)
        for slot in range(8):
            self._load_slot(slot)

    # memory

    def _alt_reads(self):
        return (self.nr[NR_ALT] & 0xC0) == 0x80

    def _alt_writes(self):
        return (self.nr[NR_ALT] & 0xC0) == 0xC0

    def _slot_image(self, slot):
        if self.unit_paged and slot < 2:
            return self._unit_image[slot * PAGE:(slot + 1) * PAGE]
        page = self.mmu[slot]
        if page == ROM_SLOT:
            src = self.alt if self._alt_reads() else self.rom
            return bytes(src[slot * PAGE:(slot + 1) * PAGE])
        return bytes(self.pages[page])

    def _load_slot(self, slot):
        self.cpu.set_memory_block(slot * PAGE, self._slot_image(slot))

    def _store_slot(self, slot):
        page = self.mmu[slot]
        if page != ROM_SLOT and not (self.unit_paged and slot < 2):
            self.pages[page][:] = self.cpu.memory[slot * PAGE:(slot + 1) * PAGE]

    def flush(self):
        """Copy mapped RAM slots back into `pages`."""
        for slot in range(8):
            self._store_slot(slot)

    def _mem_write(self, addr, value):
        if self.unit_paged and addr < ROM_SIZE:
            if 0x1000 <= addr < 0x2000:
                self._unit_allophone(value)
            elif addr >= 0x3000:
                self.unit_high = addr & 1
        else:
            slot = addr // PAGE
            page = self.mmu[slot]
            if page != ROM_SLOT:
                self.pages[page][addr % PAGE] = value
                self.cpu.set_memory_block(addr, bytes([value]))
            elif self._alt_writes():
                self.alt[addr] = value
        if addr == UNIT_TOGGLE and self.unit:
            self._unit_toggle()

    def _mem_read(self, addr):
        if addr == UNIT_TOGGLE:
            value = self.cpu.memory[addr]
            self._unit_toggle()
            return value
        return 0xFF if self._now_t() < self.unit_busy_until else 0xFE

    # Currah unit

    def _now_t(self):
        """T-states run, including the part of the current chunk."""
        return self._t + (self.cpu.frame_tick - self._chunk_ft0) % FRAME_TICKS

    def _unit_toggle(self):
        if self.unit_paged:
            self.cpu.unmark_addrs(0x1000, 0x1000, z80.Z80Machine.READ_MARK)
        else:
            for slot in (0, 1):
                self._store_slot(slot)
            self.cpu.mark_addrs(0x1000, 0x1000, z80.Z80Machine.READ_MARK)
        self.unit_paged = not self.unit_paged
        for slot in (0, 1):
            self._load_slot(slot)

    def _unit_allophone(self, value):
        code = value & 0x3F
        ms = self._unit_ms[code][self.unit_high]
        self.unit_busy_until = self._frame_t0 + ms * T_PER_FRAME / 20
        if code or self.peek(WS_PTR, 1)[0] != 0x51:
            self.unit_speech.append((self.frame_no, code, self.unit_high))

    def _write(self, addr, value):
        addr &= 0xFFFF
        if addr < ROM_SIZE:
            self._mem_write(addr, value)
        else:
            self.cpu.set_memory_block(addr, bytes([value]))

    def _remap(self, slot, page):
        if page == ROM_SLOT and slot >= 2:
            raise NotImplementedError(f"ROM page 0xFF in slot {slot}: only slots 0-1 are modelled")
        if page != ROM_SLOT and any(p == page for s, p in enumerate(self.mmu) if s != slot):
            raise NotImplementedError(f"page {page} is already mapped in another slot")
        self._store_slot(slot)
        self.mmu[slot] = page
        self._load_slot(slot)

    def _port_out(self, port, value):
        super()._port_out(port, value)
        if port == UNIT_TOGGLE and self.unit:
            self._unit_toggle()
            return
        if port != PORT_NR_DATA:
            return
        reg = self.nr_select
        if NR_MMU <= reg < NR_MMU + 8:
            self._remap(reg - NR_MMU, value)
        elif reg == NR_ALT:
            for slot in (0, 1):
                if self.mmu[slot] == ROM_SLOT:
                    self._load_slot(slot)
        else:
            return
        self._mark_z80n()

    # keyboard

    def press(self, at_frame: int, keys: str, frames: int = 3):
        """Hold keys from interrupt count at_frame for `frames` interrupts."""
        self._presses.append((at_frame, at_frame + frames, _key_set(keys)))

    def _port_in(self, port):
        if port == UNIT_TOGGLE and self.unit:
            self._unit_toggle()
        if port & 1:
            return super()._port_in(port)
        down = set()
        for start, end, keys in self._presses:
            if start <= self.frames < end:
                down |= keys
        value = 0x1F
        high = port >> 8
        for i in range(8):
            if high & (1 << i):
                continue
            row = KEY_ROWS[0xFF ^ (1 << i)]
            for bit, key in enumerate(row):
                if key in down:
                    value &= ~(1 << bit)
        return value | 0xA0 | (0x40 if self.ear else 0)

    # execution

    def _mark_z80n(self):
        mem = bytes(self.cpu.memory[:0x10000])
        found = {m.start() for m in _Z80N_RE.finditer(mem)}
        found.discard(RET_TRAP)
        for addr in self._n_marks - found:
            if addr not in self._stop_pcs and addr not in self._traps:
                self.cpu.clear_breakpoint(addr)
        for addr in found - self._n_marks:
            self.cpu.set_breakpoint(addr)
        self._n_marks = found

    def _z80n(self):
        cpu = self.cpu
        pc = cpu.pc
        op = self.peek(pc + 1, 1)[0]
        if op == 0x34:                                  # ADD HL,nn: flags unchanged
            nn = int.from_bytes(self.peek(pc + 2, 2), "little")
            cpu.hl = (cpu.hl + nn) & 0xFFFF
            cpu.pc = (pc + 4) & 0xFFFF
            return 16
        if op == 0x8A:                                  # PUSH nn: operand high byte first
            hi, lo = self.peek(pc + 2, 2)
            cpu.sp = (cpu.sp - 2) & 0xFFFF
            self._write(cpu.sp, lo)
            self._write(cpu.sp + 1, hi)
            cpu.pc = (pc + 4) & 0xFFFF
            return 23
        raise NotImplementedError(f"Z80N opcode ED {op:02X} at 0x{pc:04X}")

    def _chunk(self, limit):
        """Run at most about `limit` T-states; returns the T-states used."""
        cpu = self.cpu
        self._mark_z80n()
        cpu.ticks_to_stop = max(1, min(limit, RUN_CHUNK))
        ft0 = self._chunk_ft0 = cpu.frame_tick
        events = cpu.run()
        used = (cpu.frame_tick - ft0) % FRAME_TICKS
        if events & z80.Z80Machine._BREAKPOINT_HIT:
            pc = cpu.pc
            if (self.unit_paged and pc < ROM_SIZE
                    and (pc in self._stop_pcs or pc in self._traps)):
                cpu.step_over_breakpoint()                  # Currah ROM code, not the trap
                used = (cpu.frame_tick - ft0) % FRAME_TICKS
            elif pc in self._stop_pcs:
                self._hit = True
            elif pc in self._traps:
                self._traps[pc]()
            elif pc == RET_TRAP:
                self._ret = True
            elif pc in self._n_marks:
                mem = self.peek(pc, 2)
                if mem[0] == 0xED and mem[1] in Z80N_OPS:
                    extra = self._z80n()
                    self._cycles += extra * self._mult
                    used += extra
                else:                                   # stale mark: memory changed
                    self._n_marks.discard(pc)
                    self.cpu.clear_breakpoint(pc)
            else:
                raise RuntimeError(f"unexpected breakpoint at 0x{pc:04X}")
        self._t += used
        self._chunk_ft0 = cpu.frame_tick
        return used

    def call(self, addr, a=0, bc=0, de=0, hl=0, max_ms=5000, sp=STACK_TOP) -> Regs:
        """As NextMachine.call, with Z80N opcodes handled; the frame clock is left unchanged."""
        cpu = self.cpu
        cpu.a, cpu.f = a, 0
        cpu.bc, cpu.de, cpu.hl = bc, de, hl
        cpu.sp = sp - 2
        self.poke(cpu.sp, RET_TRAP.to_bytes(2, "little"))
        cpu.pc = addr
        cpu.halted = False
        saved_t = self._t
        self._ret = False
        deadline = self._sync() + round(max_ms * CYCLES_PER_MS)
        try:
            while not self._ret:
                left = -(-(deadline - self._sync()) // self._mult)
                if left <= 0:
                    raise TimeoutError(
                        f"call 0x{addr:04X} still running after {max_ms} ms, PC 0x{cpu.pc:04X}")
                self._chunk(left)
                self.uart.advance(self._sync())
        finally:
            self._t = saved_t
        f = cpu.f
        return Regs(a=cpu.a, carry=bool(f & 0x01), zero=bool(f & 0x40),
                    bc=cpu.bc, de=cpu.de, hl=cpu.hl)

    def _raise_int(self):
        cpu = self.cpu
        waited = 0
        while True:
            if cpu.iff1 and not cpu.int_disabled:
                cpu.on_handle_active_int()
                self.frames += 1
                break
            if waited >= INT_HOLD or self._hit:
                break
            waited += self._chunk(1)

    def run_frames(self, n: int):
        self._hit = False
        for _ in range(n):
            if self._resume:
                self._resume = False
            else:
                self.frame_no += 1
                self._raise_int()
                for hook in list(self.frame_hooks):
                    hook(self)
            end = self._frame_t0 + T_PER_FRAME
            while self._t < end and not self._hit:
                self._chunk(end - self._t)
            if self._hit:
                self._resume = True         # the next run_frames finishes this frame
                self.uart.advance(self._sync())
                return
            self._frame_t0 = end
            self.uart.advance(self._sync())

    def run_until(self, pc: int, max_frames: int) -> bool:
        """Run frames until execution reaches pc; True if it did."""
        self._stop_pcs.add(pc)
        self.cpu.set_breakpoint(pc)
        try:
            for _ in range(max_frames):
                self.run_frames(1)
                if self._hit:
                    return True
            return False
        finally:
            self._stop_pcs.discard(pc)
            if pc not in self._n_marks and pc not in self._traps:
                self.cpu.clear_breakpoint(pc)

    def boot(self, max_frames=400):
        """Run from reset until the ROM has taken 100 frame interrupts."""
        self.cpu.pc = 0
        self.cpu.iff1 = self.cpu.iff2 = False
        for _ in range(max_frames):
            self.run_frames(1)
            if self.peek(23672, 1)[0] >= 100:
                return
        raise TimeoutError("ROM did not reach FRAMES >= 100")

    # tape

    def _put(self, addr, data: bytes):
        """Write into the 64K map as the CPU would: ROM slots drop the write."""
        for i, b in enumerate(data):
            self._write(addr + i, b)

    def _set_tape(self, blocks: list[bytes]):
        self._tape = blocks
        self._tape_pos = 0
        self._traps[LD_BYTES] = self._ld_bytes
        self.cpu.set_breakpoint(LD_BYTES)

    def insert_tap(self, path):
        data = Path(path).read_bytes()
        blocks, i = [], 0
        while i < len(data):
            n = int.from_bytes(data[i:i + 2], "little")
            if i + 2 + n > len(data):
                raise ValueError("TAP block runs past the end of the file")
            blocks.append(data[i + 2:i + 2 + n])
            i += 2 + n
        self._set_tape(blocks)

    def insert_tzx(self, path):
        data = Path(path).read_bytes()
        if data[:8] != b"ZXTape!\x1a":
            raise ValueError("not a TZX file")
        blocks, i = [], 10
        while i < len(data):
            kind = data[i]
            if kind == 0x10:
                n = int.from_bytes(data[i + 3:i + 5], "little")
                blocks.append(data[i + 5:i + 5 + n])
                i += 5 + n
            elif kind == 0x30:
                i += 2 + data[i + 1]
            elif kind == 0x32:
                i += 3 + int.from_bytes(data[i + 1:i + 3], "little")
            else:
                raise ValueError(f"unsupported TZX block 0x{kind:02X}")
        self._set_tape(blocks)

    def _ld_bytes(self):
        """Replace LD-BYTES: take the next block; a flag mismatch fails the call, block consumed.

        As the ROM, the return to SA/LD-RET is pushed first and popped after the load, so a block
        that overwrites it returns to the loaded word with interrupts off. The slot is read back
        only when it lies in RAM.
        """
        cpu = self.cpu
        slot = (cpu.sp - 2) & 0xFFFF
        self._put(slot, SA_LD_RET.to_bytes(2, "little"))
        flag, ix, de, load = cpu.a, cpu.ix, cpu.de, bool(cpu.f & 1)
        ok = False
        while self._tape_pos < len(self._tape):
            block = self._tape[self._tape_pos]
            self._tape_pos += 1
            if not block or block[0] != flag:
                break
            payload = block[1:-1]
            ok = len(payload) == de and not _xor(block)
            if ok:
                if load:
                    for i, b in enumerate(payload):
                        self._write(ix + i, b)
                else:
                    ok = all(self.peek((ix + i) & 0xFFFF, 1)[0] == b for i, b in enumerate(payload))
            break
        if ok:
            cpu.ix, cpu.de = (ix + de) & 0xFFFF, 0
        cpu.f = (cpu.f | 1) if ok else (cpu.f & ~1)
        in_ram = ROM_SIZE <= slot < 0xFFFF
        ret = int.from_bytes(self.peek(slot, 2), "little") if in_ram else SA_LD_RET
        if ret != SA_LD_RET:
            cpu.pc = ret
            cpu.sp = (slot + 2) & 0xFFFF
            cpu.iff1 = cpu.iff2 = False
            return
        cpu.pc = int.from_bytes(self.peek(cpu.sp, 2), "little")
        cpu.sp = (cpu.sp + 2) & 0xFFFF
        cpu.iff1 = cpu.iff2 = True

    # snapshot

    def _set_im(self, mode):
        """Execute IM mode from scratch RAM: the machine has no setter."""
        cpu = self.cpu
        pc, save = cpu.pc, self.peek(0x8000, 2)
        self.poke(0x8000, bytes([0xED, (0x46, 0x56, 0x5E)[mode]]))
        cpu.pc = 0x8000
        cpu.halted = False
        cpu.ticks_to_stop = 1
        cpu.run()
        self.poke(0x8000, save)
        cpu.pc = pc

    def load_z80(self, path):
        """Load a 48K .z80 snapshot, version 1, 2 or 3."""
        d = Path(path).read_bytes()
        cpu = self.cpu
        w = lambda o: int.from_bytes(d[o:o + 2], "little")
        flags = d[12] if d[12] != 255 else 1
        pc = w(6)
        if pc:
            pos = 30
            image = _rle(d[pos:], 0xC000) if flags & 0x20 else d[pos:pos + 0xC000]
            blocks = {0x4000: image}
        else:
            hlen = w(30)
            pc, hw = w(32), d[34]
            if hlen == 23:
                ok = hw in (0, 1)
            elif hlen in (54, 55):
                ok = hw in (0, 1, 3)
            else:
                raise ValueError(f"unknown .z80 header length {hlen}")
            if not ok:
                raise ValueError("not a 48K snapshot")
            pos, blocks = 32 + hlen, {}
            while pos < len(d):
                n, page = w(pos), d[pos + 2]
                if page not in (4, 5, 8):
                    raise ValueError(f"unexpected .z80 page {page}")
                raw = d[pos + 3:pos + 3 + (0x4000 if n == 0xFFFF else n)]
                blocks[{8: 0x4000, 4: 0x8000, 5: 0xC000}[page]] = (
                    raw if n == 0xFFFF else _rle(raw, 0x4000))
                pos += 3 + (0x4000 if n == 0xFFFF else n)
        for addr, image in blocks.items():
            self.poke(addr, image)
        self._set_im(d[29] & 3)
        cpu.a, cpu.f = d[0], d[1]
        cpu.bc, cpu.hl = w(2), w(4)
        cpu.sp, cpu.i = w(8), d[10]
        cpu.r = (d[11] & 0x7F) | ((flags & 1) << 7)
        cpu.de = w(13)
        cpu.alt_bc, cpu.alt_de, cpu.alt_hl = w(15), w(17), w(19)
        cpu.alt_a, cpu.alt_f = d[21], d[22]
        cpu.iy, cpu.ix = w(23), w(25)
        cpu.iff1, cpu.iff2 = bool(d[27]), bool(d[28])
        cpu.halted = False
        cpu.pc = pc

    # screen

    def screen_row(self, row: int) -> str:
        """Text of a character row, read back through the ROM's character set."""
        glyphs = {self.rom[FONT_BASE + c * 8:FONT_BASE + c * 8 + 8]: c for c in range(32, 128)}
        out = []
        for col in range(32):
            cell = bytes(self.peek(0x4000 + ((row & 0x18) << 8) + ((row & 7) << 5) + col
                                   + (k << 8), 1)[0] for k in range(8))
            code = glyphs.get(cell, 63)
            out.append("©" if code == 0x7F else chr(code))
        return "".join(out)

    # BASIC

    def _w16(self, addr):
        return int.from_bytes(self.peek(addr, 2), "little")

    def _set16(self, addr, value):
        self.poke(addr, (value & 0xFFFF).to_bytes(2, "little"))

    def _splice(self, start, old_len, new: bytes, keep=()):
        """Replace old_len bytes at start, shifting up to STKEND and fixing the pointers."""
        end = start + old_len
        stkend = self._w16(STKEND)
        tail = self.peek(end, stkend - end)
        delta = len(new) - old_len
        if stkend + delta + 80 >= self.cpu.sp:
            raise MemoryError("no room for BASIC area")
        old = {p: self._w16(p) for p in _POINTERS}
        self.poke(start, new + tail)
        for p, v in old.items():
            if v >= end and p not in keep:
                self._set16(p, v + delta)

    def set_program(self, prog: bytes):
        """Place a program at PROG and move VARS and the editing area as the ROM would."""
        start = self._w16(PROG)
        self._splice(start, self._w16(VARS) - start, prog)
        self._set16(23637, start)                       # NXTLIN

    def _var_area(self):
        start = self._w16(VARS)
        return start, self._w16(E_LINE) - 1

    @staticmethod
    def _var_name(name):
        name = name.lower()
        if name.endswith("$"):
            if len(name) != 2 or not name[0].isalpha():
                raise ValueError("string variable names are one letter")
            return name[0], True
        if not name[0].isalpha() or not name.isalnum():
            raise ValueError(f"bad variable name {name!r}")
        return name, False

    def _scan_vars(self):
        """Yield (start, end, name) for each variable in the area."""
        addr, end = self._var_area()
        while addr < end:
            tag = self.peek(addr, 1)[0]
            kind = tag >> 5
            letter = chr(0x60 + (tag & 0x1F))
            if kind == 0b010:                               # string
                size = 3 + self._w16(addr + 1)
                name = letter + "$"
            elif kind == 0b011:                             # single-letter number
                size, name = 6, letter
            elif kind == 0b101:                             # long-name number
                j = addr + 1
                name = letter
                while True:
                    c = self.peek(j, 1)[0]
                    name += chr(c & 0x7F)
                    j += 1
                    if c & 0x80:
                        break
                size = j - addr + 5
            elif kind == 0b100:                             # numeric array
                size, name = 3 + self._w16(addr + 1), letter + "()"
            elif kind == 0b111:                             # FOR variable
                size, name = 19, letter
            else:                                           # character array
                size, name = 3 + self._w16(addr + 1), letter + "$()"
            yield addr, addr + size, name
            addr += size

    def set_var(self, name: str, value):
        key, is_str = self._var_name(name)
        if is_str:
            data = value.encode("latin-1")
            rec = bytes([0x40 | (ord(key) & 0x1F)]) + len(data).to_bytes(2, "little") + data
            find = key + "$"
        else:
            if not isinstance(value, int) or not -65535 <= value <= 65535:
                raise ValueError("numeric values are integers within 65535")
            low = value & 0xFFFF
            num = bytes([0, 0 if value >= 0 else 0xFF, low & 0xFF, low >> 8, 0])
            if len(key) == 1:
                rec = bytes([0x60 | (ord(key) & 0x1F)]) + num
            else:
                tail = key[1:].encode()
                tail = tail[:-1] + bytes([tail[-1] | 0x80])
                rec = bytes([0xA0 | (ord(key[0]) & 0x1F)]) + tail + num
            find = key
        for start, end, vname in self._scan_vars():
            if vname == find:
                self._splice(start, end - start, rec, keep=(VARS,))
                return
        _, area_end = self._var_area()
        self._splice(area_end, 0, rec, keep=(VARS,))

    def get_var(self, name: str):
        key, is_str = self._var_name(name)
        find = key + "$" if is_str else key
        for start, end, vname in self._scan_vars():
            if vname != find:
                continue
            data = self.peek(start, end - start)
            if is_str:
                return data[3:].decode("latin-1")
            num = data[-5:]
            if num[0] != 0:
                raise NotImplementedError("floating-point variable value")
            v = num[2] | (num[3] << 8)
            return v - 65536 if num[1] else v
        return None
