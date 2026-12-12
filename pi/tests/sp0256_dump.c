/* SPDX-License-Identifier: GPL-3.0-or-later */
/* sp0256_dump <speed 0..255> <hex codes>: native S16LE samples on stdout, "rate <n>" on stderr. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "engine.h"

extern const speech_engine engine_sp0256;

static int sink_rate;

static int sink(void *ctx, const int16_t *mono, size_t n, int rate_hz)
{
    (void)ctx;
    sink_rate = rate_hz;
    return fwrite(mono, sizeof *mono, n, stdout) != n;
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

int main(int argc, char **argv)
{
    speech_settings s;
    uint8_t *codes;
    char *end;
    long speed;
    size_t hl, n;
    int r;

    if (argc != 3)
        return 1;
    speed = strtol(argv[1], &end, 10);
    if (*argv[1] == '\0' || *end != '\0' || speed < 0 || speed > 255)
        return 1;
    hl = strlen(argv[2]);
    if (hl % 2)
        return 1;
    n = hl / 2;
    codes = malloc(n ? n : 1);
    if (!codes)
        return 1;
    for (size_t i = 0; i < n; i++) {
        int hi = hexval(argv[2][2 * i]), lo = hexval(argv[2][2 * i + 1]);
        if (hi < 0 || lo < 0) {
            free(codes);
            return 1;
        }
        codes[i] = (uint8_t)(hi * 16 + lo);
    }
    memset(&s, 0, sizeof s);
    s.param[JP_PARAM_PITCH] = (uint8_t)speed;
    s.param[JP_PARAM_SPEED] = (uint8_t)speed;
    s.param[JP_PARAM_VOLUME] = 255;
    r = engine_sp0256.speak_phonemes(&s, codes, n, sink, NULL);
    free(codes);
    fflush(stdout);
    fprintf(stderr, "rate %d\n", sink_rate);
    return r ? 1 : 0;
}
