/* SPDX-License-Identifier: BSD-3-Clause */
/* Copyright-holders: hap, Tim Lindner. Ported from MAME src/devices/cpu/tms7000
   (tms7000.cpp, tms7000.h, tms7000op.cpp), mamedev/mame commit
   8297953c92403285f5d779c898c1de3e15697c7c. TMS7041 arrangement; timers,
   serial port, data direction registers, CMOS and 70Cx2 parts left out. */
#include "tms7000.h"

#include <string.h>

/* statusreg flags */
enum { SR_C = 0x80, SR_N = 0x40, SR_Z = 0x20, SR_I = 0x10 };

/* interrupt line indices as MAME numbers them */
enum { INT1_LINE = 0, INT3_LINE = 1 };

/* Direction registers as start-up and reset leave them; never written. */
static const uint8_t port_ddr[4] = { 0x00, 0xff, 0x00, 0x00 };

/* flag helpers */
#define GET_C()     (c->sr >> 7 & 1)
#define SET_C(x)    c->sr = (c->sr & 0x7f) | ((x) >> 1 & 0x80)
#define SET_NZ(x)   c->sr = (c->sr & 0x9f) | ((x) >> 1 & 0x40) | (((x) & 0xff) ? 0 : 0x20)
#define SET_CNZ(x)  c->sr = (c->sr & 0x1f) | ((x) >> 1 & 0xc0) | (((x) & 0xff) ? 0 : 0x20)

static void check_interrupts(tms7000 *c);
static void execute_one(tms7000 *c, uint8_t op);

/* ---------------------------------------------------------------- interrupts */

static void flag_ext_interrupt(tms7000 *c, int extline)
{
    /* set/clear for pending external interrupt */
    if (c->irq_state[extline])
        c->io_control[0] |= (0x02 << (4 * extline));
    else
        c->io_control[0] &= ~(0x02 << (4 * extline));
}

/* ---------------------------------------------------------------- peripheral file */

static uint8_t pf_r(tms7000 *c, uint8_t offset)
{
    switch (offset) {
    /* i/o control */
    case 0x00: case 0x10:
        return c->io_control[offset >> 4];

    /* port data; port B is write-only, reading returns the output latch */
    case 0x04: case 0x06: case 0x08: case 0x0a: {
        int port = offset / 2 - 2;
        return (c->bus->port_in(c->bus->ctx, port) & ~port_ddr[port]) |
               (c->port_latch[port] & port_ddr[port]);
    }

    /* port direction */
    case 0x05: case 0x09: case 0x0b:
        return port_ddr[offset / 2 - 2];

    default:
        break;
    }
    return 0;
}

static void pf_w(tms7000 *c, uint8_t offset, uint8_t data)
{
    switch (offset) {
    /* IOCNT0: d0,d2,d4 INT1,2,3 enable; d1,d3,d5 flag, write 1 to clear */
    case 0x00:
        c->io_control[0] = (c->io_control[0] & (~data & 0x2a)) | (data & 0xd5);

        /* possibly need to reactivate flags */
        if (data & 0x02)
            flag_ext_interrupt(c, INT1_LINE);
        if (data & 0x20)
            flag_ext_interrupt(c, INT3_LINE);

        check_interrupts(c);
        break;

    /* IOCNT1: d0,d2 INT4,5 enable; d1,d3 flag, write 1 to clear */
    case 0x10:
        c->io_control[1] = (c->io_control[1] & (~data & 0x0a)) | (data & 0x05);
        check_interrupts(c);
        break;

    /* port data */
    case 0x04: case 0x06: case 0x08: case 0x0a: {
        int port = offset / 2 - 2;
        c->bus->port_out(c->bus->ctx, port, data & port_ddr[port]);
        c->port_latch[port] = data;
        break;
    }

    /* timers, direction registers, serial port: ignored */
    default:
        break;
    }
}

/* ---------------------------------------------------------------- memory map */

static uint8_t read_byte(tms7000 *c, uint16_t address)
{
    if (address < 0x0080)
        return c->ram[address];
    if (address < 0x0100)
        return 0; /* unmapped register file */
    if (address <= 0x010b || (address >= 0x0110 && address <= 0x0117))
        return pf_r(c, address - 0x0100);
    return c->bus->read(c->bus->ctx, address);
}

static void write_byte(tms7000 *c, uint16_t address, uint8_t data)
{
    if (address < 0x0080) {
        c->ram[address] = data;
        return;
    }
    if (address < 0x0100)
        return; /* unmapped register file */
    if (address <= 0x010b || (address >= 0x0110 && address <= 0x0117)) {
        pf_w(c, address - 0x0100, data);
        return;
    }
    c->bus->write(c->bus->ctx, address, data);
}

/* internal read/write */
static uint8_t read_r8(tms7000 *c, uint8_t address) { return read_byte(c, address); }
static void write_r8(tms7000 *c, uint8_t address, uint8_t data) { write_byte(c, address, data); }

