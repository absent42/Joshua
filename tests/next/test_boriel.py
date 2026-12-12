# SPDX-License-Identifier: MIT
"""The library under NextBuild's Boriel ZX Basic: speech.bas and hello.bas."""
import pytest

from boriel import needs_nextbuild, parse_map, trap_nextregs, zxbasm, zxbc
from harness import NextMachine
from libhelp import LIB_BIN, LIB_ORG, P, ROOT, PiModel

OUT = ROOT / "build" / "boriel"
HERE = ROOT / "tests" / "next"
SPEAK, PHONEME, BYE = P["JP_CMD_SPEAK"], P["JP_CMD_PHONEME"], P["JP_CMD_BYE"]
SELECT, PARAM, VOICE, DEFAULTS = (P["JP_CMD_" + c] for c in ("SELECT", "PARAM", "VOICE", "DEFAULTS"))


def build(src):
    """Compile a .bas as NextBuild does; returns (binary, labels)."""
    binf = OUT / (src.stem + ".bin")
    zxbc(src, binf)
    return binf, parse_map(binf.with_suffix(".map"))


def run(src, cpu_hz=3_500_000, max_ms=20000, keys=None, **pi):
    """Build and run a program from its start with a PiModel; returns (machine, pi, labels)."""
    binf, labels = build(src)
    m = NextMachine(cpu_hz=cpu_hz)
    m.load(binf, 0x8000)
    trap_nextregs(m, binf, 0x8000)
    m.keys.update(keys or {})
    model = PiModel(m, **pi.pop("model", {}))
    for k, v in pi.items():
        setattr(model, k, v)
    m.call(0x8000, max_ms=max_ms)
    return m, model, labels


@needs_nextbuild
def test_boriel_entries_pass_their_arguments():
    """Every wrapper is called once by tests/next/shims.bas; what reaches the Pi shows the arguments."""
    m, pi, labels = run(HERE / "shims.bas", engine=3, mark=bytes([9, 1, 0, 5, 1]))
    assert m.peek(labels["_result"], 1) == b"\x00"
    assert pi.cmdlines == [b"joshua link 7\n"] * 2 + [b"joshua link 42\n"]   # SpeechAttach after BYE finds no link; SpeechRestart
    assert pi.settings == [(SELECT, b"\x03"), (PARAM, b"\x02\x91"), (VOICE, b"al2"), (DEFAULTS, b"\x01")]
    assert pi.spoken == [(SPEAK, b"abcd"), (PHONEME, b"\x1b\x07")]
    cmds = [q.cmd for q in pi.reqs]
    bye = cmds.index(BYE)
    assert P["JP_CMD_STATUS"] in cmds and cmds[bye - 1] == P["JP_CMD_STOP"]
    assert cmds[bye + 1:] == [P["JP_CMD_HELLO"]] * 2 and pi.link     # attached, left, restarted
    assert m.nr_writes[-1] == (0xA2, 0xD2)
    mark, room, hello, status, flags = m.peek(0x7000, 6)[0], m.peek(0x7001, 2), *m.peek(0x7003, 3)
    assert mark == 5 and int.from_bytes(room, "little") >= 1000
    assert hello == 2 and status == 3
    assert flags == 1                   # SP_F_WORK from B, not the state (SP_UP, 2) from A
    assert (P["JP_CMD_LIST"], b"\x01\x02\x01") in [(q.cmd, q.payload) for q in pi.reqs]
    assert m.peek(0x7007, 2) == b"\x01\x00"     # one payload byte, and the tick's 0 over the 238


@needs_nextbuild
def test_boriel_empty_and_repeated_strings():
    m, pi, _ = run(HERE / "strings.bas", cpu_hz=28_000_000, max_ms=600000)
    assert m.peek(0x7000, 2) == bytes([P["JP_ST_INVALID"]] * 2)
    assert pi.settings == []            # the 259-byte name is not sent as its low byte, 3
    assert pi.spoken == [(SPEAK, b"Hello from Boriel."), (SPEAK, b"abcd")] * 600
    assert pi.reqs[-1].cmd == BYE


MORE_BAS = """#include "../../next/lib/speech.bas"
DIM result AS UByte
result = 0
SpeechStart(7)
IF SpeechWait(0) THEN result = 1: GOTO finish
IF SpeechMore("ABC") THEN result = 2: GOTO finish
IF SpeechPhoneme("A") THEN result = 3: GOTO finish
IF SpeechWait(0) THEN result = 4
finish:
POKE $7006, result
"""


