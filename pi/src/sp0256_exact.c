/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * SP0256 emulation: micro-sequencer, 12-pole filter, ALD and LRQ handling.
 *
 * Copyright (c) 1998-2000, Joseph Zbiciak
 * Changes by Michel Bernard (GmEsoft).
 * Ported from GmEsoft/SP0256_CTS256A-AL2, directory SP0256, commit
 * 7d10f77af79be549429b3371b9945b91bc1d5b49 (sp0256.c, sp0256.h).
 *
 * Differences from that commit:
 *  - Removed: debug printing and its flags, the opcode and label tables,
 *    the single-step code, the SPB-640 FIFO (data path, fifo_sel and the
 *    FIFO write and read ports), the INTV sound-buffer code, the unused
 *    fields now, sound_current, sample_frc and sample_int, sp0256_exec,
 *    sp0256_setLabels, sp0256_setDebug and sp0256_setFifoEnabled.
 *  - The chip state is static and private to this file; the entry points are
 *    spx_load, spx_reset, spx_lrq, spx_ald, spx_sample, spx_halted,
 *    spx_looping and spx_busy.
 *  - The ROM is a 4096-byte page copied by spx_load (zero padded); spx_reset
 *    does what ivoice_init does, with that page as the mask.
 *  - lpc12_update writes the one output sample through a pointer instead of
 *    into the SCBUF ring (the stored value is unchanged).
 *  - The assert on the data-format index is a halt of the sequencer; the
 *    rows it guards are unreachable from any opcode.
 *  - A halted chip is silent and a write to it starts at once, unless
 *    spx_looping is set: then, as at that commit, the halted chip keeps
 *    running repeats of its last frame and takes a written address at the
 *    end of a repeat.
 *  The integer widths, shifts, wraps and order of operations are unchanged.
 *
 * This program is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation; either version 2 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
 * General Public License for more details.
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "sp0256_exact.h"

#define PER_PAUSE    (64)               /* Equiv timing period for pauses.  */
#define PER_NOISE    (64)               /* Equiv timing period for noise.   */

typedef struct lpc12_t
{
    int      rpt, cnt;       /* Repeat counter, Period down-counter.         */
    uint32_t per, rng;       /* Period, Random Number Generator              */
    int      amp;
    int16_t  f_coef[6];      /* F0 through F5.                               */
    int16_t  b_coef[6];      /* B0 through B5.                               */
    int16_t  z_data[6][2];   /* Time-delay data for the filter stages.       */
    uint8_t  r[16];          /* The encoded register set.                    */
    int      interp;
} lpc12_t;

typedef struct ivoice_t
{
    int      silent;         /* Flag:  chip is silent.                       */
    lpc12_t  filt;           /* 12-pole filter                               */
    int      lrq;            /* Load ReQuest.  != 0 if we can accept a load  */
    int      ald;            /* Address LoaD.                                */
    int      pc;             /* Microcontroller's PC value.                  */
    int      stack;          /* Microcontroller's PC stack.                  */
    int      halted;         /* True when CPU is halted.                     */
    uint32_t mode;           /* Mode register.                               */
    uint32_t page;           /* Page set by SETPAGE                          */
    const uint8_t *rom[16];  /* 4K ROM pages.                                */
} ivoice_t;

static ivoice_t intellivoice;
static uint8_t  rom_page[4096];

static int16_t limit(int16_t s);
static uint32_t bitrev(uint32_t val);
static int lpc12_update(lpc12_t *f, int, int16_t *);
static void lpc12_regdec(lpc12_t *f);
static uint32_t sp0256_getb(ivoice_t *ivoice, int len);
static void sp0256_micro(ivoice_t *iv);

/* Coefficient quantization table. */
static const int16_t qtbl[128] =
{
    0,      9,      17,     25,     33,     41,     49,     57,
    65,     73,     81,     89,     97,     105,    113,    121,
    129,    137,    145,    153,    161,    169,    177,    185,
    193,    201,    209,    217,    225,    233,    241,    249,
    257,    265,    273,    281,    289,    297,    301,    305,
    309,    313,    317,    321,    325,    329,    333,    337,
    341,    345,    349,    353,    357,    361,    365,    369,
    373,    377,    381,    385,    389,    393,    397,    401,
    405,    409,    413,    417,    421,    425,    427,    429,
    431,    433,    435,    437,    439,    441,    443,    445,
    447,    449,    451,    453,    455,    457,    459,    461,
    463,    465,    467,    469,    471,    473,    475,    477,
    479,    481,    482,    483,    484,    485,    486,    487,
    488,    489,    490,    491,    492,    493,    494,    495,
    496,    497,    498,    499,    500,    501,    502,    503,
    504,    505,    506,    507,    508,    509,    510,    511
};

/* Limiter function for digital sample output. */
static int16_t limit(int16_t s)
{
    if (s >  127) return  127;
    if (s < -128) return -128;
    return s;
}

