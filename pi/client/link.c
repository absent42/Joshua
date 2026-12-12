/* SPDX-License-Identifier: GPL-3.0-or-later */
#define _POSIX_C_SOURCE 200809L
#define _DEFAULT_SOURCE /* cfmakeraw */
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <string.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#include "client.h"
#include "frame.h"

#define GAP_MS 250   /* max gap between bytes of one frame; discard quiet time */
#define DRAIN_MAX_MS 2000 /* overall bound on the drain, however long input keeps arriving */
#define HDR_LEN 5    /* SYNC CMD SEQ LEN lo LEN hi */
/* Daemon reply waits in ms. FAST and SLOW sit below the library's shortest
 * reply waits (about 215 and 860 ms, turbo at a 33 MHz master clock), so
 * NODAEMON arrives first, and SLOW above the daemon's 750 ms SPEAK reply hold. */
#define START_TIMEOUT_MS 500
#define FAST_TIMEOUT_MS 150
#define SLOW_TIMEOUT_MS 800
/* The library sends a frame as soon as it has the HELLO: with none in this
 * time nothing is listening, so give the console back. */
#define FIRST_FRAME_MS 5000
/* Idle limit reached while speech plays: ask the daemon again this often. */
#define SPEAKING_POLL_MS 250

/* The link's own HELLO: protocol, client kind, package version. */
static const uint8_t HELLO_REQ[JP_HELLO_REQ_LEN] = {
    JP_PROTO_VERSION, JP_CLIENT_LINK, JOSHUA_VERSION_MAJOR, JOSHUA_VERSION_MINOR
};

static struct termios saved;
static volatile sig_atomic_t have_saved;

static long now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000L + ts.tv_nsec / 1000000L;
}

/* Still in raw mode: read and drop input until none arrives for GAP_MS,
 * then restore, discarding anything unread. Async-signal-safe. */
static void drain_and_restore(void)
{
    uint8_t junk[256];
    long last = now_ms();
    long end = last + DRAIN_MAX_MS;

    for (;;) {
        struct pollfd pf = { 0, POLLIN, 0 };
        long left = last + GAP_MS - now_ms();
        long cap = end - now_ms();
        ssize_t n;
        int r;

        if (left > cap)
            left = cap;
        if (left <= 0)
            break;
        r = poll(&pf, 1, (int)left);
        if (r < 0 && errno == EINTR)
            continue;
        if (r <= 0)
            break;
        n = read(0, junk, sizeof junk);
        if (n < 0 && (errno == EINTR || errno == EAGAIN))
            continue;
        if (n <= 0)
            break;
        last = now_ms();
    }
    if (have_saved)
        tcsetattr(0, TCSAFLUSH, &saved);
}

static void on_signal(int sig)
{
    drain_and_restore();
    _exit(128 + sig);
}

/* 0, or -1 if raw mode did not take effect. */
static int setup(void)
{
    static const int SIGS[] = { SIGTERM, SIGHUP, SIGINT, SIGQUIT };
    struct sigaction sa;
    struct termios raw, got;

    memset(&sa, 0, sizeof sa);
    sigemptyset(&sa.sa_mask);
    sa.sa_handler = SIG_IGN;
    sigaction(SIGPIPE, &sa, NULL);

    /* stdin may not be a terminal: then run without termios handling. */
    if (tcgetattr(0, &saved) == 0)
        have_saved = 1;
    /* One handler at a time: block the others while it drains. */
    for (size_t i = 0; i < sizeof SIGS / sizeof SIGS[0]; i++)
        sigaddset(&sa.sa_mask, SIGS[i]);
    sa.sa_handler = on_signal;
    for (size_t i = 0; i < sizeof SIGS / sizeof SIGS[0]; i++)
        sigaction(SIGS[i], &sa, NULL);
    if (!have_saved)
        return 0;
    raw = saved;
    cfmakeraw(&raw);
    raw.c_iflag &= ~(tcflag_t)IXOFF; /* cfmakeraw leaves input flow control on */
    /* tcsetattr succeeds if any change took: read back the flags that matter. */
    if (tcsetattr(0, TCSANOW, &raw) || tcgetattr(0, &got) ||
        (got.c_iflag & (IGNBRK | BRKINT | PARMRK | ISTRIP | INLCR | IGNCR | ICRNL | IXON | IXOFF)) ||
        (got.c_oflag & OPOST) || (got.c_lflag & (ECHO | ECHONL | ICANON | ISIG | IEXTEN)) ||
        (got.c_cflag & (CSIZE | PARENB)) != CS8 || got.c_cc[VMIN] != raw.c_cc[VMIN] ||
        got.c_cc[VTIME] != raw.c_cc[VTIME])
        return -1;
    return 0;
}

static int finish(int rc)
{
    if (have_saved)
        tcsetattr(0, TCSADRAIN, &saved);
    return rc;
}

