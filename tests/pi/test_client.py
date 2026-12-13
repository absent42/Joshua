# SPDX-License-Identifier: GPL-3.0-or-later
import importlib.util
import os
import re
import shutil
import socket
import subprocess
import threading
from pathlib import Path

import pytest

from daemon import *  # noqa: F401,F403 - constants, helpers and the reap_daemons fixture
from daemon import _xor
from test_link import TEST_ENGINE, slow_link  # noqa: F401 - slow_link is a fixture
from test_streams import FIRST, LAST, pieces, tms_out
from test_tms5220 import TALKIE, V1, V2, pack, want_frames

CLIENT = ROOT / "build" / "pi-host" / "joshua"

# Files the fake-daemon tests create in their directory.
JC_FILES = ["fake.sock", "fake.sock2", "fake.sock3", "data.bin", "data2.bin", "dash.sock",
            "order0.sock", "order1.sock", "order2.sock", "dopt.sock", "names.sock",
            "names.sock2", "pico.sock", "size1025.sock", "size2046.sock"]


@pytest.fixture
def jc_dir():
    """/tmp/jc-<pid>, removed at teardown."""
    base = Path("/tmp") / ("jc-" + str(os.getpid()))
    base.mkdir(exist_ok=True)
    yield base
    for name in JC_FILES:
        (base / name).unlink(missing_ok=True)
    base.rmdir()


def run(d, *args, sock=None):
    env = dict(os.environ, JOSHUA_SOCK=sock if sock is not None else d.sock)
    p = subprocess.run([str(CLIENT)] + list(args), capture_output=True, text=True,
                       timeout=5, env=env)
    return p.returncode, p.stdout


def test_say_ok(d):
    rc, out = run(d, "say", "-e", "test", "hello", "world")
    assert rc == 0 and re.fullmatch(r"OK \d+\n", out), out
    wait_until(lambda: frames_in(d.file_out) > 0 if Path(d.file_out).exists() else False, TIMEOUT)


def test_say_options_reach_daemon(d):
    rc, out = run(d, "say", "-e", "test", "-V", "0", "beep")
    assert rc == 0 and out.startswith("OK"), out
    wait_until(lambda: Path(d.file_out).exists() and frames_in(d.file_out) > 0, TIMEOUT)
    assert peak(d.file_out) == 0
    rc, out = run(d, "say", "-e", "test", "-V", "255", "beep")
    assert rc == 0
    wait_until(lambda: peak(d.file_out) > 0, TIMEOUT)


def test_status_line(d):
    rc, out = run(d, "status")
    assert rc == 0
    assert re.fullmatch(r"(idle|speaking) used=\d+ free=\d+ engine=\d+ done=\d+\n", out), out
    assert "free=%d" % QUEUE_SLOTS in out


def test_stop(d):
    assert run(d, "stop") == (0, "OK\n")


def test_no_daemon(d):
    d.stop()
    assert run(d, "stop") == (1, "ERROR:249 daemon not running\n")


def test_bad_engine_name(d):
    rc, out = run(d, "say", "-e", "nosuch", "hi")
    assert rc == 1 and out.startswith("ERROR:254"), out


def test_voices_lists(d):
    rc, out = run(d, "voices", "-e", "test")
    assert rc == 0
    assert out.split("\n") == ["voice%02d" % i for i in range(100)] + ["x" * 31, ""]


def test_voices_espeak_variants(tmp_path):
    d = start_daemon(tmp_path, espeak_data=ESPEAK_DATA)
    rc, out = run(d, "voices")
    assert rc == 0 and out.endswith("\n")
    voices, variants = out[:-1].split("\n\n")
    assert "en" in voices.split("\n") and "f3" in variants.split("\n")


def test_voices_bad_engine(d):
    rc, out = run(d, "voices", "-e", "nosuch")
    assert rc == 1 and out.startswith("ERROR:254"), out


def test_voices_absent_engine(d):
    rc, out = run(d, "voices", "-e", "espeak")
    assert rc == 1 and out.startswith("ERROR:251"), out