static uint16_t read_r16(tms7000 *c, uint8_t address)
{
    return read_byte(c, (address - 1) & 0xff) << 8 | read_byte(c, address);
}

static void write_r16(tms7000 *c, uint8_t address, uint16_t data)
{
    write_byte(c, (address - 1) & 0xff, data >> 8 & 0xff);
    write_byte(c, address, data & 0xff);
}

static uint8_t read_p(tms7000 *c, uint8_t address) { return read_byte(c, 0x100 + address); }
static void write_p(tms7000 *c, uint8_t address, uint8_t data) { write_byte(c, 0x100 + address, data); }

static uint8_t read_mem8(tms7000 *c, uint16_t address) { return read_byte(c, address); }
static void write_mem8(tms7000 *c, uint16_t address, uint8_t data) { write_byte(c, address, data); }

static uint16_t read_mem16(tms7000 *c, uint16_t address)
{
    return read_byte(c, address) << 8 | read_byte(c, (address + 1) & 0xffff);
}

static void write_mem16(tms7000 *c, uint16_t address, uint16_t data)
{
    write_byte(c, address, data >> 8 & 0xff);
    write_byte(c, (address + 1) & 0xffff, data & 0xff);
}

static uint8_t imm8(tms7000 *c) { return read_byte(c, c->pc++); }

static uint16_t imm16(tms7000 *c)
{
    uint16_t ret = read_byte(c, c->pc++) << 8;
    return ret | read_byte(c, c->pc++);
}

static uint8_t pull8(tms7000 *c) { return read_byte(c, c->sp--); }
static void push8(tms7000 *c, uint8_t data) { write_byte(c, ++c->sp, data); }

static uint16_t pull16(tms7000 *c)
{
    uint16_t ret = read_byte(c, c->sp--);
    return ret | read_byte(c, c->sp--) << 8;
}

static void push16(tms7000 *c, uint16_t data)
{
    write_byte(c, ++c->sp, data >> 8 & 0xff);
    write_byte(c, ++c->sp, data & 0xff);
}

/* ---------------------------------------------------------------- interrupts */

static void do_interrupt(tms7000 *c, int irqline)
{
    if (c->idle_state) {
        c->cycles += 17;
        c->pc++;
        c->idle_state = 0;
    } else {
        c->cycles += 19;
    }

    c->taken = (uint8_t)(irqline + 1);

    push8(c, c->sr);
    push16(c, c->pc);
    c->sr = 0;
    c->pc = read_mem16(c, 0xfffc - irqline * 2);
}

static void check_interrupts(tms7000 *c)
{
    /* global interrupt bit */
    if (!(c->sr & SR_I))
        return;

    /* INT 1,2,3 are in IOCNT0 d0-d5, INT 4,5 in IOCNT1 d0-d3 */
    for (int irqline = 0; irqline < 5; irqline++) {
        int shift = (irqline > 2) ? irqline * 2 - 6 : irqline * 2;
        if ((c->io_control[irqline > 2] >> shift & 3) == 3) {
            /* ack */
            c->io_control[irqline > 2] &= ~(0x02 << shift);
            if (irqline == 0 || irqline == 2)
                flag_ext_interrupt(c, irqline / 2);

            do_interrupt(c, irqline);
            return;
        }
    }
}

/* ---------------------------------------------------------------- addressing modes */

#define WB_NO -1
typedef int (*op_func)(tms7000 *c, uint8_t param1, uint8_t param2);

/* not all opcodes have a write cycle */
#define AM_WB(write_func, address, param1, param2) \
    int result = op(c, param1, param2); \
    if (result > WB_NO) write_func(c, address, (uint8_t)result)

static void am_a(tms7000 *c, op_func op)
{
    c->cycles += 5;
    AM_WB(write_r8, 0, read_r8(c, 0), 0);
}

static void am_b(tms7000 *c, op_func op)
{
    c->cycles += 5;
    AM_WB(write_r8, 1, read_r8(c, 1), 0);
}

static void am_r(tms7000 *c, op_func op)
{
    c->cycles += 7;
    uint8_t r = imm8(c);
    AM_WB(write_r8, r, read_r8(c, r), 0);
}

static void am_a2a(tms7000 *c, op_func op)
{
    c->cycles += 6;
    AM_WB(write_r8, 0, read_r8(c, 0), read_r8(c, 0));
}

static void am_a2b(tms7000 *c, op_func op)
{
    c->cycles += 6;
    AM_WB(write_r8, 1, read_r8(c, 1), read_r8(c, 0));
}

static void am_a2p(tms7000 *c, op_func op)
{
    c->cycles += 10;
    uint8_t r = imm8(c);
    AM_WB(write_p, r, read_p(c, r), read_r8(c, 0));
}

