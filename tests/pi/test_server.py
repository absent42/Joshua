# SPDX-License-Identifier: GPL-3.0-or-later
from daemon import *  # noqa: F401,F403 - constants, helpers and the d / reap_daemons fixtures


def test_hello(d):
    st, p = Client(d.sock).req(HELLO, HELLO_REQ)
    assert st == OK and p[0] == 2 and p[4] == 16 and p[3] & 0x80


def test_hello_short_invalid(d):
    c = Client(d.sock)
    for p in (b"", b"\x02", b"\x02\x00\x00"):
        assert c.req(HELLO, p) == (INVALID, b"")
    assert c.req(HELLO, HELLO_REQ)[0] == OK


def test_hello_lower_proto_gets_2(d):
    st, p = Client(d.sock).req(HELLO, b"\x01\x00\x00\x06")
    assert st == OK and p[0] == 2


def test_hello_newer_client_gets_2(d):
    st, p = Client(d.sock).req(HELLO, b"\x03\xff\x01\x00\xee")
    assert st == OK and p[0] == 2 and len(p) == 6


def test_hello_logs_each_client_once(d):
    for _ in range(2):
        c = Client(d.sock)
        assert c.req(HELLO, HELLO_REQ)[0] == OK and c.req(HELLO, HELLO_REQ)[0] == OK
    assert d.log_text().count("joshuad: client kind 0 protocol 2 version 0.6\n") == 1
    c = Client(d.sock)
    for minor in range(17):
        assert c.req(HELLO, bytes([2, 255, 1, minor]))[0] == OK
    assert d.log_text().count("joshuad: client kind") == 16   # a table of 16, then silent
    assert "version 1.14\n" in d.log_text() and "version 1.15\n" not in d.log_text()


def test_select_noengine(d):
    assert Client(d.sock).req(SELECT, b"\x02")[0] == NOENGINE


def test_select_invalid(d):
    assert Client(d.sock).req(SELECT, b"\x09")[0] == INVALID


def test_settings_are_per_session(d):
    a, b = Client(d.sock), Client(d.sock)
    a.req(SELECT, b"\x07")
    assert b.req(STATUS)[1][3] == 0 and a.req(STATUS)[1][3] == 7


def test_ticket_and_done(tmp_path):
    d = start_daemon(tmp_path, pace=1)  # real-time playback: 0.3 s per job
    c = sel7(d)
    t1 = c.req(SPEAK, b"aaa")[1][0]
    t2 = c.req(SPEAK, b"aaa")[1][0]
    assert (t2 - t1) & 0xFF == 1
    done = c.req(STATUS)[1][4]  # both still running: neither ticket reads finished
    assert ((done - t1) & 0xFF) >= 0x80 and ((done - t2) & 0xFF) >= 0x80
    wait_until(lambda: c.req(STATUS)[1][4] == t1, 2.0)  # exactly t1 after the first job
    wait_until(lambda: c.req(STATUS)[1][4] == t2, 2.0)


def test_bye_closes(d):
    c = Client(d.sock)
    assert c.req(BYE)[0] == OK and c.is_closed_within(0.5)


def test_defaults_and_reset(d):
    c = sel7(d)
    assert c.req(PARAM, b"\x05\x10")[0] == OK  # volume 16, then reset
    assert d.session_dump(c)["param"][5] == 16
    c.req(PARAM, b"\x00\x00")
    assert d.session_dump(c)["param"] == [0, 128, 128, 0, 0, 255]


def test_full(tmp_path):
    d = start_daemon(tmp_path, pace=1)  # real-time playback: 0.4 s per job
    c = sel7(d)
    sts = [c.req(SPEAK, b"a" * 4)[0] for _ in range(17)]
    assert sts[:16] == [OK] * 16 and sts[16] == FULL


def test_stop_flushes(tmp_path):
    d = start_daemon(tmp_path, pace=1)  # 5 s per job: jobs outlive the test unless STOP ends them
    c = sel7(d)
    [c.req(SPEAK, b"a" * 50) for _ in range(5)]
    assert c.req(STATUS)[1][1] == 5
    assert c.req(STOP)[0] == OK
    wait_until(lambda: c.req(STATUS)[1][:2] == bytes([0, 0]), 1.0)


def app(c, offset, data=b""):
    """APPEND data at offset; returns the status."""
    return c.req(APPEND, bytes([offset & 0xFF, offset >> 8]) + data)[0]


