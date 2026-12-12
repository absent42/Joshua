/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Engine 3: four voices (table, al2, 012, currah) and the request checks. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "cts256a.h"
#include "currah.h"
#include "engine.h"
#include "roms.h"
#include "sp0256_exact.h"
#include "sp0256_table.h"

#define SP_RATE 10000

enum { SPV_TABLE, SPV_AL2, SPV_012, SPV_CURRAH };

static const struct {
    const char *name;
    uint8_t     needs;  /* feature bits the voice requires */
} voices[] = {
    [SPV_TABLE]  = { "table",  0 },
    [SPV_AL2]    = { "al2",    1u << ROM_AL2 },
    [SPV_012]    = { "012",    1u << ROM_012 },
    [SPV_CURRAH] = { "currah", (1u << ROM_AL2) | (1u << ROM_CURRAH) },
};

/* Voice id for a name; the empty name is the table voice; -1 when unknown. */
static int voice_id(const char *name)
{
    if (!*name)
        return SPV_TABLE;
    for (size_t i = 0; i < sizeof voices / sizeof voices[0]; i++)
        if (!strcmp(name, voices[i].name))
            return (int)i;
    return -1;
}

static int sp0256_check_param(uint8_t id, uint8_t value)
{
    (void)value;
    return id == JP_PARAM_RESET || id == JP_PARAM_PITCH ||
           id == JP_PARAM_SPEED || id == JP_PARAM_VOLUME ? 0 : -1;
}

static int sp0256_check_voice(const char *name)
{
    int v = voice_id(name);
    if (v < 0)
        return -1;
    if ((roms_features() & voices[v].needs) != voices[v].needs)
        return JP_ST_NOROM;
    return 0;
}

/* Voices whose ROMs are held, in table order. */
static size_t sp0256_list(uint8_t kind, uint16_t index, uint8_t *buf, size_t cap,
                          uint8_t *more)
{
    const char *names[sizeof voices / sizeof voices[0]];
    size_t n = 0;
    *more = 0;
    if (kind != JP_LIST_VOICES)
        return 0;
    for (size_t i = 0; i < sizeof voices / sizeof voices[0]; i++)
        if ((roms_features() & voices[i].needs) == voices[i].needs)
            names[n++] = voices[i].name;
    return engine_list_page(names, n, index, buf, cap, more);
}

/* Names of codes 0x00..0x3F, then of 0x40..0x5C, written with '#'. */
static const char *const al_names[64] = {
    "PA1", "PA2", "PA3", "PA4", "PA5", "OY",  "AY",  "EH",
    "KK3", "PP",  "JH",  "NN1", "IH",  "TT2", "RR1", "AX",
    "MM",  "TT1", "DH1", "IY",  "EY",  "DD1", "UW1", "AO",
    "AA",  "YY2", "AE",  "HH1", "BB1", "TH",  "UH",  "UW2",
    "AW",  "DD2", "GG3", "VV",  "GG1", "SH",  "ZH",  "RR2",
    "FF",  "KK2", "KK1", "ZZ",  "NG",  "LL",  "WW",  "XR",
    "WH",  "YY1", "CH",  "ER1", "ER2", "OW",  "DH2", "SS",
    "NN2", "HH2", "OR",  "AR",  "YR",  "GG2", "EL",  "BB2",
};
static const char *const word_names[SP_TABLE_CODES - 64] = {
    "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN",
    "ELEVEN", "TWELVE", "THIRTEEN", "FOURTEEN", "FIFTEEN", "SIXTEEN", "SEVENTEEN",
    "EIGHTEEN", "NINETEEN", "TWENTY", "THIRTY", "FORTY", "FIFTY", "SIXTY",
    "SEVENTY", "EIGHTY", "NINETY", "HUNDRED", "THOUSAND",
};

/* Code of one token of len bytes: a name, '#' and a number word, or a
   decimal 0..92; any case. -1 when it is none of these. */
static int name_code(const char *t, size_t len)
{
    const char *const *tab = al_names;
    size_t count = sizeof al_names / sizeof al_names[0];
    int base = 0, value = 0;
    size_t k;

    for (k = 0; k < len && k < 3 && t[k] >= '0' && t[k] <= '9'; k++)
        value = value * 10 + (t[k] - '0');
    if (k == len)
        return value < SP_TABLE_CODES ? value : -1;
    if (t[0] == '#') {
        t++;
        len--;
        tab = word_names;
        count = sizeof word_names / sizeof word_names[0];
        base = 64;
    }
    for (k = 0; k < count; k++)
        if (strlen(tab[k]) == len && !strncasecmp(tab[k], t, len))
            return base + (int)k;
    return -1;
}

/* Names to codes: in is the PHONEME data after its 0xFF, tokens separated by
   one or more spaces. Returns the number of codes, or -1 for an unknown token
   or none. */
