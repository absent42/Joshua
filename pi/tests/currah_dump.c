/* SPDX-License-Identifier: GPL-3.0-or-later */
/* currah_dump <romfile> <string>
   Parses a Currah string with the tables of the ROM image: the bytes as hex
   pairs on one line, or "error". The string is copied to end at the last byte
   of a page whose next page is inaccessible, with no terminator, so a read
   past its end is a fault. Exit 0 parsed; 1 error; 2 bad arguments or files.
   currah_dump -t <romdir> <hex>
   Speaks the bytes through currah_speak with the AL2 image held in romdir and
   prints its trace, one line per call: "W <frame> <code>" at each chip write,
   "E <ms>" each time the busy bit clears. Exit 0 done; 1 currah_speak failed;
   2 bad arguments or no AL2 image.
   currah_dump -e <romfile> <string>
   Parses as the CURRAH command does, with room for JP_CURRAH_MAX bytes: the
   bytes, "bad N" with the offset of the unit's '?', or "long". Exit 0
   parsed; 1 bad or long; 2 bad arguments or files.
   currah_dump -k <romfile> <hex>
   Key echo bytes for the key code as hex pairs on one line, empty when the
   table has none. Exit 0 done; 2 bad arguments or files. */
#define _DEFAULT_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#include "currah.h"
#include "joshua_proto.h"
#include "roms.h"

#define ROM_LEN CURRAH_ROM_LEN

static int discard(void *ctx, const int16_t *mono, size_t n, int rate_hz)
{
    (void)ctx;
    (void)mono;
    (void)n;
    (void)rate_hz;
    return 0;
}

static void print_trace(char kind, long frame, long ms100, uint8_t code)
{
    if (kind == 'W')
        printf("W %ld %02x\n", frame, code);
    else
        printf("E %ld.%02ld\n", ms100 / 100, ms100 % 100);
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

static int speak_trace(const char *romdir, const char *hex)
{
    uint8_t rom[ROM_MAX_SIZE], *bytes;
    size_t len = strlen(hex), rom_len, n;
    int rc;

    if (len % 2)
        return 2;
    roms_scan(romdir);
    rom_len = roms_copy(ROM_AL2, rom, sizeof rom);
    if (!rom_len)
        return 2;
    n = len / 2;
    bytes = malloc(n ? n : 1);
    if (!bytes)
        return 2;
    for (size_t i = 0; i < n; i++) {
        int h = hexval(hex[2 * i]), l = hexval(hex[2 * i + 1]);
        if (h < 0 || l < 0) {
            free(bytes);
            return 2;
        }
        bytes[i] = (uint8_t)(h << 4 | l);
    }
    currah_trace = print_trace;
    rc = currah_speak(rom, rom_len, bytes, n, 9776, discard, NULL);
    free(bytes);
    return rc ? 1 : 0;
}

static void print_bytes(const uint8_t *b, int n)
{
    for (int i = 0; i < n; i++)
        printf(i ? " %02x" : "%02x", b[i]);
    printf("\n");
}

static int load_rom(const char *path, uint8_t *rom)
{
    FILE *f = fopen(path, "rb");
    size_t got;

    if (!f)
        return -1;
    got = fread(rom, 1, ROM_LEN, f);
    fclose(f);
    return got == ROM_LEN ? 0 : -1;
}

/* s copied to end at the last byte of a page whose next page is inaccessible. */
static const uint8_t *guarded(const char *s, size_t len)
{
    long page = sysconf(_SC_PAGESIZE);
    uint8_t *map;

    if (page <= 0 || len > (size_t)page)
        return NULL;
    map = mmap(NULL, 2 * (size_t)page, PROT_READ | PROT_WRITE,
               MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (map == MAP_FAILED || mprotect(map + page, (size_t)page, PROT_NONE))
        return NULL;
    memcpy(map + page - len, s, len);
    return map + page - len;
}

static int key_bytes(const char *romfile, const char *hex)
{
    uint8_t rom[ROM_LEN], out[JP_CURRAH_MAX];
    char *end;
    unsigned long code = strtoul(hex, &end, 16);
    int n;

    if (!*hex || *end || code > 0xFF || load_rom(romfile, rom))
        return 2;
    n = currah_key(rom, (uint8_t)code, out, sizeof out);
    if (n < 0)
        return 2;
    print_bytes(out, n);
    return 0;
}

static int outcome(const char *romfile, const char *s)
{
    uint8_t rom[ROM_LEN], out[JP_CURRAH_MAX];
    size_t len = strlen(s), bad_at;
    const uint8_t *text = guarded(s, len);
    int n;

    if (!text || load_rom(romfile, rom))
        return 2;
    n = currah_parse_at(rom, text, len, out, sizeof out, &bad_at);
    if (n == -1) {
        printf("bad %zu\n", bad_at);
        return 1;
    }
    if (n < 0) {
        printf("long\n");
        return 1;
    }
    print_bytes(out, n);
    return 0;
}

int main(int argc, char **argv)
{
    uint8_t rom[ROM_LEN], *out;
    const uint8_t *text;
    size_t len, cap;
    int n;

    if (argc == 4 && !strcmp(argv[1], "-t"))
        return speak_trace(argv[2], argv[3]);
    if (argc == 4 && !strcmp(argv[1], "-k"))
        return key_bytes(argv[2], argv[3]);
    if (argc == 4 && !strcmp(argv[1], "-e"))
        return outcome(argv[2], argv[3]);
    if (argc != 3 || load_rom(argv[1], rom))
        return 2;
    len = strlen(argv[2]);
    text = guarded(argv[2], len);
    if (!text)
        return 2;

    cap = 2 * len + 1;
    out = malloc(cap);
    if (!out)
        return 2;
    n = currah_parse(rom, text, len, out, cap);
    if (n < 0) {
        printf("error\n");
        free(out);
        return 1;
    }
    print_bytes(out, n);
    free(out);
    return 0;
}
