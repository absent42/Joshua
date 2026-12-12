# SPDX-License-Identifier: MIT

import pytest

import localenv
from zx48 import T_PER_FRAME, ZX48, durations
from zxbasic import program

ROM_PATH = localenv.zx48_rom()
USR0_PATH = localenv.usr0_bin()

CURRAH_PATH = localenv.currah_rom()

needs_rom = pytest.mark.skipif(not ROM_PATH.exists(), reason="48K ROM not found: set NEXTZXOS_DIR or ZX48_ROM")
needs_currah = pytest.mark.skipif(not (ROM_PATH.exists() and CURRAH_PATH.exists()),
                                  reason="48K ROM or Currah ROM not found: set NEXTZXOS_DIR or ZX48_ROM, and CURRAH_ROM")
needs_usr0 = pytest.mark.skipif(not (ROM_PATH.exists() and USR0_PATH.exists()),
                                reason="48K ROM or usr0.bin not found: set NEXTZXOS_DIR, or ZX48_ROM and USR0_BIN")

FRAMES = 23672
RAMTOP = 23730
PORT_NR_SELECT = 0x243B
PORT_NR_DATA = 0x253B


def fresh():
    return ZX48(ROM_PATH.read_bytes())


def booted():
    m = fresh()
    m.boot()
    return m


def nextreg(m, reg, value):
    m._port_out(PORT_NR_SELECT, reg)
    m._port_out(PORT_NR_DATA, value)


def run_code(m, code, org=0x8000, steps=1):
    """Place code at org and execute it with interrupts off."""
    m.poke(org, code)
    m.cpu.pc = org
    m.cpu.halted = False
    m.cpu.iff1 = m.cpu.iff2 = False
    m.run_frames(steps)


@needs_rom
def test_boot():
    m = booted()
    assert m.peek(FRAMES, 1)[0] >= 100
    assert int.from_bytes(m.peek(RAMTOP, 2), "little") == 0xFF57
    assert "1982 Sinclair Research Ltd" in m.screen_row(23)


@needs_rom
def test_rom_write_dropped():
    m = fresh()
    before = m.peek(0x1234, 1)
    m.poke(0x8000, bytes([0x3E, 0x00, 0x32, 0x34, 0x12, 0x76]))   # LD A,0 ; LD (0x1234),A ; HALT
    m.cpu.pc = 0x8000
    m.run_frames(1)
    assert m.peek(0x1234, 1) == before


@needs_rom
def test_mmu_slot0():
    m = fresh()
    rom_byte = m.peek(0x0100, 1)[0]
    assert rom_byte != 0x55 and rom_byte != 0xFF
    nextreg(m, 0x50, 40)
    m.poke(0x8000, bytes([0x3E, 0x55, 0x32, 0x00, 0x01, 0x76]))
    m.cpu.pc = 0x8000
    m.run_frames(1)
    assert m.pages[40][0x100] == 0x55
    assert m.peek(0x0100, 1)[0] == 0x55
    nextreg(m, 0x50, 0xFF)
    assert m.peek(0x0100, 1)[0] == rom_byte


@needs_rom
def test_alt_rom_write_then_read():
    m = fresh()
    stock = m.peek(0x386E, 1)[0]
    assert stock == 0xFF
    nextreg(m, 0x8C, 0xF0)
    m.poke(0x8000, bytes([0x3E, 0x5A, 0x32, 0x6E, 0x38, 0x76]))
    m.cpu.pc = 0x8000
    m.run_frames(1)
    assert m.peek(0x386E, 1)[0] == stock         # writes only: reads still come from the ROM
    nextreg(m, 0x8C, 0xB0)
    assert m.peek(0x386E, 1)[0] == 0x5A
    nextreg(m, 0x8C, 0x00)
    assert m.peek(0x386E, 1)[0] == stock


