# SPDX-License-Identifier: GPL-3.0-or-later
"""The SVOX Pico engine (id 1), with language files from pi/scripts/fetch-pico.sh."""
import re
import shutil
import struct
import time
from pathlib import Path

import pytest

from daemon import *  # noqa: F401,F403 - constants, helpers and the reap_daemons fixture
from daemon import _P
from test_espeak import pitch_hz

PICO = _P["JP_ENG_PICO"]
PARAM_PITCH = _P["JP_PARAM_PITCH"]
LIST_VOICES = _P["JP_LIST_VOICES"]
SENTENCE = b"The quick brown fox jumps over the lazy dog."


def pico_daemon(tmp_path, langs=("en-GB",), **cfg):
    data = Path(tmp_path) / "pico"
    data.mkdir()
    pico_files(data, *langs)
    d = start_daemon(tmp_path, espeak_data=ESPEAK_DATA, pico_data=data, **cfg)
    d.pico = data
    return d


@pytest.fixture
def d(tmp_path):
    return pico_daemon(tmp_path)


def client(d):
    c = Client(d.sock)
    assert c.req(SELECT, bytes([PICO]))[0] == OK
    return c


def speak(d, c, text, timeout=20):
    """Output bytes of one SPEAK job."""
    start = frames_in(d.file_out) if Path(d.file_out).exists() else 0
    st, p = c.req(SPEAK, text)
    assert st == OK, "SPEAK status %#x" % st
    wait_done(c, p[0], timeout)
    return Path(d.file_out).read_bytes()[start * 4:]


def seconds(b):
    return len(b) / 4 / 44100


def peak_of(b):
    return max((abs(s) for (s,) in struct.iter_unpack("<h", b)), default=0)


def test_bitmap_has_pico(d):
    assert Client(d.sock).req(HELLO, HELLO_REQ)[1][3] & 0x02


def test_speaks(d):
    b = speak(d, client(d), b"hello world")
    assert 0.4 < seconds(b) < 3.0 and peak_of(b) > 2000


def test_voices_are_held_languages(tmp_path):
    d = pico_daemon(tmp_path, ("en-GB", "fr-FR"))
    shutil.copyfile(PICO_DATA / "de-DE_ta.bin", d.pico / "de-DE_ta.bin")
    assert list_all(client(d), LIST_VOICES)[0] == ["en-GB", "fr-FR"]


def test_voice_any_case(d):
    c = client(d)
    assert c.req(VOICE, b"en-gb")[0] == OK
    assert seconds(speak(d, c, b"hello")) > 0.2
    assert c.req(VOICE, b"xx-XX")[0] == NOROM
    assert c.req(VOICE, b"bad name!")[0] == INVALID


def test_no_data_norom(tmp_path):
    d = pico_daemon(tmp_path, ())
    c = client(d)
    assert c.req(HELLO, HELLO_REQ)[1][3] & 0x02
    assert c.req(SPEAK, b"hello")[0] == NOROM


def test_voice_removed_norom(tmp_path):
    d = pico_daemon(tmp_path, ("en-GB", "fr-FR"))
    c = client(d)
    assert c.req(VOICE, b"fr-FR")[0] == OK
    for f in d.pico.glob("fr-FR_*"):
        f.unlink()
    assert c.req(SPEAK, b"bonjour")[0] == NOROM
    assert c.req(VOICE, b"en-GB")[0] == OK
    assert seconds(speak(d, c, b"hello")) > 0.2


def test_load_failure_recovers(d):
    (d.pico / "xx-XX_ta.bin").write_bytes(bytes(1024))
    (d.pico / "xx-XX_a_sg.bin").write_bytes(bytes(1024))
    c = client(d)
    assert c.req(VOICE, b"xx-XX")[0] == OK
    assert speak(d, c, b"hello") == b""
    assert "JOSHUA_TEST pico restart" in d.log_text()
    assert c.req(VOICE, b"en-GB")[0] == OK
    assert seconds(speak(d, c, b"hello world")) > 0.4


def test_speed_changes_length(d):
    c = client(d)
    assert c.req(PARAM, bytes([PARAM_SPEED, 0]))[0] == OK
    slow = seconds(speak(d, c, SENTENCE))
    assert c.req(PARAM, bytes([PARAM_SPEED, 255]))[0] == OK
    fast = seconds(speak(d, c, SENTENCE))
    assert 0 < fast < slow * 0.7


def test_pitch_changes_pitch(d):
    c = client(d)
    assert c.req(PARAM, bytes([PARAM_PITCH, 0]))[0] == OK
    low = pitch_hz(speak(d, c, SENTENCE))
    assert c.req(PARAM, bytes([PARAM_PITCH, 255]))[0] == OK
    high = pitch_hz(speak(d, c, SENTENCE))
    assert high > low * 1.3


def test_user_markup_not_passed(d):
    speak(d, client(d), b'a <play file="x"> b')
    texts = re.findall(r"JOSHUA_TEST pico text (.*)", d.log_text())
    assert len(texts) == 1
    t = texts[0]
    assert t.count("<") == 4 and "<play" not in t and 'file="x"> b' in t


def test_stop_then_speak(tmp_path):
    d = pico_daemon(tmp_path, pace=1)
    c = client(d)
    st, p = c.req(SPEAK, SENTENCE + b" " + SENTENCE + b" " + SENTENCE)
    assert st == OK
    time.sleep(0.5)
    assert c.req(STOP)[0] == OK
    wait_done(c, p[0], 5)
    time.sleep(0.3)
    assert seconds(Path(d.file_out).read_bytes()) < 1.5
    assert seconds(speak(d, c, b"hello world")) > 0.4


def test_language_switch(tmp_path):
    d = pico_daemon(tmp_path, ("en-GB", "fr-FR"))
    c = client(d)
    en = speak(d, c, b"bonjour")
    assert c.req(VOICE, b"fr-FR")[0] == OK
    fr = speak(d, c, b"bonjour")
    assert seconds(en) > 0.2 and seconds(fr) > 0.2 and en != fr


def loud_rms(b):
    """RMS of the loudest tenth of the 20 ms windows of the left channel: the vowels,
    which are what is heard as loudness."""
    left = [l for (l, _r) in struct.iter_unpack("<hh", b)]
    win = 882
    pw = sorted(sum(v * v for v in left[i:i + win]) / win for i in range(0, len(left) - win, win))
    top = pw[-max(1, len(pw) // 10):]
    return (sum(top) / len(top)) ** 0.5


def test_level_near_espeak(d):
    """The loud parts of the speech from Pico within 0.8 to 1.25 of eSpeak's."""
    c = client(d)
    pico = loud_rms(speak(d, c, SENTENCE))
    assert c.req(SELECT, bytes([_P["JP_ENG_ESPEAK"]]))[0] == OK
    espeak = loud_rms(speak(d, c, SENTENCE))
    print("pico %.0f espeak %.0f ratio %.2f" % (pico, espeak, pico / espeak))
    assert 0.8 < pico / espeak < 1.25


def test_phoneme_invalid(d):
    assert client(d).req(PHONEME, b"\x01")[0] == INVALID
