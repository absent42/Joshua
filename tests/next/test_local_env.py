# SPDX-License-Identifier: MIT
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
import localenv  # noqa: E402

EXEMPT = {"PATH", "TERM"}
NOT_SET = r"(?!\s*=[^=])"
READS = [
    re.compile(r"""os\.environ\.get\(\s*["'](\w+)["']"""),
    re.compile(r"""os\.getenv\(\s*["'](\w+)["']"""),
    re.compile(r"""os\.environ\.setdefault\(\s*["'](\w+)["']"""),
    re.compile(r"""os\.environ\[\s*["'](\w+)["']\s*\]""" + NOT_SET),
    re.compile(r"""["'](\w+)["']\s+in\s+os\.environ"""),
    re.compile(r"""\b(?:env_path|env_dir|unset)\(\s*["'](\w+)["']"""),
    re.compile(r"""\$env:(\w+)\b""" + NOT_SET),
    re.compile(r"""\$\{env:(\w+)\}""" + NOT_SET),
    re.compile(r"""GetEnvironmentVariable\(\s*["'](\w+)["']"""),
    re.compile(r"""Get-LocalEnv\s+["']?(\w+)"""),
]
# A drive path in a string, or a capital-letter one anywhere (Next paths are c:/...).
OWNER_PATH = re.compile(r"""["'][A-Za-z]:\\|\b[A-Z]:[\\/]\w""")


def reads(text):
    """Environment variable names the text reads."""
    found = set()
    for rx in READS:
        found |= set(rx.findall(text))
    return found


def tracked(*patterns):
    out = subprocess.run(["git", "ls-files", "--", *patterns], cwd=ROOT, capture_output=True, text=True,
                         check=True).stdout
    return [ROOT / p for p in out.splitlines()]


def scanned(*patterns):
    """Tracked files, less this file: its samples and JL_ variables are test values."""
    me = Path(__file__).resolve()
    patterns = patterns or ("tests/*.py", "tests/*.ps1", "scripts/*.py", "scripts/*.ps1")
    return [f for f in tracked(*patterns) if f.resolve() != me]


def test_reads_every_form():
    text = (
        'os.environ.get("A1") os.getenv(\'A2\') os.environ["A3"] env_path("A4") unset("A5")\n'
        'os.environ.setdefault("A6", "x") "A7" in os.environ $env:A8 ${env:A9}\n'
        "[Environment]::GetEnvironmentVariable('A10') Get-LocalEnv A11 env_dir(\"A12\")\n"
        'os.environ["B1"] = "x"\n'
        "$env:B2 = '1'\n"
        "${env:B3} = '1'\n"
    )
    assert reads(text) == {f"A{i}" for i in range(1, 13)}


def test_local_env_example_names_every_variable():
    example = (ROOT / "local.env.example").read_text()
    named = set(re.findall(r"^#?\s*(\w+)=", example, re.M))
    read = set()
    for f in scanned():
        read |= reads(f.read_text(errors="replace"))
    missing = sorted(n for n in read - EXEMPT - named if not n.startswith("JL_"))  # JL_: test values
    assert not missing, missing


def test_owner_path_pattern():
    for s in ['"D:\\tools"', "'C:\\x'", "# in D:/ZXNextDev/jnext", "D:\\NextDAAD\\x"]:
        assert OWNER_PATH.search(s), s
    for s in ['"c:/machines/next/48.rom"', "ratio 3:/2", "$env:X"]:
        assert not OWNER_PATH.search(s), s


def test_no_owner_paths():
    found = []
    for f in scanned("*.py", "*.ps1", "*.sh", "*.yml"):
        for n, line in enumerate(f.read_text(errors="replace").splitlines(), 1):
            if OWNER_PATH.search(line) and "PuTTY" not in line:
                found.append(f"{f.relative_to(ROOT)}:{n}")
    assert not found, found


def test_load_keeps_set_values(tmp_path, monkeypatch):
    f = tmp_path / "local.env"
    f.write_text("# comment\n\nJL_SET=from_file\nJL_NEW = /some/path \n#JL_OFF=x\n")
    monkeypatch.setenv("JL_SET", "from_env")
    monkeypatch.delenv("JL_NEW", raising=False)
    monkeypatch.delenv("JL_OFF", raising=False)
    localenv.load(f)
    assert os.environ["JL_SET"] == "from_env"
    assert os.environ["JL_NEW"] == "/some/path"
    assert "JL_OFF" not in os.environ


def test_load_fills_an_empty_variable(tmp_path, monkeypatch):
    f = tmp_path / "local.env"
    f.write_text("JL_EMPTY=from_file\n")
    monkeypatch.setenv("JL_EMPTY", "")
    localenv.load(f)
    assert os.environ["JL_EMPTY"] == "from_file"


def test_load_skips_windows_paths_off_windows(tmp_path, monkeypatch):
    f = tmp_path / "local.env"
    f.write_text("JL_WIN=D:\\tools\\x\nJL_POSIX=/opt/x\n")
    monkeypatch.delenv("JL_WIN", raising=False)
    monkeypatch.delenv("JL_POSIX", raising=False)
    monkeypatch.setattr(localenv, "WINDOWS", False)
    localenv.load(f)
    assert "JL_WIN" not in os.environ and os.environ["JL_POSIX"] == "/opt/x"


def test_load_reads_a_bom(tmp_path, monkeypatch):
    f = tmp_path / "local.env"
    f.write_bytes(b"\xef\xbb\xbfJL_BOM=/x\n")
    monkeypatch.delenv("JL_BOM", raising=False)
    localenv.load(f)
    assert os.environ["JL_BOM"] == "/x"


def test_load_names_the_file_when_not_utf8(tmp_path):
    f = tmp_path / "local.env"
    f.write_bytes("JL_U16=/x\n".encode("utf-16"))
    with pytest.raises(ValueError, match="local.env.*UTF-8"):
        localenv.load(f)


def test_env_path(monkeypatch):
    monkeypatch.setenv("JL_P", "/x/y")
    monkeypatch.delenv("JL_Q", raising=False)
    assert localenv.env_path("JL_P") == Path("/x/y")
    assert localenv.env_path("JL_Q") is None


@pytest.mark.skipif(not shutil.which("pwsh"), reason="pwsh not found")
def test_ps_loader_leaves_the_session_alone(tmp_path):
    f = tmp_path / "local.env"
    f.write_text("# c\nJL_A=from_file\nJL_B=from_file\nJL_C=a=b\n")
    script = (
        f". '{ROOT / 'scripts' / 'localenv.ps1'}'; $env:JL_B = 'from_env'; $env:JL_A = '';"
        f"$f = '{f}';"
        "'A=' + (Get-LocalEnv JL_A -File $f); 'B=' + (Get-LocalEnv JL_B -File $f);"
        "'C=' + (Get-LocalEnv JL_C -File $f); 'D=' + (Get-LocalEnv JL_D -File $f);"
        "'ENV=' + $env:JL_A; 'VARS=' + [bool](Get-Variable line, name, value -ErrorAction SilentlyContinue)"
    )
    out = subprocess.run(["pwsh", "-NoProfile", "-Command", script], capture_output=True, text=True,
                         check=True).stdout.split()
    assert out == ["A=from_file", "B=from_env", "C=a=b", "D=", "ENV=", "VARS=False"]