def test_say_slow_open_ok(tmp_path):
    d = start_daemon(tmp_path, test_open_delay_ms=600)
    rc, out = run(d, "say", "-e", "test", "hi")
    assert rc == 0 and out.startswith("OK"), out


def test_say_late_open(tmp_path):
    d = start_daemon(tmp_path, test_open_delay_ms=1200)
    rc, out = run(d, "say", "-e", "test", "hi")
    assert rc == 1 and out.startswith("ERROR:246 audio device slow"), out


def test_version_line(d):
    rc, out = run(d, "version")
    assert rc == 0 and out == "joshua %s daemon %s proto 2\n" % (PKG_VERSION, PKG_MAJOR_MINOR), out
    assert d.log_has("joshuad: client kind 2 protocol 2 version %s\n" % PKG_MAJOR_MINOR)
    assert d.log_has("joshuad %s listening on " % PKG_VERSION)


def test_version_three_part(d, tmp_path):
    # Client only, into its own OUT: the shared build/pi-host keeps the Makefile's version.
    out = tmp_path / "out"
    subprocess.run(["make", "-C", str(ROOT / "pi"), "OUT=%s" % out, "VERSION=7.8.9", "%s/joshua" % out],
                   check=True, capture_output=True, stdin=subprocess.DEVNULL)
    p = subprocess.run([str(out / "joshua"), "version"], capture_output=True, text=True,
                       env=dict(os.environ, JOSHUA_SOCK=d.sock), stdin=subprocess.DEVNULL)
    assert p.returncode == 0 and p.stdout == "joshua 7.8.9 daemon %s proto 2\n" % PKG_MAJOR_MINOR, p


def test_makefile_change_rebuilds_versioned():
    # -W Makefile: what make would do were the Makefile newer, on the host build just made.
    p = subprocess.run(["make", "-C", str(ROOT / "pi"), "-n", "-W", "Makefile", "joshuad", "joshua"],
                       capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL)
    assert "src/joshuad.c" in p.stdout and "src/server.c" in p.stdout, p.stdout
    assert "-o ../build/pi-host/joshua\n" in p.stdout + "\n", p.stdout
    assert "src/frame.c" not in p.stdout, p.stdout


def test_usage_and_range(d):
    assert run(d)[0] == 2
    assert run(d, "frobnicate")[0] == 2
    rc, out = run(d, "say", "-p", "256", "hi")
    assert rc == 1 and out.startswith("ERROR:254")
    rc, out = run(d, "say")
    assert rc == 1 and out.startswith("ERROR:254")


def test_data_hex_and_errors(d):
    rc, out = run(d, "data", "0g")
    assert rc == 1 and out.startswith("ERROR:254")
    rc, out = run(d, "data", "-e", "test", "0")  # odd digit count
    assert rc == 1 and out.startswith("ERROR:254")


def _fake_daemon(path, got, status=None):
    """Answer every request with OK and a ticket of 9, or with status(cmd, payload) when that is
    not OK; record (cmd, payload)."""
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(1)

    def serve():
        conn, _ = srv.accept()
        conn.settimeout(2)
        try:
            while True:
                h = conn.recv(5, socket.MSG_WAITALL)
                if len(h) < 5:
                    return
                n = h[3] | h[4] << 8
                body = conn.recv(n + 1, socket.MSG_WAITALL) if n + 1 else b""
                got.append((h[1], body[:-1]))
                st = status(h[1], body[:-1]) if status else OK
                rb = bytes([h[1], h[2], OK, 1, 9]) if st == OK else bytes([h[1], h[2], st, 0])
                conn.sendall(bytes([SYNC_REP]) + rb + bytes([_xor(rb)]))
        except OSError:
            pass
        finally:
            conn.close()
            srv.close()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    return t