/* Decode amplitude register: 3 bits of exponent, 5 bits of mantissa. */
static int amp_decode(uint8_t a)
{
    int expn = (a & 0xE0) >> 5;
    int mant = (a & 0x1F);
    int ampl = mant << expn;

    return ampl;
}

/* Update the 12-pole filter, outputting samples. */
static int lpc12_update(lpc12_t *f, int num_samp, int16_t *out)
{
    int i, j;
    int16_t samp;
    int do_int, bit;

    for (i = 0; i < num_samp; i++)
    {
        /* Generate a series of periodic impulses, or random noise. */
        do_int = 0;
        samp   = 0;
        bit    = f->rng & 1;
        f->rng = (f->rng >> 1) ^ (bit ? 0x4001 : 0);

        if (f->cnt <= 0)
        {
            if (f->rpt <= 0)      /* Stop if we expire the repeat counter */
            {
                f->cnt = f->rpt = 0;
                break;
            }

            --f->rpt;

            f->cnt = f->per ? f->per : PER_NOISE;
            samp   = (int16_t)(f->amp);
            do_int = f->interp;
        }

        --f->cnt;

        if (!f->per)
            samp   = (int16_t)( bit ? -f->amp : f->amp );

        /* If we need to, process the interpolation registers. */
        if (do_int)
        {
            f->r[0] += f->r[14];
            f->r[1] += f->r[15];

            f->amp   = amp_decode(f->r[0]);
            f->per   = f->r[1];

            do_int   = 0;
        }

        /* Six second-order stages. */
        for (j = 0; j < 6; j++)
        {
            samp += (((int)f->b_coef[j] * (int)f->z_data[j][1]) >> 9);
            samp += (((int)f->f_coef[j] * (int)f->z_data[j][0]) >> 8);

            f->z_data[j][1] = f->z_data[j][0];
            f->z_data[j][0] = samp;
        }

        *out = limit(samp >> 4) * 256;
    }

    return i;
}

static const int stage_map[6] = { 3, 0, 4, 1, 5, 2 };

/* Decode the register set in the filter bank. */
static void lpc12_regdec(lpc12_t *f)
{
    int i;

    /* Force cnt to 0 to get the initial impulse. */
    f->amp = amp_decode(f->r[0]);
    f->cnt = 0;
    f->per = f->r[1];

    /* Decode the filter coefficients from the quant table. */
    for (i = 0; i < 6; i++)
    {
        #define IQ(x) (((x) & 0x80) ? qtbl[0x7F & -(x)] : -qtbl[(x)])

        f->b_coef[stage_map[i]] = IQ(f->r[2 + 2*i]);
        f->f_coef[stage_map[i]] = IQ(f->r[3 + 2*i]);
    }

    /* Set the Interp flag based on whether we have interpolation parms. */
    f->interp = f->r[14] || f->r[15];

    return;
}

/*
 * Data format table for the micro-sequencer.
 *  len     4 bits      Length of field to extract
 *  lshift  4 bits      Left-shift amount on field
 *  param   4 bits      Parameter number being updated
 *  delta   1 bit       This is a delta-update.  (Implies sign-extend)
 *  field   1 bit       This is a field replace.
 *  clr5    1 bit       Clear F5, B5.
 *  clrall  1 bit       Clear all before doing this update
 */
#define CR(l,s,p,d,f,c5,ca)         \
        (                           \
            (((l)  & 15) <<  0) |   \
            (((s)  & 15) <<  4) |   \
            (((p)  & 15) <<  8) |   \
            (((d)  &  1) << 12) |   \
            (((f)  &  1) << 13) |   \
            (((c5) &  1) << 14) |   \
            (((ca) &  1) << 15)     \
        )

#define CR_DELTA  CR(0,0,0,1,0,0,0)
#define CR_FIELD  CR(0,0,0,0,1,0,0)
#define CR_CLR5   CR(0,0,0,0,0,1,0)
#define CR_CLRL   CR(0,0,0,0,0,0,1)
#define CR_LEN(x) ((x) & 15)
#define CR_SHF(x) (((x) >> 4) & 15)
#define CR_PRM(x) (((x) >> 8) & 15)

enum { AM = 0, PR, B0, F0, B1, F1, B2, F2, B3, F3, B4, F4, B5, F5, IA, IP };

