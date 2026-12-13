/* SPDX-License-Identifier: GPL-3.0-or-later */
/* eSpeak NG engine (id 0): libespeak-ng in synchronous mode. */
#define _POSIX_C_SOURCE 200809L
#include "engine.h"

#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#ifdef JOSHUA_TEST
#include <pthread.h>
#endif

#include <espeak-ng/speak_lib.h>

#define DEFAULT_VOICE "en"
/* espeak_ng_SetVoiceByName (eSpeak NG 1.52.0 voices.c) copies the name into 60 bytes: an
   identifier, '+' and a variant of up to JP_VOICE_MAX - 2 bytes must fit. */
#define SET_VOICE_MAX 59
#define ID_MAX (SET_VOICE_MAX - 1 - (JP_VOICE_MAX - 2))

typedef char voice_key[JP_VOICE_MAX + 1];

/* A voice name or language code accepted by VOICE, with the identifier of the
   voice it selects and that voice's priority for it (-1 for a name). */
typedef struct {
    voice_key key;
    char id[ID_MAX + 1];
    int prio;
} voice_entry;

/* Voice names and language codes accepted by VOICE; fixed after init. */
static voice_entry *keys;
static size_t nkeys;
/* Variant file names in voices/!v, accepted after a '+'; fixed after init. */
static voice_key *variants;
static size_t nvariants;
static int rate_hz;
static char current_voice[SET_VOICE_MAX + 1];

/* Per-job state, passed to the callback as espeak_Synth user_data. */
typedef struct {
    pcm_sink sink;
    void *ctx;
    int aborted;
#ifdef JOSHUA_TEST
    int logged;
#endif
} job_ctx;

static const voice_entry *find_key(const char *name)
{
    for (size_t i = 0; i < nkeys; i++)
        if (!strcasecmp(keys[i].key, name))
            return &keys[i];
    return NULL;
}

/* Adds s for the voice id, or moves an existing s to id when prio is better.
   espeak_SetVoiceByName matches names and file names, not language codes, so
   each key is selected by the identifier of its voice. */
static void add_key(const char *s, const char *id, int prio)
{
    size_t n = strlen(s), m = id ? strlen(id) : 0;
    if (n == 0 || n > JP_VOICE_MAX || m == 0 || m > ID_MAX)
        return; /* VOICE cannot carry it, or eSpeak cannot take it with a variant */
    voice_entry *e = (voice_entry *)find_key(s);
    if (e && e->prio <= prio)
        return;
    if (!e) {
        e = &keys[nkeys++];
        memcpy(e->key, s, n + 1);
    }
    memcpy(e->id, id, m + 1);
    e->prio = prio;
}

static int synth_cb(short *wav, int numsamples, espeak_EVENT *events)
{
    job_ctx *j = events ? events->user_data : NULL;
    if (!j)
        return 1; /* no job to deliver to: stop synthesis */
#ifdef JOSHUA_TEST
    if (!j->logged) {
        fprintf(stderr, "JOSHUA_TEST espeak callback thread %lu\n",
                (unsigned long)pthread_self());
        j->logged = 1;
    }
#endif
    for (const espeak_EVENT *e = events; e->type != espeakEVENT_LIST_TERMINATED; e++)
        if (e->type == espeakEVENT_WORD && e->sample >= 0 && e->text_position > 0)
            engine_word(j->ctx, (uint64_t)e->sample, (unsigned)e->text_position,
                        e->length > 0 ? (unsigned)e->length : 0);
    if (!wav || numsamples <= 0)
        return 0; /* end of data or an empty block */
    if (j->sink(j->ctx, wav, (size_t)numsamples, rate_hz)) {
        j->aborted = 1;
        return 1;
    }
    return 0;
}

/* LIST: language codes and variant names, each sorted; fixed after init. */
static const char **lang_names, **variant_names;
static size_t nlangs;

static int by_name(const void *a, const void *b)
{
    return strcmp(*(const char *const *)a, *(const char *const *)b);
}

/* Sorted pointers to n names spaced size bytes apart; NULL when n is 0 or out of memory. */
static const char **sorted_names(const char *first, size_t n, size_t size)
{
    const char **v = n ? malloc(n * sizeof *v) : NULL;
    if (!v)
        return NULL;
    for (size_t i = 0; i < n; i++)
        v[i] = first + i * size;
    qsort(v, n, sizeof *v, by_name);
    return v;
}

