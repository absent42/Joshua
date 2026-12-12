# SPDX-License-Identifier: MIT
"""Currah stand-in launcher: the alt ROM writer (build\\currah\\writer.bin), the CURRAH dot
(build\\currah\\CURRAH, run from the packed file) and the launcher text next/currah/currah.txt."""
import re
from collections import defaultdict

import pytest

import localenv
import libhelp
from currah_standin import (BODY_BIN, CUR_PAGE, INC, NR_ALT, NR_DATA, NR_SELECT, STUB_BIN, currah_rom,
                            nextreg, standin_rom)
from harness import PORT_NR_DATA, PORT_UART_TX, NextMachine
from libhelp import P, ROOT, PiModel, dot_message, frame_req, sent_bytes
from zx48 import ZX48

ROM_PATH = localenv.zx48_rom()
USR0_PATH = localenv.usr0_bin()

CUR_HAND = INC["CUR_HAND"]
USR0_JP = INC["USR0_JP"]

WRITER_BIN = ROOT / "build" / "currah" / "writer.bin"
CURRAH_BIN = ROOT / "build" / "currah" / "CURRAH"     # build\CURRAH would be the build\currah folder
LAUNCHER = ROOT / "next" / "currah" / "currah.txt"

WR_ORG = INC["WR_ORG"]
WR_PAGE = INC["WR_PAGE"]
WR_IMAGE = INC["WR_IMAGE"]
DOT_STATUS = INC.get("DOT_STATUS")
STATUS_MARK = 0xA5
FAIL_CODES = {"CURRAH file too short": 1, "Pi not found": 2, "Speech daemon not running": 3,
              "Engine not installed": 4, "ROM not installed": 5, "Not accepted by engine": 6,
              "Link lost": 7, "Pi lacks the AL2 or Currah ROM": 8, "No free 8K page": 9,
              "48.rom not found": 11, "48.rom is not the stock ROM": 12,
              "CURRAH and currah.bas differ": 13, "Speed differs: switch off/on": 14}
FAIL_ESX = 10
ROM_MISSING, ROM_NOT_STOCK, VERSION_DIFFER = (
    "48.rom not found", "48.rom is not the stock ROM", "CURRAH and currah.bas differ")

USR0_BASE = 61440
USR0_SIG = 61685
ALT_STOCK = 0xA0                # NR 0x8C in NextZXOS 48K mode: stock 48.rom in the alt ROM
ALT_READ = 0xB0
SEL_BASIC = 36                  # OUT 9275,36 before the USR
ERR_NR = 23610                  # IY in BASIC
PAGE = 40
SP = 0x8000

DOT_ORG = 0x2000
DOT_ARGS = 0x9000
NR_MMU7 = 0x57
SLOT7 = 0xE000
SLOT7_MARK_AT = 0xFFFC          # above the writer and image read to WR_ORG
SLOT7_MARK = b"\x5a\xa5\x3c\xc3"
RAMTOP = 23730
CLEAR_TOP = WR_ORG - 1          # CLEAR 44543
CF_BODY, CF_WRITER, CF_STUB = INC["CF_BODY"], INC["CF_WRITER"], INC.get("CF_STUB")
ROM_SIZE = 16384
CURRAH_VERSION = re.search(r'CURRAH_VERSION: defm "([^"]+)"', (ROOT / "next" / "dot" / "currah.asm").read_text()).group(1)
LAUNCH_ARGS = b"-v %s\x0d" % CURRAH_VERSION.encode()
CHECK_ARGS = b"-c\x0d"
NO_ARGS = b"\x0d"
BASIC_RAMTOP = 0xFF57           # NextBASIC default, no CLEAR

M_TAPEIN, M_P3DOS, M_GETHANDLE = 0x8B, 0x94, 0x8D
F_OPEN, F_CLOSE, F_READ, F_SEEK = 0x9A, 0x9B, 0x9D, 0x9F
OWN_HANDLE = 9
ROM_HANDLE = 10
ROM_NAME = b"c:/machines/next/48.rom"
ESX_MODE_READ = 0x01
STOCK = object()                # run_dot: serve the stock 48.rom
OWN_START = CF_BODY + 37        # handle position on entry, not a part boundary
ESX_ENOENT = 5
IDE_BANK = 0x01BD
RC_BANK_ALLOC, RC_BANK_FREE = 1, 3
RC_INUSE = 0x2D                 # any +3DOS error code
READ_ERR = 6                    # any esxDOS error code
DOT_SEL = 0x7F                  # port 0x243B selection when the dot starts
FEATURES_OK = P["JP_ROM_AL2"] | P["JP_ROM_CURRAH"]

