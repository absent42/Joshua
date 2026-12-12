# SPDX-License-Identifier: MIT
import subprocess
import sys

import pytest

import localenv
from harness import NextMachine
from libhelp import (ROOT, LIB_ORG, OK, P, PAYLOAD_ADDR, PiModel, bring_up, drain, machine, rep, say, start,
                     state, tick, ticks)

sys.path.insert(0, str(ROOT / "next" / "lib"))

from speech_subset import split_lines, subset  # noqa: E402

SJASM = localenv.sjasmplus()


def test_subset_drops_named_blocks():
    src = ["a", "; omit begin: x", "b", "; omit end", "; omit begin: y z", "c", "; omit end", "d"]
    assert subset(src, ["x"]) == ["a", "c", "d"]
    assert subset(src, ["z"]) == ["a", "b", "d"]
    assert subset(src, ["x", "y"]) == ["a", "d"]


@pytest.mark.parametrize("src", [
    ["; omit begin: x", "a"],                                            # left open
    ["a", "; omit end"],                                                 # end with none open
    ["; omit begin: x", "; omit begin: y", "; omit end", "; omit end"],  # nested
    ["; omit begin:", "a", "; omit end"],                                # no name
])
def test_subset_refuses_bad_markers(src):
    with pytest.raises(ValueError):
        subset(src, ["x"])


def test_subset_refuses_unknown_name():
    with pytest.raises(ValueError):
        subset(["; omit begin: x", "a", "; omit end"], ["q"])


def test_subset_refuses_malformed_end():
    with pytest.raises(ValueError, match="line 3"):
        subset(["; omit begin: x", "a", "; omit end foo"], ["x"])


