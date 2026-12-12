# SPDX-License-Identifier: MIT
"""Reference results from the real Currah ROM running in the ZX48 harness.

Each call boots a fresh machine. The buffer is read at the write that stores the write pointer
(WS_PTR), before the drain moves anything, so the bytes are those the unit queued.
"""

import z80

import localenv
from zx48 import WS_PTR, ZX48
from zxbasic import program

ROM_PATH = localenv.zx48_rom()
CURRAH_PATH = localenv.currah_rom()

WS_HEAD = 0xFF51
LAST_K = 23560
FLAGS = 23611
MAX_FRAMES = 50
SETTLE_FRAMES = 30


class _Watch:
    """Records (frame, buffer bytes) at each write of the pointer that leaves bytes queued."""

    def __init__(self, m: ZX48):
        self.m = m
        self.events: list[tuple[int, bytes]] = []
        self._orig = m._mem_write
        m.cpu.set_write_callback(self._write)
        m.cpu.mark_addrs(WS_PTR, 2, z80.Z80Machine.WRITE_MARK)

    def _write(self, addr, value):
        self._orig(addr, value)
        if addr not in (WS_PTR, WS_PTR + 1):
            return
        raw = bytearray(self.m.peek(WS_PTR, 2))
        raw[addr - WS_PTR] = value
        ptr = int.from_bytes(raw, "little")
        if ptr < WS_HEAD:
            data = self.m.peek(ptr + 1, WS_HEAD - ptr)
            self.events.append((self.m.frame_no, bytes(reversed(data))))


def _machine() -> ZX48:
    m = ZX48(ROM_PATH.read_bytes(), CURRAH_PATH.read_bytes())
    m.boot()
    return m


def _ptr(m: ZX48) -> int:
    return int.from_bytes(m.peek(WS_PTR, 2), "little")


def _settle(m: ZX48):
    """Run until the buffer is empty."""
    for _ in range(MAX_FRAMES * 4):
        m.run_frames(SETTLE_FRAMES // 3)
        if _ptr(m) == WS_HEAD:
            return
    raise TimeoutError("buffer did not drain")


def _run_program(m: ZX48):
    m.set_program(program([(10, "PAUSE 60000")]))
    m.press(m.frames + 3, "R")
    m.press(m.frames + 15, "ENTER")
    m.run_frames(SETTLE_FRAMES)
    _settle(m)


def _set_s(m: ZX48, text: str) -> str:
    """Set s$ and run until the first character changes; returns the string."""
    m.set_var("s$", text)
    for _ in range(MAX_FRAMES):
        m.run_frames(1)
        if m.get_var("s$")[:1] != text[:1]:
            break
    return m.get_var("s$")


def parse(text: str) -> tuple[bytes, str, int | None]:
    """(buffer bytes queued, stamp, offset of the second '?' the unit wrote or None).

    text must not start with * or ?: the first character is the unit's stamp."""
    if text[:1] in ("*", "?"):
        raise ValueError("text must not start with * or ?")
    m = _machine()
    _run_program(m)
    watch = _Watch(m)
    out = _set_s(m, text)
    data = watch.events[0][1] if watch.events else b""
    bad = next((i for i in range(1, len(out)) if out[i] == "?" and text[i] != "?"), None)
    return data, out[0], bad


def _press_code(m: ZX48, code: int):
    """Present a new key in LAST K at the next interrupt."""
    def hook(machine):
        machine.frame_hooks.remove(hook)
        machine.poke(LAST_K, bytes([code]))
        machine.poke(FLAGS, bytes([machine.peek(FLAGS, 1)[0] | 0x20]))
    m.frame_hooks.append(hook)


def key(code: int) -> bytes:
    """Buffer bytes the unit queues for a key with key echo on and an empty buffer."""
    m = _machine()
    m.press(m.frames + 3, "ENTER")
    m.run_frames(SETTLE_FRAMES)
    _settle(m)
    watch = _Watch(m)
    _press_code(m, code)
    m.run_frames(5)
    return watch.events[0][1] if watch.events else b""


def key_empties_echo(code: int) -> bool:
    """Whether a key pressed while the echo of key 0x80 is queued sets the pointer to the head."""
    m = _machine()
    m.press(m.frames + 3, "ENTER")
    m.run_frames(SETTLE_FRAMES)
    _settle(m)
    _press_code(m, 0x80)
    m.run_frames(3)
    assert _ptr(m) < WS_HEAD
    stores = []
    orig = m._mem_write

    def write(addr, value):
        orig(addr, value)
        if addr == WS_PTR + 1:
            stores.append(_ptr(m))

    m.cpu.set_write_callback(write)
    m.cpu.mark_addrs(WS_PTR, 2, z80.Z80Machine.WRITE_MARK)
    _press_code(m, code)
    m.run_frames(3)
    return WS_HEAD in stores


def parses_at_command_line() -> bool:
    """Whether the unit parses an s$ set while no program runs."""
    m = _machine()
    m.set_var("s$", "HELLO")
    m.run_frames(MAX_FRAMES)
    return m.get_var("s$")[:1] == "*"


def key_echo_before_enter(enter_first: bool = False) -> bool:
    """Whether a key pressed after boot is sent to the chip; enter_first presses
    ENTER and lets the unit settle before the key."""
    m = _machine()
    if enter_first:
        m.press(m.frames + 3, "ENTER")
        m.run_frames(SETTLE_FRAMES)
        _settle(m)
    _press_code(m, ord("A"))
    m.run_frames(40)
    return any(code for _, code, _ in m.unit_speech)
