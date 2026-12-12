# SPDX-License-Identifier: MIT
"""Runs Z80 code on the PC against a model of the Next's UART and NEXTREG ports.

Hardware references: core ports.txt (UART section, 0x243B / 0x253B) and
serial/uart.vhd, serial/uart_tx.vhd, serial/fifop.vhd. Time is kept in Fsys
cycles (28 MHz); one CPU T-state is 28 MHz / cpu_hz cycles.

Limits of the model:
- The Pi UART reaches the test only while NR 0xA0 has bits 5 and 4 set
  (zxnext.vhd:2667); the ESP UART is not gated. A byte in flight when frame
  bit 7 clears is delivered clean (the RTL can deliver garbage, uart_rx.vhd:286-291);
  the library drops all Rx for 400 ms after its only UART reset, so the
  difference cannot reach it.
- The system clock is fixed at 28 MHz (FSYS); the UART prescaler counts these
  cycles whatever the CPU speed.
- RTR (the Next's ready-to-receive output) is not modelled; only CTS, set by
  the test, gates the transmitter.
- Z80N opcodes are not detected: they execute as whatever the plain Z80 core
  makes of them. The one exception is NEXTREG (ED 91 reg val, ED 92 reg, and the
  read ED C7 reg into A) at an address given to trap_nextreg; load traps the
  forms that write NR 0xA2 and every NEXTREG A,n and NEXTREG 0xA0,A.
"""
import re
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import z80

FSYS = 28_000_000
CYCLES_PER_MS = FSYS // 1000

PORT_UART_TX = 0x133B
PORT_UART_RX = 0x143B
PORT_UART_SEL = 0x153B
PORT_UART_FRAME = 0x163B
PORT_NR_SELECT = 0x243B
PORT_NR_DATA = 0x253B

TX_DEPTH = 64
RX_DEPTH = 512
RX_NEAR_FULL = 384          # fifop.vhd:141, 3/4 of 512
PRESCALER_RESET = 243       # uart.vhd:319-320, 115200 at 28 MHz
FRAME_RESET = 0x18          # uart.vhd:298-299

SPEEDS = {3_500_000: 0, 7_000_000: 1, 14_000_000: 2, 28_000_000: 3}

STACK_TOP = 0xFF00
RET_TRAP = 0xFFF0
RST8 = 0x0008
RST10 = 0x0010              # dot command print: character in A
FRAME_TICKS = 100_000       # z80 package: frame_tick wraps here
RUN_CHUNK = 50_000          # ticks per run(), keeps frame_tick deltas unambiguous


def _frame_bits(frame):
    """Bits on the wire per byte: start, data, parity, stop (uart_tx.vhd:152, 202-226)."""
    return 1 + 5 + ((frame >> 3) & 3) + ((frame >> 2) & 1) + 1 + (frame & 1)


