/* SPDX-License-Identifier: GPL-3.0-or-later */
#define _XOPEN_SOURCE 700 /* sync() */
#include <ctype.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include "client.h"
#include "config.h"
#include "engine.h"
#include "joshua_proto.h"
#include "pico_names.h"
#include "roms.h"

#define MAX_STEPS 8
#define STREAM_MAX 65535 /* most bytes of a data file, sent as PIECEs above 1024 */
#define PICO_HEADER_SCAN 512             /* header bytes searched for NAME and CONTENT_TYPE */
#define PICO_FILE_MAX (4L * 1024 * 1024) /* larger than any Pico language file */

typedef struct {
    uint8_t cmd;
    uint8_t p[JP_MAX_REQ_PAYLOAD];
    uint16_t len;
} step;

static const struct { uint8_t st; const char *text; } ERRTEXT[] = {
    { JP_ST_AUDIOLATE, "audio device slow" },
    { JP_ST_AUDIOERR, "audio device error" },
    { JP_ST_NOROM, "rom not installed" },
    { JP_ST_NODAEMON, "daemon not running" },
    { JP_ST_AUDIOBUSY, "audio device busy" },
    { JP_ST_NOENGINE, "engine not installed" },
    { JP_ST_BADFRAME, "bad frame" },
    { JP_ST_FULL, "queue full" },
    { JP_ST_INVALID, "invalid request" },
};

static int fail(uint8_t st)
{
    const char *text = "error";
    for (size_t i = 0; i < sizeof ERRTEXT / sizeof ERRTEXT[0]; i++)
        if (ERRTEXT[i].st == st)
            text = ERRTEXT[i].text;
    printf("ERROR:%u %s\n", st, text);
    return 1;
}

static int usage(void)
{
    fputs("usage: joshua say [-e engine] [-v voice] [-p n] [-s n] [-V n] [--] text...\n"
          "       joshua data [-e engine] [-v voice] [-p n] [-s n] [-V n] [--] hexbytes... | -f file | -a names...\n"
          "       joshua stop | status | version | times\n"
          "       joshua voices [-e engine]\n"
          "       joshua rom list | install <file>\n"
          "       joshua pico install <file>\n"
          "       joshua vocab install <file> [name] [5220|5200] | list | words <name> | remove <name>[/WORD]\n"
          "       joshua link [idle seconds 0..255, 0 = no limit]\n", stderr);
    return 2;
}

static int engine_id(const char *name)
{
    if (!strcmp(name, "espeak"))
        return JP_ENG_ESPEAK;
    if (!strcmp(name, "pico"))
        return JP_ENG_PICO;
    if (!strcmp(name, "sp0256"))
        return JP_ENG_SP0256;
    if (!strcmp(name, "tms5220"))
        return JP_ENG_TMS5220;
#ifdef JOSHUA_TEST
    if (!strcmp(name, "test"))
        return ENGINE_ID_TEST;
#endif
    return -1;
}

static int byte_arg(const char *s)
{
    char *end;
    long v;
    if (!*s)
        return -1;
    v = strtol(s, &end, 10);
    return (*end || v < 0 || v > 255) ? -1 : (int)v;
}

/* Send the steps on fd; the last step's reply is left in rep. 0, or fail()'s 1. */
static int send_steps(int fd, const step *steps, int n, uint8_t *rep, uint8_t *rep_len)
{
    uint8_t st = 0;

    for (int i = 0; i < n; i++) {
        if (jc_exchange(fd, steps[i].cmd, steps[i].p, steps[i].len, &st, rep, rep_len) < 0)
            return fail(JP_ST_NODAEMON);
        if (st != JP_ST_OK)
            return fail(st);
    }
    return 0;
}

/* Run steps on one session; the last step's reply is left in rep. */
static int session(const step *steps, int n, uint8_t *rep, uint8_t *rep_len)
{
    int fd = jc_connect(), r;

    if (fd < 0)
        return fail(JP_ST_NODAEMON);
    r = send_steps(fd, steps, n, rep, rep_len);
    close(fd);
    return r;
}