class Meter:
    """Counts the payload bytes each job of the test engine plays, from the output file."""

    def __init__(self, d):
        self.d, self.c = d, sel7(d)
        before = frames_in(d.file_out) if os.path.exists(d.file_out) else 0
        wait_done(self.c, self.c.req(SPEAK, b"a")[1][0])
        self.unit = frames_in(d.file_out) - before
        assert self.unit > 0

    def said(self, cmd, payload=b"", c=None):
        """(status, bytes played) for one SPEAK or PHONEME on c."""
        c = c or self.c
        before = frames_in(self.d.file_out)
        st, p = c.req(cmd, payload)
        if st != OK:
            return st, 0
        wait_done(c, p[0])
        return st, (frames_in(self.d.file_out) - before) / self.unit


def test_append_then_speak(d):
    m = Meter(d)
    assert app(m.c, 0, b"Hello ") == OK and m.said(SPEAK, b"world") == (OK, 11)
    assert m.said(SPEAK, b"hi") == (OK, 2)  # emptied by the OK


def test_append_content_order(tmp_path):
    outs = []
    for name, pieces in (("a", [b"Hello ", b"wor"]), ("b", [])):
        (tmp_path / name).mkdir()
        d = start_daemon(tmp_path / name, espeak_data=ESPEAK_DATA)
        c = Client(d.sock)
        for i, piece in enumerate(pieces):
            assert app(c, sum(len(x) for x in pieces[:i]), piece) == OK
        st, p = c.req(SPEAK, b"ld" if pieces else b"Hello world")
        assert st == OK
        wait_done(c, p[0], 10.0)
        outs.append(samples(d.file_out))
    assert outs[0] and outs[0] == outs[1]


def test_append_resend_is_harmless(d):
    m = Meter(d)
    assert app(m.c, 0, b"Hello ") == OK and app(m.c, 0, b"Hello ") == OK
    assert app(m.c, 6, b"wo") == OK and app(m.c, 6, b"wo") == OK
    assert m.said(SPEAK, b"rld") == (OK, 11)


def test_append_offset_0_restarts(d):
    m = Meter(d)
    assert app(m.c, 0, b"zzzzzzzzzz") == OK and app(m.c, 0, b"Hello ") == OK
    assert m.said(SPEAK, b"world") == (OK, 11)


def test_append_bad_offset(d):
    m = Meter(d)
    assert app(m.c, 0, b"ab") == OK and app(m.c, 3, b"c") == INVALID
    assert m.c.req(APPEND, b"\x00")[0] == INVALID and m.c.req(APPEND)[0] == INVALID
    assert m.said(SPEAK, b"c") == (OK, 3)


def test_append_limit(d):
    m = Meter(d)
    assert app(m.c, 0, b"a" * 1000) == OK
    assert app(m.c, 1000, b"a" * 25) == INVALID and app(m.c, 1000, b"a" * 24) == OK
    assert m.said(SPEAK, b"a")[0] == INVALID  # 1025 in all; INVALID empties
    assert app(m.c, 0, b"a" * 1000) == OK and m.said(SPEAK, b"a" * 25)[0] == INVALID


def test_append_splits_utf8(d):
    m = Meter(d)
    assert app(m.c, 0, b"caf\xc3") == OK and m.said(SPEAK, b"\xa9") == (OK, 5)


def test_speak_empty_payload(d):
    m = Meter(d)
    assert m.said(SPEAK)[0] == INVALID
    assert app(m.c, 0, b"Hello world") == OK and m.said(SPEAK) == (OK, 11)


def test_invalid_empties_pending(d):
    m = Meter(d)
    assert app(m.c, 0, b"\xc3") == OK and m.said(SPEAK, b"a")[0] == INVALID
    assert m.said(SPEAK, b"hi") == (OK, 2)


def test_pending_kept_on_full(tmp_path):
    d = start_daemon(tmp_path, pace=1)
    m = Meter(d)
    assert [m.c.req(SPEAK, b"a" * 4)[0] for _ in range(16)] == [OK] * 16
    assert app(m.c, 0, b"a") == OK and m.c.req(SPEAK, b"b")[0] == FULL
    other = Client(d.sock)
    assert other.req(STOP)[0] == OK
    wait_until(lambda: other.req(STATUS)[1][:2] == bytes([0, 0]), 1.0)
    assert m.said(SPEAK, b"b") == (OK, 2)


def test_empty_append_clears(d):
    m = Meter(d)
    assert app(m.c, 0, b"x") == OK and app(m.c, 0) == OK and m.said(SPEAK, b"y") == (OK, 1)


def test_own_stop_and_select_empty_pending(d):
    m = Meter(d)
    assert app(m.c, 0, b"x") == OK and m.c.req(STOP)[0] == OK and m.said(SPEAK, b"y") == (OK, 1)
    assert app(m.c, 0, b"x") == OK and m.c.req(SELECT, b"\x07")[0] == OK and m.said(SPEAK, b"y") == (OK, 1)


