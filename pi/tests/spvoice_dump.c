/* SPDX-License-Identifier: GPL-3.0-or-later */
/* spvoice_dump <romdir> <voice> <speed 0..255> codes <hex> | text <string> [abort]
   Runs engine 3 on a ROM directory: S16LE samples on stdout; on stderr, for
   text "first <n>" (CTS256A-AL2 instructions run at the first sink call with
   samples, 0 if none), then "rate <n>". With abort the sink asks for an abort
   at its first call with no samples, and "aborted <instructions>"
   (CTS256A-AL2 instructions run) goes to stderr. Exit 0 done; 1 a check
   refused (status on stderr) or synthesis failed; 2 bad arguments; 3 the
   program's own sink asked for an abort. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cts256a.h"
#include "engine.h"
#include "roms.h"

extern const speech_engine engine_sp0256;

static int sink_rate;
static int aborted;
static int abort_at_poll;
static unsigned long first_sound;

static int sink(void *ctx, const int16_t *mono, size_t n, int rate_hz)
{
    (void)ctx;
    if (n == 0) {
        if (abort_at_poll)
            aborted = 1;
        return aborted;
    }
    if (!first_sound)
        first_sound = cts256a_instructions();
    sink_rate = rate_hz;
    if (fwrite(mono, sizeof *mono, n, stdout) != n)
        aborted = 1;
    return aborted;
}

static int hexval(char c)
{
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    if (c >= 'A' && c <= 'F')
        return c - 'A' + 10;
    return -1;
}

static int refuse(int status)
{
    fprintf(stderr, "status %d\n", status);
    return 1;
}

int main(int argc, char **argv)
{
    speech_settings s;
    const speech_engine *e = &engine_sp0256;
    uint8_t *codes = NULL;
    char *end;
    long speed;
    size_t n = 0;
    int phoneme, r, st;

    if (argc == 7 && !strcmp(argv[6], "abort"))
        abort_at_poll = 1;
    else if (argc != 6)
        return 2;
    if (strlen(argv[2]) > JP_VOICE_MAX)
        return 2;
    speed = strtol(argv[3], &end, 10);
    if (*argv[3] == '\0' || *end != '\0' || speed < 0 || speed > 255)
        return 2;
    if (!strcmp(argv[4], "codes"))
        phoneme = 1;
    else if (!strcmp(argv[4], "text"))
        phoneme = 0;
    else
        return 2;

    if (phoneme) {
        size_t hl = strlen(argv[5]);
        if (hl % 2)
            return 2;
        n = hl / 2;
        codes = malloc(n ? n : 1);
        if (!codes)
            return 2;
        for (size_t i = 0; i < n; i++) {
            int hi = hexval(argv[5][2 * i]), lo = hexval(argv[5][2 * i + 1]);
            if (hi < 0 || lo < 0) {
                free(codes);
                return 2;
            }
            codes[i] = (uint8_t)(hi * 16 + lo);
        }
    } else {
        n = strlen(argv[5]);
    }

    memset(&s, 0, sizeof s);
    s.param[JP_PARAM_PITCH] = (uint8_t)speed;
    s.param[JP_PARAM_SPEED] = (uint8_t)speed;
    s.param[JP_PARAM_VOLUME] = 255;
    strcpy(s.voice, argv[2]);

    roms_scan(argv[1]);

    st = e->check_voice(s.voice);
    if (st) {
        free(codes);
        return refuse(st < 0 ? JP_ST_INVALID : st);
    }
    st = e->check_request(&s, phoneme, NULL, 0);
    if (st == JP_ST_OK)
        st = e->check_request(&s, phoneme, phoneme ? codes : (const uint8_t *)argv[5], n);
    if (st != JP_ST_OK) {
        free(codes);
        return refuse(st);
    }

    if (phoneme)
        r = e->speak_phonemes(&s, codes, n, sink, NULL);
    else
        r = e->speak_text(&s, argv[5], n, sink, NULL);
    free(codes);
    fflush(stdout);
    if (!phoneme)
        fprintf(stderr, "first %lu\n", first_sound);
    fprintf(stderr, "rate %d\n", sink_rate);
    if (r && aborted) {
        if (abort_at_poll)
            fprintf(stderr, "aborted %lu\n", cts256a_instructions());
        return 3;
    }
    if (r)
        return 1;
    return 0;
}
