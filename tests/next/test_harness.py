# SPDX-License-Identifier: MIT
from pathlib import Path

import pytest

from harness import NextMachine

ROOT = Path(__file__).resolve().parents[2]
ECHO_BIN = ROOT / "build" / "fixtures" / "echo.bin"
ORG = 0x8000

ST_RX_AVAIL = 0x01
ST_TX_FULL = 0x02
ST_TX_EMPTY = 0x10

FSYS = 28_000_000


def machine(**kw):
    m = NextMachine(**{**kw, "nr": {0xA0: 0x30, **kw.get("nr", {})}})
    m.load(ECHO_BIN, ORG)
    return m


def test_pi_uart_needs_nr_a0():
    m = NextMachine()
    m.load(ECHO_BIN, ORG)
    call(m, "select_pi")
    call(m, "send", a=0x55)
    m.uart.feed(b"Q")
    m.run_idle(5)
    assert m.uart.sent == [] and not status(m) & ST_RX_AVAIL


def call(m, name, **regs):
    return m.call(m.sym[name], **regs)


def status(m):
    return call(m, "status").a


def sent_bytes(m):
    return bytes(b for b, _ in m.uart.sent)


def test_echo():
    m = machine()
    m.uart.feed(b"A")
    r = call(m, "echo")
    assert not r.carry
    m.run_idle(5)
    assert sent_bytes(m) == b"AA"
    assert m.uart.select == 1
    # back-to-back bytes at the reset prescaler (243, 8N1): 10 * 243 Fsys cycles apart
    (_, t0), (_, t1) = m.uart.sent
    assert t1 - t0 == pytest.approx(10 * 243 / FSYS * 1000, abs=1e-9)


def test_time_advances():
    for hz, want in ((3_500_000, 10.0), (28_000_000, 1.25)):
        m = machine(cpu_hz=hz)
        t0 = m.now_ms
        call(m, "delay")
        assert m.now_ms - t0 == pytest.approx(want, abs=0.1)
    m = machine()
    t0 = m.now_ms
    with pytest.raises(TimeoutError):
        call(m, "spin", max_ms=3)
    assert m.now_ms - t0 == pytest.approx(3.0, abs=0.01)


def test_tx_full_without_cts():
    m = machine()
    call(m, "select_pi")
    call(m, "set_frame", a=0x38)  # 8N1, hardware flow control on
    m.uart.cts = False
    for i in range(64):
        call(m, "send", a=i)
    # the transmitter holds one byte waiting for CTS, the FIFO holds 63
    assert not status(m) & ST_TX_FULL
    call(m, "send", a=64)
    assert status(m) & ST_TX_FULL
    assert m.uart.tx_count == 64
    m.run_idle(100)
    assert status(m) & ST_TX_FULL
    assert m.uart.sent == []
    m.uart.cts = True
    m.run_idle(100)
    assert sent_bytes(m) == bytes(range(65))
    st = status(m)
    assert st & ST_TX_EMPTY and not st & ST_TX_FULL
    # with flow control off CTS is ignored
    call(m, "set_frame", a=0x18)
    m.uart.cts = False
    call(m, "send", a=0x99)
    m.run_idle(5)
    assert m.uart.sent[-1][0] == 0x99


ST_RX_NEAR_FULL = 0x08
ST_OVERFLOW = 0x04


def test_rx_overflow():
    m = machine()
    call(m, "select_pi")
    m.uart.feed(bytes(i & 0xFF for i in range(513)))
    m.run_idle(600)
    # 512 in the FIFO, the 513th waits in the holding register, not yet lost
    assert m.uart.rx_count == 513 and not status(m) & ST_OVERFLOW
    m.uart.feed(b"\xEE")
    m.run_idle(5)
    st = status(m)
    assert st & ST_OVERFLOW and st & ST_RX_NEAR_FULL
    assert not status(m) & ST_OVERFLOW             # cleared by the status read
    assert m.uart.rx_count == 513
    got = [call(m, "recv").a for _ in range(513)]
    assert got == [i & 0xFF for i in range(513)]   # the dropped byte never appears
    assert not status(m) & ST_RX_AVAIL