def test_other_stop_keeps_pending(d):
    m = Meter(d)
    assert app(m.c, 0, b"Hello ") == OK and Client(d.sock).req(STOP)[0] == OK
    assert m.said(SPEAK, b"world") == (OK, 11)


def test_bad_xor_keeps_pending(d):
    m = Meter(d)
    assert app(m.c, 0, b"Hello ") == OK
    f = bytearray(frame(SPEAK, b"world", 9))
    f[-1] ^= 0xFF
    assert m.c.raw(bytes(f))[0] == BADFRAME and m.said(SPEAK, b"world") == (OK, 11)


def test_append_then_phoneme(tmp_path):
    outs = []
    for name, pend, last in (("a", b"\x1b\x07", b"\x2d\x35"), ("b", b"", b"\x1b\x07\x2d\x35")):
        (tmp_path / name).mkdir()
        d = start_daemon(tmp_path / name)
        c = Client(d.sock)
        assert c.req(SELECT, b"\x03")[0] == OK
        if pend:
            assert app(c, 0, pend) == OK
        st, p = c.req(PHONEME, last)
        assert st == OK
        wait_done(c, p[0], 10.0)
        outs.append(samples(d.file_out))
    assert outs[0] and outs[0] == outs[1]


def test_speak_rejects_control_bytes(d):
    assert sel7(d).req(SPEAK, b"a\x0ab")[0] == INVALID


def test_param_reset_and_invalid(d):
    c = sel7(d)
    assert c.req(PARAM, b"\x03\x10")[0] == INVALID and c.req(PARAM, b"\x00\x00")[0] == OK
    assert c.req(PARAM, b"\x04\x10")[0] == INVALID


def test_bad_xor_keeps_connection(d):
    c = Client(d.sock)
    assert c.raw(bad_xor_frame())[0] == BADFRAME and c.req(HELLO, HELLO_REQ)[0] == OK


def test_slow_and_vanishing_clients(d):
    c = Client(d.sock)
    c.send_bytewise(frame(HELLO, HELLO_REQ), gap=0.01)
    assert c.read_reply()[0] == OK
    x = Client(d.sock)
    x.sock.send(frame(SPEAK, b"hello")[:4])
    assert Client(d.sock).req(HELLO, HELLO_REQ)[0] == OK  # a half frame does not hold up other clients
    x.sock.close()
    assert Client(d.sock).req(HELLO, HELLO_REQ)[0] == OK


def test_stale_and_live_socket(tmp_path):
    d = start_daemon(tmp_path)
    assert second_daemon_exit_code(tmp_path) != 0
    assert Client(d.sock).req(HELLO, HELLO_REQ)[0] == OK  # the refused start left the live daemon serving
    d.kill9()
    d2 = start_daemon(tmp_path)
    assert Client(d2.sock).req(HELLO, HELLO_REQ)[0] == OK


def test_speak_rejects_c1_controls(d):
    c = sel7(d)
    assert c.req(SPEAK, b"a\xc2\x85b")[0] == INVALID
    assert c.req(SPEAK, b"a\xc2\x9fb")[0] == INVALID
    assert c.req(SPEAK, b"a\xc2\xa0b")[0] == OK


def test_client_over_limit_is_closed(d):
    cs = []
    for _ in range(32):
        cs.append(Client(d.sock))
        assert cs[-1].req(HELLO, HELLO_REQ)[0] == OK  # accepted before the next connect, within the listen backlog
    x = Client(d.sock)
    assert x.is_closed_within(0.5) and d.log_has("refusing client")


def test_payload_on_bare_commands_invalid(d):
    c = Client(d.sock)
    for cmd in (STOP, STATUS, BYE):
        assert c.req(cmd, b"\x00") == (INVALID, b"")
    assert c.req(HELLO, HELLO_REQ)[0] == OK


def test_unknown_config_key_ignored(tmp_path):
    d = start_daemon(tmp_path, frobnicate=1)
    assert Client(d.sock).req(HELLO, HELLO_REQ)[0] == OK
    assert d.log_has("unknown setting frobnicate ignored")


def test_config_engine_unassigned_refused(tmp_path):
    # id 2 is unassigned: the daemon refuses it as the default engine, as it does 5
    for bad in (2, 5):
        with pytest.raises(RuntimeError, match="bad setting"):
            start_daemon(tmp_path, engine=bad)
    d = start_daemon(tmp_path, engine=4)
    assert d.session_dump(Client(d.sock))["engine"] == 4


def test_sigterm_removes_socket(d):
    assert os.path.exists(d.sock) and d.stop() == 0
    assert not os.path.exists(d.sock) and d.log_has("joshuad: stopped")


TEST_VOICES = ["voice%02d" % i for i in range(100)] + ["x" * 31]


