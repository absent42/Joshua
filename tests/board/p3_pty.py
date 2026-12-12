#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Plays the bytes .p3 3.06 sends, on a pseudo-terminal with a login shell, on the Pi.

  python3 p3_pty.py PLAN.json     prints one JSON list of results

Copied to the Pi and run there by p3_replay.py. PLAN.json is a list of steps, all played
in one shell session so a job started in the background lives on as it does on the
console:
  ["q"]                      .p3 -q; result true when PIBAUD came back
  ["a", CMD]                 .p3 -a: result is the reply as .p3 stores it
  ["e", CMD]                 .p3 -e: result is the reply
  ["send", FILE, NAME]       .p3 /NAME: FILE goes to /ram/NAME; no wait at the end
  ["pause", SECS]
  ["poll", CMD, TIMES, SECS] every SECS run CMD as -a until the reply ends END, CR, ".";
                             result is the last reply
Byte forms, from the p3 3.06 code: -a and -e send CR, 0x03, 0x03, "stty -echo" LF,
"nextpi-exec " CMD LF and read a reply framed FF FF ... FE, then send "stty echo" LF.
A file send is 'nextpi-file_stream > "/ram/NAME"' CR, 20 ms, "begin-base64 644 data.uue"
LF, each 16K chunk in base64 lines of 128 characters ended by LF, LF "====" LF, CR CR.
Bytes are paced as at 115200 baud.
"""
import base64
import json
import os
import pty
import select
import sys
import time

BYTE = 10.0 / 115200
REPLY_SECS = 15.0


def paced(fd, data):
    for i in range(0, len(data), 16):
        chunk = data[i:i + 16]
        os.write(fd, chunk)
        time.sleep(BYTE * len(chunk))


def drain(fd, secs, until=None):
    end = time.time() + secs
    out = b""
    while True:
        left = end - time.time()
        if left <= 0:
            return out
        r, _, _ = select.select([fd], [], [], left)
        if r:
            try:
                out += os.read(fd, 4096)
            except OSError:
                return out
            if until and until(out):
                return out


def framed(out):
    i = out.find(b"\xff\xff")
    return i >= 0 and out.find(b"\xfe", i + 2) >= 0


def stored(out):
    """The reply as .p3 -a leaves it in the string: 2047 at most, LF as CR, controls dropped."""
    i = out.find(b"\xff\xff")
    j = out.find(b"\xfe", i + 2) if i >= 0 else -1
    if i < 0 or j < 0:
        return ""
    text = bytearray()
    for b in out[i + 2:j]:
        if b == 10:
            text.append(13)
        elif b >= 0x1F:
            text.append(b)
    return bytes(text[:2047]).decode("latin-1")


def command(fd, cmd):
    drain(fd, 0.05)
    paced(fd, b"\r\x03\x03")
    time.sleep(0.1)
    paced(fd, b"stty -echo\n")
    time.sleep(0.05)
    paced(fd, b"nextpi-exec " + cmd.encode("latin-1") + b"\n")
    out = drain(fd, REPLY_SECS, framed)
    paced(fd, b"stty echo\n")
    time.sleep(0.05)
    return stored(out)


def query(fd):
    paced(fd, b"\x03\x03\x03\r")
    time.sleep(0.5)
    drain(fd, 0.1)
    paced(fd, b"stty echo\n")
    time.sleep(0.2)
    paced(fd, b"echo PIBAUD\n")
    return b"PIBAUD" in drain(fd, 1.0)


def send(fd, path, name):
    data = open(path, "rb").read()
    paced(fd, b'nextpi-file_stream > "/ram/' + name.encode("latin-1") + b'"\r')
    time.sleep(0.02)
    paced(fd, b"begin-base64 644 data.uue\n")
    for c in range(0, len(data), 16384):
        b64 = base64.b64encode(data[c:c + 16384])
        for i in range(0, len(b64), 128):
            paced(fd, b64[i:i + 128] + b"\n")
    paced(fd, b"\n====\n")
    paced(fd, b"\r\r")
    return len(data)


def main(plan):
    pid, fd = pty.fork()
    if pid == 0:
        os.environ["PATH"] = "/opt/nextpi/bin:" + os.environ.get("PATH", "")
        os.environ["TERM"] = "dumb"
        os.chdir("/root")
        os.execv("/bin/sh", ["-sh"])
    drain(fd, 1.0)
    results = []
    for step in plan:
        kind = step[0]
        if kind == "q":
            results.append(query(fd))
        elif kind in ("a", "e"):
            results.append(command(fd, step[1]))
        elif kind == "send":
            results.append(send(fd, step[1], step[2]))
        elif kind == "pause":
            time.sleep(step[1])
            results.append(None)
        elif kind == "poll":
            reply = ""
            for _ in range(step[2]):
                time.sleep(step[3])
                reply = command(fd, step[1])
                if reply.rstrip().endswith("END\r."):
                    break
            results.append(reply)
        else:
            raise SystemExit("bad step: %r" % (step,))
    drain(fd, 0.2)
    print(json.dumps(results))
    sys.stdout.flush()
    # The shell is left to exit on its own, as the console never closes on the Next.
    paced(fd, b"exit\n")
    drain(fd, 0.5)
    os.close(fd)


if __name__ == "__main__":
    main(json.load(open(sys.argv[1])))
