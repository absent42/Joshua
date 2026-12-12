/* SPDX-License-Identifier: MIT
 * Copyright 2026 Memotech-Bill
 */
#ifndef JOSHUA_SP0256_TABLE_H
#define JOSHUA_SP0256_TABLE_H

#include <stddef.h>
#include <stdint.h>

/* Allophone codes in the recorded table: 0 to 92. */
#define SP_TABLE_CODES 93

/* Synthesises codes at rate_hz from the recorded table; -1 when a code is
   out of range, 1 when the sink aborts, else 0. */
int sp0256_table_speak(const uint8_t *codes, size_t n, int rate,
                       int (*sink)(void *ctx, const int16_t *mono, size_t n, int rate_hz),
                       void *ctx);

/* State carried from the end of one call to the next: the noise generator,
   and the filter's delay index, which has no effect on the output as the
   delays are cleared at each code. */
typedef struct {
    uint32_t rnd;
    int idl;
} sp0256_table_state;

/* The state at the start of speech. */
void sp0256_table_begin(sp0256_table_state *st);

/* sp0256_table_speak from and into st: codes split over calls give the
   samples of one call with all of them. */
int sp0256_table_run(sp0256_table_state *st, const uint8_t *codes, size_t n, int rate,
                     int (*sink)(void *ctx, const int16_t *mono, size_t n, int rate_hz),
                     void *ctx);

#endif