static void am_a2r(tms7000 *c, op_func op)
{
    c->cycles += 8;
    uint8_t r = imm8(c);
    AM_WB(write_r8, r, read_r8(c, r), read_r8(c, 0));
}

static void am_b2a(tms7000 *c, op_func op)
{
    c->cycles += 5;
    AM_WB(write_r8, 0, read_r8(c, 0), read_r8(c, 1));
}

static void am_b2b(tms7000 *c, op_func op)
{
    c->cycles += 6;
    AM_WB(write_r8, 1, read_r8(c, 1), read_r8(c, 1));
}

static void am_b2r(tms7000 *c, op_func op)
{
    c->cycles += 7;
    uint8_t r = imm8(c);
    AM_WB(write_r8, r, read_r8(c, r), read_r8(c, 1));
}

static void am_b2p(tms7000 *c, op_func op)
{
    c->cycles += 9;
    uint8_t r = imm8(c);
    AM_WB(write_p, r, read_p(c, r), read_r8(c, 1));
}

static void am_r2a(tms7000 *c, op_func op)
{
    c->cycles += 8;
    AM_WB(write_r8, 0, read_r8(c, 0), read_r8(c, imm8(c)));
}

static void am_r2b(tms7000 *c, op_func op)
{
    c->cycles += 8;
    AM_WB(write_r8, 1, read_r8(c, 1), read_r8(c, imm8(c)));
}

static void am_r2r(tms7000 *c, op_func op)
{
    c->cycles += 10;
    uint8_t param2 = read_r8(c, imm8(c));
    uint8_t r = imm8(c);
    AM_WB(write_r8, r, read_r8(c, r), param2);
}

static void am_i2a(tms7000 *c, op_func op)
{
    c->cycles += 7;
    AM_WB(write_r8, 0, read_r8(c, 0), imm8(c));
}

static void am_i2b(tms7000 *c, op_func op)
{
    c->cycles += 7;
    AM_WB(write_r8, 1, read_r8(c, 1), imm8(c));
}

static void am_i2r(tms7000 *c, op_func op)
{
    c->cycles += 9;
    uint8_t param2 = imm8(c);
    uint8_t r = imm8(c);
    AM_WB(write_r8, r, read_r8(c, r), param2);
}

static void am_i2p(tms7000 *c, op_func op)
{
    c->cycles += 11;
    uint8_t param2 = imm8(c);
    uint8_t r = imm8(c);
    AM_WB(write_p, r, read_p(c, r), param2);
}

static void am_p2a(tms7000 *c, op_func op)
{
    c->cycles += 9;
    AM_WB(write_r8, 0, read_r8(c, 0), read_p(c, imm8(c)));
}

static void am_p2b(tms7000 *c, op_func op)
{
    c->cycles += 8;
    AM_WB(write_r8, 1, read_r8(c, 1), read_p(c, imm8(c)));
}

/* ---------------------------------------------------------------- common opcodes */

/* 1 param */
static int op_clr(tms7000 *c, uint8_t param1, uint8_t param2)
{
    (void)param1; (void)param2;
    uint8_t t = 0;
    SET_CNZ(t);
    return t;
}

static int op_dec(tms7000 *c, uint8_t param1, uint8_t param2)
{
    (void)param2;
    uint16_t t = param1 - 1;
    SET_NZ(t);
    SET_C(~t);
    return t;
}

static int op_inc(tms7000 *c, uint8_t param1, uint8_t param2)
{
    (void)param2;
    uint16_t t = param1 + 1;
    SET_CNZ(t);
    return t;
}

static int op_inv(tms7000 *c, uint8_t param1, uint8_t param2)
{
    (void)param2;
    uint8_t t = ~param1;
    SET_CNZ(t);
    return t;
}

static int op_rl(tms7000 *c, uint8_t param1, uint8_t param2)
{
    (void)param2;
    uint16_t t = param1 << 1 | param1 >> 7;
    SET_CNZ(t);
    return t;
}

static int op_rlc(tms7000 *c, uint8_t param1, uint8_t param2)
{
    (void)param2;
    uint16_t t = param1 << 1 | GET_C();
    SET_CNZ(t);
    return t;
}

static int op_rr(tms7000 *c, uint8_t param1, uint8_t param2)
{
    (void)param2;
    uint16_t t = param1 >> 1 | param1 << 8 | (param1 << 7 & 0x80);
    SET_CNZ(t);
    return t;
}

static int op_rrc(tms7000 *c, uint8_t param1, uint8_t param2)
{
    (void)param2;
    uint16_t t = param1 >> 1 | param1 << 8 | GET_C() << 7;
    SET_CNZ(t);
    return t;
}

static int op_swap(tms7000 *c, uint8_t param1, uint8_t param2)
{
    (void)param2;
    c->cycles += 3;
    uint16_t t = param1 >> 4 | param1 << 4;
    SET_CNZ(t);
    return t;
}

