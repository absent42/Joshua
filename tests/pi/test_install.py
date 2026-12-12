# SPDX-License-Identifier: GPL-3.0-or-later
"""install.sh and uninstall.sh against a host-built package staged into a temp root."""
import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "pi" / "package"
HOST = ROOT / "build" / "pi-host"
VERSION = "0.6"

SERVICES = 'SERVICES="tapeplayer samba controlpanel"\n'
ALLOWED = 'ALLOWED="tapeplayer samba controlpanel"\n'
SETUP = "for s in samba controlpanel tapeplayer; do\n"

VOICE_FILES = ["phontab", "en_dict", "lang/gmw/en", "voices/!v/m1"]
PICO_FILES = ["en-GB_ta.bin", "en-GB_kh0_sg.bin"]


@pytest.fixture
def pkg():
    """A package directory laid out like the release archive."""
    d = Path("/tmp") / ("joshua-pkg-%d" % os.getpid())
    if d.exists():
        shutil.rmtree(d)
    d.mkdir()
    for name in ("install.sh", "uninstall.sh", "next.sh", "joshuad.initd", "joshua.conf", "NOTICES"):
        shutil.copy(PKG / name, d / name)
    shutil.copy(ROOT / "LICENSE-GPL3", d / "LICENSE-GPL3")
    for name in ("joshua", "joshuad"):
        shutil.copy(HOST / name, d / name)
    (d / "VERSION").write_text(VERSION + "\n")
    for rel in VOICE_FILES:
        p = d / "espeak-ng-data" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("voice data " + rel + "\n")
    (d / "pico").mkdir()
    for name in PICO_FILES:
        (d / "pico" / name).write_text("pico data " + name + "\n")
    # No-op sync first on PATH: a real one syncs the Windows bind mount and can hang the Docker VM.
    SHIM.mkdir(exist_ok=True)
    (SHIM / "sync").write_text("#!/bin/sh\nexit 0\n")
    (SHIM / "sync").chmod(0o755)
    yield d
    shutil.rmtree(d)
    (SHIM / "sync").unlink()
    SHIM.rmdir()


SHIM = Path("/tmp") / ("joshua-nosync-%d" % os.getpid())


def script_env():
    return dict(os.environ, PATH=str(SHIM) + ":" + os.environ.get("PATH", ""))


def make_root(base):
    """A root holding AlpineNext files that install.sh and uninstall.sh must leave alone."""
    r = base / "root"
    cgi = r / "opt" / "controlpanel-cgi" / "cgi-bin"
    cgi.mkdir(parents=True)
    (cgi / "services").write_text(SERVICES)
    (cgi / "service-ctl").write_text(ALLOWED)
    setup = r / "usr" / "local" / "bin"
    setup.mkdir(parents=True)
    (setup / "alpine-next-setup").write_text(SETUP)
    return r


@pytest.fixture
def root(tmp_path):
    return make_root(tmp_path)


def install(pkg, root, *extra, result=None):
    result = result or (root.parent / "result")
    return subprocess.run(
        ["sh", str(pkg / "install.sh"), "--root", str(root), "--no-start",
         "--result", str(result), *extra],
        capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, env=script_env())


def uninstall(pkg, root, *extra):
    return subprocess.run(
        ["sh", str(pkg / "uninstall.sh"), "--root", str(root), "--no-stop", *extra],
        capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, env=script_env())


def snapshot(tree):
    """Map of relative path -> (kind, mode, digest or link target)."""
    out = {}
    for p in sorted(Path(tree).rglob("*")):
        rel = str(p.relative_to(tree))
        if p.is_symlink():
            out[rel] = ("l", 0, os.readlink(p))
        elif p.is_dir():
            out[rel] = ("d", p.stat().st_mode & 0o7777, "")
        else:
            out[rel] = ("f", p.stat().st_mode & 0o7777,
                        hashlib.sha256(p.read_bytes()).hexdigest())
    return out