def test_data_payload_and_say_order(jc_dir):
    base = jc_dir
    path = str(base / "fake.sock")
    got = []
    t = _fake_daemon(path, got)
    f = base / "data.bin"
    f.write_bytes(b"\x01\x02\x03")
    assert run(None, "data", "-e", "tms5220", "0a 0B", "ff", sock=path) == (0, "OK 9\n")
    t.join(3)
    assert got == [(SELECT, b"\x04"), (PHONEME, b"\x0a\x0b\xff")]

    got.clear()
    t = _fake_daemon(path + "2", got)
    assert run(None, "data", "-f", str(f), sock=path + "2") == (0, "OK 9\n")
    t.join(3)
    assert got == [(PHONEME, b"\x01\x02\x03")]

    got.clear()
    t = _fake_daemon(path + "3", got)
    rc = run(None, "say", "-s", "7", "-e", "espeak", "-v", "en", "-V", "9", "a", "b", sock=path + "3")
    t.join(3)
    assert rc == (0, "OK 9\n")
    assert got == [(PARAM, bytes([PARAM_SPEED, 7])), (SELECT, b"\x00"), (VOICE, b"en"),
                   (PARAM, bytes([5, 9])), (SPEAK, b"a b")]


def test_say_pico_selects_engine_1(jc_dir):
    path = str(jc_dir / "pico.sock")
    got = []
    t = _fake_daemon(path, got)
    assert run(None, "say", "-e", "pico", "hi", sock=path) == (0, "OK 9\n")
    t.join(3)
    assert got == [(SELECT, b"\x01"), (SPEAK, b"hi")]
    assert run(None, "say", "-e", "PICO", "hi", sock=path) == (1, "ERROR:254 invalid request\n")


def test_say_double_dash_ends_options(jc_dir):
    path = str(jc_dir / "dash.sock")
    got = []
    t = _fake_daemon(path, got)
    assert run(None, "say", "-e", "espeak", "--", "-x", "y", sock=path) == (0, "OK 9\n")
    t.join(3)
    assert got == [(SELECT, b"\x00"), (SPEAK, b"-x y")]


def test_data_engine_with_file_any_order(jc_dir):
    base = jc_dir
    f = base / "data2.bin"
    f.write_bytes(b"\x05\x06")
    want = [(SELECT, b"\x04"), (PHONEME, b"\x05\x06")]
    for i, args in enumerate([("-e", "tms5220", "-f", str(f)),
                              ("-f", str(f), "-e", "tms5220")]):
        got = []
        path = str(base / ("order%d.sock" % i))
        t = _fake_daemon(path, got)
        assert run(None, "data", *args, sock=path) == (0, "OK 9\n")
        t.join(3)
        assert got == want

    got = []  # every -e is sent, in order, as for say
    path = str(base / "order2.sock")
    t = _fake_daemon(path, got)
    assert run(None, "data", "-e", "sp0256", "-f", str(f), "-e", "tms5220", sock=path) == (0, "OK 9\n")
    t.join(3)
    assert got == [(SELECT, b"\x03"), (SELECT, b"\x04"), (PHONEME, b"\x05\x06")]


def test_data_voice_and_rate_options(jc_dir):
    path = str(jc_dir / "dopt.sock")
    got = []
    t = _fake_daemon(path, got)
    assert run(None, "data", "-e", "tms5220", "-v", "5200", "-s", "200", "0a", sock=path) == (0, "OK 9\n")
    t.join(3)
    assert got == [(SELECT, b"\x04"), (VOICE, b"5200"), (PARAM, bytes([PARAM_SPEED, 200])),
                   (PHONEME, b"\x0a")]


def test_data_names(d):
    rc, out = run(d, "data", "-e", "sp0256", "-a", "HH1 EH LL OW")
    assert rc == 0 and re.fullmatch(r"OK \d+\n", out), out


def test_data_names_payload(jc_dir):
    path = str(jc_dir / "names.sock")
    got = []
    t = _fake_daemon(path, got)
    assert run(None, "data", "-e", "sp0256", "-a", "hh1 eh", sock=path) == (0, "OK 9\n")
    t.join(3)
    assert got == [(SELECT, b"\x03"), (PHONEME, b"\xffhh1 eh")]

    got.clear()
    t = _fake_daemon(path + "2", got)
    assert run(None, "data", "-e", "sp0256", "-a", "HH1", "EH", "#forty", sock=path + "2") == (0, "OK 9\n")
    t.join(3)
    assert got == [(SELECT, b"\x03"), (PHONEME, b"\xffHH1 EH #forty")]


