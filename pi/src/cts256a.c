/* SPDX-License-Identifier: GPL-3.0-or-later */
/* CTS256A-AL2 on the TMS7000 core: memory map, ports, input latch with INT3,
   SP0256 address with INT1, end of conversion by a run of quiet instructions
   in the ROM's idle loop or by a count of quiet instructions. */
#include "cts256a.h"

#include <stdlib.h>
#include <string.h>

#include "tms7000.h"

#define CTS_ROM_SIZE   4096
#define CTS_RAM_SIZE   2048
#define CTS_QUIET      500000UL  /* no outside event after the carriage return: text done */
#define CTS_LOAD_QUIET 100000UL  /* no outside event after the announcement: idle */
#define CTS_IDLE_LEARN 50000UL   /* last instructions of CTS_LOAD_QUIET that form the idle set */
#define CTS_IDLE_RUN   4096UL    /* quiet instructions in the idle set: text done */
#define CTS_LOAD_LIMIT 4000000UL
#define CTS_GUARD      20000000UL
#define CTS_RUN_SPLIT  32         /* letters before a space is inserted if a letter follows */
#define CTS_PORT_A     0x10       /* parallel input, external RAM, CR delimiter */
#define CTS_FIFO       8

/* Everything the start state holds. */
typedef struct {
    tms7000 cpu;
    uint8_t xram[CTS_RAM_SIZE];
    uint8_t latch;
    uint8_t fresh;      /* latch holds a character the ROM has not read */
    uint8_t portb;
    uint8_t int1_wait;  /* steps until INT1 rises again; 0 none */
} cts_state;

static uint8_t rom[CTS_ROM_SIZE];
static cts_state st, start;
static int loaded;

/* Program counter values the ROM runs while idle, learned at load. */
static uint8_t idle_set[0x10000 / 8];
static uint16_t step_pc;   /* program counter before the last step */

static unsigned long ins, last_event, max_gap, guard, poll_left, idle_run, first_code;
static int event, poll_due, idle_end;

static uint8_t fifo[CTS_FIFO];
static int fifo_n, fifo_head;

/* text cursor */
static const uint8_t *txt;
static size_t tlen, tpos;
static int run, space_due, cr_sent, cr_in_latch, cr_read;

static uint8_t bus_read(void *ctx, uint16_t a)
{
    (void)ctx;
    if (a >= 0xF000)
        return rom[a & 0x0FFF];
    if (a >= 0x0200 && a < 0x1000) {
        if (st.fresh) {
            st.fresh = 0;
            event = 1;
            if (cr_in_latch) {
                cr_in_latch = 0;
                cr_read = 1;
            }
        }
        return st.latch;
    }
    if (a >= 0x1000 && a < 0x2000)
        return 0x00; /* UART parameter latch */
    if (a >= 0x3000 && a < 0x3800)
        return st.xram[a & 0x07FF];
    return 0xFF;
}

static void bus_write(void *ctx, uint16_t a, uint8_t v)
{
    (void)ctx;
    if (a >= 0x2000 && a < 0x3000) {
        if (fifo_n < CTS_FIFO)
            fifo[(fifo_head + fifo_n++) % CTS_FIFO] = v;
        event = 1;
        tms7000_set_irq(&st.cpu, 1, 0);
        st.int1_wait = 2; /* the writing step, then one more */
        return;
    }
    if (a >= 0x3000 && a < 0x3800)
        st.xram[a & 0x07FF] = v;
}

static uint8_t port_in(void *ctx, int port)
{
    (void)ctx;
    return port == 0 ? CTS_PORT_A : 0xFF;
}

static void port_out(void *ctx, int port, uint8_t v)
{
    (void)ctx;
    if (port != 1)
        return;
    if (v != st.portb)
        event = 1;
    st.portb = v;
}

static const tms7000_bus bus = { bus_read, bus_write, port_in, port_out, NULL };

static int has_input(void)
{
    return txt && (space_due || tpos < tlen || !cr_sent);
}

/* Next character for the latch, after the text preparation. */
static uint8_t next_char(void)
{
    if (space_due) {
        space_due = 0;
        return ' ';
    }
    while (tpos < tlen) {
        uint8_t b = txt[tpos++];
        if (b >= 0x80) {
            if ((b & 0xC0) == 0x80)
                continue; /* continuation byte */
            run = 0;
            return ' ';
        }
        if (b < 0x20 || b == 0x7F) {
            run = 0;
            return ' ';
        }
        if (b >= 'a' && b <= 'z')
            b = (uint8_t)(b - 'a' + 'A');
        if (b >= 'A' && b <= 'Z') {
            if (++run == CTS_RUN_SPLIT) {
                run = 0;
                if (tpos < tlen) {
                    uint8_t nx = (uint8_t)(txt[tpos] | 0x20);
                    if (nx >= 'a' && nx <= 'z')
                        space_due = 1;
                }
            }
        } else {
            run = 0;
        }
        return b;
    }
    cr_sent = 1;
    return '\r';
}

