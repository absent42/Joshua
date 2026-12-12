/* SPDX-License-Identifier: GPL-3.0-or-later */
#define _POSIX_C_SOURCE 200809L
#include "audio.h"

#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "joshua_proto.h"
#include "queue.h"
#include "times.h"

#ifdef JOSHUA_HOST
#define BACKEND audio_file
#else
#define BACKEND audio_alsa
#endif

#define CHUNK_FRAMES  1024 /* frames per backend write */
#define MARK_SLOTS    64   /* marks pending never exceed jobs in flight (JP_QUEUE_SLOTS) */
#define REQ_SLOTS     8
#define IDLE_FEED_MS  20   /* open with the ring empty: backend idle call and queue recheck */
#define WAIT_POLL_MS  20   /* recheck *abort while the ring is full */
#define HOLD_MS       250  /* linger close held off after an open */

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t wake;  /* audio thread: frames, mark, open request or flush */
static pthread_cond_t space; /* writers: ring or mark slot freed */

static config cfg;
static int16_t ring[AUDIO_RING_FRAMES * AUDIO_CHANNELS];
/* Stream positions in frames. Frames before played have been written to
   the device or discarded; frames in [rpos, wpos) are in the ring. */
static uint64_t wpos, rpos, played, flushed_to;
static uint64_t marks[MARK_SLOTS]; /* wpos at each job end, oldest first */
static uint8_t mark_ticket[MARK_SLOTS], mark_wrote[MARK_SLOTS];
static unsigned mark_head, mark_n;
/* log_times: wpos at each job's first frame, oldest first, for its play line. */
static uint64_t starts[MARK_SLOTS];
static uint8_t start_ticket[MARK_SLOTS];
static unsigned start_head, start_n;
/* The last two device writes: when each returned (-1: frames discarded) and
   where the last one began, for the time a job's last frame was handed over. */
static int64_t last_ms = -1, prev_ms = -1;
static uint64_t last_from;
static int reqs[REQ_SLOTS];
static unsigned n_reqs;
static int flush_pending;
static int dev_open;
static int64_t held_until;
static int64_t idle_since = -1; /* ms when ring and queue were seen empty; -1 not idle */

#define EVENT_SLOTS   512
#define EVENT_RESERVE (2 * MARK_SLOTS) /* slots kept for job starts and ends */

enum { EV_START, EV_WORD, EV_END };
/* Stream events, oldest first, positions in order: a job's first frame,
   a word's first frame, the end of a job. */
static struct {
    uint64_t pos;
    uint16_t text_pos;
    uint8_t kind, ticket, len;
} events[EVENT_SLOTS];
static unsigned ev_head, ev_n;
/* Frames heard: the greater of heard and heard_base at heard_at ms plus the
   time since (heard_at -1: heard only), the latter capped at played. STOP
   sets heard to the flush point, ahead of played until the flush is done. */
static uint64_t heard, heard_base;
static int64_t heard_at = -1;
/* The job being heard, for MARK. */
static int cur_on;
static uint8_t cur_ticket, cur_len;
static uint16_t cur_pos;

static int64_t now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static void wait_ms(pthread_cond_t *cv, int64_t ms)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    t.tv_sec += ms / 1000;
    t.tv_nsec += (ms % 1000) * 1000000L;
    if (t.tv_nsec >= 1000000000L) {
        t.tv_sec++;
        t.tv_nsec -= 1000000000L;
    }
    pthread_cond_timedwait(cv, &lock, &t);
}

static void answer(int fd, uint8_t st)
{
    while (write(fd, &st, 1) < 0 && errno == EINTR)
        ;
    close(fd);
}

/* Lock held. log_end 0: the marks passed were flushed, not played. A job's
   last frame was handed over by the last write, or, if the write began at
   or after its mark, by the one before: no frames follow a mark until the
   mark is set, and marks are counted after every write. */
static void count_marks(int log_end)
{
    while (mark_n && marks[mark_head] <= played) {
        if (log_end && mark_wrote[mark_head]) {
            int64_t ms = marks[mark_head] > last_from ? last_ms : prev_ms;
            if (ms >= 0)
                times_log_at(ms, "end", mark_ticket[mark_head]);
        }
        mark_head = (mark_head + 1) % MARK_SLOTS;
        mark_n--;
        queue_job_done();
        pthread_cond_broadcast(&space);
    }
}