def test_data_names_bad(d):
    for args in (("-a", "HH1", "XX"), ("-f", "x.bin", "-a", "HH1"), ("-a", ""), ("-a",),
                 ("-a", "x" * 1024), ("-a", "x" * 511, "y" * 512)):
        rc, out = run(d, "data", "-e", "sp0256", *args)
        assert rc == 1 and out.startswith("ERROR:254"), (args, out)


TEST_IMG = bytes((i * 7 + 3) & 0xFF for i in range(64))


def run_rom(d, *args, sock=None, **env):
    """Client run against d's config; returns (rc, stdout, stderr)."""
    e = dict(os.environ, JOSHUA_SOCK=sock if sock is not None else d.sock,
             JOSHUA_CONF=str(d.conf))
    e.update(env)
    p = subprocess.run([str(CLIENT)] + list(args), capture_output=True, text=True,
                       timeout=5, env=e)
    return p.returncode, p.stdout, p.stderr


def rom_d(tmp_path):
    rd = tmp_path / "roms"
    return start_daemon(tmp_path, rom_dir=rd), rd


def test_rom_list_none(tmp_path):
    d, _ = rom_d(tmp_path)
    rc, out, _ = run_rom(d, "rom", "list")
    assert rc == 0
    assert [ln.split()[1:] for ln in out.splitlines()] == [
        ["missing", "4096"], ["missing", "2048"], ["missing", "2048"], ["missing", "2048"]]
    assert [ln.split()[0] for ln in out.splitlines()] == ["cts256a", "al2", "012", "currah"]


def test_rom_list_no_daemon(d):
    d.stop()
    assert run(d, "rom", "list") == (1, "ERROR:249 daemon not running\n")


def test_rom_install_unknown(tmp_path):
    d, rd = rom_d(tmp_path)
    f = tmp_path / "x.bin"
    f.write_bytes(bytes(100))
    rc, out, err = run_rom(d, "rom", "install", str(f))
    assert rc == 1 and err == "not a known ROM (sizes accepted: 2048, 4096)\n", err
    assert not rd.exists()


def test_rom_install_test_image(tmp_path):
    d, rd = rom_d(tmp_path)
    f = tmp_path / "x.bin"
    f.write_bytes(TEST_IMG)
    assert run_rom(d, "rom", "install", str(f)) == (0, "installed test\n", "")
    assert (rd / "test.rom").read_bytes() == TEST_IMG
    assert Client(d.sock).req(ROMS) == (OK, b"\x80")
    assert [p.name for p in rd.iterdir() if p.name.startswith(".")] == []


def test_rom_install_too_large(tmp_path):
    d, rd = rom_d(tmp_path)
    f = tmp_path / "x.bin"
    f.write_bytes(bytes(4097))
    rc, out, err = run_rom(d, "rom", "install", str(f))
    assert rc == 1 and err == "not a known ROM (sizes accepted: 2048, 4096)\n", err
    assert not rd.exists()


def test_rom_install_no_daemon(tmp_path):
    d, rd = rom_d(tmp_path)
    d.stop()
    f = tmp_path / "x.bin"
    f.write_bytes(TEST_IMG)
    rc, out, _ = run_rom(d, "rom", "install", str(f))
    assert rc == 0 and out.endswith("will find it at start\n"), out
    assert (rd / "test.rom").read_bytes() == TEST_IMG


def test_rom_install_follows_conf(tmp_path):
    d, _ = rom_d(tmp_path)
    conf = tmp_path / "other.conf"
    conf.write_text("rom_dir = %s\n" % (tmp_path / "elsewhere"))
    f = tmp_path / "x.bin"
    f.write_bytes(TEST_IMG)
    rc, out, _ = run_rom(d, "rom", "install", str(f), JOSHUA_CONF=str(conf))
    assert rc == 0, out
    assert (tmp_path / "elsewhere" / "test.rom").read_bytes() == TEST_IMG