class UartChannel:
    """One UART: Tx FIFO feeding a transmitter, Rx FIFO with a one-byte holding register."""

    def __init__(self, name):
        self.name = name
        self.frame = FRAME_RESET
        self.prescaler = PRESCALER_RESET
        self.cts = True
        self.sent: list[tuple[int, float]] = []
        self.on_byte: Callable[[int, float], None] | None = None
        self.tx_fifo: deque[int] = deque()
        self.tx_byte = None         # byte held by the transmitter (waiting for CTS or on the wire)
        self.tx_end = None          # cycle the byte on the wire finishes; None while waiting for CTS
        self.tx_cycles = 0
        self.rx_fifo: deque[tuple[int, int]] = deque()   # (byte, error flag), uart.vhd:792
        self.rx_hold = None         # uart.vhd:790-792, written when the FIFO has room
        self.rx_pending: deque[tuple[int, int, bool]] = deque()  # (arrival cycle, byte, framing error)
        self.overflow = False
        self.framing = False        # sticky framing or parity error (uart.vhd:719-726)
        self.routed: Callable[[], bool] = lambda: True   # false: the pins are not connected

    # transmitter

    def _flow_blocked(self):
        return bool(self.frame & 0x20) and not self.cts

    def _tx_kick(self, now):
        """Load and start the transmitter when it is idle (uart.vhd:705, uart_tx.vhd:176-192)."""
        if self.frame & 0x80:       # uart_tx.vhd:166, held in reset
            return
        if self.tx_byte is None:
            if self.frame & 0x40 or not self.tx_fifo:   # uart_tx.vhd:178, break holds IDLE
                return
            self.tx_byte = self.tx_fifo.popleft()
            self.tx_cycles = self.byte_cycles()         # sampled in IDLE, uart_tx.vhd:105-113
            self.tx_end = None
        if self.tx_end is None and not self._flow_blocked():
            self.tx_end = now + self.tx_cycles

    def _tx_done(self, now):
        byte = self.tx_byte
        self.tx_byte = None
        self.tx_end = None
        if self.routed():
            self.sent.append((byte, now / CYCLES_PER_MS))
            if self.on_byte:
                self.on_byte(byte, now / CYCLES_PER_MS)
        self._tx_kick(now)

    # receiver

    def _rx_arrive(self, byte, err=False):
        if self.frame & 0x80:       # uart.vhd:570, FIFO held in reset
            return
        if not self.routed():
            return
        if err:                     # uart_rx.vhd:262-266, 302-303: not stored
            self.framing = True
            return
        if self.rx_hold is not None:
            self.overflow = True    # uart.vhd:725, byte lost
            return
        entry = (byte, int(self.overflow or self.framing))   # uart.vhd:736, 810
        if len(self.rx_fifo) < RX_DEPTH:
            self.rx_fifo.append(entry)
        else:
            self.rx_hold = entry

    def byte_cycles(self):
        return _frame_bits(self.frame) * self.prescaler

    def next_event(self):
        times = []
        if self.tx_end is not None:
            times.append(self.tx_end)
        if self.rx_pending:
            times.append(self.rx_pending[0][0])
        return min(times) if times else None

    def run_event(self, now):
        if self.tx_end is not None and self.tx_end == now:
            self._tx_done(now)
        elif self.rx_pending and self.rx_pending[0][0] == now:
            self._rx_arrive(*self.rx_pending.popleft()[1:])

    # CPU side

    def status(self):
        """Port 0x133B read (uart.vhd:375-376); overflow and framing clear on read (uart.vhd:719-723)."""
        busy = self.tx_byte is not None or bool(self.frame & 0xC0)
        head_err = self.rx_fifo[0][1] if self.rx_fifo else 0
        st = ((int(self.framing) << 6)
              | (head_err << 5)
              | (int(not self.tx_fifo and not busy) << 4)
              | (int(len(self.rx_fifo) >= RX_NEAR_FULL) << 3)
              | (int(self.overflow) << 2)
              | (int(len(self.tx_fifo) >= TX_DEPTH) << 1)
              | int(bool(self.rx_fifo)))
        self.overflow = False
        self.framing = False
        return st

    def read_rx(self):
        """Port 0x143B read: next byte, or 0 when empty (uart.vhd:365-369)."""
        if not self.rx_fifo:
            return 0
        byte = self.rx_fifo.popleft()[0]
        if self.rx_hold is not None:
            self.rx_fifo.append(self.rx_hold)
            self.rx_hold = None
        return byte

    def write_tx(self, value, now):
        if self.frame & 0x80 or len(self.tx_fifo) >= TX_DEPTH:
            return                  # uart.vhd:714, discarded when full or in reset
        self.tx_fifo.append(value)
        self._tx_kick(now)

    def write_prescaler_low(self, value):
        """Port 0x143B write: bit 7 selects which 7-bit half (uart.vhd:321-335)."""
        if value & 0x80:
            self.prescaler = (self.prescaler & ~(0x7F << 7)) | ((value & 0x7F) << 7)
        else:
            self.prescaler = (self.prescaler & ~0x7F) | (value & 0x7F)

    def write_frame(self, value, now):
        self.frame = value
        if value & 0x80:            # uart.vhd:570 and uart_tx.vhd:166: empty both FIFOs, Tx idle
            self.tx_fifo.clear()
            self.tx_byte = None
            self.tx_end = None
            self.rx_fifo.clear()
            self.rx_hold = None
            self.overflow = False
            self.framing = False
        else:
            self._tx_kick(now)