static int op_xchb(tms7000 *c, uint8_t param1, uint8_t param2)
{
    (void)param2;
    c->cycles += 1;
    uint8_t t = read_r8(c, 1);
    SET_CNZ(t);
    write_r8(c, 1, param1);
    return t;
}

/* 2 params */
static int op_adc(tms7000 *c, uint8_t param1, uint8_t param2)
{
    uint16_t t = param1 + param2 + GET_C();
    SET_CNZ(t);
    return t;
}

static int op_add(tms7000 *c, uint8_t param1, uint8_t param2)
{
    uint16_t t = param1 + param2;
    SET_CNZ(t);
    return t;
}

static int op_and(tms7000 *c, uint8_t param1, uint8_t param2)
{
    uint8_t t = param1 & param2;
    SET_CNZ(t);
    return t;
}

static int op_cmp(tms7000 *c, uint8_t param1, uint8_t param2)
{
    uint16_t t = param1 - param2;
    SET_NZ(t);
    SET_C(~t);
    return WB_NO;
}

static int op_mpy(tms7000 *c, uint8_t param1, uint8_t param2)
{
    c->cycles += 39;
    uint16_t t = param1 * param2;
    SET_CNZ(t >> 8);
    write_mem16(c, 0, t); /* always writes result to regs A-B */
    return WB_NO;
}

static int op_mov(tms7000 *c, uint8_t param1, uint8_t param2)
{
    (void)param1;
    uint8_t t = param2;
    SET_CNZ(t);
    return t;
}

static int op_or(tms7000 *c, uint8_t param1, uint8_t param2)
{
    uint8_t t = param1 | param2;
    SET_CNZ(t);
    return t;
}

static int op_sbb(tms7000 *c, uint8_t param1, uint8_t param2)
{
    uint16_t t = param1 - param2 - (!GET_C());
    SET_NZ(t);
    SET_C(~t);
    return t;
}

static int op_sub(tms7000 *c, uint8_t param1, uint8_t param2)
{
    uint16_t t = param1 - param2;
    SET_NZ(t);
    SET_C(~t);
    return t;
}

static int op_xor(tms7000 *c, uint8_t param1, uint8_t param2)
{
    uint8_t t = param1 ^ param2;
    SET_CNZ(t);
    return t;
}

/* BCD arithmetic */
static const uint8_t lut_bcd_out[6] = { 0x00, 0x06, 0x00, 0x66, 0x60, 0x66 };

static int op_dac(tms7000 *c, uint8_t param1, uint8_t param2)
{
    c->cycles += 2;
    int cy = GET_C();

    uint8_t h1 = param1 >> 4 & 0xf;
    uint8_t l1 = param1 >> 0 & 0xf;
    uint8_t h2 = param2 >> 4 & 0xf;
    uint8_t l2 = param2 >> 0 & 0xf;

    /* compute bcd constant */
    uint8_t d = ((l1 + l2 + cy) < 10) ? 0 : 1;
    if ((h1 + h2) == 9)
        d |= 2;
    else if ((h1 + h2) > 9)
        d |= 4;

    uint8_t t = param1 + param2 + cy + lut_bcd_out[d];
    SET_CNZ(t);
    if (d > 2)
        c->sr |= SR_C;

    return t;
}

static int op_dsb(tms7000 *c, uint8_t param1, uint8_t param2)
{
    c->cycles += 2;
    int cy = !GET_C();

    uint8_t h1 = param1 >> 4 & 0xf;
    uint8_t l1 = param1 >> 0 & 0xf;
    uint8_t h2 = param2 >> 4 & 0xf;
    uint8_t l2 = param2 >> 0 & 0xf;

    /* compute bcd constant */
    uint8_t d = ((l1 - cy) >= l2) ? 0 : 1;
    if (h1 == h2)
        d |= 2;
    else if (h1 < h2)
        d |= 4;

    uint8_t t = param1 - param2 - cy - lut_bcd_out[d];
    SET_CNZ(t);
    if (d <= 2)
        c->sr |= SR_C;

    return t;
}

/* branches */
static void shortbranch(tms7000 *c, int check)
{
    c->cycles += 2;
    int8_t d = (int8_t)imm8(c);

    if (check) {
        c->pc += d;
        c->cycles += 2;
    }
}

static void jmp(tms7000 *c, int check)
{
    c->cycles += 3;
    shortbranch(c, check);
}

static int op_djnz(tms7000 *c, uint8_t param1, uint8_t param2)
{
    (void)param2;
    uint16_t t = param1 - 1;
    shortbranch(c, t != 0);
    return t;
}

static int op_btjo(tms7000 *c, uint8_t param1, uint8_t param2)
{
    uint8_t t = param1 & param2;
    SET_CNZ(t);
    shortbranch(c, t != 0);
    return WB_NO;
}