@needs_rom
def test_im2_vector():
    m = fresh()
    m.poke(0x80FF, (0x9000).to_bytes(2, "little"))
    # handler: INC (HL) ; EI ; RETI
    m.poke(0x9000, bytes([0x34, 0xFB, 0xED, 0x4D]))
    # main: LD A,0x80 ; LD I,A ; IM 2 ; LD HL,0xA000 ; EI ; loop: HALT ; JR loop
    m.poke(0x8000, bytes([0x3E, 0x80, 0xED, 0x47, 0xED, 0x5E, 0x21, 0x00, 0xA0,
                          0xFB, 0x76, 0x18, 0xFD]))
    m.poke(0xA000, b"\x00")
    m.cpu.pc = 0x8000
    m.cpu.sp = 0xF000
    m.run_frames(6)
    assert m.peek(0xA000, 1)[0] == 5     # first frame start precedes EI
    assert m.frames == 5


@needs_rom
def test_z80n_add_hl_nn():
    m = fresh()
    run_code(m, bytes([0x21, 0xF0, 0xFF, 0x37, 0x76]))           # LD HL,0xFFF0 ; SCF ; HALT
    f_before = m.cpu.f
    run_code(m, bytes([0x21, 0xF0, 0xFF, 0x37, 0xED, 0x34, 0x04, 0x00, 0x76]))
    assert m.cpu.hl == 0xFFF4
    assert m.cpu.f == f_before
    run_code(m, bytes([0x21, 0xF0, 0xFF, 0x37, 0xED, 0x34, 0x20, 0x00, 0x76]))
    assert m.cpu.hl == 0x0010            # wraps; carry from SCF still set
    assert m.cpu.f == f_before


@needs_rom
def test_z80n_push_nn():
    m = fresh()
    m.cpu.sp = 0xF000
    run_code(m, bytes([0xED, 0x8A, 0x12, 0xB4, 0x76]))
    assert m.cpu.sp == 0xEFFE
    assert m.peek(0xEFFE, 2) == bytes([0xB4, 0x12])


@needs_rom
def test_call_runs_z80n():
    m = fresh()
    run_code(m, bytes([0xED, 0x34, 0x01, 0x00, 0x76]))           # leaves a mark under run_frames
    m.poke(0x9000, bytes([0xED, 0x34, 0x04, 0x00, 0xC9]))        # ADD HL,4 ; RET
    r = m.call(0x9000, hl=0x1000, sp=0xF000)
    assert r.hl == 0x1004


@needs_rom
def test_z80n_stale_mark_is_dropped():
    m = fresh()
    # LD HL,0 ; LD A,0x3C ; LD (0x8008),A ; ED 34 04 00 (ED overwritten by INC A) ; RET
    m.poke(0x8000, bytes([0x21, 0x00, 0x00, 0x3E, 0x3C, 0x32, 0x08, 0x80,
                          0xED, 0x34, 0x04, 0x00, 0xC9]))
    r = m.call(0x8000, sp=0xF000)
    assert r.hl == 0
    assert m.cpu.b == 1                  # the 0x04 after the overwritten ED ran as INC B


@needs_rom
def test_z80n_other_raises():
    m = fresh()
    m.poke(0x8000, bytes([0xED, 0x24, 0x76]))     # MIRROR A
    m.cpu.pc = 0x8000
    with pytest.raises(NotImplementedError):
        m.run_frames(1)


@needs_usr0
def test_usr0_runs_to_load():
    m = booted()
    m.poke(61440, USR0_PATH.read_bytes())
    m.poke(61440, b"\x00")
    m.cpu.pc = 61441
    m.cpu.halted = False
    assert m.run_until(0x0556, 20)
    assert m.cpu.pc == 0x0556


@needs_rom
def test_basic_program_runs():
    m = booted()
    m.set_program(program([(10, "LET a=1"), (20, "PAUSE 0")]))
    m.press(m.frames + 3, "R")
    m.press(m.frames + 15, "ENTER")
    m.run_frames(60)
    assert m.get_var("a") == 1


