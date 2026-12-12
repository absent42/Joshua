/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef JOSHUA_AUDIO_H
#define JOSHUA_AUDIO_H

#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>

#include "config.h"
#include "queue.h"

/* Output format: S16LE, 2 channels interleaved, AUDIO_RATE Hz. */
#define AUDIO_RATE        44100
#define AUDIO_CHANNELS    2
#define AUDIO_RING_FRAMES 44100

/* Device backend. Every call is made on the audio thread only. */
typedef struct {
    int  (*open)(const config *);                       /* 0, or -errno */
    int  (*write)(const int16_t *stereo, size_t frames); /* 0, or -errno */
    void (*drop)(void);                                 /* discard the device buffer */
    void (*close)(void);
    /* Open with nothing to play: called every IDLE_FEED_MS or sooner, so
       the device can be kept from underrunning. */
    void (*idle)(void);
    /* Optional, after a write: frames written and not yet heard. NULL: the
       write returned once its frames were heard. */
    long (*delay)(void);
} audio_backend;

extern const audio_backend audio_alsa, audio_file;

/* Copies *c and starts the audio thread. 0 ok. */
int    audio_start(const config *c);
/* Takes a new copy of the config; used from the next open on. */
void   audio_set_config(const config *c);
/* Asks the audio thread to open the device. Takes ownership of notify_fd:
   one result byte (JP_ST_OK, JP_ST_AUDIOBUSY or JP_ST_AUDIOERR) is written
   to it, then it is closed. */
void   audio_request_open(int notify_fd);
/* Non-zero if the device is open. */
int    audio_is_open(void);
/* queue_push() if the device is open, checked and pushed under the audio
   lock so the device cannot close in between: 0 ok, -1 full, 1 closed. */
int    audio_push_if_open(const job *j, uint8_t *ticket);
/* Copies frames into the ring, blocking while it is full. Returns early
   with the count copied once *abort is non-zero. first: the job's first
   block, whose start is recorded for the play line of log_times. */
size_t audio_ring_write(const int16_t *stereo, size_t frames, const atomic_int *abort,
                        int first, uint8_t ticket);
/* Synthesis thread, once per job after its last frame: the audio thread
   calls queue_job_done() once every frame before the mark is played or
   discarded. wrote: the job put frames in the ring; with *abort clear its
   mark gives the end line of log_times. */
void   audio_ring_mark_job_end(uint8_t ticket, int wrote, const atomic_int *abort);
/* Synthesis thread, after the audio_ring_write that holds a word's first
   frame, from_end frames before the end of that write: the word of text
   character text_pos (from 1), len characters long. Nothing once *abort
   is set. */
void   audio_ring_word(uint8_t ticket, size_t from_end, uint16_t text_pos, uint8_t len,
                       const atomic_int *abort);
/* MARK reply: the job being heard (ticket, its word's character position
   low and high, the word's length, 1), or FF 00 00 00 00 when none is. The
   position and length are 0 before the job's first word. */
void   audio_mark(uint8_t out[5]);
/* STOP: drops the frames in the ring and the device buffer. Marks are kept. */
void   audio_flush(void);
/* Non-zero while frames are unplayed or a job-end mark is pending. */
int    audio_busy(void);
/* queue_used() less the pending job-end marks, read together under the
   audio lock: jobs waiting or being synthesised. Exact on the socket
   thread, the only thread that pushes or flushes the queue. */
int    audio_unmarked_jobs(void);

#endif
