/* SPDX-License-Identifier: GPL-3.0-or-later */
/* cts_dump <romfile> <text> [<text> ...] | cts_dump <romfile> -f <file>
   Converts each text through the CTS256A-AL2 in one process: a line of codes
   as hex pairs separated by spaces, then "gap <n>", per text, and
   "instructions <n>" (instructions to the end) per text on stderr. Exit 0
   done; 1 the ROM did not load or a conversion failed; 2 bad arguments or
   files. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cts256a.h"

static uint8_t *read_file(const char *path, size_t *len, size_t max)
{
    FILE *f = fopen(path, "rb");
    uint8_t *buf;
    size_t cap = 4096, n = 0;
    if (!f)
        return NULL;
    buf = malloc(cap);
    while (buf) {
        if (n == cap) {
            uint8_t *nb = cap * 2 > max ? NULL : realloc(buf, cap * 2);
            if (!nb) {
                free(buf);
                buf = NULL;
                break;
            }
            buf = nb;
            cap *= 2;
        }
        size_t r = fread(buf + n, 1, cap - n, f);
        if (!r)
            break;
        n += r;
    }
    fclose(f);
    *len = n;
    return buf;
}

static int convert(const uint8_t *text, size_t len)
{
    uint8_t code;
    int r, first = 1;
    cts256a_begin(text, len);
    while ((r = cts256a_next(&code)) != 0) {
        if (r < 0) {
            printf("\n");
            fprintf(stderr, "conversion failed after %lu instructions\n", cts256a_instructions());
            return 1;
        }
        if (r == 1) {
            printf(first ? "%02x" : " %02x", code);
            first = 0;
        }
    }
    printf("\ngap %lu\n", cts256a_max_gap());
    fprintf(stderr, "instructions %lu\n", cts256a_instructions());
    return 0;
}

int main(int argc, char **argv)
{
    uint8_t *rom, *text;
    size_t rlen, tlen;
    int rc = 0;

    if (argc < 3 || (!strcmp(argv[2], "-f") && argc != 4))
        return 2;
    rom = read_file(argv[1], &rlen, 1u << 16);
    if (!rom)
        return 2;
    if (cts256a_load(rom, rlen)) {
        fprintf(stderr, "ROM did not load\n");
        free(rom);
        return 1;
    }
    free(rom);
    if (!strcmp(argv[2], "-f")) {
        text = read_file(argv[3], &tlen, 1u << 24);
        if (!text)
            return 2;
        rc = convert(text, tlen);
        free(text);
        return rc;
    }
    for (int i = 2; i < argc && !rc; i++)
        rc = convert((const uint8_t *)argv[i], strlen(argv[i]));
    return rc;
}
