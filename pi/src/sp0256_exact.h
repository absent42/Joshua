/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (c) 1998-2000, Joseph Zbiciak; changes by Michel Bernard (GmEsoft). */
#ifndef JOSHUA_SP0256_EXACT_H
#define JOSHUA_SP0256_EXACT_H

#include <stddef.h>
#include <stdint.h>

/* The chip has one state, so one thread uses this unit at a time. */

/* Copies the ROM image into a 4096-byte page, zero padded; len above 4096 is cut. */
void spx_load(const uint8_t *rom, size_t len);

/* Returns the chip to its power-on state; the loaded page stays. */
void spx_reset(void);

/* Non-zero when the chip can take an address. */
int spx_lrq(void);

/* Writes an allophone address; dropped while spx_lrq() is zero. */
void spx_ald(uint8_t code);

/* One sample at the chip's rate. */
int16_t spx_sample(void);

/* Non-zero when the sequencer is halted. */
int spx_halted(void);

/* Non-zero: the halted chip keeps running repeats of its last frame, as the
   chip does, and takes a written address at the end of a repeat. Zero, the
   state after spx_reset: the halted chip is silent and a write starts it
   at once. */
void spx_looping(int on);

/* Non-zero while an address waits to be taken and, when looping, while the
   sequencer runs: the busy bit a looping chip shows its sender. */
int spx_busy(void);

/* Samples a voice may run without taking a code or ending: 600000. Test
   builds read JOSHUA_SPX_GUARD instead when it is a whole number above 0. */
long spx_guard(void);

#endif