@needs_rom
def test_vars_roundtrip():
    m = booted()
    m.set_var("s$", "hello")
    m.set_var("count", 1)
    m.set_var("a", 0)
    assert m.get_var("s$") == "hello"
    assert m.get_var("count") == 1
    assert m.get_var("a") == 0
    m.set_var("s$", "x")
    assert m.get_var("s$") == "x"
    assert m.get_var("count") == 1
    assert m.get_var("nope") is None


@needs_rom
def test_negative_int_form():
    m = booted()
    m.set_var("n", -1)
    a = next(a for a, _, nm in m._scan_vars() if nm == "n")
    assert m.peek(a + 1, 5) == bytes([0, 0xFF, 0xFF, 0xFF, 0])
    assert m.get_var("n") == -1


EI_HALT_LOOP = bytes([0xFB, 0x76, 0x18, 0xFD])      # EI ; HALT ; JR back to the EI


@needs_rom
def test_run_until_keeps_frame_length():
    m = fresh()
    times = []
    m.frame_hooks.append(lambda _m: times.append(m._t))
    run_code(m, EI_HALT_LOOP, steps=0)
    m.run_until(0x8002, 3)
    m.run_frames(2)
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert gaps
    assert all(abs(g - T_PER_FRAME) < 30 for g in gaps)


@needs_rom
def test_rom_page_above_slot_1_refused():
    with pytest.raises(NotImplementedError):
        nextreg(fresh(), 0x52, 0xFF)


@needs_rom
def test_page_in_two_slots_refused():
    with pytest.raises(NotImplementedError):
        nextreg(fresh(), 0x53, 10)       # page 10 is already in slot 2


def tap_block(flag, data):
    body = bytes([flag]) + data
    x = 0
    for b in body:
        x ^= b
    body += bytes([x])
    return len(body).to_bytes(2, "little") + body


CODE = bytes(range(1, 33))
PROG_BYTES = program([(10, "REM tape"), (20, "PAUSE 0")])


def prog_header():
    return bytes([0]) + b"tst       " + len(PROG_BYTES).to_bytes(2, "little") \
        + (0x8000).to_bytes(2, "little") + len(PROG_BYTES).to_bytes(2, "little")


def load_keys(m):
    f = m.frames
    m.press(f + 3, "J")
    m.press(f + 15, "SS+P")
    m.press(f + 27, "SS+P")
    m.press(f + 39, "ENTER")


def assert_loaded(m):
    start = int.from_bytes(m.peek(23635, 2), "little")
    assert m.peek(start, len(PROG_BYTES)) == PROG_BYTES


@needs_rom
def test_tape_load(tmp_path):
    tap = tmp_path / "t.tap"
    tap.write_bytes(tap_block(0, prog_header()) + tap_block(0xFF, PROG_BYTES))
    m = booted()
    m.insert_tap(tap)
    load_keys(m)
    m.run_frames(150)
    assert_loaded(m)


def tzx_std(tap_bytes_block):
    return b"\x10" + (1000).to_bytes(2, "little") + tap_bytes_block


@needs_rom
def test_tzx_standard_blocks(tmp_path):
    tzx = tmp_path / "t.tzx"
    tzx.write_bytes(b"ZXTape!\x1a\x01\x14"
                    + b"\x32" + (5).to_bytes(2, "little") + b"\x01\x00\x03\x04x"
                    + b"\x30\x03abc"
                    + tzx_std(tap_block(0, prog_header())) + tzx_std(tap_block(0xFF, PROG_BYTES)))
    m = booted()
    m.insert_tzx(tzx)
    load_keys(m)
    m.run_frames(150)
    assert_loaded(m)


@needs_rom
def test_tzx_unknown_block_raises(tmp_path):
    tzx = tmp_path / "t.tzx"
    tzx.write_bytes(b"ZXTape!\x1a\x01\x14\x12\x00\x00\x00\x00\x00\x00")
    with pytest.raises(ValueError):
        fresh().insert_tzx(tzx)


