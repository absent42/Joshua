# SPDX-License-Identifier: MIT
import os
import re
import sys

import pytest

import libhelp
from harness import NextMachine
from libhelp import DOT_BIN, P, Req, sent_bytes

SPEAK = P["JP_CMD_SPEAK"]
PHONEME = P["JP_CMD_PHONEME"]
SELECT = P["JP_CMD_SELECT"]
VOICE = P["JP_CMD_VOICE"]
PARAM = P["JP_CMD_PARAM"]
STOP = P["JP_CMD_STOP"]
STATUS = P["JP_CMD_STATUS"]
HELLO = P["JP_CMD_HELLO"]
BYE = P["JP_CMD_BYE"]
APPEND = P["JP_CMD_APPEND"]
NOENGINE = P["JP_ST_NOENGINE"]
NOPI_MSG = "Pi not found"
RETRIED = (P["JP_ST_FULL"], P["JP_ST_AUDIOBUSY"], P["JP_ST_AUDIOLATE"])

# esxDOS hook codes and error code (NextZXOS API, "The esxDOS-compatible API")
F_OPEN, F_CLOSE, F_READ, F_FSTAT = 0x9A, 0x9B, 0x9D, 0xA1
ESX_ENOENT = 5
ESX_EIO = 6
HANDLE = 7

sent = sent_bytes


def cmds(reqs):
    return [r.cmd for r in reqs]


def fold(reqs):
    """Each run of APPEND pieces joined into the SPEAK or PHONEME that ends it."""
    out, data = [], b""
    for r in reqs:
        if r.cmd == APPEND:
            assert r.payload[0] | r.payload[1] << 8 == len(data)
            data += r.payload[2:]
        elif r.cmd in (SPEAK, PHONEME):
            out.append(Req(r.cmd, r.seq, data + r.payload))
            data = b""
        else:
            out.append(r)
    return out


def run(m, args, **kw):
    """libhelp.run with the utterances folded; the requests as sent are in m.pi.reqs."""
    regs, reqs, msg = libhelp.run(m, args, **kw)
    return regs, fold(reqs), msg


@pytest.fixture
def m():
    return NextMachine()


def serve_file(m, data, name=b"lpc.bin"):
    """esxDOS handlers serving data as file name; returns a log of calls."""
    log = {"open": None, "closed": 0, "pos": 0}

    def f_open(mm):
        addr, s = mm.cpu.hl, bytearray()
        while (c := mm.peek(addr, 1)[0]) != 0:
            s.append(c)
            addr += 1
        log["open"] = (mm.cpu.a, mm.cpu.bc >> 8, bytes(s))
        if bytes(s) != name:
            mm.cpu.a, mm.carry = ESX_ENOENT, True
            return
        mm.cpu.a, mm.carry = HANDLE, False

    def f_fstat(mm):
        assert mm.cpu.a == HANDLE
        mm.poke(mm.cpu.hl, b"*\x81\x20\x00\x00\x00\x00" + len(data).to_bytes(4, "little"))
        mm.carry = False

    def f_read(mm):
        assert mm.cpu.a == HANDLE
        chunk = data[log["pos"]:log["pos"] + mm.cpu.bc]
        mm.poke(mm.cpu.hl, chunk)
        log["pos"] += len(chunk)
        mm.cpu.bc = mm.cpu.de = len(chunk)
        mm.cpu.hl = mm.cpu.hl + len(chunk)
        mm.carry = False

    def f_close(mm):
        assert mm.cpu.a == HANDLE
        log["closed"] += 1
        mm.cpu.a, mm.carry = 0, False

    m.esxdos.update({F_OPEN: f_open, F_FSTAT: f_fstat, F_READ: f_read, F_CLOSE: f_close})
    return log


def test_plain_text(m):
    r, reqs, _ = run(m, "hello world")
    assert not r.carry and cmds(reqs) == [SPEAK, BYE] and reqs[0].payload == b"hello world"


def test_wire_form(m):
    run(m, "a" * 100)
    raw = [r for r in m.pi.reqs if r.cmd != HELLO]
    assert cmds(raw) == [APPEND, APPEND, APPEND, SPEAK, BYE] and raw[3].payload == b""
    assert m.pi.cmdlines == [b"joshua link 10\n"]


def test_quoted_text(m):
    assert run(m, '"hello"')[1][0].payload == b"hello"


def test_colon_ends_args(m):
    assert run(m, 'one two:PRINT 1')[1][0].payload == b"one two"


def test_colon_in_quotes(m):
    assert run(m, '"ten: four" ')[1][0].payload == b"ten: four"


def test_options_in_order(m):
    assert cmds(run(m, "-e es -v en-us -p 200 -s 90 -V 128 hi")[1]) == [SELECT, VOICE, PARAM, PARAM, PARAM,
                                                                          SPEAK, BYE]


def test_option_payloads(m):
    r, reqs, _ = run(m, "-e TM -v en-us -p 200 -- -1")
    assert not r.carry and [q.payload for q in reqs] == [bytes([P["JP_ENG_TMS5220"]]), b"en-us",
                                                         bytes([P["JP_PARAM_PITCH"], 200]), b"-1", b""]


def test_pound_and_copyright(m):
    assert run(m, "\x60 \x7f")[1][0].payload == b"\xc2\xa3 \xc2\xa9"