/* Lock held, after frames before pos were handed over at ms, or discarded
   (ms -1). */
static void count_starts(uint64_t pos, int64_t ms)
{
    while (start_n && starts[start_head] < pos) {
        if (ms >= 0)
            times_log_at(ms, "play", start_ticket[start_head]);
        start_head = (start_head + 1) % MARK_SLOTS;
        start_n--;
    }
}

/* Lock held. A word is dropped rather than take a slot kept for starts and
   ends, which never exceed the jobs in flight. */
static void push_event(uint8_t kind, uint64_t pos, uint8_t ticket, uint16_t text_pos,
                       uint8_t len)
{
    unsigned room = EVENT_SLOTS - ev_n;
    if (!room || (kind == EV_WORD && room <= EVENT_RESERVE))
        return;
    unsigned i = (ev_head + ev_n++) % EVENT_SLOTS;
    events[i].pos = pos;
    events[i].text_pos = text_pos;
    events[i].kind = kind;
    events[i].ticket = ticket;
    events[i].len = len;
}

/* Lock held. */
static uint64_t heard_now(void)
{
    uint64_t h = heard;
    if (heard_at >= 0) {
        int64_t ms = now_ms() - heard_at;
        uint64_t t = heard_base + (uint64_t)(ms > 0 ? ms : 0) * AUDIO_RATE / 1000;
        if (t > played)
            t = played;
        if (t > h)
            h = t;
    }
    return h;
}

/* Lock held. Applies the events heard by h: a start or word once its
   frame is heard, an end once the frame before it is. */
static void apply_heard(uint64_t h)
{
    if (h > heard)
        heard = h;
    while (ev_n) {
        unsigned i = ev_head;
        if ((events[i].kind == EV_END ? events[i].pos : events[i].pos + 1) > heard)
            break;
        if (events[i].kind == EV_START) {
            cur_on = 1;
            cur_ticket = events[i].ticket;
            cur_pos = 0;
            cur_len = 0;
        } else if (cur_on && events[i].ticket == cur_ticket) {
            if (events[i].kind == EV_END) {
                cur_on = 0;
            } else {
                cur_pos = events[i].text_pos;
                cur_len = events[i].len;
            }
        }
        ev_head = (ev_head + 1) % EVENT_SLOTS;
        ev_n--;
    }
}

/* Lock held; released around the backend call. */
static void close_device(void)
{
    dev_open = 0;
    pthread_mutex_unlock(&lock);
    BACKEND.close();
    pthread_mutex_lock(&lock);
    fprintf(stderr, "joshuad: audio closed\n");
}

/* Lock held, n_reqs > 0. Answers every pending request with one result. */
static void do_open(void)
{
    int rc = 0;
    if (!dev_open) {
        config snap = cfg;
        pthread_mutex_unlock(&lock);
        rc = BACKEND.open(&snap);
        pthread_mutex_lock(&lock);
        if (rc == 0) {
            dev_open = 1;
            idle_since = -1;
            held_until = now_ms() + HOLD_MS;
            fprintf(stderr, "joshuad: audio open\n");
        } else if (rc == -EBUSY) {
            fprintf(stderr, "joshuad: audio device busy\n");
        } else {
            fprintf(stderr, "joshuad: audio open failed: %s\n", strerror(-rc));
        }
    }
    uint8_t st = rc == 0 ? JP_ST_OK : rc == -EBUSY ? JP_ST_AUDIOBUSY : JP_ST_AUDIOERR;
    for (unsigned i = 0; i < n_reqs; i++)
        answer(reqs[i], st);
    n_reqs = 0;
}