@needs_rom
def test_ld_bytes_contract(tmp_path):
    tap = tmp_path / "t.tap"
    tap.write_bytes(tap_block(0xFF, CODE) * 3)
    m = fresh()
    m.insert_tap(tap)
    # LD A,0xFF ; LD IX,0x9000 ; LD DE,32 ; SCF ; CALL 0x0556 ; HALT
    m.poke(0x8000, bytes([0x3E, 0xFF, 0xDD, 0x21, 0x00, 0x90, 0x11, 0x20, 0x00, 0x37,
                          0xCD, 0x56, 0x05, 0x76]))
    m.cpu.sp = 0xF000
    m.cpu.pc = 0x8000
    m.run_frames(1)
    assert m.cpu.halted
    assert m.peek(0x9000, 32) == CODE
    assert m.cpu.f & 1 and m.cpu.ix == 0x9020 and m.cpu.de == 0
    # second block verified against unchanged memory: carry set
    verify = bytes([0x3E, 0xFF, 0xDD, 0x21, 0x00, 0x90, 0x11, 0x20, 0x00, 0xB7,
                    0xCD, 0x56, 0x05, 0x76])
    m.poke(0x8000, verify)
    m.cpu.pc = 0x8000
    m.cpu.halted = False
    m.run_frames(1)
    assert m.cpu.f & 1
    # third block verified against changed memory: carry clear
    m.poke(0x9005, b"\x00")
    m.poke(0x8000, verify)
    m.cpu.pc = 0x8000
    m.cpu.halted = False
    m.run_frames(1)
    assert not m.cpu.f & 1


@needs_rom
def test_ld_bytes_return_slot_overwritten(tmp_path):
    # block at 0xEFE0-0xEFFF: 0xEFFC (LD-BYTES's pushed return) = 0x9100, 0xEFFE (caller) = 0x9200
    block = bytes(28) + b"\x00\x91\x00\x92"
    tap = tmp_path / "t.tap"
    tap.write_bytes(tap_block(0xFF, block))
    m = fresh()
    m.insert_tap(tap)
    # LD A,0xFF ; LD IX,0xEFE0 ; LD DE,32 ; SCF ; CALL 0x0556 ; HALT
    m.poke(0x8000, bytes([0x3E, 0xFF, 0xDD, 0x21, 0xE0, 0xEF, 0x11, 0x20, 0x00, 0x37,
                          0xCD, 0x56, 0x05, 0x76]))
    m.poke(0x9100, b"\x18\xfe")         # JR $
    m.poke(0x9200, b"\x18\xfe")
    m.cpu.sp = 0xF000
    m.cpu.pc = 0x8000
    m.cpu.iff1 = m.cpu.iff2 = True
    m.run_frames(1)
    assert m.cpu.pc == 0x9100
    assert m.cpu.sp == 0xEFFE
    assert not m.cpu.iff1
    assert m.cpu.f & 1 and m.cpu.ix == 0xF000 and m.cpu.de == 0


@needs_rom
def test_ld_bytes_flag_mismatch_consumes_block(tmp_path):
    tap = tmp_path / "t.tap"
    tap.write_bytes(tap_block(0, prog_header()) + tap_block(0xFF, CODE))
    m = fresh()
    m.insert_tap(tap)
    # LD A,0xFF ; LD IX,0x9000 ; LD DE,32 ; SCF ; CALL 0x0556 ; HALT
    call = bytes([0x3E, 0xFF, 0xDD, 0x21, 0x00, 0x90, 0x11, 0x20, 0x00, 0x37,
                  0xCD, 0x56, 0x05, 0x76])
    m.poke(0x8000, call)
    m.cpu.sp = 0xF000
    m.cpu.pc = 0x8000
    m.run_frames(1)
    assert not m.cpu.f & 1
    assert m.cpu.ix == 0x9000 and m.cpu.de == 32
    assert m.peek(0x9000, 32) == bytes(32)
    m.cpu.pc = 0x8000                   # the header was consumed: the next call gets the CODE block
    m.run_frames(1)
    assert m.cpu.f & 1
    assert m.peek(0x9000, 32) == CODE


