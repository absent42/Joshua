# SPDX-License-Identifier: GPL-3.0-or-later
"""next.sh (install, update, uninstall with a report) against a staged package and a stub client."""
import os
import subprocess

import pytest

from test_install import pkg, root, script_env, snapshot  # noqa: F401  (fixtures)

# Stub client. State and mode files sit beside the root: roms.txt and pico.txt hold
# installed names, vocab_args.txt the files given to vocab install, stubmode selects a variant
# (noversion, many, vocabodd: vocab install exits 0 without an installed line). Pico files: first
# byte 7 is en-GB_ta, 8 is fr-FR_ta, 9 is fr-FR_nk0_sg, anything else is not Pico data;
# en-GB is always held, fr-FR once both its files are installed.
STUB = r"""#!/bin/sh
B=$(cd "$(dirname "$0")/../../../.." && pwd)
MODE=$(cat "$B/stubmode" 2>/dev/null)
case "$1 ${2:-}" in
"version ")
    if [ "$MODE" = noversion ]; then echo "ERROR no daemon"; exit 1; fi
    echo "joshua 0.6 daemon 0.6 proto 2" ;;
"rom install")
    size=$(wc -c < "$3")
    b=$(od -An -tu1 -N1 "$3" | tr -d ' ')
    if [ "$b" = 9 ]; then echo "disk full" >&2; exit 1; fi
    name=
    if [ "$size" = 2048 ]; then
        case $b in 1) name=al2 ;; 2) name=012 ;; 3) name=currah ;; 4) name=cts256a ;; esac
    fi
    if [ -z "$name" ]; then
        echo "not a known ROM (sizes accepted: 2048, 4096)" >&2; exit 1
    fi
    echo "$name" >> "$B/roms.txt"
    echo "installed $name" ;;
"rom list")
    if [ "$MODE" = many ]; then
        for i in 01 02 03 04 05 06 07 08 09 10 11 12; do echo "longromname$i installed 2048"; done
        exit 0
    fi
    for n in cts256a al2 012 currah; do
        if grep -qx "$n" "$B/roms.txt" 2>/dev/null; then echo "$n installed 2048"
        else echo "$n missing 2048"; fi
    done ;;
"pico install")
    b=$(od -An -tu1 -N1 "$3" | tr -d ' ')
    case $b in
    7) name=en-GB_ta ;;
    8) name=fr-FR_ta ;;
    9) name=fr-FR_nk0_sg ;;
    *) echo "not Pico data" >&2; exit 1 ;;
    esac
    echo "$name" >> "$B/pico.txt"
    echo "installed $name" ;;
"voices -e")
    [ "$3" = pico ] || exit 2
    echo en-GB
    if grep -qx fr-FR_ta "$B/pico.txt" 2>/dev/null &&
       grep -qx fr-FR_nk0_sg "$B/pico.txt"; then echo fr-FR; fi ;;
"vocab install")
    printf '%s\n' "$3" >> "$B/vocab_args.txt"
    if [ "$MODE" = vocabodd ]; then echo "done"; exit 0; fi
    base=${3##*/}
    stem=$(echo "${base%.*}" | tr 'A-Z' 'a-z')
    ext=$(echo "${base##*.}" | tr 'A-Z' 'a-z')
    if [ "$ext" = lpc ]; then
        echo "my 5220 1" >> "$B/vocab.txt"
        echo "installed my 1 words"; exit 0
    fi
    if ! grep -q 0x "$3"; then
        echo "no words in $3: it holds no LPC arrays" >&2; exit 1
    fi
    echo "$stem 5220 3" >> "$B/vocab.txt"
    echo "installed $stem 3 words" ;;
"vocab list")
    sort -u "$B/vocab.txt" 2>/dev/null ;;
*) exit 2 ;;
esac
"""


def rom(first, size=2048):
    return bytes([first]) + bytes(size - 1)


