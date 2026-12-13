# SPDX-License-Identifier: GPL-3.0-or-later
import os
import select
import signal
import socket
import subprocess
import termios
import threading
import time
from pathlib import Path

import pytest

from daemon import *  # noqa: F401,F403 - constants, helpers and the reap_daemons fixture
from daemon import _P, _base, _xor

CLIENT = ROOT / "build" / "pi-host" / "joshua"
NODAEMON = _P["JP_ST_NODAEMON"]
TEST_ENGINE = b"\x07"


class Link:
    """`joshua link` on a pty slave, then `cat` recording what the next program on the console reads."""

    def __init__(self, tmp_path, sock, daemon=None, args=""):
        self.daemon = daemon
        base = _base(tmp_path)
        self.rc_path = base / "link.rc"
        self.leak_path = base / "leak.bin"
        for f in (self.rc_path, self.leak_path):
            if f.exists():
                f.unlink()
        self.master, self.slave = os.openpty()
        self.start_termios = termios.tcgetattr(self.slave)
        cmd = '"%s" link %s; echo $? > "%s"; cat > "%s"' % (CLIENT, args, self.rc_path, self.leak_path)
        self.err = open(base / "link.err", "wb")
        self.proc = subprocess.Popen(
            ["sh", "-c", cmd], stdin=self.slave, stdout=self.slave, stderr=self.err,
            env=dict(os.environ, JOSHUA_SOCK=str(sock)), start_new_session=True,
        )
        self.buf = b""
        self.seq = 0

    def _recv(self, n, timeout):
        end = time.monotonic() + timeout
        while len(self.buf) < n:
            left = end - time.monotonic()
            if left <= 0 or not select.select([self.master], [], [], left)[0]:
                raise AssertionError("no reply within %.2f s" % timeout)
            self.buf += os.read(self.master, 4096)
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def read_reply(self, timeout=TIMEOUT):
        """One reply frame as (cmd, seq, status, payload). Checks framing and XOR."""
        hdr = self._recv(5, timeout)
        assert hdr[0] == SYNC_REP, "bad reply sync %#x" % hdr[0]
        rest = self._recv(hdr[4] + 1, timeout)
        assert _xor(hdr[1:] + rest[:-1]) == rest[-1], "bad reply xor"
        return hdr[1], hdr[2], hdr[3], rest[:-1]

    def send(self, data):
        while data:
            data = data[os.write(self.master, data):]

    def raw(self, data):
        self.send(data)
        return self.read_reply()

    def req(self, cmd, payload=b"", timeout=TIMEOUT):
        self.seq = (self.seq + 1) & 0xFF
        self.send(esc_frame(cmd, payload, self.seq))
        c, s, st, p = self.read_reply(timeout)
        assert (c, s) == (cmd, self.seq), "reply cmd/seq mismatch"
        return st, p

    def termios(self):
        return termios.tcgetattr(self.slave)

    def wait_exit(self, timeout=TIMEOUT):
        """Exit code of `joshua link`."""
        wait_until(lambda: self.rc_path.exists() and self.rc_path.read_text().endswith("\n"), timeout)
        return int(self.rc_path.read_text())

    def close_input(self):
        """After the link exits, end cat's input: EOF twice in cooked mode."""
        self.wait_exit()
        self.send(b"\x04\x04")
        self.proc.wait(TIMEOUT)

    def leak(self):
        """Bytes the program after the link read from the console."""
        return self.leak_path.read_bytes()

    def link_pid(self):
        for d in Path("/proc").iterdir():
            if not d.name.isdigit():
                continue
            try:
                stat = (d / "stat").read_text()
            except OSError:
                continue
            comm, rest = stat[:stat.rindex(")")], stat[stat.rindex(")") + 2:].split()
            if int(rest[1]) == self.proc.pid and "joshua" in comm:
                return int(d.name)
        raise AssertionError("joshua link process not found")

    def close(self):
        if self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.proc.wait()
        os.close(self.master)
        os.close(self.slave)
        self.err.close()


def _link(tmp_path, args="", **config):
    d = start_daemon(tmp_path, **config)
    return Link(tmp_path, d.sock, d, args)


@pytest.fixture
def mk_link(tmp_path):
    """mk_link(args, **config): a link started with arguments."""
    made = []

    def mk(args="", **config):
        made.append(_link(tmp_path, args, **config))
        return made[-1]

    yield mk
    for lk in made:
        lk.close()


@pytest.fixture
def link(tmp_path):
    lk = _link(tmp_path)
    yield lk
    lk.close()


@pytest.fixture
def slow_link(tmp_path):
    lk = _link(tmp_path, test_open_delay_ms=600)
    yield lk
    lk.close()


