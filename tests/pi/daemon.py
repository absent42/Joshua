# SPDX-License-Identifier: GPL-3.0-or-later
"""Helpers for tests that run joshuad: daemon lifecycle, socket client, frames."""
import hashlib
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / "build" / "pi-host" / "joshuad"

_DEFINE = re.compile(r"^#define\s+(\w+)\s+(0x[0-9A-Fa-f]+|\d+)\s*$", re.M)


def _defines(path):
    return {k: int(v, 0) for k, v in _DEFINE.findall(path.read_text())}


# The package version the host build carries: VERSION in pi/Makefile.
PKG_VERSION = re.search(r"^VERSION \?= (\S+)$", (ROOT / "pi" / "Makefile").read_text(), re.M).group(1)
# What HELLO carries: major.minor.
PKG_MAJOR_MINOR = ".".join(PKG_VERSION.split(".")[:2])

_P = _defines(ROOT / "protocol" / "joshua_proto.h")
_T = _defines(ROOT / "pi" / "src" / "test_cmd.h")

SYNC_REQ = _P["JP_SYNC_REQ"]
SYNC_REP = _P["JP_SYNC_REP"]
QUEUE_SLOTS = _P["JP_QUEUE_SLOTS"]

HELLO = _P["JP_CMD_HELLO"]
HELLO_REQ = bytes([2, 0, 0, 6])  # protocol 2, kind 0 (the library), version 0.6
SELECT = _P["JP_CMD_SELECT"]
PARAM = _P["JP_CMD_PARAM"]
SPEAK = _P["JP_CMD_SPEAK"]
PHONEME = _P["JP_CMD_PHONEME"]
STOP = _P["JP_CMD_STOP"]
STATUS = _P["JP_CMD_STATUS"]
BYE = _P["JP_CMD_BYE"]
VOICE = _P["JP_CMD_VOICE"]
ROMS = _P["JP_CMD_ROMS"]
APPEND = _P["JP_CMD_APPEND"]
LIST = _P.get("JP_CMD_LIST", 0x0C)
DEFAULTS = _P.get("JP_CMD_DEFAULTS", 0x0D)
MARK = _P.get("JP_CMD_MARK", 0x0E)
PIECE = _P["JP_CMD_PIECE"]
LIST_WORDS = _P["JP_LIST_WORDS"]
IDLE_MARK = b"\xff\x00\x00\x00\x00"  # MARK reply with no job being heard
DUMP = _T["JT_CMD_DUMP"]

OK = _P["JP_ST_OK"]
AUDIOLATE = _P["JP_ST_AUDIOLATE"]
AUDIOERR = _P["JP_ST_AUDIOERR"]
NOROM = _P["JP_ST_NOROM"]
AUDIOBUSY = _P["JP_ST_AUDIOBUSY"]
NOENGINE = _P["JP_ST_NOENGINE"]
BADFRAME = _P["JP_ST_BADFRAME"]
FULL = _P["JP_ST_FULL"]
INVALID = _P["JP_ST_INVALID"]

PARAM_SPEED = _P["JP_PARAM_SPEED"]
PARAM_VOLUME = _P["JP_PARAM_VOLUME"]

# espeak-ng-data built by pi/scripts/fetch-espeak.sh
ESPEAK_DATA = ROOT / "pi" / "third_party" / "espeak-ng-build" / "espeak-ng-data"

# SVOX Pico language files unpacked by pi/scripts/fetch-pico.sh
PICO_DATA = ROOT / "pi" / "third_party" / "svox-pico-422a3bb" / "oldbinfiles"
PICO_SG = {"en-US": "lh0", "en-GB": "kh0", "de-DE": "gl0", "es-ES": "zl0", "fr-FR": "nk0", "it-IT": "cm0"}


def pico_files(dst, *langs):
    """Copy both files of each Pico language into dst."""
    for l in langs:
        for n in ("%s_ta.bin" % l, "%s_%s_sg.bin" % (l, PICO_SG[l])):
            shutil.copyfile(PICO_DATA / n, Path(dst) / n)