class UartModel:
    """The two UARTs behind ports 0x133B-0x163B. Attributes without a prefix are the Pi UART's."""

    def __init__(self, clock: Callable[[], int] = lambda: 0):
        self._clock = clock
        self._now = 0
        self._advancing = False
        self.select = 0
        self.esp = UartChannel("esp")
        self.pi = UartChannel("pi")
        self.resets = 0

    def _channels(self):
        return (self.esp, self.pi)

    def _time(self):
        if self._advancing:
            return self._now
        self.advance(self._clock())
        return self._now

    def advance(self, t):
        """Run UART events in time order up to Fsys cycle t."""
        if self._advancing:
            return
        self._advancing = True
        try:
            while True:
                due = [(ev, ch) for ch in self._channels()
                       if (ev := ch.next_event()) is not None and ev <= t]
                if not due:
                    break
                ev, ch = min(due, key=lambda d: d[0])
                self._now = ev
                ch.run_event(ev)
            self._now = max(self._now, t)
        finally:
            self._advancing = False

    @property
    def selected(self):
        return self.pi if self.select else self.esp

    # Pi UART, test side

    @property
    def frame(self):
        return self.pi.frame

    @frame.setter
    def frame(self, value):
        self._write_frame(self.pi, value, self._time())

    @property
    def prescaler(self):
        return self.pi.prescaler

    @prescaler.setter
    def prescaler(self, value):
        self.pi.prescaler = value & 0x1FFFF

    @property
    def cts(self):
        return self.pi.cts

    @cts.setter
    def cts(self, value):
        now = self._time()
        self.pi.cts = bool(value)
        self.pi._tx_kick(now)

    @property
    def sent(self):
        return self.pi.sent

    @property
    def esp_sent(self):
        return self.esp.sent

    @property
    def on_byte(self):
        return self.pi.on_byte

    @on_byte.setter
    def on_byte(self, fn):
        self.pi.on_byte = fn

    @property
    def tx_count(self):
        """Bytes in the Pi Tx FIFO, not counting the one held by the transmitter."""
        return len(self.pi.tx_fifo)

    @property
    def rx_count(self):
        return len(self.pi.rx_fifo) + (self.pi.rx_hold is not None)

    def feed(self, data: bytes, after_ms=0, err=False):
        """Queue bytes from the Pi: the first readable after_ms from now, then one per byte time.

        err: the bytes arrive with a framing error, as at another speed, and are not stored.
        """
        now = self._time()
        step = self.pi.byte_cycles()
        t = now + round(after_ms * CYCLES_PER_MS)
        if self.pi.rx_pending:
            t = max(t, self.pi.rx_pending[-1][0] + step)
        for b in data:
            self.pi.rx_pending.append((t, b, err))
            t += step

    # CPU side, called with the model advanced to now

    def _write_frame(self, ch, value, now):
        if ch is self.pi and value & 0x80 and not ch.frame & 0x80:
            self.resets += 1
        ch.write_frame(value, now)

    def port_in(self, port):
        ch = self.selected
        if port == PORT_UART_TX:
            return ch.status()
        if port == PORT_UART_RX:
            return ch.read_rx()
        if port == PORT_UART_SEL:
            return (self.select << 6) | (ch.prescaler >> 14)    # uart.vhd:355, 371
        return ch.frame                                         # PORT_UART_FRAME

    def port_out(self, port, value, now):
        ch = self.selected
        if port == PORT_UART_TX:
            ch.write_tx(value, now)
        elif port == PORT_UART_RX:
            ch.write_prescaler_low(value)
        elif port == PORT_UART_SEL:                             # uart.vhd:279-287
            self.select = (value >> 6) & 1
            if value & 0x10:
                target = self.selected
                target.prescaler = (target.prescaler & 0x3FFF) | ((value & 7) << 14)
        else:                                                   # PORT_UART_FRAME
            self._write_frame(ch, value, now)


UART_PORTS = (PORT_UART_TX, PORT_UART_RX, PORT_UART_SEL, PORT_UART_FRAME)


@dataclass
class Regs:
    a: int
    carry: bool
    zero: bool
    bc: int
    de: int
    hl: int