def test_high_byte_rejected(m):
    r, reqs, msg = run(m, "a\x90")
    assert r.carry and r.a == 0 and msg == "Invalid character" and sent(m) == b""


def test_too_long_before_link(m):
    r, _, msg = run(m, "a" * 1025)
    assert msg == "Too long" and sent(m) == b""


def test_longest_text_sent(m):
    r, reqs, _ = run(m, "a" * 1022 + "\x60")
    assert not r.carry and reqs[0].payload == b"a" * 1022 + b"\xc2\xa3"


@pytest.mark.parametrize("args", ["-z hi", "-p 256 hi", "-p", "-s x1 hi", "-b 4 x", "-e foo hi", "-ee hi",
                                  "-e espeak hi", "-e e hi", "-e esx hi", "-e se hi", "-e tn hi",
                                  "-v " + "v" * 32 + " hi"])
def test_bad_option(m, args):
    r, _, msg = run(m, args)
    assert r.carry and r.a == 0 and msg == "Bad option" and sent(m) == b""


def test_nothing_to_say(m):
    r, _, msg = run(m, "-e es -w")
    assert msg == "Nothing to say" and sent(m) == b""


def test_hex(m):
    reqs = run(m, "-e sp -x 1b072d")[1]
    assert reqs[-2].cmd == PHONEME and reqs[-2].payload == b"\x1b\x07\x2d"


def test_bad_hex(m):
    assert run(m, "-x 1b0")[2] == "Bad hex"
    assert run(NextMachine(), "-x 1g")[2] == "Bad hex"


def test_file(m):
    data = bytes(i * 7 & 0xFF for i in range(300))
    log = serve_file(m, data)
    r, reqs, _ = run(m, "-e tm -f lpc.bin")
    assert not r.carry and cmds(reqs) == [SELECT, PHONEME, BYE] and reqs[1].payload == data
    assert log["open"] == (ord("*"), 0x01, b"lpc.bin") and log["closed"] == 2


def test_file_quoted(m):
    log = serve_file(m, b"\x01\x02\x03", name=b"lpc.bin")
    r, reqs, _ = run(m, '-f "lpc.bin"')
    assert not r.carry and cmds(reqs) == [PHONEME, BYE] and reqs[0].payload == b"\x01\x02\x03"
    assert log["open"] == (ord("*"), 0x01, b"lpc.bin")


def test_file_quoted_with_space(m):
    log = serve_file(m, b"\x09\x08", name=b"my file.bin")
    r, reqs, _ = run(m, '-f "my file.bin" -w')
    assert not r.carry and reqs[0].payload == b"\x09\x08" and log["open"][2] == b"my file.bin"


@pytest.mark.parametrize("args", ['-f "lpc.bin', '-f "', '-f ""', '-v "en-us hello', '-v ""',
                                  '-f lpc.bin hi'])
def test_quoted_value_bad(m, args):
    serve_file(m, b"x")
    r, _, msg = run(m, args)
    assert r.carry and r.a == 0 and msg == "Bad option" and sent(m) == b""


def test_voice_quoted(m):
    reqs = run(m, '-v "en-us" hello')[1]
    assert cmds(reqs) == [VOICE, SPEAK, BYE] and reqs[0].payload == b"en-us" and reqs[1].payload == b"hello"


def test_voice_quoted_with_space(m):
    reqs = run(m, '-v "en us" hi')[1]
    assert reqs[0].cmd == VOICE and reqs[0].payload == b"en us" and reqs[1].payload == b"hi"


def test_file_over_65535_too_long(m):
    log = serve_file(m, bytes(65536))
    r, _, msg = run(m, "-f lpc.bin")
    assert msg == "Too long" and sent(m) == b"" and log["closed"] == 1


def test_file_missing(m):
    log = serve_file(m, b"x")
    r, _, _ = run(m, "-f nope.bin")
    assert r.carry and r.a == ESX_ENOENT and sent(m) == b"" and log["closed"] == 0


def test_stop(m):
    assert cmds(run(m, "-q")[1]) == [STOP, BYE]


def test_wait(m):
    def status(n, accepted):
        return bytes([1, 1, 15, 0, accepted if n >= 3 else (accepted - 1) & 0xFF])

    r, reqs, _ = run(m, "-w hi", status=status)
    assert not r.carry and cmds(reqs) == [SPEAK, STATUS, STATUS, STATUS, BYE]


def test_wait_break(m):
    m.keys = {0xFEFE: 0xFE, 0x7FFE: 0xFE}
    r, reqs, _ = run(m, "-w hi", status=lambda n, acc: bytes([1, 1, 15, 0, (acc - 1) & 0xFF]))
    assert not r.carry and r.a == 0 and cmds(reqs)[-2:] == [STOP, BYE]


@pytest.mark.parametrize("keys", [{0xFEFE: 0xFE, 0x7FFE: 0xFF}, {0xFEFE: 0xFF, 0x7FFE: 0xFE}])
def test_wait_one_break_key_does_not_stop(m, keys):
    m.keys = keys

    def status(n, accepted):
        return bytes([1, 1, 15, 0, accepted if n >= 3 else (accepted - 1) & 0xFF])

    r, reqs, _ = run(m, "-w hi", status=status)
    assert not r.carry and cmds(reqs) == [SPEAK, STATUS, STATUS, STATUS, BYE]