def assert_installed(r):
    assert (r / "opt/nextpi/bin/joshua").is_file()
    assert (r / "opt/nextpi/bin/joshua").stat().st_mode & 0o7777 == 0o755
    assert (r / "usr/local/bin/joshuad").is_file()
    assert (r / "usr/local/bin/joshuad").stat().st_mode & 0o7777 == 0o755
    initd = r / "etc/init.d/joshuad"
    assert initd.is_file() and initd.stat().st_mode & 0o7777 == 0o755
    link = r / "etc/runlevels/default/joshuad"
    assert link.is_symlink() and os.readlink(link) == "/etc/init.d/joshuad"
    assert re.search(r'^command_args="-f"', initd.read_text(), re.M)
    assert re.search(r"^output_log=/run/joshuad\.log$", initd.read_text(), re.M)
    assert re.search(r"^error_log=/run/joshuad\.log$", initd.read_text(), re.M)
    assert (r / "etc/joshua.conf").is_file()
    data = r / "usr/local/share/joshua/espeak-ng-data"
    for rel in VOICE_FILES:
        assert (data / rel).is_file(), rel
    assert (r / "usr/local/share/joshua/roms").is_dir()
    assert list((r / "usr/local/share/joshua/roms").iterdir()) == []


def test_installs_files(pkg, root):
    p = install(pkg, root)
    assert p.returncode == 0, p.stdout + p.stderr
    assert_installed(root)
    conf = (root / "etc/joshua.conf").read_text()
    assert "espeak_data = /usr/local/share/joshua/espeak-ng-data" in conf


def test_result_file_ok(pkg, root, tmp_path):
    res = tmp_path / "out" / "r.txt"
    p = install(pkg, root, result=res)
    assert p.returncode == 0, p.stdout + p.stderr
    assert res.read_text() == "OK " + VERSION + "\n"


def test_idempotent(pkg, root):
    assert install(pkg, root).returncode == 0
    before = snapshot(root)
    p = install(pkg, root)
    assert p.returncode == 0, p.stdout + p.stderr
    assert snapshot(root) == before


def test_keeps_existing_conf(pkg, root, tmp_path):
    persist = make_root(tmp_path / "card")
    for r in (root, persist):
        (r / "etc").mkdir()
        (r / "etc/joshua.conf").write_text("device = plughw:0,0\n")
    assert install(pkg, root, "--persist", str(persist)).returncode == 0
    for r in (root, persist):
        assert (r / "etc/joshua.conf").read_text() == "device = plughw:0,0\n"


def test_persist_copy(pkg, root, tmp_path):
    persist = make_root(tmp_path / "card")
    p = install(pkg, root, "--persist", str(persist))
    assert p.returncode == 0, p.stdout + p.stderr
    assert_installed(persist)
    assert snapshot(persist) == snapshot(root)  # same files, modes and contents


NEXT_SCRIPTS = ("usr/local/share/joshua/next.sh", "usr/local/share/joshua/uninstall.sh")


def test_installs_next_scripts(pkg, root, tmp_path):
    persist = make_root(tmp_path / "card")
    assert install(pkg, root, "--persist", str(persist)).returncode == 0
    for tree in (root, persist):
        for rel in NEXT_SCRIPTS:
            assert (tree / rel).read_bytes() == (pkg / Path(rel).name).read_bytes(), rel
            assert (tree / rel).stat().st_mode & 0o7777 == 0o755, rel


def test_uninstall_keeps_next_scripts(pkg, root, tmp_path):
    persist = make_root(tmp_path / "card")
    assert install(pkg, root, "--persist", str(persist)).returncode == 0
    assert uninstall(pkg, root, "--persist", str(persist)).returncode == 0
    for r in (root, persist):
        for rel in NEXT_SCRIPTS:
            assert (r / rel).is_file(), rel


def test_purge_removes_next_scripts(pkg, root, tmp_path):
    persist = make_root(tmp_path / "card")
    assert install(pkg, root, "--persist", str(persist)).returncode == 0
    assert uninstall(pkg, root, "--persist", str(persist), "--purge").returncode == 0
    for r in (root, persist):
        assert not (r / "usr/local/share/joshua").exists()


def test_uninstall_leaves_roms(pkg, root):
    assert install(pkg, root).returncode == 0
    (root / "usr/local/share/joshua/roms/game.rom").write_text("rom")
    p = uninstall(pkg, root)
    assert p.returncode == 0, p.stdout + p.stderr
    for rel in ("opt/nextpi/bin/joshua", "usr/local/bin/joshuad", "etc/init.d/joshuad",
                "etc/runlevels/default/joshuad"):
        assert not os.path.lexists(root / rel), rel
    assert (root / "etc/joshua.conf").is_file()
    assert not (root / "usr/local/share/joshua/espeak-ng-data").exists()
    assert (root / "usr/local/share/joshua/roms/game.rom").read_text() == "rom"
    cgi = root / "opt/controlpanel-cgi/cgi-bin"
    assert (cgi / "services").read_text() == SERVICES
    assert (cgi / "service-ctl").read_text() == ALLOWED
    assert (root / "usr/local/bin/alpine-next-setup").read_text() == SETUP


