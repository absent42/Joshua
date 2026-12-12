/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "queue.h"

#include <pthread.h>

#include "times.h"

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t ready = PTHREAD_COND_INITIALIZER;

/* Waiting jobs never exceed used, so JP_QUEUE_SLOTS entries suffice. */
static job slots[JP_QUEUE_SLOTS];
static unsigned head, waiting;
static uint8_t accepted, done;
static int shut;

int queue_push(const job *j, uint8_t *ticket)
{
    pthread_mutex_lock(&lock);
    if ((uint8_t)(accepted - done) >= JP_QUEUE_SLOTS) {
        pthread_mutex_unlock(&lock);
        return -1;
    }
    job *s = &slots[(head + waiting) % JP_QUEUE_SLOTS];
    *s = *j;
    waiting++;
    accepted++;
    *ticket = s->ticket = accepted;
    /* Under the lock: before the synthesis thread's lines. The time is the
       request's arrival, before any wait for the audio device to open. */
    times_log_at(s->req_ms, "req", accepted);
    pthread_cond_signal(&ready);
    pthread_mutex_unlock(&lock);
    return 0;
}

int queue_pop(job *out)
{
    pthread_mutex_lock(&lock);
    while (!waiting && !shut)
        pthread_cond_wait(&ready, &lock);
    if (shut) {
        pthread_mutex_unlock(&lock);
        return -1;
    }
    *out = slots[head];
    head = (head + 1) % JP_QUEUE_SLOTS;
    waiting--;
    pthread_mutex_unlock(&lock);
    return 0;
}

void queue_job_done(void)
{
    pthread_mutex_lock(&lock);
    done++;
    pthread_mutex_unlock(&lock);
}

int queue_flush(void)
{
    pthread_mutex_lock(&lock);
    int n = (int)waiting;
    waiting = 0;
    done = (uint8_t)(done + n);
    pthread_mutex_unlock(&lock);
    return n;
}

uint8_t queue_used(void)
{
    pthread_mutex_lock(&lock);
    uint8_t u = (uint8_t)(accepted - done);
    pthread_mutex_unlock(&lock);
    return u;
}

void queue_snapshot(uint8_t *used, uint8_t *done_out)
{
    pthread_mutex_lock(&lock);
    *used = (uint8_t)(accepted - done);
    *done_out = done;
    pthread_mutex_unlock(&lock);
}

void queue_shutdown(void)
{
    pthread_mutex_lock(&lock);
    shut = 1;
    pthread_cond_broadcast(&ready);
    pthread_mutex_unlock(&lock);
}