HELLO, SELECT, VOICE, BYE, SPEAK = (P["JP_CMD_" + c] for c in ("HELLO", "SELECT", "VOICE", "BYE", "SPEAK"))
APPEND = P["JP_CMD_APPEND"]
GREETING = b"gr(ee)ti(ng)z"

needs_rom = pytest.mark.skipif(not ROM_PATH.exists(), reason="48K ROM not found: set NEXTZXOS_DIR or ZX48_ROM")
needs_usr0 = pytest.mark.skipif(not USR0_PATH.exists(), reason="usr0.bin not found: set NEXTZXOS_DIR or USR0_BIN")


# writer

def writer_machine(page, alter_usr0=False):
    """ZX48 as the launcher leaves it at USR 44544: writer and image at WR_ORG, usr0.bin at 61440."""
    rom = ROM_PATH.read_bytes()
    m = ZX48(rom)
    nextreg(m, NR_ALT, ALT_STOCK)
    image = currah_rom.patch(rom, STUB_BIN.read_bytes())
    m.poke(WR_ORG, WRITER_BIN.read_bytes().ljust(WR_IMAGE - WR_ORG, b"\x00") + image)
    m.poke(WR_PAGE, bytes([page]))
    usr0 = bytearray(USR0_PATH.read_bytes())
    if alter_usr0:
        usr0[USR0_SIG - USR0_BASE + 1] ^= 0x01
    m.poke(USR0_BASE, bytes(usr0))
    m._port_out(NR_SELECT, SEL_BASIC)
    m.port_log.clear()
    return m


def nr_writes(m):
    return [v for p, v, _ in m.port_log if p == NR_DATA]


@needs_rom
@needs_usr0
def test_writer_refuses_usr0():
    m = writer_machine(PAGE, alter_usr0=True)
    r = m.call(WR_ORG, sp=SP)
    assert r.bc == 1
    assert m.nr[NR_ALT] == ALT_STOCK and nr_writes(m) == []
    assert m.alt == bytearray(ROM_PATH.read_bytes())


@needs_rom
@needs_usr0
def test_writer_refuses_no_page():
    m = writer_machine(0)
    r = m.call(WR_ORG, sp=SP)
    assert r.bc == 2
    assert m.nr[NR_ALT] == ALT_STOCK and nr_writes(m) == []


def nr_iff(m):
    """Logs (port, value, IFF1) at each port 0x243B/0x253B write; returns the log."""
    log = []

    def out(port, value):
        if port in (NR_SELECT, NR_DATA):
            log.append((port, value, m.cpu.iff1))
        m._port_out(port, value)

    m.cpu.set_output_callback(out)
    return log


@needs_rom
@needs_usr0
def test_writer_writes_and_jumps():
    m = writer_machine(PAGE)
    cpu = m.cpu
    m._set_im(1)
    cpu.pc, cpu.sp, cpu.iy = WR_ORG, SP, ERR_NR    # USR from BASIC: IM 1, interrupts on
    cpu.iff1 = cpu.iff2 = True
    cpu.halted = False
    log = nr_iff(m)
    assert m.run_until(USR0_BASE + 1, 10)
    assert log and not any(iff for _, _, iff in log)
    assert bytes(m.alt) == standin_rom(ROM_PATH.read_bytes(), PAGE)
    assert m.alt[CUR_PAGE] == PAGE
    assert m.nr[NR_ALT] == ALT_READ
    assert m.peek(USR0_JP, 3) == b"\xc3" + CUR_HAND.to_bytes(2, "little")
    assert m.nr_select == SEL_BASIC
    assert m.nr[0x50] == 0xFF and m.nr[0x51] == 0xFF
    assert m.peek(CUR_PAGE, 1)[0] == PAGE


# CURRAH dot