static const uint16_t sp0256_datafmt[] =
{
    /* OPCODE 1111: PAUSE */
    /*    0 */  CR( 0,  0,  0,  0,  0,  0,  0),

    /* Opcode 0001: LOADALL, modes x1 */
    /*    1 */  CR( 8,  0,  AM, 0,  0,  0,  0),
    /*    2 */  CR( 8,  0,  PR, 0,  0,  0,  0),
    /*    3 */  CR( 8,  0,  B0, 0,  0,  0,  0),
    /*    4 */  CR( 8,  0,  F0, 0,  0,  0,  0),
    /*    5 */  CR( 8,  0,  B1, 0,  0,  0,  0),
    /*    6 */  CR( 8,  0,  F1, 0,  0,  0,  0),
    /*    7 */  CR( 8,  0,  B2, 0,  0,  0,  0),
    /*    8 */  CR( 8,  0,  F2, 0,  0,  0,  0),
    /*    9 */  CR( 8,  0,  B3, 0,  0,  0,  0),
    /*   10 */  CR( 8,  0,  F3, 0,  0,  0,  0),
    /*   11 */  CR( 8,  0,  B4, 0,  0,  0,  0),
    /*   12 */  CR( 8,  0,  F4, 0,  0,  0,  0),
    /*   13 */  CR( 8,  0,  B5, 0,  0,  0,  0),
    /*   14 */  CR( 8,  0,  F5, 0,  0,  0,  0),
    /*   15 */  CR( 8,  0,  IA, 0,  0,  0,  0),
    /*   16 */  CR( 8,  0,  IP, 0,  0,  0,  0),

    /* Opcode 0100: LOAD_4, mode 00 and 01 */
    /*   17 */  CR( 6,  2,  AM, 0,  0,  0,  1),
    /*   18 */  CR( 8,  0,  PR, 0,  0,  0,  0),
    /*   19 */  CR( 4,  3,  B3, 0,  0,  0,  0),
    /*   20 */  CR( 6,  2,  F3, 0,  0,  0,  0),
    /*   21 */  CR( 7,  1,  B4, 0,  0,  0,  0),
    /*   22 */  CR( 6,  2,  F4, 0,  0,  0,  0),
    /* mode 01 only */
    /*   23 */  CR( 8,  0,  B5, 0,  0,  0,  0),
    /*   24 */  CR( 8,  0,  F5, 0,  0,  0,  0),

    /* mode 10 and 11 */
    /*   25 */  CR( 6,  2,  AM, 0,  0,  0,  1),
    /*   26 */  CR( 8,  0,  PR, 0,  0,  0,  0),
    /*   27 */  CR( 6,  1,  B3, 0,  0,  0,  0),
    /*   28 */  CR( 7,  1,  F3, 0,  0,  0,  0),
    /*   29 */  CR( 8,  0,  B4, 0,  0,  0,  0),
    /*   30 */  CR( 8,  0,  F4, 0,  0,  0,  0),
    /* mode 11 only */
    /*   31 */  CR( 8,  0,  B5, 0,  0,  0,  0),
    /*   32 */  CR( 8,  0,  F5, 0,  0,  0,  0),

    /* Opcode 0110: SETMSB_6, mode 00 only */
    /*   33 */  CR( 0,  0,  0,  0,  0,  0,  0),
    /* mode 00 and 01 */
    /*   34 */  CR( 6,  2,  AM, 0,  0,  0,  0),
    /*   35 */  CR( 6,  2,  F3, 0,  1,  0,  0),
    /*   36 */  CR( 6,  2,  F4, 0,  1,  0,  0),
    /* mode 01 only */
    /*   37 */  CR( 8,  0,  F5, 0,  1,  0,  0),

    /* mode 10 only */
    /*   38 */  CR( 0,  0,  0,  0,  0,  0,  0),
    /* mode 10 and 11 */
    /*   39 */  CR( 6,  2,  AM, 0,  0,  0,  0),
    /*   40 */  CR( 7,  1,  F3, 0,  1,  0,  0),
    /*   41 */  CR( 8,  0,  F4, 0,  1,  0,  0),
    /* mode 11 only */
    /*   42 */  CR( 8,  0,  F5, 0,  1,  0,  0),

    /*   43 */  0,
    /*   44 */  0,

    /* Opcode 1001: DELTA_9, mode 00 and 01 */
    /*   45 */  CR( 4,  2,  AM, 1,  0,  0,  0),
    /*   46 */  CR( 5,  0,  PR, 1,  0,  0,  0),
    /*   47 */  CR( 3,  4,  B0, 1,  0,  0,  0),
    /*   48 */  CR( 3,  3,  F0, 1,  0,  0,  0),
    /*   49 */  CR( 3,  4,  B1, 1,  0,  0,  0),
    /*   50 */  CR( 3,  3,  F1, 1,  0,  0,  0),
    /*   51 */  CR( 3,  4,  B2, 1,  0,  0,  0),
    /*   52 */  CR( 3,  3,  F2, 1,  0,  0,  0),
    /*   53 */  CR( 3,  3,  B3, 1,  0,  0,  0),
    /*   54 */  CR( 4,  2,  F3, 1,  0,  0,  0),
    /*   55 */  CR( 4,  1,  B4, 1,  0,  0,  0),
    /*   56 */  CR( 4,  2,  F4, 1,  0,  0,  0),
    /* mode 01 only */
    /*   57 */  CR( 5,  0,  B5, 1,  0,  0,  0),
    /*   58 */  CR( 5,  0,  F5, 1,  0,  0,  0),

    /* mode 10 and 11 */
    /*   59 */  CR( 4,  2,  AM, 1,  0,  0,  0),
    /*   60 */  CR( 5,  0,  PR, 1,  0,  0,  0),
    /*   61 */  CR( 4,  1,  B0, 1,  0,  0,  0),
    /*   62 */  CR( 4,  2,  F0, 1,  0,  0,  0),
    /*   63 */  CR( 4,  1,  B1, 1,  0,  0,  0),
    /*   64 */  CR( 4,  2,  F1, 1,  0,  0,  0),
    /*   65 */  CR( 4,  1,  B2, 1,  0,  0,  0),
    /*   66 */  CR( 4,  2,  F2, 1,  0,  0,  0),
    /*   67 */  CR( 4,  1,  B3, 1,  0,  0,  0),
    /*   68 */  CR( 5,  1,  F3, 1,  0,  0,  0),
    /*   69 */  CR( 5,  0,  B4, 1,  0,  0,  0),
    /*   70 */  CR( 5,  0,  F4, 1,  0,  0,  0),
    /* mode 11 only */
    /*   71 */  CR( 5,  0,  B5, 1,  0,  0,  0),
    /*   72 */  CR( 5,  0,  F5, 1,  0,  0,  0),

    /* Opcode 1010: SETMSB_A, mode 00 only */
    /*   73 */  CR( 0,  0,  0,  0,  0,  0,  0),
    /* mode 00 and 01 */
    /*   74 */  CR( 6,  2,  AM, 0,  0,  0,  0),
    /*   75 */  CR( 5,  3,  F0, 0,  1,  0,  0),
    /*   76 */  CR( 5,  3,  F1, 0,  1,  0,  0),
    /*   77 */  CR( 5,  3,  F2, 0,  1,  0,  0),

    /* mode 10 only */
    /*   78 */  CR( 0,  0,  0,  0,  0,  0,  0),
    /* mode 10 and 11 */
    /*   79 */  CR( 6,  2,  AM, 0,  0,  0,  0),
    /*   80 */  CR( 6,  2,  F0, 0,  1,  0,  0),
    /*   81 */  CR( 6,  2,  F1, 0,  1,  0,  0),
    /*   82 */  CR( 6,  2,  F2, 0,  1,  0,  0),

    /* Opcodes 0010 LOAD_2 and 1100 LOAD_C, mode 00 and 10 */
    /*   83 */  CR( 6,  2,  AM, 0,  0,  0,  0),
    /*   84 */  CR( 8,  0,  PR, 0,  0,  0,  0),
    /*   85 */  CR( 3,  4,  B0, 0,  0,  0,  0),
    /*   86 */  CR( 5,  3,  F0, 0,  0,  0,  0),
    /*   87 */  CR( 3,  4,  B1, 0,  0,  0,  0),
    /*   88 */  CR( 5,  3,  F1, 0,  0,  0,  0),
    /*   89 */  CR( 3,  4,  B2, 0,  0,  0,  0),
    /*   90 */  CR( 5,  3,  F2, 0,  0,  0,  0),
    /*   91 */  CR( 4,  3,  B3, 0,  0,  0,  0),
    /*   92 */  CR( 6,  2,  F3, 0,  0,  0,  0),
    /*   93 */  CR( 7,  1,  B4, 0,  0,  0,  0),
    /*   94 */  CR( 6,  2,  F4, 0,  0,  0,  0),
    /* LOAD_2 only */
    /*   95 */  CR( 5,  0,  IA, 0,  0,  0,  0),
    /*   96 */  CR( 5,  0,  IP, 0,  0,  0,  0),

    /* mode 10 */
    /*   97 */  CR( 6,  2,  AM, 0,  0,  0,  0),
    /*   98 */  CR( 8,  0,  PR, 0,  0,  0,  0),
    /*   99 */  CR( 6,  1,  B0, 0,  0,  0,  0),
    /*  100 */  CR( 6,  2,  F0, 0,  0,  0,  0),
    /*  101 */  CR( 6,  1,  B1, 0,  0,  0,  0),
    /*  102 */  CR( 6,  2,  F1, 0,  0,  0,  0),
    /*  103 */  CR( 6,  1,  B2, 0,  0,  0,  0),
    /*  104 */  CR( 6,  2,  F2, 0,  0,  0,  0),
    /*  105 */  CR( 6,  1,  B3, 0,  0,  0,  0),
    /*  106 */  CR( 7,  1,  F3, 0,  0,  0,  0),
    /*  107 */  CR( 8,  0,  B4, 0,  0,  0,  0),
    /*  108 */  CR( 8,  0,  F4, 0,  0,  0,  0),
    /* LOAD_2 only */
    /*  109 */  CR( 5,  0,  IA, 0,  0,  0,  0),
    /*  110 */  CR( 5,  0,  IP, 0,  0,  0,  0),

    /* Opcode 1101: DELTA_D, mode 00 and 01 */
    /*  111 */  CR( 4,  2,  AM, 1,  0,  0,  1),
    /*  112 */  CR( 5,  0,  PR, 1,  0,  0,  0),
    /*  113 */  CR( 3,  3,  B3, 1,  0,  0,  0),
    /*  114 */  CR( 4,  2,  F3, 1,  0,  0,  0),
    /*  115 */  CR( 4,  1,  B4, 1,  0,  0,  0),
    /*  116 */  CR( 4,  2,  F4, 1,  0,  0,  0),
    /* mode 01 only */
    /*  117 */  CR( 5,  0,  B5, 1,  0,  0,  0),
    /*  118 */  CR( 5,  0,  F5, 1,  0,  0,  0),

    /* mode 10 and 11 */
    /*  119 */  CR( 4,  2,  AM, 1,  0,  0,  0),
    /*  120 */  CR( 5,  0,  PR, 1,  0,  0,  0),
    /*  121 */  CR( 4,  1,  B3, 1,  0,  0,  0),
    /*  122 */  CR( 5,  1,  F3, 1,  0,  0,  0),
    /*  123 */  CR( 5,  0,  B4, 1,  0,  0,  0),
    /*  124 */  CR( 5,  0,  F4, 1,  0,  0,  0),
    /* mode 11 only */
    /*  125 */  CR( 5,  0,  B5, 1,  0,  0,  0),
    /*  126 */  CR( 5,  0,  F5, 1,  0,  0,  0),

    /* Opcode 1110: LOAD_E */
    /*  127 */  CR( 6,  2,  AM, 0,  0,  0,  0),
    /*  128 */  CR( 8,  0,  PR, 0,  0,  0,  0),

    /* Opcodes 0010 LOAD_2 and 1100 LOAD_C, mode 01 and 11 */
    /*  129 */  CR( 6,  2,  AM, 0,  0,  0,  0),
    /*  130 */  CR( 8,  0,  PR, 0,  0,  0,  0),
    /*  131 */  CR( 3,  4,  B0, 0,  0,  0,  0),
    /*  132 */  CR( 5,  3,  F0, 0,  0,  0,  0),
    /*  133 */  CR( 3,  4,  B1, 0,  0,  0,  0),
    /*  134 */  CR( 5,  3,  F1, 0,  0,  0,  0),
    /*  135 */  CR( 3,  4,  B2, 0,  0,  0,  0),
    /*  136 */  CR( 5,  3,  F2, 0,  0,  0,  0),
    /*  137 */  CR( 4,  3,  B3, 0,  0,  0,  0),
    /*  138 */  CR( 6,  2,  F3, 0,  0,  0,  0),
    /*  139 */  CR( 7,  1,  B4, 0,  0,  0,  0),
    /*  140 */  CR( 6,  2,  F4, 0,  0,  0,  0),
    /*  141 */  CR( 8,  0,  B5, 0,  0,  0,  0),
    /*  142 */  CR( 8,  0,  F5, 0,  0,  0,  0),
    /* LOAD_2 only */
    /*  143 */  CR( 5,  0,  IA, 0,  0,  0,  0),
    /*  144 */  CR( 5,  0,  IP, 0,  0,  0,  0),

    /* mode 11 */
    /*  145 */  CR( 6,  2,  AM, 0,  0,  0,  0),
    /*  146 */  CR( 8,  0,  PR, 0,  0,  0,  0),
    /*  147 */  CR( 6,  1,  B0, 0,  0,  0,  0),
    /*  148 */  CR( 6,  2,  F0, 0,  0,  0,  0),
    /*  149 */  CR( 6,  1,  B1, 0,  0,  0,  0),
    /*  150 */  CR( 6,  2,  F1, 0,  0,  0,  0),
    /*  151 */  CR( 6,  1,  B2, 0,  0,  0,  0),
    /*  152 */  CR( 6,  2,  F2, 0,  0,  0,  0),
    /*  153 */  CR( 6,  1,  B3, 0,  0,  0,  0),
    /*  154 */  CR( 7,  1,  F3, 0,  0,  0,  0),
    /*  155 */  CR( 8,  0,  B4, 0,  0,  0,  0),
    /*  156 */  CR( 8,  0,  F4, 0,  0,  0,  0),
    /*  157 */  CR( 8,  0,  B5, 0,  0,  0,  0),
    /*  158 */  CR( 8,  0,  F5, 0,  0,  0,  0),
    /* LOAD_2 only */
    /*  159 */  CR( 5,  0,  IA, 0,  0,  0,  0),
    /*  160 */  CR( 5,  0,  IP, 0,  0,  0,  0),

    /* Opcodes 0011 SETMSB_3 and 0101 SETMSB_5, mode 00 only */
    /*  161 */  CR( 0,  0,  0,  0,  0,  0,  0),
    /* mode 00 and 01 */
    /*  162 */  CR( 6,  2,  AM, 0,  0,  0,  0),
    /*  163 */  CR( 8,  0,  PR, 0,  0,  0,  0),
    /*  164 */  CR( 5,  3,  F0, 0,  1,  0,  0),
    /*  165 */  CR( 5,  3,  F1, 0,  1,  0,  0),
    /*  166 */  CR( 5,  3,  F2, 0,  1,  0,  0),
    /* SETMSB_3 only */
    /*  167 */  CR( 5,  0,  IA, 0,  0,  0,  0),
    /*  168 */  CR( 5,  0,  IP, 0,  0,  0,  0),

    /* mode 10 only */
    /*  169 */  CR( 0,  0,  0,  0,  0,  0,  0),
    /* mode 10 and 11 */
    /*  170 */  CR( 6,  2,  AM, 0,  0,  0,  0),
    /*  171 */  CR( 8,  0,  PR, 0,  0,  0,  0),
    /*  172 */  CR( 6,  2,  F0, 0,  1,  0,  0),
    /*  173 */  CR( 6,  2,  F1, 0,  1,  0,  0),
    /*  174 */  CR( 6,  2,  F2, 0,  1,  0,  0),
    /* SETMSB_3 only */
    /*  175 */  CR( 5,  0,  IA, 0,  0,  0,  0),
    /*  176 */  CR( 5,  0,  IP, 0,  0,  0,  0),

    /* Opcode 0001: LOADALL, mode x0 */
    /*  177 */  CR( 8,  0,  AM, 0,  0,  0,  0),
    /*  178 */  CR( 8,  0,  PR, 0,  0,  0,  0),
    /*  179 */  CR( 8,  0,  B0, 0,  0,  0,  0),
    /*  180 */  CR( 8,  0,  F0, 0,  0,  0,  0),
    /*  181 */  CR( 8,  0,  B1, 0,  0,  0,  0),
    /*  182 */  CR( 8,  0,  F1, 0,  0,  0,  0),
    /*  183 */  CR( 8,  0,  B2, 0,  0,  0,  0),
    /*  184 */  CR( 8,  0,  F2, 0,  0,  0,  0),
    /*  185 */  CR( 8,  0,  B3, 0,  0,  0,  0),
    /*  186 */  CR( 8,  0,  F3, 0,  0,  0,  0),
    /*  187 */  CR( 8,  0,  B4, 0,  0,  0,  0),
    /*  188 */  CR( 8,  0,  F4, 0,  0,  0,  0),
    /*  189 */  CR( 8,  0,  IA, 0,  0,  0,  0),
    /*  190 */  CR( 8,  0,  IP, 0,  0,  0,  0),
};