def test_tx_near_full_and_full_depths():
    m = machine()
    call(m, "select_pi")
    call(m, "set_frame", a=0x38)
    m.uart.cts = False
    for i in range(63):
        call(m, "send", a=i)
    # one byte sits in the transmitter, 62 in the FIFO: 2 short of full
    assert m.uart.tx_count == 62 and not status(m) & ST_TX_FULL
    call(m, "send", a=63)
    assert m.uart.tx_count == 63 and not status(m) & ST_TX_FULL
    call(m, "send", a=64)
    assert m.uart.tx_count == 64 and status(m) & ST_TX_FULL
    call(m, "send", a=65)                          # discarded when full
    assert m.uart.tx_count == 64
    m.uart.cts = True
    m.run_idle(100)
    assert sent_bytes(m) == bytes(range(65))


def test_rx_near_full_status():
    m = machine()
    call(m, "select_pi")
    m.uart.feed(bytes(383))
    m.run_idle(400)
    assert m.uart.rx_count == 383 and not status(m) & ST_RX_NEAR_FULL
    m.uart.feed(b"\x01")
    m.run_idle(5)
    assert m.uart.rx_count == 384 and status(m) & ST_RX_NEAR_FULL


def test_frame_bit7_empties():
    m = machine()
    call(m, "select_pi")
    call(m, "set_frame", a=0x38)
    m.uart.cts = False
    for i in range(10):
        call(m, "send", a=i)
    m.uart.feed(b"xyz")
    m.run_idle(1)
    assert m.uart.tx_count == 9 and m.uart.rx_count == 3
    call(m, "set_frame", a=0xB8)
    assert m.uart.resets == 1
    assert m.uart.tx_count == 0 and m.uart.rx_count == 0
    assert m.uart.frame == 0xB8
    assert call(m, "get_frame").a == 0xB8
    assert not status(m) & (ST_RX_AVAIL | ST_TX_FULL)
    call(m, "set_frame", a=0xB8)
    assert m.uart.resets == 1
    call(m, "set_frame", a=0x38)
    call(m, "set_frame", a=0xB8)
    assert m.uart.resets == 2
    m.uart.cts = True
    m.run_idle(5)
    assert m.uart.sent == []


def test_frame_bit7_held_discards():
    m = machine()
    call(m, "select_pi")
    call(m, "set_frame", a=0xB8)
    call(m, "send", a=0x55)
    m.run_idle(5)
    assert m.uart.sent == []
    m.uart.feed(b"Q")
    m.run_idle(5)
    assert not status(m) & ST_RX_AVAIL
    assert call(m, "recv").a == 0
    call(m, "set_frame", a=0x38)
    call(m, "send", a=0x66)
    m.run_idle(5)
    assert sent_bytes(m) == b"\x66"
    m.uart.feed(b"R")
    m.run_idle(1)
    assert status(m) & ST_RX_AVAIL
    assert call(m, "recv").a == ord("R")


ST_ERR_STORED = 0x20
ST_ERR_FRAMING = 0x40


def test_framing_error_byte_dropped():
    m = machine()
    call(m, "select_pi")
    m.uart.feed(b"\x41", err=True)
    m.uart.feed(b"\x42")
    m.run_idle(5)
    st = status(m)
    assert st & ST_ERR_FRAMING and st & ST_ERR_STORED and st & ST_RX_AVAIL
    st = status(m)
    assert not st & ST_ERR_FRAMING and st & ST_ERR_STORED      # bit 5 stays with the byte at the head
    assert call(m, "recv").a == 0x42
    assert not status(m) & (ST_RX_AVAIL | ST_ERR_STORED | ST_ERR_FRAMING)