class DotMachine(NextMachine):
    """NextMachine with NR 0x57 mapping 8K pages into slot 7."""

    def __init__(self):
        super().__init__()
        self.pages = defaultdict(lambda: bytearray(0x2000))
        self.nr[NR_MMU7] = 1

    def _port_out(self, port, value):
        old = self.nr[NR_MMU7]
        super()._port_out(port, value)
        if port == PORT_NR_DATA and self.nr_select == NR_MMU7:
            self.pages[old][:] = self.peek(SLOT7, 0x2000)
            self.poke(SLOT7, bytes(self.pages[value]))


def mmu7_window_iff(log):
    """IFF1 at each port 0x243B/0x253B write from a selection of NR 0x57 to the next other selection."""
    out, inside = [], False
    for port, value, iff in log:
        if port == NR_SELECT and value == NR_MMU7:
            inside = True
        if inside:
            out.append(iff)
            if port == NR_SELECT and value != NR_MMU7:
                inside = False
    return out


def os_calls(m, page_ok=True):
    """M_TAPEIN and M_P3DOS handlers; returns their call logs and the pages held."""
    log = {"tapein": [], "p3dos": [], "held": []}

    def tapein(mm):
        log["tapein"].append((mm.cpu.bc >> 8, mm.cpu.a))
        mm.cpu.a, mm.carry = 0, False

    def p3dos(mm):
        cpu = mm.cpu
        reason = cpu.alt_hl & 0xFF
        log["p3dos"].append((cpu.de, cpu.bc & 0xFF, cpu.alt_hl >> 8, reason))
        cpu.bc, cpu.hl = 0x1111, 0x2222
        if reason == RC_BANK_FREE:
            log["held"].remove(cpu.alt_de & 0xFF)
            cpu.de, mm.carry = 0x4444, True
        elif page_ok:
            log["held"].append(PAGE)
            cpu.de, mm.carry = PAGE, True
        else:
            cpu.de, cpu.a, mm.carry = 0x3333, RC_INUSE, False

    m.esxdos.update({M_TAPEIN: tapein, M_P3DOS: p3dos})
    return log


def c_string(m, addr):
    out = bytearray()
    while (c := m.peek(addr + len(out), 1)[0]) != 0 and len(out) < 256:
        out.append(c)
    return bytes(out)


def serve_own(m, data, rom=None):
    """esxDOS handlers serving data as the dot's own open file and rom as c:/machines/next/48.rom
    (absent when None); returns a log of calls. Any other F_OPEN fails and is logged in "open"."""
    log = {"open": None, "gethandle": 0, "seeks": [], "reads": [], "closed": 0, "pos": OWN_START,
           "rom_open": [], "rom_reads": [], "rom_closed": 0, "rom_pos": 0}

    def f_open(mm):
        name = c_string(mm, mm.cpu.hl)
        if name == ROM_NAME and rom is not None:
            log["rom_open"].append((mm.cpu.a, mm.cpu.bc >> 8))
            log["rom_pos"] = 0
            mm.cpu.a, mm.carry = ROM_HANDLE, False
            return
        log["open"] = (mm.cpu.a, mm.cpu.bc >> 8, name)
        mm.cpu.a, mm.carry = ESX_ENOENT, True

    def gethandle(mm):
        log["gethandle"] += 1
        mm.cpu.a, mm.carry = OWN_HANDLE, False

    def f_seek(mm):
        assert mm.cpu.a == OWN_HANDLE
        offset, mode = (mm.cpu.bc << 16) | mm.cpu.de, mm.cpu.hl & 0xFF
        log["seeks"].append((offset, mode))
        if mode == 0:
            log["pos"] = min(offset, len(data))     # past the end: file size, no error
        mm.cpu.bc, mm.cpu.de = log["pos"] >> 16, log["pos"] & 0xFFFF
        mm.carry = False

    def f_read(mm):
        if mm.cpu.a == ROM_HANDLE:
            src, pos, reads = rom, "rom_pos", "rom_reads"
        else:
            assert mm.cpu.a == OWN_HANDLE
            src, pos, reads = data, "pos", "reads"
        log[reads].append((log[pos], mm.cpu.hl, mm.cpu.bc))
        chunk = src[log[pos]:log[pos] + mm.cpu.bc]
        mm.poke(mm.cpu.hl, chunk)
        log[pos] += len(chunk)
        mm.cpu.bc = mm.cpu.de = len(chunk)
        mm.cpu.hl = mm.cpu.hl + len(chunk)
        mm.carry = False

    def f_close(mm):
        if mm.cpu.a == ROM_HANDLE:
            log["rom_closed"] += 1
        else:
            assert mm.cpu.a == OWN_HANDLE
            log["closed"] += 1
        mm.cpu.a, mm.carry = 0, False

    m.esxdos.update({F_OPEN: f_open, M_GETHANDLE: gethandle, F_SEEK: f_seek, F_READ: f_read,
                     F_CLOSE: f_close})
    return log


