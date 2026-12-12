/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Currah MicroSpeech voice: string parser reading its tables from the unit's
   ROM, and frame-timed sending to the exact SP0256 at the unit's two clocks. */
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>

#include "currah.h"
#include "sp0256_exact.h"

/* Tables in the program ROM, no terminators. */
#define KEYS        0x03AF  /* 54 keys: 0-23 bracket letters, 0-26 single characters, 27-53 sums; sums are looked up in all 54 */
#define VALS        0x03E5
#define LAST_KEYS   0x041B  /* 9 keys: letters for the last-letter rule */
#define LAST_VALS   0x0424
#define N_LETTERS   24
#define N_SINGLES   27
#define N_KEYS      54
#define N_LAST      9
#define KEY_MAP     1069    /* 13 key codes, then their replacements */
#define N_MAP       13
/* Key table, after a byte with bit 7: code, allophones, last with bit 7; code 0 ends. */
#define KEY_TABLE   1095

/* Parser results inside currah_parse_at. */
#define PARSE_BAD  (-1)
#define PARSE_LONG (-2)

#define PA1 0x00
#define PA4 0x03
#define PA5 0x04
#define HIGH 0x40

/* Code of a character: ASCII less 0x20 after folding a to z to upper case. */
static uint8_t char_code(uint8_t c)
{
    if (c >= 'a' && c <= 'z')
        c = (uint8_t)(c - 0x20);
    return (uint8_t)(c - 0x20);
}

/* High intonation unless the byte is 0x61 or above. */
static int char_high(uint8_t c)
{
    return c < 0x61;
}

/* Index of key k among keys [from, to), or -1. */
static int find_key(const uint8_t *keys, int from, int to, uint8_t k)
{
    for (int i = from; i < to; i++)
        if (keys[i] == k)
            return i;
    return -1;
}

static int put(uint8_t *out, size_t cap, size_t *n, uint8_t v, int high)
{
    if (*n >= cap)
        return PARSE_LONG;
    out[(*n)++] = (uint8_t)((v & 0x3F) | (high ? HIGH : 0));
    return 0;
}

/* One bracket from just after its '('; *i is left after its ')'. 0, PARSE_LONG, or
   PARSE_BAD with *stop the offset the unit stopped on (Currah ROM 747-841): the
   failing letter, the ')' when the sum has no entry, or len when the string
   ends first, as the unit reads on past it. */
static int bracket(const uint8_t *rom, const uint8_t *text, size_t len, size_t *i,
                   uint8_t *out, size_t cap, size_t *n, size_t *stop)
{
    unsigned sum = 0;
    size_t count = 0;
    uint8_t last = 0, second = 0, used, c;
    int k;

    for (;;) {
        *stop = *i;
        if (*i >= len)
            return PARSE_BAD;
        c = text[(*i)++];
        if (c == ')')
            break;
        if (find_key(rom + KEYS, 0, N_LETTERS, char_code(c)) < 0)
            return PARSE_BAD;
        sum += char_code(c);
        if (sum > 0xFF)
            return PARSE_BAD;
        second = last;
        last = c;
        count++;
    }
    if (!count)
        return put(out, cap, n, PA4, 1);
    if (sum == 0x5C || sum == 0x64 || sum == 0x66 || sum == 0x68 || sum == 0x78) {
        if (sum == 0x78 && count < 2)
            return PARSE_BAD;
        used = sum == 0x78 ? second : last;
        k = find_key(rom + LAST_KEYS, 0, N_LAST, char_code(used));
        if (k < 0)
            return PARSE_BAD;
        return put(out, cap, n, rom[LAST_VALS + k], char_high(used));
    }
    /* every key, as the unit does: a single letter gives its own value */
    k = find_key(rom + KEYS, 0, N_KEYS, (uint8_t)sum);
    if (k < 0)
        return PARSE_BAD;
    return put(out, cap, n, rom[VALS + k], char_high(last));
}