def env_dir(name):
    """The folder the variable names, or None when it is unset or not a folder here."""
    v = os.environ.get(name)
    return v if v and os.path.isdir(v) else None


# Directory holding the real speech ROM files, when the run has them.
ROM_DIR = env_dir("ROM_DIR")
needs_roms = pytest.mark.skipif(not ROM_DIR, reason="ROM_DIR not set or not a folder")


def real_roms(dst, *names):
    """Copy the named files from ROM_DIR into dst."""
    for n in names:
        shutil.copyfile(Path(ROM_DIR) / n, Path(dst) / n)


TIMEOUT = 2.0
START_TIMEOUT = 10.0    # the start reads the eSpeak NG data, which can be slow under load


def _xor(b):
    x = 0
    for v in b:
        x ^= v
    return x


def frame(cmd, payload=b"", seq=0):
    """Request frame bytes."""
    n = len(payload)
    body = bytes([cmd, seq & 0xFF, n & 0xFF, n >> 8]) + payload
    return bytes([SYNC_REQ]) + body + bytes([_xor(body)])


def bad_xor_frame(cmd=HELLO, seq=0):
    f = bytearray(frame(cmd, seq=seq))
    f[-1] ^= 0xFF
    return bytes(f)


ESC_SET = frozenset(range(0x20)) | {0x7F, 0x22, 0x24, 0x26, 0x27, 0x28, 0x29, 0x3B, 0x3C, 0x3E, 0x5C, 0x60, 0x7C, 0x7D}


def esc(f):
    """A request frame as it goes on the UART: bytes after SYNC escaped."""
    out = bytearray(f[:1])
    for b in f[1:]:
        out += bytes([0x7D, b ^ 0x80]) if b in ESC_SET else bytes([b])
    return bytes(out)


def esc_frame(cmd, payload=b"", seq=0):
    return esc(frame(cmd, payload, seq))


def esc_bad_xor_frame(cmd=HELLO, seq=0):
    return esc(bad_xor_frame(cmd, seq))


def wait_until(fn, timeout, interval=0.005):
    end = time.monotonic() + timeout
    while True:
        if fn():
            return
        if time.monotonic() > end:
            raise AssertionError("condition not met within %.2f s" % timeout)
        time.sleep(interval)


class Client:
    def __init__(self, path, timeout=TIMEOUT):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(timeout)
        self.sock.connect(str(path))
        self.seq = 0
        self._last = None

    def _recv_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("daemon closed the connection")
            buf += chunk
        return buf

    def read_reply(self):
        """Read one reply frame; returns (status, payload). Checks framing and XOR."""
        hdr = self._recv_exact(5)
        assert hdr[0] == SYNC_REP, "bad reply sync %#x" % hdr[0]
        rest = self._recv_exact(hdr[4] + 1)
        payload, x = rest[:-1], rest[-1]
        assert _xor(hdr[1:] + payload) == x, "bad reply xor"
        self._last = (hdr[1], hdr[2])
        return hdr[3], payload

    def send(self, data):
        self.sock.sendall(data)

    def send_bytewise(self, data, gap):
        for b in data:
            self.sock.sendall(bytes([b]))
            time.sleep(gap)

    def raw(self, data):
        self.send(data)
        return self.read_reply()

    def req(self, cmd, payload=b""):
        self.seq = (self.seq + 1) & 0xFF
        self.send(frame(cmd, payload, self.seq))
        st, p = self.read_reply()
        assert self._last == (cmd, self.seq), "reply cmd/seq mismatch"
        return st, p

    def is_closed_within(self, t):
        self.sock.settimeout(t)
        try:
            return self.sock.recv(1) == b""
        except ConnectionResetError:
            return True
        except socket.timeout:
            return False

    def close(self):
        self.sock.close()


_live = []


def _base(tmp_path):
    """Directory for the socket and files: on the container's /tmp, same for the same tmp_path."""
    p = Path(tmp_path).resolve()
    if str(p).startswith("/tmp/") and len(str(p)) < 80:
        return p
    h = hashlib.sha1(str(p).encode()).hexdigest()[:12]
    b = Path("/tmp") / ("joshua-" + h)
    b.mkdir(exist_ok=True)
    return b