/* The steps, then data as PIECEs of up to JP_PIECE_MAX bytes; a full queue is
 * retried every 500 ms without limit, any other refusal ends the stream. The
 * last piece's reply is left in rep. */
static int stream_session(const step *steps, int n, const uint8_t *data, size_t len,
                          uint8_t *rep, uint8_t *rep_len)
{
    uint8_t buf[1 + JP_PIECE_MAX];
    int fd = jc_connect(), r;
    size_t pos = 0;

    if (fd < 0)
        return fail(JP_ST_NODAEMON);
    if ((r = send_steps(fd, steps, n, rep, rep_len)) != 0) {
        close(fd);
        return r;
    }
    while (pos < len) {
        size_t k = len - pos < JP_PIECE_MAX ? len - pos : JP_PIECE_MAX;
        uint8_t st;

        buf[0] = (uint8_t)((pos == 0 ? JP_PIECE_FIRST : 0) | (pos + k == len ? JP_PIECE_LAST : 0));
        memcpy(buf + 1, data + pos, k);
        for (;;) {
            if (jc_exchange(fd, JP_CMD_PIECE, buf, (uint16_t)(k + 1), &st, rep, rep_len) < 0) {
                close(fd);
                return fail(JP_ST_NODAEMON);
            }
            if (st != JP_ST_FULL)
                break;
            nanosleep(&(struct timespec){ 0, 500000000L }, NULL);
        }
        if (st != JP_ST_OK) {
            close(fd);
            return fail(st);
        }
        pos += k;
    }
    close(fd);
    return 0;
}

static int simple(uint8_t cmd, uint8_t *rep, uint8_t *rep_len)
{
    step s = { cmd, { 0 }, 0 };
    return session(&s, 1, rep, rep_len);
}

static int add_select(step *steps, int *n, const char *name)
{
    int id = engine_id(name);
    if (id < 0)
        return -1;
    steps[*n].cmd = JP_CMD_SELECT;
    steps[*n].p[0] = (uint8_t)id;
    steps[(*n)++].len = 1;
    return 0;
}

static int print_ticket(const uint8_t *rep, uint8_t rep_len)
{
    if (rep_len < 1)
        return fail(JP_ST_INVALID);
    printf("OK %u\n", rep[0]);
    return 0;
}

/* Append the step for option o (e, v, p, s, V) with value v. */
static int add_option(step *steps, int *n, char o, const char *v)
{
    static const struct { char opt; uint8_t param; } PARAMS[] = {
        { 'p', JP_PARAM_PITCH }, { 's', JP_PARAM_SPEED }, { 'V', JP_PARAM_VOLUME },
    };

    if (!strchr("evpsV", o) || !v || *n >= MAX_STEPS)
        return -1;
    if (o == 'e')
        return add_select(steps, n, v);
    if (o == 'v') {
        size_t vl = strlen(v);
        if (vl < 1 || vl > JP_VOICE_MAX)
            return -1;
        steps[*n].cmd = JP_CMD_VOICE;
        memcpy(steps[*n].p, v, vl);
        steps[(*n)++].len = (uint16_t)vl;
    } else {
        int val = byte_arg(v);
        size_t k;
        if (val < 0)
            return -1;
        for (k = 0; PARAMS[k].opt != o; k++)
            ;
        steps[*n].cmd = JP_CMD_PARAM;
        steps[*n].p[0] = PARAMS[k].param;
        steps[*n].p[1] = (uint8_t)val;
        steps[(*n)++].len = 2;
    }
    return 0;
}

