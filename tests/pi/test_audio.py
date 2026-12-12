# SPDX-License-Identifier: GPL-3.0-or-later
import time

from daemon import *  # noqa: F401,F403 - constants, helpers and the reap_daemons fixture


def test_busy(tmp_path):
    d = start_daemon(tmp_path, test_open_errno=16)
    assert sel7(d).req(SPEAK, b"a")[0] == AUDIOBUSY


def test_error(tmp_path):
    d = start_daemon(tmp_path, test_open_errno=2)
    c = sel7(d)
    assert c.req(SPEAK, b"a")[0] == AUDIOERR and c.req(STATUS)[1][1] == 0


def test_late(tmp_path):
    d = start_daemon(tmp_path, test_open_delay_ms=1200)
    c = sel7(d)
    t = time.monotonic()
    assert c.req(SPEAK, b"a")[0] == AUDIOLATE and 0.6 < time.monotonic() - t < 0.95
    time.sleep(0.6)
    assert c.req(SPEAK, b"a")[0] == OK  # the late open succeeded


def test_stop_answered_during_open(tmp_path):
    d = start_daemon(tmp_path, test_open_delay_ms=600)
    a, b = sel7(d), Client(d.sock)
    a.send(frame(SPEAK, b"a"))
    t = time.monotonic()
    assert b.req(STOP)[0] == OK and time.monotonic() - t < 0.2
    assert a.read_reply()[0] == OK  # the open succeeds within the limit


def test_stop_cancels_parked_speak(tmp_path):
    d = start_daemon(tmp_path, test_open_delay_ms=400)
    a, b = sel7(d), Client(d.sock)
    done0 = b.req(STATUS)[1][4]
    a.send(frame(SPEAK, b"a"))
    time.sleep(0.1)  # a is parked on the open
    assert b.req(STOP)[0] == OK
    st, p = a.read_reply()
    assert st == OK and len(p) == 1
    time.sleep(0.3)  # a pushed job would be written in this time
    assert frames_in(d.file_out) == 0
    s = b.req(STATUS)[1]
    assert s[1] == 0 and s[4] == (done0 + 1) & 0xFF == p[0]


def test_retry_after_busy_keeps_no_state(tmp_path):
    d = start_daemon(tmp_path, test_open_errno=16)
    c = sel7(d)
    assert c.req(SPEAK, b"a")[0] == AUDIOBUSY
    d.reload(test_open_errno=0)
    st, p = c.req(SPEAK, b"a")
    assert st == OK and p[0] == 1  # the refused job was never accepted


def test_linger_then_close(tmp_path):
    d = start_daemon(tmp_path, linger_ms=300)
    assert sel7(d).req(SPEAK, b"a")[0] == OK
    time.sleep(0.2)
    assert not d.log_has("audio closed")  # lingers 300 ms after the job
    wait_until(lambda: d.log_has("audio closed"), 2.0)


def test_open_device_is_kept_fed_while_nothing_plays(tmp_path):
    # An open device with nothing written underruns, heard as a click when speech ends.
    d = start_daemon(tmp_path, linger_ms=400)
    c = sel7(d)
    wait_done(c, c.req(SPEAK, b"a")[1][0], 5)
    n = frames_in(d.file_out)
    wait_until(lambda: d.log_has("audio closed"), 2.0)
    log = d.log_text()
    feeds = log.count("JOSHUA_TEST audio idle feed")
    assert feeds >= 10                      # every 20 ms or sooner through the 400 ms
    assert log.rindex("JOSHUA_TEST audio idle feed") < log.index("audio closed")
    assert frames_in(d.file_out) == n       # the file backend has nothing to keep fed
