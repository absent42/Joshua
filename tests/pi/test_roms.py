# SPDX-License-Identifier: GPL-3.0-or-later
from daemon import *  # noqa: F401,F403 - constants, helpers and the d / reap_daemons fixtures

TEST_IMG = bytes((i * 7 + 3) & 0xFF for i in range(64))
REV = bytes(int("{:08b}".format(b)[::-1], 2) for b in TEST_IMG)


def rom_daemon(tmp_path, *files):
    """Daemon whose rom_dir holds the (name, bytes) files."""
    rd = tmp_path / "roms"
    rd.mkdir()
    for name, data in files:
        (rd / name).write_bytes(data)
    return start_daemon(tmp_path, rom_dir=rd), rd


def test_hello_byte5_empty(tmp_path):
    d, _ = rom_daemon(tmp_path)
    st, p = Client(d.sock).req(HELLO, HELLO_REQ)
    assert st == OK and len(p) == 6 and p[5] == 0


def test_roms_empty(tmp_path):
    d, _ = rom_daemon(tmp_path)
    assert Client(d.sock).req(ROMS) == (OK, b"\x00")


def test_roms_payload_invalid(tmp_path):
    d, _ = rom_daemon(tmp_path)
    assert Client(d.sock).req(ROMS, b"\x00")[0] == INVALID


def test_recognised_by_content(tmp_path):
    d, _ = rom_daemon(tmp_path, ("whatever.dat", TEST_IMG))
    c = Client(d.sock)
    assert c.req(ROMS) == (OK, b"\x80")
    assert c.req(HELLO, HELLO_REQ)[1][5] == 0x80


def test_wrong_size_and_wrong_crc_ignored(tmp_path):
    d, _ = rom_daemon(tmp_path, ("a.bin", TEST_IMG[:63]), ("b.bin", bytes(64)))
    assert Client(d.sock).req(ROMS) == (OK, b"\x00")


def test_reversed_form_recognised(tmp_path):
    d, _ = rom_daemon(tmp_path, ("rev.bin", REV))
    assert Client(d.sock).req(ROMS) == (OK, b"\x80")


def test_rescan_adds_and_drops(tmp_path):
    d, rd = rom_daemon(tmp_path)
    c = Client(d.sock)
    assert c.req(ROMS) == (OK, b"\x00")
    (rd / "x.bin").write_bytes(TEST_IMG)
    assert c.req(ROMS) == (OK, b"\x80")
    (rd / "x.bin").unlink()
    assert c.req(ROMS) == (OK, b"\x00")


def test_sighup_rescans(tmp_path):
    d, rd = rom_daemon(tmp_path)
    c = Client(d.sock)
    assert c.req(HELLO, HELLO_REQ)[1][5] == 0
    (rd / "x.bin").write_bytes(TEST_IMG)
    d.reload(rom_dir=rd)
    assert c.req(HELLO, HELLO_REQ)[1][5] == 0x80


def test_scan_at_start(tmp_path):
    d, _ = rom_daemon(tmp_path, ("x.bin", TEST_IMG))
    assert Client(d.sock).req(HELLO, HELLO_REQ)[1][5] == 0x80


def test_missing_dir_is_empty(tmp_path):
    d = start_daemon(tmp_path, rom_dir=tmp_path / "nope")
    assert Client(d.sock).req(ROMS) == (OK, b"\x00")


@needs_roms
def test_real_roms_bitmap(tmp_path):
    d, rd = rom_daemon(tmp_path)
    real_roms(rd, "cts256a.bin", "al2.bin", "sp0256-012.bin", "currah.rom")
    c = Client(d.sock)
    assert c.req(ROMS) == (OK, b"\x1b")
    (rd / "al2.bin").unlink()
    real_roms(rd, "sp0256a-al2.bin")
    assert c.req(ROMS) == (OK, b"\x1b")