def rle(data):
    """Encode runs of 5 or more, and any run of ED, as ED ED n b."""
    out, i = bytearray(), 0
    while i < len(data):
        j = i
        while j < len(data) and data[j] == data[i] and j - i < 255:
            j += 1
        n = j - i
        if n >= 5 or (data[i] == 0xED and n >= 2):
            out += bytes([0xED, 0xED, n, data[i]])
            i = j
        else:
            out.append(data[i])
            i += 1
            if data[i - 1] == 0xED and i < len(data):       # a single ED keeps its successor literal
                out.append(data[i])
                i += 1
    return bytes(out)


def snap_memory():
    mem = bytearray(0xC000)
    mem[0x4000 - 0x4000:0x4000 - 0x4000 + 3] = b"\xed\xed\xed"
    mem[0x8000 - 0x4000:0x8000 - 0x4000 + 16] = bytes(range(16))
    mem[0x9000 - 0x4000:0x9000 - 0x4000 + 40] = bytes([0x55]) * 40
    mem[0xFFFF - 0x4000] = 0x99
    return bytes(mem)


def z80_regs(pc):
    h = bytearray(30)
    h[0], h[1] = 0x12, 0x44                 # A F
    h[2:4] = (0x3456).to_bytes(2, "little")  # BC
    h[4:6] = (0x789A).to_bytes(2, "little")  # HL
    h[6:8] = pc.to_bytes(2, "little")
    h[8:10] = (0xF000).to_bytes(2, "little")
    h[10], h[11] = 0x3F, 0x15
    h[12] = 0x01
    h[13:15] = (0xBCDE).to_bytes(2, "little")
    h[15:17] = (0x1122).to_bytes(2, "little")
    h[17:19] = (0x3344).to_bytes(2, "little")
    h[19:21] = (0x5566).to_bytes(2, "little")
    h[21], h[22] = 0x77, 0x88
    h[23:25] = (0xAAAA).to_bytes(2, "little")
    h[25:27] = (0xBBBB).to_bytes(2, "little")
    h[27], h[28], h[29] = 1, 1, 1
    return h


def check_snapshot(m, pc):
    c = m.cpu
    assert (c.pc, c.sp) == (pc, 0xF000)
    assert (c.a, c.f, c.bc, c.hl, c.de) == (0x12, 0x44, 0x3456, 0x789A, 0xBCDE)
    assert (c.alt_bc, c.alt_de, c.alt_hl, c.alt_a, c.alt_f) == (0x1122, 0x3344, 0x5566, 0x77, 0x88)
    assert (c.ix, c.iy, c.i) == (0xBBBB, 0xAAAA, 0x3F)
    assert c.iff1 and c.iff2
    assert m.peek(0x4000, 3) == b"\xed\xed\xed"
    assert m.peek(0x8000, 16) == bytes(range(16))
    assert m.peek(0x9000, 40) == bytes([0x55]) * 40
    assert m.peek(0xFFFF, 1) == b"\x99"


@needs_rom
def test_z80_v1_compressed(tmp_path):
    f = tmp_path / "s.z80"
    f.write_bytes(bytes(z80_regs(0x8123)[:12]) + b"\x21" + bytes(z80_regs(0x8123)[13:])
                  + rle(snap_memory()) + b"\x00\xed\xed\x00")
    m = fresh()
    m.load_z80(f)
    check_snapshot(m, 0x8123)
    assert m.cpu.r & 0x80


@needs_rom
def test_z80_v1_uncompressed(tmp_path):
    f = tmp_path / "s.z80"
    f.write_bytes(bytes(z80_regs(0x8123)) + snap_memory())
    m = fresh()
    m.load_z80(f)
    check_snapshot(m, 0x8123)


