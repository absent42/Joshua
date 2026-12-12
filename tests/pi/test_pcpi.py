# SPDX-License-Identifier: GPL-3.0-or-later
"""scripts/pcpi.py and pcpi_box.py, with a socket in place of jNext. Run in the dev container."""
import socket
import struct
import subprocess
import sys
import time

import pytest

from daemon import *  # noqa: F401,F403 - constants, helpers and the reap_daemons fixture
from daemon import ROOT

sys.path.insert(0, str(ROOT / "scripts"))
import pcpi  # noqa: E402

JNEXT_ARGS = (
    r"-M raspi0 -kernel c:/np\boot\kernel.img -dtb c:/np\boot\bcm2708-rpi-zero.dtb "
    r"-drive file=c:/np\overlay.qcow2,if=sd,format=qcow2 -append "
    r"-audiodev wav,id=snd0,path=\\.\pipe\jnext-pi-29300-0.audio,out.frequency=44100,out.channels=2,"
    r"out.format=s16 -device usb-audio,audiodev=snd0,buffer=16384,port=1 "
    r"-chardev socket,id=pi,host=127.0.0.1,port=58519,server=on,wait=off,nodelay=on "
    r"-serial chardev:pi -monitor stdio -display none"
).split()
HELLO_START = bytes([SYNC_REP, 0, 0, 0, 6])


def test_args_parsed():
    assert pcpi.parse(JNEXT_ARGS) == (58519, r"\\.\pipe\jnext-pi-29300-0.audio")


def test_args_without_socket_stop():
    args = [a for a in JNEXT_ARGS if not a.startswith("socket,")]
    with pytest.raises(SystemExit, match="-chardev socket"):
        pcpi.parse(args)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Jnext:
    """The jNext end: the program's stdin, its socket and its sound file."""

    def __init__(self, tmp_path, box="python3 scripts/pcpi_box.py", sound=None):
        self.port = free_port()
        self.sound = sound or tmp_path / "sound.wav"
        args = ["-audiodev", "wav,id=snd0,path=%s,out.frequency=44100,out.channels=2,out.format=s16" % self.sound,
                "-chardev", "socket,id=pi,host=127.0.0.1,port=%d,server=on,wait=off,nodelay=on" % self.port,
                "-serial", "chardev:pi", "-monitor", "stdio"]
        self.err = tmp_path / "err.log"
        with self.err.open("wb") as err:
            self.proc = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "pcpi.py"), "--box",
                                          box, *args], cwd=ROOT,
                                         stdin=subprocess.PIPE, stderr=err)
        deadline = time.monotonic() + 10
        while True:
            try:
                self.sock = socket.create_connection(("127.0.0.1", self.port), timeout=0.2)
                break
            except OSError:
                if time.monotonic() > deadline or self.proc.poll() is not None:
                    raise RuntimeError("pcpi.py did not listen")
                time.sleep(0.05)
        self.sock.settimeout(0.05)
        self.got = b""

    def send(self, data):
        self.sock.sendall(data)

    def until(self, want, timeout):
        """Read until want is in what has arrived; True if it came in time."""
        deadline = time.monotonic() + timeout
        while want not in self.got:
            if time.monotonic() > deadline:
                return False
            try:
                d = self.sock.recv(4096)
            except socket.timeout:
                continue
            if not d:
                return False
            self.got += d
        return True

    def open_link(self):
        assert self.until(b"#", 10), "no prompt: %r" % self.got
        self.send(b"\x15")
        time.sleep(0.4)
        self.send(b"\x15")
        time.sleep(0.01)
        self.got = b""
        self.send(b"joshua link 10\n")
        assert self.until(HELLO_START, 2), self.got
        self.got = self.got[self.got.index(HELLO_START) + 12:]

    def reply(self, seq, timeout=2):
        """The next reply with this SEQ: (status, payload)."""
        deadline = time.monotonic() + timeout
        while True:
            i = self.got.find(bytes([SYNC_REP]))
            if i >= 0 and len(self.got) >= i + 5 and len(self.got) >= i + 6 + self.got[i + 4]:
                n = self.got[i + 4]
                r, self.got = self.got[i:i + 6 + n], self.got[i + 6 + n:]
                if r[2] == seq:
                    return r[3], r[5:5 + n]
                continue
            if time.monotonic() > deadline:
                raise AssertionError("no reply with SEQ %d: %r" % (seq, self.got))
            try:
                d = self.sock.recv(4096)
            except socket.timeout:
                continue
            self.got += d

    def close(self):
        if self.proc.poll() is None:
            self.proc.stdin.close()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.sock.close()


