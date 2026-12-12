/* SPDX-License-Identifier: GPL-3.0-or-later */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#include "client.h"
#include "frame.h"

#define DEFAULT_SOCKET "/run/joshua.sock"
#define SLOW_TIMEOUT_MS 1000
#define FAST_TIMEOUT_MS 500

static long now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000L + ts.tv_nsec / 1000000L;
}

int jc_connect(void)
{
    const char *path = getenv("JOSHUA_SOCK");
    struct sockaddr_un a;
    int fd;

    if (!path || !*path)
        path = DEFAULT_SOCKET;
    if (strlen(path) >= sizeof a.sun_path) {
        errno = ENAMETOOLONG;
        return -1;
    }
    fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0)
        return -1;
    memset(&a, 0, sizeof a);
    a.sun_family = AF_UNIX;
    strcpy(a.sun_path, path);
    if (connect(fd, (struct sockaddr *)&a, sizeof a) < 0) {
        int e = errno;
        close(fd);
        errno = e;
        return -1;
    }
    return fd;
}

static int send_all(int fd, const uint8_t *b, size_t n)
{
    while (n) {
        ssize_t w = send(fd, b, n, MSG_NOSIGNAL);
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

int jc_exchange(int fd, uint8_t cmd, const uint8_t *p, uint16_t len,
                uint8_t *status, uint8_t *rep, uint8_t *rep_len)
{
    static uint8_t seq;

    return jc_exchange_seq(fd, cmd, ++seq, p, len, status, rep, rep_len,
                           (cmd == JP_CMD_SPEAK || cmd == JP_CMD_PHONEME || cmd == JP_CMD_PIECE)
                               ? SLOW_TIMEOUT_MS : FAST_TIMEOUT_MS);
}

int jc_exchange_seq(int fd, uint8_t cmd, uint8_t seq, const uint8_t *p,
                    uint16_t len, uint8_t *status, uint8_t *rep,
                    uint8_t *rep_len, int timeout_ms)
{
    static uint8_t buf[JP_MAX_REQ_PAYLOAD + 6];
    static jp_parser parser;
    long deadline;

    if (len > JP_MAX_REQ_PAYLOAD)
        return -1;
    if (send_all(fd, buf, jp_encode_req(buf, cmd, seq, p, len)) < 0)
        return -1;

    deadline = now_ms() + timeout_ms;
    jp_parser_init(&parser, JP_SYNC_REP);
    for (;;) {
        struct pollfd pf = { fd, POLLIN, 0 };
        uint8_t in[64];
        long left = deadline - now_ms();
        ssize_t n;
        int r;

        if (left <= 0)
            return -1;
        r = poll(&pf, 1, (int)left);
        if (r < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        if (r == 0)
            return -1;
        n = recv(fd, in, sizeof in, 0);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            return -1;
        for (ssize_t i = 0; i < n; i++) {
            jp_result res = jp_parser_feed(&parser, in[i]);
            if (res == JP_NEED_MORE)
                continue;
            if (res != JP_FRAME || parser.cmd != cmd || parser.seq != seq)
                return -1;
            *status = parser.status;
            *rep_len = (uint8_t)parser.len;
            if (parser.len)
                memcpy(rep, parser.payload, parser.len);
            return 0;
        }
    }
}
