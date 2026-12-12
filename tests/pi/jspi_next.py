# SPDX-License-Identifier: GPL-3.0-or-later
"""The Next side of a JSPI transfer, over the model's image file (pi/recv/spi_model.c)."""
import mmap
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_H = (ROOT / "protocol" / "jspi_proto.h").read_text()
P = {k: int(v, 0) for k, v in re.findall(r"^#define\s+(JS_\w+)\s+(0x[0-9A-Fa-f]+|\d+)\s*$", _H, re.M)}
MAGIC = re.search(r'^#define\s+JS_MAGIC\s+"([^"]+)"', _H, re.M).group(1).encode()

HDR = P["JS_HDR"]
BLOCK_MAX = P["JS_BLOCK_MAX"]
STEP_HELLO = P["JS_STEP_HELLO"]
STEP_NAME = P["JS_STEP_NAME"]
STEP_DATA = P["JS_STEP_DATA"]
STEP_END = P["JS_STEP_END"]
STEP_ABANDON = P["JS_STEP_ABANDON"]
ANS_GOOD = P["JS_ANS_GOOD"]
ANS_FAILED = P["JS_ANS_FAILED"]

SRAM_SIZE = 0x200000
CTL = SRAM_SIZE
IMG_SIZE = SRAM_SIZE + 0x40
PAGE_BASE = 0x040000
PAGE_SIZE = 0x2000
STEP_TIMEOUT = P["JS_STEP_MS"] / 1000
TICK = P["JS_TICK_MS"] / 1000

# Staged header change in the model's control block: C_STAGE action, C_STAGE_ON trigger.
C_STAGE, C_STAGE_ON, C_STAGED = 24, 25, 32
STAGE_COPY, STAGE_ZERO = 1, 2
ON_WRITE, ON_BLOCK_READ, ON_DROP = 0, 1, 2


def crc16(data, crc=0xFFFF):
    """CRC-16/CCITT-FALSE, as pi/recv/crc16.c."""
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc


def page_addr(page):
    return PAGE_BASE + page * PAGE_SIZE


class Ctl:
    """Control block at 0x200000: ctl[i] reads or writes a byte, u32(off) reads a counter."""

    def __init__(self, mm):
        self._mm = mm

    def __getitem__(self, i):
        return self._mm[CTL + i]

    def __setitem__(self, i, v):
        self._mm[CTL + i] = v

    def u32(self, off):
        return int.from_bytes(self._mm[CTL + off:CTL + off + 4], "little")


class Next:
    def __init__(self, path):
        self._f = open(path, "r+b")
        self.mm = mmap.mmap(self._f.fileno(), IMG_SIZE, mmap.MAP_SHARED)
        self.ctl = Ctl(self.mm)

    def close(self):
        self.mm.close()
        self._f.close()

    def _put(self, addr, data):
        self.mm[addr:addr + len(data)] = data

    def step(self, page, session, step, seq, block=b"", flen=0, bcrc=None, hcrc_xor=0, echo=bytes(4), flip=0):
        """Writes one step; bcrc overrides the block CRC, hcrc_xor spoils the header CRC,
        echo is written to bytes 20-23 in place of zeros, flip sets C_ANS_FLIP just before
        the header CRC lands so the first reads of the step are the misread ones."""
        a = page_addr(page)
        self._put(a + HDR, block)
        self._put(a, MAGIC)
        self._put(a + P["JS_OFF_SESSION"], session.to_bytes(2, "little"))
        self.mm[a + P["JS_OFF_STEP"]] = step
        self.mm[a + P["JS_OFF_SEQ"]] = seq
        self._put(a + P["JS_OFF_LEN"], len(block).to_bytes(2, "little"))
        self._put(a + P["JS_OFF_FLEN"], flen.to_bytes(4, "little"))
        self._put(a + P["JS_OFF_ECHO"], echo)
        self._put(a + P["JS_OFF_BCRC"], (crc16(block) if bcrc is None else bcrc).to_bytes(2, "little"))
        hcrc = crc16(self.mm[a + P["JS_OFF_SESSION"]:a + P["JS_OFF_ECHO"]]) ^ hcrc_xor
        if flip:
            self.ctl[5] = flip  # C_ANS_FLIP
        self._put(a + P["JS_OFF_HCRC"], hcrc.to_bytes(2, "little"))

    def block(self, page, data):
        """Writes data at byte 32 of page, header untouched."""
        self._put(page_addr(page) + HDR, data)

    @staticmethod
    def header(session, step, seq, block=b"", flen=0):
        """A 32-byte header for the step, bytes 20-24 zero."""
        h = bytearray(HDR)
        h[0:8] = MAGIC
        h[P["JS_OFF_SESSION"]:P["JS_OFF_SESSION"] + 2] = session.to_bytes(2, "little")
        h[P["JS_OFF_STEP"]] = step
        h[P["JS_OFF_SEQ"]] = seq
        h[P["JS_OFF_LEN"]:P["JS_OFF_LEN"] + 2] = len(block).to_bytes(2, "little")
        h[P["JS_OFF_FLEN"]:P["JS_OFF_FLEN"] + 4] = flen.to_bytes(4, "little")
        h[P["JS_OFF_BCRC"]:P["JS_OFF_BCRC"] + 2] = crc16(block).to_bytes(2, "little")
        hcrc = crc16(h[P["JS_OFF_SESSION"]:P["JS_OFF_ECHO"]])
        h[P["JS_OFF_HCRC"]:P["JS_OFF_HCRC"] + 2] = hcrc.to_bytes(2, "little")
        return bytes(h)

    def stage(self, action, on, hdr=bytes(HDR)):
        """Arms the model to copy hdr over (STAGE_COPY) or zero (STAGE_ZERO) a page header
        after the next landed write (ON_WRITE), block read (ON_BLOCK_READ) or dropped write (ON_DROP)."""
        self._put(CTL + C_STAGED, hdr)
        self.ctl[C_STAGE_ON] = on
        self.ctl[C_STAGE] = action

    def tick(self, page):
        t = page_addr(page) + P["JS_OFF_TICK"]
        self.mm[t] = (self.mm[t] + 1) & 0xFF

    def answer(self, page):
        a = page_addr(page)
        echo = int.from_bytes(self.mm[a + P["JS_OFF_ECHO"]:a + P["JS_OFF_ECHO"] + 2], "little")
        return echo, self.mm[a + P["JS_OFF_ASEQ"]], self.mm[a + P["JS_OFF_ANS"]]

    def wait_answer(self, page, seq, timeout):
        """The answer byte once byte 22 is seq and byte 23 is not zero, else None."""
        end = time.monotonic() + timeout
        while True:
            _, aseq, ans = self.answer(page)
            if aseq == seq and ans:
                return ans
            if time.monotonic() >= end:
                return None
            self.tick(page)
            time.sleep(TICK)

    def send_file(self, page, session, name, data):
        """Hello, name, data steps, end; stops at the first answer that is not good."""
        if isinstance(name, str):
            name = name.encode()
        steps = [(STEP_HELLO, b"", 0), (STEP_NAME, name, len(data))]
        steps += [(STEP_DATA, data[i:i + BLOCK_MAX], len(data)) for i in range(0, len(data), BLOCK_MAX)]
        steps.append((STEP_END, b"", len(data)))
        answers = []
        seq = 0
        for step, block, flen in steps:
            seq = seq % 255 + 1
            self.step(page, session, step, seq, block, flen)
            ans = self.wait_answer(page, seq, STEP_TIMEOUT)
            answers.append(ans)
            if ans != ANS_GOOD:
                break
        return answers