def packed_currah():
    """The CURRAH file built from the dot, body, writer and stub."""
    return currah_rom.pack(CURRAH_BIN.read_bytes(), BODY_BIN.read_bytes(), WRITER_BIN.read_bytes(),
                           STUB_BIN.read_bytes())


def altered_rom():
    rom = bytearray(ROM_PATH.read_bytes())
    rom[0x1234] ^= 0x01
    return bytes(rom)


def run_dot(monkeypatch, features=FEATURES_OK, page_ok=True, read_error=False, cut=None,
            ramtop=CLEAR_TOP, seek_error=False, wr_page=0, pi=True, daemon=True, rom=STOCK,
            args=LAUNCH_ARGS, rom_read_error=False, setting_status=None, job_status=()):
    """Runs the dot from the packed file. args None enters with HL = 0. m.high is memory from
    WR_ORG to the top before the run. The requests returned leave out HELLO; the Pi model is m.pi."""
    packed = packed_currah()
    if rom is STOCK:
        rom = ROM_PATH.read_bytes()
    m = DotMachine()
    m.poke(DOT_ORG, packed[:CF_BODY])           # NextZXOS loads the first 8K
    m.trap_nextreg_in(DOT_ORG, CF_BODY)
    m.poke(SLOT7_MARK_AT, SLOT7_MARK)
    m.poke(WR_PAGE, bytes([wr_page]))
    m.poke(DOT_STATUS, bytes([STATUS_MARK]))
    m.poke(RAMTOP, ramtop.to_bytes(2, "little"))
    m.pi = PiModel(m, present=pi, daemon=daemon)
    m.pi.hello = bytes([2, 0, 5, 0x19, 16, features])
    m.pi.setting_status = dict(setting_status or {})
    m.pi.job_status = list(job_status)
    files = serve_own(m, packed[:cut], rom)
    files["data"] = packed
    good_read = m.esxdos[F_READ]
    if read_error or rom_read_error:
        def bad_read(mm):
            if (mm.cpu.a == ROM_HANDLE) != rom_read_error:
                return good_read(mm)
            mm.cpu.a, mm.carry = READ_ERR, True
        m.esxdos[F_READ] = bad_read
    if seek_error:
        def bad_seek(mm):
            mm.cpu.a, mm.carry = READ_ERR, True
        m.esxdos[F_SEEK] = bad_seek
    calls = os_calls(m, page_ok)
    if args is not None:
        m.poke(DOT_ARGS, args)
    m.nr_select = DOT_SEL
    m.cpu.iff1 = m.cpu.iff2 = True
    m.nr_log = nr_iff(m)
    m.high = m.peek(WR_ORG, 0x10000 - WR_ORG)
    regs = m.call(DOT_ORG, hl=0 if args is None else DOT_ARGS, sp=SP, max_ms=20000)
    reqs = [r for r in m.pi.reqs if r.cmd != HELLO]
    return m, regs, reqs, files, calls, BODY_BIN.read_bytes()