static int cmd_say(int argc, char **argv)
{
    step steps[MAX_STEPS + 1];
    uint8_t rep[JP_MAX_REP_PAYLOAD], rep_len = 0;
    int n = 0, i = 0;
    size_t len = 0;

    while (i < argc && argv[i][0] == '-' && argv[i][1] && !argv[i][2]) {
        char o = argv[i][1];
        const char *v = i + 1 < argc ? argv[i + 1] : NULL;

        if (o == '-') { /* "--": the rest is text */
            i++;
            break;
        }
        if (add_option(steps, &n, o, v) < 0)
            return fail(JP_ST_INVALID);
        i += 2;
    }
    if (i >= argc)
        return fail(JP_ST_INVALID);

    steps[n].cmd = JP_CMD_SPEAK;
    for (; i < argc; i++) {
        size_t al = strlen(argv[i]);
        size_t need = al + (len ? 1 : 0);
        if (len + need > JP_MAX_REQ_PAYLOAD)
            return fail(JP_ST_INVALID);
        if (len)
            steps[n].p[len++] = ' ';
        memcpy(steps[n].p + len, argv[i], al);
        len += al;
    }
    if (!len)
        return fail(JP_ST_INVALID);
    steps[n].len = (uint16_t)len;
    n++;

    if (session(steps, n, rep, &rep_len))
        return 1;
    return print_ticket(rep, rep_len);
}

static int hex_val(int c)
{
    if (c >= '0' && c <= '9')
        return c - '0';
    c = tolower(c);
    return (c >= 'a' && c <= 'f') ? c - 'a' + 10 : -1;
}

static int cmd_data(int argc, char **argv)
{
    step steps[MAX_STEPS + 1];
    uint8_t rep[JP_MAX_REP_PAYLOAD], rep_len = 0;
    int n = 0, i = 0;
    const char *file = NULL, *names = NULL;
    const uint8_t *stream = NULL; /* file data over 1024 bytes, sent as PIECEs */
    size_t len = 0;
    int hi = -1;

    while (i < argc && argv[i][0] == '-' && argv[i][1] && !argv[i][2]) {
        char o = argv[i][1];
        if (o == '-' || o == 'a') { /* "--": hex bytes follow; -a: names */
            names = o == 'a' ? argv[i] : NULL;
            i++;
            break;
        }
        if (i + 1 >= argc)
            return fail(JP_ST_INVALID);
        if (o == 'f')
            file = argv[i + 1];
        else if (add_option(steps, &n, o, argv[i + 1]) < 0)
            return fail(JP_ST_INVALID);
        i += 2;
    }

    steps[n].cmd = JP_CMD_PHONEME;
    if (names) {
        /* SP0256 allophone names: 0xFF, then the words after -a joined by spaces */
        steps[n].p[len++] = 0xFF;
        for (; i < argc; i++) {
            size_t al = strlen(argv[i]);
            if (file || len + al + (len > 1) > JP_MAX_REQ_PAYLOAD)
                return fail(JP_ST_INVALID);
            if (len > 1)
                steps[n].p[len++] = ' ';
            memcpy(steps[n].p + len, argv[i], al);
            len += al;
        }
        if (len < 2)
            return fail(JP_ST_INVALID);
    } else if (file) {
        static uint8_t big[STREAM_MAX + 1];
        FILE *f;
        if (i < argc || !(f = fopen(file, "rb")))
            return fail(JP_ST_INVALID);
        len = fread(big, 1, sizeof big, f);
        fclose(f);
        if (len > STREAM_MAX)
            len = 0;
        else if (len > JP_MAX_REQ_PAYLOAD)
            stream = big;
        else
            memcpy(steps[n].p, big, len);
    } else {
        for (; i < argc; i++) {
            for (const char *s = argv[i]; *s; s++) {
                int v;
                if (isspace((unsigned char)*s))
                    continue;
                v = hex_val((unsigned char)*s);
                if (v < 0 || len >= JP_MAX_REQ_PAYLOAD)
                    return fail(JP_ST_INVALID);
                if (hi < 0) {
                    hi = v;
                } else {
                    steps[n].p[len++] = (uint8_t)(hi << 4 | v);
                    hi = -1;
                }
            }
        }
        if (hi >= 0)
            len = 0;
    }
    if (!len)
        return fail(JP_ST_INVALID);
    if (stream) {
        if (stream_session(steps, n, stream, len, rep, &rep_len))
            return 1;
        return print_ticket(rep, rep_len);
    }
    steps[n].len = (uint16_t)len;
    n++;

    if (session(steps, n, rep, &rep_len))
        return 1;
    return print_ticket(rep, rep_len);
}

