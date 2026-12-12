# SPDX-License-Identifier: MIT
"""CURRAH single-file layout, the pack step in scripts/currah_rom.py and scripts/currah-card.ps1."""
import shutil
import subprocess
import sys

import pytest

import localenv
from currah_standin import INC, ROOT, STUB_BIN, currah_rom
from test_nextbas import nextbas

BUILD = ROOT / "build" / "currah"
ROM_PATH = localenv.zx48_rom()
CARD = ROOT / "scripts" / "currah-card.ps1"

needs_rom = pytest.mark.skipif(not ROM_PATH.exists(), reason="48K ROM not found: set NEXTZXOS_DIR or ZX48_ROM")
needs_build = pytest.mark.skipif(
    not all((BUILD / n).exists() for n in ("CURRAH", "body.bin", "writer.bin", "stub.bin")),
    reason="build\\currah outputs not found")
PWSH = shutil.which("pwsh")

CF_STUB, STUB_AREA, CF_SIZE = 0x4100, 0x0492, 0x4592


def parts():
    return [(BUILD / n).read_bytes() for n in ("CURRAH", "body.bin", "writer.bin", "stub.bin")]


def test_layout_constants():
    assert INC["CF_BODY"] == 0x2000
    assert INC["CF_WRITER"] == 0x4000
    assert INC["CF_STUB"] == CF_STUB
    assert INC["STUB_AREA"] == STUB_AREA == INC["ROM_FREE_END"] - INC["CUR_PAGE"]
    assert INC["CF_SIZE"] == CF_SIZE == CF_STUB + STUB_AREA
    assert "CF_IMAGE" not in INC


@needs_build
def test_pack_layout():
    dot, body, writer, stub = parts()
    out = currah_rom.pack(dot, body, writer, stub)
    assert len(out) == CF_SIZE
    assert out[:len(dot)] == dot
    assert out[len(dot):0x2000] == bytes(0x2000 - len(dot))
    assert out[0x2000:0x2000 + len(body)] == body
    assert out[0x2000 + len(body):0x4000] == bytes(0x4000 - 0x2000 - len(body))
    assert out[0x4000:0x4000 + len(writer)] == writer
    assert out[0x4000 + len(writer):CF_STUB] == bytes(CF_STUB - 0x4000 - len(writer))
    assert out[CF_STUB:CF_STUB + len(stub)] == stub
    assert out[CF_STUB + len(stub):] == b"\xff" * (STUB_AREA - len(stub))


def test_pack_refuses_oversize():
    ok = (b"", b"", b"", b"")
    for i, name, size in ((0, "dot", 8193), (1, "body", 8193), (2, "writer", 257),
                          (3, "stub", STUB_AREA + 1)):
        args = list(ok)
        args[i] = bytes(size)
        with pytest.raises(ValueError, match=name):
            currah_rom.pack(*args)


def no_rom_run(data, rom):
    """True if no 256-byte window of rom holding more than one byte value occurs in data."""
    windows = (rom[i:i + 256] for i in range(len(rom) - 255))
    return not any(len(set(w)) > 1 and w in data for w in windows)


@needs_rom
@needs_build
@pytest.mark.skipif(PWSH is None, reason="pwsh not found")
def test_card_script_writes_two_files(tmp_path):
    cmd = [PWSH, "-NoProfile", "-File", str(CARD), "-Drive", str(tmp_path)]
    dst = tmp_path / "currah"
    dst.mkdir()
    p = subprocess.run(cmd, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr + p.stdout
    assert sorted(f.name for f in dst.iterdir()) == ["CURRAH", "currah.bas"]
    data = (dst / "CURRAH").read_bytes()
    assert len(data) == CF_SIZE
    assert data == currah_rom.pack(*parts())
    assert no_rom_run(data, ROM_PATH.read_bytes())
    launcher = (ROOT / "next" / "currah" / "currah.txt").read_text()
    assert (dst / "currah.bas").read_bytes() == nextbas.convert(launcher)


@needs_build
def test_pack_cli(tmp_path):
    out = tmp_path / "out.bin"
    cli = [sys.executable, str(ROOT / "scripts" / "currah_rom.py"), "pack"]
    p = subprocess.run(cli + [str(BUILD), str(out)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert out.read_bytes() == currah_rom.pack(*parts())

    for n in ("body.bin", "writer.bin", "stub.bin"):
        shutil.copy(BUILD / n, tmp_path / n)
    (tmp_path / "CURRAH").write_bytes(bytes(8193))
    out.unlink()
    p = subprocess.run(cli + [str(tmp_path), str(out)], capture_output=True, text=True)
    assert p.returncode == 1
    assert p.stderr.startswith("currah_rom:")
    assert not out.exists()