static int op_btjz(tms7000 *c, uint8_t param1, uint8_t param2)
{
    uint8_t t = ~param1 & param2;
    SET_CNZ(t);
    shortbranch(c, t != 0);
    return WB_NO;
}

/* ---------------------------------------------------------------- other opcodes */

/* dec double; decd_a, decd_b, decd_r differ only in register and cycles */
static void decd(tms7000 *c, uint8_t r)
{
    uint32_t t = read_r16(c, r) - 1;
    write_r16(c, r, t);
    SET_NZ(t >> 8);
    SET_C(~(t >> 8));
}

/* cmpa extended */
static void cmpa(tms7000 *c, uint8_t v)
{
    uint16_t t = read_r8(c, 0) - v;
    SET_NZ(t);
    SET_C(~t);
}

/* lda extended */
static void lda(tms7000 *c, uint8_t t)
{
    write_r8(c, 0, t);
    SET_CNZ(t);
}

/* sta extended */
static void sta(tms7000 *c, uint16_t address)
{
    uint8_t t = read_r8(c, 0);
    write_mem8(c, address, t);
    SET_CNZ(t);
}

/* mov double: source first, then the destination operand byte */
static void movd(tms7000 *c, uint16_t t)
{
    write_r16(c, imm8(c), t);
    SET_CNZ(t >> 8);
}

static void call(tms7000 *c, uint16_t t)
{
    push16(c, c->pc);
    c->pc = t;
}

static void trap(tms7000 *c, uint8_t address)
{
    c->cycles += 14;
    push16(c, c->pc);
    c->pc = read_mem16(c, 0xff00 | address);
}

static void reti(tms7000 *c)
{
    c->cycles += 9;
    c->pc = pull16(c);
    c->sr = pull8(c) & 0xf0;
    check_interrupts(c);
}

/* pop to a register */
static void pop_r8(tms7000 *c, uint8_t r, uint8_t t)
{
    write_r8(c, r, t);
    SET_CNZ(t);
}

/* push a register */
static void push_r8(tms7000 *c, uint8_t r)
{
    uint8_t t = read_r8(c, r);
    push8(c, t);
    SET_CNZ(t);
}

