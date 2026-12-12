/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "session.h"

#include <string.h>

void session_init(session *s, const config *c)
{
    memset(s, 0, sizeof *s);
    s->engine = c->default_engine;
    for (uint8_t id = 0; id < ENGINE_SLOTS; id++) {
        const speech_engine *e = engine_get(id);
        if (e)
            memcpy(s->per_engine[id].param, e->defaults, sizeof e->defaults);
    }
}

void session_reset_params(session *s, const speech_engine *e)
{
    memcpy(s->per_engine[s->engine].param, e->defaults, sizeof e->defaults);
}
