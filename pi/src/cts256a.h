/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef JOSHUA_CTS256A_H
#define JOSHUA_CTS256A_H

#include <stddef.h>
#include <stdint.h>

/* CTS256A-AL2 text to SP0256-AL2 allophone codes, by running the ROM on the
   TMS7000 core. One instance, file scope: use from one thread only. */

/* cts256a_next returns this after each CTS256A_POLL instructions with no code,
   so the caller can poll for STOP. */
#define CTS256A_POLL 100000UL
#define CTS256A_MORE 2

/* Maps the ROM at 0xF000, resets, runs through the reset announcement (a code
   written, then 100000 instructions with no outside event while port B bit 0
   is 1), discards its codes and saves the start state. The program counter
   values at which the last 50000 of those instructions start form the idle
   set. 0 on success, -1 when len is not 4096 or that takes more than 4000000
   instructions. */
int cts256a_load(const uint8_t *rom, size_t len);

/* Restores the start state and takes the text, which must stay valid until
   the conversion ends. ASCII letters are upper-cased, 0x7F and each UTF-8
   character outside ASCII become one space, a space follows every 32nd letter
   of an unbroken run of letters, and a carriage return follows the text. */
void cts256a_begin(const uint8_t *text, size_t len);

/* 1 with a code; CTS256A_MORE after each CTS256A_POLL instructions; 0 at the
   end, once the carriage return was read and no code waits: either port B
   bit 0 is 1 and the last 4096 instructions started in the idle set with no
   outside event (off when JOSHUA_CTS_END is "count" in test builds), or 500000
   instructions passed with no outside event; -1 on failure: no image loaded,
   or 20000000 instructions (JOSHUA_CTS_GUARD in test builds) since
   cts256a_begin. */
int cts256a_next(uint8_t *code);

/* Largest count of instructions between outside events since cts256a_begin. */
unsigned long cts256a_max_gap(void);

/* Instructions run since cts256a_begin; an interrupt entry counts as one. */
unsigned long cts256a_instructions(void);

/* Instructions run when the first code of this conversion was returned; 0 if
   none yet. */
unsigned long cts256a_first_code(void);

#endif
