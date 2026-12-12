/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "engine.h"

#include <stdio.h>

extern const speech_engine engine_espeak;
extern const speech_engine engine_pico;
extern const speech_engine engine_sp0256;
extern const speech_engine engine_tms5220;
#ifdef JOSHUA_TEST
extern const speech_engine engine_test;
#endif

static const speech_engine *const registry[ENGINE_SLOTS] = {
    [JP_ENG_ESPEAK] = &engine_espeak,
    [JP_ENG_PICO] = &engine_pico,
    [JP_ENG_SP0256] = &engine_sp0256,
    [JP_ENG_TMS5220] = &engine_tms5220,
#ifdef JOSHUA_TEST
    [ENGINE_ID_TEST] = &engine_test,
#endif
};

static uint8_t present;
static config cfg;

void engines_configure(const config *c)
{
    cfg = *c;
}

const config *engines_config(void)
{
    return &cfg;
}

int engines_init(void)
{
    int n = 0;
    present = 0;
    for (unsigned i = 0; i < ENGINE_SLOTS; i++) {
        const speech_engine *e = registry[i];
        if (!e)
            continue;
        if (e->init && e->init() != 0) {
            fprintf(stderr, "joshuad: engine %u (%s) failed to start\n", i, e->name);
            continue;
        }
        present |= (uint8_t)(1u << i);
        n++;
    }
    return n;
}

const speech_engine *engine_get(uint8_t id)
{
    if (id >= ENGINE_SLOTS || !(present & (1u << id)))
        return NULL;
    return registry[id];
}

uint8_t engines_bitmap(void)
{
    return present;
}