def test_uninstall_keeps_roms(pkg, root):
    rom = root / "usr/local/share/joshua/roms/user.rom"
    assert install(pkg, root).returncode == 0
    rom.write_bytes(b"\x01\x02\x03")
    assert uninstall(pkg, root).returncode == 0
    assert rom.read_bytes() == b"\x01\x02\x03"
    assert install(pkg, root).returncode == 0
    assert rom.read_bytes() == b"\x01\x02\x03"
    assert uninstall(pkg, root, "--purge").returncode == 0
    assert not rom.exists()


def test_pico_data_installed(pkg, root, tmp_path):
    pd = root / "usr/local/share/joshua/pico"
    pd.mkdir(parents=True)
    (pd / "fr-FR_ta.bin").write_text("user")
    persist = make_root(tmp_path / "card")
    p = install(pkg, root, "--persist", str(persist))
    assert p.returncode == 0, p.stdout + p.stderr
    for r in (root, persist):
        for name in PICO_FILES:
            assert (r / "usr/local/share/joshua/pico" / name).read_text() == "pico data " + name + "\n"
    assert (pd / "fr-FR_ta.bin").read_text() == "user"


def test_uninstall_keeps_pico_unless_purge(pkg, root):
    pd = root / "usr/local/share/joshua/pico"
    assert install(pkg, root).returncode == 0
    (pd / "fr-FR_ta.bin").write_text("user")
    assert uninstall(pkg, root).returncode == 0
    assert (pd / "fr-FR_ta.bin").read_text() == "user" and (pd / "en-GB_ta.bin").is_file()
    assert uninstall(pkg, root, "--purge").returncode == 0
    assert not pd.exists()


def test_uninstall_keeps_vocab_unless_purge(pkg, root, tmp_path):
    persist = make_root(tmp_path / "card")
    args = ("--persist", str(persist))
    assert install(pkg, root, *args).returncode == 0
    vocabs = [t / "usr/local/share/joshua/vocab/fix.voc" for t in (root, persist)]
    for v in vocabs:
        v.parent.mkdir(parents=True, exist_ok=True)
        v.write_bytes(b"voc")
    assert uninstall(pkg, root, *args).returncode == 0
    assert all(v.read_bytes() == b"voc" for v in vocabs)
    assert uninstall(pkg, root, *args, "--purge").returncode == 0
    assert not any(v.parent.exists() for v in vocabs)


def test_install_needs_pico(pkg, root, tmp_path):
    shutil.rmtree(pkg / "pico")
    res = tmp_path / "r.txt"
    assert install(pkg, root, result=res).returncode != 0
    assert res.read_text() == "FAIL package is missing pico\n"


def test_uninstall_clears_root_before_persist(pkg, root, tmp_path):
    # In read-only mode the root is an overlay over the card: the overlay's entries go first.
    persist = make_root(tmp_path / "card")
    assert install(pkg, root, "--persist", str(persist)).returncode == 0
    log = tmp_path / "rm.log"
    shim = SHIM / "rm"
    shim.write_text('#!/bin/sh\nprintf \'%%s\\n\' "$*" >> "%s"\nPATH=${PATH#*:} exec rm "$@"\n' % log)
    shim.chmod(0o755)
    try:
        p = uninstall(pkg, root, "--persist", str(persist))
    finally:
        shim.unlink()
    assert p.returncode == 0, p.stdout + p.stderr
    calls = log.read_text().splitlines()
    data = "/usr/local/share/joshua/espeak-ng-data"
    in_root = [i for i, c in enumerate(calls) if str(root) + "/" in c]
    in_card = [i for i, c in enumerate(calls) if str(persist) + "/" in c]
    assert any(str(root) + data in calls[i] for i in in_root)
    assert any(str(persist) + data in calls[i] for i in in_card)
    assert max(in_root) < min(in_card), calls
    for r in (root, persist):
        assert not (r / "opt/nextpi/bin/joshua").exists() and not os.path.lexists(r / data[1:])