@pytest.fixture
def env(pkg, root, tmp_path):  # noqa: F811
    (pkg / "joshua").write_text(STUB)
    (pkg / "joshua").chmod(0o755)
    inbox = tmp_path / "inbox"
    inbox.mkdir()

    class E:
        pass

    e = E()
    e.pkg, e.root, e.tmp, e.inbox, e.rep = pkg, root, tmp_path, inbox, tmp_path / "rep"

    def run(mode, *extra, script=None):
        if e.rep.exists():
            e.rep.unlink()
        r = subprocess.run(
            ["sh", str(script or pkg / "next.sh"), mode, "--root", str(root),
             "--in", str(inbox), "--report", str(e.rep), *extra],
            capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL,
            env=script_env())
        assert r.returncode == 0, r.stdout + r.stderr
        assert not (tmp_path / "rep.tmp").exists() and not (tmp_path / "rep.inst").exists()
        assert e.rep.is_file(), r.stdout + r.stderr
        return e.rep.read_text().split("\n")[:-1]

    def put(n, data):
        inbox.mkdir(exist_ok=True)
        (inbox / str(n)).write_bytes(data)

    e.pico = root / "ram" / "jpico"

    def put_pico(n, data):
        e.pico.mkdir(parents=True, exist_ok=True)
        (e.pico / str(n)).write_bytes(data)

    e.talkie = root / "ram" / "jtalk"

    def put_talkie(n, name, data):
        d = e.talkie / str(n)
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_bytes(data)

    e.run, e.put, e.put_pico, e.put_talkie = run, put, put_pico, put_talkie
    return e


SKETCH = b"const uint8_t w[] PROGMEM = {0x01, 0x02};\n"


def test_talkie_files_installed(env):
    env.put_talkie(0, "FIX.INO", SKETCH)
    env.put_talkie(1, "OURS.H", SKETCH)
    assert env.run("install") == [
        "OK 0.6", "T Joshua 0.6 installed", "T ROMs: none", "T Pico: en-GB",
        "T Talkie: fix ours", "END"]
    assert (env.tmp / "vocab.txt").read_text().split() == ["fix", "5220", "3", "ours", "5220", "3"]


def test_talkie_files_not_used(env):
    env.put_talkie(0, "EMPTY.INO", b"nothing here\n")
    env.put_talkie(1, "ODD.INO", b"~ unknown\n")
    assert env.run("install") == [
        "OK 0.6", "T Joshua 0.6 installed", "T ROMs: none", "T Pico: en-GB",
        "T Talkie: 2 files not used", "END"]


def test_talkie_one_not_used(env):
    env.put_talkie(0, "FIX.INO", SKETCH)
    env.put_talkie(1, "ODD.INO", b"~ unknown\n")
    t = env.run("install")
    assert t[-3:] == ["T Talkie: fix", "T Talkie: 1 file not used", "END"]


def test_talkie_odd_success_not_used(env):
    (env.tmp / "stubmode").write_text("vocabodd")
    env.put_talkie(0, "FIX.INO", SKETCH)
    t = env.run("install")
    assert t[-2:] == ["T Talkie: 1 file not used", "END"]
    assert not any(x.startswith("T Talkie: fix") for x in t)


def test_talkie_names_with_space_and_tilde(env):
    env.put_talkie(0, "A B.LPC", bytes(40))
    env.put_talkie(1, "VOCAB_~1.INO", SKETCH)
    t = env.run("install")
    assert "T Talkie: my vocab_~1" in t
    args = (env.tmp / "vocab_args.txt").read_text().splitlines()
    assert args == [str(env.talkie / "0" / "A B.LPC"), str(env.talkie / "1" / "VOCAB_~1.INO")]


def test_talkie_lpc_to_my(env):
    env.put_talkie(0, "HELLO.LPC", bytes(40))
    assert "T Talkie: my" in env.run("install")


def test_talkie_folder_removed(env):
    env.put_talkie(0, "FIX.INO", SKETCH)
    env.run("install")
    assert not env.talkie.exists()


def test_report_fits(env):
    (env.tmp / "stubmode").write_text("many")
    for n in range(10):
        env.put(n, rom(1))
    env.put_pico(0, bytes([8]))
    env.put_pico(1, bytes([9]))
    env.put_pico(2, bytes(1))
    for n in range(12):
        env.put_talkie(n, "LONGNAME%d.INO" % n, SKETCH)
    env.put_talkie(12, "ODD.INO", b"~\n")
    lines = env.run("install")
    t = [x[2:] for x in lines if x.startswith("T ")]
    r = [x for x in lines if x.startswith("R ")]
    assert len(t) <= 7 and len(r) == 8
    assert 1 + 1 + len(t) + len(r) <= 17
    assert all(len(x) <= 31 for x in t) and len(lines[0]) <= 31
    assert t[-2].startswith("Talkie: longname0") and t[-2].endswith("...")
    assert t[-1] == "Talkie: 1 file not used"