def test_close_failure_is_link_lost(m):
    r, reqs, msg = run(m, "hi", drop=(BYE,))
    assert r.carry and r.a == 0 and msg == "Link lost" and cmds(reqs) == [SPEAK, BYE]


def test_info_shown_when_only_bye_fails(m):
    r, reqs, msg = run(m, "-i", drop=(BYE,),
                       status=lambda n, acc: bytes([1, 3, 13, 0, acc]))
    assert r.carry and r.a == 0 and msg == "Link lost" and cmds(reqs) == [STATUS, BYE]
    assert m.printed.startswith(b"Joshua daemon 0.1\r")


def test_badframe_is_link_lost(m):
    r, reqs, msg = run(m, "hi", speak_status=P["JP_ST_BADFRAME"])
    assert r.carry and r.a == 0 and msg == "Link lost"
    assert cmds(reqs).count(SPEAK) == 1 and len(m.pi.cmdlines) == 2 and reqs[-1].cmd == BYE


def test_link_lost_in_appends_speaks_once_without_error(m):
    text = ("word " * 30).strip()
    r, reqs, _ = libhelp.run(m, text, drop_once=(APPEND,))
    assert not r.carry and len(m.pi.cmdlines) == 2
    assert m.pi.spoken == [(SPEAK, text.encode())] and reqs[-1].cmd == BYE


def test_args_end_at_nul(m):
    r, reqs, _ = run(m, "hello\x00 -q ignored", end=b"\x0d")
    assert not r.carry and cmds(reqs) == [SPEAK, BYE] and reqs[0].payload == b"hello"


def test_unterminated_quote_in_text(m):
    r, reqs, _ = run(m, '"say: hi')
    assert not r.carry and cmds(reqs) == [SPEAK, BYE] and reqs[0].payload == b'"say: hi'


HELP = ".speak options: see the user guide\r"


def test_help_compact(m):
    r, _, _ = run(m, "-h")
    assert not r.carry and m.printed.decode("latin-1") == HELP


def test_info(m):
    r, reqs, _ = run(m, "-i", status=lambda n, acc: bytes([1, 3, 13, 0, acc]))
    text = m.printed.decode("latin-1")
    assert not r.carry and cmds(reqs) == [STATUS, BYE]
    assert text == "Joshua daemon 0.1\rEngines:\r espeak sp0256 tms5220\rROMs: none\rQueue 3/16\r"


def test_info_pico(m, monkeypatch):
    monkeypatch.setattr(libhelp, "DOT_HELLO", bytes([2, 0, 1, 0x1B, 16, 0]))
    r, _, _ = run(m, "-i", status=lambda n, acc: bytes([1, 3, 13, 0, acc]))
    lines = m.printed.decode("latin-1").split("\r")
    assert not r.carry and lines[1] == "Engines:" and lines[2] == " espeak pico sp0256 tms5220"
    assert max(len(s) for s in lines) <= 32


@pytest.mark.parametrize("name", ["pi", "PI", "Pi"])
def test_engine_pico(m, name):
    r, reqs, _ = run(m, f"-e {name} hi")
    assert not r.carry and cmds(reqs) == [SELECT, SPEAK, BYE] and reqs[0].payload == b"\x01"


@pytest.mark.parametrize("code,eng", [("es", "JP_ENG_ESPEAK"), ("pi", "JP_ENG_PICO"), ("sp", "JP_ENG_SP0256"),
                                      ("tm", "JP_ENG_TMS5220")])
def test_engine_codes(m, code, eng):
    r, reqs, _ = run(m, f"-e {code} hi")
    assert not r.carry and reqs[0].cmd == SELECT and reqs[0].payload == bytes([P[eng]])


@pytest.mark.parametrize("feat,line", [(0x00, "ROMs: none"), (0x1B, "ROMs: cts256a al2 012 currah"),
                                       (0x02, "ROMs: al2"), (0x04, "ROMs: none"),
                                       (0x08, "ROMs: 012"), (0x10, "ROMs: currah"),
                                       (0xE0, "ROMs: none")])
def test_info_roms(m, monkeypatch, feat, line):
    monkeypatch.setattr(libhelp, "DOT_HELLO", bytes([2, 0, 1, 0x19, 16, feat]))
    r, _, _ = run(m, "-i", status=lambda n, acc: bytes([1, 3, 13, 0, acc]))
    lines = m.printed.decode("latin-1").split("\r")
    assert not r.carry and lines[3] == line and lines[4] == "Queue 3/16"


def test_help_no_link(m):
    r, _, _ = run(m, "-h")
    assert not r.carry and sent(m) == b"" and m.printed.startswith(b".speak")


def test_no_args_help(m):
    r, _, _ = run(m, None)
    assert not r.carry and sent(m) == b"" and m.printed.startswith(b".speak")


@pytest.mark.parametrize("status,msg", [(0xFD, "Queue full"), (0xFA, "Audio device busy"), (0xF7, "Audio device error"),
                                        (0xF6, "Audio device slow"), (0xFB, "Engine not installed"),
                                        (0xF8, "ROM not installed"), (0xFE, "Not accepted by engine")])
