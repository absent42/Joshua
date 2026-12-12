# SPDX-License-Identifier: GPL-3.0-or-later
import fcntl
import json
import os
import resource
import signal
import subprocess
import time
from pathlib import Path

import pytest

from jspi_next import (BLOCK_MAX, C_STAGE, IMG_SIZE, ON_BLOCK_READ, ON_DROP, ON_WRITE, STAGE_COPY,
                       STAGE_ZERO, STEP_ABANDON, STEP_DATA, STEP_END, STEP_HELLO, STEP_NAME, Next, crc16,
                       page_addr)

ROOT = Path(__file__).resolve().parents[2]
JSPI = ROOT / "build" / "pi-host" / "jspi"
WAIT = 3

# Control block offsets of pi/recv/spi_model.c.
C_CORRUPT, C_CORRUPT_FAST, C_DROP_W, C_ZERO_VER, C_SEQ_FLIP, C_ANS_FLIP, C_ANS_ARM = 0, 1, 2, 3, 4, 5, 6
C_XFERS, C_WRITES, C_BLOCK_HZ = 8, 16, 20


def alive(pid):
    """True when pid exists and is not a zombie."""
    try:
        stat = Path("/proc/%d/stat" % pid).read_text()
    except (FileNotFoundError, ProcessLookupError):
        return False
    return stat[stat.rindex(")") + 2] != "Z"


