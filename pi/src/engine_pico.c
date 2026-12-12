/* SPDX-License-Identifier: GPL-3.0-or-later */
/* SVOX Pico engine (id 1). Languages are the file pairs <L>_ta.bin and
   <L>_<speaker>_sg.bin in pico_data, read on each check; one is loaded at a
   time, on the synthesis thread. Pitch and speed go in as Pico markup. */
#define _POSIX_C_SOURCE 200809L
#include "engine.h"

#include "pico_names.h"
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include <picoapi.h>

#define RATE_HZ 16000
#define DEFAULT_LANG "en-GB"
#define VOICE_DEF "joshua"
#define MAX_LANGS 32
#define CHUNK 800 /* sample buffer; flushed once less than FETCH is free: 768 (48 ms) */
/* Samples asked of each pico_getData, always this many: a reply over 255 bytes
   is an error (picoctrl.c), and so is a buffer smaller than the block it holds. */
#define FETCH 64

/* Pointers are larger on a 64-bit host, and so are the library's tables. */
#define AREA_SIZE (sizeof(void *) > 4 ? 5000u * 1024u : 2500u * 1024u)

typedef struct {
    char lang[PICO_LANG_MAX + 1];
    char sg[PICO_LANG_MAX + PICO_SPEAKER_MAX + 9]; /* <L>_<speaker>_sg.bin */
} held_lang;

static unsigned char *area;
static pico_System sys;
static pico_Resource res_ta, res_sg;
static pico_Engine eng;
static int have_def;
static held_lang loaded; /* lang empty: nothing loaded */

static int ends_with(const char *s, size_t n, const char *tail)
{
    size_t t = strlen(tail);
    return n > t && !strcmp(s + n - t, tail);
}

static int by_lang(const void *a, const void *b)
{
    return strcmp(((const held_lang *)a)->lang, ((const held_lang *)b)->lang);
}

/* The languages held, sorted, each with the first of its sg files in name order. */
static size_t scan(held_lang *out, size_t cap)
{
    char ta[MAX_LANGS][PICO_LANG_MAX + 1];
    size_t nta = 0, n = 0;
    DIR *dir = opendir(engines_config()->pico_data);
    if (!dir)
        return 0;
    for (struct dirent *e; (e = readdir(dir));) {
        const char *f = e->d_name;
        size_t len = strlen(f);
        if (ends_with(f, len, "_ta.bin") && pico_lang_ok(f, len - 7) && nta < MAX_LANGS) {
            memcpy(ta[nta], f, len - 7);
            ta[nta++][len - 7] = '\0';
        }
    }
    for (size_t i = 0; i < nta && n < cap; i++) {
        size_t ll = strlen(ta[i]);
        int found = 0;
        rewinddir(dir);
        for (struct dirent *e; (e = readdir(dir));) {
            const char *f = e->d_name;
            size_t len = strlen(f);
            if (len >= sizeof out->sg || !ends_with(f, len, "_sg.bin") || len <= ll + 8 ||
                strncmp(f, ta[i], ll) || f[ll] != '_' || !pico_speaker_ok(f + ll + 1, len - ll - 8))
                continue;
            if (!found || strcmp(f, out[n].sg) < 0)
                memcpy(out[n].sg, f, len + 1);
            found = 1;
        }
        if (found)
            memcpy(out[n++].lang, ta[i], ll + 1);
    }
    closedir(dir);
    qsort(out, n, sizeof *out, by_lang);
    return n;
}

/* The held language a voice names (empty: the default), or NULL. */
static const held_lang *resolve(const char *voice, const held_lang *h, size_t n)
{
    if (!n)
        return NULL;
    if (!voice[0]) {
        for (size_t i = 0; i < n; i++)
            if (!strcmp(h[i].lang, DEFAULT_LANG))
                return &h[i];
        return &h[0];
    }
    for (size_t i = 0; i < n; i++)
        if (!strcasecmp(h[i].lang, voice))
            return &h[i];
    return NULL;
}

static void unload(void)
{
    if (eng)
        pico_disposeEngine(sys, &eng);
    if (have_def)
        pico_releaseVoiceDefinition(sys, (const pico_Char *)VOICE_DEF);
    if (res_sg)
        pico_unloadResource(sys, &res_sg);
    if (res_ta)
        pico_unloadResource(sys, &res_ta);
    eng = NULL;
    res_ta = res_sg = NULL;
    have_def = 0;
    loaded.lang[0] = '\0';
}

static int try_load(const held_lang *h)
{
    char path[sizeof engines_config()->pico_data + sizeof h->sg + 1];
    pico_Retstring name;
    const char *dir = engines_config()->pico_data;

    snprintf(path, sizeof path, "%s/%s_ta.bin", dir, h->lang);
    if (pico_loadResource(sys, (const pico_Char *)path, &res_ta))
        return -1;
    snprintf(path, sizeof path, "%s/%s", dir, h->sg);
    if (pico_loadResource(sys, (const pico_Char *)path, &res_sg))
        return -1;
    if (pico_createVoiceDefinition(sys, (const pico_Char *)VOICE_DEF))
        return -1;
    have_def = 1;
    if (pico_getResourceName(sys, res_ta, name) ||
        pico_addResourceToVoiceDefinition(sys, (const pico_Char *)VOICE_DEF, (pico_Char *)name) ||
        pico_getResourceName(sys, res_sg, name) ||
        pico_addResourceToVoiceDefinition(sys, (const pico_Char *)VOICE_DEF, (pico_Char *)name))
        return -1;
    if (pico_newEngine(sys, (const pico_Char *)VOICE_DEF, &eng)) {
        eng = NULL;
        return -1;
    }
    loaded = *h;
    return 0;
}