static int cmd_status(void)
{
    uint8_t rep[JP_MAX_REP_PAYLOAD], rep_len = 0;
    if (simple(JP_CMD_STATUS, rep, &rep_len))
        return 1;
    if (rep_len < 5)
        return fail(JP_ST_INVALID);
    printf("%s used=%u free=%u engine=%u done=%u\n", rep[0] ? "speaking" : "idle",
           rep[1], rep[2], rep[3], rep[4]);
    return 0;
}

/* log_times: the last utterance's intervals from the daemon's log. */
static int cmd_times(void)
{
    const char *path = getenv("JOSHUA_LOG");
    char line[256], ev[16], a[24] = "-", b[24] = "-";
    long long ms, req = 0, play = -1, end = -1;
    unsigned t, ticket = 0;
    int found = 0, stopped = 0;
    FILE *f;

    if (!path || !*path)
        path = "/run/joshuad.log";
    f = fopen(path, "r");
    if (!f) {
        printf("cannot read %s\n", path);
        return 1;
    }
    while (fgets(line, sizeof line, f)) {
        if (sscanf(line, "T %lld %15s %u", &ms, ev, &t) != 3)
            continue;
        if (!strcmp(ev, "req")) {
            found = 1;
            ticket = t;
            req = ms;
            play = end = -1;
            stopped = 0;
        } else if (found && t == ticket) {
            if (!strcmp(ev, "play"))
                play = ms;
            else if (!strcmp(ev, "end"))
                end = ms;
            else if (!strcmp(ev, "stop"))
                stopped = 1;
        }
    }
    fclose(f);
    if (!found) {
        printf("no times in %s: set log_times = 1\n", path);
        return 1;
    }
    if (play >= 0)
        snprintf(a, sizeof a, "%lld", play - req);
    if (play >= 0 && end >= 0)
        snprintf(b, sizeof b, "%lld", end - play);
    if (stopped && end < 0)
        printf("ticket %u: req to play %s ms, stopped\n", ticket, a);
    else
        printf("ticket %u: req to play %s ms, play to end %s ms\n", ticket, a, b);
    return 0;
}

static int cmd_version(void)
{
    static const step hello = { JP_CMD_HELLO,
                                { JP_PROTO_VERSION, JP_CLIENT_TOOL, JOSHUA_VERSION_MAJOR,
                                  JOSHUA_VERSION_MINOR },
                                JP_HELLO_REQ_LEN };
    uint8_t rep[JP_MAX_REP_PAYLOAD], rep_len = 0;
    if (session(&hello, 1, rep, &rep_len))
        return 1;
    if (rep_len < 3)
        return fail(JP_ST_INVALID);
    printf("joshua %d.%d daemon %u.%u proto %u\n", JOSHUA_VERSION_MAJOR,
           JOSHUA_VERSION_MINOR, rep[1], rep[2], rep[0]);
    return 0;
}

static const uint8_t LIST_BITS[] = { ROM_CTS256A, ROM_AL2, ROM_012, ROM_CURRAH };

static int cmd_rom_list(void)
{
    uint8_t rep[JP_MAX_REP_PAYLOAD], rep_len = 0;
    if (simple(JP_CMD_ROMS, rep, &rep_len))
        return 1;
    if (rep_len < 1)
        return fail(JP_ST_INVALID);
    for (size_t i = 0; i < sizeof LIST_BITS; i++) {
        const rom_entry *e = roms_entry_for(LIST_BITS[i]);
        printf("%s %s %u\n", e->name, (rep[0] >> LIST_BITS[i]) & 1 ? "installed" : "missing",
               (unsigned)e->size);
    }
    return 0;
}