@pytest.fixture
def late_link(tmp_path):
    lk = _link(tmp_path, test_open_delay_ms=1200)
    yield lk
    lk.close()


@pytest.fixture
def pty_no_daemon(tmp_path):
    lk = Link(tmp_path, _base(tmp_path) / "none.sock")
    yield lk
    lk.close()


def hello_payload(lk):
    c = Client(lk.daemon.sock)
    st, p = c.req(HELLO, HELLO_REQ)
    c.close()
    assert st == OK
    return p


def test_hello_on_start(link):
    assert link.read_reply() == (HELLO, 0, OK, hello_payload(link))
    assert link.daemon.log_has("joshuad: client kind 1 protocol 2 version %s\n" % PKG_MAJOR_MINOR)


def test_relay_and_bye(link):
    link.read_reply()
    assert link.req(STATUS)[0] == OK
    assert link.req(BYE)[0] == OK
    assert link.wait_exit() == 0


def test_terminal_restored(link):
    before = link.start_termios
    link.read_reply()
    assert link.termios() != before
    link.req(BYE)
    link.wait_exit()
    assert link.termios() == before


def test_sigterm_restores_terminal(link):
    link.read_reply()
    assert link.termios() != link.start_termios
    os.kill(link.link_pid(), signal.SIGTERM)
    assert link.wait_exit() == 128 + signal.SIGTERM
    assert link.termios() == link.start_termios


def test_signal_mid_frame_swallows_rest(link):
    f = esc_frame(SPEAK, b"rm -rf /\n")
    link.read_reply()
    pid = link.link_pid()
    link.send(f[:6])
    os.kill(pid, signal.SIGTERM)
    time.sleep(0.05)
    link.send(f[6:])
    link.wait_exit()
    link.send(b"X")
    link.close_input()
    assert link.wait_exit() == 128 + signal.SIGTERM and link.leak() == b"X"


def test_bad_xor_stays(link):
    link.read_reply()
    assert link.raw(esc_bad_xor_frame())[2] == BADFRAME and link.req(STATUS)[0] == OK


def test_bad_sync_swallows_then_exits(link):
    link.read_reply()
    link.send(b"ls -la\n" * 5)
    link.wait_exit()
    link.send(b"X")
    link.close_input()
    assert link.wait_exit() == 2 and link.leak() == b"X"


def test_gap_in_frame_swallows_rest(link):
    f = esc_frame(SPEAK, b"rm -rf /\n")
    link.read_reply()
    link.send(f[:6])
    time.sleep(0.375)
    link.send(f[6:])
    link.wait_exit()
    link.send(b"X")
    link.close_input()
    assert link.wait_exit() == 2 and link.leak() == b"X"


def test_len_over_1024_is_violation(link):
    plain = frame(SPEAK, b"rm -rf /\n" * 114)
    assert len(plain) - 6 > 1024
    f = esc(plain)
    link.read_reply()
    link.send(f)
    link.wait_exit()
    link.send(b"X")
    link.close_input()
    assert link.wait_exit() == 2 and link.leak() == b"X"


def test_drain_is_bounded(link):
    link.read_reply()
    link.send(b"ls -la\n")
    t = time.monotonic()
    while not link.rc_path.exists() and time.monotonic() - t < 5:
        link.send(b"z")
        time.sleep(0.1)
    assert link.rc_path.exists() and time.monotonic() - t < 3.5
    link.send(b"X")
    link.close_input()
    # a "z" sent between the link's exit and the rc file reaches cat
    assert link.wait_exit() == 2 and link.leak().lstrip(b"z") == b"X"


def _mute_daemon(path):
    """Answer the first frame (HELLO) with OK and a 6-byte payload, then read and never answer."""
    path = str(path)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(1)
    srv.settimeout(10)

    def serve():
        conn = None
        try:
            conn, _ = srv.accept()
            conn.settimeout(10)
            h = conn.recv(5, socket.MSG_WAITALL)
            if len(h) < 5:
                return
            n = h[3] | h[4] << 8
            conn.recv(n + 1, socket.MSG_WAITALL)
            rb = bytes([h[1], h[2], OK, 6]) + b"\x00" * 6
            conn.sendall(bytes([SYNC_REP]) + rb + bytes([_xor(rb)]))
            while conn.recv(256):
                pass
        except OSError:
            pass
        finally:
            if conn is not None:
                conn.close()
            srv.close()
            try:
                os.unlink(path)
            except OSError:
                pass

    threading.Thread(target=serve, daemon=True).start()
    return path


