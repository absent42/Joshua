# SPDX-License-Identifier: MIT
"""Version numbers: the release version in pi/Makefile and the component versions the Next code sends."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def makefile():
    return (ROOT / "pi" / "Makefile").read_text()


def release(text=None):
    """Major and minor of VERSION in pi/Makefile, or in text; a patch number may follow."""
    m = re.search(r"^VERSION \?= (\d+)\.(\d+)(?:\.\d+)?$", makefile() if text is None else text, re.M)
    assert m, "pi/Makefile has no VERSION line"
    return int(m.group(1)), int(m.group(2))


def release_text():
    """The whole VERSION value in pi/Makefile."""
    m = re.search(r"^VERSION \?= (\S+)$", makefile(), re.M)
    assert m, "pi/Makefile has no VERSION line"
    return m.group(1)


def test_release_parses_patch():
    assert release("VERSION ?= 0.6\n") == (0, 6)
    assert release("VERSION ?= 0.6.1\n") == (0, 6)
    for bad in ("VERSION ?= 0.6.\n", "VERSION ?= 0.6.1.2\n"):
        with pytest.raises(AssertionError):
            release(bad)


def equ(path, name):
    m = re.search(r"^%s\s+EQU\s+(\d+)\b" % name, (ROOT / path).read_text(), re.M)
    assert m, (path, name)
    return int(m.group(1))


def lib_version():
    return equ("next/lib/speech.asm", "SP_LIB_MAJOR"), equ("next/lib/speech.asm", "SP_LIB_MINOR")


def test_lib_version_in_headers():
    major, minor = lib_version()
    for path in ("next/lib/speech.h", "next/lib/speech.bas"):
        text = (ROOT / path).read_text()
        assert re.search(r"#define\s+SP_LIB_MAJOR\s+%d\b" % major, text), path
        assert re.search(r"#define\s+SP_LIB_MINOR\s+%d\b" % minor, text), path


def test_no_component_newer_than_release():
    currah = re.search(r'^CURRAH_VERSION: defm "(\d+)\.(\d+)"', (ROOT / "next/dot/currah.asm").read_text(), re.M)
    assert currah
    body = equ("next/currah/currah.inc", "CB_VERSION_MAJOR"), equ("next/currah/currah.inc", "CB_VERSION_MINOR")
    for name, v in (("library", lib_version()), ("Currah body", body),
                    ("CURRAH launcher", (int(currah.group(1)), int(currah.group(2))))):
        assert v <= release(), name


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="pwsh not found")
def test_release_script_refuses_other_version():
    major, minor = release()
    other = "%d.%d" % (major, minor + 1)
    r = subprocess.run([shutil.which("pwsh"), "-NoProfile", "-File", str(ROOT / "scripts" / "release.ps1"),
                        "-Version", other], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode != 0
    assert "pi\\Makefile has VERSION %s" % release_text() in r.stdout + r.stderr, r.stdout + r.stderr
    assert not (ROOT / "build" / "release" / ("joshua-%s" % other)).exists()
