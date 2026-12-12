/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef JOSHUA_ENGINE_H
#define JOSHUA_ENGINE_H

#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "config.h"
#include "joshua_proto.h"

#define ENGINE_SLOTS 8
#ifdef JOSHUA_TEST
#define ENGINE_ID_TEST 7
#endif

/* Return non-zero to abort synthesis. */
typedef int (*pcm_sink)(void *ctx, const int16_t *mono, size_t n, int rate_hz);

/* Optional, from speak_text before the samples that hold the word's start
   go to the sink: a word of the text, character text_pos (from 1) for len
   characters, starts at the job's input sample `sample` (from 0, at the
   sink's rate). ctx is the sink's ctx. */
void engine_word(void *ctx, uint64_t sample, unsigned text_pos, unsigned len);

/* One engine's settings, as held per session and copied into each job. */
typedef struct {
    uint8_t param[JP_PARAM_COUNT]; /* indexed by param id */
    char    voice[JP_VOICE_MAX + 1]; /* empty = engine default */
} speech_settings;

typedef struct {
    uint8_t     id;
    const char *name;
    uint8_t     defaults[JP_PARAM_COUNT]; /* new-session values and PARAM Reset target */
    int  (*init)(void);                                   /* 0 ok */
    /* Pure checks. No engine state is read for writing or changed. They may
       read roms_features(), so they run on the server thread. */
    int  (*check_param)(uint8_t id, uint8_t value);       /* 0 ok, -1 invalid */
    int  (*check_voice)(const char *name);                /* 0 ok, -1 INVALID, or a positive JP_ST_ code */
    int  (*check_phonemes)(const uint8_t *data, size_t len); /* 0 ok, -1 invalid, NULL = no check */
    /* Optional. Returns JP_ST_OK or a status. The server calls it with
       data == NULL before its own payload checks, then with the payload.
       When present, text_status and check_phonemes are not used. */
    uint8_t (*check_request)(const speech_settings *s, int is_phoneme,
                             const uint8_t *data, size_t len);
    uint8_t text_status;   /* SPEAK status when speak_text is NULL; 0 = JP_ST_INVALID */
    uint8_t clock_params;  /* non-zero: pitch and speed are one value */
    int     gain_q8;       /* output gain in 1/256 steps, soft limited above unity; 0 or 256 unity */
    /* Optional, synthesis thread: gain_q8 for a job from its own settings;
       when set, gain_q8 is not used. */
    int  (*job_gain_q8)(const speech_settings *s);
    /* Synthesis thread only. Applies *s, then synthesises. */
    int  (*speak_text)(const speech_settings *s, const char *utf8, size_t len,
                       pcm_sink sink, void *ctx);
    int  (*speak_phonemes)(const speech_settings *s, const uint8_t *data,
                           size_t len, pcm_sink sink, void *ctx);
    /* Optional, server thread: names of a JP_LIST_ kind from index on, each
       ended by 0, as many whole names as fit in cap. Returns the bytes
       written; *more is 1 when names remain after them. */
    size_t (*list)(uint8_t kind, uint16_t index, uint8_t *buf, size_t cap,
                   uint8_t *more);
    /* Optional, server thread: as list, for the session's settings of this
       engine. When present the server calls it for LIST instead of list. */
    size_t (*list_session)(const speech_settings *s, uint8_t kind, uint16_t index,
                           uint8_t *buf, size_t cap, uint8_t *more);
    /* Optional; engines without them answer PIECE INVALID. Synthesis thread.
       The engine holds at most one stream, keyed by stream_id. flags:
       JP_PIECE_FIRST and JP_PIECE_LAST bits; data is the piece's engine data
       without the flags byte, 1 to JP_PIECE_MAX bytes (0 for a last piece
       that is not first). A first piece starts the held stream, dropping any
       other; a continuing piece whose id is not the held one plays nothing
       and returns 0; a last piece ends the held stream. 0 ok, non-zero
       failed: the synthesis thread then calls end_stream. */
    int  (*speak_piece)(const speech_settings *s, uint32_t stream_id, uint8_t flags,
                        const uint8_t *data, size_t len, pcm_sink sink, void *ctx);
    /* Drops the held stream; synth calls it before any other job on the
       engine and after STOP. */
    void (*end_stream)(void);
} speech_engine;

/* check_request's is_phoneme for PIECE data (flags byte removed): non-zero,
   so an engine that reads it as a flag checks the data as PHONEME data. */
#define ENGINE_REQ_FIRST_PIECE 2 /* a first piece */
#define ENGINE_REQ_MORE_PIECE  3 /* a continuing piece */

/* Pages a list of n names for an engine's list: as its list arguments. */
static inline size_t engine_list_page(const char *const *names, size_t n, uint16_t index,
                                      uint8_t *buf, size_t cap, uint8_t *more)
{
    size_t used = 0, i = index;
    for (; i < n; i++) {
        size_t len = strlen(names[i]) + 1;
        if (used + len > cap)
            break;
        memcpy(buf + used, names[i], len);
        used += len;
    }
    *more = i < n;
    return used;
}

/* Keeps a copy of the config for engine init; call before engines_init.
   Not updated on reload. */
void engines_configure(const config *c);
/* The copy taken by engines_configure. */
const config *engines_config(void);
/* Runs each registered engine's init; returns the number present. */
int engines_init(void);
/* NULL unless the id is registered and its init succeeded. */
const speech_engine *engine_get(uint8_t id);
/* Bit n set when engine n is present. */
uint8_t engines_bitmap(void);
/* Non-zero for an id this build knows, present or not. */
static inline int engine_id_valid(uint8_t id)
{
#ifdef JOSHUA_TEST
    if (id == ENGINE_ID_TEST)
        return 1;
#endif
    return id <= JP_ENG_TMS5220;
}

/* Non-zero for an id with an engine assigned: valid, less the unassigned id 2. */
static inline int engine_id_assigned(uint8_t id)
{
    return engine_id_valid(id) && id != 2;
}

#endif
