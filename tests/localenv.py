# SPDX-License-Identifier: MIT
"""Local paths from <repo>/local.env: NAME=value lines, # comments. A variable
already set (not empty) in the environment is kept. See local.env.example for
the names."""
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "local.env"
WINDOWS = os.name == "nt"


def load(path=FILE):
    path = Path(path)
    if not path.is_file():
        return
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{path}: save local.env as UTF-8") from None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = (s.strip() for s in line.split("=", 1))
        if not WINDOWS and re.match(r"[A-Za-z]:[\\/]", value):
            continue  # a Windows path, read in a Linux container with the repository mounted
        if name and not os.environ.get(name):
            os.environ[name] = value


def env_path(name, default=None):
    """The variable as a Path; else default (a Path or None)."""
    v = os.environ.get(name)
    return Path(v) if v else default


def unset(name):
    """A path that does not exist, naming the variable, for a file not configured."""
    return Path(f"<{name} not set>")


def nextzxos(rel):
    """A file of the NextZXOS distribution in NEXTZXOS_DIR, or None."""
    d = env_path("NEXTZXOS_DIR")
    return d / rel if d else None


def zx48_rom():
    return env_path("ZX48_ROM", nextzxos("machines/next/48.rom")) or unset("ZX48_ROM")


def usr0_bin():
    return env_path("USR0_BIN", nextzxos("nextzxos/usr0.bin")) or unset("USR0_BIN")


def currah_rom():
    return env_path("CURRAH_ROM", ROOT / "roms" / "currah.rom")


def programs():
    return env_path("PROGRAMS", ROOT / "roms" / "programs")


def sjasmplus():
    """SJASMPLUS, else sjasmplus on PATH, else a path that does not exist."""
    import shutil
    p = env_path("SJASMPLUS")
    if p:
        return p
    found = shutil.which("sjasmplus")
    return Path(found) if found else unset("SJASMPLUS")
