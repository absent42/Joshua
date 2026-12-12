/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Currah MicroSpeech voice: string parser over the unit's ROM tables, and
   synthesis through the exact SP0256 at the unit's two clocks. */
#ifndef JOSHUA_CURRAH_H
#define JOSHUA_CURRAH_H

#include <stddef.h>
#include <stdint.h>

#include "engine.h"

/* Rate of the low clock's samples at speed 128, before rounding. */
#define CURRAH_RATE 9775.64

/* Size of the unit's program ROM. */
#define CURRAH_ROM_LEN 2048

/* Parses a Currah string with the tables of rom (the 2048-byte program ROM).
   Writes one byte per allophone (bits 0 to 5, bit 6 high intonation), the
   added PA1 included. Returns the count; -1 on an error in the string, with
   *bad_at (when not NULL) set to the offset where the unit writes its '?';
   -2 when the bytes exceed cap, found in string order as the unit's buffer
   limit is. Reads no byte past text + len. Pure: any thread. */
int currah_parse_at(const uint8_t *rom, const uint8_t *text, size_t len,
                    uint8_t *out, size_t cap, size_t *bad_at);

/* currah_parse_at without the offset: -1 on an error or when cap is too small. */
int currah_parse(const uint8_t *rom, const uint8_t *text, size_t len,
                 uint8_t *out, size_t cap);

/* The unit's key echo bytes for a LAST K code: a to z folded to upper case,
   0x80-0xA4 to 0x80, other codes through the 13-entry map at 1069, then the
   entry in the key table at 1095, last byte with bit 7 set as held. Returns
   the count, 0 when the table has no entry, or -1 when it exceeds cap. Pure:
   any thread. */
int currah_key(const uint8_t *rom, uint8_t code, uint8_t *out, size_t cap);

/* Speaks bytes in the parser's form through the exact SP0256 with the AL2
   image, one byte per 20 ms frame once the chip has ended the byte before,
   which it holds meanwhile, then PA1; at the low clock (3.05 MHz) or high
   clock (3.26 MHz) by bit 6, gliding between them. Samples go to the sink
   at rate. 0 done, 1 failed or aborted. Uses the exact chip: one thread. */
int currah_speak(const uint8_t *al2_rom, size_t rom_len, const uint8_t *bytes,
                 size_t n, int rate, pcm_sink sink, void *ctx);

/* currah_speak in calls: currah_begin loads the image and starts the chip,
   then each currah_more plays bytes on from where the call before ended.
   With last zero it ends where the PA1 would be written, keeping the state;
   with last non-zero it writes the PA1 and ends once it is spoken. Bytes
   split over calls give the samples of currah_speak with all of them. */
void currah_begin(const uint8_t *al2_rom, size_t rom_len);
int currah_more(const uint8_t *bytes, size_t n, int last, int rate, pcm_sink sink,
                void *ctx);

#ifdef JOSHUA_TEST
/* Called by currah_more when set: 'W' at each chip write with the code
   written, 'E' each time the busy bit clears (code 0). frame is the index of
   the 20 ms frame and ms100 the time in 1/100 ms, both from the stream's
   start at currah_begin. */
extern void (*currah_trace)(char kind, long frame, long ms100, uint8_t code);
#endif

#endif