@needs_rom
def test_dot_sets_up(monkeypatch):
    m, regs, reqs, files, calls, body = run_dot(monkeypatch)
    assert not regs.carry, dot_message(m, regs)
    assert files["rom_open"] and all(mode == ESX_MODE_READ for _, mode in files["rom_open"])
    assert len(files["rom_open"]) == 1 and files["rom_closed"] == 1
    assert m.peek(WR_IMAGE, ROM_SIZE) == currah_rom.patch(ROM_PATH.read_bytes(), STUB_BIN.read_bytes())
    assert m.nr_select == DOT_SEL and m.cpu.iff1 and m.cpu.iff2
    window = mmu7_window_iff(m.nr_log)
    assert window and not any(window)
    assert [(q.cmd, q.payload) for q in reqs] == [(SELECT, bytes([P["JP_ENG_SP0256"]])), (VOICE, b"currah"),
                                                (APPEND, b"\x00\x00" + GREETING), (SPEAK, b"")]
    assert m.pi.spoken == [(SPEAK, GREETING)]
    assert sent_bytes(m).endswith(frame_req(HELLO, bytes([2, 0, 0, 6]), seq=1) + frame_req(SELECT, b"\x03", seq=2)
                                  + frame_req(VOICE, b"currah", seq=3)
                                  + frame_req(APPEND, b"\x00\x00" + GREETING, seq=4)
                                  + frame_req(SPEAK, seq=5))
    assert calls["tapein"] == [(6, 0)]
    assert calls["p3dos"] == [(IDE_BANK, 7, 0, 1)]
    assert files["open"] is None and files["gethandle"] == 1
    assert files["seeks"] == [(CF_BODY, 0), (CF_WRITER, 0)]
    assert files["closed"] == 1
    assert len(body) > 512
    assert bytes(m.pages[PAGE][:len(body)]) == body
    expect = bytearray(files["data"][CF_WRITER:CF_STUB])
    expect[WR_PAGE - WR_ORG] = PAGE                 # poked after the read
    assert m.peek(WR_ORG, WR_IMAGE - WR_ORG) == bytes(expect)
    assert m.peek(WR_PAGE, 1)[0] == PAGE
    assert m.peek(DOT_STATUS, 1)[0] == STATUS_MARK
    assert m.nr[NR_MMU7] == 1 and m.peek(SLOT7_MARK_AT, 4) == SLOT7_MARK
    assert BYE not in [q.cmd for q in reqs]
    assert m.pi.cmdlines == [b"joshua link 255\n"] and [q.cmd for q in m.pi.reqs] == [HELLO, SELECT, VOICE, APPEND, SPEAK]


def test_dot_fail_codes():
    """The launcher's failure code sits in the byte before each message the dot can give."""
    dot = CURRAH_BIN.read_bytes()[:CF_BODY]
    for text, code in FAIL_CODES.items():
        at = dot.find(text[:-1].encode() + bytes([ord(text[-1]) | 0x80]))
        assert at > 0 and dot[at - 1] == code, text
    assert WR_IMAGE + ROM_SIZE <= DOT_STATUS < USR0_BASE


@needs_rom
def test_dot_no_pi_status(monkeypatch):
    m, regs, *_ = run_dot(monkeypatch, pi=False)
    assert dot_message(m, regs) == "Pi not found"
    assert m.peek(DOT_STATUS, 1)[0] == 2
    first = next(t for port, _, t in m.port_log if port == PORT_UART_TX)
    assert m.now_ms - first < 3500 and m.pi.cmdlines == [b"joshua link 255\n"]


@needs_rom
def test_dot_no_daemon_status(monkeypatch):
    m, regs, *_ = run_dot(monkeypatch, daemon=False)
    assert dot_message(m, regs) == "Speech daemon not running"
    assert m.peek(DOT_STATUS, 1)[0] == 3


@needs_rom
def test_dot_needs_roms(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, features=P["JP_ROM_AL2"])
    assert dot_message(m, regs) == "Pi lacks the AL2 or Currah ROM"
    assert [q.cmd for q in reqs] == [BYE] and calls == {"tapein": [], "p3dos": [], "held": []}
    assert files["open"] is None and files["gethandle"] == 0
    assert m.peek(WR_PAGE, 1)[0] == 0
    assert m.peek(DOT_STATUS, 1)[0] == 8


@needs_rom
def test_dot_refused_voice_closes(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, setting_status={VOICE: P["JP_ST_NOROM"]})
    assert dot_message(m, regs) == "ROM not installed"
    assert [q.cmd for q in reqs] == [SELECT, VOICE, BYE] and calls["p3dos"] == []
    assert m.peek(WR_PAGE, 1)[0] == 0


