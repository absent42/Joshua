/* SPDX-License-Identifier: GPL-3.0-or-later */
#define _POSIX_C_SOURCE 200809L
#include "synth.h"

#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>

#include "audio.h"
#include "engine.h"
#include "queue.h"
#include "resample.h"
#include "times.h"

#define OUT_FRAMES 2048   /* stereo frames per ring write */
#define MIN_RATE   1000   /* engine rates outside this range abort the job */
#define MAX_RATE   192000

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
/* Set by STOP and cleared after each job's mark, both under lock, so a
   STOP is never carried into the next job. */
static atomic_int abort_job;
/* Set by STOP: every engine's held stream is dropped before the next job. */
static atomic_int drop_streams;

#define GAIN_UNITY 256
#define LIMIT_KNEE 24576  /* soft limit starts here */
#define LIMIT_SPAN 8191   /* the limit approaches LIMIT_KNEE + LIMIT_SPAN */

#define WORD_SLOTS 32     /* words given by the engine and not yet in the ring */

typedef struct {
    resampler rs;
    int volume;
    int gain_q8;
    int first;      /* no frames in the ring yet for this job */
    uint8_t ticket;
    uint64_t in_samples; /* engine samples passed to the ring so far */
    struct {
        uint64_t sample;
        uint16_t pos;
        uint8_t len;
    } words[WORD_SLOTS];  /* in the order given */
    unsigned n_words;
} sink_ctx;

void engine_word(void *ctx, uint64_t sample, unsigned text_pos, unsigned len)
{
    sink_ctx *c = ctx;
    if (!c || c->n_words == WORD_SLOTS)
        return;
    c->words[c->n_words].sample = sample;
    c->words[c->n_words].pos = (uint16_t)(text_pos > 0xFFFF ? 0xFFFF : text_pos);
    c->words[c->n_words].len = (uint8_t)(len > 0xFF ? 0xFF : len);
    c->n_words++;
}

/* After a block of k engine samples went to the ring as f frames: hands
   the audio thread each word that starts in or before the block. */
static void place_words(sink_ctx *c, size_t k, size_t f)
{
    unsigned kept = 0;
    for (unsigned i = 0; i < c->n_words; i++) {
        uint64_t s = c->words[i].sample;
        if (s >= c->in_samples + k) {
            c->words[kept++] = c->words[i];
            continue;
        }
        size_t at = s > c->in_samples ? (size_t)((s - c->in_samples) * f / k) : 0;
        audio_ring_word(c->ticket, f - at, c->words[i].pos, c->words[i].len, &abort_job);
    }
    c->n_words = kept;
}

/* Volume, then the engine's gain with a soft limit above unity. 32-bit
   arithmetic holds for gain_q8 up to 2048. */
static int16_t level(const sink_ctx *c, int16_t s)
{
    int32_t v = (int32_t)s * c->volume / 255;
    if (c->gain_q8 == GAIN_UNITY)
        return (int16_t)v;
    v = v * c->gain_q8 / GAIN_UNITY;
    if (c->gain_q8 > GAIN_UNITY) {
        int32_t a = v < 0 ? -v : v;
        if (a > LIMIT_KNEE)
            a = LIMIT_KNEE + (LIMIT_SPAN * (a - LIMIT_KNEE)) / ((a - LIMIT_KNEE) + LIMIT_SPAN);
        v = v < 0 ? -a : a;
    }
    return (int16_t)v;
}

static int sink(void *ctx, const int16_t *mono, size_t n, int rate_hz)
{
    static int16_t scaled[OUT_FRAMES];
    static int16_t out[OUT_FRAMES * AUDIO_CHANNELS];
    sink_ctx *c = ctx;
    if (rate_hz < MIN_RATE || rate_hz > MAX_RATE) {
        fprintf(stderr, "joshuad: engine rate %d Hz out of range\n", rate_hz);
        return 1;
    }
    /* Input per block, so that its output fits out. */
    size_t blk = (size_t)(OUT_FRAMES - 2) * (size_t)rate_hz / AUDIO_RATE;
    if (blk > OUT_FRAMES)
        blk = OUT_FRAMES;
    while (n) {
        if (abort_job)
            return 1;
        size_t k = n < blk ? n : blk;
        for (size_t i = 0; i < k; i++)
            scaled[i] = level(c, mono[i]);
        size_t f = resample_mono_to_stereo(&c->rs, scaled, k, rate_hz, out, OUT_FRAMES);
        size_t put = audio_ring_write(out, f, &abort_job, c->first, c->ticket);
        if (put)
            c->first = 0;
        if (put < f)
            return 1;
        if (f)
            place_words(c, k, f);
        c->in_samples += k;
        mono += k;
        n -= k;
    }
    return abort_job;
}

