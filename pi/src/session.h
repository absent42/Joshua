/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef JOSHUA_SESSION_H
#define JOSHUA_SESSION_H

#include <stdint.h>

#include "config.h"
#include "engine.h"

/* One socket connection's settings. */
typedef struct {
    uint8_t engine;
    speech_settings per_engine[ENGINE_SLOTS];
} session;

/* Selects the configured default engine; each present engine starts from
   its defaults with an empty voice. */
void session_init(session *s, const config *c);
/* PARAM Reset: the selected engine's params back to its defaults; voice kept. */
void session_reset_params(session *s, const speech_engine *e);

#endif
