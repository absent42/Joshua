#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The Pi side of pcpi.py, run in the joshua-dev container after make -C pi host.

joshuad runs with its sound paced to playback and written to a FIFO; a shell (sh -i)
runs on a pseudo-terminal with joshua on its PATH, as on the Pi's serial console.
stdin goes to the terminal as it is. stdout carries chunks: a kind byte, S for the
terminal's output or A for sound (S16LE stereo, 44100 Hz), the length (2 bytes, big
endian), the data. The daemon's log goes to stderr. Ends when stdin closes.
"""
import os
import pty
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "build" / "pi-host"
ESPEAK_DATA = ROOT / "pi" / "third_party" / "espeak-ng-build" / "espeak-ng-data"
PICO_DATA = ROOT / "pi" / "third_party" / "svox-pico-422a3bb" / "oldbinfiles"
ROMS = ROOT / "roms"


def emit(kind, data):
    out = sys.stdout.buffer
    while data:
        part, data = data[:65535], data[65535:]
        out.write(kind + len(part).to_bytes(2, "big") + part)
    out.flush()


def pass_log(stream, path):
    """The daemon's log to stderr and to path (for joshua times), less the host
    build's JOSHUA_TEST lines."""
    with open(path, "ab", buffering=0) as log:
        for line in stream:
            if not line.startswith(b"JOSHUA_TEST"):
                log.write(line)
                sys.stderr.buffer.write(line)
                sys.stderr.flush()


def start_daemon(d):
    conf = d / "joshua.conf"
    lines = ["file_out = %s" % (d / "pcm"), "pace = 1", "log_times = 1", "espeak_data = %s" % ESPEAK_DATA,
             "pico_data = %s" % PICO_DATA]
    if ROMS.is_dir():
        lines.append("rom_dir = %s" % ROMS)
    conf.write_text("\n".join(lines) + "\n")
    sock = d / "joshua.sock"
    proc = subprocess.Popen([str(BIN / "joshuad"), "-f", "-s", str(sock), "-c", str(conf)],
                            stdin=subprocess.DEVNULL, stdout=sys.stderr, stderr=subprocess.PIPE)
    threading.Thread(target=pass_log, args=(proc.stderr, d / "joshuad.log"), daemon=True).start()
    deadline = time.monotonic() + 5
    while not sock.exists():
        if proc.poll() is not None or time.monotonic() > deadline:
            raise SystemExit("pcpi_box: joshuad did not start")
        time.sleep(0.02)
    return proc, sock


def start_shell(d):
    pid, master = pty.fork()
    if pid == 0:
        try:
            env = {"PATH": "%s:/usr/bin:/bin:/usr/sbin:/sbin" % BIN, "HOME": "/root", "TERM": "dumb",
                   "PS1": "pcpi:~# ", "JOSHUA_SOCK": str(d / "joshua.sock"),
                   "JOSHUA_CONF": str(d / "joshua.conf"), "JOSHUA_LOG": str(d / "joshuad.log")}
            os.chdir("/root" if os.path.isdir("/root") else "/")
            signal.signal(signal.SIGPIPE, signal.SIG_DFL)   # Python ignores it; the shell should not
            os.execve("/bin/sh", ["sh", "-i"], env)
        finally:
            os._exit(127)
    return pid, master


def main():
    d = Path(tempfile.mkdtemp(prefix="pcpi-"))
    os.mkfifo(d / "pcm")
    pcm = os.open(d / "pcm", os.O_RDWR | os.O_NONBLOCK)   # read-write: never EOF, the daemon never blocks
    daemon, _ = start_daemon(d)
    pid, master = start_shell(d)
    stdin = sys.stdin.buffer.fileno()
    try:
        while True:
            ready, _, _ = select.select([stdin, master, pcm], [], [])
            if stdin in ready:
                data = os.read(stdin, 4096)
                if not data:
                    break
                os.write(master, data)
            if master in ready:
                try:
                    data = os.read(master, 4096)
                except OSError:
                    data = b""
                if data:
                    emit(b"S", data)
                else:                       # the shell ended: start another, as getty would
                    os.close(master)
                    os.waitpid(pid, 0)
                    pid, master = start_shell(d)
            if pcm in ready:
                try:
                    data = os.read(pcm, 16384)
                except BlockingIOError:
                    data = b""
                if data:
                    emit(b"A", data)
    finally:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
        daemon.terminate()
        try:
            daemon.wait(3)
        except subprocess.TimeoutExpired:
            daemon.kill()
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    main()
