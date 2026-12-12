/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Page scan, step checks and file placing for jspi. */
#define _DEFAULT_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "crc16.h"
#include "jspi_proto.h"
#include "link.h"
#include "recv.h"

#define PAGES 224
#define RAM_PAGE_BASE 0x040000u
#define RAM_PAGE_SIZE 0x2000u
#define SCAN_SLEEP_MS 20
#define POLL_MS 1
#define GIVE_UP_MS 2000
#define REREAD_HZ 1000000u
#define REREADS 2
#define ANSWER_TRIES 3
#define SETTLE_READS 2
#define ECHO_READS 3
#define NAME_LEN_MAX 255
#define PART "/ram/jspi.part"
#define TMP_DIR "/ram/jspi.dir"
#define LOG_NAME "/ram/jspi.log"

static const struct recv_cfg *cfg;
static int lock_fd = -1;
static uint8_t blk[JS_BLOCK_MAX];

/* The file of the session being served. */
static struct {
    int fd;
    int dead; /* a data step failed: all but abandon fail */
    char name[NAME_LEN_MAX + 1];
    char target[PATH_MAX];
    uint32_t flen, written;
    long long t0;
    uint32_t hz; /* clock of the last good block read */
    int rereads;
} f = { .fd = -1 };

static long long now_ms(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long long)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static void sleep_ms(long ms)
{
    struct timespec ts = { ms / 1000, (ms % 1000) * 1000000L };

    while (nanosleep(&ts, &ts) < 0 && errno == EINTR)
        ;
}