static int sp_names(const uint8_t *in, size_t len, uint8_t *out, size_t cap)
{
    size_t n = 0, i = 0, j;

    while (i < len) {
        if (in[i] == ' ') {
            i++;
            continue;
        }
        for (j = i; j < len && in[j] != ' '; j++)
            ;
        int code = name_code((const char *)in + i, j - i);
        if (code < 0 || n == cap)
            return -1;
        out[n++] = (uint8_t)code;
        i = j;
    }
    return n ? (int)n : -1;
}

/* PHONEME data as codes: as sent, or from names when it starts with 0xFF
   (into buf). NULL when a name is unknown or the voice takes no names. */
static const uint8_t *phoneme_codes(int v, const uint8_t *data, size_t len, uint8_t *buf,
                                    size_t cap, size_t *n)
{
    int k;

    *n = len;
    if (!len || data[0] != 0xFF)
        return data;
    if (v == SPV_012 || v == SPV_CURRAH)
        return NULL;
    k = sp_names(data + 1, len - 1, buf, cap);
    if (k < 0)
        return NULL;
    *n = (size_t)k;
    return buf;
}

static int code_ok(int v, uint8_t code)
{
    switch (v) {
    case SPV_TABLE:  return code < SP_TABLE_CODES;
    case SPV_AL2:    return code <= 63;
    case SPV_012:    return code >= 1 && code <= 42;
    default:         return code <= 0x7F;
    }
}

static uint8_t sp0256_check_request(const speech_settings *s, int is_phoneme,
                                    const uint8_t *data, size_t len)
{
    int v = voice_id(s->voice);
    uint8_t feat = roms_features();

    if (v < 0)
        return JP_ST_INVALID;
    if (!data) {
        if ((feat & voices[v].needs) != voices[v].needs)
            return JP_ST_NOROM;
        if (!is_phoneme) {
            if (v != SPV_CURRAH && !(feat & (1u << ROM_CTS256A)))
                return JP_ST_NOROM;
            if (v == SPV_012)
                return JP_ST_INVALID;
        }
        return JP_ST_OK;
    }
    if (is_phoneme) {
        uint8_t codes[JP_MAX_REQ_PAYLOAD];
        size_t n;
        const uint8_t *p = phoneme_codes(v, data, len, codes, sizeof codes, &n);
        if (!p)
            return JP_ST_INVALID;
        for (size_t k = 0; k < n; k++)
            if (!code_ok(v, p[k]))
                return JP_ST_INVALID;
    } else if (v == SPV_CURRAH) {
        /* The string must parse; tables from a copy of the stored image. */
        uint8_t image[ROM_MAX_SIZE], out[2 * JP_MAX_REQ_PAYLOAD + 1];
        if (len > JP_MAX_REQ_PAYLOAD)
            return JP_ST_INVALID;
        if (!roms_copy(ROM_CURRAH, image, sizeof image))
            return JP_ST_NOROM;
        if (currah_parse(image, data, len, out, sizeof out) < 0)
            return JP_ST_INVALID;
    }
    return JP_ST_OK;
}

/* Rate for the speed setting from the rate at speed 128. */
static int speed_rate(double base, const speech_settings *s)
{
    return (int)lround(base * pow(2.0, ((int)s->param[JP_PARAM_SPEED] - 128) / 128.0));
}

/* Starts the Currah unit with the stored AL2 image. 0 done, 1 failed. */
static int currah_start(void)
{
    uint8_t image[ROM_MAX_SIZE];
    size_t size = roms_copy(ROM_AL2, image, sizeof image);

    if (!size) {
        fprintf(stderr, "joshuad: sp0256 currah: AL2 ROM is not held\n");
        return 1;
    }
    currah_begin(image, size);
    return 0;
}

/* Plays Currah bytes with the stored AL2 image. 0 done, 1 failed or aborted. */
static int currah_play(const uint8_t *bytes, size_t n, const speech_settings *s,
                       pcm_sink sink, void *ctx)
{
    if (currah_start())
        return 1;
    return currah_more(bytes, n, 1, speed_rate(CURRAH_RATE, s), sink, ctx);
}

#define SPX_BLOCK 256

/* Loads the ROM held for bit into the exact chip and resets it. 0 done, 1
   failed. */
static int exact_start(int bit)
{
    uint8_t image[ROM_MAX_SIZE];
    size_t size = roms_copy((uint8_t)bit, image, sizeof image);

    if (!size) {
        fprintf(stderr, "joshuad: sp0256 exact: ROM bit %d is not held\n", bit);
        return 1;
    }
    spx_load(image, size);
    spx_reset();
    return 0;
}

