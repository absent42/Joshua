# SPDX-License-Identifier: MIT
"""Helpers for testing the speech library (build\\speech_lib.bin) and .speak (build\\SPEAK) against the harness."""
import functools
import operator
import re
from collections import namedtuple
from pathlib import Path

from harness import NextMachine, PORT_UART_FRAME

ROOT = Path(__file__).resolve().parents[2]
LIB_BIN = ROOT / "build" / "speech_lib.bin"
LIB_ORG = 0x8000
PAYLOAD_ADDR = 0xC000


def _proto():
    out = {}
    text = (ROOT / "protocol" / "joshua_proto.inc").read_text()
    for line in text.splitlines():
        m = re.match(r"\s*(JP_\w+)\s+EQU\s+(\$[0-9A-Fa-f]+|0x[0-9A-Fa-f]+|\d+)", line)
        if m:
            v = m.group(2)
            out[m.group(1)] = int(v[1:], 16) if v.startswith("$") else int(v, 0)
    return out


P = _proto()
SYNC_REQ = P["JP_SYNC_REQ"]
SYNC_REP = P["JP_SYNC_REP"]

Req = namedtuple("Req", "cmd seq payload")


def _xor(data):
    return functools.reduce(operator.xor, data, 0)


ESC = P["JP_ESC"]
ESC_XOR = P["JP_ESC_XOR"]
ESC_SET = frozenset(range(0x20)) | {0x7F, 0x22, 0x24, 0x26, 0x27, 0x28, 0x29, 0x3B, 0x3C, 0x3E, 0x5C, 0x60, 0x7C, 0x7D}


def escape(plain):
    """A request frame as sent on the UART: every byte after SYNC that is in the set escaped."""
    out = bytearray(plain[:1])
    for b in plain[1:]:
        out += bytes([ESC, b ^ ESC_XOR]) if b in ESC_SET else bytes([b])
    return bytes(out)


def wire_ok(wire):
    """No member of the set after the first byte, except the prefix followed by 0x80 or above."""
    i = 1
    while i < len(wire):
        if wire[i] in ESC_SET:
            if wire[i] != ESC or i + 1 >= len(wire) or wire[i + 1] < 0x80:
                return False
            i += 1
        i += 1
    return True


def unescape(wire):
    """Request bytes as sent, one frame or several, back to plain frames."""
    out = bytearray()
    it = iter(wire)
    for b in it:
        out.append(next(it) ^ ESC_XOR if b == ESC else b)
    return bytes(out)


def frame_req_plain(cmd, payload=b"", seq=1):
    body = bytes([cmd, seq, len(payload) & 0xFF, len(payload) >> 8]) + payload
    return bytes([SYNC_REQ]) + body + bytes([_xor(body)])


def frame_req(cmd, payload=b"", seq=1):
    return escape(frame_req_plain(cmd, payload, seq))


class ReqReader:
    """Request bytes from the UART, one at a time: feed returns a Req when one is complete."""

    def __init__(self):
        self.buf = bytearray()
        self.esc = False

    def feed(self, b):
        buf = self.buf
        if buf and self.esc:
            b ^= ESC_XOR
            self.esc = False
        elif buf and b == ESC:
            self.esc = True
            return None
        buf.append(b)
        if len(buf) < 5:
            return None
        n = buf[3] | (buf[4] << 8)
        if len(buf) < 6 + n:
            return None
        req = Req(buf[1], buf[2], bytes(buf[5:5 + n]))
        buf.clear()
        return req


def rep(cmd, seq, status, payload=b""):
    body = bytes([cmd, seq, status, len(payload)]) + payload
    return bytes([SYNC_REP]) + body + bytes([_xor(body)])


def machine(**kw):
    m = NextMachine(**kw)
    m.load(LIB_BIN, LIB_ORG)
    return m


def peer(m, fn, after_ms=0.1):
    """Answer each complete request with fn(req): reply bytes, or None for no reply."""
    reader = ReqReader()

    def on_byte(b, _t):
        req = reader.feed(b)
        if req is None:
            return
        reply = fn(req)
        if reply:
            m.uart.feed(reply, after_ms=after_ms)

    m.uart.on_byte = on_byte


HELLO_PAYLOAD = bytes([2, 0, 5, 0x19, 16, 0])   # proto 2, daemon 0.5, engines 0/3/4, 16 slots, no ROM
LINK_CMD = b"joshua link 0\n"