static int in_idle_set(uint16_t pc)
{
    return idle_set[pc >> 3] & (1u << (pc & 7));
}

static void step(void)
{
    event = 0;
    step_pc = st.cpu.pc;
    tms7000_step(&st.cpu);
    ins++;
    if (st.cpu.taken == 3)
        tms7000_set_irq(&st.cpu, 3, 0);
    if (st.int1_wait && --st.int1_wait == 0)
        tms7000_set_irq(&st.cpu, 1, 1);
    if (event) {
        if (ins - last_event > max_gap)
            max_gap = ins - last_event;
        last_event = ins;
        idle_run = 0;
    } else if (in_idle_set(step_pc)) {
        idle_run++;
    } else {
        idle_run = 0;
    }
    /* INT3 stays high until taken; the next character waits for the read. */
    if (!st.fresh && !st.cpu.irq_state[1] && (st.portb & 1) && has_input()) {
        st.latch = next_char();
        if (cr_sent)
            cr_in_latch = 1; /* only the closing carriage return sets cr_sent */
        st.fresh = 1;
        tms7000_set_irq(&st.cpu, 3, 1);
    }
    if (--poll_left == 0) {
        poll_left = CTS256A_POLL;
        poll_due = 1;
    }
}

static void counters_reset(void)
{
    ins = last_event = max_gap = idle_run = first_code = 0;
    poll_left = CTS256A_POLL;
    event = poll_due = 0;
    fifo_n = fifo_head = 0;
}

int cts256a_load(const uint8_t *image, size_t len)
{
    loaded = 0;
    txt = NULL;
    memset(idle_set, 0, sizeof idle_set);
    if (len != CTS_ROM_SIZE)
        return -1;
    memcpy(rom, image, CTS_ROM_SIZE);
    memset(&st, 0, sizeof st);
    tms7000_init(&st.cpu, &bus);
    st.portb = 0xFF;
    tms7000_reset(&st.cpu);
    tms7000_set_irq(&st.cpu, 1, 1);
    counters_reset();
    int coded = 0, learning = 0;
    while (ins < CTS_LOAD_LIMIT) {
        step();
        if (fifo_n) {
            coded = 1;
            fifo_n = fifo_head = 0;
        }
        if (event && learning) {
            memset(idle_set, 0, sizeof idle_set);
            learning = 0;
        }
        if (!coded || !(st.portb & 1))
            continue;
        if (ins - last_event > CTS_LOAD_QUIET - CTS_IDLE_LEARN) {
            idle_set[step_pc >> 3] |= (uint8_t)(1u << (step_pc & 7));
            learning = 1;
        }
        if (ins - last_event >= CTS_LOAD_QUIET) {
            start = st;
            loaded = 1;
            return 0;
        }
    }
    memset(idle_set, 0, sizeof idle_set);
    return -1;
}

void cts256a_begin(const uint8_t *text, size_t len)
{
    st = start;
    counters_reset();
    txt = text;
    tlen = len;
    tpos = 0;
    run = space_due = cr_sent = cr_in_latch = cr_read = 0;
    guard = CTS_GUARD;
    idle_end = 1;
#ifdef JOSHUA_TEST
    {
        const char *g = getenv("JOSHUA_CTS_GUARD");
        const char *e = getenv("JOSHUA_CTS_END");
        if (g && *g)
            guard = strtoul(g, NULL, 10);
        if (e && !strcmp(e, "count"))
            idle_end = 0;
    }
#endif
}

int cts256a_next(uint8_t *code)
{
    if (!loaded || !txt)
        return -1;
    for (;;) {
        if (poll_due) {
            poll_due = 0;
            return CTS256A_MORE;
        }
        if (fifo_n) {
            *code = fifo[fifo_head];
            fifo_head = (fifo_head + 1) % CTS_FIFO;
            fifo_n--;
            if (!first_code)
                first_code = ins;
            return 1;
        }
        if (cr_read && idle_end && (st.portb & 1) && idle_run >= CTS_IDLE_RUN)
            return 0;
        if (cr_read && ins - last_event >= CTS_QUIET)
            return 0;
        if (ins >= guard)
            return -1;
        step();
    }
}

unsigned long cts256a_max_gap(void)
{
    return max_gap;
}

unsigned long cts256a_instructions(void)
{
    return ins;
}

unsigned long cts256a_first_code(void)
{
    return first_code;
}
