#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Stands in for QEMU under jNext --nextpi: the Pi on UART 1 is joshuad on this PC.

  pcpi.py [--box CMD] QEMU-ARGS...

jNext starts this with QEMU's arguments; only the -chardev socket port and the -audiodev
wav path are used. It listens on the port (jNext connects), starts the box (by default
scripts/pcpi_box.py in the joshua-dev container) and carries bytes: from jNext to the
box's stdin as they are; from the box's stdout, chunks of kind S (console) to jNext and
kind A (sound) to the path, after a WAV header. Ends when its stdin or the socket closes.
--box CMD runs CMD in place of the container (the tests use it inside the container).
"""
import os
import re
import shlex
import socket
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOX = ["docker", "run", "--rm", "-i", "--pull", "never", "-v", ROOT.as_posix() + ":/src", "-w", "/src", "joshua-dev",
       "sh", "-c", "make -C pi host >&2 && python3 scripts/pcpi_box.py"]
WAV_HEADER = (b"RIFF\0\0\0\0WAVEfmt \x10\0\0\0\x01\0\x02\0\x44\xac\0\0\x10\xb1\x02\0\x04\0\x10\0"
              b"data\0\0\0\0")


def parse(args):
    """(port, sound path or None) from QEMU's arguments as jNext gives them."""
    port = sound = None
    for opt, val in zip(args, args[1:]):
        if opt == "-chardev" and val.startswith("socket,"):
            m = re.search(r"(?:^|,)port=(\d+)", val)
            port = int(m.group(1)) if m else None
        if opt == "-audiodev" and val.startswith("wav,"):
            m = re.search(r"(?:^|,)path=([^,]+)", val)
            sound = m.group(1) if m else None
    if port is None:
        raise SystemExit("pcpi: no -chardev socket in jNext's arguments "
                         "(the Linux and macOS FIFO form is not handled)")
    return port, sound


def say(msg):
    print("pcpi: " + msg, file=sys.stderr, flush=True)


class Bridge:
    def __init__(self, port, sound, box):
        self.lock = threading.Lock()
        self.conn = None
        self.done = threading.Event()
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", port))
        self.srv.listen(1)
        self.sound = None
        if sound:
            try:
                self.sound = open(sound, "wb")
                self.sound.write(WAV_HEADER)
                self.sound.flush()
            except OSError as e:
                say("no sound: cannot open %s: %s" % (sound, e))
                self.sound = None
        try:
            # buffered stdout: read(n) waits for all n bytes, however the pipe splits them
            self.box = subprocess.Popen(box, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=-1)
        except OSError as e:
            raise SystemExit("pcpi: cannot start %s: %s" % (box[0], e))

    def to_box(self, data):
        try:
            self.box.stdin.write(data)
            self.box.stdin.flush()
            return True
        except (OSError, ValueError):     # ValueError: closed by run() at the end
            return False

    def accept(self):
        """The one connection jNext makes: its bytes go to the box until it closes."""
        try:
            c, _ = self.srv.accept()
            c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            with self.lock:
                self.conn = c
            while True:
                try:
                    d = c.recv(4096)
                except OSError:
                    d = b""
                if not d or not self.to_box(d):
                    break
            with self.lock:
                self.conn = None
            c.close()
        except OSError:
            pass
        finally:
            self.done.set()

    def play(self, data):
        try:
            self.sound.write(data)
            self.sound.flush()
        except OSError as e:
            say("sound stopped: %s" % e)
            self.sound = None

    def from_box(self):
        out = self.box.stdout
        try:
            while True:
                head = out.read(3)
                if len(head) < 3:
                    break
                n = int.from_bytes(head[1:], "big")
                data = out.read(n)
                if len(data) < n:
                    break
                if head[:1] == b"S":
                    with self.lock:
                        c = self.conn
                    if c:
                        try:
                            c.sendall(data)
                        except OSError:
                            pass
                elif head[:1] == b"A" and self.sound:
                    self.play(data)
            if not self.done.is_set():
                say("the box stopped (is Docker running, and the joshua-dev image built? "
                    "See docs/emulator.md)")
        finally:
            self.done.set()

    def from_jnext(self):
        try:
            while sys.stdin.buffer.read1(4096):   # -monitor stdio: jNext writes "quit", closes it on exit
                pass
        finally:
            self.done.set()

    def run(self):
        for fn in (self.accept, self.from_box, self.from_jnext):
            threading.Thread(target=fn, daemon=True).start()
        self.done.wait()
        try:
            self.box.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            self.box.wait(5)
        except subprocess.TimeoutExpired:
            self.box.kill()
        self.srv.close()
        return 0


def main(argv):
    box = BOX
    if argv[:1] == ["--box"]:
        box, argv = shlex.split(argv[1], posix=os.name != "nt"), argv[2:]
    port, sound = parse(argv)
    return Bridge(port, sound, box).run()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