def test_fifo_reset_clears_framing():
    m = machine()
    call(m, "select_pi")
    m.uart.feed(b"\x41", err=True)
    m.run_idle(5)
    call(m, "set_frame", a=0x98)
    call(m, "set_frame", a=0x18)
    assert not status(m) & ST_ERR_FRAMING


def test_nr_ports():
    m = machine(cpu_hz=14_000_000, nr={0xA0: 0x02})
    call(m, "nr_write", a=0xA0, de=0x32)
    assert m.nr[0xA0] == 0x32 and m.nr_select == 0xA0
    assert [(p, v) for p, v, _ in m.port_log[-2:]] == [(0x243B, 0xA0), (0x253B, 0x32)]
    assert call(m, "nr_read", a=0x07).a == 0x22
    assert call(m, "in_port", bc=0x243B).a == 0x07
    assert call(m, "in_port", bc=0x253C).a == 0xFF
    assert call(m, "in_port", bc=0x003B).a == 0xFF
    assert call(m, "in_port", bc=0x133A).a == 0xFF


def test_uart_select_prescaler():
    m = machine()
    pre = (1 << 14) | (5 << 7) | 100
    call(m, "out_port", bc=0x153B, a=0x40)
    call(m, "out_port", bc=0x143B, a=pre & 0x7F)
    call(m, "out_port", bc=0x143B, a=0x80 | ((pre >> 7) & 0x7F))
    call(m, "out_port", bc=0x153B, a=0x50 | (pre >> 14))
    assert m.uart.select == 1 and m.uart.prescaler == pre
    assert call(m, "in_port", bc=0x153B).a == 0x41
    call(m, "out_port", bc=0x153B, a=0x00)
    assert m.uart.select == 0
    assert call(m, "in_port", bc=0x153B).a == 0x00
    assert m.uart.esp.prescaler == 243
    call(m, "send", a=0x21)
    m.run_idle(5)
    assert m.uart.esp_sent[0][0] == 0x21 and m.uart.sent == []


def test_rst8_trap():
    m = machine()

    def handler(mm):
        mm.cpu.a = mm.cpu.a + 1
        mm.carry = True

    m.esxdos[0x9A] = handler
    r = call(m, "esx", a=0x41)
    assert r.a == 0x42 and r.carry and r.hl == 0x1234
    del m.esxdos[0x9A]
    with pytest.raises(KeyError):
        call(m, "esx")


def test_trap_nextreg_opcode():
    m = NextMachine()
    m.poke(0x8000, bytes([0x3E, 0x05, 0xED, 0x91, 0xA2, 0xD2, 0xED, 0x92, 0x07, 0xC9]))
    m.trap_nextreg(0x8002)
    m.trap_nextreg(0x8006)
    m.nr_select = 0x33
    m.call(0x8000)
    assert m.nr_writes == [(0xA2, 0xD2), (0x07, 0x05)]
    assert m.nr_select == 0x33 and not m.port_log


def test_trap_nextreg_in_finds_both_forms():
    m = NextMachine()
    m.poke(0x9000, bytes([0x00, 0xED, 0x91, 0xA2, 0xD2, 0x3E, 0x00, 0xED, 0x92, 0xA2, 0xC9]))
    m.trap_nextreg_in(0x9000, 11)
    m.call(0x9000)
    assert m.nr_writes == [(0xA2, 0xD2), (0xA2, 0x00)]


def test_nextreg_read_opcode():
    m = NextMachine(nr={0x7F: 0x5A})
    m.poke(0x8000, bytes([0x37, 0xED, 0xC7, 0x7F, 0xC9]))      # scf / NEXTREG A,0x7F / ret
    m.trap_nextreg_in(0x8000, 5)
    m.nr_select = 0x12
    r = m.call(0x8000, a=0)
    assert r.a == 0x5A and r.carry and m.nr_select == 0x12 and m.nr_writes == []