@needs_rom
def test_dot_refused_greeting_closes(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch)
    assert not regs.carry
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, job_status=[P["JP_ST_INVALID"]])
    assert dot_message(m, regs) == "Not accepted by engine"
    assert [q.cmd for q in reqs] == [SELECT, VOICE, APPEND, SPEAK, BYE]
    assert calls["p3dos"] == [(IDE_BANK, 7, 0, RC_BANK_ALLOC), (IDE_BANK, 7, 0, RC_BANK_FREE)]
    assert m.peek(WR_PAGE, 1)[0] == 0


@needs_rom
def test_dot_refused_engine_closes(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, setting_status={SELECT: P["JP_ST_NOENGINE"]})
    assert dot_message(m, regs) == "Engine not installed"
    assert [q.cmd for q in reqs] == [SELECT, BYE]


@needs_rom
def test_dot_read_error_frees_page(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, read_error=True)
    assert regs.carry and regs.a == READ_ERR
    assert reqs[-1].cmd == BYE
    assert m.peek(DOT_STATUS, 1)[0] == FAIL_ESX
    assert files["closed"] == 1
    assert calls["p3dos"] == [(IDE_BANK, 7, 0, RC_BANK_ALLOC), (IDE_BANK, 7, 0, RC_BANK_FREE)]
    assert calls["held"] == []
    assert m.peek(WR_PAGE, 1)[0] == 0


@needs_rom
def test_dot_short_file_frees_page(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, cut=0x3000)
    assert dot_message(m, regs) == "CURRAH file too short"
    assert m.peek(DOT_STATUS, 1)[0] == 1 and reqs[-1].cmd == BYE
    assert calls["p3dos"] == [(IDE_BANK, 7, 0, RC_BANK_ALLOC), (IDE_BANK, 7, 0, RC_BANK_FREE)]
    assert calls["held"] == []
    assert files["closed"] == 1
    assert m.peek(WR_PAGE, 1)[0] == 0
    assert m.peek(WR_ORG, WR_IMAGE - WR_ORG) == bytes(WR_IMAGE - WR_ORG)
    assert m.nr[NR_MMU7] == 1 and m.peek(SLOT7_MARK_AT, 4) == SLOT7_MARK


@needs_rom
def test_dot_short_file_in_tail(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, cut=CF_STUB + 0x100)
    assert dot_message(m, regs) == "CURRAH file too short"
    assert calls["p3dos"] == [(IDE_BANK, 7, 0, RC_BANK_ALLOC), (IDE_BANK, 7, 0, RC_BANK_FREE)]
    assert calls["held"] == []
    assert files["closed"] == 1
    assert m.peek(WR_PAGE, 1)[0] == 0


@needs_rom
def test_dot_short_tail_clears_wr_page(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, cut=CF_WRITER + 2, wr_page=0x5A)
    assert dot_message(m, regs) == "CURRAH file too short"
    assert calls["p3dos"] == [(IDE_BANK, 7, 0, RC_BANK_ALLOC), (IDE_BANK, 7, 0, RC_BANK_FREE)]
    assert files["closed"] == 1
    assert m.peek(WR_PAGE, 1)[0] == 0


@needs_rom
def test_dot_seek_error_frees_page(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, seek_error=True)
    assert regs.carry and regs.a == READ_ERR
    assert m.peek(DOT_STATUS, 1)[0] == FAIL_ESX
    assert calls["p3dos"] == [(IDE_BANK, 7, 0, RC_BANK_ALLOC), (IDE_BANK, 7, 0, RC_BANK_FREE)]
    assert calls["held"] == []
    assert files["closed"] == 1


@needs_rom
def test_dot_ramtop_boundary(monkeypatch):
    m, regs, *_ = run_dot(monkeypatch, ramtop=CLEAR_TOP + 1)
    assert dot_message(m, regs) == "CLEAR 44543 first"
    m, regs, *_ = run_dot(monkeypatch, ramtop=CLEAR_TOP)
    assert not regs.carry, dot_message(m, regs)


@needs_rom
def test_dot_needs_clear(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, ramtop=0xFF57)
    assert dot_message(m, regs) == "CLEAR 44543 first"
    assert sent_bytes(m) == b"" and reqs == []
    assert calls["p3dos"] == [] and files["gethandle"] == 0
    assert files["rom_open"] == [] and files["open"] is None
    assert m.peek(WR_PAGE, 1)[0] == 0
    assert m.peek(DOT_STATUS, 1)[0] == STATUS_MARK


