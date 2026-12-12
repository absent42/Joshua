# SPDX-License-Identifier: MIT
"""Runs .txt2bas -a on the two tokeniser samplers in jNext, from the NextZXOS Browser.

  tok_emu.py [--jnext EXE] [--image IMG] [--system DIR] [--end SECS]

tok.bas, made from bas\\tok.txt by scripts\\nextbas.py, tokenises tokens.txt and tokens2.txt
in folder 0T. The folder is extracted into build\\tok\\; build\\tok\\tok.png is the end screen.
Prints CONTROL OK when tokens.bas equals tests\\next\\fixtures\\tokens-txt2bas.bas (made by
.txt2bas on the Next), else CONTROL DIFFERS and exits 1. Exits 1 too when either .bas is not
on the card. Exit status 2 when jNext, the image or the system tree is missing.
"""
import argparse
import importlib.util
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import localenv  # noqa: E402

localenv.load()
import emu_smoke  # noqa: E402

ROOT = emu_smoke.ROOT
BAS = ROOT / "tests" / "board" / "bas"
OUT = emu_smoke.BUILD / "tok"
FOLDER = "0T"           # sorts first in the root, so the Browser starts on it
CONTROL = ROOT / "tests" / "next" / "fixtures" / "tokens-txt2bas.bas"

_spec = importlib.util.spec_from_file_location("nextbas", ROOT / "scripts" / "nextbas.py")
nextbas = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nextbas)


def card_text(src):
    """The text with CR line ends, as card.ps1 writes it for .txt2bas."""
    t = src.read_bytes().decode("latin-1").replace("\r\n", "\n").strip()
    return (t.replace("\n", "\r") + "\r").encode("latin-1")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jnext", default=os.environ.get("JNEXT", ""), help="default: JNEXT")
    ap.add_argument("--image", default=str(Path(r"~\.jnext\sdcard\cspect-next-1gb-fixed.img").expanduser()))
    ap.add_argument("--system", default=os.environ.get("NEXTZXOS_DIR", ""), help="default: NEXTZXOS_DIR")
    ap.add_argument("--end", type=int, default=300, help="seconds after ENTER on tok.bas")
    a = ap.parse_args()
    missing = [p or "(%s not set)" % v for p, v in ((a.jnext, "JNEXT"), (a.image, "--image"),
                                                   (a.system, "NEXTZXOS_DIR")) if not p or not Path(p).exists()]
    if missing:
        print("missing: " + ", ".join(missing))
        return 2
    emu_smoke.EMU.mkdir(parents=True, exist_ok=True)
    emu = emu_smoke.Emu(Path(a.jnext), Path(a.image), Path(a.system))

    if OUT.exists():
        shutil.rmtree(OUT)
    stage = OUT / "stage" / FOLDER
    stage.mkdir(parents=True)
    (stage / "tok.bas").write_bytes(nextbas.convert((BAS / "tok.txt").read_text(encoding="latin-1")))
    for name in ("tokens.txt", "tokens2.txt"):
        (stage / name).write_bytes(card_text(BAS / name))

    journal = OUT / "card.bin"
    shutil.copy(emu.base(), journal)
    emu.add(journal, stage, FOLDER)
    names = sorted((p.name for p in stage.iterdir()), key=str.lower)
    menu = emu_smoke.MENU_S
    keys = [(menu, "ENTER"), (menu + 4, "ENTER")]
    t = menu + 8
    for _ in range(2 + names.index("tok.bas")):      # past . and ..
        keys.append((t, "caps+6"))
        t += 1
    keys.append((t + 1, "ENTER"))
    end = t + 1 + a.end
    keys += [(s, "ENTER") for s in range(t + 11, end - 10, 5)]     # answer scroll? as .txt2bas prints
    emu.boot(journal, keys, end + 2, shot=OUT / "tok.png", shot_at=end)

    emu.extract(journal, FOLDER, OUT)
    got = OUT / FOLDER
    lost = False
    for name in ("tokens.bas", "tokens2.bas"):
        if (got / name).exists():
            shutil.copy(got / name, OUT / name)
        else:
            print("no %s on the card; see %s" % (name, OUT / "tok.png"))
            lost = True
    if lost:
        return 1
    tokens = OUT / "tokens.bas"
    if tokens.read_bytes() == CONTROL.read_bytes():
        print("CONTROL OK")
        return 0
    print("CONTROL DIFFERS")
    return 1


if __name__ == "__main__":
    sys.exit(main())