def procs_with(arg):
    """Live pids whose command line holds arg."""
    pids = []
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            argv = (p / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if arg.encode() in argv and alive(int(p.name)):
            pids.append(int(p.name))
    return pids


def wait_until(fn, timeout, interval=0.01):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(interval)
    return fn()


def send(nx, page, session, steps, seq=1):
    """Sends (step, block, flen[, kw]) items from seq; answers until the first that does not come."""
    out = []
    for item in steps:
        step, block, flen = item[:3]
        nx.step(page, session, step, seq, block, flen, **(item[3] if len(item) > 3 else {}))
        ans = nx.wait_answer(page, seq, WAIT)
        out.append(ans)
        if ans is None:
            break
        seq = seq % 255 + 1
    return out


def ticking(nx, page, secs, check=lambda: True):
    """Ticks page for secs; False as soon as check() is false."""
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if not check():
            return False
        nx.tick(page)
        time.sleep(0.01)
    return check()


HELLO = (STEP_HELLO, b"", 0)


class J:
    def __init__(self, tmp_path):
        self.img = tmp_path / "next.img"
        with open(self.img, "wb") as f:
            f.truncate(IMG_SIZE)
        self.root = tmp_path / "root"
        (self.root / "ram").mkdir(parents=True)
        self.locks = tmp_path / "locks"
        self.locks.mkdir()
        self.lock = self.locks / "jspi.lock"
        self.ram = self.root / "ram"
        self.part = self.ram / "jspi.part"
        self.next = Next(self.img)

    def run(self, *args, timeout=5, preexec=None):
        p = subprocess.run([str(JSPI)] + [str(a) for a in args], capture_output=True,
                           text=True, timeout=timeout, preexec_fn=preexec)
        return p.returncode, p.stdout

    def start(self, idle=3, preexec=None):
        return self.run("-d", self.img, "-l", "/ram/jspi.log", "-r", self.root,
                        "-k", self.locks, "-i", idle, timeout=2, preexec=preexec)

    def log(self):
        return (self.ram / "jspi.log").read_text()

    def lock_pid(self):
        return int(self.lock.read_text())

    def procs(self):
        return procs_with(str(self.img))


@pytest.fixture
def j(tmp_path):
    h = J(tmp_path)
    yield h
    for pid in h.procs():
        os.kill(pid, signal.SIGKILL)
    h.next.close()


def test_crc_vectors(j):
    vectors = json.loads((ROOT / "protocol" / "jspi_vectors.json").read_text())
    for v in vectors:
        page = bytes.fromhex(v["page_hex"])
        block = bytes.fromhex(v["block_hex"])
        assert page[32:] == block, v["name"]
        assert int.from_bytes(page[18:20], "little") == crc16(block), v["name"]
        assert int.from_bytes(page[25:27], "little") == crc16(page[8:20]), v["name"]
        j.next.step(40, v["session"], v["step"], v["seq"], block, v["flen"])
        a = page_addr(40)
        assert j.next.mm[a:a + len(page)] == page, v["name"]
    assert j.run("-C", "313233343536373839") == (0, "29b1\n")


def test_start_prints_ok_and_detaches(j):
    p = subprocess.Popen([str(JSPI), "-d", str(j.img), "-l", "/ram/jspi.log", "-r", str(j.root),
                          "-k", str(j.locks), "-i", "3"], stdout=subprocess.PIPE, text=True)
    out, _ = p.communicate(timeout=2)
    assert (p.returncode, out) == (0, "ok\n")
    pid = j.lock_pid()
    assert pid != p.pid
    assert alive(pid)
    assert os.getsid(pid) == pid
    assert j.procs() == [pid]
    assert j.next.ctl.u32(12) == 2000000


def test_no_link(j):
    j.next.ctl[C_ZERO_VER] = 1
    assert j.start() == (1, "no link\n")
    assert j.procs() == []


def test_no_link_when_line_stuck_high(j):
    j.next.ctl[C_ZERO_VER] = 2  # version and capabilities read 0xFF
    assert j.start() == (1, "no link\n")
    assert j.procs() == []
    assert j.run("-d", j.img, "-T", "2", timeout=30) == (1, "no link\n")


def test_no_busy(j):
    assert j.start() == (0, "ok\n")
    first = j.lock_pid()
    assert j.start() == (1, "no busy\n")
    assert alive(first)
    assert j.lock_pid() == first


def test_idle_exit(j):
    assert j.start(idle=1) == (0, "ok\n")
    pid = j.lock_pid()
    assert wait_until(lambda: not alive(pid), 3)
    with open(j.lock, "r+") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_long_transfer_refused(j):
    assert j.run("-d", j.img, "-X", "8192") == (1, "EMSGSIZE\n")


def test_block_read_clock_recorded(j):
    assert j.run("-d", j.img, "-X", "64") == (0, "ok\n")
    assert j.next.ctl.u32(12) == 2000000
    assert j.next.ctl.u32(20) == 0
    assert j.run("-d", j.img, "-X", "65") == (0, "ok\n")
    assert j.next.ctl.u32(20) == 2000000


def test_spi_dev_never_sets_defaults():
    text = (ROOT / "pi" / "recv" / "spi_dev.c").read_text()
    assert "SPI_IOC_WR_MAX_SPEED_HZ" not in text
    assert "SPI_IOC_WR_MODE" not in text
    assert "SPI_IOC_RD_MODE" in text


def test_file_arrives(j):
    (j.ram / "jin").mkdir()
    data = os.urandom(20000)
    assert j.start() == (0, "ok\n")
    assert j.next.send_file(40, 0x1234, "/ram/jin/0", data) == [1] * 6
    assert (j.ram / "jin" / "0").read_bytes() == data
    assert not j.part.exists()
    assert len([ln for ln in j.log().splitlines() if " 20000 " in ln]) == 1


def test_zero_length_file(j):
    (j.ram / "jin").mkdir()
    assert j.start() == (0, "ok\n")
    assert j.next.send_file(40, 1, "/ram/jin/z", b"") == [1, 1, 1]
    target = j.ram / "jin" / "z"
    assert target.is_file() and target.stat().st_size == 0


def test_two_files_one_receiver(j):
    (j.ram / "jin").mkdir()
    a, b = os.urandom(9000), os.urandom(100)
    assert j.start() == (0, "ok\n")
    assert j.next.send_file(40, 1, "/ram/jin/a", a) == [1] * 5
    assert j.next.send_file(41, 2, "/ram/jin/b", b) == [1] * 4
    assert (j.ram / "jin" / "a").read_bytes() == a
    assert (j.ram / "jin" / "b").read_bytes() == b


def test_talkie_folder_made_whole(j):
    (j.ram / "jtalk").mkdir()
    data = os.urandom(3000)
    assert j.start() == (0, "ok\n")
    assert j.next.send_file(40, 7, "/ram/jtalk/0/ACORN.H", data) == [1] * 4
    assert (j.ram / "jtalk" / "0" / "ACORN.H").read_bytes() == data
    assert not (j.ram / "jspi.dir").exists()
    assert not j.part.exists()


def test_failed_folder_rename_leaves_nothing(j):
    (j.ram / "jtalk").mkdir()
    (j.ram / "jtalk" / "0").write_bytes(b"x")
    assert j.start() == (0, "ok\n")
    assert j.next.send_file(40, 7, "/ram/jtalk/0/ACORN.H", os.urandom(3000)) == [1, 1, 1, 2]
    assert list((j.ram / "jtalk").iterdir()) == [j.ram / "jtalk" / "0"]
    assert (j.ram / "jtalk" / "0").read_bytes() == b"x"
    assert not (j.ram / "jspi.dir").exists()
    assert not j.part.exists()


def test_block_reread_at_1mhz(j):
    (j.ram / "jin").mkdir()
    data = os.urandom(4000)
    nx = j.next
    assert j.start() == (0, "ok\n")
    assert send(nx, 40, 3, [HELLO, (STEP_NAME, b"/ram/jin/r", 4000)]) == [1, 1]
    nx.ctl[C_CORRUPT] = 1
    nx.ctl[C_CORRUPT_FAST] = 1
    assert send(nx, 40, 3, [(STEP_DATA, data, 4000)], seq=3) == [1]
    assert nx.ctl.u32(C_BLOCK_HZ) == 1000000
    assert send(nx, 40, 3, [(STEP_END, b"", 4000)], seq=4) == [1]
    assert (j.ram / "jin" / "r").read_bytes() == data
    assert "re-read" in j.log()


def test_three_bad_reads_fail(j):
    nx = j.next
    assert j.start() == (0, "ok\n")
    for session, size, bad in ((1, 4000, 3), (2, 8160, 6)):
        assert send(nx, 40, session, [HELLO, (STEP_NAME, b"/ram/t", size)]) == [1, 1]
        nx.ctl[C_CORRUPT] = bad
        nx.ctl[C_CORRUPT_FAST] = 0
        assert send(nx, 40, session, [(STEP_DATA, os.urandom(size), size)], seq=3) == [2]
        assert nx.ctl[C_CORRUPT] == 0
        assert not j.part.exists()
        assert not (j.ram / "t").exists()


def test_bad_header_crc_not_answered(j):
    data = os.urandom(100)
    nx = j.next
    assert j.start() == (0, "ok\n")
    assert send(nx, 40, 5, [HELLO, (STEP_NAME, b"/ram/h", 100)]) == [1, 1]
    nx.step(40, 5, STEP_DATA, 3, data, 100, hcrc_xor=0x5555)
    assert ticking(nx, 40, 1, lambda: nx.answer(40) == (0, 0, 0))
    nx.step(40, 5, STEP_DATA, 3, data, 100)
    assert nx.wait_answer(40, 3, WAIT) == 1


def test_bad_block_crc_fails(j):
    data = os.urandom(4000)
    nx = j.next
    assert j.start() == (0, "ok\n")
    assert send(nx, 40, 6, [HELLO, (STEP_NAME, b"/ram/b", 4000)]) == [1, 1]
    assert send(nx, 40, 6, [(STEP_DATA, data, 4000, {"bcrc": crc16(data) ^ 1})], seq=3) == [2]
    assert j.log().count("re-read") == 2
    assert nx.ctl.u32(C_BLOCK_HZ) == 1000000
    assert not j.part.exists()
    assert send(nx, 40, 6, [(STEP_END, b"", 4000)], seq=4) == [2]
    assert not (j.ram / "b").exists()


def test_file_line_leaves_out_name_read(j):
    name = "/ram/" + "q" * 70  # over 64 bytes, so the model corrupts its read
    data = os.urandom(1000)
    nx = j.next
    assert j.start() == (0, "ok\n")
    assert send(nx, 40, 24, [HELLO]) == [1]
    nx.ctl[C_CORRUPT] = 1
    nx.ctl[C_CORRUPT_FAST] = 0
    steps = [(STEP_NAME, name.encode(), 1000), (STEP_DATA, data, 1000), (STEP_END, b"", 1000)]
    assert send(nx, 40, 24, steps, seq=2) == [1, 1, 1]
    assert j.log().count("re-read") == 1
    f = next(ln for ln in j.log().splitlines() if ln.startswith(name + " ")).split()
    assert f[1:3] == ["1000", "bytes"] and f[4] == "s" and f[6] == "Hz"
    assert (f[5], f[7:]) == ("2000000", ["rereads", "0"])


def test_misread_sequence_not_double_counted(j):
    data = os.urandom(3000)
    nx = j.next
    assert j.start() == (0, "ok\n")
    steps = [HELLO, (STEP_NAME, b"/ram/m", 3000), (STEP_DATA, data[:1000], 3000),
             (STEP_DATA, data[1000:2000], 3000)]
    assert send(nx, 40, 8, steps) == [1] * 4
    writes, size = nx.ctl.u32(C_WRITES), j.part.stat().st_size
    nx.ctl[C_SEQ_FLIP] = 3
    ticking(nx, 40, 0.5)
    assert nx.ctl[C_SEQ_FLIP] == 0
    assert nx.ctl.u32(C_WRITES) == writes
    assert j.part.stat().st_size == size
    assert send(nx, 40, 8, [(STEP_DATA, data[2000:], 3000), (STEP_END, b"", 3000)], seq=5) == [1, 1]
    assert (j.ram / "m").read_bytes() == data


def test_dropped_answer_written_again(j):
    nx = j.next
    assert j.start() == (0, "ok\n")
    writes = nx.ctl.u32(C_WRITES)
    nx.ctl[C_DROP_W] = 1
    assert send(nx, 40, 9, [HELLO]) == [1]
    assert nx.ctl.u32(C_WRITES) - writes == 2


def test_answer_not_rewritten_after_next_step(j):
    nx = j.next
    assert j.start() == (0, "ok\n")
    assert send(nx, 40, 10, [HELLO, (STEP_NAME, b"/ram/n", 1000)]) == [1, 1]
    writes = nx.ctl.u32(C_WRITES)
    nx.ctl[C_DROP_W] = 1
    # The abandon step replaces the data step when the data answer is dropped.
    nx.stage(STAGE_COPY, ON_DROP, nx.header(10, STEP_ABANDON, 4))
    nx.step(40, 10, STEP_DATA, 3, os.urandom(1000), 1000)
    assert nx.wait_answer(40, 4, WAIT) == 1
    assert nx.ctl[C_STAGE] == 0
    assert nx.answer(40) == (10, 4, 1)
    # The dropped data answer and the abandon answer; the data answer is not written again.
    assert not wait_until(lambda: nx.ctl.u32(C_WRITES) - writes != 2, 0.3)
    assert not j.part.exists()


def test_unlanded_answer_retried_without_acting_twice(j):
    data = os.urandom(2000)
    nx = j.next
    assert j.start() == (0, "ok\n")
    assert send(nx, 40, 20, [HELLO, (STEP_NAME, b"/ram/u", 2000)]) == [1, 1]
    writes = nx.ctl.u32(C_WRITES)
    nx.ctl[C_DROP_W] = 3  # all three tries of the first answer
    assert send(nx, 40, 20, [(STEP_DATA, data[:1000], 2000)], seq=3) == [1]
    assert nx.ctl[C_DROP_W] == 0
    assert nx.ctl.u32(C_WRITES) - writes >= 4
    assert j.part.stat().st_size == 1000
    assert send(nx, 40, 20, [(STEP_DATA, data[1000:], 2000), (STEP_END, b"", 2000)], seq=4) == [1, 1]
    assert (j.ram / "u").read_bytes() == data


def test_stale_answer_cleared_before_new_answer(j):
    data = os.urandom(1000)
    nx = j.next
    assert j.start() == (0, "ok\n")
    steps = [HELLO, (STEP_NAME, b"/ram/s", 1001), (STEP_DATA, data, 1001)]
    assert send(nx, 40, 21, steps) == [1, 1, 1]
    writes = nx.ctl.u32(C_WRITES)
    # End with a wrong length; bytes 20-23 still hold the good answer for seq 3.
    nx.step(40, 21, STEP_END, 4, flen=1001, echo=(21).to_bytes(2, "little") + bytes([3, 1]))
    stale_seen = False
    end = time.monotonic() + WAIT
    while time.monotonic() < end:
        _, aseq, ans = nx.answer(40)
        if aseq == 4 and ans == 1:
            stale_seen = True
        if aseq == 4 and ans == 2:
            break
    assert nx.answer(40) == (21, 4, 2)
    assert not stale_seen
    assert nx.ctl.u32(C_WRITES) - writes >= 2


def test_stale_answer_cleared_on_retry(j):
    data = os.urandom(2000)
    nx = j.next
    assert j.start() == (0, "ok\n")
    assert send(nx, 40, 22, [HELLO, (STEP_NAME, b"/ram/c", 2000)]) == [1, 1]
    writes = nx.ctl.u32(C_WRITES)
    nx.ctl[C_DROP_W] = 3  # the clear of each of the three first tries
    stale = (22).to_bytes(2, "little") + bytes([2, 2])
    assert send(nx, 40, 22, [(STEP_DATA, data[:1000], 2000, {"echo": stale})], seq=3) == [1]
    assert nx.answer(40) == (22, 3, 1)
    assert nx.ctl[C_DROP_W] == 0
    assert nx.ctl.u32(C_WRITES) - writes == 5  # three dropped clears, then the retry's clear and answer
    assert j.part.stat().st_size == 1000
    assert send(nx, 40, 22, [(STEP_DATA, data[1000:], 2000), (STEP_END, b"", 2000)], seq=4) == [1, 1]
    assert (j.ram / "c").read_bytes() == data


def test_misread_answer_not_cleared(j):
    data = os.urandom(2000)
    nx = j.next
    assert j.start() == (0, "ok\n")
    assert send(nx, 40, 23, [HELLO, (STEP_NAME, b"/ram/k", 2000)]) == [1, 1]
    writes = nx.ctl.u32(C_WRITES)
    # After the data answer lands: its read-back and the header read after it misread byte 23.
    nx.ctl[C_ANS_ARM] = 1
    nx.ctl[C_ANS_FLIP] = 2
    assert send(nx, 40, 23, [(STEP_DATA, data[:1000], 2000)], seq=3) == [1]
    assert wait_until(lambda: nx.ctl.u32(C_WRITES) - writes >= 1, WAIT)
    # The answer written once, never cleared and not written again once it reads back.
    assert not wait_until(lambda: nx.ctl.u32(C_WRITES) - writes != 1, 0.3)
    assert nx.ctl[C_ANS_FLIP] == 0
    assert nx.answer(40) == (23, 3, 1)
    assert send(nx, 40, 23, [(STEP_DATA, data[1000:], 2000), (STEP_END, b"", 2000)], seq=4) == [1, 1]
    assert (j.ram / "k").read_bytes() == data


def test_stale_answer_misread_as_zero_still_cleared(j):
    data = os.urandom(2000)
    nx = j.next
    assert j.start() == (0, "ok\n")
    assert send(nx, 40, 24, [HELLO, (STEP_NAME, b"/ram/z", 2000)]) == [1, 1]
    writes = nx.ctl.u32(C_WRITES)
    # Stale bytes 20-23 are 00 00 00 80; the first two reads of the step misread them as zero.
    assert send(nx, 40, 24, [(STEP_DATA, data[:1000], 2000, {"echo": bytes([0, 0, 0, 0x80]), "flip": 2})], seq=3) == [1]
    assert nx.ctl[C_ANS_FLIP] == 0
    assert nx.answer(40) == (24, 3, 1)
    # The clear, then the answer.
    assert nx.ctl.u32(C_WRITES) - writes == 2
    assert send(nx, 40, 24, [(STEP_DATA, data[1000:], 2000), (STEP_END, b"", 2000)], seq=4) == [1, 1]
    assert (j.ram / "z").read_bytes() == data


def test_landed_answer_not_written_again(j):
    data = os.urandom(1000)
    nx = j.next
    assert j.start() == (0, "ok\n")
    assert send(nx, 40, 25, [HELLO, (STEP_NAME, b"/ram/w", 1000)]) == [1, 1]
    writes = nx.ctl.u32(C_WRITES)
    same = (25).to_bytes(2, "little") + bytes([3, 1])
    assert send(nx, 40, 25, [(STEP_DATA, data, 1000, {"echo": same})], seq=3) == [1]
    assert wait_until(lambda: j.part.exists() and j.part.stat().st_size == 1000, WAIT)
    assert nx.answer(40) == (25, 3, 1)
    assert not wait_until(lambda: nx.ctl.u32(C_WRITES) != writes, 0.3)
    assert send(nx, 40, 25, [(STEP_END, b"", 1000)], seq=4) == [1]
    assert (j.ram / "w").read_bytes() == data


def test_unlanded_hello_logged_once(j):
    nx = j.next
    assert j.start() == (0, "ok\n")
    nx.ctl[C_DROP_W] = 255
    nx.step(40, 28, STEP_HELLO, 1)
    ticking(nx, 40, 0.3)
    time.sleep(0.1)  # tick unchanged across scans
    ticking(nx, 40, 0.3)
    nx.ctl[C_DROP_W] = 0
    assert nx.wait_answer(40, 1, WAIT) == 1
    assert j.log().count("answer not landed page 40 hello") == 1


def test_hello_left_logged_as_left(j):
    nx = j.next
    assert j.start() == (0, "ok\n")
    nx.ctl[C_DROP_W] = 1
    nx.stage(STAGE_ZERO, ON_DROP)
    nx.step(40, 29, STEP_HELLO, 1)
    assert not ticking(nx, 40, WAIT, lambda: nx.ctl[C_STAGE] != 0)
    assert wait_until(lambda: "hello left page 40 session 29" in j.log(), 1)
    assert "answer not landed" not in j.log()


def test_hello_taken_before_readback(j):
    (j.ram / "jin").mkdir()
    data = os.urandom(3000)
    name = b"/ram/jin/t"
    nx = j.next
    assert j.start() == (0, "ok\n")
    nx.block(40, name)
    nx.stage(STAGE_COPY, ON_WRITE, nx.header(30, STEP_NAME, 2, name, len(data)))
    nx.step(40, 30, STEP_HELLO, 1)
    assert nx.wait_answer(40, 2, WAIT) == 1
    assert nx.ctl[C_STAGE] == 0
    assert send(nx, 40, 30, [(STEP_DATA, data, 3000), (STEP_END, b"", 3000)], seq=3) == [1, 1]
    assert (j.ram / "jin" / "t").read_bytes() == data
    assert "answer not landed" not in j.log()


def test_data_taken_before_readback(j):
    (j.ram / "jin").mkdir()
    data = os.urandom(BLOCK_MAX + 1000)
    nx = j.next
    assert j.start() == (0, "ok\n")
    steps = [HELLO, (STEP_NAME, b"/ram/jin/d", len(data)), (STEP_DATA, data[:BLOCK_MAX], len(data))]
    assert send(nx, 40, 31, steps) == [1, 1, 1]
    nx.stage(STAGE_COPY, ON_WRITE, nx.header(31, STEP_END, 5, b"", len(data)))
    nx.step(40, 31, STEP_DATA, 4, data[BLOCK_MAX:], len(data))
    assert nx.wait_answer(40, 5, WAIT) == 1
    assert nx.ctl[C_STAGE] == 0
    assert (j.ram / "jin" / "d").read_bytes() == data
    assert "answer not landed" not in j.log()


def test_end_zeroed_before_readback(j):
    (j.ram / "jin").mkdir()
    data, more = os.urandom(1000), os.urandom(100)
    nx = j.next
    assert j.start() == (0, "ok\n")
    assert send(nx, 40, 32, [HELLO, (STEP_NAME, b"/ram/jin/e", 1000), (STEP_DATA, data, 1000)]) == [1, 1, 1]
    nx.stage(STAGE_ZERO, ON_WRITE)
    nx.step(40, 32, STEP_END, 4, flen=1000)
    assert wait_until(lambda: nx.ctl[C_STAGE] == 0, WAIT, interval=0.001)

    def lock_free():
        with open(j.locks / "nextspi.lock", "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            fcntl.flock(f, fcntl.LOCK_UN)
            return True

    assert wait_until(lock_free, 0.3, interval=0.005)
    assert (j.ram / "jin" / "e").read_bytes() == data
    steps = [HELLO, (STEP_NAME, b"/ram/jin/f", 100), (STEP_DATA, more, 100), (STEP_END, b"", 100)]
    assert send(nx, 40, 32, steps) == [1] * 4
    assert (j.ram / "jin" / "f").read_bytes() == more


def test_no_write_after_sender_gone(j):
    data = os.urandom(1000)
    nx = j.next
    assert j.start() == (0, "ok\n")
    assert send(nx, 40, 33, [HELLO, (STEP_NAME, b"/ram/g", 2000)]) == [1, 1]
    writes = nx.ctl.u32(C_WRITES)
    nx.stage(STAGE_ZERO, ON_BLOCK_READ)
    nx.step(40, 33, STEP_DATA, 3, data, 2000)
    assert wait_until(lambda: j.part.exists() and j.part.stat().st_size == 1000, WAIT)
    assert nx.ctl[C_STAGE] == 0
    assert not wait_until(lambda: nx.ctl.u32(C_WRITES) != writes, 0.3)
    assert nx.mm[page_addr(40):page_addr(40) + 32] == bytes(32)


def test_stale_hello_ignored_live_answered(j):
    nx = j.next
    nx.step(50, 11, STEP_HELLO, 1)
    assert j.start() == (0, "ok\n")
    writes = nx.ctl.u32(C_WRITES)
    nx.step(60, 12, STEP_HELLO, 1)
    assert nx.wait_answer(60, 1, 5) == 1
    a = page_addr(50)
    assert nx.mm[a + 20:a + 24] == bytes(4)
    assert nx.ctl.u32(C_WRITES) - writes == 1


def test_tick_change_of_one_seen(j):
    nx = j.next
    assert j.start() == (0, "ok\n")
    nx.step(40, 13, STEP_HELLO, 1)
    assert nx.wait_answer(40, 1, 1) == 1


def test_sender_vanishes(j):
    nx = j.next
    assert j.start() == (0, "ok\n")
    steps = [HELLO, (STEP_NAME, b"/ram/v", 20000), (STEP_DATA, os.urandom(BLOCK_MAX), 20000)]
    assert send(nx, 40, 14, steps) == [1, 1, 1]
    assert j.part.exists()
    nx.step(41, 15, STEP_HELLO, 1)
    assert nx.wait_answer(41, 1, 3) == 1
    assert not j.part.exists()
    assert not (j.ram / "v").exists()


def test_other_session_ends_serving(j):
    nx = j.next
    assert j.start() == (0, "ok\n")
    steps = [HELLO, (STEP_NAME, b"/ram/o", 2000), (STEP_DATA, os.urandom(1000), 2000)]
    assert send(nx, 40, 25, steps) == [1, 1, 1]
    assert j.part.exists()
    writes = nx.ctl.u32(C_WRITES)
    nx.step(40, 26, STEP_DATA, 4, os.urandom(1000), 2000)
    assert wait_until(lambda: not j.part.exists(), 0.5)
    # Serving has ended: the served session's next step is not answered either.
    nx.step(40, 25, STEP_DATA, 4, os.urandom(1000), 2000)
    assert ticking(nx, 40, 0.5, lambda: nx.answer(40) == (0, 0, 0))
    assert nx.ctl.u32(C_WRITES) == writes
    assert not (j.ram / "o").exists()
    assert send(nx, 40, 27, [HELLO]) == [1]


def test_abandon(j):
    nx = j.next
    assert j.start() == (0, "ok\n")
    steps = [HELLO, (STEP_NAME, b"/ram/x", 5000), (STEP_DATA, os.urandom(1000), 5000),
             (STEP_ABANDON, b"", 0)]
    assert send(nx, 40, 16, steps) == [1] * 4
    assert not j.part.exists()
    assert not (j.ram / "x").exists()


def test_name_outside_ram_refused(j):
    nx = j.next
    assert j.start() == (0, "ok\n")
    names = [b"/etc/x", b"/ram/../etc/x", b"ram/x", b"", b"/ram/jspi.part", b"/ram/jspi.log",
             b"/ram/jspi.dir", b"/ram/jspi.dir/x", b"/ram/./jspi.part", b"/ram//jspi.log",
             b"/ram/./jspi.dir/x"]
    for i, name in enumerate(names):
        assert send(nx, 40, 100 + i, [HELLO, (STEP_NAME, name, 0)]) == [1, 2], name
    assert sorted(p.name for p in j.img.parent.iterdir()) == ["locks", "next.img", "root"]
    assert sorted(p.name for p in j.root.iterdir()) == ["ram"]
    assert sorted(p.name for p in j.ram.iterdir()) == ["jspi.log"]


def test_length_mismatch_fails(j):
    data = os.urandom(1000)
    nx = j.next
    assert j.start() == (0, "ok\n")
    steps = [HELLO, (STEP_NAME, b"/ram/l", 1001), (STEP_DATA, data, 1001), (STEP_END, b"", 1001)]
    assert send(nx, 40, 17, steps) == [1, 1, 1, 2]
    assert not (j.ram / "l").exists()
    assert not j.part.exists()


def test_write_error_answers_failed(j):
    def limit():
        resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096))

    assert j.start(preexec=limit) == (0, "ok\n")
    assert j.next.send_file(40, 18, "/ram/w", os.urandom(20000)) == [1, 1, 2]
    assert not j.part.exists()
    assert not (j.ram / "w").exists()