def test_call_interrupted():
    m = NextMachine()
    # main: 100 x INC HL then RET; isr: INC (0x9000), RET
    m.poke(0x8000, bytes([0x23] * 100 + [0xC9]))
    m.poke(0x8800, bytes([0x21, 0x00, 0x90, 0x34, 0xC9]))
    regs, landed = m.call_interrupted(0x8000, 200, 0x8800, hl=0)
    assert landed is not None and 200 <= landed < 206 and landed % 6 == 0      # INC HL is 6 T
    assert regs.hl == 100 and m.peek(0x9000, 1) == b"\x01"
    regs, landed = m.call_interrupted(0x8000, 5000, 0x8800, hl=0)
    assert landed is None and regs.hl == 100


IM2_SETUP = bytes([0x3E, 0xA0, 0xED, 0x47, 0xED, 0x5E])     # LD A,0xA0 / LD I,A / IM 2
ISR = bytes([0xE5, 0x21, 0x00, 0x90, 0x34, 0xE1, 0xFB, 0xC9])  # PUSH HL / INC (0x9000) / POP HL / EI / RET


def im2_machine():
    """The handler at 0x8800, named by the vector at 0xA0FF: the Next's bus reads 0xFF."""
    m = NextMachine()
    m.poke(0xA0FF, (0x8800).to_bytes(2, "little"))
    m.poke(0x8800, ISR)
    return m


def test_run_frames_enters_handler_and_leaves_halt():
    m = im2_machine()
    # main: IM 2 setup, EI, B = 5, then HALT / DJNZ back to the HALT, RET
    m.poke(0x8000, IM2_SETUP + bytes([0xFB, 0x06, 0x05, 0x76, 0x10, 0xFD, 0xC9]))
    seen = []
    assert m.run_frames(0x8000, 10, on_frame=seen.append)
    assert m.peek(0x9000, 1) == b"\x05" and seen == [0, 1, 2, 3, 4]
    assert 99 <= m.now_ms <= 101


def test_run_frames_im1_goes_to_0x0038():
    m = im2_machine()
    # main: IM 2 setup, EI, HALT, IM 1, B = 3, HALT / DJNZ, RET; 0x0038: PUSH HL / INC (0x9001) / POP HL, EI, RET
    m.poke(0x8000, IM2_SETUP + bytes([0xFB, 0x76, 0xED, 0x56, 0x06, 0x03, 0x76, 0x10, 0xFD, 0xC9]))
    m.poke(0x0038, bytes([0xE5, 0x21, 0x01, 0x90, 0x34, 0xE1, 0xFB, 0xC9]))
    assert m.run_frames(0x8000, 10)
    assert m.peek(0x9000, 2) == b"\x01\x03"


def test_run_frames_handler_must_keep_registers():
    m = im2_machine()
    m.poke(0x8800, bytes([0x06, 0x00, 0xFB, 0xC9]))             # LD B,0 / EI / RET
    m.poke(0x8000, IM2_SETUP + bytes([0xFB, 0x06, 0x05, 0x76, 0x10, 0xFD, 0xC9]))
    with pytest.raises(AssertionError, match="bc"):
        m.run_frames(0x8000, 10)


def test_run_frames_waits_for_ei():
    m = im2_machine()
    # main: DI, HALT (never woken while DI), RET
    m.poke(0x8000, bytes([0xF3, 0x76, 0xC9]))
    assert not m.run_frames(0x8000, 3)
    assert m.peek(0x9000, 1) == b"\x00"


def test_keys_may_follow_time():
    m = NextMachine()
    m.keys[0x7FFE] = lambda ms: 0xFE if ms >= 5 else 0xFF       # SPACE from 5 ms
    # LD BC,0x7FFE / loop: IN A,(C) / RRCA / JR C,loop / RET
    m.poke(0x8000, bytes([0x01, 0xFE, 0x7F, 0xED, 0x78, 0x0F, 0x38, 0xFB, 0xC9]))
    m.call(0x8000)
    assert 5 <= m.now_ms < 5.1