def test_script_reports_unknown_name_and_writes_nothing(tmp_path):
    out = tmp_path / "out.asm"
    r = subprocess.run([sys.executable, str(ROOT / "next/lib/speech_subset.py"), str(out), "nosuchgroup"],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 1 and r.stderr.strip() and not out.exists()


def test_subset_keeps_a_form_feed_inside_a_line():
    src = ["a\fb", "; omit begin: x", "c", "; omit end"]
    assert subset(src, ["x"]) == ["a\fb"]
    # the script splits on LF only, so the form feed does not make a second line
    from speech_subset import split_lines
    assert split_lines("a\fb c\r\nd\n") == ["a\fb c", "d"]


def test_no_old_markers():
    lib = (ROOT / "next/lib/speech.asm").read_text(encoding="utf-8")
    assert "dot-omit" not in lib and "; omit begin: dot" in lib
    for f in ("next/dot/speak.asm", "next/dot/currah.asm", "CONTRIBUTING.md", "scripts/build-next.ps1"):
        assert "dot-omit" not in (ROOT / f).read_text(encoding="utf-8"), f


def test_dot_copy_has_lf_ends():
    b = (ROOT / "build/speech_dot.asm").read_bytes()
    assert b"\r" not in b and b.endswith(b"\n") and not b.endswith(b"\n\n")


MIN_BIN = ROOT / "build" / "speech_min.bin"
SELECT, SPEAK, PHONEME = P["JP_CMD_SELECT"], P["JP_CMD_SPEAK"], P["JP_CMD_PHONEME"]
LIST, PIECE, TIMEOUT = P["JP_CMD_LIST"], P["JP_CMD_PIECE"], P["JP_ST_TIMEOUT"]
GONE = ("speech_list", "speech_listed", "speech_mark", "speech_more", "speech_pump", "speech_wait")
KEPT = ("speech_start", "speech_attach", "speech_restart", "speech_tick", "speech_add", "speech_say",
        "speech_phoneme", "speech_select", "speech_param", "speech_voice", "speech_defaults",
        "speech_stop", "speech_refresh", "speech_status", "speech_leave", "speech_close",
        "speech_room", "speech_state", "speech_error", "speech_error_cmd", "speech_hello",
        "speech_audio")


def min_machine():
    m = NextMachine()
    m.load(MIN_BIN, LIB_ORG)
    return m


BUILDS = pytest.mark.parametrize("make", [machine, min_machine], ids=["full", "min"])


def up(make):
    m = make()
    pi = PiModel(m)
    bring_up(m, pi)
    return m, pi


def errn(m):
    return m.peek(m.sym["sp_errn"], 1)[0]


def error(m):
    return m.call(m.sym["speech_error"]).a, m.call(m.sym["speech_error_cmd"]).a


def test_min_symbols():
    sym = min_machine().sym
    assert not [n for n in GONE if n in sym] and not [n for n in KEPT if n not in sym]


def test_min_is_smaller():
    full, small = machine().sym, min_machine().sym
    saved = (full["sp_code_end"] - LIB_ORG) - (small["sp_code_end"] - LIB_ORG)
    assert saved >= 400
    assert saved == 654     # the figures in docs/library.md: 3939 bytes of code, 3285 without the four groups


def test_min_session():
    """Text, settings, PHONEME, then a lost link reopened with the settings sent again."""
    m, pi = up(min_machine)
    text = bytes(range(32, 127)) * 10 + b"!" * 50
    assert not say(m, text).carry
    m.call(m.sym["speech_select"], a=3)
    m.call(m.sym["speech_param"], a=P["JP_PARAM_SPEED"], de=0x91)
    m.poke(PAYLOAD_ADDR, b"al2")
    m.call(m.sym["speech_voice"], hl=PAYLOAD_ADDR, bc=0x0300)
    drain(m, 600)
    assert not say(m, b"\x01\x02\x03", "speech_phoneme").carry
    drain(m)
    assert pi.spoken == [(SPEAK, text), (PHONEME, b"\x01\x02\x03")]
    sent = [c for c, _ in pi.settings]
    assert sent == [SELECT, P["JP_CMD_PARAM"], P["JP_CMD_VOICE"]]
    pi.kill()                                   # the next exchange fails; the link reopens
    say(m, b"lost")
    drain(m, 1500)
    assert len(pi.cmdlines) == 2 and state(m)[0] == m.sym["SP_UP"]
    again = [c for c, _ in pi.settings[3:]]
    assert sorted(again) == sorted(sent)        # each setting sent once more


def test_min_restart_in_place_of_a_tick():
    """As tests/next/test_lib_open.py::test_restart_in_place_of_a_tick, on the subset."""
    m = min_machine()
    pi = PiModel(m, present=False)
    start(m, 10)
    for _ in range(8 * 640 + 700):
        if state(m)[0] == m.sym["SP_DOWN"]:
            pi.present = True
            m.call(m.sym["speech_restart"], a=10)
            m.run_idle(20)
        else:
            tick(m)
        if state(m)[0] == m.sym["SP_UP"]:
            break
    assert state(m)[0] == m.sym["SP_UP"] and pi.cmdlines[-1] == b"joshua link 10\n"


@BUILDS
def test_unasked_reply_with_nothing_outstanding_is_dropped(make):
    m, pi = up(make)
    n = errn(m)
    for cmd, payload in ((LIST, b"\x00en\x00"), (PIECE, b""), (LIST, bytes(200))):
        m.uart.feed(rep(cmd, 0x55, OK, payload), after_ms=0)
        ticks(m, 5)
    assert errn(m) == n and state(m)[0] == m.sym["SP_UP"] and len(pi.cmdlines) == 1
    say(m, b"after")
    drain(m)
    assert pi.spoken == [(SPEAK, b"after")]


@BUILDS
@pytest.mark.parametrize("fault", ["stale_list", "long_reply", "wrong_cmd"])
def test_wrong_reply_to_a_request_reopens(make, fault):
    """A LIST reply, a 10-byte payload or another CMD in answer to SELECT: TIMEOUT against
    SELECT, the link reopens and SELECT is sent again. The same in both builds."""
    m, pi = up(make)
    n = errn(m)
    pi.fault_once = fault
    assert not m.call(m.sym["speech_select"], a=3).carry
    drain(m, 600)
    assert errn(m) - n == 1 and error(m) == (TIMEOUT, SELECT)
    assert state(m)[0] == m.sym["SP_UP"] and len(pi.cmdlines) == 2
    assert (SELECT, b"\x03") in pi.settings


def test_min_tick_cost():
    """T-states at 3.5 MHz: the dearest tick of a 1024-byte text, under the full build's bound."""
    m, pi = up(min_machine)
    say(m, b"x" * 1024)
    worst = 0
    for _ in range(200):
        if not state(m)[1] & 1:
            break
        t0 = m.now_ms
        m.call(m.sym["speech_tick"], a=20)
        worst = max(worst, (m.now_ms - t0) * 3500)
        m.run_idle(20)
    print(f"dearest tick: {worst:.0f} T")
    assert pi.spoken == [(SPEAK, b"x" * 1024)] and worst < 26000


@pytest.mark.skipif(not SJASM.exists(), reason="sjasmplus not found: set SJASMPLUS")
@pytest.mark.parametrize("names", [["list"], ["mark"], ["stream"], ["pump"],
                                    ["list", "mark"], ["stream", "pump"], ["dot", "stream", "pump"]])
def test_every_group_assembles(names, tmp_path):
    lines = split_lines((ROOT / "next/lib/speech.asm").read_text(encoding="utf-8"))
    (tmp_path / "lib.asm").write_bytes(("\n".join(subset(lines, names)) + "\n").encode())
    inc = (ROOT / "protocol/joshua_proto.inc").as_posix()
    (tmp_path / "w.asm").write_text(
        '        ORG 0x8000\nSP_QUEUE_SIZE EQU 1100\n        INCLUDE "%s"\n        INCLUDE "lib.asm"\n' % inc)
    r = subprocess.run([str(SJASM), "--nologo", "--raw=" + str(tmp_path / "o.bin"), str(tmp_path / "w.asm")],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stdout + r.stderr