def test_rom_install_bad_conf(tmp_path):
    d, _ = rom_d(tmp_path)
    conf = tmp_path / "bad.conf"
    conf.write_text("linger_ms = x\nrom_dir = %s\n" % (tmp_path / "elsewhere"))
    f = tmp_path / "x.bin"
    f.write_bytes(TEST_IMG)
    rc, out, err = run_rom(d, "rom", "install", str(f), JOSHUA_CONF=str(conf))
    assert rc == 1 and "bad setting" in err
    assert not (tmp_path / "elsewhere").exists()


def test_rom_install_error_names_rom(tmp_path):
    d, rd = rom_d(tmp_path)
    (rd / ".test.rom.tmp").mkdir(parents=True)
    f = tmp_path / "x.bin"
    f.write_bytes(TEST_IMG)
    rc, out, err = run_rom(d, "rom", "install", str(f))
    assert rc == 1 and err.startswith("write %s/test.rom:" % rd)


def test_rom_install_no_card(tmp_path):
    d, _ = rom_d(tmp_path)
    f = tmp_path / "x.bin"
    f.write_bytes(TEST_IMG)
    rc, out, _ = run_rom(d, "rom", "install", str(f),
                         JOSHUA_CARD_ROOT=str(tmp_path / "nocard"))
    assert (rc, out) == (0, "installed test\n")
    assert not (tmp_path / "nocard").exists()


def test_rom_install_card_copy(tmp_path):
    d, rd = rom_d(tmp_path)
    card = tmp_path / "card"
    card.mkdir()
    f = tmp_path / "x.bin"
    f.write_bytes(TEST_IMG)
    rc, out, _ = run_rom(d, "rom", "install", str(f), JOSHUA_CARD_ROOT=str(card))
    assert rc == 0, out
    assert (Path(str(card) + str(rd)) / "test.rom").read_bytes() == TEST_IMG
    assert (rd / "test.rom").read_bytes() == TEST_IMG


@needs_roms
def test_rom_install_real(tmp_path):
    d, rd = rom_d(tmp_path)
    cases = [("cts256a.bin", "cts256a"), ("al2.bin", "al2"), ("sp0256a-al2.bin", "al2"),
             ("sp0256-al2-reversed-bit-order.rom", "al2"), ("sp0256-012.bin", "012"),
             ("currah.rom", "currah")]
    for fname, name in cases:
        src = Path(ROM_DIR) / fname
        rc, out, err = run_rom(d, "rom", "install", str(src))
        assert (rc, out) == (0, "installed %s\n" % name), (fname, err)
        assert (rd / (name + ".rom")).read_bytes() == src.read_bytes()
    rc, out, _ = run_rom(d, "rom", "list")
    assert rc == 0 and out.count(" installed ") == 4, out


def run_pico(tmp_path, *args, **env):
    """Client run with pico_data = tmp_path/pico and no daemon; returns (rc, stdout, stderr)."""
    conf = tmp_path / "pico.conf"
    conf.write_text("pico_data = %s\n" % (tmp_path / "pico"))
    e = dict(os.environ, JOSHUA_CONF=str(conf), JOSHUA_SOCK=str(tmp_path / "none.sock"),
             JOSHUA_CARD_ROOT=str(tmp_path / "nocard"))
    e.update(env)
    p = subprocess.run([str(CLIENT)] + list(args), capture_output=True, text=True,
                       timeout=10, env=e)
    return p.returncode, p.stdout, p.stderr


def test_pico_install_names_by_header(tmp_path):
    src = PICO_DATA / "en-GB_kh0_sg.bin"
    f = tmp_path / "EN-GB_~1.BIN"
    shutil.copyfile(src, f)
    assert run_pico(tmp_path, "pico", "install", str(f)) == (0, "installed en-GB_kh0_sg\n", "")
    pd = tmp_path / "pico"
    assert (pd / "en-GB_kh0_sg.bin").read_bytes() == src.read_bytes()
    assert sorted(p.name for p in pd.iterdir()) == ["en-GB_kh0_sg.bin"]


