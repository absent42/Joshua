/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "config.h"

#include <ctype.h>
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "engine.h"

static char *trim(char *s)
{
    while (isspace((unsigned char)*s))
        s++;
    char *e = s + strlen(s);
    while (e > s && isspace((unsigned char)e[-1]))
        *--e = '\0';
    return s;
}

static int set_str(char *dst, size_t cap, const char *v)
{
    size_t n = strlen(v);
    if (n >= cap)
        return -1;
    memcpy(dst, v, n + 1);
    return 0;
}

static int set_int(int *dst, const char *v, long lo, long hi)
{
    char *end;
    errno = 0;
    long n = strtol(v, &end, 10);
    if (errno || end == v || *end || n < lo || n > hi)
        return -1;
    *dst = (int)n;
    return 0;
}

/* 0 set, -1 bad value, 1 unknown key. */
static int apply(config *c, const char *k, const char *v)
{
    int n;
    if (!strcmp(k, "device"))
        return set_str(c->device, sizeof c->device, v);
    if (!strcmp(k, "espeak_data"))
        return set_str(c->espeak_data, sizeof c->espeak_data, v);
    if (!strcmp(k, "rom_dir"))
        return set_str(c->rom_dir, sizeof c->rom_dir, v);
    if (!strcmp(k, "pico_data"))
        return set_str(c->pico_data, sizeof c->pico_data, v);
    if (!strcmp(k, "vocab_dir"))
        return set_str(c->vocab_dir, sizeof c->vocab_dir, v);
    if (!strcmp(k, "tms_vocab"))
        return set_str(c->tms_vocab, sizeof c->tms_vocab, v);
    if (!strcmp(k, "linger_ms"))
        return set_int(&c->linger_ms, v, 0, INT_MAX);
    if (!strcmp(k, "log_times"))
        return set_int(&c->log_times, v, 0, 1);
    if (!strcmp(k, "engine")) {
        if (set_int(&n, v, 0, ENGINE_SLOTS - 1) || !engine_id_assigned((uint8_t)n))
            return -1;
        c->default_engine = (uint8_t)n;
        return 0;
    }
#ifdef JOSHUA_TEST
    if (!strcmp(k, "file_out"))
        return set_str(c->file_out, sizeof c->file_out, v);
    if (!strcmp(k, "pace"))
        return set_int(&c->pace, v, 0, 1);
    if (!strcmp(k, "test_open_delay_ms"))
        return set_int(&c->test_open_delay_ms, v, 0, INT_MAX);
    if (!strcmp(k, "test_open_errno"))
        return set_int(&c->test_open_errno, v, 0, INT_MAX);
    if (!strcmp(k, "test_write_fail_after"))
        return set_int(&c->test_write_fail_after, v, 0, INT_MAX);
#endif
    return 1;
}

int config_load(config *c, const char *path)
{
    memset(c, 0, sizeof *c);
    strcpy(c->device, "default");
    c->default_engine = JP_ENG_ESPEAK;
    strcpy(c->espeak_data, "/usr/local/share/joshua/espeak-ng-data");
    strcpy(c->rom_dir, "/usr/local/share/joshua/roms");
    strcpy(c->pico_data, "/usr/local/share/joshua/pico");
    strcpy(c->vocab_dir, "/usr/local/share/joshua/vocab");
    c->linger_ms = 2000;

    FILE *f = fopen(path, "r");
    if (!f) {
        if (errno == ENOENT)
            return 0;
        fprintf(stderr, "joshuad: %s: %s\n", path, strerror(errno));
        return -1;
    }
    char line[256];
    int ln = 0, rc = 0;
    while (fgets(line, sizeof line, f)) {
        ln++;
        char *s = trim(line);
        if (!*s || *s == '#')
            continue;
        char *eq = strchr(s, '=');
        if (eq)
            *eq = '\0';
        int r = eq ? apply(c, trim(s), trim(eq + 1)) : -1;
        if (r > 0) {
            fprintf(stderr, "joshuad: %s:%d: unknown setting %s ignored\n", path, ln, trim(s));
        } else if (r < 0) {
            fprintf(stderr, "joshuad: %s:%d: bad setting\n", path, ln);
            rc = -1;
        }
    }
    fclose(f);
    return rc;
}