@needs_rom
def test_z80_v3(tmp_path):
    mem = snap_memory()
    ext = bytearray(54)
    ext[0:2] = (0x8456).to_bytes(2, "little")       # PC at file offset 32
    ext[2] = 0                                      # hardware mode: 48K
    body = bytearray()
    for page, base in ((8, 0x4000), (4, 0x8000), (5, 0xC000)):
        chunk = mem[base - 0x4000:base - 0x4000 + 0x4000]
        if page == 4:
            body += (0xFFFF).to_bytes(2, "little") + bytes([page]) + chunk
        else:
            comp = rle(chunk)
            body += len(comp).to_bytes(2, "little") + bytes([page]) + comp
    f = tmp_path / "s.z80"
    f.write_bytes(bytes(z80_regs(0)) + (54).to_bytes(2, "little") + bytes(ext) + bytes(body))
    m = fresh()
    m.load_z80(f)
    check_snapshot(m, 0x8456)


@needs_rom
def test_z80_128k_rejected(tmp_path):
    ext = bytearray(54)
    ext[2] = 4
    f = tmp_path / "s.z80"
    f.write_bytes(bytes(z80_regs(0)) + (54).to_bytes(2, "little") + bytes(ext))
    with pytest.raises(ValueError):
        fresh().load_z80(f)


# Currah unit

WS_FLAGS = 0xFF57
WS_PTR = 0xFF54


def with_unit():
    return ZX48(ROM_PATH.read_bytes(), CURRAH_PATH.read_bytes())


def row_pixels(m, row):
    """The 256 bitmap bytes of a character row."""
    return b"".join(m.peek(0x4000 + ((row & 0x18) << 8) + ((row & 7) << 5) + (k << 8), 32)
                    for k in range(8))


def test_durations_table():
    t = durations()
    assert len(t) == 64
    assert t[0x18][:2] == (4, 4)


@needs_currah
def test_unit_init_lowers_ramtop():
    m = with_unit()
    m.cpu.pc = 0
    for _ in range(200):                            # the frame of the init
        m.run_frames(1)
        if int.from_bytes(m.peek(RAMTOP, 2), "little") == 0xFE57:
            break
    assert m.peek(WS_FLAGS, 1)[0] == 0x82
    assert int.from_bytes(m.peek(WS_PTR, 2), "little") == 0xFF51
    before = row_pixels(m, 0)
    m.run_frames(20)
    assert int.from_bytes(m.peek(RAMTOP, 2), "little") == 0xFE57
    assert m.peek(WS_FLAGS, 1)[0] == 0x02           # bit 7 cleared once the message is shown
    assert int.from_bytes(m.peek(WS_PTR, 2), "little") == 0xFF51
    after = row_pixels(m, 0)                        # the message row
    assert after != before and any(after)


@needs_currah
def test_unit_hides_spectrum_rom():
    m = with_unit()
    run_code(m, bytes([0x3A, 0x38, 0x00,            # LD A,(0x0038): page in
                       0x3A, 0x00, 0x20,            # LD A,(0x2000)
                       0x32, 0x00, 0x90,            # LD (0x9000),A
                       0x3A, 0x00, 0x10,            # LD A,(0x1000)
                       0x32, 0x01, 0x90,            # LD (0x9001),A
                       0x76]))                      # HALT
    assert m.peek(0x9000, 1)[0] == 0xFF
    assert m.peek(0x9001, 1)[0] == 0xFE


@needs_currah
def test_unit_rom_mirrors_every_2k():
    m = with_unit()
    run_code(m, bytes([0x3A, 0x38, 0x00,            # LD A,(0x0038): page in
                       0x3A, 0x10, 0x00,            # LD A,(0x0010)
                       0x32, 0x00, 0x90,            # LD (0x9000),A
                       0x3A, 0x10, 0x08,            # LD A,(0x0810)
                       0x32, 0x01, 0x90,            # LD (0x9001),A
                       0x76]))
    want = CURRAH_PATH.read_bytes()[0x10]
    assert m.peek(0x9000, 1)[0] == want
    assert m.peek(0x9001, 1)[0] == want