int currah_parse_at(const uint8_t *rom, const uint8_t *text, size_t len,
                    uint8_t *out, size_t cap, size_t *bad_at)
{
    size_t i = 0, n = 0, stop;
    int k, r;

    while (i < len) {
        uint8_t c = text[i];
        stop = i++;
        if (c == '.') {
            r = put(out, cap, &n, PA5, 0);
            if (!r)
                r = put(out, cap, &n, PA5, 1);
        } else if (c == '(') {
            r = bracket(rom, text, len, &i, out, cap, &n, &stop);
        } else {
            k = c == ')' ? -1 : find_key(rom + KEYS, 0, N_SINGLES, char_code(c));
            r = k < 0 ? PARSE_BAD : put(out, cap, &n, rom[VALS + k], char_high(c));
        }
        if (r == PARSE_BAD) {
            /* '?' after the stopping character, or on the last (Currah ROM 617-631) */
            if (bad_at)
                *bad_at = stop + 1 < len ? stop + 1 : len - 1;
            return PARSE_BAD;
        }
        if (r)
            return PARSE_LONG;
    }
    if (put(out, cap, &n, PA1, 0) || n > INT_MAX)
        return PARSE_LONG;
    return (int)n;
}

int currah_parse(const uint8_t *rom, const uint8_t *text, size_t len,
                 uint8_t *out, size_t cap)
{
    int r = currah_parse_at(rom, text, len, out, cap, NULL);
    return r < 0 ? -1 : r;
}

int currah_key(const uint8_t *rom, uint8_t code, uint8_t *out, size_t cap)
{
    size_t p = KEY_TABLE, n = 0;

    if (code >= 'a' && code <= 'z') {
        code = (uint8_t)(code - 0x20);
    } else if (code >= 0x80 && code <= 0xA4) {
        code = 0x80;
    } else {
        int k = find_key(rom + KEY_MAP, 0, N_MAP, code);
        if (k >= 0)
            code = rom[KEY_MAP + N_MAP + k];
    }
    for (;;) {
        while (p < CURRAH_ROM_LEN && !(rom[p] & 0x80))
            p++;
        if (++p >= CURRAH_ROM_LEN || !rom[p])
            return 0;
        if (rom[p++] == code)
            break;
    }
    for (;;) {
        if (p >= CURRAH_ROM_LEN)
            return 0;
        if (n >= cap)
            return -1;
        out[n++] = rom[p];
        if (rom[p++] & 0x80)
            return (int)n;
    }
}

/* Time in units of 1/994300000 s, the LCM of the two clocks: a low clock
   period (3050000 Hz) is 326 units, a high one (3260000 Hz) 305. Periods and
   times are held with 16 fraction bits. */
#define UNITS_PER_S   994300000LL
#define PERIOD_LO     (326 * 65536)
#define PERIOD_HI     (305 * 65536)
#define SAMPLE_CLOCKS 312                           /* clock periods per chip sample */
#define FRAME_UNITS   (UNITS_PER_S / 50 * 65536)    /* 20 ms */
/* The oscillator glides to a new setting, as measured on a recording of a
   unit: time constant 136 ms rising in frequency, 94 ms falling. Each chip
   sample closes this share of the gap, in 1/65536: 65536 / (tau * 9776). */
#define SLEW_UP   49
#define SLEW_DOWN 71

#define BLOCK 256

#ifdef JOSHUA_TEST
void (*currah_trace)(char kind, long frame, long ms100, uint8_t code);

/* t is a time in units with 16 fraction bits. */
static void trace(char kind, int64_t t, uint8_t code)
{
    if (currah_trace)
        currah_trace(kind, (long)(t / FRAME_UNITS),
                     (long)(((t >> 16) * 100000 + UNITS_PER_S / 2) / UNITS_PER_S), code);
}
#endif

typedef struct {
    int16_t buf[BLOCK];
    size_t used;
    pcm_sink sink;
    void *ctx;
    int rate;
} outq;

static int emit(outq *q, int16_t v)
{
    q->buf[q->used++] = v;
    if (q->used == BLOCK) {
        q->used = 0;
        return q->sink(q->ctx, q->buf, BLOCK, q->rate);
    }
    return 0;
}