/* Language codes of the voices, each once, matched without regard to case. */
static void init_langs(const espeak_VOICE **v, size_t cap)
{
    voice_key *codes = calloc(cap ? cap : 1, sizeof *codes);
    size_t n = 0;
    if (!codes)
        return;
    for (size_t i = 0; v && v[i]; i++)
        for (const char *l = v[i]->languages; l && *l; l += strlen(l + 1) + 2) {
            size_t k = 0, len = strlen(l + 1);
            if (len == 0 || len > JP_VOICE_MAX)
                continue;
            while (k < n && strcasecmp(codes[k], l + 1))
                k++;
            if (k == n)
                memcpy(codes[n++], l + 1, len + 1);
        }
    lang_names = sorted_names(codes[0], n, sizeof *codes);
    nlangs = lang_names ? n : 0;
}

static size_t espeak_list(uint8_t kind, uint16_t index, uint8_t *buf, size_t cap,
                          uint8_t *more)
{
    *more = 0;
    if (kind == JP_LIST_VOICES)
        return engine_list_page(lang_names, nlangs, index, buf, cap, more);
    if (kind == JP_LIST_VARIANTS && variant_names)
        return engine_list_page(variant_names, nvariants, index, buf, cap, more);
    return 0;
}

static int init_voices(void)
{
    const espeak_VOICE **v = espeak_ListVoices(NULL);
    size_t cap = 0;
    for (size_t i = 0; v && v[i]; i++) {
        cap++;
        /* languages: repeated (priority byte, NUL-terminated code), ends with 0 */
        for (const char *l = v[i]->languages; l && *l; l += strlen(l + 1) + 2)
            cap++;
    }
    keys = calloc(cap ? cap : 1, sizeof *keys);
    if (!keys)
        return -1;
    for (size_t i = 0; v && v[i]; i++) {
        if (v[i]->name)
            add_key(v[i]->name, v[i]->identifier, -1);
        for (const char *l = v[i]->languages; l && *l; l += strlen(l + 1) + 2)
            add_key(l + 1, v[i]->identifier, (unsigned char)l[0]);
    }
    init_langs(v, cap);
    return find_key(DEFAULT_VOICE) ? 0 : -1;
}

/* Lists <data>/voices/!v. A folder that cannot be read leaves no variants. */
static void init_variants(const char *data)
{
    char path[512];
    snprintf(path, sizeof path, "%s/voices/!v", data);
    DIR *dir = opendir(path);
    if (!dir)
        return;
    size_t cap = 0;
    for (struct dirent *e; (e = readdir(dir));) {
        size_t n = strlen(e->d_name);
        /* Name, '+' and a base of one byte must fit VOICE. eSpeak reads a
           leading digit after '+' as a variant number, not a file name. */
        if (n == 0 || n > JP_VOICE_MAX - 2 || e->d_name[0] == '.' ||
            (e->d_name[0] >= '0' && e->d_name[0] <= '9') ||
            strchr(e->d_name, '/') || strchr(e->d_name, '+'))
            continue;
        if (nvariants == cap) {
            size_t ncap = cap ? cap * 2 : 128;
            voice_key *p = realloc(variants, ncap * sizeof *variants);
            if (!p)
                break;
            variants = p;
            cap = ncap;
        }
        memcpy(variants[nvariants++], e->d_name, n + 1);
    }
    closedir(dir);
    if (nvariants)
        variant_names = sorted_names(variants[0], nvariants, sizeof *variants);
}

static int find_variant(const char *name)
{
    for (size_t i = 0; i < nvariants; i++)
        if (!strcmp(variants[i], name))
            return 1;
    return 0;
}

/* Splits name at its first '+'. 0 with *base the matched entry and *variant
   NULL or the text after the '+'; -1 when either part is not known. */
static int split_voice(const char *name, const voice_entry **base, const char **variant)
{
    char b[JP_VOICE_MAX + 1];
    const char *plus = strchr(name, '+');
    size_t n = plus ? (size_t)(plus - name) : strlen(name);
    if (n > JP_VOICE_MAX)
        return -1;
    memcpy(b, name, n);
    b[n] = '\0';
    *base = find_key(b);
    *variant = plus ? plus + 1 : NULL;
    if (!*base)
        return -1;
    if (plus && !find_variant(plus + 1))
        return -1;
    return 0;
}