@needs_nextbuild
def test_speech_more_wrapper():
    OUT.mkdir(parents=True, exist_ok=True)
    src = OUT / "more.bas"                      # two folders down, as the include path needs
    src.write_text(MORE_BAS)
    m, pi, labels = run(src)
    piece = P["JP_CMD_PIECE"]
    assert m.peek(labels["_result"], 1) == b"\x00" and m.peek(0x7006, 1) == b"\x00"
    assert pi.spoken == [(piece, b"\x01ABC"), (piece, b"\x02A")]


HELLO_BAS = ROOT / "next" / "examples" / "hello.bas"


KEY_MS = 8000                           # a key goes down this long after the start
ANY_KEY = {0x00FE: lambda ms: 0xFE if ms >= KEY_MS else 0xFF}


@needs_nextbuild
def test_boriel_hello_speaks():
    m, pi, labels = run(HELLO_BAS, max_ms=15000, keys=ANY_KEY)
    assert m.peek(labels["_result"], 1) == b"\x00"
    assert pi.spoken == [(SPEAK, b"Hello from the Spectrum Next.")]
    assert pi.reqs[-1].cmd == BYE and pi.cmdlines == [b"joshua link 10\n"]
    assert m.nr_writes[-1] == (0x02, 0x01) and m.now_ms >= KEY_MS    # a key, then soft reset


@needs_nextbuild
def test_boriel_hello_without_a_pi():
    m, pi, labels = run(HELLO_BAS, max_ms=15000, keys=ANY_KEY, model={"present": False})
    assert m.peek(labels["_result"], 1)[0] == P["JP_ST_NOLINK"]
    assert m.nr_writes[-1] == (0x02, 0x01)


@needs_nextbuild
@pytest.mark.parametrize("src", [HERE / "shims.bas", HELLO_BAS, ROOT / "next" / "examples" / "game.bas"])
def test_boriel_builds_without_warnings(src):
    out = zxbc(src, OUT / (src.stem + "_w.bin"))
    assert "warning" not in out.lower(), out


@needs_nextbuild
def test_boriel_constants_match_the_protocol():
    """speech.bas's #defines equal joshua_proto.inc and speech.h."""
    import re
    bas = dict(re.findall(r"^#define (\w+) (\d+)$", (ROOT / "next" / "lib" / "speech.bas").read_text(), re.M))
    inc = {k: int(v.replace("$", "0x"), 0) for k, v in
           re.findall(r"^(JP_\w+)\s+EQU\s+(\$?[0-9A-Fa-f]+)", (ROOT / "protocol" / "joshua_proto.inc").read_text(), re.M)}
    h = {k: int(v) for k, v in re.findall(r"^#define (SP_\w+)\s+(\d+)", (ROOT / "next" / "lib" / "speech.h").read_text(), re.M)}
    want = {k: v for k, v in {**inc, **h}.items()
            if k.startswith(("JP_ST_", "JP_ENG_", "JP_CMD_", "SP_")) or k in ("JP_LINK_IDLE_DEFAULT", "JP_VOICE_MAX")
            or k.startswith(("JP_LIST_", "JP_ROM_"))
            or k in ("JP_MAX_REQ_PAYLOAD", "JP_PIECE_MAX", "JP_QUEUE_SLOTS")
            or (k.startswith("JP_PARAM_") and k != "JP_PARAM_COUNT")}
    assert {k: int(v) for k, v in bas.items() if k != "SPEECH_QUEUE_SIZE"} == want


@needs_nextbuild
def test_boriel_assembler_matches_sjasmplus():
    OUT.mkdir(parents=True, exist_ok=True)
    inc = (ROOT / "protocol" / "joshua_proto.inc").as_posix()
    lib = (ROOT / "next" / "lib" / "speech.asm").as_posix()
    wrap = OUT / "speech_zxbasm.asm"
    wrap.write_text(f'        ORG 0x{LIB_ORG:04X}\nSP_QUEUE_SIZE EQU 1100\n#include "{inc}"\n#include "{lib}"\n')
    binf = OUT / "speech_zxbasm.bin"
    if binf.exists():
        binf.unlink()
    zxbasm(wrap, binf)
    assert binf.read_bytes() == LIB_BIN.read_bytes()
