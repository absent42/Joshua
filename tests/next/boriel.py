# SPDX-License-Identifier: MIT
"""NextBuild's Boriel ZX Basic: assemble and compile as NextBuild's own build does, read map files."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import localenv  # noqa: E402

NEXTBUILD_DIR = localenv.env_path("NEXTBUILD_DIR") or localenv.unset("NEXTBUILD_DIR")
SCRIPTS = NEXTBUILD_DIR / "Scripts"
CONFIG = SCRIPTS / "nextbuild.config"
needs_nextbuild = pytest.mark.skipif(not CONFIG.is_file(), reason="NextBuild not found: set NEXTBUILD_DIR")


def _config():
    """KEY=VALUE lines of nextbuild.config."""
    cfg = {}
    for line in CONFIG.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = (s.strip() for s in line.split("=", 1))
            cfg[k] = v
    return cfg


def _tool(name):
    """Command line for one of the compiler's scripts, run with NextBuild's own Python."""
    py = NEXTBUILD_DIR / "Python" / "python.exe"
    return [str(py if py.is_file() else sys.executable), str(NEXTBUILD_DIR / _config()["ZXBASIC"] / name)]


def _flags():
    """The options of nextbuild.py's NEX build (Scripts/nextbuild.py), with nextbuild.config's defaults."""
    cfg = _config()
    return ["--arch=zxnext", "-W", "160", "-W", "140", "-W", "150", "-W", "170", "-W", "190",
            "-S", cfg.get("DEFAULT_ORG", "32768"), "-O", cfg.get("DEFAULT_OPTIMIZE", "4"),
            "-H", cfg.get("DEFAULT_HEAP", "1024")]


def _check(res, what):
    out = res.stdout + res.stderr
    if res.returncode != 0:
        raise RuntimeError(f"{what} failed:\n{out}")
    return out


def zxbasm(src, out):
    """Assemble src to the binary out with NextBuild's zxbasm."""
    res = subprocess.run(_tool("zxbasm.py") + [str(src), "-o", str(out)], capture_output=True, text=True)
    _check(res, f"zxbasm {src}")


def zxbc(src, out, warnings=False):
    """Compile src to out (and out.map) as NextBuild does; warnings=True drops its -W options.
    Returns the compiler's output."""
    flags = _flags()
    if warnings:
        flags = [f for i, f in enumerate(flags) if f != "-W" and (i == 0 or flags[i - 1] != "-W")]
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    # zxbc splits -I at colons, so the folder goes without its drive, from a working folder on that drive
    res = subprocess.run(_tool("zxbc.py") + [str(src)] + flags +
                         ["-M", str(out.with_suffix(".map")), "-o", str(out),
                          "-I", os.path.splitdrive(SCRIPTS)[1], "-D", "ZXNEXT"],
                         capture_output=True, text=True, cwd=SCRIPTS)
    return _check(res, f"zxbc {src}")


def trap_nextregs(m, binf, org):
    """Trap every NEXTREG opcode (ED 91, ED 92, ED C7) in a compiled program loaded at org, so the
    test machine runs them as the Next does. A match inside data is never executed."""
    data = Path(binf).read_bytes()
    for op in (b"\xED\x91", b"\xED\x92", b"\xED\xC7"):
        i = data.find(op)
        while i >= 0:
            m.trap_nextreg(org + i)
            i = data.find(op, i + 1)


_MAP = re.compile(r"^([0-9A-Fa-f]{4}):\s+\.?(\S+)\s*$")


def parse_map(path):
    """Labels of a zxbc -M map: lines `XXXX: .name`, the leading dot dropped."""
    labels = {}
    for line in Path(path).read_text().splitlines():
        m = _MAP.match(line)
        if m:
            labels[m.group(2)] = int(m.group(1), 16)
    return labels
