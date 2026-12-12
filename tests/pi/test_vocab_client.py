# SPDX-License-Identifier: GPL-3.0-or-later
import os
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

from daemon import *  # noqa: F401,F403 - constants, helpers and the reap_daemons fixture
from test_client import CLIENT
from test_vocab import KNOWN, KNOWN_CHIP

TALKIE = env_dir("TALKIE_DIR")

KNOWN_N = {"diner": 1, "soundbites": 4, "acorn": 165, "clock": 35, "large": 403, "male": 206,
           "ti99": 360, "start": 7, "voltmeter": 24}


def src(*names):
    return "".join("uint8_t sp%s[] PROGMEM = {0x01,0x02,0x%02X};\n" % (n, i + 1)
                   for i, n in enumerate(names))


THREE = src("ONE", "TWO", "THREE")
START = src("DANGER", "A1", "A2", "A3", "A4", "A5", "A6")


class V:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.dir = tmp_path / "voc"
        self.card = tmp_path / "nocard"
        self.conf = tmp_path / "v.conf"
        self.conf.write_text("vocab_dir = %s\n" % self.dir)

    def run(self, *args, **env):
        e = dict(os.environ, JOSHUA_CONF=str(self.conf), JOSHUA_SOCK=str(self.tmp / "none.sock"),
                 JOSHUA_CARD_ROOT=str(self.card))
        e.update(env)
        p = subprocess.run([str(CLIENT), "vocab"] + list(args), capture_output=True, text=True,
                           timeout=30, env=e)
        return p.returncode, p.stdout, p.stderr

    def file(self, name, text):
        f = self.tmp / name
        f.write_bytes(text.encode() if isinstance(text, str) else text)
        return str(f)


@pytest.fixture
def v(tmp_path):
    return V(tmp_path)


NOT_RUNNING = "; the daemon is not running and will find it at start\n"


def test_install_source_and_list(v):
    rc, out, _ = v.run("install", v.file("mywords.ino", THREE))
    assert (rc, out) == (0, "installed mywords 3 words" + NOT_RUNNING)
    assert (v.dir / "mywords.voc").is_file()
    assert v.run("list") == (0, "mywords 5220 3\n", "")
    assert v.run("words", "mywords") == (0, "ONE\nTWO\nTHREE\n", "")


def test_install_known_named_by_content(v):
    rc, out, _ = v.run("install", v.file("VOCAB_~1.INO", START))
    assert (rc, out) == (0, "installed start 7 words" + NOT_RUNNING)
    assert (v.dir / "start.voc").is_file()


def test_name_arg_over_known(v):
    rc, out, _ = v.run("install", v.file("VOCAB_~1.INO", START), "acorn52", "5200")
    assert (rc, out) == (0, "installed acorn52 7 words" + NOT_RUNNING)
    assert v.run("list") == (0, "acorn52 5200 7\n", "")


def test_tilde_stem_refused(v):
    rc, out, err = v.run("install", v.file("VOCAB_~2.INO", THREE))
    f = str(v.tmp / "VOCAB_~2.INO")
    assert (rc, out, err) == (1, "", "rename %s to 8 characters or fewer\n" % f)
    assert not v.dir.exists()


def test_no_arrays_refused(v):
    f = v.file("empty.ino", "void setup() {}\nint x[] = {1};\n")
    assert v.run("install", f) == (1, "", "no words in %s: it holds no LPC arrays\n" % f)
    assert not v.dir.exists()


def test_name_and_chip_args(v):
    f = v.file("f.ino", THREE)
    rc, out, _ = v.run("install", f, "ours", "5200")
    assert (rc, out) == (0, "installed ours 3 words" + NOT_RUNNING)
    assert v.run("list") == (0, "ours 5200 3\n", "")
    assert v.run("install", f, "5220") == (1, "", "bad name 5220\n")
    assert v.run("install", f, "Bad Name") == (1, "", "bad name Bad Name\n")


def test_lpc_adds_to_my(v):
    rc, out, _ = v.run("install", v.file("HELLO.lpc", b"\x01\x02\x03"))
    assert (rc, out) == (0, "installed my 1 words" + NOT_RUNNING)
    rc, out, _ = v.run("install", v.file("World.LPC", b"\x04\x05"))
    assert (rc, out) == (0, "installed my 2 words" + NOT_RUNNING)
    assert v.run("words", "my") == (0, "HELLO\nWorld\n", "")
    assert v.run("list") == (0, "my 5220 2\n", "")