def test_spi_lock_held(j):
    nx = j.next
    assert j.start() == (0, "ok\n")
    with open(j.locks / "nextspi.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        nx.step(40, 19, STEP_HELLO, 1)
        assert nx.wait_answer(40, 1, 1) is None
        assert j.log().count("lock held") == 1
    assert nx.wait_answer(40, 1, WAIT) == 1


def test_selftest_passes_agree(j):
    nx = j.next
    nx.mm[0:0x40000] = os.urandom(0x40000)
    want = "%04x" % crc16(bytes(nx.mm[0:0x10000]))
    rc, out = j.run("-d", j.img, "-T", "2", timeout=30)
    lines = out.splitlines()
    assert rc == 0
    assert len(lines) == 5
    for line, hz in zip(lines[:4], (2000000, 2000000, 1000000, 1000000)):
        f = line.split()
        assert len(f) == 3 and int(f[0]) == hz
        assert f[1].isdigit()
        assert f[2] == want
    assert lines[4] == "long EMSGSIZE"


def test_selftest_reads_only_rom(j):
    nx = j.next
    nx.mm[0:0x10000] = bytes(range(256)) * 256
    nx.mm[0x10000:0x40000] = os.urandom(0x30000)
    want = "%04x" % crc16(bytes(range(256)) * 256)
    rc, out = j.run("-d", j.img, "-T", "2", timeout=30)
    assert rc == 0
    assert {line.split()[2] for line in out.splitlines()[:4]} == {want}


def test_selftest_detects_difference(j):
    j.next.ctl[C_CORRUPT] = 1
    rc, out = j.run("-d", j.img, "-T", "2", timeout=30)
    assert rc == 1
    assert len({line.split()[2] for line in out.splitlines()[:4]}) == 2


def test_selftest_refuses_dead_link(j):
    j.next.ctl[C_ZERO_VER] = 1
    rc, out = j.run("-d", j.img, "-T", "2", timeout=30)
    assert (rc, out) == (1, "no link\n")


def test_test_options_absent_from_release_flags(tmp_path):
    out = subprocess.run(["make", "-n", "-B", "-C", str(ROOT / "pi"), "REL_OUT=%s" % tmp_path,
                          "%s/JSPI" % tmp_path], capture_output=True, text=True, check=True).stdout
    cc = [ln for ln in out.splitlines() if " -static " in ln]
    assert len(cc) == 1
    assert "JOSHUA_TEST" not in cc[0]
    assert "spi_model.c" not in cc[0]
    assert "recv/spi_dev.c" in cc[0]
    mk = (ROOT / "pi" / "Makefile").read_text()
    start = mk.index("$(REL_OUT)/JSPI:")
    rule = mk[start:mk.index("\n\n", start)]
    assert "-DJOSHUA_TEST" not in rule
    assert "$(CFLAGS)" not in rule
    assert "$(REL_CFLAGS)" not in rule
    assert "-static" in rule
    srcs = next(ln for ln in mk.splitlines() if ln.startswith("REL_JSPI_SRCS ="))
    assert "$(filter-out recv/spi_model.c," in srcs