static const int16_t sp0256_df_idx[16 * 8] =
{
    /*  OPCODE 0000 */      -1, -1,     -1, -1,     -1, -1,     -1, -1,
    /*  OPCODE 1000 */      -1, -1,     -1, -1,     -1, -1,     -1, -1,
    /*  OPCODE 0100 */      17, 22,     17, 24,     25, 30,     25, 32,
    /*  OPCODE 1100 */      83, 94,     129,142,    97, 108,    145,158,
    /*  OPCODE 0010 */      83, 96,     129,144,    97, 110,    145,160,
    /*  OPCODE 1010 */      73, 77,     74, 77,     78, 82,     79, 82,
    /*  OPCODE 0110 */      33, 36,     34, 37,     38, 41,     39, 42,
    /*  OPCODE 1110 */      127,128,    127,128,    127,128,    127,128,
    /*  OPCODE 0001 */      177,190,    1,  16,     177,190,    1,  16,
    /*  OPCODE 1001 */      45, 56,     45, 58,     59, 70,     59, 72,
    /*  OPCODE 0101 */      161,166,    162,166,    169,174,    170,174,
    /*  OPCODE 1101 */      111,116,    111,118,    119,124,    119,126,
    /*  OPCODE 0011 */      161,168,    162,168,    169,176,    170,176,
    /*  OPCODE 1011 */      -1, -1,     -1, -1,     -1, -1,     -1, -1,
    /*  OPCODE 0111 */      -1, -1,     -1, -1,     -1, -1,     -1, -1,
    /*  OPCODE 1111 */      0,  0,      0,  0,      0,  0,      0,  0
};