/* Plays codes through the exact chip as it stands, loading each when LRQ is
   set. With last non-zero it ends when the chip halts; with last zero, when
   LRQ is set and no code is left, so the next call's first code loads at that
   sample. 0 done, 1 failed or aborted. */
static int exact_run(const uint8_t *codes, size_t n, int last, int rate,
                     pcm_sink sink, void *ctx)
{
    int16_t buf[SPX_BLOCK];
    size_t used = 0, next = 0;
    long guard = spx_guard(), since = 0;

    for (;;) {
        if (next < n) {
            if (spx_lrq()) {
                spx_ald(codes[next++]);
                since = 0;
            }
        } else if (last ? spx_halted() : spx_lrq()) {
            break;
        }
        buf[used++] = spx_sample();
        if (used == SPX_BLOCK) {
            if (sink(ctx, buf, used, rate))
                return 1;
            used = 0;
        }
        if (++since > guard) {
            fprintf(stderr, "joshuad: sp0256 exact: no progress after %ld samples\n",
                    guard);
            return 1;
        }
    }
    if (used && sink(ctx, buf, used, rate))
        return 1;
    return 0;
}

static int sp0256_speak_phonemes(const speech_settings *s, const uint8_t *data,
                                 size_t len, pcm_sink sink, void *ctx)
{
    int v = voice_id(s->voice);
    int rate = speed_rate(SP_RATE, s);
    uint8_t codes[JP_MAX_REQ_PAYLOAD];
    size_t n;
    const uint8_t *p = phoneme_codes(v, data, len, codes, sizeof codes, &n);

    if (!p)
        return 1;
    data = p;
    len = n;
    if (v == SPV_TABLE || v < 0)
        return sp0256_table_speak(data, len, rate, sink, ctx);
    if (v == SPV_AL2 || v == SPV_012) {
        if (exact_start(v == SPV_AL2 ? ROM_AL2 : ROM_012))
            return 1;
        return exact_run(data, len, 1, rate, sink, ctx);
    }
    return currah_play(data, len, s, sink, ctx);
}

/* The held stream: its id (0 for none), its voice and the table voice's
   state. The exact voices and currah keep theirs in the chip. */
static uint32_t held_id;
static int held_v;
static sp0256_table_state held_table;

/* Codes in pieces play as one PHONEME of all of them: a piece that is not
   last ends when the next code would load and none is left, and the next
   piece's codes go on from there. Each piece's names are complete in
   themselves. currah adds its end pause on the last piece only. */
static int sp0256_speak_piece(const speech_settings *s, uint32_t stream_id, uint8_t flags,
                              const uint8_t *data, size_t len, pcm_sink sink, void *ctx)
{
    int last = (flags & JP_PIECE_LAST) != 0;
    uint8_t codes[JP_MAX_REQ_PAYLOAD];
    size_t n;
    const uint8_t *p;
    int rc;

    if (flags & JP_PIECE_FIRST) {
        held_id = 0;
        held_v = voice_id(s->voice);
        if (held_v < 0)
            held_v = SPV_TABLE;
    } else if (!held_id || stream_id != held_id) {
        return 0;
    }
    p = phoneme_codes(held_v, data, len, codes, sizeof codes, &n);
    if (!p) {
        held_id = 0;
        return 1;
    }
    if (flags & JP_PIECE_FIRST) {
        if (held_v == SPV_TABLE)
            sp0256_table_begin(&held_table);
        else if (held_v == SPV_CURRAH ? currah_start()
                 : exact_start(held_v == SPV_AL2 ? ROM_AL2 : ROM_012))
            return 1;
        held_id = stream_id;
    }
    if (held_v == SPV_TABLE)
        rc = sp0256_table_run(&held_table, p, n, speed_rate(SP_RATE, s), sink, ctx);
    else if (held_v == SPV_CURRAH)
        rc = currah_more(p, n, last, speed_rate(CURRAH_RATE, s), sink, ctx);
    else
        rc = exact_run(p, n, last, speed_rate(SP_RATE, s), sink, ctx);
    if (last || rc)
        held_id = 0;
    return rc;
}

static void sp0256_end_stream(void)
{
    held_id = 0;
}

/* Currah string to bytes with the stored Currah image, then played. */
static int currah_text(const speech_settings *s, const char *text, size_t len,
                       pcm_sink sink, void *ctx)
{
    uint8_t image[ROM_MAX_SIZE], *bytes;
    int n, rc;

    if (!roms_copy(ROM_CURRAH, image, sizeof image)) {
        fprintf(stderr, "joshuad: sp0256 currah: Currah ROM is not held\n");
        return 1;
    }
    bytes = malloc(2 * len + 1);
    if (!bytes) {
        fprintf(stderr, "joshuad: sp0256 currah: out of memory\n");
        return 1;
    }
    n = currah_parse(image, (const uint8_t *)text, len, bytes, 2 * len + 1);
    if (n < 0) {
        fprintf(stderr, "joshuad: sp0256 currah: string does not parse\n");
        free(bytes);
        return 1;
    }
    rc = currah_play(bytes, (size_t)n, s, sink, ctx);
    free(bytes);
    return rc;
}