def test_pico_files_installed(env):
    env.put_pico(0, bytes([8]) + bytes(99))
    env.put_pico(1, bytes([9]) + bytes(99))
    assert env.run("install") == [
        "OK 0.6", "T Joshua 0.6 installed", "T ROMs: none", "T Pico: en-GB fr-FR", "END"]


def test_pico_half_language_not_used(env):
    env.put_pico(0, bytes([8]) + bytes(99))
    assert env.run("install") == [
        "OK 0.6", "T Joshua 0.6 installed", "T ROMs: none", "T Pico: en-GB",
        "T Pico: 1 file not used", "END"]


def test_pico_files_not_used(env):
    env.put_pico(0, b"")
    env.put_pico(1, bytes(100))
    env.put_pico(2, bytes([7]) + bytes(99))
    assert env.run("install") == [
        "OK 0.6", "T Joshua 0.6 installed", "T ROMs: none", "T Pico: en-GB",
        "T Pico: 2 files not used", "END"]


def test_pico_folder_removed(env):
    env.put_pico(0, bytes([7]))
    env.run("install")
    assert not env.pico.exists()


def test_pico_numeric_order(env):
    for n in range(12):
        env.put_pico(n, bytes([7 if n < 10 else n - 2]))
    assert "T Pico: en-GB fr-FR" in env.run("install")


def test_install_report(env):
    assert env.run("install") == ["OK 0.6", "T Joshua 0.6 installed", "T ROMs: none", "T Pico: en-GB", "END"]


def test_reinstall_says_was(env):
    env.run("install")
    assert env.run("install") == [
        "OK 0.6", "T Joshua 0.6 installed", "T was 0.6", "T ROMs: none", "T Pico: en-GB", "END"]


def test_rom_results(env):
    env.put(0, rom(1))
    env.put(1, os.urandom(100))
    env.put(2, b"")
    assert env.run("install") == [
        "OK 0.6", "T Joshua 0.6 installed", "T ROMs: al2", "T Pico: en-GB",
        "R 0 installed al2", "R 1 not a known ROM", "R 2 nothing arrived", "END"]


def test_empty_rom_keeps_numbers(env):
    env.put(0, b"")
    env.put(1, rom(2))
    assert env.run("install") == [
        "OK 0.6", "T Joshua 0.6 installed", "T ROMs: 012", "T Pico: en-GB",
        "R 0 nothing arrived", "R 1 installed 012", "END"]


def test_rom_numeric_order(env):
    for n in range(8):
        env.put(n, rom(1 + n % 4))
    lines = env.run("install")
    assert [x.split()[1] for x in lines if x.startswith("R ")] == [str(n) for n in range(8)]


def test_update_refused(env):
    before = snapshot(env.root)
    assert env.run("update") == ["FAIL Joshua is not installed", "END"]
    assert snapshot(env.root) == before


def test_update_report(env):
    env.run("install")
    assert env.run("update") == [
        "OK 0.6", "T Joshua 0.6 installed", "T was 0.6", "T ROMs: none", "T Pico: en-GB", "END"]


def test_install_failure(env):
    (env.pkg / "joshuad").unlink()
    lines = env.run("install")
    assert lines == ["FAIL package is missing joshuad", "END"]
    assert len(lines[0]) <= 31


def test_inbox_and_zip_removed(env):
    (env.root / "ram").mkdir()
    (env.root / "ram" / "jpkg.zip").write_bytes(b"zip")
    env.put(0, rom(1))
    env.run("install")
    assert not (env.root / "ram" / "jpkg.zip").exists()
    assert not env.inbox.exists()


