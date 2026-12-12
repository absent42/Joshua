# SPDX-License-Identifier: GPL-3.0-or-later
"""How the text engines read plain text: capitals, Spanish, accented letters and symbols."""
import os
import wave
from pathlib import Path

import pytest

from daemon import *  # noqa: F401,F403 - constants, helpers and the reap_daemons fixture
from daemon import _P

ESPEAK = _P["JP_ENG_ESPEAK"]
PICO = _P["JP_ENG_PICO"]


def text_daemon(tmp_path):
    data = Path(tmp_path) / "pico"
    data.mkdir()
    pico_files(data, "en-GB", "es-ES")
    return start_daemon(tmp_path, espeak_data=ESPEAK_DATA, pico_data=data)


def render(d, engine, voice, text):
    """Output bytes of one SPEAK job (16-bit stereo, 44100 Hz) on a new client."""
    c = Client(d.sock)
    assert c.req(SELECT, bytes([engine]))[0] == OK
    assert c.req(VOICE, voice)[0] == OK
    start = frames_in(d.file_out) * 4 if Path(d.file_out).exists() else 0
    st, p = c.req(SPEAK, text)
    assert st == OK, "SPEAK status %#x" % st
    wait_done(c, p[0], 20)
    return Path(d.file_out).read_bytes()[start:]


def seconds(b):
    return len(b) / 4 / 44100


def keep(name, b):
    """Write tests/out/listen/<name>.wav when LISTEN_WRITE=1."""
    if os.environ.get("LISTEN_WRITE") != "1":
        return
    out = ROOT / "tests" / "out" / "listen"
    out.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out / (name + ".wav")), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b)


UPPER = b"YOU ARE IN A DARK ROOM. THERE IS A SMALL BRASS LAMP HERE."
LOWER = b"You are in a dark room. There is a small brass lamp here."
# spells: True when the engine takes over 1.1 times as long for the capitals
ENGINES = [("espeak", ESPEAK, b"en", False), ("pico", PICO, b"en-GB", True)]


@pytest.mark.parametrize("name,engine,voice,spells", ENGINES)
def test_capitals(tmp_path, name, engine, voice, spells):
    d = text_daemon(tmp_path)
    up, low = render(d, engine, voice, UPPER), render(d, engine, voice, LOWER)
    keep("caps-%s-upper" % name, up)
    keep("caps-%s-lower" % name, low)
    assert seconds(low) > 2.0
    assert (seconds(up) > 1.1 * seconds(low)) == spells, (seconds(up), seconds(low))


SPANISH = "¿Dónde está el niño? ¡Allí, junto al árbol!".encode()
ACCENTS = "á é í ó ú ü ñ Á É Í Ó Ú Ü Ñ ¿ ¡".encode()
ENGLISH = ["That costs £5.".encode(), "© 1984 Aventuras AD.".encode(), b"The `key` is here."]
SPANISH_VOICES = [("espeak-es", ESPEAK, b"es"), ("pico-es", PICO, b"es-ES")]
ENGLISH_VOICES = [("espeak-en", ESPEAK, b"en"), ("pico-en", PICO, b"en-GB")]


@pytest.mark.parametrize("name,engine,voice", SPANISH_VOICES)
def test_spanish_speaks(tmp_path, name, engine, voice):
    d = text_daemon(tmp_path)
    for tag, text in (("sentence", SPANISH), ("accents", ACCENTS)):
        b = render(d, engine, voice, text)
        keep("%s-%s" % (name, tag), b)
        assert seconds(b) > 0.5, (name, tag, seconds(b))


@pytest.mark.parametrize("name,engine,voice", SPANISH_VOICES)
def test_each_accent_is_spoken(tmp_path, name, engine, voice):
    """Each accented letter, sent alone, is accepted and makes sound."""
    d = text_daemon(tmp_path)
    for ch in "áéíóúüñÁÉÍÓÚÜÑ":
        b = render(d, engine, voice, ch.encode())
        # eSpeak NG speaks a lone "ó" in 0.17 s
        assert seconds(b) > 0.1 and any(b), (name, ch, seconds(b))


@pytest.mark.parametrize("name,engine,voice", ENGLISH_VOICES)
def test_english_symbols_speak(tmp_path, name, engine, voice):
    d = text_daemon(tmp_path)
    for i, text in enumerate(ENGLISH):
        b = render(d, engine, voice, text)
        keep("%s-symbol%d" % (name, i), b)
        assert seconds(b) > 0.5, (name, text, seconds(b))