def test_pico_install_ta(tmp_path):
    f = tmp_path / "anyname"
    shutil.copyfile(PICO_DATA / "en-GB_ta.bin", f)
    assert run_pico(tmp_path, "pico", "install", str(f)) == (0, "installed en-GB_ta\n", "")
    assert (tmp_path / "pico" / "en-GB_ta.bin").read_bytes() == f.read_bytes()


def test_pico_install_refuses_other(tmp_path):
    for data in (os.urandom(100), bytes(2048)):
        f = tmp_path / "x.bin"
        f.write_bytes(data)
        assert run_pico(tmp_path, "pico", "install", str(f)) == (1, "", "not Pico data\n")
    assert not (tmp_path / "pico").exists()


def test_pico_install_refuses_bad_name(tmp_path):
    data = (PICO_DATA / "en-GB_ta.bin").read_bytes()
    bad = data.replace(b"NAME en-GB_ta_1.1.0.0-0-1", b"NAME ../xx_ta_1.1.0.0-0-1", 1)
    assert bad != data and len(bad) == len(data)
    f = tmp_path / "x.bin"
    f.write_bytes(bad)
    assert run_pico(tmp_path, "pico", "install", str(f)) == (1, "", "not Pico data\n")
    assert not (tmp_path / "pico").exists() and not (tmp_path / "xx_ta.bin").exists()


def test_pico_install_refuses_damaged(tmp_path):
    data = (PICO_DATA / "fr-FR_nk0_sg.bin").read_bytes()
    flipped = bytearray(data)
    flipped[0x44832] ^= 0xFF
    for bad in (data[:-4], bytes(flipped)):
        f = tmp_path / "x.bin"
        f.write_bytes(bad)
        assert run_pico(tmp_path, "pico", "install", str(f)) == (
            1, "", "Pico file damaged: fr-FR_nk0_sg\n")
    assert not (tmp_path / "pico").exists()


def test_pico_install_refuses_unknown(tmp_path):
    data = (PICO_DATA / "en-GB_ta.bin").read_bytes()
    other = data.replace(b"NAME en-GB_ta_1.1.0.0-0-1", b"NAME en-AU_ta_1.1.0.0-0-1", 1)
    assert other != data and len(other) == len(data)
    f = tmp_path / "x.bin"
    f.write_bytes(other)
    assert run_pico(tmp_path, "pico", "install", str(f)) == (1, "", "not Pico data\n")
    assert not (tmp_path / "pico").exists()


def test_pico_install_card_copy(tmp_path):
    card = tmp_path / "card"
    card.mkdir()
    f = tmp_path / "x.bin"
    shutil.copyfile(PICO_DATA / "en-GB_ta.bin", f)
    rc, out, _ = run_pico(tmp_path, "pico", "install", str(f), JOSHUA_CARD_ROOT=str(card))
    assert rc == 0, out
    assert (Path(str(card) + str(tmp_path / "pico")) / "en-GB_ta.bin").read_bytes() == f.read_bytes()


def test_pico_usage(tmp_path):
    for args in (("pico",), ("pico", "list"), ("pico", "install")):
        rc, out, err = run_pico(tmp_path, *args)
        assert rc == 2 and "joshua pico install <file>\n" in err, args


def test_data_bad_option_values(d):
    for args in (("-s", "256", "0a"), ("-v",), ("-e", "tms5220", "-v")):
        rc, out = run(d, "data", *args)
        assert rc == 1 and out.startswith("ERROR:254"), args


def _data_file(base, name, n):
    f = base / name
    f.write_bytes(bytes(i % 251 for i in range(n)))
    return f