def test_lpc_into_named_vocabulary(v):
    rc, out, _ = v.run("install", v.file("a.lpc", b"\x01"), "mine")
    assert (rc, out) == (0, "installed mine 1 words" + NOT_RUNNING)
    assert v.run("words", "mine") == (0, "a\n", "")


def test_reinstall_replaces(v):
    f = v.file("mywords.ino", THREE)
    assert v.run("install", f)[0] == 0
    assert v.run("install", f)[1] == "installed mywords 3 words" + NOT_RUNNING
    assert v.run("list") == (0, "mywords 5220 3\n", "")
    w = v.file("HELLO.lpc", b"\x01")
    assert v.run("install", w)[1] == "installed my 1 words" + NOT_RUNNING
    w = v.file("HELLO.lpc", b"\x01\x02")
    assert v.run("install", w)[1] == "installed my 1 words" + NOT_RUNNING
    assert v.run("list") == (0, "my 5220 1\nmywords 5220 3\n", "")


def test_remove_word_and_vocab(v, tmp_path):
    card = tmp_path / "card"
    card.mkdir()
    env = {"JOSHUA_CARD_ROOT": str(card)}
    cardcopy = Path(str(card) + str(v.dir)) / "my.voc"
    assert v.run("install", v.file("HELLO.lpc", b"\x01"), **env)[0] == 0
    assert v.run("install", v.file("BYE.lpc", b"\x02"), **env)[0] == 0
    assert cardcopy.read_bytes() == (v.dir / "my.voc").read_bytes()
    assert v.run("remove", "MY/hello", **env) == (0, "removed my/HELLO\n", "")
    assert v.run("words", "my") == (0, "BYE\n", "")
    assert cardcopy.read_bytes() == (v.dir / "my.voc").read_bytes()
    assert v.run("remove", "my/HELLO", **env) == (1, "", "not installed my/HELLO\n")
    assert v.run("remove", "My", **env) == (0, "removed my\n", "")
    assert v.run("list") == (0, "", "")
    assert not (v.dir / "my.voc").exists() and not cardcopy.exists()
    assert v.run("remove", "my", **env) == (1, "", "not installed my\n")
    assert v.run("words", "my") == (1, "", "not installed my\n")


def test_bad_names_and_usage(v):
    assert v.run("remove", "../x") == (1, "", "bad name ../x\n")
    assert v.run("words", "a/b") == (1, "", "bad name a/b\n")
    rc, _, err = v.run()
    assert rc == 2 and "joshua vocab install" in err
    assert v.run("install")[0] == 2
    assert v.run("install", str(v.tmp / "missing.ino"))[0] == 1


def test_folder_as_file_refused(v):
    (v.tmp / "x.lpc").mkdir()
    for f in (str(v.tmp), str(v.tmp / "x.lpc")):
        assert v.run("install", f) == (1, "", "read %s: not a file\n" % f)
    assert not v.dir.exists()


@pytest.mark.parametrize("stem", ["A B", "A\x01B", "A\x7fB", "HELLOT~1"])
def test_lpc_stem_unsayable_refused(v, stem):
    assert v.run("install", v.file(stem + ".lpc", b"\x01")) == (1, "", "bad name %s\n" % stem)
    assert not v.dir.exists()


def test_remove_word_from_damaged_file(v):
    assert v.run("install", v.file("HELLO.lpc", b"\x01"))[0] == 0
    f = v.dir / "my.voc"
    f.write_bytes(f.read_bytes()[:-1])
    assert v.run("remove", "my/HELLO") == (1, "", "%s: file damaged\n" % f)


def test_card_remove_fails(tmp_path):
    vd = tmp_path / "voc"
    d = start_daemon(tmp_path, vocab_dir=vd)
    card = tmp_path / "card"
    e = dict(os.environ, JOSHUA_CONF=str(d.conf), JOSHUA_SOCK=d.sock, JOSHUA_CARD_ROOT=str(card))

    def run(*args):
        p = subprocess.run([str(CLIENT), "vocab"] + list(args), capture_output=True, text=True,
                           timeout=30, env=e)
        return p.returncode, p.stdout, p.stderr

    f = tmp_path / "mywords.ino"
    f.write_text(THREE)
    card.mkdir()
    assert run("install", str(f))[0] == 0
    c = Client(d.sock)
    assert c.req(SELECT, b"\x04")[0] == OK
    assert "mywords" in list_all(c, 0)[0]
    copy = Path(str(card) + str(vd)) / "mywords.voc"
    copy.unlink()
    copy.mkdir()  # the card copy cannot be unlinked
    rc, out, err = run("remove", "mywords")
    assert (rc, out) == (1, "")
    assert err.startswith("remove %s: " % copy) and err.endswith("\nremoved mywords from the Pi, not from the card\n")
    assert not (vd / "mywords.voc").exists()
    assert "mywords" not in list_all(c, 0)[0]