def _write_config(base, config):
    cfg = {"file_out": str(base / "out.raw")}
    cfg.update(config)
    path = base / "joshua.conf"
    path.write_text("".join("%s = %s\n" % (k, v) for k, v in cfg.items()))
    return path, cfg


class Daemon:
    def __init__(self, base, config):
        self.base = base
        self.sock = str(base / "joshua.sock")
        self.conf, cfg = _write_config(base, config)
        self.file_out = cfg["file_out"]
        self.log = base / "joshuad.log"
        with open(self.log, "ab") as log:
            self.proc = subprocess.Popen(
                [str(BIN), "-f", "-s", self.sock, "-c", str(self.conf)],
                stdout=log, stderr=subprocess.STDOUT,
            )
        _live.append(self)
        end = time.monotonic() + START_TIMEOUT
        while True:
            if self.proc.poll() is not None:
                raise RuntimeError("joshuad exited %d:\n%s" % (self.proc.returncode, self.log_text()))
            try:
                Client(self.sock).close()
                return
            except OSError:
                if time.monotonic() > end:
                    raise RuntimeError("joshuad did not listen:\n" + self.log_text())
                time.sleep(0.01)

    def log_text(self):
        return self.log.read_text(errors="replace") if self.log.exists() else ""

    def log_has(self, text):
        return text in self.log_text()

    def reload(self, **config):
        """Rewrite the config file, send SIGHUP and wait for the daemon to reread it."""
        n = self.log_text().count("config reloaded")
        self.conf, cfg = _write_config(self.base, config)
        self.file_out = cfg["file_out"]
        self.proc.send_signal(signal.SIGHUP)
        wait_until(lambda: self.log_text().count("config reloaded") > n, TIMEOUT)

    def session_dump(self, c):
        st, p = c.req(DUMP)
        assert st == OK
        return {"engine": p[0], "param": list(p[1:7]), "voice": p[7:].decode()}

    def stop(self):
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(TIMEOUT)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        return self.proc.returncode

    def kill9(self):
        self.proc.kill()
        self.proc.wait()


def start_daemon(tmp_path, **config):
    return Daemon(_base(tmp_path), config)


def second_daemon_exit_code(tmp_path):
    """Start another joshuad on the same socket path; return its exit code."""
    base = _base(tmp_path)
    p = subprocess.run(
        [str(BIN), "-f", "-s", str(base / "joshua.sock"), "-c", str(base / "joshua.conf")],
        capture_output=True, timeout=TIMEOUT,
    )
    return p.returncode


def list_all(c, kind):
    """Every name of a LIST kind, paging from index 0. Returns (names, reply payloads)."""
    names, pages = [], []
    while True:
        st, p = c.req(LIST, bytes([kind, len(names) & 0xFF, len(names) >> 8]))
        assert st == OK, "LIST status %#x" % st
        pages.append(p)
        got = [n.decode() for n in p[1:].split(b"\x00")[:-1]] if len(p) > 1 else []
        assert p[1:] == b"".join(n.encode() + b"\x00" for n in got)
        names += got
        if not p[0] or not got:
            return names, pages


def sel7(d):
    c = Client(d.sock)
    assert c.req(SELECT, b"\x07")[0] == OK
    return c


def frames_in(path):
    """Stereo S16LE frames in the file backend's output."""
    return Path(path).stat().st_size // 4


def samples(path):
    """Every S16LE sample in the output, channels interleaved."""
    return [s for (s,) in struct.iter_unpack("<h", Path(path).read_bytes())]


def peak(path):
    return max((abs(s) for s in samples(path)), default=0)


def ticket_done(done, ticket):
    return ((done - ticket) & 0xFF) < 0x80


def wait_done(c, ticket, timeout=TIMEOUT):
    """Poll STATUS until the done counter reaches ticket."""
    wait_until(lambda: ticket_done(c.req(STATUS)[1][4], ticket), timeout)


@pytest.fixture
def d(tmp_path):
    return start_daemon(tmp_path)


@pytest.fixture(autouse=True)
def reap_daemons():
    yield
    while _live:
        _live.pop().stop()