@needs_currah
def test_unit_toggles_on_write_and_port():
    m = with_unit()
    run_code(m, bytes([0x32, 0x38, 0x00,            # LD (0x0038),A: page in
                       0x3A, 0x00, 0x20,            # LD A,(0x2000)
                       0x32, 0x00, 0x90,            # LD (0x9000),A
                       0x76]))
    assert m.peek(0x9000, 1)[0] == 0xFF
    m = with_unit()
    run_code(m, bytes([0x01, 0x38, 0x00,            # LD BC,0x0038
                       0xED, 0x78,                  # IN A,(C): page in
                       0x3A, 0x00, 0x20,            # LD A,(0x2000)
                       0x32, 0x00, 0x90,            # LD (0x9000),A
                       0x76]))
    assert m.peek(0x9000, 1)[0] == 0xFF


@needs_currah
def test_unit_latch_persists():
    m = with_unit()
    run_code(m, bytes([0x3A, 0x38, 0x00,            # LD A,(0x0038): page in
                       0x32, 0x01, 0x30,            # LD (0x3001),A: high clock
                       0x3E, 0x18,                  # LD A,0x18
                       0x32, 0x00, 0x10,            # LD (0x1000),A
                       0x32, 0x00, 0x10,            # LD (0x1000),A
                       0x76]))
    assert [(c, h) for _, c, h in m.unit_speech] == [(0x18, 1), (0x18, 1)]


@needs_currah
def test_idle_pa1_not_logged():
    code = bytes([0x3A, 0x38, 0x00,                 # LD A,(0x0038): page in
                  0xAF,                             # XOR A
                  0x32, 0x00, 0x10,                 # LD (0x1000),A: code 0
                  0x76])
    m = with_unit()
    m.poke(WS_PTR, b"\x51")
    run_code(m, code)
    assert m.unit_speech == []
    m = with_unit()
    m.poke(WS_PTR, b"\x50")
    run_code(m, code)
    assert [c for _, c, _ in m.unit_speech] == [0]


@needs_currah
def test_unit_write_decode():
    m = with_unit()
    m.poke(0x8000, bytes([0x3A, 0x38, 0x00,          # LD A,(0x0038): page in
                          0x32, 0x01, 0x30,          # LD (0x3001),A: high clock
                          0x3E, 0x58,                # LD A,0x58
                          0x32, 0x00, 0x10,          # LD (0x1000),A
                          0x3A, 0x00, 0x10,          # 0x800B: LD A,(0x1000)
                          0x1F,                      # RRA
                          0x38, 0xFA,                # JR C,0x800B
                          0x18, 0xFE]))              # 0x8011: JR 0x8011
    m.cpu.pc = 0x8000
    m.cpu.iff1 = m.cpu.iff2 = False
    assert m.run_until(0x8011, 10)
    assert len(m.unit_speech) == 1
    frame, code, high = m.unit_speech[0]
    assert (code, high) == (0x18, 1)
    clear = (frame - 1) * T_PER_FRAME + durations()[0x18][3] * T_PER_FRAME / 20
    assert clear <= m._t <= clear + 50, (m._t, clear)


@needs_currah
def test_unit_rom_trap_only_with_spectrum_rom():
    m = with_unit()
    hits = []
    m._traps[0x0556] = lambda: hits.append(m.cpu.pc)
    m.cpu.set_breakpoint(0x0556)
    run_code(m, bytes([0x3A, 0x38, 0x00, 0x76]))     # LD A,(0x0038) ; HALT: page in
    m.cpu.pc = 0x0556
    m.cpu.halted = False
    m._chunk(4)
    assert not hits and m.cpu.pc != 0x0556
    run_code(m, bytes([0x3A, 0x38, 0x00, 0x76]))     # page out
    m.cpu.pc = 0x0556
    m.cpu.halted = False
    m._chunk(4)
    assert hits == [0x0556]


@needs_currah
def test_unit_speaks_s():
    m = with_unit()
    m.boot()
    m.set_program(program([(10, 'LET s$="HELLO"'), (20, "PAUSE 200")]))
    m.press(m.frames + 3, "R")
    m.press(m.frames + 15, "ENTER")
    m.run_frames(200)
    assert m.unit_speech and m.unit_speech[-1][1] == 0, m.unit_speech
    assert m.get_var("s$").startswith("*")
