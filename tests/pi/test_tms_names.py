# SPDX-License-Identifier: GPL-3.0-or-later
import os
import re
import struct
import subprocess
from pathlib import Path

import pytest

from daemon import *  # noqa: F401,F403 - constants, helpers and the reap_daemons fixture
from test_client import CLIENT
from test_tms5220 import SIL, U1, V1, V2, dump, pack, sel4, want_frames

TALKIE = env_dir("TALKIE_DIR")

ONE = pack([V1, V1, V2, V2])
TWO = pack([U1, U1, V2, SIL, V1])


def source(words):
    """A Talkie-style source holding each (name, bytes) as an array spNAME."""
    return "".join("uint8_t sp%s[] PROGMEM = {%s};\n" % (n, ",".join("0x%02X" % b for b in data))
                   for n, data in words)


FIX = source([("ONE", ONE), ("TWO", TWO)])


def pcm(raw):
    """S16LE samples of raw output bytes, channels interleaved."""
    return [s for (s,) in struct.iter_unpack("<h", raw[:len(raw) // 2 * 2])]


def install(tmp_path, text, *args, sock=None):
    """joshua vocab install of a source file into tmp_path/voc."""
    f = tmp_path / ("src%d.ino" % len(list(tmp_path.glob("src*.ino"))))
    f.write_text(text)
    conf = tmp_path / "v.conf"
    conf.write_text("vocab_dir = %s\n" % (tmp_path / "voc"))
    e = dict(os.environ, JOSHUA_CONF=str(conf), JOSHUA_SOCK=sock or str(tmp_path / "none.sock"),
             JOSHUA_CARD_ROOT=str(tmp_path / "nocard"))
    p = subprocess.run([str(CLIENT), "vocab", "install", str(f)] + list(args), capture_output=True,
                       text=True, timeout=30, env=e)
    assert p.returncode == 0, p.stderr
    return p.stdout


def daemon(tmp_path, sub, **config):
    (tmp_path / sub).mkdir()
    return start_daemon(tmp_path / sub, vocab_dir=tmp_path / "voc", **config)


def play(tmp_path, sub, *datas, voice=None, **config):
    """out.raw after each PHONEME in turn, on a daemon of its own."""
    d = daemon(tmp_path, sub, **config)
    c = sel4(d)
    if voice:
        assert c.req(VOICE, voice)[0] == OK
    t = None
    for data in datas:
        st, p = c.req(PHONEME, data)
        assert st == OK, (data, st)
        t = p[0]
    wait_done(c, t, 20)
    out = Path(d.file_out).read_bytes()
    d.stop()
    return out


@pytest.fixture
def fix(tmp_path):
    install(tmp_path, FIX, "fix")
    return tmp_path


def test_name_plays_like_its_data(fix):
    assert play(fix, "a", b"\xffONE", voice=b"fix") == play(fix, "b", ONE)


def test_sentence_is_words_in_order(fix):
    both = play(fix, "a", b"\xffONE TWO", voice=b"fix")
    one, two = play(fix, "b", ONE), play(fix, "c", TWO)
    assert both.startswith(one) and abs(len(both) - len(one) - len(two)) <= 2 * 4
    # TWO follows ONE in one job, so the resampler starts it up to one input sample off
    # the phase of TWO alone: each sample within 1/16 of TWO's peak, over the shorter length.
    rest, alone = pcm(both[len(one):]), pcm(two)
    tol = max(abs(x) for x in alone) // 16
    assert max(abs(x - y) for x, y in zip(rest, alone)) <= tol
    assert both != play(fix, "d", b"\xffTWO ONE", voice=b"fix")


def test_borrow_with_slash(fix):
    assert play(fix, "a", b"\xfffix/ONE") == play(fix, "b", ONE)


def test_chip_voice_forces_chip(fix):
    got = play(fix, "a", b"\xfffix/ONE", voice=b"5200")
    assert got == play(fix, "b", ONE, voice=b"5200") and got != play(fix, "c", ONE)


def test_vocab_chip_used(fix):
    install(fix, FIX, "old", "5200")
    on5200 = play(fix, "a", ONE, voice=b"5200")
    assert play(fix, "b", b"\xffONE", voice=b"old") == on5200
    assert play(fix, "c", ONE, voice=b"old") == on5200


def test_bare_name_needs_vocab(fix):
    assert sel4(daemon(fix, "a")).req(PHONEME, b"\xffONE")[0] == INVALID
    c = sel4(daemon(fix, "b", tms_vocab="fix"))
    assert c.req(PHONEME, b"\xffONE")[0] == OK
    assert c.req(VOICE, b"5220")[0] == OK and c.req(PHONEME, b"\xffONE")[0] == OK
    assert sel4(daemon(fix, "c", tms_vocab="gone")).req(PHONEME, b"\xffONE")[0] == INVALID


def test_unknown_or_empty_invalid(fix):
    c = sel4(daemon(fix, "a"))
    assert c.req(VOICE, b"fix")[0] == OK
    for data in (b"\xffNOPE", b"\xffnope/ONE", b"\xff", b"\xff   ", b"\xffONE NOPE", b"\xff/ONE", b"\xfffix/"):
        assert c.req(PHONEME, data)[0] == INVALID, data


def test_names_ignore_case(fix):
    d = daemon(fix, "a")
    c = sel4(d)
    assert c.req(VOICE, b"FIX")[0] == OK
    assert c.req(PHONEME, b"\xffone")[0] == OK
    wait_done(c, c.req(PHONEME, b"\xffFIX/one")[1][0], 20)
    assert Path(d.file_out).read_bytes() == play(fix, "b", ONE, ONE)


def test_list_voices(fix):
    install(fix, FIX, "a")
    c = sel4(daemon(fix, "d"))
    assert list_all(c, 0)[0] == ["5220", "5200", "a", "fix"]
    assert list_all(c, 1)[0] == []
    assert c.req(VOICE, b"a")[0] == OK and c.req(VOICE, b"gone")[0] == INVALID


def test_list_words_paging(tmp_path):
    words = ["WORD%04d" % i for i in range(60)]
    install(tmp_path, source([(w, pack([V1])) for w in words]), "big")
    c = sel4(daemon(tmp_path, "a", espeak_data=ESPEAK_DATA))
    assert c.req(LIST, bytes([LIST_WORDS, 0, 0])) == (OK, b"\x00")
    assert c.req(VOICE, b"big")[0] == OK
    names, pages = list_all(c, LIST_WORDS)
    assert names == words and len(pages) > 1
    assert c.req(SELECT, b"\x00")[0] == OK
    assert c.req(LIST, bytes([LIST_WORDS, 0, 0])) == (OK, b"\x00")
    c = sel4(daemon(tmp_path, "b", tms_vocab="big"))
    assert list_all(c, LIST_WORDS)[0] == words
    assert c.req(VOICE, b"5200")[0] == OK and list_all(c, LIST_WORDS)[0] == words


def test_rescan_on_roms(tmp_path):
    c = sel4(daemon(tmp_path, "a"))
    install(tmp_path, FIX, "fix")
    assert list_all(c, 0)[0] == ["5220", "5200"]
    assert c.req(ROMS)[0] == OK
    assert list_all(c, 0)[0] == ["5220", "5200", "fix"]
    assert c.req(VOICE, b"fix")[0] == OK and c.req(PHONEME, b"\xffONE")[0] == OK


def test_rescan_while_names_play(fix):  # pace=1: the job is still playing at the ROMS
    sentence = b"\xff" + b" ".join([b"ONE", b"TWO"] * 6)
    want = play(fix, "a", sentence, voice=b"fix")
    d = daemon(fix, "b", pace=1)
    c = sel4(d)
    assert c.req(VOICE, b"fix")[0] == OK
    t = c.req(PHONEME, sentence)[1][0]
    wait_until(lambda: Path(d.file_out).exists() and frames_in(d.file_out) > 0, 2)
    (fix / "voc" / "fix.voc").unlink()
    assert c.req(ROMS)[0] == OK
    assert list_all(c, 0)[0] == ["5220", "5200"]
    assert not ticket_done(c.req(STATUS)[1][4], t)
    wait_done(c, t, 10)
    assert Path(d.file_out).read_bytes() == want


def test_damaged_vocab_skipped(fix):
    good = (fix / "voc" / "fix.voc").read_bytes()
    (fix / "voc" / "bad.voc").write_bytes(good[:len(good) - 3])
    (fix / "voc" / "Fix2.voc").write_bytes(good)
    d = daemon(fix, "a")
    assert d.log_has("vocabulary bad ")
    assert d.log_has("vocabulary file Fix2.voc has a bad name, skipped")
    assert list_all(sel4(d), 0)[0] == ["5220", "5200", "fix"]


def frames_of(voice, data):
    """Frames at 44100 Hz for data played whole, from the decoder dump."""
    return len(dump(voice, data)[0]) * 44100 / 8000


def test_word_over_1024_plays_whole(tmp_path):
    long = pack([V1, V2] * 160, stop=False)
    assert len(long) == 2000
    install(tmp_path, source([("LONG", long)]), "fix")
    d = daemon(tmp_path, "a")
    c = sel4(d)
    assert c.req(VOICE, b"fix")[0] == OK
    wait_done(c, c.req(PHONEME, b"\xffLONG")[1][0], 20)
    assert abs(frames_in(d.file_out) - want_frames("5220", long)) < 100


@pytest.mark.skipif(not TALKIE or not list(Path(TALKIE).rglob("Demo_Toms_Diner.ino")),
                    reason="TALKIE_DIR not set or has no Demo_Toms_Diner.ino")
def test_diner_by_name(tmp_path):
    f = next(Path(TALKIE).rglob("Demo_Toms_Diner.ino"))
    assert install(tmp_path, f.read_text(errors="replace")).startswith("installed diner 1 words")
    d = daemon(tmp_path, "a")
    c = sel4(d)
    assert c.req(VOICE, b"diner")[0] == OK
    wait_done(c, c.req(PHONEME, b"\xffDINER")[1][0], 30)
    body = re.search(r"spDINER\[\]\s*PROGMEM\s*=\s*\{([^}]*)\}", f.read_text(errors="replace")).group(1)
    data = bytes(int(h, 16) for h in re.findall(r"0x[0-9A-Fa-f]{1,2}", body))
    assert len(data) == 24067
    assert abs(frames_in(d.file_out) - frames_of("5220", data)) < 100