static void jlog(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void jlog(const char *fmt, ...)
{
    va_list ap;

    if (!cfg->log)
        return;
    va_start(ap, fmt);
    vfprintf(cfg->log, fmt, ap);
    va_end(ap);
    fputc('\n', cfg->log);
    fflush(cfg->log);
}

static uint16_t get16(const uint8_t *p)
{
    return (uint16_t)(p[0] | p[1] << 8);
}

static uint32_t page_addr(int p)
{
    return RAM_PAGE_BASE + (uint32_t)p * RAM_PAGE_SIZE;
}

/* Magic and a good header CRC. */
static int hdr_good(const uint8_t *h)
{
    return memcmp(h, JS_MAGIC, 8) == 0 &&
           crc16(0xFFFF, h + JS_OFF_SESSION, JS_OFF_ECHO - JS_OFF_SESSION) == get16(h + JS_OFF_HCRC);
}

/* ROOT in front of rel; -1 when too long. */
static int root_path(char *out, const char *rel)
{
    int k = snprintf(out, PATH_MAX, "%s%s", cfg->root, rel);

    return k < 0 || k >= PATH_MAX ? -1 : 0;
}

static void drop_part(void)
{
    char part[PATH_MAX];

    if (f.fd >= 0)
        close(f.fd);
    f.fd = -1;
    if (root_path(part, PART) == 0)
        unlink(part);
}

/* Empties and removes a folder of plain files; quiet when it is not there. */
static void remove_dir(const char *path)
{
    char child[PATH_MAX];
    struct dirent *e;
    DIR *d = opendir(path);

    if (!d)
        return;
    while ((e = readdir(d)) != NULL) {
        if (strcmp(e->d_name, ".") == 0 || strcmp(e->d_name, "..") == 0)
            continue;
        if (snprintf(child, sizeof child, "%s/%s", path, e->d_name) < (int)sizeof child)
            unlink(child);
    }
    closedir(d);
    rmdir(path);
}

static int fin_step(uint8_t step)
{
    return step == JS_STEP_END || step == JS_STEP_ABANDON;
}

/* Good header of step seq of session sess. */
static int holds(const uint8_t *h, uint16_t sess, uint8_t seq)
{
    return hdr_good(h) && get16(h + JS_OFF_SESSION) == sess && h[JS_OFF_SEQ] == seq;
}

/* Reads the header into h after a failed answer write. 1: it still holds seq;
 * 0: the sender took the answer and published its next step; -1: neither. A
 * step that is not end or abandon gets SETTLE_READS more reads POLL_MS apart
 * before -1, as the header may be mid-write. */
static int reread(int p, uint8_t *h, uint16_t sess, uint8_t seq, int fin)
{
    for (int k = 0;; k++) {
        if (link_read(LINK_HZ, page_addr(p), h, JS_HDR) == 0 && hdr_good(h) &&
            get16(h + JS_OFF_SESSION) == sess) {
            if (h[JS_OFF_SEQ] == seq)
                return 1;
            if (h[JS_OFF_STEP] != JS_STEP_HELLO)
                return 0;
        }
        if (fin || k == SETTLE_READS)
            return -1;
        sleep_ms(POLL_MS);
    }
}

/* Answer bytes e that are neither zero nor the answer b. */
static int stale(const uint8_t *e, const uint8_t *b)
{
    static const uint8_t zero[4];

    return memcmp(e, zero, 4) != 0 && memcmp(e, b, 4) != 0;
}

/* Reads the 4 bytes at a until two reads in a row agree; e holds the first
 * reading on entry and the agreed one on return. -1 when none agree. */
static int echo_settled(uint32_t a, uint8_t *e)
{
    uint8_t n[4];

    for (int k = 0; k < ECHO_READS; k++) {
        if (link_read(LINK_HZ, a, n, 4) < 0)
            return -1;
        if (memcmp(n, e, 4) == 0)
            return 0;
        memcpy(e, n, 4);
    }
    return -1;
}

/* Writes {session, seq, ans} at bytes 20-23; hdr is the header just read and
 * holds seq. Bytes 20-23 are read until two reads in a row agree. Neither zero
 * nor the answer: zeroed first, so a stale non-zero byte 23 is never seen beside
 * the new seq. The answer already: nothing is written. A single misread never clears a
 * landed answer or skips a clear. After a failed write the writes repeat only
 * while the header still holds seq. 0: landed, or taken by the sender; 1: the
 * header no longer holds the step; -1: not landed. */
static int answer(int p, const uint8_t *hdr, uint16_t sess, uint8_t seq, uint8_t ans)
{
    static const uint8_t zero[4];
    const uint8_t b[4] = { (uint8_t)sess, (uint8_t)(sess >> 8), seq, ans };
    const uint32_t a = page_addr(p) + JS_OFF_ECHO;
    const int fin = fin_step(hdr[JS_OFF_STEP]);
    uint8_t h[JS_HDR];

    memcpy(h, hdr, JS_HDR);
    for (int i = 0; i < ANSWER_TRIES; i++) {
        uint8_t *e = h + JS_OFF_ECHO;
        int r;

        /* No two reads agree: no write this try. */
        if (echo_settled(a, e) == 0) {
            if (memcmp(e, b, 4) == 0)
                return 0;
            if ((!stale(e, b) || link_write4(a, zero) == 0) && link_write4(a, b) == 0)
                return 0;
        }
        r = reread(p, h, sess, seq, fin);
        if (r < 1)
            return r == 0 ? 0 : 1;
    }
    return -1;
}

/* Reads the block into blk and checks it against bcrc; the second and third
 * reads at REREAD_HZ. */
static int read_block(int p, size_t len, uint16_t bcrc)
{
    uint32_t hz = LINK_HZ;

    for (int i = 0;; i++) {
        if (link_read(hz, page_addr(p) + JS_HDR, blk, len) == 0 && crc16(0xFFFF, blk, len) == bcrc) {
            f.hz = hz;
            return 0;
        }
        if (i == REREADS)
            return -1;
        hz = REREAD_HZ;
        f.rereads++;
        jlog("re-read page %d at %u Hz", p, hz);
    }
}

static int write_all(int fd, const uint8_t *b, size_t n)
{
    while (n) {
        ssize_t k = write(fd, b, n);

        if (k < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        b += k;
        n -= (size_t)k;
    }
    return 0;
}

/* Under /ram/, no ".", ".." or empty part, not ending in '/', not one of the
 * receiver's own names. */
static int name_ok(const char *n)
{
    static const char *const own[] = { PART, LOG_NAME, TMP_DIR };
    const char *s = n;

    if (strncmp(n, "/ram/", 5) != 0 || n[strlen(n) - 1] == '/')
        return 0;
    for (size_t i = 0; i < sizeof own / sizeof own[0]; i++)
        if (strcmp(n, own[i]) == 0)
            return 0;
    if (strncmp(n, TMP_DIR "/", sizeof TMP_DIR) == 0)
        return 0;
    while (*s) {
        size_t k = strcspn(s, "/");

        /* The empty part before "ram" is the only one allowed. */
        if ((k == 0 && s != n) || (k == 1 && s[0] == '.') || (k == 2 && s[0] == '.' && s[1] == '.'))
            return 0;
        s += k;
        if (*s)
            s++;
    }
    return 1;
}

static uint8_t step_name(int p, size_t len, uint16_t bcrc, uint32_t flen)
{
    char part[PATH_MAX];

    if (f.fd >= 0)
        drop_part();
    f.written = 0;
    if (len == 0 || len > NAME_LEN_MAX || read_block(p, len, bcrc) < 0 || memchr(blk, 0, len))
        return JS_ANS_FAILED;
    /* The file's log line counts from here: the name read is left out. */
    f.rereads = 0;
    f.hz = 0;
    f.t0 = now_ms();
    memcpy(f.name, blk, len);
    f.name[len] = 0;
    if (!name_ok(f.name) || root_path(f.target, f.name) < 0 || root_path(part, PART) < 0) {
        jlog("name refused %s", f.name);
        return JS_ANS_FAILED;
    }
    f.fd = open(part, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (f.fd < 0) {
        jlog("open failed %s", part);
        return JS_ANS_FAILED;
    }
    f.flen = flen;
    return JS_ANS_GOOD;
}

static uint8_t step_data(int p, size_t len, uint16_t bcrc)
{
    if (f.fd < 0 || len > JS_BLOCK_MAX)
        goto fail;
    if (read_block(p, len, bcrc) < 0) {
        jlog("bad block %s", f.name);
        goto fail;
    }
    if (write_all(f.fd, blk, len) < 0) {
        jlog("write failed %s", f.name);
        goto fail;
    }
    f.written += (uint32_t)len;
    return JS_ANS_GOOD;
fail:
    drop_part();
    f.dead = 1;
    return JS_ANS_FAILED;
}

/* Renames the part file to the target. When the target's folder is missing, the
 * file goes into TMP_DIR first and TMP_DIR is renamed to that folder. */
static int place(void)
{
    char part[PATH_MAX], dir[PATH_MAX], tmp[PATH_MAX], moved[PATH_MAX];
    struct stat st;
    char *base;

    if (root_path(part, PART) < 0 || root_path(tmp, TMP_DIR) < 0)
        return -1;
    memcpy(dir, f.target, sizeof dir);
    base = strrchr(dir, '/');
    *base++ = 0;
    if (stat(dir, &st) == 0 && S_ISDIR(st.st_mode))
        return rename(part, f.target);
    if (snprintf(moved, sizeof moved, "%s/%s", tmp, base) >= (int)sizeof moved)
        return -1;
    remove_dir(tmp);
    if (mkdir(tmp, 0755) < 0)
        return -1;
    if (rename(part, moved) == 0 && rename(tmp, dir) == 0)
        return 0;
    unlink(moved);
    rmdir(tmp);
    return -1;
}

static uint8_t step_end(void)
{
    int r;

    if (f.fd < 0)
        return JS_ANS_FAILED;
    if (f.written != f.flen) {
        jlog("length %u not %u %s", f.written, f.flen, f.name);
        drop_part();
        return JS_ANS_FAILED;
    }
    r = close(f.fd);
    f.fd = -1;
    if (r < 0 || place() < 0) {
        jlog("place failed %s", f.name);
        drop_part();
        return JS_ANS_FAILED;
    }
    jlog("%s %u bytes %.2f s %u Hz rereads %d", f.name, f.written,
         (double)(now_ms() - f.t0) / 1000.0, f.hz, f.rereads);
    return JS_ANS_GOOD;
}

static uint8_t act(int p, const uint8_t *h)
{
    uint8_t step = h[JS_OFF_STEP];
    size_t len = get16(h + JS_OFF_LEN);
    uint16_t bcrc = get16(h + JS_OFF_BCRC);
    uint32_t flen = h[JS_OFF_FLEN] | (uint32_t)h[JS_OFF_FLEN + 1] << 8 |
                    (uint32_t)h[JS_OFF_FLEN + 2] << 16 | (uint32_t)h[JS_OFF_FLEN + 3] << 24;

    if (step == JS_STEP_ABANDON) {
        drop_part();
        return JS_ANS_GOOD;
    }
    if (f.dead)
        return JS_ANS_FAILED;
    switch (step) {
    case JS_STEP_NAME: return step_name(p, len, bcrc, flen);
    case JS_STEP_DATA: return step_data(p, len, bcrc);
    case JS_STEP_END: return step_end();
    default: return JS_ANS_FAILED;
    }
}

/* Serves page p after its hello (sess, seq) was answered, until end or abandon
 * is answered or leaves the header, another session, any later hello, or
 * GIVE_UP_MS with no new step and no tick change. Returns the last tick seen. */
static int serve(int p, uint16_t sess, uint8_t seq, uint8_t tick)
{
    uint8_t h[JS_HDR], step = JS_STEP_HELLO, ans = JS_ANS_GOOD;
    long long seen = now_ms();
    int landed = 1; /* the answer for seq read back or was taken */
    int bad = 0;    /* header reads in a row that were not good */
    int r;

    f.fd = -1;
    f.dead = 0;
    f.name[0] = 0;
    for (;;) {
        if (now_ms() - seen >= GIVE_UP_MS) {
            jlog("gave up page %d", p);
            break;
        }
        if (link_read(LINK_HZ, page_addr(p), h, JS_HDR) < 0 || !hdr_good(h)) {
            /* After end or abandon a header that stays bad is the sender's exit. */
            if (fin_step(step) && ++bad > SETTLE_READS)
                break;
            sleep_ms(POLL_MS);
            continue;
        }
        bad = 0;
        if (h[JS_OFF_TICK] != tick) {
            tick = h[JS_OFF_TICK];
            seen = now_ms();
        }
        if (get16(h + JS_OFF_SESSION) != sess)
            break;
        /* Any hello but the one served is a new sender's, left to the scan. */
        if (h[JS_OFF_STEP] == JS_STEP_HELLO && (step != JS_STEP_HELLO || h[JS_OFF_SEQ] != seq))
            break;
        if (h[JS_OFF_SEQ] == seq) {
            /* An unlanded answer is written again; the step is not acted on twice. */
            const uint8_t b[4] = { (uint8_t)sess, (uint8_t)(sess >> 8), seq, ans };

            r = landed || memcmp(h + JS_OFF_ECHO, b, 4) == 0 ? 0 : answer(p, h, sess, seq, ans);
            landed = r == 0;
            if (r >= 0 && fin_step(step))
                break;
            sleep_ms(POLL_MS);
            continue;
        }
        step = h[JS_OFF_STEP];
        seq = h[JS_OFF_SEQ];
        ans = act(p, h);
        seen = now_ms();
        /* The answer goes out only while the header still holds the step. */
        if (link_read(LINK_HZ, page_addr(p), h, JS_HDR) < 0 || !holds(h, sess, seq)) {
            landed = 0;
            jlog("step left page %d seq %u", p, seq);
            continue;
        }
        r = answer(p, h, sess, seq, ans);
        landed = r == 0;
        if (r < 0)
            jlog("answer not landed page %d seq %u", p, seq);
        if (r >= 0 && fin_step(step))
            break;
    }
    drop_part();
    return tick;
}

/* Non-blocking flock on nextspi.lock; logs once per hello while held. */
static int lock_take(int p, const uint8_t *h)
{
    static uint32_t noted = UINT32_MAX;
    uint32_t key = (uint32_t)p << 24 | (uint32_t)get16(h + JS_OFF_SESSION) << 8 | h[JS_OFF_SEQ];
    char name[PATH_MAX];

    if (lock_fd < 0 && snprintf(name, sizeof name, "%s/nextspi.lock", cfg->lockdir) < (int)sizeof name)
        lock_fd = open(name, O_RDWR | O_CREAT | O_CLOEXEC, 0644);
    if (lock_fd >= 0 && flock(lock_fd, LOCK_EX | LOCK_NB) == 0) {
        noted = UINT32_MAX;
        return 1;
    }
    if (key != noted)
        jlog(lock_fd < 0 ? "no spi lock page %d" : "lock held page %d", p);
    noted = key;
    return 0;
}

static int skipped(int p)
{
    return p == 10 || p == 11 || p == 14;
}

int recv_run(const struct recv_cfg *c)
{
    int prev[PAGES], last = -1;
    int32_t noted[PAGES]; /* session | left << 16 of the last unserved hello logged; -1 none */
    long long active = now_ms();

    cfg = c;
    for (int i = 0; i < PAGES; i++)
        prev[i] = noted[i] = -1;
    while (now_ms() - active < (long long)cfg->idle_s * 1000) {
        int served = 0;

        /* The page served last, then the rest in order. */
        for (int i = -1; i < PAGES && !served; i++) {
            int p = i < 0 ? last : i;
            uint8_t h[JS_HDR];
            uint16_t sess;
            int was, r;

            if (p < 0 || (i >= 0 && p == last) || skipped(p))
                continue;
            if (link_read(LINK_HZ, page_addr(p), h, JS_HDR) < 0)
                continue;
            /* A scan stops at a served page, so prev[] for the pages after it is from an older scan. */
            was = prev[p];
            prev[p] = h[JS_OFF_TICK];
            if (!hdr_good(h) || h[JS_OFF_STEP] != JS_STEP_HELLO || was < 0 || was == h[JS_OFF_TICK])
                continue;
            if (!lock_take(p, h))
                continue;
            sess = get16(h + JS_OFF_SESSION);
            r = answer(p, h, sess, h[JS_OFF_SEQ], JS_ANS_GOOD);
            if (r == 0) {
                jlog("hello page %d session %u", p, sess);
                noted[p] = -1;
                prev[p] = serve(p, sess, h[JS_OFF_SEQ], h[JS_OFF_TICK]);
                last = p;
                served = 1;
                active = now_ms();
            } else if (noted[p] != (sess | (r > 0) << 16)) {
                /* Logged once per session and outcome while the hello is retried. */
                if (r > 0)
                    jlog("hello left page %d session %u", p, sess);
                else
                    jlog("answer not landed page %d hello", p);
                noted[p] = sess | (r > 0) << 16;
            }
            flock(lock_fd, LOCK_UN);
        }
        if (!served)
            sleep_ms(SCAN_SLEEP_MS);
    }
    if (lock_fd >= 0)
        close(lock_fd);
    lock_fd = -1;
    return 0;
}