/* Prints every name of a LIST kind, one a line; *count is set to how many. */
static int list_kind(int fd, uint8_t kind, int *count)
{
    uint8_t rep[JP_MAX_REP_PAYLOAD], rep_len = 0, st = 0;
    unsigned index = 0;

    *count = 0;
    for (;;) {
        uint8_t p[3] = { kind, (uint8_t)index, (uint8_t)(index >> 8) };
        unsigned got = 0;
        if (jc_exchange(fd, JP_CMD_LIST, p, sizeof p, &st, rep, &rep_len) < 0)
            return fail(JP_ST_NODAEMON);
        if (st != JP_ST_OK)
            return fail(st);
        if (rep_len < 1)
            return fail(JP_ST_INVALID);
        for (uint8_t i = 1, start = 1; i < rep_len; i++)
            if (!rep[i]) {
                if (kind == JP_LIST_VARIANTS && !*count && !got)
                    putchar('\n');
                printf("%.*s\n", i - start, (const char *)rep + start);
                start = (uint8_t)(i + 1);
                got++;
            }
        index += got;
        *count += (int)got;
        if (!rep[0] || !got || index > 0xFFFF)
            return 0;
    }
}

static int cmd_voices(int argc, char **argv)
{
    uint8_t rep[JP_MAX_REP_PAYLOAD], rep_len = 0, st = 0;
    int fd, n, rc;

    if (argc != 0 && argc != 2)
        return usage();
    if (argc == 2 && strcmp(argv[0], "-e"))
        return usage();
    fd = jc_connect();
    if (fd < 0)
        return fail(JP_ST_NODAEMON);
    if (argc == 2) {
        int id = engine_id(argv[1]);
        uint8_t p = (uint8_t)id;
        if (id < 0) {
            close(fd);
            return fail(JP_ST_INVALID);
        }
        if (jc_exchange(fd, JP_CMD_SELECT, &p, 1, &st, rep, &rep_len) < 0) {
            close(fd);
            return fail(JP_ST_NODAEMON);
        }
        if (st != JP_ST_OK) {
            close(fd);
            return fail(st);
        }
    }
    rc = list_kind(fd, JP_LIST_VOICES, &n);
    if (!rc)
        rc = list_kind(fd, JP_LIST_VARIANTS, &n);
    close(fd);
    return rc;
}

int rom_fail(const char *step, const char *path)
{
    fprintf(stderr, "%s %s: %s\n", step, path, strerror(errno));
    return 1;
}

int make_dirs(const char *path)
{
    char buf[512];
    size_t n = strlen(path);

    if (n >= sizeof buf)
        return -1;
    memcpy(buf, path, n + 1);
    for (size_t i = 1; i <= n; i++) {
        if (buf[i] != '/' && buf[i] != '\0')
            continue;
        buf[i] = '\0';
        if (mkdir(buf, 0755) < 0 && errno != EEXIST)
            return -1;
        buf[i] = i < n ? '/' : '\0';
    }
    return 0;
}

/* Creates dir if needed and writes dir/fname through a dot-prefixed
   temporary file renamed into place; the temporary file is removed on failure. */
static int write_file(const char *dir, const char *fname, const uint8_t *data, size_t len)
{
    char path[512], tmp[512];
    FILE *f;
    int ok;

    if (make_dirs(dir) < 0)
        return rom_fail("create", dir);
    if (snprintf(path, sizeof path, "%s/%s", dir, fname) >= (int)sizeof path ||
        snprintf(tmp, sizeof tmp, "%s/.%s.tmp", dir, fname) >= (int)sizeof tmp) {
        errno = ENAMETOOLONG;
        return rom_fail("write", dir);
    }
    if (!(f = fopen(tmp, "wb")))
        return rom_fail("write", path);
    ok = fwrite(data, 1, len, f) == len && fflush(f) == 0 && fsync(fileno(f)) == 0;
    if (fclose(f) != 0)
        ok = 0;
    if (!ok) {
        int e = errno;
        unlink(tmp);
        errno = e;
        return rom_fail("write", path);
    }
    if (rename(tmp, path) != 0) {
        int e = errno;
        unlink(tmp);
        errno = e;
        return rom_fail("write", path);
    }
    return 0;
}

