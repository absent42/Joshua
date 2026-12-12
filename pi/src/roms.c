/* SPDX-License-Identifier: GPL-3.0-or-later */
#define _POSIX_C_SOURCE 200809L
#include "roms.h"

#include <dirent.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

/* The stored form of each ROM is the first entry for its bit. */
static const rom_entry table[] = {
    { ROM_CTS256A, "cts256a", 4096, 0x8a5ee8e0u, 0 },
    { ROM_AL2,     "al2",     2048, 0xb504ac15u, 0 },
    { ROM_AL2,     "al2",     2048, 0xdf8de0b0u, 1 },
    { ROM_012,     "012",     2048, 0x0de7579du, 0 },
    { ROM_012,     "012",     2048, 0x8bd786ecu, 1 },
    { ROM_CURRAH,  "currah",  2048, 0xce7cf52eu, 0 },
#ifdef JOSHUA_TEST
    { ROM_TEST,    "test",    64,   0xcbd9ecf0u, 0 },
    { ROM_TEST,    "test",    64,   0xcd226b27u, 1 },
#endif
};
#define N_TABLE (sizeof table / sizeof table[0])

typedef struct {
    uint16_t size[8];
    uint8_t data[8][ROM_MAX_SIZE];
} rom_set;

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static rom_set *cur;       /* guarded by lock; replaced only by roms_scan */
static uint8_t features;   /* written and read by the server thread only */

uint32_t roms_crc32(const uint8_t *data, size_t len)
{
    uint32_t c = 0xFFFFFFFFu;
    for (size_t i = 0; i < len; i++) {
        c ^= data[i];
        for (int k = 0; k < 8; k++)
            c = (c >> 1) ^ (0xEDB88320u & (0u - (c & 1u)));
    }
    return ~c;
}

const rom_entry *roms_identify(const uint8_t *data, size_t len)
{
    uint32_t crc = 0;
    int have = 0;
    for (size_t i = 0; i < N_TABLE; i++) {
        if (table[i].size != len)
            continue;
        if (!have) {
            crc = roms_crc32(data, len);
            have = 1;
        }
        if (table[i].crc == crc)
            return &table[i];
    }
    return NULL;
}

const rom_entry *roms_entry_for(uint8_t bit)
{
    for (size_t i = 0; i < N_TABLE; i++)
        if (table[i].bit == bit)
            return &table[i];
    return NULL;
}

static uint8_t reverse8(uint8_t b)
{
    b = (uint8_t)((b >> 4) | (b << 4));
    b = (uint8_t)(((b & 0xCC) >> 2) | ((b & 0x33) << 2));
    return (uint8_t)(((b & 0xAA) >> 1) | ((b & 0x55) << 1));
}

static int size_known(size_t n)
{
    for (size_t i = 0; i < N_TABLE; i++)
        if (table[i].size == n)
            return 1;
    return 0;
}

/* Reads a regular file of a table size; returns its length or 0. */
static size_t read_candidate(const char *path, uint8_t *buf)
{
    struct stat st;
    if (stat(path, &st) || !S_ISREG(st.st_mode) ||
        st.st_size <= 0 || st.st_size > ROM_MAX_SIZE || !size_known((size_t)st.st_size))
        return 0;
    FILE *f = fopen(path, "rb");
    if (!f)
        return 0;
    size_t n = fread(buf, 1, (size_t)st.st_size, f);
    fclose(f);
    return n == (size_t)st.st_size ? n : 0;
}

void roms_scan(const char *dir)
{
    rom_set *ns = calloc(1, sizeof *ns);
    if (!ns)
        return;
    uint8_t bits = 0;
    DIR *dp = opendir(dir);
    if (dp) {
        struct dirent *de;
        uint8_t buf[ROM_MAX_SIZE];
        char path[512];
        while ((de = readdir(dp)) != NULL) {
            /* Dotfiles are skipped: the client's temporary file is .name.rom.tmp
               and holds a valid image during an install. */
            if (de->d_name[0] == '.')
                continue;
            if (snprintf(path, sizeof path, "%s/%s", dir, de->d_name) >= (int)sizeof path)
                continue;
            size_t n = read_candidate(path, buf);
            if (!n)
                continue;
            const rom_entry *e = roms_identify(buf, n);
            if (!e || ns->size[e->bit])
                continue;
            for (size_t i = 0; i < n; i++)
                ns->data[e->bit][i] = e->reverse ? reverse8(buf[i]) : buf[i];
            ns->size[e->bit] = (uint16_t)n;
            bits |= (uint8_t)(1u << e->bit);
        }
        closedir(dp);
    }
    pthread_mutex_lock(&lock);
    rom_set *old = cur;
    cur = ns;
    pthread_mutex_unlock(&lock);
    free(old);
    features = bits;
}

uint8_t roms_features(void)
{
    return features;
}

size_t roms_copy(uint8_t bit, uint8_t *out, size_t cap)
{
    size_t n = 0;
    if (bit > 7)
        return 0;
    pthread_mutex_lock(&lock);
    if (cur && cur->size[bit] && cur->size[bit] <= cap) {
        n = cur->size[bit];
        memcpy(out, cur->data[bit], n);
    }
    pthread_mutex_unlock(&lock);
    return n;
}