def shell(m, noise=b"", echo=True, hello=None, confirm=True):
    """Model the Pi's shell: 0x15 kills the line; on the link command feed noise, the echo, then hello."""
    if hello is None:
        hello = rep(P["JP_CMD_HELLO"], 0, P["JP_ST_OK"], HELLO_PAYLOAD)
    line = bytearray()
    linked = []
    reader = ReqReader()

    def on_byte(b, _t):
        if linked:                      # the link answers the confirming HELLO
            req = reader.feed(b)
            if req is not None and confirm:
                m.uart.feed(rep(req.cmd, req.seq, P["JP_ST_OK"], HELLO_PAYLOAD), after_ms=0.1)
            return
        if b == 0x15:
            line.clear()
            return
        line.append(b)
        if line.endswith(LINK_CMD):
            line.clear()
            out = noise + (LINK_CMD[:-1] + b"\r\n" if echo else b"")
            if out:
                m.uart.feed(out, after_ms=1)
            m.uart.feed(hello, after_ms=50)
            if hello[3] == P["JP_ST_OK"]:
                linked.append(1)

    m.uart.on_byte = on_byte


def frame_writes(m):
    return [v for p, v, _ in m.port_log if p == PORT_UART_FRAME]


def sent_bytes(m):
    return bytes(b for b, _ in m.uart.sent)


DOT_BIN = ROOT / "build" / "SPEAK"
DOT_ORG = 0x2000
DOT_ARGS = 0x8000
DOT_HELLO = bytes([2, 0, 1, 0x19, 16, 0])      # proto 2, daemon 0.1, engines 0/3/4, 16 slots, no ROM


def dot_message(m, regs):
    """Custom error message at HL (carry set, A = 0), last character marked with bit 7; else None."""
    if not (regs.carry and regs.a == 0):
        return None
    out = bytearray()
    addr = regs.hl
    while True:
        c = m.peek(addr, 1)[0]
        out.append(c & 0x7F)
        if c & 0x80:
            return out.decode("latin-1")
        addr += 1


def run(m, args, speak_status=None, pi=True, daemon=True, status=None, max_ms=20000, drop=(), end=b"\x0d",
        setting_status=None, drop_once=(), pi_setup=None, keep_pi=False):
    """Load build\\SPEAK, call it with args + end (None: HL = 0). Returns (regs, requests, message).

    The requests are those the Pi model received, without the open's confirming HELLO; the model
    itself is left in m.pi. speak_status answers every SPEAK / PHONEME; status(n, ticket) gives the
    payload of the nth STATUS reply. keep_pi: a second run on the same machine against the Pi
    model of the last run, its link as that run left it; its requests, command lines, the bytes
    sent and the printed text start empty.
    """
    m.load(DOT_BIN, DOT_ORG)
    if keep_pi:
        model = m.pi
        model.reqs, model.cmdlines = [], []
        m.uart.sent.clear()
        m.printed.clear()
    else:
        model = PiModel(m, present=pi, daemon=daemon)
    model.hello = DOT_HELLO
    if speak_status is not None:
        model.job_status = [speak_status] * 100
    model.status_fn = status
    model.drop = set(drop)
    model.drop_once = set(drop_once)
    model.setting_status = dict(setting_status or {})
    m.pi = model
    if pi_setup:
        pi_setup(model)
    if args is None:
        hl = 0
    else:
        m.poke(DOT_ARGS, args.encode("latin-1") + end)
        hl = DOT_ARGS
    regs = m.call(DOT_ORG, hl=hl, max_ms=max_ms)
    hello = P["JP_CMD_HELLO"]
    reqs = [r for r in model.reqs if r.cmd != hello]
    return regs, reqs, dot_message(m, regs)


# The tick-driven library

OK = P["JP_ST_OK"]
RETRY_STATUSES = (P["JP_ST_FULL"], P["JP_ST_AUDIOBUSY"], P["JP_ST_AUDIOLATE"])


def piece_ok(text):
    """A PIECE utterance as the daemon takes it: flags (bits 0 and 1 only), then 1 to 1023 data bytes,
    or none for a last piece that is not also first."""
    if not text or text[0] & ~(P["JP_PIECE_FIRST"] | P["JP_PIECE_LAST"]) or len(text) - 1 > P["JP_PIECE_MAX"]:
        return False
    return len(text) > 1 or text[0] == P["JP_PIECE_LAST"]