@pytest.fixture
def jn(tmp_path):
    j = Jnext(tmp_path)
    yield j
    j.close()


def test_console_runs_shell(jn):
    jn.send(b"echo pc$((6*7))\n")
    assert jn.until(b"pc42", 10), jn.got


def test_link_line_reaches_daemon(jn):
    jn.open_link()
    jn.send(esc_frame(HELLO, HELLO_REQ, seq=1))
    status, payload = jn.reply(1)
    assert status == OK and len(payload) == 6


def test_sound_reaches_pipe(jn):
    jn.open_link()
    jn.send(esc_frame(SPEAK, b"hello", seq=1))
    assert jn.reply(1)[0] == OK
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        data = jn.sound.read_bytes() if jn.sound.exists() else b""
        if len(data) > 44 and any(data[44:]):
            break
        time.sleep(0.1)
    # QEMU's header on a pipe: RIFF and data sizes 0, which the wave module refuses
    assert data[:4] == b"RIFF" and data[8:16] == b"WAVEfmt " and data[36:40] == b"data"
    fmt, channels, rate, _, _, bits = struct.unpack("<HHIIHH", data[20:36])
    assert (fmt, channels, rate, bits) == (1, 2, 44100, 16)
    assert any(data[44:])


def test_log_has_no_test_build_lines(jn):
    jn.open_link()
    jn.send(esc_frame(SPEAK, b"hi", seq=1))
    assert jn.reply(1)[0] == OK
    time.sleep(1)
    log = jn.err.read_text(errors="replace")
    assert "joshuad" in log and "JOSHUA_TEST" not in log


def test_stdin_close_ends_it(jn):
    assert jn.until(b"#", 10)
    jn.proc.stdin.close()
    jn.proc.wait(8)
    for pattern in ("pcpi_box.py", "joshuad -f -s /tmp/pcpi-", "sh -i"):
        out = subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True).stdout
        assert not out.strip(), pattern


def test_split_chunks_are_joined(tmp_path):
    box = tmp_path / "box.py"
    box.write_text("import sys, time\nout = sys.stdout.buffer\n"
                   "out.write(b'S\\x00\\x05he'); out.flush(); time.sleep(0.3)\n"
                   "out.write(b'llo'); out.flush()\nsys.stdin.buffer.read()\n")
    j = Jnext(tmp_path, box="python3 %s" % box)
    try:
        assert j.until(b"hello", 3), j.got
        assert j.proc.poll() is None
    finally:
        j.close()


def test_sound_path_that_cannot_open(tmp_path):
    j = Jnext(tmp_path, sound=tmp_path / "missing" / "sound.wav")
    try:
        j.send(b"echo pc$((6*7))\n")
        assert j.until(b"pc42", 10), j.got
        assert "no sound" in j.err.read_text(errors="replace")
    finally:
        j.close()


def test_shell_finds_the_log_and_settings(jn):
    assert jn.until(b"#", 10)
    jn.send(b"joshua say hi; sleep 1; joshua times; grep -c pace $JOSHUA_CONF\n")
    assert jn.until(b"ticket", 10), jn.got
    assert jn.until(b"\n1\r", 5), jn.got


def test_shell_has_default_sigpipe(jn):
    assert jn.until(b"#", 10)
    jn.send(b"grep SigIgn /proc/self/status\n")
    assert jn.until(b"SigIgn:\t", 5) and jn.until(b"\r\n", 2)
    mask = int(jn.got.split(b"SigIgn:\t")[1][:16], 16)
    assert not mask & (1 << 12), hex(mask)


def test_output_flows_while_input_waits(jn):
    assert jn.until(b"#", 10)
    jn.send(b"sleep 2; seq 1 50000 | sed 's/^/n/'\n")
    time.sleep(0.2)
    jn.send(b"x" * 20000)
    assert jn.until(b"n50000", 20), jn.got[-200:]