def test_data_file_streams(tmp_path):
    data = pack([V1, V2] * 250, stop=False)[:3000]
    assert len(data) == 3000
    f = tmp_path / "word.lpc"
    f.write_bytes(data)
    hand = tms_out(tmp_path, "hand", "5220", pieces([data[:1023], data[1023:2046], data[2046:]]))
    assert len(hand) > 1000
    base = tmp_path / "client"
    base.mkdir()
    d = start_daemon(base)
    rc, out = run(d, "data", "-e", "tms5220", "-f", str(f))
    assert rc == 0 and re.fullmatch(r"OK \d+\n", out), out
    wait_done(Client(d.sock), int(out.split()[1]), 10)
    assert Path(d.file_out).read_bytes() == hand


def test_data_file_1024_is_one_phoneme(jc_dir):
    path = str(jc_dir / "fake.sock")
    got = []
    t = _fake_daemon(path, got)
    f = _data_file(jc_dir, "data.bin", 1024)
    assert run(None, "data", "-f", str(f), sock=path) == (0, "OK 9\n")
    t.join(3)
    assert got == [(PHONEME, f.read_bytes())]


def test_data_file_pieces_framing(jc_dir):
    path = str(jc_dir / "fake.sock")
    got = []
    t = _fake_daemon(path, got)
    f = _data_file(jc_dir, "data.bin", 2500)
    data = f.read_bytes()
    assert run(None, "data", "-e", "tms5220", "-f", str(f), sock=path) == (0, "OK 9\n")
    t.join(3)
    assert got == [(SELECT, b"\x04"),
                   (PIECE, bytes([FIRST]) + data[:1023]),
                   (PIECE, b"\x00" + data[1023:2046]),
                   (PIECE, bytes([LAST]) + data[2046:])]


@pytest.mark.parametrize("n,lens", [(1025, [1023, 2]), (2046, [1023, 1023])])
def test_data_file_boundary_sizes(jc_dir, n, lens):
    path = str(jc_dir / ("size%d.sock" % n))
    got = []
    t = _fake_daemon(path, got)
    f = _data_file(jc_dir, "data.bin", n)
    assert run(None, "data", "-e", "tms5220", "-f", str(f), sock=path) == (0, "OK 9\n")
    t.join(3)
    assert [(cmd, p[0], len(p) - 1) for cmd, p in got[1:]] == [(PIECE, FIRST, lens[0]), (PIECE, LAST, lens[1])]
    assert b"".join(p[1:] for _, p in got[1:]) == f.read_bytes()


def test_data_file_full_retried(jc_dir):  # the client waits 500 ms after each FULL
    path = str(jc_dir / "fake.sock")
    got = []
    answers = [FULL, FULL]
    t = _fake_daemon(path, got, lambda cmd, p: answers.pop(0) if cmd == PIECE and answers else OK)
    f = _data_file(jc_dir, "data.bin", 2500)
    assert run(None, "data", "-e", "tms5220", "-f", str(f), sock=path) == (0, "OK 9\n")
    t.join(3)
    firsts = [p for cmd, p in got if cmd == PIECE]
    assert len(firsts) == 5 and firsts[0] == firsts[1] == firsts[2] and firsts[2][0] == FIRST
    assert [p[0] for p in firsts[2:]] == [FIRST, 0, LAST]


def test_data_file_refusal_ends_stream(jc_dir):
    path = str(jc_dir / "fake.sock")
    got = []
    t = _fake_daemon(path, got, lambda cmd, p: INVALID if cmd == PIECE and p[0] == 0 else OK)
    f = _data_file(jc_dir, "data.bin", 2500)
    rc, out = run(None, "data", "-e", "tms5220", "-f", str(f), sock=path)
    t.join(3)
    assert (rc, out) == (1, "ERROR:%d invalid request\n" % INVALID)
    assert [(cmd, p[0]) for cmd, p in got] == [(SELECT, 4), (PIECE, FIRST), (PIECE, 0)]


def test_data_file_too_long(d, tmp_path):
    f = _data_file(tmp_path, "big.bin", 65536)
    rc, out = run(d, "data", "-e", "tms5220", "-f", str(f))
    assert rc == 1 and out.startswith("ERROR:254"), out


