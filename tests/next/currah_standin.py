# SPDX-License-Identifier: MIT
"""Currah stand-in test helpers: the patch script, the patched image and a ZX48 reading it from
the alt ROM with the body (build\\currah\\body.bin) in its page."""
import importlib.util
from pathlib import Path

from harness import parse_sym
from zx48 import ZX48

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "currah_rom.py"
STUB_BIN = ROOT / "build" / "currah" / "stub.bin"
BODY_BIN = ROOT / "build" / "currah" / "body.bin"

_spec = importlib.util.spec_from_file_location("currah_rom", SCRIPT)
currah_rom = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(currah_rom)
INC = currah_rom.inc_values()

CUR_PAGE = INC["CUR_PAGE"]

NR_SELECT = 0x243B
NR_DATA = 0x253B
NR_ALT = 0x8C
ALT_READ = 0xB0                 # NR 0x8C after the writer: alt ROM enabled for reads


def nextreg(m, reg, value):
    m._port_out(NR_SELECT, reg)
    m._port_out(NR_DATA, value)


def standin_rom(rom: bytes, page: int) -> bytes:
    """Stock rom patched with stub.bin, page byte set as the writer does."""
    image = bytearray(currah_rom.patch(rom, STUB_BIN.read_bytes()))
    image[CUR_PAGE] = page
    return bytes(image)


def load_body(m: ZX48, page: int):
    """body.bin into `page`, its symbols into m.sym, as after its HELLO was answered (test_currah_body
    covers the HELLO)."""
    m.sym.update(parse_sym(BODY_BIN.with_suffix(".sym")))
    data = BODY_BIN.read_bytes()
    m.pages[page][:len(data)] = data
    m.pages[page][m.sym["cb_hello_due"]] = 0


def standin_zx48(rom: bytes, page: int, body: bool) -> ZX48:
    """ZX48 reading the patched image from the alt ROM; body.bin in `page` when `body`."""
    m = ZX48(rom)
    m.alt[:] = standin_rom(rom, page)
    nextreg(m, NR_ALT, ALT_READ)
    nextreg(m, 0xA0, 0x30)      # the CURRAH dot's speech_start routed the Pi UART
    if body:
        load_body(m, page)
    m.port_log.clear()
    return m