/* Bit-reverse a 32-bit number. */
static uint32_t bitrev(uint32_t val)
{
    val = ((val & 0xFFFF0000) >> 16) | ((val & 0x0000FFFF) << 16);
    val = ((val & 0xFF00FF00) >>  8) | ((val & 0x00FF00FF) <<  8);
    val = ((val & 0xF0F0F0F0) >>  4) | ((val & 0x0F0F0F0F) <<  4);
    val = ((val & 0xCCCCCCCC) >>  2) | ((val & 0x33333333) <<  2);
    val = ((val & 0xAAAAAAAA) >>  1) | ((val & 0x55555555) <<  1);

    return val;
}

/* Get up to 8 bits at the current PC. */
static uint32_t sp0256_getb(ivoice_t *ivoice, int len)
{
    uint32_t data = 0;
    uint32_t d0, d1;

    /* Grab two adjacent bytes; the field comes from the bit boundary. */
    int idx0 = (ivoice->pc    ) >> 3, page0 = idx0 >> 12;
    int idx1 = (ivoice->pc + 8) >> 3, page1 = idx1 >> 12;

    idx0 &= 0xFFF;
    idx1 &= 0xFFF;

    d0 = d1 = 0;

    if (ivoice->rom[page0]) d0 = ivoice->rom[page0][idx0];
    if (ivoice->rom[page1]) d1 = ivoice->rom[page1][idx1];

    data = ((d1 << 8) | d0) >> (ivoice->pc & 7);

    ivoice->pc += len;

    /* Mask data to the requested length. */
    data &= ((1u << len) - 1);

    return data;
}

