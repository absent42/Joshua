# SPDX-License-Identifier: MIT
"""next/demo/demo.txt and the two programs scripts/build-next.ps1 makes from it."""
import os
import re
import subprocess
from pathlib import Path

import pytest

from libhelp import ROOT

SRC = ROOT / "next" / "demo" / "demo.txt"
BUILD = ROOT / "build"
BUILDS = {"demo": 0, "dtest": 1}
MENU = ["1 eSpeak NG languages", "2 eSpeak NG variants and Klatt", "3 SP0256 text",
        "4 SP0256 allophone names", "5 SP0256 ROM voices", "6 Kept link and speaking flag", "7 Talkie words",
        "Q Quit"]


@pytest.fixture(scope="module")
def built():
    r = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(ROOT / "scripts" / "build-next.ps1"), "install"],
        capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stdout + r.stderr
    return {n: (BUILD / (n + ".bas")).read_bytes() for n in BUILDS}


def lines():
    """(number, text) of each numbered source line."""
    out = []
    for raw in SRC.read_text(encoding="latin-1").splitlines():
        m = re.match(r" *(\d+) ?(.*)", raw)
        if m:
            out.append((int(m.group(1)), m.group(2)))
    return out


def records(data):
    """BASIC line records (number, body) after the 128-byte +3DOS header."""
    out, i = [], 128
    while i + 4 <= len(data):
        num = int.from_bytes(data[i:i + 2], "big")
        size = int.from_bytes(data[i + 2:i + 4], "little")
        if num > 9999:
            break
        out.append((num, data[i + 4:i + 4 + size]))
        i += 4 + size
    return out