@needs_rom
def test_dot_no_page(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, page_ok=False)
    assert dot_message(m, regs) == "No free 8K page"
    assert m.peek(DOT_STATUS, 1)[0] == 9
    assert len(calls["p3dos"]) == 1 and files["open"] is None and files["gethandle"] == 0
    assert m.peek(WR_PAGE, 1)[0] == 0
    assert [q.cmd for q in reqs] == [SELECT, VOICE, BYE]


def assert_no_setup(m, files, calls):
    """Nothing sent to the Pi, no page, own file not read."""
    assert sent_bytes(m) == b""
    assert calls == {"tapein": [], "p3dos": [], "held": []}
    assert files["gethandle"] == 0


@needs_rom
def test_dot_rom_missing(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, rom=None)
    assert dot_message(m, regs) == ROM_MISSING
    assert m.peek(DOT_STATUS, 1)[0] == 11
    assert files["open"][1:] == (ESX_MODE_READ, ROM_NAME)
    assert_no_setup(m, files, calls)


@needs_rom
def test_dot_rom_not_stock(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, rom=altered_rom())
    assert dot_message(m, regs) == ROM_NOT_STOCK
    assert m.peek(DOT_STATUS, 1)[0] == 12
    assert files["rom_closed"] == 1
    assert_no_setup(m, files, calls)


@needs_rom
def test_dot_rom_short(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, rom=ROM_PATH.read_bytes()[:ROM_SIZE - 1])
    assert dot_message(m, regs) == ROM_NOT_STOCK
    assert m.peek(DOT_STATUS, 1)[0] == 12
    assert files["rom_closed"] == 1
    assert_no_setup(m, files, calls)


@needs_rom
def test_dot_rom_read_error(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, rom_read_error=True)
    assert regs.carry and regs.a == READ_ERR
    assert m.peek(DOT_STATUS, 1)[0] == FAIL_ESX
    assert files["rom_closed"] == 1
    assert_no_setup(m, files, calls)


@needs_rom
def test_dot_version_mismatch(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, args=b"-v 0.5\x0d")
    assert dot_message(m, regs) == VERSION_DIFFER
    assert m.peek(DOT_STATUS, 1)[0] == 13
    assert files["rom_open"] == [] and files["open"] is None
    assert_no_setup(m, files, calls)


@needs_rom
def test_dot_version_missing(monkeypatch):
    for args in (NO_ARGS, None, b"-v\x0d", LAUNCH_ARGS[:-1] + b"x\x0d", b"-c " + LAUNCH_ARGS):
        m, regs, reqs, files, calls, _ = run_dot(monkeypatch, args=args)
        assert dot_message(m, regs) == VERSION_DIFFER, args
        assert m.peek(DOT_STATUS, 1)[0] == 13
        assert files["rom_open"] == [] and files["open"] is None
        assert_no_setup(m, files, calls)


@needs_rom
def test_dot_version_ends_at_colon(monkeypatch):
    m, regs, *_ = run_dot(monkeypatch, args=LAUNCH_ARGS[:-1] + b":PRINT\x0d")
    assert not regs.carry, dot_message(m, regs)


def assert_check_untouched(m, files, calls):
    """Check mode: no Pi, no page, own file not read, nothing from WR_ORG to the top written."""
    assert_no_setup(m, files, calls)
    assert m.peek(WR_ORG, 0x10000 - WR_ORG) == m.high
    assert m.peek(DOT_STATUS, 1)[0] == STATUS_MARK
    assert m.peek(RAMTOP, 2) == BASIC_RAMTOP.to_bytes(2, "little")


@needs_rom
def test_dot_check_ok(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, args=CHECK_ARGS, ramtop=BASIC_RAMTOP)
    assert not regs.carry, dot_message(m, regs)
    assert len(files["rom_open"]) == 1 and files["rom_closed"] == 1
    assert sum(bc for _, _, bc in files["rom_reads"]) >= ROM_SIZE
    assert_check_untouched(m, files, calls)