/* Emulate the micro-sequencer: execute instructions until the repeat count
   is non-zero or the sequencer is halted by an RTS to 0. */
static void sp0256_micro(ivoice_t *iv)
{
    uint8_t  immed4;
    uint8_t  opcode;
    uint16_t cr;
    int      ctrl_xfer = 0;
    int      repeat    = 0;
    int      i, idx0, idx1;

    /* Only execute instructions while the filter is not busy. */
    while (iv->filt.rpt <= 0 && iv->filt.cnt <= 0)
    {
        /* If halted, see if a new command is pending in the ALD buffer. */
        if (iv->halted && !iv->lrq)
        {
            iv->pc       = iv->ald | (0x1000 << 3);
            iv->halted   = 0;
            iv->lrq      = 0x8000;
            iv->ald      = 0;
        }

        /* If we're still halted, do nothing. */
        if (iv->halted)
        {
            iv->filt.rpt = 1;
            iv->filt.cnt = 0;
            iv->lrq      = 0x8000;
            iv->ald      = 0;
            return;
        }

        /* First 8 bits of the opcode: immed4 followed by opcode. */
        immed4 = (uint8_t)sp0256_getb(iv, 4);
        opcode = (uint8_t)sp0256_getb(iv, 4);
        repeat = 0;
        ctrl_xfer = 0;

        switch (opcode)
        {
            /* OPCODE 0000:  RTS / SETPAGE */
            case 0x0:
            {
                if (immed4)     /* SETPAGE */
                {
                    iv->page = bitrev(immed4) >> 13;
                } else
                {
                    uint32_t btrg;

                    btrg = iv->stack;

                    iv->stack = 0;

                    /* A zero branch target is a HLT; otherwise an RTS. */
                    if (!btrg)
                    {
                        iv->halted = 1;
                        iv->pc     = 0;
                        ctrl_xfer  = 1;
                    } else
                    {
                        iv->pc    = btrg;
                        ctrl_xfer = 1;
                    }
                }

                break;
            }

            /* OPCODE 0111:  JMP;  OPCODE 1011:  JSR */
            case 0xE:
            case 0xD:
            {
                int btrg;

                btrg = iv->page                           |
                       (bitrev(immed4)             >> 17) |
                       (bitrev(sp0256_getb(iv, 8)) >> 21);
                ctrl_xfer = 1;

                /* A JSR pushes a byte-aligned return address. */
                if (opcode == 0xD)
                    iv->stack = (iv->pc + 7) & ~7;

                iv->pc = btrg;
                break;
            }

            /* OPCODE 1000:  SETMODE */
            case 0x1:
            {
                iv->mode = ((immed4 & 8) >> 2) | (immed4 & 4) |
                           ((immed4 & 3) << 4);
                break;
            }

            /* All other opcodes load filter parameters. */
            default:
            {
                repeat    = immed4 | (iv->mode & 0x30);
                break;
            }
        }
        if (opcode != 1) /* SETMODE */
            iv->mode &= 0xF;

        if (ctrl_xfer)
            continue;

        /* With a repeat count, fetch the data block for the filter. */
        if (!repeat)
            continue;

        iv->filt.rpt = repeat;

        /* clear delay line on new opcode */
        for (i = 0; i < 6; i++)
             iv->filt.z_data[i][0] = iv->filt.z_data[i][1] = 0;

        i = (opcode << 3) | (iv->mode & 6);
        idx0 = sp0256_df_idx[i++];
        idx1 = sp0256_df_idx[i  ];

        if (!(idx0 >= 0 && idx1 >= 0 && idx1 >= idx0))
        {
            iv->halted   = 1;
            iv->pc       = 0;
            iv->filt.rpt = 1;
            iv->filt.cnt = 0;
            iv->lrq      = 0x8000;
            iv->ald      = 0;
            return;
        }

        /* In the 10-pole modes (x0), clear F5/B5. */
        if ((iv->mode & 2) == 0)
            iv->filt.r[F5] = iv->filt.r[B5] = 0;

        /* Step through control words in the description for data block. */
        for (i = idx0; i <= idx1; i++)
        {
            int len, shf, delta, field, prm, clrL;
            int8_t value;

            cr = sp0256_datafmt[i];

            len   = CR_LEN(cr);
            shf   = CR_SHF(cr);
            prm   = CR_PRM(cr);
            clrL  = cr & CR_CLRL;
            delta = cr & CR_DELTA;
            field = cr & CR_FIELD;
            value = 0;

            /* Clear any registers that were requested to be cleared. */
            if (clrL)
            {
                iv->filt.r[F0] = iv->filt.r[B0] = 0;
                iv->filt.r[F1] = iv->filt.r[B1] = 0;
                iv->filt.r[F2] = iv->filt.r[B2] = 0;
            }

            /* If this entry has a bitfield with it, grab the bitfield. */
            if (len)
            {
                value = (int8_t)sp0256_getb(iv, len);
            }
            else
            {
                continue;
            }

            /* Sign extend if this is a delta update. */
            if (delta)
            {
                if (value & (1u << (len - 1))) value |= -(int)(1u << len);
            }

            /* Shift the value to the appropriate precision. */
            if (shf)
                value = value < 0 ? -(-value << shf) : (value << shf);

            iv->silent = 0;

            /* Field-replace: insert the field. */
            if (field)
            {
                iv->filt.r[prm] &= ~(~0u << shf); /* Clear the old bits.    */
                iv->filt.r[prm] |= value;         /* Merge in the new bits. */

                continue;
            }

            /* Delta update: add to the appropriate field. */
            if (delta)
            {
                iv->filt.r[prm] += value;

                continue;
            }

            /* Otherwise, just write the new value. */
            iv->filt.r[prm] = value;
        }

        /* Most opcodes clear IA, IP. */
        if (opcode != 0x1 && opcode != 0x2 && opcode != 0x3)
        {
            iv->filt.r[IA] = 0;
            iv->filt.r[IP] = 0;
        }

        /* Special case:  Set PAUSE's equivalent period. */
        if (opcode == 0xF)
        {
            iv->silent     = 1;
            iv->filt.r[AM] = 0;
            iv->filt.r[PR] = PER_PAUSE;
        }

        /* Registers updated: decode them. */
        lpc12_regdec(&iv->filt);

        /* Break out since we now have a repeat count. */
        break;
    }
}