static int write_all(const uint8_t *b, size_t n)
{
    while (n) {
        ssize_t w = write(1, b, n);
        if (w < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        b += w;
        n -= (size_t)w;
    }
    return 0;
}

static int reply(uint8_t cmd, uint8_t seq, uint8_t st, const uint8_t *p,
                 uint8_t len)
{
    uint8_t out[JP_MAX_REP_PAYLOAD + 6];
    return write_all(out, jp_encode_rep(out, cmd, seq, st, p, len));
}

/* 1 while the daemon has speech queued or playing (STATUS byte 0), 0 when
 * quiet, -1 if it does not answer. */
static int speaking(int fd)
{
    uint8_t st, rep[JP_MAX_REP_PAYLOAD], len = 0;

    if (jc_exchange_seq(fd, JP_CMD_STATUS, 0, NULL, 0, &st, rep, &len, FAST_TIMEOUT_MS) < 0 ||
        st != JP_ST_OK || len < 1)
        return -1;
    return rep[0] != 0;
}

/* Protocol violation: swallow the rest of the line, then exit 2. */
static int discard(void)
{
    drain_and_restore();
    return 2;
}

int jc_link(int idle_s)
{
    static jp_parser p;
    uint8_t in[JP_MAX_REQ_PAYLOAD + 6];
    uint8_t rep[JP_MAX_REP_PAYLOAD], rep_len = 0, st = 0;
    size_t pos = 0; /* bytes of the current frame read so far */
    long last = 0;  /* time the last byte of the current frame was read */
    long first_by;  /* a first frame must be complete by then; 0 once one is */
    long replied = 0; /* time the idle limit runs from */
    int heard = 0;    /* speech was playing when the limit was last reached */
    int fd;

    if (setup()) {
        reply(JP_CMD_HELLO, 0, JP_ST_NODAEMON, NULL, 0);
        return finish(1);
    }
    fd = jc_connect();
    if (fd < 0 || jc_exchange_seq(fd, JP_CMD_HELLO, 0, HELLO_REQ, JP_HELLO_REQ_LEN, &st, rep,
                                  &rep_len, START_TIMEOUT_MS) < 0) {
        reply(JP_CMD_HELLO, 0, JP_ST_NODAEMON, NULL, 0);
        return finish(1);
    }
    if (reply(JP_CMD_HELLO, 0, st, rep, rep_len) < 0)
        return finish(1);

    first_by = now_ms() + FIRST_FRAME_MS;
    jp_parser_init(&p, JP_SYNC_REQ);
    jp_parser_escaped(&p, 1);
    for (;;) {
        struct pollfd pf = { 0, POLLIN, 0 };
        /* Never read past the current frame: later bytes stay in the kernel.
           pos counts decoded bytes, and each takes at least one on the wire. */
        size_t want = pos < HDR_LEN ? HDR_LEN - pos : HDR_LEN + 1 + (size_t)p.len - pos;
        int timeout = -1;
        int idle = 0; /* the timeout in force is the idle limit */
        ssize_t n;
        int r;

        if (pos) {
            long left = last + GAP_MS - now_ms();
            if (left <= 0)
                return discard();
            timeout = (int)left;
        }
        if (first_by) {
            long left = first_by - now_ms();
            if (left <= 0)
                return discard();
            if (timeout < 0 || left < timeout)
                timeout = (int)left;
        } else if (!pos && idle_s > 0) {
            /* Between frames: the limit runs from the last reply, or from
               the end of the speech playing when it was reached. */
            long left = replied + idle_s * 1000L - now_ms();
            if (left <= 0) {
                int s = speaking(fd);

                if (s < 0)
                    return finish(1);
                if (s) {
                    heard = 1;
                    replied = now_ms() - idle_s * 1000L + SPEAKING_POLL_MS;
                } else if (heard) {
                    heard = 0;
                    replied = now_ms();
                } else {
                    return finish(0);
                }
                continue;
            }
            timeout = (int)left;
            idle = 1;
        }
        r = poll(&pf, 1, timeout);
        if (r < 0) {
            if (errno == EINTR)
                continue;
            return pos ? discard() : finish(0);
        }
        if (r == 0) {
            if (idle)
                continue; /* the limit is checked at the top */
            return discard();
        }
        n = read(0, in, want);
        if (n < 0 && (errno == EINTR || errno == EAGAIN))
            continue;
        if (n <= 0)
            return pos ? discard() : finish(0);
        last = now_ms();

        for (ssize_t i = 0; i < n; i++) {
            jp_result res = jp_parser_feed(&p, in[i]);

            if (res == JP_NEED_MORE) {
                if (!p.in_esc)
                    pos++;
                continue;
            }
            pos = 0;
            if (res == JP_VIOLATION)
                return discard();
            first_by = 0;
            if (res == JP_BAD_XOR) {
                if (reply(p.cmd, p.seq, JP_ST_BADFRAME, NULL, 0) < 0)
                    return finish(1);
                replied = now_ms();
                heard = 0;
                continue;
            }
            if (p.cmd == JP_CMD_BYE) {
                reply(JP_CMD_BYE, p.seq, JP_ST_OK, NULL, 0);
                return finish(0);
            }
            if (jc_exchange_seq(fd, p.cmd, p.seq, p.payload, p.len, &st, rep, &rep_len,
                                (p.cmd == JP_CMD_SPEAK || p.cmd == JP_CMD_PHONEME ||
                                 p.cmd == JP_CMD_PIECE)
                                    ? SLOW_TIMEOUT_MS : FAST_TIMEOUT_MS) < 0) {
                reply(p.cmd, p.seq, JP_ST_NODAEMON, NULL, 0);
                return finish(1);
            }
            if (reply(p.cmd, p.seq, st, rep, rep_len) < 0)
                return finish(1);
            replied = now_ms();
            heard = 0;
        }
    }
}