@needs_rom
def test_dot_check_not_stock(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, args=CHECK_ARGS, ramtop=BASIC_RAMTOP,
                                             rom=altered_rom())
    assert dot_message(m, regs) == ROM_NOT_STOCK
    assert files["rom_closed"] == 1
    assert_check_untouched(m, files, calls)


@needs_rom
def test_dot_check_missing(monkeypatch):
    m, regs, reqs, files, calls, _ = run_dot(monkeypatch, args=CHECK_ARGS, ramtop=BASIC_RAMTOP, rom=None)
    assert dot_message(m, regs) == ROM_MISSING
    assert_check_untouched(m, files, calls)


@needs_rom
def test_dot_check_ramtop_untouched(monkeypatch):
    for kw in ({"rom": ROM_PATH.read_bytes()[:ROM_SIZE - 1]}, {"rom_read_error": True}):
        m, regs, reqs, files, calls, _ = run_dot(monkeypatch, args=CHECK_ARGS, ramtop=BASIC_RAMTOP, **kw)
        assert regs.carry
        assert files["rom_closed"] == 1
        assert_check_untouched(m, files, calls)


# currah.txt

def test_launcher_text():
    text = LAUNCHER.read_text()
    assert "#autostart 10" in text
    assert "d$" not in text and "LOAD d$" not in text
    regs = {int(r, 16): int(v, 16) for r, v in re.findall(r"REG \$([0-9A-F]{2}),\$([0-9A-F]{2})", text)}
    assert regs == {0x82: 0xDA, 0x83: 0x3F, 0x84: 0x00, 0x85: 0x01, 0xB8: 0x00, 0xD8: 0x00}
    shown = re.findall(r'PRINT "([^"]*)"', text)
    assert all(len(s) <= 31 for s in shown), [s for s in shown if len(s) > 31]
    assert DOT_STATUS == 61439
    assert re.search(r"\n\d+ \.\./CURRAH -v %s\n\d+ ON ERROR\n" % re.escape(CURRAH_VERSION), text)    # trapping only around the dot
    handler = re.search(r"ON ERROR GO TO (\d+)\n", text).group(1)
    tail = text[text.index("\n" + handler + " "):]
    assert "ERROR TO e: IF e<>255 THEN ERROR" in tail and "PEEK 61439" in tail
    codes = {0, FAIL_ESX} | set(FAIL_CODES.values())
    assert codes == set(range(len(codes)))
    assert all(re.search(r"\bs=%d\b" % c, tail) for c in codes)
    assert tail.rstrip().endswith("PAUSE 0")                     # the program ends after the key
    steps = ["10 CLEAR 44543: POKE 61439,0", "CLS", '"Currah MicroSpeech for the Next"',
             "ON ERROR GO TO", 'LOAD "c:/nextzxos/usr0.bin" CODE 61440', "../CURRAH",
             '"Press any key to choose a file."', "PAUSE 0",
             ".browse -t TAP f$",
             'IF f$="" THEN PRINT "cancelled": STOP', ".$ tapein",
             "CLOSE #4: OPEN #4,f$",
             "INKEY$ #4+INKEY$ #4+INKEY$ #4", "CODE INKEY$ #4: CLOSE #4",
             "REG $82,$DA", "REG 8,%REG 8&@11111110", "POKE %$5B68,%PEEK $5B68|16",
             "POKE 23693,56: POKE 23624,56: CLS : RUN AT 0",
             "SPECTRUM 48: OUT 9275,36: POKE 61440,b: LET x=USR 44544",
             'IF x=1 THEN PRINT "usr0.bin not recognised"', '"no page"']
    code = "\n".join(line for line in text.splitlines() if not line.startswith("#"))
    assert 0 <= code.find("ON ERROR") < code.find('LOAD "c:/nextzxos/usr0.bin"')
    dot = code.find("../CURRAH")
    check = code.find('PRINT "usr0.bin not recognised": STOP')
    for s in ("PEEK 61693<>195", "PEEK 61694<>223", "PEEK 61695<>14"):
        assert 0 <= code.find(s) < dot, s
    assert 0 <= check < dot
    at = [code.find(s) for s in steps]
    assert -1 not in at, [s for s, i in zip(steps, at) if i < 0]
    assert at == sorted(at)