static void *audio_main(void *arg)
{
    static int16_t buf[CHUNK_FRAMES * AUDIO_CHANNELS];
    (void)arg;
    pthread_mutex_lock(&lock);
    for (;;) {
        if (n_reqs) {
            do_open();
            continue;
        }
        if (flush_pending) {
            flush_pending = 0;
            if (dev_open) {
                pthread_mutex_unlock(&lock);
                BACKEND.drop();
                pthread_mutex_lock(&lock);
            }
            if (played < flushed_to)
                played = flushed_to;
            count_marks(0);
            count_starts(flushed_to, -1);
            continue;
        }
        uint64_t avail = wpos - rpos;
        if (avail) {
            size_t off = (size_t)(rpos % AUDIO_RING_FRAMES);
            size_t n = avail < CHUNK_FRAMES ? (size_t)avail : CHUNK_FRAMES;
            if (n > AUDIO_RING_FRAMES - off)
                n = AUDIO_RING_FRAMES - off;
            int out = dev_open;
            if (out)
                memcpy(buf, ring + off * AUDIO_CHANNELS, n * AUDIO_CHANNELS * sizeof *buf);
            uint64_t from = rpos;
            rpos += n;
            uint64_t end = rpos;
            idle_since = -1;
            pthread_cond_broadcast(&space);
            long lag = 0;
            if (out) {
                pthread_mutex_unlock(&lock);
                int rc = BACKEND.write(buf, n);
                if (rc >= 0 && BACKEND.delay)
                    lag = BACKEND.delay();
                pthread_mutex_lock(&lock);
                if (rc < 0 && dev_open) {
                    fprintf(stderr, "joshuad: audio write failed: %s\n", strerror(-rc));
                    close_device();
                }
                if (rc < 0)
                    out = 0;
            }
            prev_ms = last_ms;
            last_ms = out && times_on() ? times_now() : -1; /* no clock read when off */
            last_from = from;
            count_starts(end, last_ms);
            /* While closed, frames are discarded and marks still counted. */
            if (played < end)
                played = end;
            /* Discarded frames count as heard at once. */
            if (!out || lag < 0)
                lag = 0;
            heard_base = (uint64_t)lag < end ? end - (uint64_t)lag : 0;
            heard_at = now_ms();
            apply_heard(heard_now());
            count_marks(1);
            continue;
        }
        apply_heard(heard_now());
        count_marks(1);
        if (!dev_open) {
            pthread_cond_wait(&wake, &lock);
            continue;
        }
        pthread_mutex_unlock(&lock);
        BACKEND.idle();
        pthread_mutex_lock(&lock);
        if (wpos != rpos || n_reqs || flush_pending)
            continue;
        int64_t now = now_ms(), wait = IDLE_FEED_MS;
        if (queue_used())
            idle_since = -1;
        else if (idle_since < 0)
            idle_since = now;
        if (idle_since >= 0) {
            int64_t at = idle_since + cfg.linger_ms;
            if (at < held_until)
                at = held_until;
            if (now >= at) {
                close_device();
                continue;
            }
            if (at - now < wait)
                wait = at - now;
        }
        wait_ms(&wake, wait);
    }
    return NULL;
}

int audio_start(const config *c)
{
    pthread_condattr_t a;
    pthread_t t;
    sigset_t all, old;

    cfg = *c;
    if (pthread_condattr_init(&a) || pthread_condattr_setclock(&a, CLOCK_MONOTONIC) ||
        pthread_cond_init(&wake, &a) || pthread_cond_init(&space, &a))
        return -1;
    pthread_condattr_destroy(&a);
    /* Signals go to the socket thread; backend calls are never interrupted. */
    sigfillset(&all);
    pthread_sigmask(SIG_SETMASK, &all, &old);
    int rc = pthread_create(&t, NULL, audio_main, NULL);
    pthread_sigmask(SIG_SETMASK, &old, NULL);
    if (rc)
        return -1;
    pthread_detach(t);
    return 0;
}

void audio_set_config(const config *c)
{
    pthread_mutex_lock(&lock);
    cfg = *c;
    pthread_cond_signal(&wake);
    pthread_mutex_unlock(&lock);
}

void audio_request_open(int notify_fd)
{
    pthread_mutex_lock(&lock);
    if (n_reqs == REQ_SLOTS)
        answer(notify_fd, JP_ST_AUDIOERR);
    else
        reqs[n_reqs++] = notify_fd;
    pthread_cond_signal(&wake);
    pthread_mutex_unlock(&lock);
}

int audio_is_open(void)
{
    pthread_mutex_lock(&lock);
    int o = dev_open;
    pthread_mutex_unlock(&lock);
    return o;
}

int audio_push_if_open(const job *j, uint8_t *ticket)
{
    /* Lock order audio then queue, as in count_marks. The linger close reads
       queue_used() and clears dev_open under this lock, so it cannot fall
       between the check and the push. */
    pthread_mutex_lock(&lock);
    int r = dev_open ? queue_push(j, ticket) : 1;
    pthread_mutex_unlock(&lock);
    return r;
}