/* CTS256A-AL2 image in the converter; synth thread only. */
static int cts_loaded;
static uint32_t cts_crc;

/* Loads the stored CTS256A-AL2 image into the converter when it differs from
   the one there. 0 ready, 1 failed (logged; tried again on the next job). */
static int cts_ready(void)
{
    uint8_t image[ROM_MAX_SIZE];
    size_t size = roms_copy(ROM_CTS256A, image, sizeof image);
    uint32_t crc;

    if (!size) {
        fprintf(stderr, "joshuad: sp0256 text: CTS256A-AL2 is not held\n");
        return 1;
    }
    crc = roms_crc32(image, size);
    if (cts_loaded && crc == cts_crc)
        return 0;
    cts_loaded = 0;
    if (cts256a_load(image, size)) {
        fprintf(stderr, "joshuad: sp0256 text: CTS256A-AL2 did not start\n");
        return 1;
    }
    cts_loaded = 1;
    cts_crc = crc;
    return 0;
}

#define SP_PAUSE_MAX 4  /* codes 0 to 4 are pauses */

/* Text to codes through the CTS256A-AL2. Codes are spoken in runs as a
   PHONEME job of the voice: a run ends at a pause code once it holds a code
   that is not a pause, and the rest is spoken at the end. The sink is called
   with no samples at each poll so STOP is seen. */
static int sp0256_speak_text(const speech_settings *s, const char *utf8, size_t len,
                             pcm_sink sink, void *ctx)
{
    int v = voice_id(s->voice);
    int rate = speed_rate(SP_RATE, s);
    uint8_t *codes = NULL, code;
    size_t n = 0, cap = 0;
    int r, rc, sound = 0;

    if (v == SPV_CURRAH)
        return currah_text(s, utf8, len, sink, ctx);
    if (v != SPV_TABLE && v != SPV_AL2) {
        fprintf(stderr, "joshuad: sp0256 voice %s text: not built\n",
                voices[v < 0 ? SPV_TABLE : v].name);
        return 1;
    }
    if (cts_ready())
        return 1;
    cts256a_begin((const uint8_t *)utf8, len);
    while ((r = cts256a_next(&code)) != 0) {
        if (r < 0) {
            fprintf(stderr, "joshuad: sp0256 text: conversion failed after %lu instructions\n",
                    cts256a_instructions());
            free(codes);
            return 1;
        }
        if (r == CTS256A_MORE) {
            if (sink(ctx, NULL, 0, rate)) {
                free(codes);
                return 1;
            }
            continue;
        }
        if (n == cap) {
            uint8_t *nc = realloc(codes, cap ? cap * 2 : 2048);
            if (!nc) {
                fprintf(stderr, "joshuad: sp0256 text: out of memory\n");
                free(codes);
                return 1;
            }
            codes = nc;
            cap = cap ? cap * 2 : 2048;
        }
        if (!code_ok(v, code)) {
            fprintf(stderr, "joshuad: sp0256 text: code %u out of range for voice %s\n",
                    (unsigned)code, voices[v].name);
            free(codes);
            return 1;
        }
        codes[n++] = code;
        if (code > SP_PAUSE_MAX) {
            sound = 1;
        } else if (sound) {
            rc = sp0256_speak_phonemes(s, codes, n, sink, ctx);
            if (rc) {
                free(codes);
                return rc;
            }
            n = 0;
            sound = 0;
        }
    }
    rc = n ? sp0256_speak_phonemes(s, codes, n, sink, ctx) : 0;
    free(codes);
    return rc;
}

/* Output gain per voice: 012 phrases are louder than the AL2 voices. */
static int sp0256_gain(const speech_settings *s)
{
    return voice_id(s->voice) == SPV_012 ? 320 : 512;
}

const speech_engine engine_sp0256 = {
    .id = JP_ENG_SP0256,
    .name = "sp0256",
    .defaults = { [JP_PARAM_PITCH] = 128, [JP_PARAM_SPEED] = 128,
                  [JP_PARAM_VOLUME] = 255 },
    .init = NULL,
    .check_param = sp0256_check_param,
    .check_voice = sp0256_check_voice,
    .check_phonemes = NULL,
    .check_request = sp0256_check_request,
    .text_status = 0,
    .clock_params = 1,
    .job_gain_q8 = sp0256_gain,
    .speak_text = sp0256_speak_text,
    .speak_phonemes = sp0256_speak_phonemes,
    .speak_piece = sp0256_speak_piece,
    .end_stream = sp0256_end_stream,
    .list = sp0256_list,
};