/* Drops every engine's held stream. */
static void end_streams(uint32_t *held)
{
    for (uint8_t id = 0; id < ENGINE_SLOTS; id++) {
        const speech_engine *e = engine_get(id);
        if (e && e->end_stream)
            e->end_stream();
        held[id] = 0;
    }
}

static void *synth_main(void *arg)
{
    static job j;
    /* Per engine: the stream it holds, 0 for none. */
    static uint32_t held[ENGINE_SLOTS];
    /* The stream whose piece was synthesised last, not its last piece; 0
       for none. Only its next piece carries the resampler on. */
    uint32_t carry = 0;
    sink_ctx ctx;
    (void)arg;
    while (queue_pop(&j) == 0) {
        const speech_engine *e = engine_get(j.engine);
        uint8_t flags = j.piece & (JP_PIECE_FIRST | JP_PIECE_LAST);
        int more = j.piece && !(flags & JP_PIECE_FIRST);
        if (atomic_exchange(&drop_streams, 0)) {
            end_streams(held);
            carry = 0;
        }
        /* STOP came while its reply was held: no sound, counted done in its turn. */
        if (j.stopped) {
            audio_ring_mark_job_end(j.ticket, 0, &abort_job);
            pthread_mutex_lock(&lock);
            abort_job = 0;
            pthread_mutex_unlock(&lock);
            continue;
        }
        /* A continuing piece of a stream its engine no longer holds plays
           nothing, so leaves the resampler as it is. */
        int stray = more && held[j.engine] != j.stream_id;
        if (!stray && (!more || carry != j.stream_id))
            resample_reset(&ctx.rs);
        if (!j.piece) {
            if (e && e->end_stream)
                e->end_stream();
            held[j.engine] = 0;
        }
        ctx.volume = j.s.param[JP_PARAM_VOLUME];
        ctx.gain_q8 = !e ? 0 : e->job_gain_q8 ? e->job_gain_q8(&j.s) : e->gain_q8;
        if (!ctx.gain_q8)
            ctx.gain_q8 = GAIN_UNITY;
        ctx.first = 1;
        ctx.ticket = j.ticket;
        ctx.in_samples = 0;
        ctx.n_words = 0;
        int rc = 0;
        if (!abort_job && e) {
            times_log("synth", j.ticket);
            if (j.piece) {
                /* The server queues pieces only for engines with speak_piece. */
                if (stray)
                    fprintf(stderr, "joshuad: stream %lu ended, piece not played\n",
                            (unsigned long)j.stream_id);
                rc = e->speak_piece(&j.s, j.stream_id, flags, j.data, j.len, sink, &ctx);
                if (!stray) {
                    if (rc && e->end_stream)
                        e->end_stream();
                    held[j.engine] = (flags & JP_PIECE_LAST) || rc || abort_job ? 0 : j.stream_id;
                }
            } else if (j.is_phoneme && e->speak_phonemes) {
                rc = e->speak_phonemes(&j.s, j.data, j.len, sink, &ctx);
            } else if (!j.is_phoneme && e->speak_text) {
                rc = e->speak_text(&j.s, (const char *)j.data, j.len, sink, &ctx);
            }
        }
        if (rc && !abort_job)
            fprintf(stderr, "joshuad: engine %u failed (%d)\n", j.engine, rc);
        if (!stray)
            carry = j.piece && !(flags & JP_PIECE_LAST) && !rc && !abort_job ? j.stream_id : 0;
        /* A stopped job's frames are flushed, not played: no end line. */
        audio_ring_mark_job_end(j.ticket, !ctx.first, &abort_job);

        pthread_mutex_lock(&lock);
        abort_job = 0;
        pthread_mutex_unlock(&lock);
    }
    return NULL;
}

int synth_start(void)
{
    pthread_t t;
    sigset_t all, old;
    /* Signals go to the socket thread. */
    sigfillset(&all);
    pthread_sigmask(SIG_SETMASK, &all, &old);
    int rc = pthread_create(&t, NULL, synth_main, NULL);
    pthread_sigmask(SIG_SETMASK, &old, NULL);
    if (rc)
        return -1;
    pthread_detach(t);
    return 0;
}

void synth_abort_current(void)
{
    queue_flush();
    /* After the flush nothing waits, so an unmarked job is the one taken
       by this thread; the flag is cleared only after its mark. */
    pthread_mutex_lock(&lock);
    if (audio_unmarked_jobs() > 0)
        abort_job = 1;
    pthread_mutex_unlock(&lock);
    drop_streams = 1;
}
