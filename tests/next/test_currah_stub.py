# SPDX-License-Identifier: MIT
"""Currah stand-in ROM stub (build\\currah\\stub.bin) and the patch script scripts/currah_rom.py."""
import subprocess
import sys

import pytest

import localenv
from currah_standin import (BODY_BIN, INC, NR_ALT, NR_DATA, NR_SELECT, SCRIPT, STUB_BIN, currah_rom,
                            nextreg, standin_rom, standin_zx48)

ROM_PATH = localenv.zx48_rom()
USR0_PATH = localenv.usr0_bin()

pytestmark = pytest.mark.skipif(not ROM_PATH.exists(), reason="48K ROM not found: set NEXTZXOS_DIR or ZX48_ROM")
needs_usr0 = pytest.mark.skipif(not USR0_PATH.exists(), reason="usr0.bin not found: set NEXTZXOS_DIR or USR0_BIN")

CUR_PAGE = INC["CUR_PAGE"]
CUR_HAND = INC["CUR_HAND"]
CUR_INT = INC["CUR_INT"]
ROM_HOOK = INC["ROM_HOOK"]
ROM_FREE_END = INC["ROM_FREE_END"]
USR0_JP = INC["USR0_JP"]
BODY_ARMED = INC["BODY_ARMED"]
WS_FLAGS = INC["WS_FLAGS"]
WS_PTR = INC["WS_PTR"]
WS_HEAD = INC["WS_HEAD"]
NEW_RAMTOP = INC["NEW_RAMTOP"]

BODY_PAGE = 40
NR_MMU0 = 0x50

LAST_K = 23560
ERR_SP = 23613
RAMTOP = 23730
LD_BYTES = 0x0556
GAME = 0x8000
GAME_SEL = 0x7F                 # the game's port 0x243B selection


def w16(m, addr):
    return int.from_bytes(m.peek(addr, 2), "little")


def mmu0_writes(m):
    """Values written to NR 0x50, from the port log."""
    sel, out = None, []
    for port, value, _ in m.port_log:
        if port == NR_SELECT:
            sel = value
        elif port == NR_DATA and sel == NR_MMU0:
            out.append(value)
    return out


def test_patch_refuses_non_stock(tmp_path):
    rom = bytearray(ROM_PATH.read_bytes())
    rom[0x1000] ^= 0x01
    with pytest.raises(ValueError, match="CRC"):
        currah_rom.patch(bytes(rom), STUB_BIN.read_bytes())
    src = tmp_path / "48.rom"
    src.write_bytes(rom)
    out = tmp_path / "out.rom"
    p = subprocess.run([sys.executable, str(SCRIPT), str(src), str(STUB_BIN), str(out)],
                       capture_output=True, text=True)
    assert p.returncode == 1
    assert "CRC" in p.stderr
    assert not out.exists()


def test_patch_refuses_used_free_area():
    rom = ROM_PATH.read_bytes()
    stub = STUB_BIN.read_bytes()
    with pytest.raises(ValueError, match="free area"):
        currah_rom.patch(currah_rom.patch(rom, stub), stub)
    with pytest.raises(ValueError, match="0x3D00"):
        currah_rom.patch(rom, bytes(ROM_FREE_END - CUR_PAGE + 1))


def test_patch_layout(tmp_path):
    rom = ROM_PATH.read_bytes()
    stub = STUB_BIN.read_bytes()
    image = currah_rom.patch(rom, stub)
    assert len(image) == len(rom)
    end = CUR_PAGE + len(stub)
    changed = {i for i in range(len(rom)) if image[i] != rom[i]}
    assert changed <= {ROM_HOOK, ROM_HOOK + 1} | set(range(CUR_PAGE, end))
    assert image[CUR_PAGE:end] == stub
    assert image[ROM_HOOK:ROM_HOOK + 2] == CUR_INT.to_bytes(2, "little")
    assert image[CUR_PAGE] == 0
    out = tmp_path / "out.rom"
    p = subprocess.run([sys.executable, str(SCRIPT), str(ROM_PATH), str(STUB_BIN), str(out)],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert out.read_bytes() == image


def test_unarmed_image_never_maps():
    m = standin_zx48(ROM_PATH.read_bytes(), 0, body=False)
    m.boot()
    m.poke(LAST_K, b"\x00")
    m.press(m.frames + 2, "ENTER")
    m.run_frames(10)
    assert m.peek(LAST_K, 1)[0] == 0x0D
    assert m.frames >= 100
    assert mmu0_writes(m) == []


def test_armed_preserves_registers():
    m = standin_zx48(ROM_PATH.read_bytes(), BODY_PAGE, body=True)
    m.pages[BODY_PAGE][BODY_ARMED] = 1
    m.boot()
    m.poke(RAMTOP, NEW_RAMTOP.to_bytes(2, "little"))
    m.poke(NEW_RAMTOP, b"\x3e")
    m.poke(WS_HEAD, bytes([0, 0, 0, 0x51, 0xFF, 0, 0x02]))
    m.poke(GAME, bytes([0xFB, 0x76, 0x18, 0xFD]))               # EI ; loop: HALT ; JR loop
    cpu = m.cpu
    values = {"ix": 0x1234, "iy": 0x5C3A, "alt_a": 0x5A, "alt_f": 0xA5, "alt_bc": 0x1122,
              "alt_de": 0x3344, "alt_hl": 0x5566}
    for r, v in values.items():
        setattr(cpu, r, v)
    cpu.sp, cpu.pc, cpu.halted = GAME, GAME, False
    m._port_out(NR_SELECT, GAME_SEL)
    m.port_log.clear()
    for _ in range(50):
        m.run_frames(1)
        assert {r: getattr(cpu, r) for r in values} == values
        assert m.nr[NR_MMU0] == 0xFF and m.mmu[0] == 0xFF
        assert m.nr_select == GAME_SEL
    assert mmu0_writes(m).count(BODY_PAGE) == 50


@needs_usr0
def test_handover_after_usr0():
    m = standin_zx48(ROM_PATH.read_bytes(), BODY_PAGE, body=True)
    m.boot()
    m.poke(61440, USR0_PATH.read_bytes())
    m.poke(61440, b"\x00")
    assert m.peek(USR0_JP, 1) == b"\xc3"
    m.poke(USR0_JP + 1, CUR_HAND.to_bytes(2, "little"))
    m.cpu.pc = 61441
    m.cpu.halted = False
    assert m.run_until(LD_BYTES, 20)
    assert w16(m, RAMTOP) == NEW_RAMTOP
    assert m.peek(NEW_RAMTOP, 1)[0] == 0x3E
    assert m.peek(WS_FLAGS, 1)[0] == 0x02
    assert m.peek(WS_FLAGS - 1, 1)[0] == 0
    assert w16(m, WS_PTR) == WS_HEAD
    assert m.peek(WS_HEAD + 1, 2) == b"\x00\x00"
    assert m.pages[BODY_PAGE][BODY_ARMED] == 1
    assert m.nr[NR_MMU0] == 0xFF and m.mmu[0] == 0xFF
    assert w16(m, ERR_SP) == 0xFE54
    assert w16(m, 0xFE54) == 0x1303