def test_error_messages(m, status, msg):
    r, reqs, got = run(m, "hi", speak_status=status)
    assert got == msg and cmds(reqs)[-1] == BYE
    n = cmds(reqs).count(SPEAK)
    if status in RETRIED:                      # one every 500 ms for 10 s of library time
        assert 19 <= n <= 22 and m.now_ms <= 12500
    else:
        assert n == 1


def test_no_pi(m):
    assert run(m, "hi", pi=False)[2] == "Pi not found"


def test_speed_message(m):
    setup = lambda pi: libhelp.speed_mismatch(m, pi, [[(b"\x41" * 20, True)]])
    assert run(m, "hello", pi=False, pi_setup=setup, max_ms=6000)[2] == "Speed differs: switch off/on"


def test_dot_copy_omits_marked():
    sys.path.insert(0, str(libhelp.ROOT / "next" / "lib"))
    from speech_subset import split_lines, subset
    lines = split_lines((libhelp.ROOT / "next" / "lib" / "speech.asm").read_text(encoding="utf-8"))
    copy = split_lines((libhelp.ROOT / "build" / "speech_dot.asm").read_text(encoding="utf-8"))
    kept = subset(lines, ["dot"])
    assert len(kept) < len(lines) and copy == kept
    sym = DOT_BIN.with_suffix(".sym").read_text()
    for name in ("speech_restart", "speech_mark", "speech_audio", "speech_error_cmd", "speech_list",
                 "speech_listed"):
        assert not re.search(r"^%s\b" % name, sym, re.M), name


def test_no_pi_reported_after_one_attempt(m):
    regs, reqs, msg = run(m, "hello", pi=False, max_ms=6000)
    assert msg == NOPI_MSG
    assert m.now_ms < 3500


def test_refused_engine_speaks_nothing(m):
    regs, reqs, msg = run(m, "-e sp hello", setting_status={SELECT: NOENGINE})
    assert msg == "Engine not installed"
    assert SELECT in cmds(reqs) and not any(r.cmd in (APPEND, SPEAK) for r in m.pi.reqs)


def test_refused_speak_with_w_is_reported(m):
    regs, reqs, msg = run(m, "-w hello", speak_status=P["JP_ST_NOROM"])
    assert msg == "ROM not installed"


def test_break_ends_the_full_retries(m):
    m.keys = {0xFEFE: 0xFE, 0x7FFE: 0xFE}      # BREAK held, as test_wait_break
    regs, reqs, msg = run(m, "hello", speak_status=P["JP_ST_FULL"])
    assert not regs.carry and regs.a == 0 and m.now_ms < 2000
    assert cmds(reqs)[-2:] == [STOP, BYE]


def test_ends_with_bye(m):
    regs, reqs, msg = run(m, "hello")
    assert msg is None and reqs[-1].cmd == BYE


def test_no_daemon(m):
    assert run(m, "hi", daemon=False)[2] == "Speech daemon not running"


LIST = P["JP_CMD_LIST"]
# 56 short names fill the first page; the 31-byte name does not fit after them.
VOICES = ["v%02d" % i for i in range(56)] + ["x" * 31] + ["w%02d" % i for i in range(4)]
VARIANTS = ["f1", "f2"]


def lists(voices=VOICES, variants=VARIANTS, **attrs):
    def setup(model):
        model.lists = {0: voices, 1: variants}
        for k, v in attrs.items():
            setattr(model, k, v)
    return setup


def shown(names):
    return b"".join(n.encode() + b"\x06" for n in names)


def list_reqs(reqs):
    return [r.payload for r in reqs if r.cmd == LIST]


def test_list_voices_and_variants(m):
    r, reqs, msg = run(m, "-e es -l", pi_setup=lists())
    assert not r.carry and msg is None
    assert cmds(reqs) == [SELECT, LIST, LIST, LIST, LIST, BYE]
    assert list_reqs(reqs) == [b"\x00\x00\x00", b"\x00\x38\x00", b"\x01\x00\x00", b"\x00\xff\xff"]
    assert m.printed == shown(VOICES) + b"\x0d\x0d" + shown(VARIANTS) + b"\x0d"


def test_list_no_variants(m):
    r, reqs, msg = run(m, "-l", pi_setup=lists(voices=["5220", "5200"], variants=[]))
    assert not r.carry and m.printed == shown(["5220", "5200"]) + b"\x0d"


def test_list_unprintable_bytes_shown_as_question_marks(m):
    r, reqs, msg = run(m, "-l", pi_setup=lists(voices=["a\x16b\x7fc"], variants=[]))
    assert not r.carry and m.printed == b"a?b?c\x06\x0d"


def test_list_reopens_once(m):
    r, reqs, msg = run(m, "-e es -l", pi_setup=lists(kill_after_list=1))
    assert not r.carry and msg is None
    assert len(m.pi.cmdlines) == 2 and cmds(reqs).count(SELECT) == 2
    assert m.printed == shown(VOICES) + b"\x0d\x0d" + shown(VARIANTS) + b"\x0d"


def test_list_link_dies_after_last_page(m):
    r, reqs, msg = run(m, "-e es -l -i", pi_setup=lists(kill_after_list=3))
    assert not r.carry and msg is None and len(m.pi.cmdlines) == 2
    assert cmds(reqs)[-3:] == [LIST, STATUS, BYE] and cmds(reqs).count(SELECT) == 2
    assert m.printed.startswith(shown(VOICES) + b"\x0d\x0d" + shown(VARIANTS) + b"\x0d" + b"Joshua daemon")


