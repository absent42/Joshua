/* SPDX-License-Identifier: GPL-3.0-or-later */
/* jspi: receives files from the Next's RAM over the Pi debug slave. */
#define _DEFAULT_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <time.h>
#include <unistd.h>

#include "crc16.h"
#include "link.h"
#include "recv.h"
#include "spi.h"

/* pi_debug_control_param.vhd:171-172 of the core source: version in the
 * high nibble, capability bit 3 is SRAM read and write. */
#define VERSION_MASK 0xF0
#define CAP_SRAM 0x08

static const char *dev = "/dev/spidev0.0";
static const char *log_name = "/ram/jspi.log";
static const char *root = "";
static const char *lockdir = "/run";
static int idle_s = 60;
static FILE *log_fp;

/* ROOT in front of a /ram/ name; other names unchanged. NULL when too long. */
static const char *ram_path(char *out, size_t size, const char *name)
{
    const char *pre = strncmp(name, "/ram/", 5) == 0 ? root : "";
    int k = snprintf(out, size, "%s%s", pre, name);

    return k < 0 || (size_t)k >= size ? NULL : out;
}

static void jlog(const char *fmt, ...)
{
    va_list ap;

    if (!log_fp)
        return;
    va_start(ap, fmt);
    vfprintf(log_fp, fmt, ap);
    va_end(ap);
    fputc('\n', log_fp);
    fflush(log_fp);
}

static int write_pid(int fd)
{
    char buf[24];
    int k = snprintf(buf, sizeof buf, "%ld\n", (long)getpid());

    if (ftruncate(fd, 0) < 0 || pwrite(fd, buf, (size_t)k, 0) != k)
        return -1;
    return 0;
}

static const char *errno_name(int e)
{
    switch (e) {
    case EMSGSIZE: return "EMSGSIZE";
    case EIO: return "EIO";
    case EBADF: return "EBADF";
    case EINVAL: return "EINVAL";
    case ENODEV: return "ENODEV";
    default: return "error";
    }
}

#define SELF_START 0x000000u
#define SELF_BYTES 0x10000u
#define SELF_KB (SELF_BYTES / 1024u)
#define SELF_LONG 8192u

static double now_s(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
}

/* 1 when the Next's debug link answers with a version and the SRAM capability.
 * A version of 0xFF is a data line stuck high. */
static int link_alive(void)
{
    uint8_t version, caps;

    return link_version(&version, &caps) >= 0 && version != 0xFF && (version & VERSION_MASK) &&
           (caps & CAP_SRAM);
}

/* -T PASSES: ROM (SRAM 0 to 0xFFFF; not written while the Next runs) read PASSES
 * times at 2 MHz then at 1 MHz, one line per pass; then one 8192-byte transfer.
 * 0 when every CRC is equal. */
static int selftest(const char *arg)
{
    static uint8_t buf[SELF_BYTES], tx[7 + SELF_LONG], rx[7 + SELF_LONG];
    static const uint32_t clocks[2] = { 2000000, 1000000 };
    uint16_t first = 0;
    int same = 1, started = 0;
    char *end;
    long passes = strtol(arg, &end, 10);

    if (*end || passes < 1 || passes > 1000)
        return 2;
    if (spi_open(dev) < 0) {
        puts(errno == EPROTO ? "no mode" : "no device");
        return 1;
    }
    if (!link_alive()) {
        puts("no link");
        spi_close();
        return 1;
    }
    for (int c = 0; c < 2; c++) {
        for (long p = 0; p < passes; p++) {
            double t0 = now_s(), dt;
            uint16_t crc;

            if (link_read(clocks[c], SELF_START, buf, SELF_BYTES) < 0) {
                puts(errno_name(errno));
                spi_close();
                return 1;
            }
            dt = now_s() - t0;
            crc = crc16(0xFFFF, buf, SELF_BYTES);
            if (!started++)
                first = crc;
            else if (crc != first)
                same = 0;
            printf("%u %lu %04x\n", (unsigned)clocks[c],
                   (unsigned long)((double)SELF_KB / (dt > 1e-9 ? dt : 1e-9) + 0.5), crc);
        }
    }
    tx[0] = 0xA7;
    tx[4] = (uint8_t)(SELF_LONG >> 8);
    tx[5] = (uint8_t)SELF_LONG;
    if (spi_xfer(LINK_HZ, tx, rx, sizeof tx) < 0)
        printf("long %s\n", errno_name(errno));
    else
        puts("long ok");
    spi_close();
    return same ? 0 : 1;
}

#ifdef JOSHUA_TEST
static int hexval(int c)
{
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    if (c >= 'A' && c <= 'F')
        return c - 'A' + 10;
    return -1;
}

/* -C HEX: crc16 of the bytes. */
static int test_crc(const char *hex)
{
    uint16_t crc = 0xFFFF;
    size_t n = strlen(hex);

    if (n % 2)
        return 2;
    for (size_t i = 0; i < n; i += 2) {
        int hi = hexval(hex[i]), lo = hexval(hex[i + 1]);
        uint8_t b;

        if (hi < 0 || lo < 0)
            return 2;
        b = (uint8_t)(hi << 4 | lo);
        crc = crc16(crc, &b, 1);
    }
    printf("%04x\n", crc);
    return 0;
}