class PiModel:
    """The Pi end of the UART: a shell that runs `joshua link <n>`, then the link and a daemon.

    job_status: statuses for the next SPEAK / PHONEME / PIECE requests, one popped per request (empty: OK).
    spoken: (cmd, utterance) of each job accepted; a PIECE's utterance starts with its flags byte.
    setting_status: cmd -> status for SELECT / PARAM / VOICE / DEFAULTS (absent: OK).
    drop: cmds that are recorded in reqs and otherwise ignored.
    drop_once: the same, for the first request of each cmd only.
    done None: the done counter equals the ticket. finish_after_ms: speaking until that long after
    the last accepted job. status_fn(n, ticket): payload of the nth STATUS reply.
    fault_once: corrupt the next reply (bad_xor, wrong_seq, wrong_cmd, badframe_status,
    nodaemon_status, long_reply), put a stale STATUS reply before it (stale_first), send it
    twice (twice), send its first half only (cut_short), send an OK reply with no payload
    (empty_ok), drop its last payload byte (unterminated), or answer with a well-formed LIST
    reply to index 0 of kind 0 (stale_list).
    late_once: cmd -> ms the daemon takes over the next request of that cmd. Under the link's
    wait (LINK_FAST_MS; LINK_SLOW_MS for SPEAK, PHONEME and PIECE) the reply comes that late;
    from it on, the link answers NODAEMON at its wait and exits, as `joshua link` does.
    """

    LINK_FAST_MS = 150
    LINK_SLOW_MS = 800

    def __init__(self, m, present=True, daemon=True, proto=2):
        self.m = m
        self.present = present
        self.daemon = daemon
        self.hello = bytes([proto, 0, 6, 0x19, 16, 0])
        self.cmdlines = []
        self.reqs = []
        self.spoken = []
        self.settings = []
        self.pending = bytearray()
        self.job_status = []
        self.setting_status = {}
        self.drop = set()
        self.drop_once = set()
        self.shell_junk = bytearray()
        self.speaking = 0
        self.used = 0
        self.engine = 0
        self.done = None
        self.ticket = 0
        self.mark = b"\xff\x00\x00\x00\x00"  # MARK payload, or a function of now_ms giving it
        self.status_fn = None
        self.finish_after_ms = None
        self.fault_once = None
        self.late_once = {}
        self.link = False
        self.lists = {}             # LIST kind -> names
        self.list_status = OK
        self.list_fault_once = None  # fault_once for the next LIST reply
        self.kill_after_list = None  # the link exits once after this many LIST replies
        self.vanish_after_list = None  # after this many LIST replies the Pi answers nothing more
        self._nlist = 0
        self._nstatus = 0
        self._job_ms = None
        self._line = bytearray()
        self._reader = ReqReader()
        m.uart.on_byte = self._on_byte

    def kill(self):
        """The link process is gone: back to the shell, nothing said."""
        self.link = False
        self._reader = ReqReader()
        self._line.clear()

    def _on_byte(self, b, _t):
        if self.link:
            if not self._reader.buf and b != SYNC_REQ:
                self.kill()                     # joshua link exits on a byte that is not a frame
            else:
                req = self._reader.feed(b)
                if req is not None:
                    self._request(req)
                return
        if b == 0x15:
            self.shell_junk += self._line
            self._line.clear()
            return
        self._line.append(b)
        if b != 0x0A:
            return
        line = bytes(self._line)
        self._line.clear()
        if not re.fullmatch(rb"joshua link \d+\n", line):
            self.shell_junk += line
            return
        self.cmdlines.append(line)
        if not self.present:
            return
        self.m.uart.feed(line[:-1] + b"\r\n", after_ms=1)
        hello_cmd = P["JP_CMD_HELLO"]
        if self.daemon:
            self.m.uart.feed(rep(hello_cmd, 0, OK, self.hello), after_ms=50)
            self.link = True
            self._reader = ReqReader()
        else:
            self.m.uart.feed(rep(hello_cmd, 0, P["JP_ST_NODAEMON"]), after_ms=50)

    def _request(self, req):
        self.reqs.append(req)
        if req.cmd in self.drop:
            return
        if req.cmd in self.drop_once:
            self.drop_once.discard(req.cmd)
            return
        reply = self._answer(req)
        late = self.late_once.pop(req.cmd, None)
        if late is not None:
            jobs = (P["JP_CMD_SPEAK"], P["JP_CMD_PHONEME"], P["JP_CMD_PIECE"])
            wait = self.LINK_SLOW_MS if req.cmd in jobs else self.LINK_FAST_MS
            if late < wait:
                self.m.uart.feed(reply, after_ms=late)
            else:
                self.m.uart.feed(rep(req.cmd, req.seq, P["JP_ST_NODAEMON"]), after_ms=wait)
                self.kill()
            return
        if req.cmd == P["JP_CMD_LIST"]:
            self._nlist += 1
            if self.list_fault_once:
                self.fault_once, self.list_fault_once = self.list_fault_once, None
        fault, self.fault_once = self.fault_once, None
        if fault == "bad_xor":
            reply = reply[:-1] + bytes([reply[-1] ^ 1])
        elif fault == "wrong_seq":
            reply = rep(reply[1], (req.seq + 1) & 0xFF, reply[3], reply[5:-1])
        elif fault == "wrong_cmd":
            reply = rep(req.cmd ^ 1, req.seq, reply[3], reply[5:-1])
        elif fault == "badframe_status":
            reply = rep(req.cmd, req.seq, P["JP_ST_BADFRAME"])
        elif fault == "nodaemon_status":
            reply = rep(req.cmd, req.seq, P["JP_ST_NODAEMON"])
        elif fault == "long_reply":
            reply = rep(req.cmd, req.seq, OK, bytes(10))
        elif fault == "stale_first":
            reply = rep(P["JP_CMD_STATUS"], (req.seq + 0x40) & 0xFF, OK, bytes(5)) + reply
        elif fault == "twice":
            reply = reply + reply
        elif fault == "cut_short":
            reply = reply[:len(reply) // 2]
        elif fault == "empty_ok":
            reply = rep(req.cmd, req.seq, OK)
        elif fault == "unterminated":
            reply = rep(reply[1], reply[2], reply[3], reply[5:-2])
        elif fault == "stale_list":
            reply = rep(P["JP_CMD_LIST"], req.seq, OK, self._list_payload(b"\x00\x00\x00"))
        elif fault is not None:
            raise ValueError(fault)
        self.m.uart.feed(reply, after_ms=0.1)
        if req.cmd == P["JP_CMD_LIST"]:
            if self._nlist == self.kill_after_list:
                self.kill()
            if self._nlist == self.vanish_after_list:
                self.kill()
                self.present = False

    def _list_payload(self, p):
        """As the daemon: more byte, then whole names from the index, within 255 bytes."""
        names = self.lists.get(p[0], [])
        i, out = p[1] | p[2] << 8, bytearray()
        while i < len(names) and 1 + len(out) + len(names[i]) + 1 <= 255:
            out += names[i].encode() + b"\x00"
            i += 1
        return bytes([int(i < len(names))]) + bytes(out)

    def _status_payload(self):
        self._nstatus += 1
        if self.status_fn:
            return self.status_fn(self._nstatus, self.ticket)
        if (self.finish_after_ms is not None and self._job_ms is not None
                and self.m.now_ms - self._job_ms < self.finish_after_ms):
            return bytes([1, 1, 15, self.engine, (self.ticket - 1) & 0xFF])
        done = self.ticket if self.done is None else self.done
        return bytes([self.speaking, self.used, 16 - self.used, self.engine, done])

    def _answer(self, req):
        cmd, p = req.cmd, req.payload
        C = lambda name: P["JP_CMD_" + name]
        invalid = rep(cmd, req.seq, P["JP_ST_INVALID"])
        if cmd == C("HELLO"):              # as the daemon: under 4 bytes is the only refusal
            return invalid if len(p) < P["JP_HELLO_REQ_LEN"] else rep(cmd, req.seq, OK, self.hello)
        if cmd == C("APPEND"):
            if len(p) < 2:
                return invalid
            off = p[0] | p[1] << 8
            if off > len(self.pending) or off + len(p) - 2 > 1024:
                return invalid
            self.pending[off:] = p[2:]
            return rep(cmd, req.seq, OK)
        if cmd in (C("SPEAK"), C("PHONEME"), C("PIECE")):
            text = bytes(self.pending) + p
            status = self.job_status.pop(0) if self.job_status else OK
            if status == OK and (not text or cmd == C("PIECE") and not piece_ok(text)):
                status = P["JP_ST_INVALID"]
            if status in RETRY_STATUSES:
                return rep(cmd, req.seq, status)
            self.pending.clear()
            if status != OK:
                return rep(cmd, req.seq, status)
            self.spoken.append((cmd, text))
            self.ticket = (self.ticket + 1) & 0xFF
            self._job_ms = self.m.now_ms
            return rep(cmd, req.seq, OK, bytes([self.ticket]))
        if cmd == C("STATUS"):
            return rep(cmd, req.seq, OK, self._status_payload())
        if cmd == P.get("JP_CMD_MARK", 0x0E):
            if p:
                return invalid
            return rep(cmd, req.seq, OK, self.mark(self.m.now_ms) if callable(self.mark) else self.mark)
        if cmd == C("LIST"):
            if len(p) != 3 or self.list_status != OK:
                return rep(cmd, req.seq, P["JP_ST_INVALID"] if len(p) != 3 else self.list_status)
            return rep(cmd, req.seq, OK, self._list_payload(p))
        if cmd in (C("SELECT"), C("PARAM"), C("VOICE"), C("DEFAULTS")):
            status = self.setting_status.get(cmd, OK)
            if status == OK:
                self.settings.append((cmd, p))
                if cmd == C("SELECT"):
                    self.pending.clear()
            return rep(cmd, req.seq, status)
        if cmd == C("STOP"):
            self.pending.clear()
        if cmd == C("BYE"):
            self.kill()
        return rep(cmd, req.seq, OK)


def speed_mismatch(m, pi, parts):
    """Bytes ahead of the Pi model's answer to each command line, as a link at another speed gives them.

    parts: one list per command line (the last repeats) of (data, err) pairs; err bytes have a
    framing error and are not stored.
    """
    inner = m.uart.on_byte
    line = bytearray()
    n = [0]

    def on_byte(b, t):
        if not pi.link:
            if b == 0x15:
                line.clear()
            else:
                line.append(b)
                if b == 0x0A:
                    if re.fullmatch(rb"joshua link \d+\n", bytes(line)):
                        for data, err in parts[min(n[0], len(parts) - 1)]:
                            m.uart.feed(data, after_ms=0.5, err=err)
                        n[0] += 1
                    line.clear()
        inner(b, t)

    m.uart.on_byte = on_byte


def start(m, idle=10):
    return m.call(m.sym["speech_start"], a=idle)


def tick(m, ms=20):
    """One speech_tick with A = ms, then idle for the rest of the ms."""
    t0 = m.now_ms
    m.call(m.sym["speech_tick"], a=ms)
    rest = ms - (m.now_ms - t0)
    if rest > 0:
        m.run_idle(rest)


def ticks(m, n, ms=20):
    for _ in range(n):
        tick(m, ms)


def state(m):
    r = m.call(m.sym["speech_state"])
    return r.a, r.bc >> 8


def bring_up(m, pi, idle=10, ms=20):
    start(m, idle)
    for _ in range(3000 // ms):
        tick(m, ms)
        if state(m)[0] == m.sym["SP_UP"]:
            return
    raise AssertionError(f"link not up, state {state(m)}")


def say(m, data, name="speech_say"):
    m.poke(PAYLOAD_ADDR, data or b"\x00")
    return m.call(m.sym[name], hl=PAYLOAD_ADDR, bc=len(data))


def drain(m, n=200):
    """Tick until flag bit 0 (work waiting) is clear."""
    for _ in range(n):
        if not state(m)[1] & 1:
            return
        tick(m)
    raise AssertionError(f"work still waiting after {n} ticks, state {state(m)}")


def tick_writes(m, n):
    """Run up to n ticks, stopping when no work waits; the bytes each tick wrote to port 0x133B."""
    out = []
    for _ in range(n):
        if not state(m)[1] & 1:
            break
        mark = len(m.port_log)
        t0 = m.now_ms
        m.call(m.sym["speech_tick"], a=20)
        w = bytes(v for p, v, _ in m.port_log[mark:] if p == 0x133B)
        if w:
            out.append(w)
        m.run_idle(max(0, 20 - (m.now_ms - t0)))
    return out


def one_whole_frame(w):
    """One request frame of 64 wire bytes or fewer, complete on its last byte and not before."""
    if len(w) > 64 or w[0] != SYNC_REQ or not wire_ok(w):
        return False
    reader = ReqReader()
    got = [reader.feed(b) for b in w]
    return got[-1] is not None and all(g is None for g in got[:-1])