static int start_system(void)
{
    sys = NULL;
    return pico_initialize(area, AREA_SIZE, &sys) ? -1 : 0;
}

/* Loads h unless it is loaded. A failure is tried once more on a fresh
   system, in case the area is fragmented. */
static int load(const held_lang *h)
{
    if (!strcmp(loaded.lang, h->lang) && !strcmp(loaded.sg, h->sg))
        return 0;
    unload();
    if (!try_load(h))
        return 0;
    unload();
#ifdef JOSHUA_TEST
    fprintf(stderr, "JOSHUA_TEST pico restart\n");
#endif
    pico_terminate(&sys);
    if (start_system())
        return -1;
    if (!try_load(h))
        return 0;
    unload();
    return -1;
}

static int pico_init(void)
{
    area = malloc(AREA_SIZE);
    if (!area || start_system()) {
        fprintf(stderr, "joshuad: svox-pico: cannot start\n");
        free(area);
        area = NULL;
        return -1;
    }
    fprintf(stderr, "joshuad: svox-pico data at %s\n", engines_config()->pico_data);
    return 0;
}

static int pico_check_param(uint8_t id, uint8_t value)
{
    (void)value;
    return id == JP_PARAM_RESET || id == JP_PARAM_PITCH || id == JP_PARAM_SPEED ||
           id == JP_PARAM_VOLUME ? 0 : -1;
}

static int pico_check_voice(const char *name)
{
    held_lang h[MAX_LANGS];
    size_t n = scan(h, MAX_LANGS);
    if (resolve(name, h, n) && name[0])
        return 0;
    return pico_lang_ok(name, strlen(name)) ? JP_ST_NOROM : -1;
}

static uint8_t pico_check_request(const speech_settings *s, int is_phoneme,
                                  const uint8_t *data, size_t len)
{
    (void)len;
    if (is_phoneme)
        return JP_ST_INVALID;
    if (data)
        return JP_ST_OK;
    held_lang h[MAX_LANGS];
    size_t n = scan(h, MAX_LANGS);
    return resolve(s->voice, h, n) ? JP_ST_OK : JP_ST_NOROM;
}

static size_t pico_list(uint8_t kind, uint16_t index, uint8_t *buf, size_t cap, uint8_t *more)
{
    held_lang h[MAX_LANGS];
    const char *names[MAX_LANGS];
    *more = 0;
    if (kind != JP_LIST_VOICES)
        return 0;
    size_t n = scan(h, MAX_LANGS);
    for (size_t i = 0; i < n; i++)
        names[i] = h[i].lang;
    return engine_list_page(names, n, index, buf, cap, more);
}

/* 0..255 to lo..hi with 128 at 100. */
static int level(uint8_t v, int lo, int hi)
{
    return v <= 128 ? lo + v * (100 - lo) / 128 : 100 + (v - 128) * (hi - 100) / 127;
}

static int pico_speak_text(const speech_settings *s, const char *utf8, size_t len,
                           pcm_sink sink, void *ctx)
{
    static char text[JP_MAX_REQ_PAYLOAD + 96];
    static int16_t pcm[CHUNK];
    held_lang h[MAX_LANGS];
    const held_lang *lang = resolve(s->voice, h, scan(h, MAX_LANGS));

    if (!lang || load(lang))
        return -1;
    if (len > JP_MAX_REQ_PAYLOAD)
        len = JP_MAX_REQ_PAYLOAD;
    int n = snprintf(text, sizeof text, "<speed level=\"%d\"><pitch level=\"%d\">",
                     level(s->param[JP_PARAM_SPEED], 20, 500),
                     level(s->param[JP_PARAM_PITCH], 50, 200));
    /* Every '<' of the caller's text is a space: the text carries no markup. */
    for (size_t i = 0; i < len; i++)
        text[n++] = utf8[i] == '<' ? ' ' : utf8[i];
    n += snprintf(text + n, sizeof text - (size_t)n, "</pitch></speed>");
#ifdef JOSHUA_TEST
    fprintf(stderr, "JOSHUA_TEST pico text %s\n", text);
#endif

    const char *p = text;
    pico_Int16 left = (pico_Int16)(n + 1), put, got, type;
    size_t have = 0;
    while (left > 0) {
        if (pico_putTextUtf8(eng, (const pico_Char *)p, left, &put)) {
            pico_resetEngine(eng, PICO_RESET_FULL);
            return -1;
        }
        left -= put;
        p += put;
        pico_Status st;
        do {
            st = pico_getData(eng, pcm + have, FETCH * 2, &got, &type);
            if (st != PICO_STEP_BUSY && st != PICO_STEP_IDLE) {
                pico_resetEngine(eng, PICO_RESET_FULL);
                return -1;
            }
            have += (size_t)got / 2;
            if (CHUNK - have < FETCH || (st == PICO_STEP_IDLE && left == 0 && have)) {
                if (sink(ctx, pcm, have, RATE_HZ)) {
                    pico_resetEngine(eng, PICO_RESET_SOFT);
                    return 1;
                }
                have = 0;
            }
        } while (st == PICO_STEP_BUSY);
    }
    return 0;
}

const speech_engine engine_pico = {
    .id = JP_ENG_PICO,
    .name = "svox-pico",
    .defaults = { [JP_PARAM_PITCH] = 128, [JP_PARAM_SPEED] = 128,
                  [JP_PARAM_VOLUME] = 255 },
    .gain_q8 = 512, /* Pico peaks near half scale: 2x brings its vowels to eSpeak's */
    .init = pico_init,
    .check_param = pico_check_param,
    .check_voice = pico_check_voice,
    .check_request = pico_check_request,
    .speak_text = pico_speak_text,
    .speak_phonemes = NULL,
    .list = pico_list,
};