static int is_mount_point(const char *path)
{
#ifdef JOSHUA_TEST
    struct stat st;
    return stat(path, &st) == 0 && S_ISDIR(st.st_mode);
#else
    struct stat a, b;
    char parent[512];

    if (snprintf(parent, sizeof parent, "%s/..", path) >= (int)sizeof parent)
        return 0;
    return stat(path, &a) == 0 && stat(parent, &b) == 0 && a.st_dev != b.st_dev;
#endif
}

#ifndef JOSHUA_TEST
/* Runs mount -o remount,<mode> dir; returns 0 on success. */
static int remount(const char *mode, const char *dir)
{
    char opt[32];
    pid_t pid;
    int status;

    snprintf(opt, sizeof opt, "remount,%s", mode);
    pid = fork();
    if (pid < 0)
        return -1;
    if (pid == 0) {
        execlp("mount", "mount", "-o", opt, dir, (char *)NULL);
        _exit(127);
    }
    if (waitpid(pid, &status, 0) < 0)
        return -1;
    return WIFEXITED(status) && WEXITSTATUS(status) == 0 ? 0 : -1;
}
#endif

/* Writes the file under the card tree, or removes it when data is NULL, when the card is mounted. */
static int card_op(const char *rom_dir, const char *fname, const uint8_t *data, size_t len)
{
    const char *root = getenv("JOSHUA_CARD_ROOT");
    char dir[512];
    int rc;

    if (!root || !*root)
        root = "/media/root-ro";
    if (!is_mount_point(root))
        return 0;
    if (snprintf(dir, sizeof dir, "%s%s", root, rom_dir) >= (int)sizeof dir) {
        errno = ENAMETOOLONG;
        return rom_fail("card path", rom_dir);
    }
#ifndef JOSHUA_TEST
    if (remount("rw", root) < 0) {
        fprintf(stderr, "remount %s read-write failed\n", root);
        return 1;
    }
#endif
    if (data) {
        rc = write_file(dir, fname, data, len);
    } else {
        char path[640];

        rc = 0;
        if (snprintf(path, sizeof path, "%s/%s", dir, fname) >= (int)sizeof path) {
            errno = ENAMETOOLONG;
            rc = rom_fail("remove", dir);
        } else if (unlink(path) < 0 && errno != ENOENT) {
            rc = rom_fail("remove", path);
        }
    }
#ifndef JOSHUA_TEST
    sync();
    if (remount("ro", root) < 0) {
        /* A busy remount can clear after dropping caches. */
        FILE *dc = fopen("/proc/sys/vm/drop_caches", "w");
        if (dc) {
            fputs("2\n", dc);
            fclose(dc);
        }
        if (remount("ro", root) < 0) {
            fprintf(stderr, "remount %s read-only failed\n", root);
            rc = 1;
        }
    }
#endif
    return rc;
}

int card_copy(const char *rom_dir, const char *fname, const uint8_t *data, size_t len)
{
    return card_op(rom_dir, fname, data, len);
}

int card_remove(const char *rom_dir, const char *fname)
{
    return card_op(rom_dir, fname, NULL, 0);
}

