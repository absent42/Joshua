# SPDX-License-Identifier: MIT
"""scripts/release.ps1 -Version <pi/Makefile VERSION>: release folder in three parts (joshua for the card, docs, dev),
READ-ME-FIRST.txt and the licences at the top, empty card folders in the zip, no ROM bytes."""
import importlib.util
import re
import shutil
import subprocess
import zipfile

import pytest

import localenv
from libhelp import ROOT

VERSION = re.search(r"^VERSION \?= (\S+)$", (ROOT / "pi" / "Makefile").read_text(), re.M).group(1)
SCRIPT = ROOT / "scripts" / "release.ps1"
REL = ROOT / "build" / "release"
PI_ZIP = REL / ("joshua-pi-%s.zip" % VERSION)
JSPI = REL / "JSPI"
JSEND = ROOT / "build" / "JSEND"
OUT = REL / ("joshua-%s" % VERSION)
OUT_ZIP = REL / ("joshua-%s.zip" % VERSION)
CARD = OUT / "joshua"
ZIP_CARD = "joshua-%s/joshua/" % VERSION
SJASM = localenv.sjasmplus()
ROM_PATH = localenv.zx48_rom()
CF_SIZE = 0x4592

PWSH = shutil.which("pwsh")
pytestmark = [
    pytest.mark.skipif(PWSH is None, reason="pwsh not found"),
    pytest.mark.skipif(not SJASM.exists(), reason="sjasmplus not found: set SJASMPLUS"),
    pytest.mark.skipif(not PI_ZIP.exists(), reason="Pi release zip not built"),
]

_spec = importlib.util.spec_from_file_location("nextbas", ROOT / "scripts" / "nextbas.py")
nextbas = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nextbas)


