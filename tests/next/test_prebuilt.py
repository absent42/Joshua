# SPDX-License-Identifier: MIT
"""scripts/prebuilt.py check: pre-built example manifest against the source tree."""
import importlib.util
import re
import subprocess
import sys

import pytest

import localenv
from boriel import NEXTBUILD_DIR, needs_nextbuild
from libhelp import ROOT

_spec = importlib.util.spec_from_file_location("prebuilt", ROOT / "scripts" / "prebuilt.py")
prebuilt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(prebuilt)

Z88DK_DIR = localenv.env_path("Z88DK_DIR") or localenv.unset("Z88DK_DIR")
needs_z88dk = pytest.mark.skipif(not (Z88DK_DIR / "bin").is_dir(), reason="z88dk not found: set Z88DK_DIR")


@pytest.fixture
def tree(tmp_path):
    seen = set()
    for sources in prebuilt.SOURCES.values():
        for src in sources:
            if src not in seen:
                seen.add(src)
                p = tmp_path / src
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(("content of %s\nsecond line\n" % src).encode())
    for name in prebuilt.SOURCES:
        p = tmp_path / prebuilt.DIR / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\x00\r\n" + name.encode() + b"\x01")
    m = tmp_path / prebuilt.MANIFEST
    m.write_bytes(prebuilt.manifest_text(tmp_path).encode())
    return tmp_path


def test_check_passes_on_matching_tree(tree):
    assert prebuilt.check(tree) == []


def test_check_reports_changed_source(tree):
    (tree / "next/lib/speech.asm").write_bytes(b"changed\n")
    problems = prebuilt.check(tree)
    assert len(problems) == 3
    for name in ("hello_c.bin", "hello.nex", "game.nex"):
        assert any(name in p and "next/lib/speech.asm" in p for p in problems)


def test_check_reports_one_example_only(tree):
    (tree / "next/examples/game.bas").write_bytes(b"changed\n")
    problems = prebuilt.check(tree)
    assert len(problems) == 1 and "game.nex" in problems[0]


def test_check_ignores_cr(tree):
    p = tree / "next/lib/speech.asm"
    p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
    assert prebuilt.check(tree) == []


def test_check_reports_damaged_binary(tree):
    p = tree / "next/prebuilt/hello.nex"
    p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n"))
    assert any("next/prebuilt/hello.nex" in s for s in prebuilt.check(tree))


def test_check_reports_missing_file(tree):
    (tree / "next/prebuilt/game.nex").unlink()
    assert any("next/prebuilt/game.nex" in s for s in prebuilt.check(tree))


def test_check_reports_missing_manifest(tree):
    (tree / prebuilt.MANIFEST).unlink()
    assert any(prebuilt.MANIFEST in s for s in prebuilt.check(tree))


def test_cli_exit_codes(tree):
    cmd = [sys.executable, str(ROOT / "scripts/prebuilt.py"), "check", "--root", str(tree)]
    ok = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert ok.returncode == 0 and ok.stdout == ""
    (tree / "next/examples/hello.c").write_bytes(b"changed\n")
    bad = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert bad.returncode == 1 and "hello_c.bin" in bad.stdout


def test_manifest_current():
    assert prebuilt.check(ROOT) == []


def test_build_needs_tools(tmp_path):
    out = tmp_path / "out"
    r = subprocess.run([sys.executable, str(ROOT / "scripts/prebuilt.py"), "build",
                        "--z88dk", str(tmp_path / "none"), "--nextbuild", str(tmp_path / "none"),
                        "--out", str(out)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 1 and "z88dk" in r.stderr and not out.exists()


def test_build_nex_needs_nextbuild(tmp_path):
    with pytest.raises(RuntimeError, match="NextBuild"):
        prebuilt.build_nex(ROOT, tmp_path / "none", "hello", tmp_path / "work")


_INCLUDE = re.compile(r'^\s*(?:#include|include)\s+"([^"]+)"', re.IGNORECASE | re.MULTILINE)


def _include_chain(starts, search):
    """Repository files reached from starts by quoted include lines (relative to the includer, then search)."""
    seen = set()
    todo = [ROOT / s for s in starts]
    while todo:
        f = todo.pop()
        rel = f.resolve().relative_to(ROOT.resolve()).as_posix()
        if rel in seen:
            continue
        seen.add(rel)
        text = f.read_text(encoding="latin-1")
        for inc in _INCLUDE.findall(text):
            for base in [f.parent] + [ROOT / d for d in search]:
                cand = (base / inc).resolve()
                if cand.is_file() and ROOT.resolve() in cand.parents:
                    todo.append(cand)
                    break
    return seen


def test_sources_cover_the_include_chain():
    starts = {
        "hello_c.bin": ["next/examples/hello.c", "next/lib/speech_z88dk.asm"],
        "hello.nex": ["next/examples/hello.bas"],
        "game.nex": ["next/examples/game.bas"],
    }
    assert set(starts) == set(prebuilt.SOURCES)
    for name, sources in prebuilt.SOURCES.items():
        assert _include_chain(starts[name], ["next/lib"]) == set(sources), name


@needs_z88dk
def test_rebuild_matches_c(tmp_path):
    built = prebuilt.build_c(ROOT, Z88DK_DIR, tmp_path)
    assert built.read_bytes() == (ROOT / "next/prebuilt/hello_c.bin").read_bytes()


@needs_nextbuild
@pytest.mark.parametrize("name", ["hello", "game"])
def test_rebuild_matches_nex(name):
    work = ROOT / "build" / "prebuilt-test"
    built = prebuilt.build_nex(ROOT, NEXTBUILD_DIR, name, work)
    assert built.read_bytes() == (ROOT / "next/prebuilt" / (name + ".nex")).read_bytes()