static void execute_one(tms7000 *c, uint8_t op)
{
    switch (op) {
    case 0x00: c->cycles += 5; break; /* nop */
    case 0x01: c->cycles += 6; c->pc--; c->idle_state = 1; break; /* idle */
    case 0x05: /* eint */
        c->cycles += 5;
        c->sr |= (SR_N | SR_Z | SR_C | SR_I);
        check_interrupts(c);
        break;
    case 0x06: c->cycles += 5; c->sr &= ~(SR_N | SR_Z | SR_C | SR_I); break; /* dint */
    case 0x07: c->cycles += 5; c->sr = (c->sr & ~SR_N) | SR_C | SR_Z; break; /* setc */
    case 0x08: /* pop st */
        c->cycles += 6;
        c->sr = pull8(c) & 0xf0;
        check_interrupts(c);
        break;
    case 0x09: c->cycles += 6; write_r8(c, 1, c->sp); break; /* stsp */
    case 0x0a: c->cycles += 7; c->pc = pull16(c); break; /* rets */
    case 0x0b: reti(c); break;
    case 0x0d: c->cycles += 5; c->sp = read_r8(c, 1); break; /* ldsp */
    case 0x0e: c->cycles += 6; push8(c, c->sr); break; /* push st */

    case 0x12: am_r2a(c, op_mov); break;
    case 0x13: am_r2a(c, op_and); break;
    case 0x14: am_r2a(c, op_or); break;
    case 0x15: am_r2a(c, op_xor); break;
    case 0x16: am_r2a(c, op_btjo); break;
    case 0x17: am_r2a(c, op_btjz); break;
    case 0x18: am_r2a(c, op_add); break;
    case 0x19: am_r2a(c, op_adc); break;
    case 0x1a: am_r2a(c, op_sub); break;
    case 0x1b: am_r2a(c, op_sbb); break;
    case 0x1c: am_r2a(c, op_mpy); break;
    case 0x1d: am_r2a(c, op_cmp); break;
    case 0x1e: am_r2a(c, op_dac); break;
    case 0x1f: am_r2a(c, op_dsb); break;

    case 0x22: am_i2a(c, op_mov); break;
    case 0x23: am_i2a(c, op_and); break;
    case 0x24: am_i2a(c, op_or); break;
    case 0x25: am_i2a(c, op_xor); break;
    case 0x26: am_i2a(c, op_btjo); break;
    case 0x27: am_i2a(c, op_btjz); break;
    case 0x28: am_i2a(c, op_add); break;
    case 0x29: am_i2a(c, op_adc); break;
    case 0x2a: am_i2a(c, op_sub); break;
    case 0x2b: am_i2a(c, op_sbb); break;
    case 0x2c: am_i2a(c, op_mpy); break;
    case 0x2d: am_i2a(c, op_cmp); break;
    case 0x2e: am_i2a(c, op_dac); break;
    case 0x2f: am_i2a(c, op_dsb); break;

    case 0x32: am_r2b(c, op_mov); break;
    case 0x33: am_r2b(c, op_and); break;
    case 0x34: am_r2b(c, op_or); break;
    case 0x35: am_r2b(c, op_xor); break;
    case 0x36: am_r2b(c, op_btjo); break;
    case 0x37: am_r2b(c, op_btjz); break;
    case 0x38: am_r2b(c, op_add); break;
    case 0x39: am_r2b(c, op_adc); break;
    case 0x3a: am_r2b(c, op_sub); break;
    case 0x3b: am_r2b(c, op_sbb); break;
    case 0x3c: am_r2b(c, op_mpy); break;
    case 0x3d: am_r2b(c, op_cmp); break;
    case 0x3e: am_r2b(c, op_dac); break;
    case 0x3f: am_r2b(c, op_dsb); break;

    case 0x42: am_r2r(c, op_mov); break;
    case 0x43: am_r2r(c, op_and); break;
    case 0x44: am_r2r(c, op_or); break;
    case 0x45: am_r2r(c, op_xor); break;
    case 0x46: am_r2r(c, op_btjo); break;
    case 0x47: am_r2r(c, op_btjz); break;
    case 0x48: am_r2r(c, op_add); break;
    case 0x49: am_r2r(c, op_adc); break;
    case 0x4a: am_r2r(c, op_sub); break;
    case 0x4b: am_r2r(c, op_sbb); break;
    case 0x4c: am_r2r(c, op_mpy); break;
    case 0x4d: am_r2r(c, op_cmp); break;
    case 0x4e: am_r2r(c, op_dac); break;
    case 0x4f: am_r2r(c, op_dsb); break;

    case 0x52: am_i2b(c, op_mov); break;
    case 0x53: am_i2b(c, op_and); break;
    case 0x54: am_i2b(c, op_or); break;
    case 0x55: am_i2b(c, op_xor); break;
    case 0x56: am_i2b(c, op_btjo); break;
    case 0x57: am_i2b(c, op_btjz); break;
    case 0x58: am_i2b(c, op_add); break;
    case 0x59: am_i2b(c, op_adc); break;
    case 0x5a: am_i2b(c, op_sub); break;
    case 0x5b: am_i2b(c, op_sbb); break;
    case 0x5c: am_i2b(c, op_mpy); break;
    case 0x5d: am_i2b(c, op_cmp); break;
    case 0x5e: am_i2b(c, op_dac); break;
    case 0x5f: am_i2b(c, op_dsb); break;

    case 0x62: am_b2a(c, op_mov); break;
    case 0x63: am_b2a(c, op_and); break;
    case 0x64: am_b2a(c, op_or); break;
    case 0x65: am_b2a(c, op_xor); break;
    case 0x66: am_b2a(c, op_btjo); break;
    case 0x67: am_b2a(c, op_btjz); break;
    case 0x68: am_b2a(c, op_add); break;
    case 0x69: am_b2a(c, op_adc); break;
    case 0x6a: am_b2a(c, op_sub); break;
    case 0x6b: am_b2a(c, op_sbb); break;
    case 0x6c: am_b2a(c, op_mpy); break;
    case 0x6d: am_b2a(c, op_cmp); break;
    case 0x6e: am_b2a(c, op_dac); break;
    case 0x6f: am_b2a(c, op_dsb); break;

    case 0x72: am_i2r(c, op_mov); break;
    case 0x73: am_i2r(c, op_and); break;
    case 0x74: am_i2r(c, op_or); break;
    case 0x75: am_i2r(c, op_xor); break;
    case 0x76: am_i2r(c, op_btjo); break;
    case 0x77: am_i2r(c, op_btjz); break;
    case 0x78: am_i2r(c, op_add); break;
    case 0x79: am_i2r(c, op_adc); break;
    case 0x7a: am_i2r(c, op_sub); break;
    case 0x7b: am_i2r(c, op_sbb); break;
    case 0x7c: am_i2r(c, op_mpy); break;
    case 0x7d: am_i2r(c, op_cmp); break;
    case 0x7e: am_i2r(c, op_dac); break;
    case 0x7f: am_i2r(c, op_dsb); break;

    case 0x80: am_p2a(c, op_mov); break;
    case 0x82: am_a2p(c, op_mov); break;
    case 0x83: am_a2p(c, op_and); break;
    case 0x84: am_a2p(c, op_or); break;
    case 0x85: am_a2p(c, op_xor); break;
    case 0x86: am_a2p(c, op_btjo); break;
    case 0x87: am_a2p(c, op_btjz); break;
    case 0x88: { c->cycles += 15; uint16_t t = imm16(c); movd(c, t); break; } /* movd_dir */
    case 0x8a: c->cycles += 11; lda(c, read_mem8(c, imm16(c))); break; /* lda_dir */
    case 0x8b: c->cycles += 11; sta(c, imm16(c)); break; /* sta_dir */
    case 0x8c: c->cycles += 10; c->pc = imm16(c); break; /* br_dir */
    case 0x8d: c->cycles += 12; cmpa(c, read_mem8(c, imm16(c))); break; /* cmpa_dir */
    case 0x8e: { c->cycles += 14; uint16_t t = imm16(c); call(c, t); break; } /* call_dir */

    case 0x91: am_p2b(c, op_mov); break;
    case 0x92: am_b2p(c, op_mov); break;
    case 0x93: am_b2p(c, op_and); break;
    case 0x94: am_b2p(c, op_or); break;
    case 0x95: am_b2p(c, op_xor); break;
    case 0x96: am_b2p(c, op_btjo); break;
    case 0x97: am_b2p(c, op_btjz); break;
    case 0x98: { c->cycles += 14; uint16_t t = read_r16(c, imm8(c)); movd(c, t); break; } /* movd_ind */
    case 0x9a: c->cycles += 10; lda(c, read_mem8(c, read_r16(c, imm8(c)))); break; /* lda_ind */
    case 0x9b: c->cycles += 10; sta(c, read_r16(c, imm8(c))); break; /* sta_ind */
    case 0x9c: c->cycles += 9; c->pc = read_r16(c, imm8(c)); break; /* br_ind */
    case 0x9d: c->cycles += 11; cmpa(c, read_mem8(c, read_r16(c, imm8(c)))); break; /* cmpa_ind */
    case 0x9e: { c->cycles += 13; uint16_t t = read_r16(c, imm8(c)); call(c, t); break; } /* call_ind */

    case 0xa2: am_i2p(c, op_mov); break;
    case 0xa3: am_i2p(c, op_and); break;
    case 0xa4: am_i2p(c, op_or); break;
    case 0xa5: am_i2p(c, op_xor); break;
    case 0xa6: am_i2p(c, op_btjo); break;
    case 0xa7: am_i2p(c, op_btjz); break;
    case 0xa8: { /* movd_inx */
        c->cycles += 17;
        uint16_t t = imm16(c) + read_r8(c, 1);
        movd(c, t);
        break;
    }
    case 0xaa: { c->cycles += 13; uint16_t a = imm16(c) + read_r8(c, 1); lda(c, read_mem8(c, a)); break; } /* lda_inx */
    case 0xab: { c->cycles += 13; uint16_t a = imm16(c) + read_r8(c, 1); sta(c, a); break; } /* sta_inx */
    case 0xac: c->cycles += 12; c->pc = imm16(c) + read_r8(c, 1); break; /* br_inx */
    case 0xad: { c->cycles += 14; uint16_t a = imm16(c) + read_r8(c, 1); cmpa(c, read_mem8(c, a)); break; } /* cmpa_inx */
    case 0xae: { c->cycles += 16; uint16_t t = imm16(c) + read_r8(c, 1); call(c, t); break; } /* call_inx */

    case 0xb0: am_a2a(c, op_mov); break; /* aka clrc/tsta */
    case 0xb1: am_b2a(c, op_mov); break; /* undocumented */
    case 0xb2: am_a(c, op_dec); break;
    case 0xb3: am_a(c, op_inc); break;
    case 0xb4: am_a(c, op_inv); break;
    case 0xb5: am_a(c, op_clr); break;
    case 0xb6: am_a(c, op_xchb); break;
    case 0xb7: am_a(c, op_swap); break;
    case 0xb8: c->cycles += 6; push_r8(c, 0); break; /* push a */
    case 0xb9: c->cycles += 6; pop_r8(c, 0, pull8(c)); break; /* pop a */
    case 0xba: am_a(c, op_djnz); break;
    case 0xbb: c->cycles += 9; decd(c, 0); break; /* decd a */
    case 0xbc: am_a(c, op_rr); break;
    case 0xbd: am_a(c, op_rrc); break;
    case 0xbe: am_a(c, op_rl); break;
    case 0xbf: am_a(c, op_rlc); break;

    case 0xc0: am_a2b(c, op_mov); break;
    case 0xc1: am_b2b(c, op_mov); break; /* aka tstb */
    case 0xc2: am_b(c, op_dec); break;
    case 0xc3: am_b(c, op_inc); break;
    case 0xc4: am_b(c, op_inv); break;
    case 0xc5: am_b(c, op_clr); break;
    case 0xc6: am_b(c, op_xchb); break; /* result equivalent to tstb */
    case 0xc7: am_b(c, op_swap); break;
    case 0xc8: c->cycles += 6; push_r8(c, 1); break; /* push b */
    case 0xc9: c->cycles += 6; pop_r8(c, 1, pull8(c)); break; /* pop b */
    case 0xca: am_b(c, op_djnz); break;
    case 0xcb: c->cycles += 9; decd(c, 1); break; /* decd b */
    case 0xcc: am_b(c, op_rr); break;
    case 0xcd: am_b(c, op_rrc); break;
    case 0xce: am_b(c, op_rl); break;
    case 0xcf: am_b(c, op_rlc); break;

    case 0xd0: am_a2r(c, op_mov); break;
    case 0xd1: am_b2r(c, op_mov); break;
    case 0xd2: am_r(c, op_dec); break;
    case 0xd3: am_r(c, op_inc); break;
    case 0xd4: am_r(c, op_inv); break;
    case 0xd5: am_r(c, op_clr); break;
    case 0xd6: am_r(c, op_xchb); break;
    case 0xd7: am_r(c, op_swap); break;
    case 0xd8: c->cycles += 8; push_r8(c, imm8(c)); break; /* push r */
    case 0xd9: { /* pop r: pull before the operand byte is read */
        c->cycles += 8;
        uint8_t t = pull8(c);
        pop_r8(c, imm8(c), t);
        break;
    }
    case 0xda: am_r(c, op_djnz); break;
    case 0xdb: { c->cycles += 11; uint8_t r = imm8(c); decd(c, r); break; } /* decd r */
    case 0xdc: am_r(c, op_rr); break;
    case 0xdd: am_r(c, op_rrc); break;
    case 0xde: am_r(c, op_rl); break;
    case 0xdf: am_r(c, op_rlc); break;

    case 0xe0: jmp(c, 1); break;
    case 0xe1: jmp(c, c->sr & SR_N); break; /* jn/jlt */
    case 0xe2: jmp(c, c->sr & SR_Z); break; /* jz/jeq */
    case 0xe3: jmp(c, c->sr & SR_C); break; /* jc/jhs */
    case 0xe4: jmp(c, !(c->sr & (SR_Z | SR_N))); break; /* jp/jgt */
    case 0xe5: jmp(c, !(c->sr & SR_N)); break; /* jpz/jge */
    case 0xe6: jmp(c, !(c->sr & SR_Z)); break; /* jnz/jne */
    case 0xe7: jmp(c, !(c->sr & SR_C)); break; /* jnc/jl */

    case 0xe8: case 0xe9: case 0xea: case 0xeb: case 0xec: case 0xed: case 0xee: case 0xef:
    case 0xf0: case 0xf1: case 0xf2: case 0xf3: case 0xf4: case 0xf5: case 0xf6: case 0xf7:
    case 0xf8: case 0xf9: case 0xfa: case 0xfb: case 0xfc: case 0xfd: case 0xfe: case 0xff:
        trap(c, (uint8_t)(op << 1));
        break;

    default: c->cycles += 5; break; /* illegal */
    }
}