static int cmd_rom_install(const char *file)
{
    static uint8_t buf[ROM_MAX_SIZE + 1];
    const rom_entry *e;
    config cfg;
    const char *conf = getenv("JOSHUA_CONF");
    uint8_t rep[JP_MAX_REP_PAYLOAD], rep_len = 0, st = 0;
    size_t len;
    FILE *f;
    int fd;

    if (!(f = fopen(file, "rb")))
        return rom_fail("read", file);
    len = fread(buf, 1, sizeof buf, f);
    fclose(f);
    e = roms_identify(buf, len);
    if (!e) {
        fputs("not a known ROM (sizes accepted: 2048, 4096)\n", stderr);
        return 1;
    }
    if (config_load(&cfg, conf && *conf ? conf : "/etc/joshua.conf"))
        return 1;

    char fname[64];
    snprintf(fname, sizeof fname, "%s.rom", e->name);
    if (write_file(cfg.rom_dir, fname, buf, len))
        return 1;
    if (card_copy(cfg.rom_dir, fname, buf, len))
        return 1;

    fd = jc_connect();
    if (fd < 0 || jc_exchange(fd, JP_CMD_ROMS, NULL, 0, &st, rep, &rep_len) < 0) {
        if (fd >= 0)
            close(fd);
        printf("installed %s; the daemon is not running and will find it at start\n", e->name);
        return 0;
    }
    close(fd);
    printf("installed %s\n", e->name);
    return 0;
}

/* Offset of needle in the first n bytes of hay, or -1. */
static long find_bytes(const uint8_t *hay, size_t n, const char *needle)
{
    size_t k = strlen(needle);
    for (size_t i = 0; i + k <= n; i++)
        if (!memcmp(hay + i, needle, k))
            return (long)i;
    return -1;
}

/* Canonical name of a Pico language file, <lang>_ta or <lang>_<speaker>_sg,
   from the NAME and CONTENT_TYPE fields of its header; -1 when it is not one. */
static int pico_identify(const uint8_t *data, size_t len, char *out, size_t cap)
{
    size_t n = len < PICO_HEADER_SCAN ? len : PICO_HEADER_SCAN;
    long at = find_bytes(data, n, " NAME ");
    char tok[64];
    size_t t = 0;

    if (at < 0)
        return -1;
    for (size_t i = (size_t)at + 6; i < n && data[i] > ' ' && data[i] < 0x7F; i++) {
        if (t == sizeof tok - 1)
            return -1;
        tok[t++] = (char)data[i];
    }
    tok[t] = '\0';
    char *u1 = strchr(tok, '_');
    if (!u1 || !pico_lang_ok(tok, (size_t)(u1 - tok)))
        return -1;
    const char *type, *rest = u1 + 1;
    size_t keep;
    if (!strncmp(rest, "ta_", 3) && rest[3]) {
        type = " CONTENT_TYPE TEXTANA ";
        keep = (size_t)(rest + 2 - tok);
    } else {
        char *u2 = strchr(rest, '_');
        if (!u2 || !pico_speaker_ok(rest, (size_t)(u2 - rest)) || strncmp(u2, "_sg_", 4) || !u2[4])
            return -1;
        type = " CONTENT_TYPE SIGGEN ";
        keep = (size_t)(u2 + 3 - tok);
    }
    if (find_bytes(data, n, type) < 0 || keep >= cap)
        return -1;
    memcpy(out, tok, keep);
    out[keep] = '\0';
    return 0;
}

/* The SVOX Pico language files (jpwhiting/svox-pico oldbinfiles, the same bytes as AOSP
   external/svox pico/lang): a file is installed only when its size and CRC-32 match. */
static const struct {
    const char *name;
    long size;
    uint32_t crc;
} pico_files[] = {
    { "de-DE_gl0_sg", 634996, 0xbc9352e6u },
    { "de-DE_ta",     440732, 0x4f288fa9u },
    { "en-GB_kh0_sg", 584436, 0x874fa694u },
    { "en-GB_ta",     412248, 0x84068d58u },
    { "en-US_lh0_sg", 777396, 0xf70a36feu },
    { "en-US_ta",     650668, 0x002e5b81u },
    { "es-ES_ta",     256744, 0xff87d939u },
    { "es-ES_zl0_sg", 605280, 0x098da5bcu },
    { "fr-FR_nk0_sg", 833236, 0x9ea2c21eu },
    { "fr-FR_ta",     381936, 0x698d9e99u },
    { "it-IT_cm0_sg", 628268, 0x251e5132u },
    { "it-IT_ta",     252044, 0xdd4c948du },
};

/* 0 when the file named name is one of pico_files, whole; 1 when that file is damaged;
   -1 when name is not one of them. */