def test_purge_removes_conf_roms_and_log(pkg, root):
    assert install(pkg, root).returncode == 0
    (root / "var/log").mkdir(parents=True)
    (root / "run").mkdir(parents=True, exist_ok=True)
    (root / "run/joshuad.log").write_text("joshuad: log\n")
    (root / "var/log/messages").write_text("other\n")
    p = uninstall(pkg, root, "--purge")
    assert p.returncode == 0, p.stdout + p.stderr
    assert not (root / "run/joshuad.log").exists() and (root / "var/log/messages").is_file()
    assert not (root / "etc/joshua.conf").exists() and not (root / "usr/local/share/joshua").exists()


def test_fail_writes_result(pkg, root, tmp_path):
    # A regular file where a directory is needed: root ignores permission bits.
    bindir = root / "usr/local/bin"
    shutil.rmtree(bindir)
    bindir.write_text("not a directory")
    res = tmp_path / "r.txt"
    p = install(pkg, root, result=res)
    assert p.returncode != 0
    assert res.read_text().startswith("FAIL ")


def test_bad_argument_writes_result(pkg, root, tmp_path):
    res = tmp_path / "r.txt"
    p = install(pkg, root, "--bogus", result=res)
    assert p.returncode != 0
    assert res.read_text().startswith("FAIL ")


# Files AlpineNext ships and replaces in its own updates: Joshua never writes them.
ALPINENEXT_FILES = ("opt/controlpanel-cgi/cgi-bin/services", "opt/controlpanel-cgi/cgi-bin/service-ctl",
                    "usr/local/bin/alpine-next-setup")


def test_alpinenext_files_untouched(pkg, root, tmp_path):
    persist = make_root(tmp_path / "card")
    (root / ALPINENEXT_FILES[0]).write_text('SERVICES="tapeplayer joshuad samba"\n')   # even naming joshuad
    trees = (root, persist)

    def state():
        return [((t / f).read_bytes(), (t / f).stat().st_mtime_ns, (t / f).stat().st_ino)
                for t in trees for f in ALPINENEXT_FILES]

    before = state()
    p = install(pkg, root, "--persist", str(persist))
    assert p.returncode == 0 and p.stderr == "", p.stdout + p.stderr
    assert state() == before
    p = uninstall(pkg, root, "--persist", str(persist), "--purge")
    assert p.returncode == 0, p.stdout + p.stderr
    assert state() == before


def test_service_file_dated_after_openrc_cache(pkg, root):
    dep = root / "var/cache/rc/deptree"
    dep.parent.mkdir(parents=True)
    dep.write_text("")
    future = 4102444800  # 2100-01-01, later than any clock the test runs under
    os.utime(dep, (future, future))
    p = install(pkg, root)
    assert p.returncode == 0, p.stdout + p.stderr
    assert (root / "etc/init.d/joshuad").stat().st_mtime == future + 1


def test_uninstall_remount_failure_removes_nothing(pkg, root, tmp_path):
    persist = make_root(tmp_path / "card")
    assert install(pkg, root, "--persist", str(persist)).returncode == 0
    (root / "proc").mkdir()
    (root / "proc/mounts").write_text("dev %s vfat ro 0 0\n" % persist)
    shim = SHIM / "mount"
    shim.write_text("#!/bin/sh\nexit 1\n")
    shim.chmod(0o755)
    try:
        p = uninstall(pkg, root, "--persist", str(persist))
    finally:
        shim.unlink()
    assert p.returncode != 0
    assert (root / "opt/nextpi/bin/joshua").is_file()
    assert (persist / "opt/nextpi/bin/joshua").is_file()


def test_persist_roms_kept_then_purged(pkg, root, tmp_path):
    persist = make_root(tmp_path / "card")
    args = ("--persist", str(persist))
    assert install(pkg, root, *args).returncode == 0
    roms = [t / "usr/local/share/joshua/roms/u.rom" for t in (root, persist)]
    for r in roms:
        r.write_bytes(b"\x01")
    assert install(pkg, root, *args).returncode == 0
    assert all(r.read_bytes() == b"\x01" for r in roms)
    assert uninstall(pkg, root, *args).returncode == 0 and all(r.is_file() for r in roms)
    assert uninstall(pkg, root, *args, "--purge").returncode == 0
    assert not any(r.exists() for r in roms)
