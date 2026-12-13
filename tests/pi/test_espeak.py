# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib
import re
import shutil
import struct
import time
from pathlib import Path

import pytest

from daemon import *  # noqa: F401,F403 - constants, helpers and the reap_daemons fixture

PANGRAM = b"The quick brown fox jumps over the lazy dog."
# en, default parameters, dev container build of eSpeak NG 1.52.0. Tied to that toolchain: after a
# compiler or libm change, record it again only once the output is known to be unchanged by ear.
EN_PANGRAM_SHA256 = "50aee0625d67c7c89053609ff382584ec6ab01492349522a2e836fc9ec6f3acc"


@pytest.fixture
def d(tmp_path):
    return start_daemon(tmp_path, espeak_data=ESPEAK_DATA)


def pcm(d, c, text, voice=None):
    """Output bytes of one SPEAK job, after VOICE when voice is given."""
    if voice is not None:
        assert c.req(VOICE, voice)[0] == OK
    start = frames_in(d.file_out) * 4 if Path(d.file_out).exists() else 0
    wait_done(c, c.req(SPEAK, text)[1][0], 15)
    return Path(d.file_out).read_bytes()[start:]


def first_pcm(tmp_path, name, text, voice=None):
    """Output of the first job of a fresh daemon: the only job whose samples repeat, since eSpeak
    carries its pitch flutter from one utterance to the next."""
    p = tmp_path / name
    p.mkdir()
    d = start_daemon(p, espeak_data=ESPEAK_DATA)
    try:
        return pcm(d, Client(d.sock), text, voice)
    finally:
        d.stop()