def parse_sym(path):
    """sjasmplus --sym output: lines of the form `name: EQU 0x0000XXXX`."""
    out = {}
    pat = re.compile(r"^\s*([A-Za-z_.@?!][\w.@?!]*)\s*:?\s+EQU\s+(0x[0-9A-Fa-f]+|\$[0-9A-Fa-f]+|[0-9A-Fa-f]+[hH]|\d+)\b",
                     re.IGNORECASE)
    for line in Path(path).read_text(errors="replace").splitlines():
        m = pat.match(line)
        if not m:
            continue
        v = m.group(2)
        if v.startswith("$"):
            out[m.group(1)] = int(v[1:], 16)
        elif v[-1] in "hH":
            out[m.group(1)] = int(v[:-1], 16)
        else:
            out[m.group(1)] = int(v, 0)
    return out


class NextMachine:
    def __init__(self, cpu_hz=3_500_000, nr=None):
        if cpu_hz not in SPEEDS:
            raise ValueError(f"cpu_hz must be one of {sorted(SPEEDS)}")
        self.cpu = z80.Z80Machine()
        self.cpu.set_input_callback(self._port_in)
        self.cpu.set_output_callback(self._port_out)
        self.cpu.set_breakpoint(RET_TRAP)
        self.cpu.set_breakpoint(RST8)
        self.cpu.set_breakpoint(RST10)
        self._cycles = 0
        self._ft = self.cpu.frame_tick
        self._set_speed(cpu_hz)
        self.nr: dict[int, int] = dict(nr or {})
        self.nr[0x07] = (SPEEDS[cpu_hz] << 4) | SPEEDS[cpu_hz]
        self.nr_select = 0
        self.nr_writes: list[tuple[int, int]] = []      # NEXTREG opcode writes, in order
        self._nr_traps: set[int] = set()
        self.port_log: list[tuple[int, int, float]] = []
        self.in_log: list[tuple[int, float]] = []          # port reads, in order
        self.uart = UartModel(self._sync)
        self.uart.pi.routed = lambda: self.nr.get(0xA0, 0) & 0x30 == 0x30   # zxnext.vhd:2667
        self.esxdos: dict[int, Callable[["NextMachine"], None]] = {}
        self.printed = bytearray()          # characters printed with RST 0x10
        self.keys: dict = {}                # port -> value for other port reads, e.g. keyboard half-rows,
                                            # or a function of now_ms giving it
        self.sym: dict[str, int] = {}

    # time

    def _set_speed(self, hz):
        self.cpu_hz = hz
        self._mult = FSYS // hz

    def _sync(self):
        """Fold CPU ticks since the last sync into the Fsys cycle count."""
        ft = self.cpu.frame_tick
        self._cycles += ((ft - self._ft) % FRAME_TICKS) * self._mult
        self._ft = ft
        return self._cycles

    @property
    def now_ms(self):
        return self._sync() / CYCLES_PER_MS

    def run_idle(self, ms):
        self._cycles = self._sync() + round(ms * CYCLES_PER_MS)
        self.uart.advance(self._cycles)

    # memory

    def load(self, bin_path, org):
        bin_path = Path(bin_path)
        data = bin_path.read_bytes()
        self.poke(org, data)
        self.trap_nextreg_in(org, len(data))
        sym = bin_path.with_suffix(".sym")
        if sym.exists():
            self.sym.update(parse_sym(sym))

    def poke(self, addr, data: bytes):
        if addr < 0 or addr + len(data) > 0x10000:
            raise ValueError("poke outside 64K")
        self.cpu.set_memory_block(addr, data)

    def peek(self, addr, n) -> bytes:
        if addr < 0 or addr + n > 0x10000:
            raise ValueError("peek outside 64K")
        return bytes(self.cpu.memory[addr:addr + n])

    @property
    def carry(self):
        return bool(self.cpu.f & 1)

    @carry.setter
    def carry(self, value):
        self.cpu.f = (self.cpu.f & 0xFE) | int(bool(value))

    # ports

    def _port_in(self, port):
        now = self._sync()
        self.in_log.append((port, now / CYCLES_PER_MS))
        if port in UART_PORTS:
            self.uart.advance(now)
            return self.uart.port_in(port)
        if port == PORT_NR_SELECT:
            return self.nr_select
        if port == PORT_NR_DATA:
            return self.nr.get(self.nr_select, 0)
        v = self.keys.get(port, 0xFF)
        return v(self.now_ms) if callable(v) else v

    def _port_out(self, port, value):
        now = self._sync()
        self.port_log.append((port, value, now / CYCLES_PER_MS))
        if port in UART_PORTS:
            self.uart.advance(now)
            self.uart.port_out(port, value, now)
        elif port == PORT_NR_SELECT:
            self.nr_select = value
        elif port == PORT_NR_DATA:
            if self.nr_select == 0x07:      # nextreg.txt NR 0x07: bits 1:0 set the speed
                code = value & 3
                self._set_speed({v: k for k, v in SPEEDS.items()}[code])
                value = (code << 4) | code
            self.nr[self.nr_select] = value

    # execution

    def _rst8(self):
        cpu = self.cpu
        ret = self.peek(cpu.sp, 2)
        ret = ret[0] | (ret[1] << 8)
        cpu.sp = (cpu.sp + 2) & 0xFFFF
        n = self.peek(ret, 1)[0]
        if n not in self.esxdos:
            raise KeyError(f"unhandled esxDOS call 0x{n:02X} at 0x{ret - 1:04X}")
        self.esxdos[n](self)
        cpu.pc = (ret + 1) & 0xFFFF

    def _rst10(self):
        cpu = self.cpu
        self.printed.append(cpu.a)
        ret = self.peek(cpu.sp, 2)
        cpu.sp = (cpu.sp + 2) & 0xFFFF
        cpu.pc = ret[0] | (ret[1] << 8)

    def trap_nextreg(self, addr):
        """Run the NEXTREG opcode at addr (ED 91 reg val, ED 92 reg with the value in A, or ED C7 reg
        reading the register into A) as the Next does."""
        self._nr_traps.add(addr)
        self.cpu.set_breakpoint(addr)

    def trap_nextreg_in(self, addr, size):
        """trap_nextreg at each ED 91 A2 D2, ED 92 A2, ED 92 A0 and ED C7 in the range."""
        data = self.peek(addr, size)
        for pat in (b"\xED\x91\xA2\xD2", b"\xED\x92\xA2", b"\xED\x92\xA0", b"\xED\xC7"):
            i = data.find(pat)
            while i >= 0:
                self.trap_nextreg(addr + i)
                i = data.find(pat, i + 1)

    def _nextreg(self):
        cpu = self.cpu
        op, reg, val = self.peek(cpu.pc + 1, 3)
        if op == 0xC7:
            cpu.a = self.nr.get(reg, 0)
            cpu.pc = (cpu.pc + 3) & 0xFFFF
            return
        if op == 0x91:
            cpu.pc = (cpu.pc + 4) & 0xFFFF
        else:
            val = cpu.a
            cpu.pc = (cpu.pc + 3) & 0xFFFF
        self.nr[reg] = val
        self.nr_writes.append((reg, val))

    def _enter(self, addr, a, bc, de, hl, sp):
        cpu = self.cpu
        cpu.a, cpu.f = a, 0
        cpu.bc, cpu.de, cpu.hl = bc, de, hl
        cpu.sp = sp - 2
        self.poke(cpu.sp, RET_TRAP.to_bytes(2, "little"))
        cpu.pc = addr

    def _run(self, addr, deadline, max_ms, budget=None):
        """Run to the return trap (True), or until budget T-states have gone (False).
        Returns (returned, T-states run)."""
        cpu = self.cpu
        run = 0
        while True:
            left = -(-(deadline - self._sync()) // self._mult)
            if left <= 0:
                raise TimeoutError(f"call 0x{addr:04X} still running after {max_ms} ms, PC 0x{cpu.pc:04X}")
            chunk = min(left, RUN_CHUNK)
            if budget is not None:
                if run >= budget:
                    return cpu.pc == RET_TRAP, run
                chunk = min(chunk, budget - run)
            ft = cpu.frame_tick
            cpu.ticks_to_stop = chunk
            events = cpu.run()
            run += (cpu.frame_tick - ft) % FRAME_TICKS
            self.uart.advance(self._sync())
            if events & z80.Z80Machine._BREAKPOINT_HIT:
                if cpu.pc == RET_TRAP:
                    return True, run
                if cpu.pc == RST8:
                    self._rst8()
                    continue
                if cpu.pc == RST10:
                    self._rst10()
                    continue
                if cpu.pc in self._nr_traps:
                    self._nextreg()
                    continue
                raise RuntimeError(f"unexpected breakpoint at 0x{cpu.pc:04X}")

    def _regs(self):
        cpu = self.cpu
        f = cpu.f
        return Regs(a=cpu.a, carry=bool(f & 0x01), zero=bool(f & 0x40),
                    bc=cpu.bc, de=cpu.de, hl=cpu.hl)

    def call(self, addr, a=0, bc=0, de=0, hl=0, max_ms=5000, sp=STACK_TOP) -> Regs:
        self._enter(addr, a, bc, de, hl, sp)
        self._run(addr, self._sync() + round(max_ms * CYCLES_PER_MS), max_ms)
        return self._regs()

    def call_interrupted(self, addr, after_t, isr, isr_a=0, a=0, bc=0, de=0, hl=0, max_ms=5000):
        """As call, but at the first instruction boundary after_t T-states in, run isr as an
        interrupt handler would (A, F, BC, DE, HL, SP and PC kept). Returns (Regs, landed):
        the T-state count of that boundary, or None when the call returned first."""
        cpu = self.cpu
        self._enter(addr, a, bc, de, hl, STACK_TOP)
        deadline = self._sync() + round(max_ms * CYCLES_PER_MS)
        returned, landed = self._run(addr, deadline, max_ms, budget=after_t)
        if returned:
            return self._regs(), None
        saved = (cpu.a, cpu.f, cpu.bc, cpu.de, cpu.hl, cpu.sp, cpu.pc)
        self.call(isr, a=isr_a, sp=cpu.sp, max_ms=max_ms)
        cpu.a, cpu.f, cpu.bc, cpu.de, cpu.hl, cpu.sp, cpu.pc = saved
        self._run(addr, self._sync() + round(max_ms * CYCLES_PER_MS), max_ms)
        return self._regs(), landed

    def _all_regs(self):
        cpu = self.cpu
        return {n: getattr(cpu, n) for n in ("af", "bc", "de", "hl", "ix", "iy", "sp",
                                             "alt_af", "alt_bc", "alt_de", "alt_hl")}

    def run_frames(self, addr, frames, on_frame=None, frame_ms=20, sp=STACK_TOP, max_ms=None):
        """Run addr with a frame interrupt: every frame_ms of its own running, while interrupts
        are enabled, the handler is entered as the CPU would (IFFs cleared, a HALT left, the
        registers as interrupted): in IM 2 the one the word at I * 256 + 0xFF names, as the
        Next's bus reads 0xFF (zxnext.vhd:2195-2205, RTL 3.02.05); in IM 0 and 1, 0x0038. A
        handler that changes any register but the IFFs fails an assertion. on_frame(n) runs after
        handler n. Returns True when addr returned, False when the frames ran out."""
        cpu = self.cpu
        if max_ms is None:
            max_ms = frames * frame_ms * 4 + 5000
        self._enter(addr, 0, 0, 0, 0, sp)
        deadline = self._sync() + round(max_ms * CYCLES_PER_MS)
        budget = frame_ms * self.cpu_hz // 1000
        for n in range(frames):
            returned, _ = self._run(addr, deadline, max_ms, budget=budget)
            if returned:
                return True
            if not cpu.iff1:
                continue
            cpu.halted = False
            cpu.iff1 = cpu.iff2 = 0
            if bytes(cpu._Z80State__int_mode)[0] == 2:
                target = int.from_bytes(self.peek((cpu.i << 8) | 0xFF, 2), "little")
            else:
                target = 0x0038
            regs, pc = self._all_regs(), cpu.pc
            cpu.sp = (cpu.sp - 2) & 0xFFFF
            self.poke(cpu.sp, RET_TRAP.to_bytes(2, "little"))
            cpu.pc = target
            self._run(target, deadline, max_ms)
            changed = [k for k, v in self._all_regs().items() if v != regs[k]]
            assert not changed, f"frame handler 0x{target:04X} changed {', '.join(changed)}"
            cpu.pc = pc
            if on_frame:
                on_frame(n)
        return False