void spx_load(const uint8_t *rom, size_t len)
{
    if (len > sizeof rom_page)
        len = sizeof rom_page;
    memset(rom_page, 0, sizeof rom_page);
    if (len)
        memcpy(rom_page, rom, len);
}

/* Set by spx_looping, cleared by spx_reset. */
static int looping;

void spx_reset(void)
{
    ivoice_t *ivoice = &intellivoice;

    memset(ivoice, 0, sizeof(ivoice_t));

    ivoice->rom[1]     = rom_page;
    ivoice->filt.rng   = 1;

    ivoice->halted   = 1;
    ivoice->filt.rpt = -1;
    ivoice->lrq      = 0x8000;
    ivoice->page     = 0x1000 << 3;
    ivoice->silent   = 1;
    looping          = 0;
}

void spx_looping(int on)
{
    looping = on;
}

int spx_busy(void)
{
    return !intellivoice.lrq || (looping && !intellivoice.halted);
}

int spx_lrq(void)
{
    return intellivoice.lrq;
}

void spx_ald(uint8_t code)
{
    ivoice_t *ivoice = &intellivoice;

    /* Drop writes to the ALD register if we're busy. */
    if (!ivoice->lrq)
        return;

    /* LRQ goes busy; the command address times 2 bytes is the new PC. */
    ivoice->lrq = 0;
    ivoice->ald = (0xFF & code) << 4;

    /* A write to the ALD of a halted, resting chip starts it. */
    if (!looping && ivoice->halted && ivoice->filt.cnt <= 0)
        ivoice->filt.rpt = 0;
}

int16_t spx_sample(void)
{
    ivoice_t *ivoice = &intellivoice;
    int16_t out = 0;

    if (ivoice->filt.rpt <= 0 && ivoice->filt.cnt <= 0)
        sp0256_micro(ivoice);

    if ((ivoice->halted && !looping) ||
        (ivoice->silent && ivoice->filt.rpt <= 0 && ivoice->filt.cnt <= 0))
    {
        out = 0;
    }
    else
    {
        lpc12_update(&ivoice->filt, 1, &out);
    }

    return out;
}

int spx_halted(void)
{
    return intellivoice.halted;
}

long spx_guard(void)
{
#ifdef JOSHUA_TEST
    const char *g = getenv("JOSHUA_SPX_GUARD");
    char *end;
    long v;

    if (g && *g) {
        v = strtol(g, &end, 10);
        if (!*end && v > 0)
            return v;
    }
#endif
    return 600000L;
}