def test_list_badframe_reopens(m):
    r, reqs, msg = run(m, "-l", pi_setup=lists(list_fault_once="badframe_status"))
    assert not r.carry and msg is None and len(m.pi.cmdlines) == 2
    assert m.printed == shown(VOICES) + b"\x0d\x0d" + shown(VARIANTS) + b"\x0d"


def test_list_damaged_reply(m):
    r, reqs, msg = run(m, "-l", pi_setup=lists(list_fault_once="bad_xor"))
    assert not r.carry and len(m.pi.cmdlines) == 2
    assert m.printed == shown(VOICES) + b"\x0d\x0d" + shown(VARIANTS) + b"\x0d"


def test_list_link_gone_for_good(m):
    r, reqs, msg = run(m, "-l", pi_setup=lists(vanish_after_list=1))
    assert msg == "Link lost" and m.printed == shown(VOICES[:56])


def test_list_noengine(m):
    r, reqs, msg = run(m, "-l", pi_setup=lists(list_status=P["JP_ST_NOENGINE"]))
    assert msg == "Engine not installed" and cmds(reqs) == [LIST, BYE] and m.printed == b""


def test_list_alone_is_enough(m):
    r, reqs, msg = run(m, "-l", pi_setup=lists())
    assert not r.carry and msg is None and LIST in cmds(reqs)


@pytest.mark.parametrize("args", ["-l hello", '-l -f "lpc.bin"'])
def test_list_with_text_is_bad_option(m, args):
    r, reqs, msg = run(m, args, pi_setup=lists())
    assert msg == "Bad option" and m.pi.cmdlines == []


def test_names(m):
    reqs = run(m, "-e sp -a HH1 EH LL OW")[1]
    assert reqs[-2].cmd == PHONEME and reqs[-2].payload == b"\xffHH1 EH LL OW"


def test_names_quoted(m):
    reqs = run(m, '-a "hh1 eh"')[1]
    assert reqs[-2].cmd == PHONEME and reqs[-2].payload == b"\xffhh1 eh"


@pytest.mark.parametrize("args", ["-a -x 1b", "-x -a 1b", "-a -f lpc.bin", "-f lpc.bin -a"])
def test_names_with_x_or_file_bad(m, args):
    serve_file(m, bytes(4))
    assert run(m, args)[2] == "Bad option" and sent(m) == b""


def test_names_high_byte_rejected(m):
    assert run(m, "-a HH1\x90")[2] == "Invalid character" and sent(m) == b""


def test_names_too_long(m):
    assert run(m, "-a " + "a" * 1024)[2] == "Too long" and sent(m) == b""
    reqs = run(m, "-a " + "a" * 1023)[1]
    assert reqs[-2].payload == b"\xff" + b"a" * 1023


def dot_sym(name):
    for line in (DOT_BIN.parent / "SPEAK.sym").read_text().splitlines():
        if line.startswith(name + ":"):
            return int(line.split()[-1], 16)
    raise KeyError(name)


def test_buffer_is_256():
    assert dot_sym("payload_end") - dot_sym("payload") == 256


def test_pound_across_piece_boundary(m):
    r, reqs, _ = run(m, "a" * 255 + "\x60b")
    assert not r.carry and reqs[0].payload == b"a" * 255 + b"\xc2\xa3b"


PIECE = P["JP_CMD_PIECE"]
FIRST, LAST = P["JP_PIECE_FIRST"], P["JP_PIECE_LAST"]
OK = P["JP_ST_OK"]


def lpc(n):
    return bytes((i * 13 + (i >> 8)) & 0xFF for i in range(n))


def pieces(m):
    """(flags, data) of each PIECE the Pi model accepted."""
    return [(t[0], t[1:]) for c, t in m.pi.spoken if c == PIECE]


def raw_cmds(m):
    return [q.cmd for q in m.pi.reqs]


def test_file_1024_whole_1025_streams(m):
    data = lpc(1024)
    serve_file(m, data)
    r, reqs, _ = run(m, "-f lpc.bin")
    assert not r.carry and cmds(reqs) == [PHONEME, BYE] and reqs[0].payload == data
    m = NextMachine()
    data = lpc(1025)
    log = serve_file(m, data)
    r, _, msg = libhelp.run(m, "-e tm -f lpc.bin")
    assert not r.carry and msg is None and [c for c, _ in m.pi.spoken] == [PIECE, PIECE]
    assert pieces(m) == [(FIRST, data[:1023]), (LAST, data[1023:])] and log["closed"] == 2


def test_file_streams_in_order(m):
    data = lpc(5000)
    log = serve_file(m, data)
    r, _, msg = libhelp.run(m, "-e tm -f lpc.bin")
    got = pieces(m)
    assert not r.carry and msg is None and [f for f, _ in got] == [FIRST, 0, 0, 0, LAST]
    assert [len(d) for _, d in got] == [1023] * 4 + [908] and b"".join(d for _, d in got) == data
    assert raw_cmds(m)[-1] == BYE and log["closed"] == 2


