/* SPDX-License-Identifier: BSD-3-Clause */
/* Copyright-holders: hap, Tim Lindner. Ported from MAME src/devices/cpu/tms7000
   (tms7000.cpp, tms7000.h, tms7000op.cpp), mamedev/mame commit
   8297953c92403285f5d779c898c1de3e15697c7c. */
#ifndef JOSHUA_TMS7000_H
#define JOSHUA_TMS7000_H

#include <stdint.h>

/* TMS7041 arrangement: 128 bytes internal RAM at 0x0000-0x007F (A is 0x00,
   B is 0x01), 0x0080-0x00FF reads 0 and ignores writes, peripheral file
   0x0100-0x010B and 0x0110-0x0117. read and write serve every other address,
   which includes the rest of 0x0100-0x01FF, as in MAME's memory map.
   Ports are 0 (A) to 3 (D). Timers, the serial port (reads 0, writes
   ignored), the data direction registers (fixed at A, C, D 0x00 and B 0xFF,
   their values after reset) and the CMOS and 70Cx2 variants are left out. */
typedef struct {
    uint8_t (*read)(void *ctx, uint16_t addr);
    void (*write)(void *ctx, uint16_t addr, uint8_t v);
    uint8_t (*port_in)(void *ctx, int port);
    void (*port_out)(void *ctx, int port, uint8_t v);
    void *ctx;
} tms7000_bus;

/* Plain data apart from bus: a snapshot is a struct copy. */
typedef struct tms7000 {
    const tms7000_bus *bus;
    uint16_t pc;
    uint8_t sp;
    uint8_t sr;
    uint8_t op;
    uint8_t ram[128];
    uint8_t io_control[2]; /* IOCNT0, IOCNT1 */
    uint8_t port_latch[4];
    uint8_t irq_state[2];  /* INT1, INT3 line levels */
    uint8_t idle_state;
    uint8_t taken;         /* INT number (1-5) vectored in the last step, 0 none */
    uint64_t cycles;       /* total machine cycles since init */
} tms7000;

/* Power-on state, all zero; bus is kept. Call tms7000_reset next. */
void tms7000_init(tms7000 *c, const tms7000_bus *bus);

/* MAME device_reset: port writes, ST 0, SP 0xFF, trap 0 through 0xFFFE. */
void tms7000_reset(tms7000 *c);

/* Takes a pending enabled interrupt, else executes one instruction (which
   may itself vector, as EINT, RETI, POP ST and IOCNT0 writes check).
   Returns the cycles used. IDLE re-executes until an interrupt is taken. */
int tms7000_step(tms7000 *c);

/* line 1 (INT1) or 3 (INT3), state 0 low, else high. The IOCNT0 flag
   follows the line; the interrupt is taken at the start of the next step.
   Hold the line until the interrupt is taken (`taken` shows it): a pulse
   raised and lowered with no step between is lost. */
void tms7000_set_irq(tms7000 *c, int line, int state);

#endif