def test_card_copy_fails_daemon_told(tmp_path):
    vd = tmp_path / "voc"
    d = start_daemon(tmp_path, vocab_dir=vd)
    card = tmp_path / "card"
    copy = Path(str(card) + str(vd)) / "mywords.voc"
    copy.mkdir(parents=True)  # the card copy cannot be written
    e = dict(os.environ, JOSHUA_CONF=str(d.conf), JOSHUA_SOCK=d.sock, JOSHUA_CARD_ROOT=str(card))
    f = tmp_path / "mywords.ino"
    f.write_text(THREE)
    p = subprocess.run([str(CLIENT), "vocab", "install", str(f)], capture_output=True, text=True,
                       timeout=30, env=e)
    assert (p.returncode, p.stdout) == (1, "") and p.stderr.startswith("write %s: " % copy)
    assert (vd / "mywords.voc").is_file()
    c = Client(d.sock)
    assert c.req(SELECT, b"\x04")[0] == OK
    assert "mywords" in list_all(c, 0)[0]


def test_daemon_not_answering(v):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    path = str(v.tmp / "mute.sock")
    s.bind(path)
    s.listen(1)  # never accepted: the connect succeeds and ROMS has no reply
    try:
        rc, out, _ = v.run("install", v.file("mywords.ino", THREE), JOSHUA_SOCK=path)
    finally:
        s.close()
    assert (rc, out) == (0, "installed mywords 3 words; the daemon did not answer and will find it"
                            " at start or on the next ROMS\n")


def test_daemon_sees_install(tmp_path):
    vd = tmp_path / "voc"
    d = start_daemon(tmp_path, vocab_dir=vd)
    f = tmp_path / "mywords.ino"
    f.write_text(THREE)
    e = dict(os.environ, JOSHUA_CONF=str(d.conf), JOSHUA_SOCK=d.sock,
             JOSHUA_CARD_ROOT=str(tmp_path / "nocard"))
    p = subprocess.run([str(CLIENT), "vocab", "install", str(f)], capture_output=True, text=True,
                       timeout=30, env=e)
    assert (p.returncode, p.stdout) == (0, "installed mywords 3 words\n")
    c = Client(d.sock)
    assert c.req(SELECT, b"\x04")[0] == OK
    names, _ = list_all(c, 0)
    assert any("mywords" in n for n in names), names


def test_conf_keys(tmp_path):
    vd = tmp_path / "elsewhere"
    conf = tmp_path / "k.conf"
    conf.write_text("vocab_dir = %s\ntms_vocab = mywords\n" % vd)
    e = dict(os.environ, JOSHUA_CONF=str(conf), JOSHUA_SOCK=str(tmp_path / "none.sock"),
             JOSHUA_CARD_ROOT=str(tmp_path / "nocard"))
    f = tmp_path / "mywords.ino"
    f.write_text(THREE)
    p = subprocess.run([str(CLIENT), "vocab", "install", str(f)], capture_output=True, text=True,
                       timeout=30, env=e)
    assert p.returncode == 0 and p.stderr == "", p.stderr
    assert (vd / "mywords.voc").is_file()


@pytest.mark.skipif(not TALKIE, reason="TALKIE_DIR not set or not a folder")
def test_install_every_talkie_file(v):
    files = sorted(p for ext in ("*.ino", "*.h", "*.hpp") for p in Path(TALKIE).rglob(ext))
    assert files
    installed = refused = 0
    for i, f in enumerate(files):
        use = f
        if len(f.stem) > 8:
            use = v.tmp / ("F%03d~1%s" % (i, f.suffix.upper()))
            shutil.copyfile(f, use)
        rc, out, err = v.run("install", str(use))
        if rc == 0:
            assert out.startswith("installed "), (f, out, err)
            name, n = out.split()[1], int(out.split()[2])
            if f.stem in KNOWN:
                assert name == KNOWN[f.stem], f
                assert n == KNOWN_N[name], f
            installed += 1
        else:
            assert err == "no words in %s: it holds no LPC arrays\n" % use, (f, out, err)
            refused += 1
    assert installed
    rc, out, err = v.run("list")
    assert rc == 0, err
    for line in out.splitlines():
        name, chip = line.split()[:2]
        assert chip == KNOWN_CHIP.get(name, "5220"), line