size_t audio_ring_write(const int16_t *stereo, size_t frames, const atomic_int *abort,
                        int first, uint8_t ticket)
{
    size_t done = 0;
    pthread_mutex_lock(&lock);
    while (done < frames && !(abort && *abort)) {
        size_t space_left = AUDIO_RING_FRAMES - (size_t)(wpos - rpos);
        if (!space_left) {
            wait_ms(&space, WAIT_POLL_MS);
            continue;
        }
        size_t off = (size_t)(wpos % AUDIO_RING_FRAMES);
        size_t n = frames - done;
        if (n > space_left)
            n = space_left;
        if (n > AUDIO_RING_FRAMES - off)
            n = AUDIO_RING_FRAMES - off;
        if (first && !done)
            push_event(EV_START, wpos, ticket, 0, 0);
        if (first && !done && start_n < MARK_SLOTS) {
            starts[(start_head + start_n) % MARK_SLOTS] = wpos;
            start_ticket[(start_head + start_n) % MARK_SLOTS] = ticket;
            start_n++;
        }
        memcpy(ring + off * AUDIO_CHANNELS, stereo + done * AUDIO_CHANNELS,
               n * AUDIO_CHANNELS * sizeof *stereo);
        wpos += n;
        if (first && !done)
            times_log("pcm", ticket); /* under the lock: before the play line */
        done += n;
        pthread_cond_signal(&wake);
    }
    pthread_mutex_unlock(&lock);
    return done;
}

void audio_ring_mark_job_end(uint8_t ticket, int wrote, const atomic_int *abort)
{
    pthread_mutex_lock(&lock);
    while (mark_n == MARK_SLOTS)
        wait_ms(&space, WAIT_POLL_MS);
    marks[(mark_head + mark_n) % MARK_SLOTS] = wpos;
    mark_ticket[(mark_head + mark_n) % MARK_SLOTS] = ticket;
    /* Read under the lock: STOP sets *abort before audio_flush takes it, so
       a mark set after the flush sees it, and one set before is flushed. */
    mark_wrote[(mark_head + mark_n) % MARK_SLOTS] = (uint8_t)(wrote && !*abort);
    mark_n++;
    push_event(EV_END, wpos, ticket, 0, 0);
    pthread_cond_signal(&wake);
    pthread_mutex_unlock(&lock);
}

void audio_ring_word(uint8_t ticket, size_t from_end, uint16_t text_pos, uint8_t len,
                     const atomic_int *abort)
{
    pthread_mutex_lock(&lock);
    if (!(abort && *abort) && from_end <= wpos)
        push_event(EV_WORD, wpos - from_end, ticket, text_pos, len);
    pthread_mutex_unlock(&lock);
}

void audio_mark(uint8_t out[5])
{
    pthread_mutex_lock(&lock);
    apply_heard(heard_now());
    out[0] = cur_on ? cur_ticket : 0xFF;
    out[1] = cur_on ? (uint8_t)(cur_pos & 0xFF) : 0;
    out[2] = cur_on ? (uint8_t)(cur_pos >> 8) : 0;
    out[3] = cur_on ? cur_len : 0;
    out[4] = (uint8_t)cur_on;
    pthread_mutex_unlock(&lock);
}

void audio_flush(void)
{
    pthread_mutex_lock(&lock);
    /* Nothing flushed is heard; the stopped job's end mark, set after this,
       finds no job being heard. */
    ev_n = 0;
    cur_on = 0;
    if (heard < wpos)
        heard = wpos;
    heard_at = -1;
    rpos = wpos;
    flushed_to = wpos;
    flush_pending = 1;
    pthread_cond_broadcast(&space);
    pthread_cond_signal(&wake);
    pthread_mutex_unlock(&lock);
}

int audio_busy(void)
{
    pthread_mutex_lock(&lock);
    int b = played < wpos || mark_n;
    pthread_mutex_unlock(&lock);
    return b;
}

int audio_unmarked_jobs(void)
{
    /* Lock order audio then queue, as in count_marks. */
    pthread_mutex_lock(&lock);
    int n = (int)queue_used() - (int)mark_n;
    pthread_mutex_unlock(&lock);
    return n;
}