def _stored(d):
    """Client A: engine 3 voice table, engine 7 voice b at speed 200, then DEFAULTS 1."""
    a = Client(d.sock)
    for cmd, p in ((SELECT, b"\x03"), (VOICE, b"table"), (SELECT, b"\x07"), (VOICE, b"b"),
                   (PARAM, bytes([PARAM_SPEED, 200]))):
        assert a.req(cmd, p)[0] == OK
    before = d.session_dump(a)
    assert a.req(DEFAULTS, b"\x01") == (OK, b"")
    assert d.session_dump(a) == before
    return a


def test_defaults_store_and_new_session(d):
    fresh = d.session_dump(Client(d.sock))
    _stored(d)
    b = Client(d.sock)
    got = d.session_dump(b)
    assert got["engine"] == 7 and got["voice"] == "b" and got["param"][PARAM_SPEED] == 200
    assert got != fresh
    assert b.req(SELECT, b"\x03")[0] == OK and d.session_dump(b)["voice"] == "table"


def test_defaults_reset(d):
    fresh = d.session_dump(Client(d.sock))
    a = _stored(d)
    assert a.req(DEFAULTS, b"\x00") == (OK, b"")
    assert d.session_dump(Client(d.sock)) == fresh


def test_defaults_bad_payload(d):
    fresh = d.session_dump(Client(d.sock))
    c = sel7(d)
    for p in (b"", b"\x02", b"\x01\x00"):
        assert c.req(DEFAULTS, p)[0] == INVALID
    assert d.session_dump(Client(d.sock)) == fresh


def test_list_pages(d):
    names, pages = list_all(sel7(d), 0)
    assert names == TEST_VOICES and len(pages) > 1
    assert all(len(p) <= 255 for p in pages)


def test_list_past_end(d):
    c = sel7(d)
    assert c.req(LIST, b"\x00\x65\x00") == (OK, b"\x00")
    assert c.req(LIST, b"\x00\xff\xff") == (OK, b"\x00")


def test_list_unknown_kind(d):
    c = sel7(d)
    assert c.req(LIST, b"\x01\x00\x00") == (OK, b"\x00")
    assert c.req(LIST, b"\x09\x00\x00") == (OK, b"\x00")


def test_list_bad_length(d):
    c = sel7(d)
    for p in (b"", b"\x00\x00", b"\x00\x00\x00\x00"):
        assert c.req(LIST, p) == (INVALID, b"")


def test_list_keeps_session(d):
    c = sel7(d)
    assert c.req(APPEND, b"\x00\x00ab")[0] == OK
    assert c.req(LIST, b"\x00\x00\x00")[0] == OK
    assert c.req(STATUS)[1][1] == 0
    assert c.req(SPEAK, b"")[0] == OK


def test_mark_idle(d):
    assert Client(d.sock).req(MARK) == (OK, IDLE_MARK)


def test_mark_with_payload_invalid(d):
    assert Client(d.sock).req(MARK, b"\x00") == (INVALID, b"")


def test_mark_other_engine_zero(tmp_path):
    d = start_daemon(tmp_path, pace=1)  # the test engine plays 0.1 s per byte in real time
    c = sel7(d)
    t = c.req(SPEAK, b"a" * 10)[1][0]
    wait_until(lambda: c.req(MARK)[1][4] == 1, 2.0)
    assert c.req(MARK) == (OK, bytes([t, 0, 0, 0, 1]))
    wait_done(c, t, 5)
    wait_until(lambda: c.req(MARK)[1] == IDLE_MARK, 1.0)


def test_mark_after_stop(tmp_path):
    d = start_daemon(tmp_path, pace=1)
    c = sel7(d)
    c.req(SPEAK, b"a" * 50)
    wait_until(lambda: c.req(MARK)[1][4] == 1, 2.0)
    assert c.req(STOP)[0] == OK
    assert c.req(MARK) == (OK, IDLE_MARK)
    t = c.req(SPEAK, b"a" * 10)[1][0]
    wait_until(lambda: c.req(MARK)[1] == bytes([t, 0, 0, 0, 1]), 2.0)


def test_mark_device_closed_between_jobs(tmp_path):
    d = start_daemon(tmp_path, pace=1, linger_ms=0)
    c = sel7(d)
    for i in range(2):
        t = c.req(SPEAK, b"a" * 3)[1][0]
        wait_until(lambda: c.req(MARK)[1] == bytes([t, 0, 0, 0, 1]), 2.0)
        wait_done(c, t, 5)
        wait_until(lambda: c.req(MARK)[1] == IDLE_MARK, 1.0)
        wait_until(lambda: d.log_text().count("audio closed") == i + 1, 2.0)
