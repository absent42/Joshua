/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Host backend: appends raw S16LE stereo frames to file_out, or discards
   them when file_out is empty. With pace non-zero, writes return at the
   rate the frames would play. */
#define _POSIX_C_SOURCE 200809L
#include "audio.h"

#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>

static int fd = -1; /* -1: discard */
static int pace;
static int due_set;
static struct timespec due; /* when the frames written so far finish playing */
#ifdef JOSHUA_TEST
static long long fail_after, written;
#endif

static void sleep_ms(int ms)
{
    struct timespec t = { ms / 1000, (ms % 1000) * 1000000L };
    while (nanosleep(&t, &t) && errno == EINTR)
        ;
}

static int f_open(const config *c)
{
#ifdef JOSHUA_TEST
    if (c->test_open_delay_ms)
        sleep_ms(c->test_open_delay_ms);
    if (c->test_open_errno)
        return -c->test_open_errno;
    fail_after = c->test_write_fail_after;
    written = 0;
#endif
    pace = c->pace;
    due_set = 0;
    fd = -1;
    if (c->file_out[0]) {
        fd = open(c->file_out, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
        if (fd < 0)
            return -errno;
    }
    return 0;
}

static int write_all(const void *p, size_t n)
{
    const char *b = p;
    while (n) {
        ssize_t r = write(fd, b, n);
        if (r < 0) {
            if (errno == EINTR)
                continue;
            return -errno;
        }
        b += r;
        n -= (size_t)r;
    }
    return 0;
}

static void pace_frames(size_t frames)
{
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    if (!due_set || due.tv_sec < now.tv_sec ||
        (due.tv_sec == now.tv_sec && due.tv_nsec < now.tv_nsec)) {
        due = now; /* idle or behind: restart from now */
        due_set = 1;
    }
    long long ns = (long long)frames * 1000000000LL / AUDIO_RATE + due.tv_nsec;
    due.tv_sec += (time_t)(ns / 1000000000LL);
    due.tv_nsec = (long)(ns % 1000000000LL);
    while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &due, NULL) == EINTR)
        ;
}

static int f_write(const int16_t *stereo, size_t frames)
{
    const size_t frame_bytes = AUDIO_CHANNELS * sizeof *stereo;
    int rc;
#ifdef JOSHUA_TEST
    if (fail_after > 0 && written + (long long)frames > fail_after) {
        size_t ok = written < fail_after ? (size_t)(fail_after - written) : 0;
        written = fail_after;
        if (ok && fd >= 0)
            write_all(stereo, ok * frame_bytes);
        return -EIO;
    }
    written += (long long)frames;
#endif
    if (fd >= 0 && (rc = write_all(stereo, frames * frame_bytes)))
        return rc;
    if (pace)
        pace_frames(frames);
    return 0;
}

static void f_drop(void)
{
    due_set = 0;
}

static void f_close(void)
{
    if (fd >= 0)
        close(fd);
    fd = -1;
}

static void f_idle(void)
{
#ifdef JOSHUA_TEST
    fprintf(stderr, "JOSHUA_TEST audio idle feed\n");
#endif
}

/* No delay: a paced write returns once its frames have played, and an
   unpaced one plays nothing. */
const audio_backend audio_file = { f_open, f_write, f_drop, f_close, f_idle, NULL };
