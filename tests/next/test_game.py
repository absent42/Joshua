# SPDX-License-Identifier: MIT
"""The example game, next/examples/game.asm and game.bas: speech from the frame interrupt."""
import functools

import pytest

from boriel import needs_nextbuild, parse_map, trap_nextregs, zxbc
from harness import NextMachine
from libhelp import P, ROOT, PiModel

GAME_BIN = ROOT / "build" / "game.bin"
GAME_BAS = ROOT / "next" / "examples" / "game.bas"
SPEAK, STOP, BYE = P["JP_CMD_SPEAK"], P["JP_CMD_STOP"], P["JP_CMD_BYE"]
KEYS = {"Q": (0xFBFE, 0), "SPACE": (0x7FFE, 0), "O": (0xDFFE, 1), "P": (0xDFFE, 0)}
WORDS = {"seed"}                        # the 16-bit variables; the rest are bytes
FONT = 0x6000                           # test font: every glyph byte is its character code
PLAIN, BAT, BALL = 0x38, 0x08, 0x10     # attributes: white paper, blue paper, red paper


def _load_asm(m):
    m.load(GAME_BIN, 0x8000)
    return dict(m.sym)


@functools.cache
def _build_bas():
    binf = ROOT / "build" / "boriel" / "game.bin"
    zxbc(GAME_BAS, binf)
    labels = parse_map(binf.with_suffix(".map"))
    return binf, {k[1:]: v for k, v in labels.items() if k.startswith("_")}


def _load_bas(m):
    binf, labels = _build_bas()
    m.load(binf, 0x8000)
    trap_nextregs(m, binf, 0x8000)              # SetUpIM's NEXTREGs and the game's own
    return labels


LOADERS = {"asm": _load_asm, "bas": _load_bas}


class Game:
    """One game on a 28 MHz machine with a PiModel; 0x0038 is EI, RET in place of the ROM."""

    def __init__(self, kind, **pi):
        self.m = NextMachine(cpu_hz=28_000_000)
        self.m.cpu.iy = 0x5C3A              # as BASIC leaves it
        self.m.poke(0x0038, b"\xFB\xC9")
        for ch in range(32, 128):
            self.m.poke(FONT + ch * 8, bytes([ch] * 8))
        self.m.poke(23606, (FONT).to_bytes(2, "little"))
        self.labels = LOADERS[kind](self.m)
        self.kind = kind
        self.entry = 0x8000
        self.lead = 1 if kind == "bas" else 0   # game.bas waits a frame before SetUpIM
        self.pi = PiModel(self.m, **pi)

    def _addr(self, name):
        return self.labels[name], 2 if name in WORDS else 1

    def var(self, name):
        a, n = self._addr(name)
        return int.from_bytes(self.m.peek(a, n), "little")

    def poke_var(self, name, v):
        a, n = self._addr(name)
        self.m.poke(a, v.to_bytes(n, "little"))

    def keys(self, *names):
        self.m.keys.clear()
        for name in names:
            port, bit = KEYS[name]
            self.m.keys[port] = self.m.keys.get(port, 0xFF) & ~(1 << bit) & 0xFF

    def play(self, frames, each=None):
        """Run the game for `frames` frames; each(k) runs before frame k's logic, k from 1.
        True when the game returned."""
        def on(n):
            if n >= self.lead:
                each(n + 1 - self.lead)
        return self.m.run_frames(self.entry, frames + 1 + self.lead, on_frame=on if each else None)

    def requests(self):
        return [q.cmd for q in self.pi.reqs]


@pytest.fixture(params=["asm", pytest.param("bas", marks=needs_nextbuild)])
def kind(request):
    return request.param


def m_nr_22(g):
    """The last value written to Next register 0x22."""
    return [v for r, v in g.m.nr_writes if r == 0x22][-1]


def follow(g):
    """Each frame, the bat under the ball."""
    def each(_k):
        g.poke_var("batX", min(max(g.var("ballX") - 1, 0), 29))
    return each


def avoid(g):
    """Each frame, the bat 16 columns from the ball."""
    def each(_k):
        g.poke_var("batX", min((g.var("ballX") + 16) & 31, 29))
    return each


def test_game_says_ready(kind):
    g = Game(kind)
    g.play(60)
    assert g.pi.spoken[0] == (SPEAK, b"Ready.")


def xorshift(x):
    x ^= (x << 7) & 0xFFFF
    x ^= x >> 9
    return x ^ ((x << 8) & 0xFFFF)


def test_game_random_is_xorshift(kind):
    g = Game(kind)
    seen, f = [], avoid(g)

    def each(k):
        if g.var("ballY") == 2 and (not seen or seen[-1] != g.var("seed")):
            seen.append(g.var("seed"))
            assert g.var("ballX") == seen[-1] & 31
        f(k)
    g.play(330, each)
    want = [xorshift(0xACE1)]
    while len(want) < 3:
        want.append(xorshift(want[-1]))
    assert seen == want


def test_game_bat_moves(kind):
    g = Game(kind)
    g.keys("P")
    g.play(10)
    assert g.var("batX") == 19
    g = Game(kind)
    g.keys("O")
    g.play(40)
    assert g.var("batX") == 0


