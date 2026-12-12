/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Test engine (id 7, JOSHUA_TEST builds only): fixed tone, no real speech. */
#include "engine.h"

#include <stdio.h>
#include <string.h>

#ifdef JOSHUA_TEST

#define TEST_RATE 8000
#define TEST_CHUNK 800 /* samples per payload byte */
#define TEST_LEVEL 1000

static int test_speak_text(const speech_settings *s, const char *utf8,
                           size_t len, pcm_sink sink, void *ctx)
{
    int16_t buf[TEST_CHUNK];
    (void)s;
    (void)utf8;
    for (size_t i = 0; i < TEST_CHUNK; i++)
        buf[i] = TEST_LEVEL;
    for (size_t b = 0; b < len; b++)
        if (sink(ctx, buf, TEST_CHUNK, TEST_RATE))
            return 1;
    return 0;
}

static uint32_t held_stream; /* 0: none */

/* TEST_CHUNK samples per data byte when the piece starts or continues the
   held stream; nothing otherwise. */
static int test_speak_piece(const speech_settings *s, uint32_t stream_id, uint8_t flags,
                            const uint8_t *data, size_t len, pcm_sink sink, void *ctx)
{
    if (flags & JP_PIECE_FIRST)
        held_stream = stream_id;
    else if (!held_stream || stream_id != held_stream)
        return 0;
    int rc = test_speak_text(s, (const char *)data, len, sink, ctx);
    if (flags & JP_PIECE_LAST)
        held_stream = 0;
    return rc;
}

static void test_end_stream(void)
{
    held_stream = 0;
}

static int test_check_param(uint8_t id, uint8_t value)
{
    (void)value;
    return id == JP_PARAM_RESET || id == JP_PARAM_PITCH || id == JP_PARAM_SPEED ||
           id == JP_PARAM_VOLUME ? 0 : -1;
}

static int test_check_voice(const char *name)
{
    return (name[0] == 'a' || name[0] == 'b') && name[1] == '\0' ? 0 : -1;
}

#define TEST_NAMES 101

/* voice00 to voice99, then a name of the greatest length. */
static size_t test_list(uint8_t kind, uint16_t index, uint8_t *buf, size_t cap,
                        uint8_t *more)
{
    static char store[TEST_NAMES][JP_VOICE_MAX + 1];
    static const char *names[TEST_NAMES];
    if (!names[0]) {
        for (int i = 0; i < TEST_NAMES - 1; i++) {
            snprintf(store[i], sizeof store[i], "voice%02d", i);
            names[i] = store[i];
        }
        memset(store[TEST_NAMES - 1], 'x', JP_VOICE_MAX);
        names[TEST_NAMES - 1] = store[TEST_NAMES - 1];
    }
    if (kind != JP_LIST_VOICES) {
        *more = 0;
        return 0;
    }
    return engine_list_page(names, TEST_NAMES, index, buf, cap, more);
}

const speech_engine engine_test = {
    .id = ENGINE_ID_TEST,
    .name = "test",
    .defaults = { [JP_PARAM_PITCH] = 128, [JP_PARAM_SPEED] = 128,
                  [JP_PARAM_VOLUME] = 255 },
    .init = NULL,
    .check_param = test_check_param,
    .check_voice = test_check_voice,
    .speak_text = test_speak_text,
    .speak_phonemes = NULL,
    .list = test_list,
    .speak_piece = test_speak_piece,
    .end_stream = test_end_stream,
};

#endif