/* Kept from one currah_more to the next. */
static struct {
    int64_t now, frame;
    int32_t per, target;
    int started;
    /* Samples made off the low clock are resampled to its rate: one output
       per PERIOD_LO / per input samples. pos is the next output's place
       after prev, in 1/per of an input sample; it is kept across clock
       changes. */
    int32_t pos;
    int16_t prev;
} cs;

void currah_begin(const uint8_t *al2_rom, size_t rom_len)
{
    cs.now = 0;
    cs.frame = 0;
    cs.per = PERIOD_LO;
    cs.target = PERIOD_LO;
    cs.started = 0;
    cs.pos = 0;
    cs.prev = 0;
    spx_load(al2_rom, rom_len);
    spx_reset();
    spx_looping(1);
}

int currah_speak(const uint8_t *al2_rom, size_t rom_len, const uint8_t *bytes,
                 size_t n, int rate, pcm_sink sink, void *ctx)
{
    currah_begin(al2_rom, rom_len);
    return currah_more(bytes, n, 1, rate, sink, ctx);
}

int currah_more(const uint8_t *bytes, size_t n, int last, int rate, pcm_sink sink,
                void *ctx)
{
    outq q = { .used = 0, .sink = sink, .ctx = ctx, .rate = rate };
    size_t next = 0;
    int64_t now = cs.now, frame = cs.frame;
    int32_t per = cs.per, target = cs.target, gap, step;
    int started = cs.started, fed = 0;
    int32_t pos = cs.pos;
    int16_t prev = cs.prev, x;
    long guard = spx_guard(), since = 0;
#ifdef JOSHUA_TEST
    int was_busy = 0;
#endif
    /* As the unit's ROM does each frame: with the busy bit clear, write the
       next byte, or PA1 once no byte is left. The job ends when that PA1
       has been spoken; before last, the call ends where the PA1 would be
       written, so the next call's first byte is written in its place. */
    while (next < n || !last || !fed || spx_busy()) {
        if (now >= frame) {
            if (next >= n && !spx_busy() && !last)
                break;
            if (next >= n && !spx_busy()) {
                spx_ald(0);
                fed = 1;
                since = 0;
#ifdef JOSHUA_TEST
                trace('W', now, 0);
                was_busy = spx_busy();
#endif
            } else if (next < n && !spx_busy()) {
                target = (bytes[next] & HIGH) ? PERIOD_HI : PERIOD_LO;
                if (!started) {
                    /* the first byte finds the clock at its setting */
                    per = target;
                    started = 1;
                }
                spx_ald(bytes[next++] & 0x3F);
                since = 0;
#ifdef JOSHUA_TEST
                trace('W', now, bytes[next - 1] & 0x3F);
                was_busy = spx_busy();
#endif
            }
            frame += FRAME_UNITS;
        }
        x = spx_sample();
        if (per != target) {
            gap = target - per;
            step = (int32_t)((int64_t)gap * (gap < 0 ? SLEW_UP : SLEW_DOWN) / 65536);
            per = step ? per + step : target;
        }
        now += (int64_t)SAMPLE_CLOCKS * per;
#ifdef JOSHUA_TEST
        if (was_busy && !spx_busy())
            trace('E', now, 0);
        was_busy = spx_busy();
#endif
        if (per != PERIOD_LO) {
            while (pos < per) {
                if (emit(&q, (int16_t)(prev + (int64_t)(x - prev) * pos / per)))
                    return 1;
                pos += PERIOD_LO;
            }
            pos -= per;
        } else if (emit(&q, x)) {
            return 1;
        }
        prev = x;
        if (++since > guard) {
            fprintf(stderr, "joshuad: currah: no progress after %ld samples\n", guard);
            return 1;
        }
    }
    cs.now = now;
    cs.frame = frame;
    cs.per = per;
    cs.target = target;
    cs.started = started;
    cs.pos = pos;
    cs.prev = prev;
    if (q.used && sink(ctx, q.buf, q.used, rate))
        return 1;
    return 0;
}