def test_file_stream_two_full_pieces(m):
    data = lpc(2046)
    log = serve_file(m, data)
    r, _, msg = libhelp.run(m, "-e tm -f lpc.bin")
    assert not r.carry and msg is None and raw_cmds(m)[-1] == BYE and log["closed"] == 2
    assert pieces(m) == [(FIRST, data[:1023]), (LAST, data[1023:])]


def test_file_stream_65535(m):
    data = lpc(65535)
    log = serve_file(m, data)
    r, _, msg = libhelp.run(m, "-e tm -f lpc.bin", max_ms=200000)
    got = pieces(m)
    assert not r.carry and msg is None and [f for f, _ in got] == [FIRST] + [0] * 63 + [LAST]
    assert [len(d) for _, d in got] == [1023] * 64 + [63] and b"".join(d for _, d in got) == data
    assert raw_cmds(m)[-1] == BYE and log["closed"] == 2


def test_file_stream_waits_for_room(m):
    data = lpc(3000)
    serve_file(m, data)
    r, _, msg = libhelp.run(m, "-e tm -f lpc.bin",
                            pi_setup=lambda p: setattr(p, "job_status", [OK, P["JP_ST_FULL"]]))
    assert not r.carry and msg is None and raw_cmds(m).count(PIECE) == 4
    assert [f for f, _ in pieces(m)] == [FIRST, 0, LAST] and b"".join(d for _, d in pieces(m)) == data


def test_file_stream_break_stops(m):
    """BREAK goes down once the first piece is accepted. The second piece is read and queued before
    the next BREAK test; STOP drops it, so no PIECE follows the first."""
    data = lpc(5000)
    log = serve_file(m, data)
    held = lambda ms: 0xFE if m.pi.spoken else 0xFF
    m.keys = {0xFEFE: held, 0x7FFE: held}
    r, _, msg = libhelp.run(m, "-e tm -f lpc.bin")
    raw = raw_cmds(m)
    assert not r.carry and msg is None and raw[raw.index(PIECE):] == [PIECE, STOP, BYE]
    assert pieces(m) == [(FIRST, data[:1023])] and log["pos"] == 2046 and log["closed"] == 2


@pytest.mark.parametrize("lost", [0, 2, 4], ids=["first", "middle", "last"])
def test_file_stream_lost_piece_stops(m, lost):
    log = serve_file(m, lpc(5000))
    r, _, msg = libhelp.run(m, "-e tm -f lpc.bin",
                            pi_setup=lambda p: setattr(p, "job_status", [OK] * lost + [INVALID]))
    raw = raw_cmds(m)
    assert msg == "Not accepted by engine" and raw.count(PIECE) == lost + 1
    assert STOP in raw[len(raw) - raw[::-1].index(PIECE):] and raw[-1] == BYE
    assert log["pos"] == min(1023 * (lost + 1), 5000) and log["closed"] == 2


def drop_piece(n):
    """Pi setup: the nth PIECE request gets no reply, so the library reopens the link."""
    def setup(p):
        answer, seen = p._request, []

        def request(req):
            if req.cmd == PIECE:
                seen.append(req)
                if len(seen) == n:
                    p.reqs.append(req)
                    return
            answer(req)
        p._request = request
    return setup


def test_file_stream_reopen_in_last_piece_fails(m):
    data = lpc(1025)
    serve_file(m, data)
    r, _, msg = libhelp.run(m, "-e tm -f lpc.bin", pi_setup=drop_piece(2))
    raw = raw_cmds(m)
    assert msg == "Link lost" and len(m.pi.cmdlines) == 2 and pieces(m) == [(FIRST, data[:1023])]
    assert STOP in raw[len(raw) - raw[::-1].index(PIECE):] and raw[-1] == BYE


def test_file_stream_queued_not_stopped_by_later_failure(m):
    """-i fails after the last piece is answered: the queued stream is left to play."""
    data = lpc(1025)
    serve_file(m, data)

    def setup(p):
        answer = p._answer
        p._answer = lambda req: (libhelp.rep(req.cmd, req.seq, P["JP_ST_NODAEMON"])
                                 if req.cmd == STATUS and pieces(m)[-1:] and pieces(m)[-1][0] == LAST
                                 else answer(req))
    r, _, msg = libhelp.run(m, "-e tm -f lpc.bin -i", pi_setup=setup)
    raw = raw_cmds(m)
    assert msg == "Speech daemon not running" and pieces(m) == [(FIRST, data[:1023]), (LAST, data[1023:])]
    assert STATUS in raw and STOP not in raw and raw[-1] == BYE


TMS_LISTS = {0:["5220", "5200", "acorn"], 2: ["HELLO", "TIME"]}
TMS_SHOWN = shown(["5220", "5200", "acorn"]) + b"\x0d\x0d" + shown(["HELLO", "TIME"]) + b"\x0d"


@pytest.mark.parametrize("args,sel", [("-e tm -v acorn -l", [SELECT]), ("-v acorn -l", [])])
def test_list_words_on_tms(m, args, sel):
    r, reqs, msg = run(m, args, pi_setup=lambda p: setattr(p, "lists", TMS_LISTS))
    assert not r.carry and msg is None and cmds(reqs) == sel + [VOICE, LIST, LIST, LIST, LIST, BYE]
    assert list_reqs(reqs) == [b"\x00\x00\x00", b"\x01\x00\x00", b"\x02\x00\x00", b"\x00\xff\xff"]
    assert m.printed == TMS_SHOWN