def pitch_hz(b):
    """Median pitch of the louder windows, by autocorrelation of the left channel at 11025 Hz."""
    left = [l for (l, _r) in struct.iter_unpack("<hh", b)]
    x = [sum(left[i:i + 4]) / 4 for i in range(0, len(left) - 3, 4)]
    win = 512
    loud = [i for i in range(0, len(x) - win - 184, win)
            if sum(v * v for v in x[i:i + win]) / win > 1500 ** 2]
    step = max(1, len(loud) // 40)
    found = []
    for i in loud[::step]:
        w = x[i:i + win + 184]
        best = max(range(27, 185), key=lambda lag: sum(w[k] * w[k + lag] for k in range(win)))
        found.append(11025 / best)
    found.sort()
    return found[len(found) // 2]


def test_bitmap_has_espeak(d):     assert Client(d.sock).req(HELLO, HELLO_REQ)[1][3] & 0x01


def test_speaks(d):
    c = Client(d.sock); t = c.req(SPEAK, b"hello world")[1][0]; wait_done(c, t, 10); n = frames_in(d.file_out)
    assert 0.4 < n / 44100 < 3.0 and peak(d.file_out) > 2000
    time.sleep(0.5); assert frames_in(d.file_out) == n      # done means the engine has stopped producing audio


def test_callback_runs_on_synthesis_thread(d):  # thread id in speak_text equals the one in the callback
    c = Client(d.sock)
    wait_done(c, c.req(SPEAK, b"hello")[1][0], 10)
    log = d.log_text()
    caller = re.findall(r"JOSHUA_TEST espeak speak_text thread (\d+)", log)
    callback = re.findall(r"JOSHUA_TEST espeak callback thread (\d+)", log)
    assert len(caller) == 1 and callback and set(callback) == set(caller)


def test_speed_changes_length(d):  # speed 255 output is shorter than speed 60 output for the same text
    c = Client(d.sock)
    text = b"the quick brown fox jumps over the lazy dog"
    assert c.req(PARAM, bytes([PARAM_SPEED, 60]))[0] == OK
    wait_done(c, c.req(SPEAK, text)[1][0], 15)
    slow = frames_in(d.file_out)
    assert c.req(PARAM, bytes([PARAM_SPEED, 255]))[0] == OK
    wait_done(c, c.req(SPEAK, text)[1][0], 15)
    fast = frames_in(d.file_out) - slow
    assert 0 < fast < slow * 0.75


def test_voice(d):                 c = Client(d.sock); assert c.req(VOICE, b"en-us")[0] == OK and c.req(VOICE, b"nosuchvoice")[0] == INVALID


def test_phoneme_invalid(d):       assert Client(d.sock).req(PHONEME, b"\x01")[0] == INVALID


def test_silent_text_completes(d): c = Client(d.sock); t = c.req(SPEAK, b"   ")[1][0]; wait_done(c, t, 5)   # text that makes no sound still finishes


def test_utf8(d):                  assert Client(d.sock).req(SPEAK, "café".encode())[0] == OK


def test_loud_peaks_are_not_gain_reduced_by_espeak(d):
    # eSpeak cuts its gain abruptly when a sample would overflow. At a volume under the daemon's
    # soft limit the peaks, scaled back up, pass full scale only when eSpeak was not doing that.
    c = Client(d.sock)
    text = b"The quick brown fox jumps over the lazy dog."
    assert c.req(PARAM, bytes([PARAM_VOLUME, 64]))[0] == OK
    wait_done(c, c.req(SPEAK, text)[1][0], 15)
    quiet = peak(d.file_out)
    assert quiet < 24576 and quiet * 255 / 64 > 40000
    n = frames_in(d.file_out)
    assert c.req(PARAM, bytes([PARAM_VOLUME, 255]))[0] == OK
    wait_done(c, c.req(SPEAK, text)[1][0], 15)
    loud = max(abs(s) for s in samples(d.file_out)[2 * n:])
    assert 24576 < loud <= 32767


def test_default_voice_unchanged(d):
    # eSpeak carries its pitch flutter from one utterance to the next, so only the first job of a
    # fresh daemon is repeatable.
    a = pcm(d, Client(d.sock), PANGRAM)
    assert len(a) > 44100
    assert hashlib.sha256(a).hexdigest() == EN_PANGRAM_SHA256


def test_voice_variant_accepted(d):
    c = Client(d.sock)
    for v in (b"en+f3", b"en-us+klatt", b"EN+f3", b"en+Mr serious", b"en+whisper"):
        assert c.req(VOICE, v)[0] == OK, v


def test_voice_variant_refused(d):
    c = Client(d.sock)
    assert c.req(VOICE, b"fr")[0] == OK
    for v in (b"en+nosuch", b"en+", b"+f3", b"en+f3+m1", b"en+3", b"en+F3",
              b"en+../en", b"en+!v/f3", b"en+f3/", b"nosuch+f3"):
        assert c.req(VOICE, v)[0] == INVALID, v
    assert d.session_dump(c)["voice"] == "fr"


def test_variant_changes_output(tmp_path):
    plain = first_pcm(tmp_path, "a", PANGRAM, b"en")
    f3 = first_pcm(tmp_path, "b", PANGRAM, b"en+f3")
    assert len(f3) > 44100 and f3 != plain


def test_variant_change_reloads(d):
    c = Client(d.sock)
    f3 = pitch_hz(pcm(d, c, PANGRAM, b"en+f3"))
    m3 = pitch_hz(pcm(d, c, PANGRAM, b"en+m3"))
    assert f3 > 1.4 * m3


def test_variant_then_plain(d):
    c = Client(d.sock)
    plain = pitch_hz(pcm(d, c, PANGRAM, b"en"))
    assert pitch_hz(pcm(d, c, PANGRAM, b"en+f3")) > 1.4 * plain
    assert abs(pitch_hz(pcm(d, c, PANGRAM, b"en")) - plain) < 0.1 * plain


def test_voice_name_with_variant_speaks(tmp_path):
    # eSpeak reaches a voice given by name by another route than a language code, and with a
    # variant the samples differ slightly; the variant must still be applied.
    plain = first_pcm(tmp_path, "a", PANGRAM, b"English (America)")
    named = first_pcm(tmp_path, "b", PANGRAM, b"English (America)+f3")
    assert len(named) > 44100 and pitch_hz(named) > 1.4 * pitch_hz(plain)


def test_variant_with_space_speaks(tmp_path):
    plain = first_pcm(tmp_path, "a", PANGRAM, b"en")
    spaced = first_pcm(tmp_path, "b", PANGRAM, b"en+Mr serious")
    assert len(spaced) > 44100 and spaced != plain


def test_variant_starting_with_digit_refused(tmp_path):
    # eSpeak reads '+' and a digit as a numbered variant (m1..m8, f1..f5), not a file name.
    data = tmp_path / "data"
    shutil.copytree(ESPEAK_DATA, data)
    shutil.copyfile(data / "voices" / "!v" / "f3", data / "voices" / "!v" / "3x")
    d = start_daemon(tmp_path, espeak_data=data)
    assert Client(d.sock).req(VOICE, b"en+3x")[0] == INVALID


def test_language_code_selects_its_voice(tmp_path):
    # en-gb, fr-fr and es-mx are language codes of a voice, not voice file names.
    for code, same in ((b"en-gb", b"en"), (b"fr-fr", b"fr"), (b"es-mx", b"es-419")):
        got = first_pcm(tmp_path, code.decode(), PANGRAM, code)
        assert len(got) > 44100, code
        assert got == first_pcm(tmp_path, same.decode(), PANGRAM, same), code


def test_languages_change_output(tmp_path):
    en = first_pcm(tmp_path, "en", PANGRAM, b"en")
    for code in (b"fr", b"de", b"es", b"it"):
        got = first_pcm(tmp_path, code.decode(), PANGRAM, code)
        assert len(got) > 44100 and got != en, code


def test_every_listed_language_speaks(d):
    # Every code LIST gives: a code VOICE takes but eSpeak cannot load plays nothing.
    c = Client(d.sock)
    voices, _ = list_all(c, 0)
    silent = [v for v in voices if not pcm(d, c, b"1", v.encode())]
    assert not silent, silent


def test_klatt_changes_output(tmp_path):
    plain = first_pcm(tmp_path, "a", PANGRAM, b"en")
    k = first_pcm(tmp_path, "b", PANGRAM, b"en+klatt")
    assert len(k) > 44100 and k != plain
    assert first_pcm(tmp_path, "c", PANGRAM, b"en+klatt4") != k


def test_no_variant_folder(tmp_path):
    data = tmp_path / "data"
    shutil.copytree(ESPEAK_DATA, data, ignore=shutil.ignore_patterns("!v"))
    d = start_daemon(tmp_path, espeak_data=data)
    c = Client(d.sock)
    assert c.req(VOICE, b"en+f3")[0] == INVALID
    assert len(pcm(d, c, PANGRAM, b"en")) > 44100


SENTENCES = b"Shall we play a game? How about a nice game of chess."


def test_marks_in_order(tmp_path):
    d = start_daemon(tmp_path, espeak_data=ESPEAK_DATA, pace=1)
    c = Client(d.sock)
    words = {m.start() + 1: len(m.group()) for m in re.finditer(rb"[A-Za-z]+", SENTENCES)}
    t = c.req(SPEAK, SENTENCES)[1][0]
    seen, end = [], time.monotonic() + 15
    while not ticket_done(c.req(STATUS)[1][4], t):
        st, p = c.req(MARK)
        assert st == OK and len(p) == 5
        if p[4] and p[1] | p[2]:
            assert p[0] == t
            seen.append((p[1] | p[2] << 8, p[3]))
        assert time.monotonic() < end
        time.sleep(0.02)
    pos = [s[0] for s in seen]
    assert pos == sorted(pos)
    assert all(words.get(p) == n for p, n in seen), seen
    assert len(set(pos)) >= 8 and max(pos) > SENTENCES.index(b"How")
    wait_until(lambda: c.req(MARK) == (OK, IDLE_MARK), 1.0)


def test_list_has_en_and_f3(d):
    c = Client(d.sock)
    voices, _ = list_all(c, 0)
    variants, _ = list_all(c, 1)
    assert "en" in voices and "fr" in voices
    assert len({v.lower() for v in voices}) == len(voices)
    assert "f3" in variants and "klatt4" in variants
    for v in voices[:5]:
        assert c.req(VOICE, v.encode())[0] == OK, v
    for v in variants[:5]:
        assert c.req(VOICE, b"en+" + v.encode())[0] == OK, v