def items():
    """{item: [(options, text, need), ...]} from the DATA lines 5100 to 5599 and 5700 to 5799."""
    out = {}
    for num, text in lines():
        if not (5100 <= num < 5600 or 5700 <= num < 5800):
            continue
        m = re.fullmatch(r'DATA (.*)', text)
        assert m, num
        fields = re.findall(r'"([^"]*)"', m.group(1))
        it = out.setdefault(num // 100 - 50, [])
        if fields == [""]:
            it.append(None)
        else:
            assert len(fields) == 3, num
            it.append(tuple(fields))
    return out


def test_builds_differ_only_in_first_line(built):
    rest = {n: records(d)[1:] for n, d in built.items()}
    assert rest["demo"] == rest["dtest"]
    assert len(rest["demo"]) > 40
    for n, d in built.items():
        num, body = records(d)[0]
        assert num == 1, n
        text = re.sub(rb"\x0e.{5}", b"", body, flags=re.S)
        assert text == b"\xf1t=%d\r" % BUILDS[n], n


def test_autostart_is_line_1(built):
    for n, d in built.items():
        assert int.from_bytes(d[18:20], "little") == 1, n
    assert "#autostart" not in SRC.read_text(encoding="latin-1").lower()


def test_menu_items():
    shown = [s for _, text in lines() if "PRINT" in text for s in re.findall(r'"([^"]*)"', text)]
    for item in MENU:
        assert item in shown, item
    assert "tms5220" not in SRC.read_text(encoding="latin-1").lower()


def test_print_width():
    for num, text in lines():
        if text.startswith(".") or "PRINT" not in text:
            continue
        for s in re.findall(r'"([^"]*)"', text):
            assert len(s) <= 32, (num, s)


def test_dot_alone_on_line():
    dots = 0
    for num, text in lines():
        if text.startswith("."):
            dots += 1
            continue
        assert not re.search(r"(^|:) *\.[A-Za-z./$]", re.sub(r'"[^"]*"', '""', text)), num
    assert dots >= 4


def test_data_lines():
    got = items()
    assert sorted(got) == [1, 2, 3, 4, 5, 7]
    for it, entries in got.items():
        assert entries[-1] is None and None not in entries[:-1], it
        assert len(entries) >= 3 or it == 3, it
        for opts, text, need in entries[:-1]:
            for s in (opts, text, need):
                assert s and all(32 <= ord(c) <= 126 for c in s), (it, s)
            assert opts.startswith("-e "), (it, opts)
            assert len("-w " + opts + " " + text) <= 1024, (it, text)


def sp0256_names():
    c = (ROOT / "pi" / "src" / "sp0256_voices.c").read_text()
    al = re.search(r"al_names\[64\] = \{(.*?)\};", c, re.S).group(1)
    words = re.search(r"word_names\[[^\]]*\] = \{(.*?)\};", c, re.S).group(1)
    al = re.findall(r'"([^"]+)"', al)
    words = re.findall(r'"([^"]+)"', words)
    assert len(al) == 64 and len(words) == 29
    return al, words


def test_allophone_names():
    al, words = sp0256_names()
    seen = 0
    for entries in items().values():
        for e in entries[:-1]:
            opts, text, _ = e
            if "-a" not in opts.split() or not opts.startswith("-e sp "):
                continue
            seen += 1
            limit = 63 if "-v al2" in opts else 92
            for tok in text.split():
                t = tok.upper()
                if t.isdigit():
                    code = int(t)
                elif t.startswith("#"):
                    assert t[1:] in words, tok
                    code = 64 + words.index(t[1:])
                else:
                    assert t in al, tok
                    code = al.index(t)
                assert code <= limit, (opts, tok)
    assert seen >= 4


SKETCHES = {"acorn": "Vocab_UK_Acorn.ino", "ti99": "Vocab_US_TI99.ino", "large": "Vocab_US_Large.ino"}


def sketch_words(path):
    """Upper-case word names of a Talkie sketch: sp<digits>_ or sp removed, commented arrays too."""
    out = set()
    for m in re.finditer(r"^[/ \t]*(?:const\s+)?uint8_t\s+(sp\w*)\s*\[", path.read_text(errors="replace"), re.M):
        out.add(re.sub(r"^sp(?:\d+_)?", "", m.group(1)).upper())
    return out


def test_talkie_item():
    entries = items()[7]
    assert [e[0] for e in entries[:-1]] == ["-e tm -v %s -a" % v for v in SKETCHES]
    for (opts, text, need), name in zip(entries, SKETCHES):
        assert "talkie folder" in need and name in need, need
        assert text and text == text.lower() and re.fullmatch(r"[a-z0-9_ ]+", text), text


def test_talkie_words_in_vocabulary():
    folder = os.environ.get("TALKIE_DIR")
    missing = [s for s in SKETCHES.values() if not folder or not (Path(folder) / s).exists()]
    if missing:
        pytest.skip("TALKIE_DIR lacks " + ", ".join(missing))
    for (opts, text, need), name in zip(items()[7], SKETCHES):
        words = sketch_words(Path(folder) / SKETCHES[name])
        for w in text.split():
            assert w.upper() in words, (name, w)


def test_espeak_voices():
    sh = (ROOT / "pi" / "scripts" / "build-release.sh").read_text()
    langs = re.search(r"^for l in ([a-z ]+); do", sh, re.M).group(1).split()
    guide = (ROOT / "docs" / "reference.md").read_text(encoding="utf-8")
    variants = set()
    for row in re.findall(r"^\| (?:Male|Female|Klatt|Other) \| (.*) \|$", guide, re.M):
        variants.update(re.findall(r"`([^`]+)`", row))
    assert "klatt3" in variants and "whisper" in variants
    voices = []
    for entries in items().values():
        for e in entries[:-1]:
            m = re.fullmatch(r"-e es -v (\S+)", e[0])
            if m:
                voices.append(m.group(1))
    assert len(voices) >= 10
    for v in voices:
        lang, _, var = v.partition("+")
        assert lang in langs or lang.split("-")[0] in langs, v
        assert not var or var in variants, v


MENU_HANDLER = "ON ERROR LET e$=ERROR$: GO TO 100"


def test_traps_give_back_the_menu_handler():
    # ON ERROR belongs to the GO SUB level that set it: the menu handler and every trap
    # that replaces it are at the top level; after its dot command line, the next line
    # sets the menu's again
    ls = lines()
    subs = sorted({int(n) for _, text in ls for n in re.findall(r"GO SUB (\d+)", text)})
    assert subs == [1100, 1200, 7000, 8000]
    traps = 0
    for i, (num, text) in enumerate(ls):
        in_sub = num >= 7000 or 1100 <= num < 2000
        if in_sub:
            assert MENU_HANDLER not in text, num
        if "ON ERROR LET f=ERROR" in text:
            traps += 1
            assert not in_sub, num
            assert ls[i + 1][1].startswith("."), num
            assert MENU_HANDLER in ls[i + 2][1], num
    assert traps == 3
    assert MENU_HANDLER in dict(ls)[100]


def test_falken_stays():
    assert (ROOT / "next" / "examples" / "falken.bas").exists()


def test_falken_restores_before_reading():
    """An autostart is a GO TO, which leaves the DATA pointer where the last program left it."""
    text = (ROOT / "next" / "examples" / "falken.bas").read_text(encoding="latin-1")
    start = re.search(r"^#autostart (\d+)$", text, re.M).group(1)
    line = re.search(r"^%s (.*)$" % start, text, re.M).group(1)
    assert line.startswith("RESTORE :")
