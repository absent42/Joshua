/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef JOSHUA_ROMS_H
#define JOSHUA_ROMS_H

#include <stddef.h>
#include <stdint.h>

/* ROM bit numbers: the bit in the HELLO and ROMS feature byte. */
#define ROM_CTS256A 0
#define ROM_AL2 1
#define ROM_012 3
#define ROM_CURRAH 4
#ifdef JOSHUA_TEST
#define ROM_TEST 7
#endif
#define ROM_MAX_SIZE 4096

typedef struct {
    uint8_t bit;
    const char *name;
    size_t size;
    uint32_t crc;     /* CRC-32 of the file as supplied */
    uint8_t reverse;  /* 1: every byte is bit-reversed to reach the stored form */
} rom_entry;

/* CRC-32, IEEE 802.3 (as zlib). */
uint32_t roms_crc32(const uint8_t *data, size_t len);

/* The table entry whose size and CRC match, or NULL. Pure. */
const rom_entry *roms_identify(const uint8_t *data, size_t len);

/* First table entry for a bit, or NULL. */
const rom_entry *roms_entry_for(uint8_t bit);

/* Reads every regular file in dir that matches the table and swaps the new
   set in. A missing dir gives an empty set. Server thread only. */
void roms_scan(const char *dir);

/* Bitmap of the ROMs held after the last scan. Server thread only. */
uint8_t roms_features(void);

/* Copies the stored image of a ROM into out; returns its size, or 0 when
   absent or cap is too small. Any thread. */
size_t roms_copy(uint8_t bit, uint8_t *out, size_t cap);

#endif
