/* SPDX-License-Identifier: GPL-3.0-or-later */
/* tms5220_dump tables: both coefficient sets as JSON.
 * tms5220_dump <voice> <speed 0..255> <hex bytes>: native S16LE samples on stdout, "rate <n>" on stderr. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "engine.h"
#include "tms5220_tables.h"

extern const speech_engine engine_tms5220;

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

static void print_set(const char *name, const struct tms5100_coeffs *c)
{
    printf("\"%s\": {\"energy\": [", name);
    for (int i = 0; i < 16; i++)
        printf("%s%d", i ? ", " : "", c->energytable[i]);
    printf("], \"pitch\": [");
    for (int i = 0; i < 64; i++)
        printf("%s%d", i ? ", " : "", c->pitchtable[i]);
    printf("], \"kbits\": [");
    for (int i = 0; i < 10; i++)
        printf("%s%d", i ? ", " : "", c->kbits[i]);
    printf("], \"k\": [");
    for (int i = 0; i < 10; i++) {
        printf("%s[", i ? ", " : "");
        for (int j = 0; j < (1 << c->kbits[i]); j++)
            printf("%s%d", j ? ", " : "", c->ktable[i][j]);
        printf("]");
    }
    printf("], \"chirp\": [");
    for (int i = 0; i < MAX_CHIRP_SIZE; i++)
        printf("%s%d", i ? ", " : "", c->chirptable[i]);
    printf("], \"interp\": [");
    for (int i = 0; i < 8; i++)
        printf("%s%d", i ? ", " : "", c->interp_coeff[i]);
    printf("]}");
}

int main(int argc, char **argv)
{
    speech_settings s;
    uint8_t *data;
    char *end;
    long speed;
    size_t hl, n;
    int r;

    if (argc == 2 && strcmp(argv[1], "tables") == 0) {
        printf("{");
        print_set("5220", &tms5220_coeff);
        printf(", ");
        print_set("5200", &T0285_2501E_coeff);
        printf("}\n");
        return 0;
    }
    if (argc != 4 || strlen(argv[1]) > JP_VOICE_MAX)
        return 1;
    speed = strtol(argv[2], &end, 10);
    if (*argv[2] == '\0' || *end != '\0' || speed < 0 || speed > 255)
        return 1;
    hl = strlen(argv[3]);
    if (hl % 2)
        return 1;
    n = hl / 2;
    data = malloc(n ? n : 1);
    if (!data)
        return 1;
    for (size_t i = 0; i < n; i++) {
        int hi = hexval(argv[3][2 * i]), lo = hexval(argv[3][2 * i + 1]);
        if (hi < 0 || lo < 0) {
            free(data);
            return 1;
        }
        data[i] = (uint8_t)(hi * 16 + lo);
    }
    memset(&s, 0, sizeof s);
    strcpy(s.voice, argv[1]);
    s.param[JP_PARAM_PITCH] = (uint8_t)speed;
    s.param[JP_PARAM_SPEED] = (uint8_t)speed;
    s.param[JP_PARAM_VOLUME] = 255;
    sink_rate = (int)lround(8000.0 * pow(2.0, ((int)speed - 128) / 128.0));
    r = engine_tms5220.speak_phonemes(&s, data, n, sink, NULL);
    free(data);
    fflush(stdout);
    fprintf(stderr, "rate %d\n", sink_rate);
    return r ? 1 : 0;
}