/* ---------------------------------------------------------------- public */

void tms7000_init(tms7000 *c, const tms7000_bus *bus)
{
    memset(c, 0, sizeof *c);
    c->bus = bus;
}

void tms7000_reset(tms7000 *c)
{
    if (c->idle_state) {
        c->pc++;
        c->idle_state = 0;
    }

    /* while _RESET is asserted: clear ports */
    write_p(c, 0x04, 0xff); /* port a */
    write_p(c, 0x06, 0xff); /* port b */

    write_p(c, 0x05, 0x00); /* ddr a */
    write_p(c, 0x09, 0x00); /* ddr c */
    write_p(c, 0x0b, 0x00); /* ddr d */

    write_p(c, 0x08, 0xff); /* port c */
    write_p(c, 0x0a, 0xff); /* port d */

    /* when _RESET goes inactive (0 to 1) */
    c->sr = 0;

    write_p(c, 0x00, 0x00); /* IOCNT0 */
    write_p(c, 0x10, 0x00); /* IOCNT1 */

    c->sp = 0xff;
    c->op = 0xff;
    execute_one(c, c->op);
    c->cycles += 3; /* 17 total */
}

int tms7000_step(tms7000 *c)
{
    uint64_t start = c->cycles;

    c->taken = 0;
    check_interrupts(c);
    if (!c->taken) {
        c->op = read_byte(c, c->pc++);
        execute_one(c, c->op);
    }
    return (int)(c->cycles - start);
}

void tms7000_set_irq(tms7000 *c, int line, int state)
{
    int extline;

    if (line == 1)
        extline = INT1_LINE;
    else if (line == 3)
        extline = INT3_LINE;
    else
        return;

    uint8_t irqstate = state ? 1 : 0;

    if (c->irq_state[extline] != irqstate) {
        c->irq_state[extline] = irqstate;

        /* set/clear internal irq flag */
        flag_ext_interrupt(c, extline);
    }
}
