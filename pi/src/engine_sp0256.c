/* SPDX-License-Identifier: MIT
 * Copyright 2026 Memotech-Bill
 * The sample loop is ported from pico-speek sp0256lib/sp0256.c (commit 0207922).
 */
#include <stdint.h>
#include <string.h>

#include "engine.h"

#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Woverflow"
#include "sp0256_al.h"
#pragma GCC diagnostic pop

#include "sp0256_table.h"

#define SP_BLOCK 256

void sp0256_table_begin(sp0256_table_state *st)
{
    st->rnd = 1;
    st->idl = 0;
}

int sp0256_table_speak(const uint8_t *data, size_t len, int rate,
                       pcm_sink sink, void *ctx)
{
    sp0256_table_state st;

    sp0256_table_begin(&st);
    return sp0256_table_run(&st, data, len, rate, sink, ctx);
}

int sp0256_table_run(sp0256_table_state *st, const uint8_t *data, size_t len, int rate,
                     pcm_sink sink, void *ctx)
{
    uint32_t rnd = st->rnd;
    int idl = st->idl;
    int dly[2][NSPFLT];
    int16_t buf[SP_BLOCK];
    size_t n = 0;

    for (size_t k = 0; k < len; k++)
        if (data[k] >= SP_TABLE_CODES)
            return -1;

    for (size_t k = 0; k < len; k++) {
        uint8_t al = data[k];
        const voice_t *pv = &voice[al_ptr[al]];
        uint32_t stp = (uint32_t)(al_ptr[al + 1] - al_ptr[al]);
        uint32_t cyc = pv->ncy;
        uint32_t cnt = pv->tim ? pv->tim : 64;

        memset(dly, 0, sizeof dly);
        for (;;) {
            int vout;
            if (pv->tim == 0) {
                uint32_t lsb = rnd & 1;
                vout = pv->vol;
                rnd >>= 1;
                if (lsb) {
                    rnd ^= 0x4001;
                    vout = -vout;
                }
            } else if (cnt == pv->tim) {
                vout = pv->vol;
            } else {
                vout = 0;
            }
            for (int i = 0; i < NSPFLT; i++) {
                vout += ((pv->fa[i] * dly[idl][i]) >> 8) +
                        ((pv->fb[i] * dly[1 - idl][i]) >> 9);
                dly[1 - idl][i] = vout;
            }
            idl = 1 - idl;
            if (vout > 2047)
                vout = 2047;
            else if (vout < -2047)
                vout = -2047;
            buf[n++] = (int16_t)(vout * 16);
            if (n == SP_BLOCK) {
                if (sink(ctx, buf, n, rate))
                    return 1;
                n = 0;
            }
            if (--cnt == 0) {
                if (--cyc == 0) {
                    if (--stp == 0)
                        break;
                    pv++;
                    cyc = pv->ncy;
                }
                cnt = pv->tim ? pv->tim : 64;
            }
        }
    }
    st->rnd = rnd;
    st->idl = idl;
    if (n && sink(ctx, buf, n, rate))
        return 1;
    return 0;
}