static int pico_check(const char *name, const uint8_t *data, size_t len)
{
    for (size_t i = 0; i < sizeof pico_files / sizeof pico_files[0]; i++) {
        if (strcmp(pico_files[i].name, name))
            continue;
        if ((size_t)pico_files[i].size != len || roms_crc32(data, len) != pico_files[i].crc)
            return 1;
        return 0;
    }
    return -1;
}

static int cmd_pico_install(const char *file)
{
    const char *conf = getenv("JOSHUA_CONF");
    char name[64], fname[72];
    config cfg;
    uint8_t *buf;
    long size;
    size_t len;
    FILE *f;
    int rc = 1, k;

    if (!(f = fopen(file, "rb")))
        return rom_fail("read", file);
    if (fseek(f, 0, SEEK_END) || (size = ftell(f)) < 0 || fseek(f, 0, SEEK_SET)) {
        fclose(f);
        return rom_fail("read", file);
    }
    if (size > PICO_FILE_MAX) {
        fclose(f);
        fputs("not Pico data\n", stderr);
        return 1;
    }
    if (!(buf = malloc(size ? (size_t)size : 1))) {
        fclose(f);
        return rom_fail("read", file);
    }
    len = fread(buf, 1, (size_t)size, f);
    fclose(f);
    if (len != (size_t)size)
        rom_fail("read", file);
    else if (pico_identify(buf, len, name, sizeof name) || (k = pico_check(name, buf, len)) < 0)
        fputs("not Pico data\n", stderr);
    else if (k)
        fprintf(stderr, "Pico file damaged: %s\n", name);
    else if (!config_load(&cfg, conf && *conf ? conf : "/etc/joshua.conf")) {
        snprintf(fname, sizeof fname, "%s.bin", name);
        if (!write_file(cfg.pico_data, fname, buf, len) &&
            !card_copy(cfg.pico_data, fname, buf, len)) {
            printf("installed %s\n", name);
            rc = 0;
        }
    }
    free(buf);
    return rc;
}

static int cmd_pico(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[0], "install"))
        return cmd_pico_install(argv[1]);
    return usage();
}

static int cmd_rom(int argc, char **argv)
{
    if (argc == 1 && !strcmp(argv[0], "list"))
        return cmd_rom_list();
    if (argc == 2 && !strcmp(argv[0], "install"))
        return cmd_rom_install(argv[1]);
    return usage();
}

int main(int argc, char **argv)
{
    const char *c = argc > 1 ? argv[1] : NULL;
    uint8_t rep[JP_MAX_REP_PAYLOAD], rep_len = 0;

    if (!c)
        return usage();
    if (!strcmp(c, "say"))
        return cmd_say(argc - 2, argv + 2);
    if (!strcmp(c, "data"))
        return cmd_data(argc - 2, argv + 2);
    if (!strcmp(c, "voices"))
        return cmd_voices(argc - 2, argv + 2);
    if (!strcmp(c, "status"))
        return cmd_status();
    if (!strcmp(c, "version"))
        return cmd_version();
    if (!strcmp(c, "times") && argc == 2)
        return cmd_times();
    if (!strcmp(c, "rom"))
        return cmd_rom(argc - 2, argv + 2);
    if (!strcmp(c, "pico"))
        return cmd_pico(argc - 2, argv + 2);
    if (!strcmp(c, "vocab"))
        return cmd_vocab(argc - 2, argv + 2);
    if (!strcmp(c, "link")) {
        long idle = JP_LINK_IDLE_DEFAULT;
        char *end;

        if (argc > 3)
            return usage();
        if (argc == 3) {
            idle = strtol(argv[2], &end, 10);
            if (!isdigit((unsigned char)argv[2][0]) || *end || idle > 255)
                return usage();
        }
        return jc_link((int)idle);
    }
    if (!strcmp(c, "stop")) {
        if (simple(JP_CMD_STOP, rep, &rep_len))
            return 1;
        puts("OK");
        return 0;
    }
    return usage();
}