def test_uninstall_keep(env):
    env.run("install")
    assert env.run("uninstall") == [
        "OK removed", "T Joshua is removed", "T Speech data, settings kept", "END"]
    assert not (env.root / "opt/nextpi/bin/joshua").exists()
    assert (env.root / "etc/joshua.conf").is_file()
    assert not (env.root / "ram" / "jun").exists()


def test_uninstall_purge(env):
    env.run("install")
    assert env.run("uninstall", "--purge") == [
        "OK removed", "T Joshua is removed", "T Speech data, settings removed", "END"]
    assert not (env.root / "etc/joshua.conf").exists()


def test_uninstall_absent(env):
    assert env.run("uninstall") == ["FAIL Joshua is not installed", "END"]


def test_uninstall_absent_purge(env):
    env.run("install")
    env.run("uninstall")
    assert env.run("uninstall", "--purge") == [
        "OK removed", "T Leftovers removed", "T Speech data, settings removed", "END"]
    assert not (env.root / "etc/joshua.conf").exists()


def test_widths(env):
    (env.tmp / "stubmode").write_text("many")
    for n in range(10):
        env.put(n, rom(1))
    lines = env.run("install")
    t = [x[2:] for x in lines if x.startswith("T ")]
    r = [x for x in lines if x.startswith("R ")]
    assert len(t) == 4 and all(len(x) <= 31 for x in t)
    assert t[-2].endswith("...") and t[-1] == "Pico: en-GB"
    assert t[1].startswith("ROMs: longromname01")
    assert [x.split()[1] for x in r] == [str(n) for n in range(8)]
    assert all(len(x.split(" ", 2)[2]) <= 17 for x in r)


def test_rom_names_leave_room_for_pico(env):
    env.run("install")
    (env.tmp / "stubmode").write_text("many")
    env.put_pico(0, bytes([8]))
    env.put_pico(1, bytes([9]))
    env.put_pico(2, bytes(1))
    t = [x[2:] for x in env.run("update") if x.startswith("T ")]
    assert t == ["Joshua 0.6 installed", "was 0.6", t[2], "Pico: en-GB fr-FR", "Pico: 1 file not used"]
    assert t[2].startswith("ROMs: longromname01") and t[2].endswith("...")


def test_was_unknown(env):
    env.run("install")
    (env.tmp / "stubmode").write_text("noversion")
    assert env.run("install")[2] == "T was unknown"


def test_rom_other_failure(env):
    env.put(0, rom(9))
    assert "R 0 failed, see log" in env.run("install")


def test_uninstall_failure(env):
    env.run("install")
    (env.pkg / "uninstall.sh").write_text("#!/bin/sh\nexit 1\n")
    assert env.run("uninstall") == ["FAIL uninstall failed, see log", "END"]


def test_uninstall_twice(env):
    env.run("install")
    installed = env.root / "usr/local/share/joshua/next.sh"
    assert env.run("uninstall", script=installed) == [
        "OK removed", "T Joshua is removed", "T Speech data, settings kept", "END"]
    assert env.run("uninstall", "--purge", script=installed) == [
        "OK removed", "T Leftovers removed", "T Speech data, settings removed", "END"]
    assert not (env.root / "usr/local/share/joshua").exists()


def test_long_fail_reason_wraps(env):
    (env.pkg / "install.sh").write_text(
        '#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = --result ] && r=$2; shift; done\n'
        'echo "FAIL the first step went wrong in a long way indeed" > "$r"\n')
    assert env.run("install") == ["FAIL the first step went wrong", "T in a long way indeed", "END"]


def test_long_fail_reason_without_space(env):
    (env.pkg / "install.sh").write_text(
        '#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = --result ] && r=$2; shift; done\n'
        'echo "FAIL %s" > "$r"\n' % ("x" * 40))
    assert env.run("install") == ["FAIL " + "x" * 26, "T " + "x" * 14, "END"]


def test_uninstall_clears_inbox_and_package(env):
    env.run("install")
    jin = env.root / "ram" / "jin"
    jin.mkdir(parents=True, exist_ok=True)
    (jin / "0").write_bytes(rom(1))
    zipfile = env.root / "ram" / "jpkg.zip"
    zipfile.write_bytes(b"x")
    env.put_pico(0, bytes([7]))
    env.run("uninstall")
    assert not jin.exists() and not zipfile.exists() and not env.pico.exists()