static int espeak_init(void)
{
    /* Missing data yields an empty voice list; DONT_EXIT keeps the daemon up. */
    const char *path = engines_config()->espeak_data;
    rate_hz = espeak_Initialize(AUDIO_OUTPUT_SYNCHRONOUS, 0, path,
                                espeakINITIALIZE_DONT_EXIT);
    if (rate_hz <= 0 || init_voices()) {
        fprintf(stderr, "joshuad: espeak-ng: no usable data at %s\n", path);
        if (rate_hz > 0)
            espeak_Terminate();
        free(keys);
        keys = NULL;
        nkeys = 0;
        return -1;
    }
    /* espeak-ng falls back to ESPEAK_DATA_PATH, HOME or its built-in path. */
    const char *used = NULL;
    espeak_Info(&used);
    fprintf(stderr, "joshuad: espeak-ng data at %s\n", used ? used : "(unknown)");
    if (!used || strcmp(used, path))
        fprintf(stderr, "joshuad: warning: espeak-ng data is not the configured %s\n", path);
    init_variants(used ? used : path);
    espeak_SetSynthCallback(synth_cb);
    /* Above 100 eSpeak cuts its gain abruptly at each sample that would
       overflow, heard as clicks; the level beside the AY comes from gain_q8. */
    espeak_SetParameter(espeakVOLUME, 100, 0);
    return 0;
}

static int espeak_check_param(uint8_t id, uint8_t value)
{
    (void)value;
    return id == JP_PARAM_RESET || id == JP_PARAM_PITCH || id == JP_PARAM_SPEED ||
           id == JP_PARAM_VOLUME ? 0 : -1;
}

static int espeak_check_voice(const char *name)
{
    const voice_entry *base;
    const char *variant;
    return split_voice(name, &base, &variant);
}

static int espeak_speak_text(const speech_settings *s, const char *utf8,
                             size_t len, pcm_sink sink, void *ctx)
{
    static char text[JP_MAX_REQ_PAYLOAD + 1];
    job_ctx j = { .sink = sink, .ctx = ctx };

#ifdef JOSHUA_TEST
    fprintf(stderr, "JOSHUA_TEST espeak speak_text thread %lu\n",
            (unsigned long)pthread_self());
#endif
    const voice_entry *base;
    const char *variant;
    char voice[SET_VOICE_MAX + 1];
    if (split_voice(s->voice[0] ? s->voice : DEFAULT_VOICE, &base, &variant))
        return -1;
    /* ID_MAX leaves room for '+' and the longest variant. */
    snprintf(voice, sizeof voice, "%s%s%s", base->id, variant ? "+" : "", variant ? variant : "");
    if (strcmp(voice, current_voice)) {
        if (espeak_SetVoiceByName(voice) != EE_OK) {
            current_voice[0] = '\0';
            return -1;
        }
        strcpy(current_voice, voice);
    }
    /* Pitch 0..255 -> 0..99 (128 -> 50); speed 0..255 -> 80..269 wpm (128 -> 175). */
    espeak_SetParameter(espeakPITCH, s->param[JP_PARAM_PITCH] * 100 / 256, 0);
    espeak_SetParameter(espeakRATE, 80 + s->param[JP_PARAM_SPEED] * 190 / 256, 0);

    if (len > JP_MAX_REQ_PAYLOAD)
        len = JP_MAX_REQ_PAYLOAD;
    memcpy(text, utf8, len);
    text[len] = '\0';
    espeak_ERROR rc = espeak_Synth(text, len + 1, 0, POS_CHARACTER, 0,
                                   espeakCHARS_UTF8, NULL, &j);
    if (j.aborted)
        return 1;
    return rc == EE_OK ? 0 : -1;
}

const speech_engine engine_espeak = {
    .id = JP_ENG_ESPEAK,
    .name = "espeak-ng",
    .defaults = { [JP_PARAM_PITCH] = 128, [JP_PARAM_SPEED] = 128,
                  [JP_PARAM_VOLUME] = 255 },
    .gain_q8 = 512,
    .init = espeak_init,
    .check_param = espeak_check_param,
    .check_voice = espeak_check_voice,
    .speak_text = espeak_speak_text,
    .speak_phonemes = NULL,
    .list = espeak_list,
};