@pytest.fixture(scope="module")
def release():
    made = not JSPI.exists()
    if made:
        JSPI.write_bytes(bytes(range(16)))
    try:
        r = subprocess.run([PWSH, "-NoProfile", "-File", str(SCRIPT), "-Version", VERSION],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        assert r.returncode == 0, r.stdout + r.stderr
        yield OUT
    finally:
        if made:
            JSPI.unlink()


ASM = ("hello", "ticker", "game", "voices", "chip")
EXAMPLES = sorted(["examples/asm/%s.%s" % (n, e) for n in ASM for e in ("bas", "bin")] + [
    "examples/c/hello.bas", "examples/c/hello.bin",
    "examples/boriel/hello.nex", "examples/boriel/game.nex", "examples/basic/falken.bas"])


def files(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def tokenised(rel):
    return nextbas.convert((ROOT / rel).read_bytes().decode("latin-1"))


def test_release_layout(release):
    card = release / "joshua"
    assert files(card) == sorted([
        "SPEAK", "JSEND", "JSPI", "install.bas", "update.bas", "uninstall.bas", "demo.bas",
        "joshua-pi-%s.zip" % VERSION, "currah/CURRAH", "currah/currah.bas"] + EXAMPLES)
    assert not list(release.rglob("*test.bas"))
    assert not (card / "stest.bas").exists() and not (card / "iuart.bas").exists()
    assert (card / "JSEND").read_bytes() == JSEND.read_bytes()
    assert (card / "JSPI").read_bytes() == JSPI.read_bytes()
    demo = (ROOT / "next/demo/demo.txt").read_bytes().decode("latin-1")
    assert (card / "demo.bas").read_bytes() == nextbas.convert("#autostart 1\n1 LET t=0\n" + demo)
    for d in ("roms", "pico"):
        assert (card / d).is_dir() and not list((card / d).iterdir()), d
    assert (card / "currah" / "CURRAH").stat().st_size == CF_SIZE
    src = (ROOT / "next/currah/currah.txt").read_bytes().decode("latin-1")
    assert (card / "currah/currah.bas").read_bytes() == nextbas.convert(src)
    joshua = (ROOT / "next/install/joshua.txt").read_bytes().decode("latin-1")
    for j, bas in enumerate(("install.bas", "update.bas", "uninstall.bas"), 1):
        src = "#autostart 1\n1 LET j=%d: LET t=0: LET xf=0\n" % j + joshua.replace("@VERSION@", VERSION)
        src = nextbas.select(src, ("install", "update", "uninstall")[j - 1])
        assert (card / bas).read_bytes() == nextbas.convert(src), bas
    assert (card / ("joshua-pi-%s.zip" % VERSION)).read_bytes() == PI_ZIP.read_bytes()


def test_release_examples(release):
    ex = release / "joshua" / "examples"
    for n in ASM:
        assert (ex / "asm" / (n + ".bin")).read_bytes() == (ROOT / "build" / (n + ".bin")).read_bytes(), n
        bas = (ex / "asm" / (n + ".bas")).read_bytes()
        assert bas == tokenised("next/examples/loaders/%s.txt" % n), n
        assert ('"%s.bin"' % n).encode() in bas, n
    assert (ex / "c/hello.bin").read_bytes() == (ROOT / "next/prebuilt/hello_c.bin").read_bytes()
    assert (ex / "c/hello.bas").read_bytes() == tokenised("next/examples/loaders/hello_c.txt")
    assert b'"hello.bin"' in (ex / "c/hello.bas").read_bytes()
    for n in ("hello", "game"):
        assert (ex / "boriel" / (n + ".nex")).read_bytes() == (ROOT / "next/prebuilt" / (n + ".nex")).read_bytes()
    assert (ex / "basic/falken.bas").read_bytes() == tokenised("next/examples/falken.bas")


def test_release_zip_has_examples(release):
    names = zipfile.ZipFile(OUT_ZIP).namelist()
    for f in EXAMPLES:
        assert ZIP_CARD + f in names, f


def test_release_top(release):
    assert sorted(p.name for p in release.iterdir()) == [
        "LICENSE-GPL3", "LICENSE-MIT", "LICENSING.md", "READ-ME-FIRST.txt", "dev", "docs", "joshua"]
    for name in ("LICENSE-GPL3", "LICENSE-MIT", "LICENSING.md"):
        assert (release / name).read_bytes() == (ROOT / name).read_bytes(), name


def test_release_read_me_first(release):
    data = (release / "READ-ME-FIRST.txt").read_bytes()
    text = data.decode("ascii")
    assert data.count(b"\n") == data.count(b"\r\n") > 0
    for s in ("Joshua %s" % VERSION, "joshua-pi-%s-src.tar.gz" % VERSION,
              "Speech ROMs", "docs\\user-guide.md", "docs\\reference.md",
              "https://github.com/absent42/Joshua", "joshua\\", "joshua\\examples", "not the one around it"):
        assert s in text, s
    assert "@VERSION@" not in text


def test_release_docs(release):
    names = ["library.md", "protocol.md", "reference.md", "user-guide.md"]
    assert files(release / "docs") == names
    for name in names:
        assert (release / "docs" / name).read_bytes() == (ROOT / "docs" / name).read_bytes(), name


def tracked_dev_files():
    r = subprocess.run(["git", "-C", str(ROOT), "ls-files", "next/lib", "next/examples", "protocol"],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stderr
    return sorted(r.stdout.split() + ["scripts/lpc-from-talkie.py"])


def test_release_dev(release):
    want = tracked_dev_files()
    assert files(release / "dev") == want
    for name in want:
        assert (release / "dev" / name).read_bytes() == (ROOT / name).read_bytes(), name


def test_release_dev_example_assembles(release, tmp_path):
    out = tmp_path / "hello.bin"
    r = subprocess.run([str(SJASM), "--nologo", "--raw=" + str(out),
                        str(release / "dev/next/examples/hello.asm")],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stdout + r.stderr
    assert out.stat().st_size > 0


def test_release_zip_has_empty_roms_and_pico(release):
    names = zipfile.ZipFile(OUT_ZIP).namelist()
    for d in ("roms/", "pico/"):
        assert ZIP_CARD + d in names
        assert not [n for n in names if n.startswith(ZIP_CARD + d) and n != ZIP_CARD + d]


def test_release_zip_has_empty_talkie(release):
    assert (CARD / "talkie").is_dir() and not list((CARD / "talkie").iterdir())
    names = zipfile.ZipFile(OUT_ZIP).namelist()
    assert ZIP_CARD + "talkie/" in names
    assert not [n for n in names if n.startswith(ZIP_CARD + "talkie/") and n != ZIP_CARD + "talkie/"]


@pytest.mark.skipif(not ROM_PATH.exists(), reason="48K ROM not found: set NEXTZXOS_DIR or ZX48_ROM")
def test_release_has_no_rom_bytes(release):
    rom = ROM_PATH.read_bytes()
    runs = {rom[i:i + 256] for i in range(len(rom) - 255)}
    runs.discard(bytes(256))
    runs.discard(b"\xff" * 256)
    for name in files(release):
        if name.endswith(".zip"):
            continue
        data = (release / name).read_bytes()
        assert not any(data[i:i + 256] in runs for i in range(len(data) - 255)), name
    with zipfile.ZipFile(OUT_ZIP) as z:
        for info in z.infolist():
            if info.filename.endswith(".zip"):
                continue
            data = z.read(info)
            assert not any(data[i:i + 256] in runs for i in range(len(data) - 255)), info.filename