/* -X N: one SRAM read transfer with N data bytes. */
static int test_xfer(const char *arg)
{
    static uint8_t tx[7 + 0xFFFF], rx[7 + 0xFFFF];
    char *end;
    long n = strtol(arg, &end, 10);

    if (*end || n < 0 || n > 0xFFFF)
        return 2;
    if (spi_open(dev) < 0) {
        puts("no device");
        return 1;
    }
    tx[0] = 0xA7;
    tx[4] = (uint8_t)(n >> 8);
    tx[5] = (uint8_t)n;
    if (spi_xfer(LINK_HZ, tx, rx, 7 + (size_t)n) < 0) {
        puts(errno_name(errno));
        spi_close();
        return 1;
    }
    puts("ok");
    spi_close();
    return 0;
}
#endif

#ifdef JOSHUA_TEST
#define OPTS "d:l:r:k:i:T:C:X:"
#else
#define OPTS "d:l:r:k:i:T:"
#endif

static void usage(void)
{
    fputs("usage: jspi [-d DEV] [-l LOG] [-r ROOT] [-k DIR] [-i SECS] [-T PASSES]\n", stderr);
    exit(2);
}

int main(int argc, char **argv)
{
    char lock_name[PATH_MAX], path[PATH_MAX], *end;
    const char *crc_arg = NULL, *xfer_arg = NULL, *self_arg = NULL;
    int opt, lfd, ready[2];
    pid_t pid;
    char c;

    /* fds 0-2 held open so no later open lands there and the child's dup2 keeps it. */
    for (int i = 0; i < 3; i++)
        if (fcntl(i, F_GETFD) < 0 && open("/dev/null", O_RDWR) < 0)
            return 1;
    while ((opt = getopt(argc, argv, OPTS)) != -1) {
        switch (opt) {
        case 'd': dev = optarg; break;
        case 'l': log_name = optarg; break;
        case 'r': root = optarg; break;
        case 'k': lockdir = optarg; break;
        case 'i':
            idle_s = (int)strtol(optarg, &end, 10);
            if (*end || idle_s < 0)
                usage();
            break;
        case 'T': self_arg = optarg; break;
#ifdef JOSHUA_TEST
        case 'C': crc_arg = optarg; break;
        case 'X': xfer_arg = optarg; break;
#endif
        default: usage();
        }
    }
    if (optind != argc)
        usage();
    if (self_arg)
        return selftest(self_arg);
#ifdef JOSHUA_TEST
    if (crc_arg)
        return test_crc(crc_arg);
    if (xfer_arg)
        return test_xfer(xfer_arg);
#else
    (void)crc_arg;
    (void)xfer_arg;
#endif

    if (snprintf(lock_name, sizeof lock_name, "%s/jspi.lock", lockdir) >= (int)sizeof lock_name)
        usage();
    lfd = open(lock_name, O_RDWR | O_CREAT | O_CLOEXEC, 0644);
    if (lfd < 0) {
        puts("no lock");
        return 1;
    }
    if (flock(lfd, LOCK_EX | LOCK_NB) < 0) {
        puts(errno == EWOULDBLOCK ? "no busy" : "no lock");
        return 1;
    }
    if (write_pid(lfd) < 0) {
        puts("no lock");
        return 1;
    }
    if (spi_open(dev) < 0) {
        puts(errno == EPROTO ? "no mode" : "no device");
        return 1;
    }
    if (!link_alive()) {
        puts("no link");
        return 1;
    }
    /* After detaching, the child sends one byte: 1 when the pid was rewritten,
     * 0 when not. The parent prints ok on 1, no lock on 0, no fork on none. */
    if (pipe(ready) < 0) {
        puts("no fork");
        return 1;
    }
    pid = fork();
    if (pid < 0) {
        puts("no fork");
        return 1;
    }
    if (pid > 0) {
        ssize_t k;

        close(ready[1]);
        while ((k = read(ready[0], &c, 1)) < 0 && errno == EINTR)
            ;
        fputs(k != 1 ? "no fork\n" : c ? "ok\n" : "no lock\n", stdout);
        fflush(stdout);
        _exit(k == 1 && c ? 0 : 1);
    }
    close(ready[0]);
    setsid();
    int nfd = open("/dev/null", O_RDWR);
    if (nfd >= 0) {
        dup2(nfd, 0);
        dup2(nfd, 1);
        dup2(nfd, 2);
        if (nfd > 2)
            close(nfd);
    }
    c = write_pid(lfd) == 0;
    signal(SIGXFSZ, SIG_IGN);
    while (write(ready[1], &c, 1) < 0 && errno == EINTR)
        ;
    close(ready[1]);
    if (!c)
        return 1;

    if (ram_path(path, sizeof path, log_name))
        log_fp = fopen(path, "a");
    jlog("start %ld", (long)getpid());
    struct recv_cfg cfg = { root, lockdir, idle_s, log_fp };
    recv_run(&cfg);
    jlog("idle exit");
    spi_close();
    return 0;
}
