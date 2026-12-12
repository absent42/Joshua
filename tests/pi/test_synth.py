# SPDX-License-Identifier: GPL-3.0-or-later
import time

from daemon import *  # noqa: F401,F403 - constants, helpers and the reap_daemons fixture

JOB_A = 4410  # frames from one payload byte: 800 samples at 8000 Hz


def test_sample_count(tmp_path):  # 3 bytes -> 2400 samples at 8000 Hz -> 13230 frames
    d = start_daemon(tmp_path)
    c = sel7(d)
    t = c.req(SPEAK, b"abc")[1][0]
    wait_done(c, t)
    assert abs(frames_in(d.file_out) - 13230) <= 2


def test_stereo_channels_equal(tmp_path):
    d = start_daemon(tmp_path)
    c = sel7(d)
    wait_done(c, c.req(SPEAK, b"ab")[1][0])
    s = samples(d.file_out)
    assert len(s) >= 2 * 2 * JOB_A - 4 and s[0::2] == s[1::2]


def test_volume_halves(tmp_path):
    d = start_daemon(tmp_path)
    c = sel7(d)
    assert c.req(PARAM, b"\x05\x80")[0] == OK
    wait_done(c, c.req(SPEAK, b"ab")[1][0])
    assert abs(peak(d.file_out) - 1000 * 128 // 255) <= 2


def test_stop_aborts_running_job(tmp_path):
    d = start_daemon(tmp_path, pace=1)
    c = sel7(d)
    c.req(SPEAK, b"a" * 1000)
    time.sleep(0.2)
    c.req(STOP)
    wait_until(lambda: c.req(STATUS)[1][0] == 0, 0.5)
    assert frames_in(d.file_out) < 44100


def test_job_uses_settings_at_accept_time(tmp_path):
    d = start_daemon(tmp_path)
    c = sel7(d)
    c.req(PARAM, b"\x05\xff")
    c.req(SPEAK, b"a")
    c.req(PARAM, b"\x05\x00")
    t = c.req(SPEAK, b"a")[1][0]
    wait_done(c, t)
    s = samples(d.file_out)[0::2]
    assert abs(len(s) - 2 * JOB_A) <= 2
    assert all(s[2:JOB_A - 2]) and not any(s[JOB_A + 2:])


def test_done_waits_for_playback(tmp_path):  # pace=1: the file backend writes in real time
    d = start_daemon(tmp_path, pace=1)
    c = sel7(d)
    t = c.req(SPEAK, b"abcde")[1][0]  # 0.5 s of audio, synthesised at once
    time.sleep(0.15)
    assert not ticket_done(c.req(STATUS)[1][4], t) and frames_in(d.file_out) < 22050
    wait_done(c, t, 2.0)
    n = frames_in(d.file_out)
    assert abs(n - 22050) <= 2
    time.sleep(0.2)
    assert frames_in(d.file_out) == n  # nothing written after done was reported


def test_aborted_job_counted_once(tmp_path):
    d = start_daemon(tmp_path, pace=1)
    c = sel7(d)
    before = c.req(STATUS)[1][4]
    c.req(SPEAK, b"a" * 100)  # 10 s of audio
    time.sleep(0.1)
    c.req(STOP)
    wait_until(lambda: c.req(STATUS)[1][:2] == bytes([0, 0]), 0.5)
    assert c.req(STATUS)[1][4] == (before + 1) & 0xFF
    time.sleep(0.2)
    assert c.req(STATUS)[1][4] == (before + 1) & 0xFF


def test_done_advances_when_device_fails(tmp_path):  # write fails after 4410 frames; the device is closed
    d = start_daemon(tmp_path, test_write_fail_after=4410)
    c = sel7(d)
    t1 = c.req(SPEAK, b"abcde")[1][0]
    t2 = c.req(SPEAK, b"abcde")[1][0]
    assert (t2 - t1) & 0xFF == 1
    wait_done(c, t2, 3.0)
    assert c.req(STATUS)[1][:2] == bytes([0, 0])


JOB_EVENTS = ["req", "synth", "pcm", "play", "end"]


def times(d):
    """The T lines of the daemon log as (ms, event, ticket), in file order."""
    out = []
    for line in d.log_text().splitlines():
        if line.startswith("T "):
            _, ms, ev, t = line.split()
            out.append((int(ms), ev, int(t)))
    return out


def events(d, ticket):
    return [(ms, ev) for ms, ev, t in times(d) if t == ticket]


def test_log_times_order(tmp_path):
    d = start_daemon(tmp_path, log_times=1)
    c = sel7(d)
    t = c.req(SPEAK, b"ab")[1][0]
    wait_done(c, t)
    got = events(d, t)
    assert [ev for _, ev in got] == JOB_EVENTS
    assert [ms for ms, _ in got] == sorted(ms for ms, _ in got)


def test_log_times_off_by_default(tmp_path):
    d = start_daemon(tmp_path)
    c = sel7(d)
    wait_done(c, c.req(SPEAK, b"ab")[1][0])
    assert d.log_has("audio open") and times(d) == []


def test_log_times_stop(tmp_path):
    d = start_daemon(tmp_path, pace=1, log_times=1)
    c = sel7(d)
    t = c.req(SPEAK, b"a" * 1000)[1][0]
    time.sleep(0.3)
    c.req(STOP)
    wait_until(lambda: c.req(STATUS)[1][:2] == bytes([0, 0]), 0.5)
    assert [ev for _, ev in events(d, t)] == ["req", "synth", "pcm", "play", "stop"]
    t2 = c.req(SPEAK, b"ab")[1][0]
    wait_done(c, t2, 3.0)
    assert [ev for _, ev in events(d, t2)] == JOB_EVENTS


def test_log_times_two_jobs(tmp_path):
    d = start_daemon(tmp_path, log_times=1)
    c = sel7(d)
    t1 = c.req(SPEAK, b"ab")[1][0]
    t2 = c.req(SPEAK, b"ab")[1][0]
    wait_done(c, t2)
    e1, e2 = dict((ev, ms) for ms, ev in events(d, t1)), dict((ev, ms) for ms, ev in events(d, t2))
    assert sorted(e1) == sorted(JOB_EVENTS) and sorted(e2) == sorted(JOB_EVENTS)
    assert e1["end"] <= e2["play"]


def test_log_times_req_counts_the_open(tmp_path):  # the request waits 600 ms for the device
    d = start_daemon(tmp_path, log_times=1, test_open_delay_ms=600)
    c = sel7(d)
    t = c.req(SPEAK, b"ab")[1][0]
    wait_done(c, t)
    e = dict((ev, ms) for ms, ev in events(d, t))
    assert e["play"] - e["req"] >= 550


def test_log_times_reload(tmp_path):
    d = start_daemon(tmp_path)
    d.reload(log_times=1)
    c = sel7(d)
    t = c.req(SPEAK, b"ab")[1][0]
    wait_done(c, t)
    assert [ev for _, ev in events(d, t)] == JOB_EVENTS


def test_full_counts_playing_jobs(tmp_path):  # pace=1: jobs are synthesised at once and wait in playback
    d = start_daemon(tmp_path, pace=1)
    c = sel7(d)
    sts = [c.req(SPEAK, b"ab")[0] for _ in range(17)]
    assert sts[:16] == [OK] * 16 and sts[16] == FULL