def test_list_words_nodaemon_is_error(m):
    def setup(p):
        p.lists = {0: ["5220", "5200"]}
        answer = p._answer
        p._answer = lambda req: (libhelp.rep(req.cmd, req.seq, P["JP_ST_NODAEMON"])
                                 if req.cmd == LIST and req.payload[0] == 2 else answer(req))
    r, reqs, msg = run(m, "-l", pi_setup=setup)
    assert msg == "Speech daemon not running" and cmds(reqs)[-1] == BYE
    assert m.printed.startswith(shown(["5220", "5200"]))


def test_file_read_fails_after_open(m):
    log = serve_file(m, bytes(300))
    good_read, reads = m.esxdos[F_READ], []

    def f_read(mm):
        reads.append(mm.cpu.bc)
        if len(reads) == 1:
            return good_read(mm)
        mm.cpu.a, mm.carry = ESX_EIO, True

    m.esxdos[F_READ] = f_read
    r, reqs, _ = run(m, "-f lpc.bin")
    assert reads == [256, 44]
    wire = cmds(m.pi.reqs)              # pieces sent before the abort; BYE drops them
    assert r.carry and r.a == ESX_EIO and wire[-1] == BYE and APPEND in wire
    assert PHONEME not in wire and SPEAK not in wire
    assert log["closed"] == 2


DEFAULTS = P["JP_CMD_DEFAULTS"]
INVALID = P["JP_ST_INVALID"]


def test_store_settings(m):
    r, reqs, msg = run(m, "-S -e sp -s 140")
    assert not r.carry and msg is None
    assert cmds(reqs) == [SELECT, PARAM, DEFAULTS, BYE] and reqs[2].payload == b"\x01"


def test_reset_settings(m):
    r, reqs, msg = run(m, "-R hello")
    assert not r.carry and cmds(reqs) == [DEFAULTS, SPEAK, BYE] and reqs[0].payload == b"\x00"


@pytest.mark.parametrize("args", ["-S -R", "-R -S hi", "-S -R -S"])
def test_store_and_reset_bad(m, args):
    r, _, msg = run(m, args)
    assert msg == "Bad option" and sent(m) == b""


@pytest.mark.parametrize("args", ["-S", "-R"])
def test_store_alone_is_enough(m, args):
    r, reqs, msg = run(m, args)
    assert not r.carry and msg is None and cmds(reqs) == [DEFAULTS, BYE]


def test_store_after_refused_setting_reports_it(m):
    r, reqs, msg = run(m, "-S -v bogus", setting_status={VOICE: INVALID})
    assert msg == "Not accepted by engine" and cmds(reqs)[-1] == BYE


def test_keep_first_run_opens_and_leaves(m):
    r, reqs, msg = run(m, "-k hello")
    assert not r.carry and msg is None
    assert m.pi.cmdlines == [b"joshua link 5\n"] and cmds(reqs) == [SPEAK] and m.pi.link


def test_keep_second_run_attaches(m):
    run(m, "-k hello")
    r, reqs, msg = run(m, "-k again", keep_pi=True)
    assert not r.carry and msg is None
    assert m.pi.cmdlines == [] and 0x15 not in sent(m)
    assert cmds(reqs) == [SPEAK] and reqs[0].payload == b"again" and m.pi.link


def test_keep_after_link_gone(m):
    run(m, "-k hello")
    m.pi.kill()
    r, reqs, msg = run(m, "-k again", keep_pi=True)
    assert not r.carry and msg is None
    assert m.pi.cmdlines == [b"joshua link 5\n"] and cmds(reqs) == [SPEAK] and m.pi.link


@pytest.mark.parametrize("args,line,text", [("-k 20 hi", b"joshua link 20\n", b"hi"),
                                            ("-k 255 hi", b"joshua link 255\n", b"hi"),
                                            ("-k -- 5 apples", b"joshua link 5\n", b"5 apples"),
                                            ("-k hi", b"joshua link 5\n", b"hi")])
def test_keep_limit(m, args, line, text):
    r, reqs, msg = run(m, args)
    assert not r.carry and m.pi.cmdlines == [line] and reqs[0].payload == text


@pytest.mark.parametrize("args", ["-k 0 hi", "-k 256 hi", "-k 2x hi"])
def test_keep_limit_bad(m, args):
    r, _, msg = run(m, args)
    assert msg == "Bad option" and sent(m) == b""


def test_keep_alone(m):
    r, reqs, msg = run(m, "-k")
    assert not r.carry and msg is None and reqs == [] and m.pi.link and len(m.pi.cmdlines) == 1


def test_keep_job_fails_closes(m):
    r, reqs, msg = run(m, "-k hi", speak_status=INVALID)
    assert msg == "Not accepted by engine" and cmds(reqs)[-1] == BYE


def test_keep_with_reset_closes(m):
    r, reqs, msg = run(m, "-k -R")
    assert not r.carry and cmds(reqs) == [DEFAULTS, BYE]


def test_keep_with_wait_leaves(m):
    r, reqs, msg = run(m, "-k -w hello", pi_setup=lambda p: setattr(p, "finish_after_ms", 2000))
    assert not r.carry and msg is None and m.now_ms > 2000
    assert BYE not in cmds(reqs) and m.pi.link