def test_data_file_piece_waits_for_audio_open(tmp_path):
    d = start_daemon(tmp_path, test_open_delay_ms=600)
    f = _data_file(tmp_path, "slow.bin", 1100)
    rc, out = run(d, "data", "-e", "test", "-f", str(f))
    assert rc == 0 and out.startswith("OK"), out


def test_link_piece_waits_for_audio_open(slow_link):
    slow_link.read_reply()
    assert slow_link.req(SELECT, TEST_ENGINE)[0] == OK
    assert slow_link.req(PIECE, bytes([FIRST | LAST]) + b"a", timeout=1.0)[0] == OK


@pytest.mark.skipif(not TALKIE or not list(Path(TALKIE).rglob("Demo_Toms_Diner.ino")),
                    reason="TALKIE_DIR not set or has no Demo_Toms_Diner.ino")
def test_talkie_diner_streams(tmp_path):
    spec = importlib.util.spec_from_file_location("lpc_tool", ROOT / "scripts" / "lpc-from-talkie.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    sketch = next(Path(TALKIE).rglob("Demo_Toms_Diner.ino"))
    # the tool's file writer skips words over 1024 bytes, so take the word from its parser
    data = next(w[2] for w in tool.parse(sketch.read_text(errors="replace")) if w[0] == "spDINER")
    assert len(data) == 24067
    f = tmp_path / "spDINER.lpc"
    f.write_bytes(data)
    d = start_daemon(tmp_path)
    rc, out = run(d, "data", "-e", "tms5220", "-f", str(f))
    assert rc == 0 and out.startswith("OK"), out
    wait_done(Client(d.sock), int(out.split()[1]), 60)
    assert abs(frames_in(d.file_out) - want_frames("5220", data)) < 100


def run_times(path):
    env = dict(os.environ, JOSHUA_LOG=str(path))
    p = subprocess.run([str(CLIENT), "times"], capture_output=True, text=True, timeout=5, env=env)
    return p.returncode, p.stdout


def test_times(tmp_path):
    d = start_daemon(tmp_path, log_times=1)
    rc, out = run(d, "say", "-e", "test", "ab")
    t = int(out.split()[1])
    wait_until(lambda: re.search(r"^T \d+ end %d$" % t, d.log_text(), re.M), TIMEOUT)
    rc, out = run_times(d.log)
    assert rc == 0 and re.fullmatch(r"ticket %d: req to play \d+ ms, play to end \d+ ms\n" % t, out), out


def test_times_intervals(tmp_path):
    log = tmp_path / "j.log"
    log.write_text("joshuad: audio open\nT 1000 req 4\nT 1001 synth 4\nT 1010 pcm 4\nT 1100 play 4\n"
                   "T 2350 end 4\nT 3000 req 5\nT 3001 synth 5\nT 3005 pcm 5\nT 3020 play 5\nT 3500 end 5\n")
    assert run_times(log) == (0, "ticket 5: req to play 20 ms, play to end 480 ms\n")


def test_times_stopped(tmp_path):
    log = tmp_path / "j.log"
    log.write_text("T 1000 req 9\nT 1001 synth 9\nT 1010 pcm 9\nT 1100 play 9\nT 1500 stop 9\n")
    assert run_times(log) == (0, "ticket 9: req to play 100 ms, stopped\n")


def test_times_not_played(tmp_path):
    log = tmp_path / "j.log"
    log.write_text("T 1000 req 2\nT 1001 synth 2\n")
    assert run_times(log) == (0, "ticket 2: req to play - ms, play to end - ms\n")


def test_times_none(tmp_path):
    log = tmp_path / "j.log"
    log.write_text("joshuad 0.6 listening on /run/joshua.sock\n")
    assert run_times(log) == (1, "no times in %s: set log_times = 1\n" % log)


def test_times_missing_file(tmp_path):
    log = tmp_path / "none.log"
    assert run_times(log) == (1, "cannot read %s\n" % log)