def test_game_draws(kind):
    g = Game(kind)
    g.play(60)
    row0 = g.m.peek(0x4000, 32)                 # pixel line 0 of character row 0
    assert row0 == b"SCORE 0".ljust(10) + b"MISSED 0".ljust(12) + b"SPEECH".ljust(10)
    assert g.m.peek(0x4700, 32) == row0         # pixel line 7
    attrs = g.m.peek(0x5800, 768)
    bx, by = g.var("ballX"), g.var("ballY")
    assert attrs[22 * 32 + g.var("batX"):][:3] == bytes([BAT] * 3)
    assert attrs[by * 32 + bx] == BALL
    assert sum(a != PLAIN for a in attrs) == 4


def test_game_catch_says_score(kind):
    g = Game(kind)
    g.play(200, follow(g))
    assert g.var("score") == 1 and g.var("misses") == 0
    assert (SPEAK, b"1") in g.pi.spoken


def test_game_miss_says_missed(kind):
    g = Game(kind)
    g.play(200, avoid(g))
    assert g.var("misses") == 1 and g.var("score") == 0
    assert (SPEAK, b"Missed.") in g.pi.spoken


def test_game_optional_line_skipped_while_speaking(kind):
    g = Game(kind)
    g.pi.finish_after_ms = 10 ** 9              # "Ready." never finishes playing
    g.play(200, follow(g))
    assert g.var("score") == 1
    assert g.pi.spoken == [(SPEAK, b"Ready.")]


def test_game_over_stops_then_says_score(kind):
    g = Game(kind)
    seen = {}

    def each(k):
        avoid(g)(k)
        if g.var("gameOver") and "y" not in seen:
            seen["y"], seen["k"] = g.var("ballY"), k
    g.play(560, each)
    assert g.var("gameOver") == 1 and g.var("misses") == 3
    assert g.pi.spoken == [(SPEAK, b"Ready."), (SPEAK, b"Missed."), (SPEAK, b"Missed."),
                           (SPEAK, b"Game over. You scored 0.")]
    cmds = g.requests()
    speaks = [i for i, c in enumerate(cmds) if c == SPEAK]
    assert STOP in cmds[speaks[-2]:speaks[-1]]
    assert 560 - seen["k"] >= 40 and g.var("ballY") == seen["y"]


def test_game_space_restarts(kind):
    g = Game(kind)
    start, after = {}, {}

    def each(k):
        if k == 1:
            start.update(seed=g.var("seed"), ballX=g.var("ballX"))
        if not g.var("gameOver"):
            if "k" in after and k == after["k"] + 1:
                after.update(seed=g.var("seed"), ballX=g.var("ballX"), score=g.var("score"),
                             over=g.var("gameOver"))
            avoid(g)(k)
            g.keys()
        elif "k" not in after:
            after["k"], after["n"] = k, len(g.pi.reqs)
            g.keys("SPACE")
    g.play(560, each)
    assert after["seed"] == start["seed"] and after["ballX"] == start["ballX"]
    assert after["score"] == 0 and after["over"] == 0
    cmds = g.requests()[after["n"]:]
    assert STOP in cmds and cmds.index(STOP) < cmds.index(SPEAK)
    assert (SPEAK, b"Ready.") == g.pi.spoken[-1]


@pytest.mark.parametrize("score, before, after", [(9, 7, 6), (40, 2, 2), (200, 2, 2)])
def test_game_delay_follows_score(kind, score, before, after):
    g = Game(kind)
    f, seen = follow(g), {}

    def each(k):
        if k == 100:                            # "Ready." has been heard; a new ball at the top
            g.poke_var("score", score)
            g.poke_var("ballY", 2)
            g.poke_var("fallT", 0)
        if k == 102:
            seen["delay"] = g.var("delay")
        f(k)
    g.play(100 + 20 * before + 10, each)
    assert seen["delay"] == before
    assert g.var("score") == score + 1 and g.var("delay") == after
    assert g.pi.spoken[-1] == (SPEAK, str(score + 1).encode())


def test_game_without_a_pi(kind):
    g = Game(kind, present=False)
    g.play(600, follow(g))
    assert g.var("score") >= 1 and g.var("frames") == 600 & 0xFF
    assert g.pi.spoken == []
    assert g.m.peek(0x4000 + 22, 10) == b"NO SPEECH "


@pytest.mark.parametrize("at", [2, 50])            # "Ready." still queued, or heard
def test_game_quit_closes(kind, at):
    g = Game(kind)

    def each(k):
        if k == at:
            g.keys("Q")
    assert g.play(100, each)
    assert g.pi.reqs[-1].cmd == BYE and g.pi.spoken == [(SPEAK, b"Ready.")]
    if kind == "asm":
        assert g.m.cpu.bc == 0              # the USR result
    else:
        assert m_nr_22(g) == 0              # the line interrupt off, the frame one back
        assert g.m.nr_writes[-1] == (0x02, 0x01)    # a NEX has no BASIC: soft reset to the menu
    assert bytes(g.m.cpu._Z80State__int_mode)[0] == 1 and g.m.cpu.iff1