def test_keep_final_wait_fails_closes(m):
    r, reqs, msg = run(m, "-k -q", drop_once={STOP})
    assert msg == "Link lost" and cmds(reqs)[-1] == BYE and not m.pi.link


def test_keep_no_pi(m):
    r, _, msg = run(m, "-k hi", pi=False)
    assert msg == NOPI_MSG


def test_plain_run_after_keep_opens(m):
    run(m, "-k hello")
    r, reqs, msg = run(m, "again", keep_pi=True)
    assert not r.carry and m.pi.cmdlines == [b"joshua link 10\n"] and cmds(reqs) == [SPEAK, BYE]


M_DOSVERSION, M_P3DOS, IDE_INTEGER_VAR = 0x88, 0x94, 0x01C9


def flag_stubs(m, carry=False, a=0, p3_ok=True):
    """M_DOSVERSION answering carry and A (NextZXOS mode: both clear); M_P3DOS logged and
    answering carry set when p3_ok. Log entries: (DE, C, B', C', H', DE')."""
    log = []

    def dosversion(mm):
        mm.cpu.a, mm.cpu.bc, mm.carry = a, 0x4E58, carry

    def p3dos(mm):
        c = mm.cpu
        log.append((c.de, c.bc & 0xFF, c.alt_bc >> 8, c.alt_bc & 0xFF, c.alt_hl >> 8, c.alt_de))
        mm.carry = p3_ok

    m.esxdos.update({M_DOSVERSION: dosversion, M_P3DOS: p3dos})
    return log


@pytest.mark.parametrize("st,value", [(bytes([0, 0, 16, 0, 0]), 0), (bytes([1, 0, 16, 0, 0]), 1),
                                      (bytes([1, 2, 14, 0, 0]), 3), (bytes([1, 255, 0, 0, 0]), 256)])
def test_flag_value(m, st, value):
    log = flag_stubs(m)
    r, reqs, msg = run(m, "-b s", status=lambda n, acc: st)
    assert not r.carry and msg is None and cmds(reqs) == [STATUS, BYE]
    assert log == [(IDE_INTEGER_VAR, 0, 0, 18, 1, value)]


def test_flag_letter_case(m):
    log = flag_stubs(m)
    run(m, "-b A", status=lambda n, acc: bytes(5))
    assert log[0][3] == 0
    log = flag_stubs(m)
    run(m, "-b z", status=lambda n, acc: bytes(5))
    assert log[0][3] == 25


@pytest.mark.parametrize("args", ["-b 1", "-b ss", "-b", "-b [ hi"])
def test_flag_letter_bad(m, args):
    log = flag_stubs(m)
    r, _, msg = run(m, args)
    assert msg == "Bad option" and sent(m) == b"" and log == []


@pytest.mark.parametrize("carry,a", [(False, 1), (True, 0)])
def test_flag_48k_or_esxdos_bad(m, carry, a):
    log = flag_stubs(m, carry=carry, a=a)
    r, _, msg = run(m, "-b s hi")
    assert msg == "Bad option" and sent(m) == b"" and log == []


def test_flag_not_nextzxos_bad(m):
    log = flag_stubs(m)
    m.esxdos[M_DOSVERSION] = lambda mm: (setattr(mm.cpu, "a", 0), setattr(mm.cpu, "bc", 0x0100),
                                         setattr(mm, "carry", False))
    r, _, msg = run(m, "-b s hi")
    assert msg == "Bad option" and sent(m) == b"" and log == []


def test_flag_no_link(m):
    log = flag_stubs(m)
    r, _, msg = run(m, "-b s hi", pi=False)
    assert msg == NOPI_MSG and log == []


def test_flag_job_fails_not_written(m):
    log = flag_stubs(m)
    r, _, msg = run(m, "-b s hi", speak_status=INVALID)
    assert msg == "Not accepted by engine" and log == []


def test_flag_break_not_written(m):
    log = flag_stubs(m)
    m.keys = {0xFEFE: 0xFE, 0x7FFE: 0xFE}      # BREAK held, as test_wait_break
    r, reqs, msg = run(m, "-b s hello", speak_status=P["JP_ST_FULL"])
    assert not r.carry and cmds(reqs)[-2:] == [STOP, BYE] and log == []


def test_flag_write_refused(m):
    log = flag_stubs(m, p3_ok=False)
    r, reqs, msg = run(m, "-b s", status=lambda n, acc: bytes(5))
    assert msg == "Bad option" and cmds(reqs) == [STATUS, BYE] and len(log) == 1


def test_flag_with_text(m):
    log = flag_stubs(m)
    r, reqs, msg = run(m, "-b s hello", status=lambda n, acc: bytes([1, 0, 16, 0, acc]))
    assert not r.carry and cmds(reqs) == [SPEAK, STATUS, BYE] and log[0][5] == 1


def test_flag_with_keep(m):
    log = flag_stubs(m)
    r, reqs, msg = run(m, "-k -b s hello", status=lambda n, acc: bytes(5))
    assert not r.carry and cmds(reqs) == [SPEAK, STATUS] and m.pi.link and log[0][5] == 0


def test_size():
    size = os.path.getsize(DOT_BIN)
    print(f"SPEAK: {size} bytes")
    assert size < 8192