def test_stalled_daemon_gives_nodaemon(tmp_path):
    path = _mute_daemon(_base(tmp_path) / "mute.sock")
    lk = Link(tmp_path, path)
    lk.read_reply()
    t = time.monotonic()
    assert lk.req(STATUS)[0] == NODAEMON
    assert 0.1 < time.monotonic() - t < 0.5
    assert lk.wait_exit() == 1
    lk.close()


def test_no_daemon_at_start(pty_no_daemon):
    assert pty_no_daemon.read_reply() == (HELLO, 0, NODAEMON, b"") and pty_no_daemon.wait_exit() == 1


def test_daemon_dies_mid_session(link):
    link.read_reply()
    link.daemon.kill9()
    assert link.req(STATUS)[0] == NODAEMON and link.wait_exit() == 1


def test_escaped_relay(link):
    link.read_reply()
    for seq in (0x0A, 0x0D, 0x3B, 0x7D):
        assert link.raw(esc_frame(STATUS, seq=seq))[:3] == (STATUS, seq, OK)


def test_plain_frame_is_violation(link):
    link.read_reply()
    link.send(frame(STATUS, seq=1))
    assert link.wait_exit() == 2


def test_two_frames_in_one_write(link):
    link.read_reply()
    link.send(esc_frame(STATUS, seq=0) + esc_frame(STATUS, seq=1))
    assert [link.read_reply()[:3] for _ in range(2)] == [(STATUS, 0, OK), (STATUS, 1, OK)]


def test_idle_exit(mk_link):
    lk = mk_link("1")
    lk.read_reply()
    assert lk.req(STATUS)[0] == OK
    t = time.monotonic()
    assert lk.wait_exit(3) == 0 and 0.8 < time.monotonic() - t < 2
    assert lk.termios() == lk.start_termios


def test_heartbeat_keeps_link(mk_link):
    lk = mk_link("1")
    lk.read_reply()
    for _ in range(5):
        assert lk.req(STATUS)[0] == OK
        time.sleep(0.5)
    assert lk.req(STATUS)[0] == OK


def test_frame_across_idle_limit(mk_link):
    lk = mk_link("1")
    lk.read_reply()
    assert lk.req(STATUS)[0] == OK
    time.sleep(0.9)
    for b in esc_frame(STATUS, seq=0x41):
        lk.send(bytes([b]))
        time.sleep(0.1)
    assert lk.read_reply()[:3] == (STATUS, 0x41, OK)


def test_idle_clock_starts_at_reply(mk_link):
    lk = mk_link("1", test_open_delay_ms=600)
    lk.read_reply()
    assert lk.req(SELECT, TEST_ENGINE)[0] == OK
    assert lk.req(SPEAK, b"hi", timeout=1.0)[0] == OK
    time.sleep(0.6)
    assert lk.req(STATUS)[0] == OK


def test_idle_clock_starts_when_speech_ends(mk_link):
    lk = mk_link("1", pace=1)                  # the test engine plays 0.1 s per byte in real time
    lk.read_reply()
    assert lk.req(SELECT, TEST_ENGINE)[0] == OK
    assert lk.req(SPEAK, b"x" * 20, timeout=1.0)[0] == OK
    t = time.monotonic()
    assert lk.wait_exit(8) == 0 and 2.8 < time.monotonic() - t < 4.0
    assert lk.termios() == lk.start_termios


@pytest.mark.parametrize("args", ["x", "256", "-1", "1 2", "1x"])
def test_bad_idle_argument(mk_link, args):
    lk = mk_link(args)
    assert lk.wait_exit() == 2
    time.sleep(0.1)
    got = os.read(lk.master, 64) if select.select([lk.master], [], [], 0)[0] else b""
    assert bytes([SYNC_REP]) not in got


def test_link_0_has_no_idle(mk_link):
    link = mk_link("0")
    link.read_reply()
    assert link.req(STATUS)[0] == OK
    time.sleep(5.5)
    assert link.req(STATUS)[0] == OK


def test_no_first_frame_gives_up(link):
    link.read_reply()
    t = time.monotonic()
    assert link.wait_exit(8) == 2 and 4.5 < time.monotonic() - t < 7
    assert link.termios() == link.start_termios


def test_slow_open_is_relayed(slow_link):
    slow_link.read_reply()
    assert slow_link.req(SELECT, TEST_ENGINE)[0] == OK
    assert slow_link.req(SPEAK, b"hi", timeout=1.0)[0] == OK and slow_link.req(STATUS)[0] == OK


def test_late_open_is_not_nodaemon(late_link):
    late_link.read_reply()
    assert late_link.req(SELECT, TEST_ENGINE)[0] == OK
    assert late_link.req(SPEAK, b"hi", timeout=1.0)[0] == AUDIOLATE and late_link.req(STATUS)[0] == OK
