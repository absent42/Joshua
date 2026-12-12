/* SPDX-License-Identifier: GPL-3.0-or-later */
/* tms7000_run <org hex> <program hex> <max steps> [irq <line> at <step>]...
   Runs the TMS7000 core on 64 KB of RAM behind the bus: the program at org,
   the reset vector at 0xFFFE set to org. Port A reads 0xA5, other ports 0xFF.
   An irq event raises line 1 or 3 before step <step> (counted from 0); the
   line is lowered after the step that takes its interrupt. Stops at max
   steps, or after an IDLE with no interrupt pending and no event to come.
   Prints the final state as one JSON object. Exit 2 on bad arguments. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "tms7000.h"

#define MAX_EVENTS 16
#define MAX_LOG 4096

static uint8_t mem[65536];

typedef struct { int a, b; } pair;
static pair writes[MAX_LOG], outs[MAX_LOG], ins[MAX_LOG];
static int n_writes, n_outs, n_ins;

static void log_pair(pair *log, int *n, int a, int b)
{
    if (*n < MAX_LOG) {
        log[*n].a = a;
        log[*n].b = b;
        (*n)++;
    }
}

static uint8_t bus_read(void *ctx, uint16_t addr)
{
    (void)ctx;
    return mem[addr];
}

static void bus_write(void *ctx, uint16_t addr, uint8_t v)
{
    (void)ctx;
    mem[addr] = v;
    log_pair(writes, &n_writes, addr, v);
}

static uint8_t bus_port_in(void *ctx, int port)
{
    (void)ctx;
    uint8_t v = port == 0 ? 0xa5 : 0xff;
    log_pair(ins, &n_ins, port, v);
    return v;
}

static void bus_port_out(void *ctx, int port, uint8_t v)
{
    (void)ctx;
    log_pair(outs, &n_outs, port, v);
}

static int hexval(char ch)
{
    if (ch >= '0' && ch <= '9')
        return ch - '0';
    if (ch >= 'a' && ch <= 'f')
        return ch - 'a' + 10;
    if (ch >= 'A' && ch <= 'F')
        return ch - 'A' + 10;
    return -1;
}

static int usage(void)
{
    fprintf(stderr, "usage: tms7000_run <org hex> <program hex> <max steps> [irq <line> at <step>]...\n");
    return 2;
}

/* An interrupt the next step would take at its start. */
static int pending(const tms7000 *c)
{
    if (!(c->sr & 0x10))
        return 0;
    for (int line = 0; line < 5; line++) {
        int shift = (line > 2) ? line * 2 - 6 : line * 2;
        if ((c->io_control[line > 2] >> shift & 3) == 3)
            return 1;
    }
    return 0;
}

static void print_pairs(const char *name, const pair *log, int n)
{
    printf("\"%s\": [", name);
    for (int i = 0; i < n; i++)
        printf("%s[%d, %d]", i ? ", " : "", log[i].a, log[i].b);
    printf("], ");
}

int main(int argc, char **argv)
{
    int ev_line[MAX_EVENTS];
    long ev_at[MAX_EVENTS];
    int n_ev = 0;

    if (argc < 4 || (argc - 4) % 4 != 0)
        return usage();

    char *end;
    unsigned long org = strtoul(argv[1], &end, 16);
    if (*end || org > 0xffff)
        return usage();

    const char *hex = argv[2];
    size_t len = strlen(hex);
    if (len % 2 || org + len / 2 > 0x10000)
        return usage();
    for (size_t i = 0; i < len / 2; i++) {
        int hi = hexval(hex[2 * i]), lo = hexval(hex[2 * i + 1]);
        if (hi < 0 || lo < 0)
            return usage();
        mem[org + i] = (uint8_t)(hi << 4 | lo);
    }
    mem[0xfffe] = (uint8_t)(org >> 8);
    mem[0xffff] = (uint8_t)org;

    long max_steps = strtol(argv[3], &end, 10);
    if (*end || max_steps < 0)
        return usage();

    for (int i = 4; i < argc; i += 4) {
        if (n_ev == MAX_EVENTS || strcmp(argv[i], "irq") || strcmp(argv[i + 2], "at"))
            return usage();
        ev_line[n_ev] = atoi(argv[i + 1]);
        ev_at[n_ev] = strtol(argv[i + 3], &end, 10);
        if (*end || ev_at[n_ev] < 0 || (ev_line[n_ev] != 1 && ev_line[n_ev] != 3))
            return usage();
        n_ev++;
    }

    static const tms7000_bus bus = { bus_read, bus_write, bus_port_in, bus_port_out, NULL };
    tms7000 c;
    tms7000_init(&c, &bus);
    tms7000_reset(&c);

    long steps = 0;
    while (steps < max_steps) {
        for (int i = 0; i < n_ev; i++)
            if (ev_at[i] == steps)
                tms7000_set_irq(&c, ev_line[i], 1);

        tms7000_step(&c);
        steps++;

        if (c.taken == 1 || c.taken == 3)
            tms7000_set_irq(&c, c.taken, 0);

        if (c.idle_state && !pending(&c)) {
            int later = 0;
            for (int i = 0; i < n_ev; i++)
                if (ev_at[i] >= steps)
                    later = 1;
            if (!later)
                break;
        }
    }

    printf("{\"pc\": %u, \"sp\": %u, \"sr\": %u, \"a\": %u, \"b\": %u, \"ram\": \"",
           c.pc, c.sp, c.sr, c.ram[0], c.ram[1]);
    for (int i = 0; i < 128; i++)
        printf("%02x", c.ram[i]);
    printf("\", ");
    print_pairs("writes", writes, n_writes);
    print_pairs("ports", outs, n_outs);
    print_pairs("port_reads", ins, n_ins);
    printf("\"steps\": %ld, \"cycles\": %llu}\n", steps, (unsigned long long)c.cycles);
    return 0;
}
