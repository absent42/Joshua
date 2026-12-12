/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef JOSHUA_QUEUE_H
#define JOSHUA_QUEUE_H

#include <stdint.h>

#include "engine.h"
#include "joshua_proto.h"

#define QUEUE_PIECE 0x80 /* job.piece: the job is a PIECE */

typedef struct {
    uint8_t engine;
    uint8_t is_phoneme;
    uint8_t ticket;      /* set by queue_push */
    int64_t req_ms;      /* when the request arrived, for the req line of log_times */
    uint8_t piece;       /* 0: not a piece; else JP_PIECE_FIRST / JP_PIECE_LAST bits | QUEUE_PIECE */
    uint32_t stream_id;  /* unique in the daemon, from the session's first piece */
    uint8_t stopped;     /* a STOP came while its reply was held: plays nothing, counted done in its turn */
    speech_settings s;
    uint16_t len;
    uint8_t data[JP_MAX_REQ_PAYLOAD];
} job;

/* accepted and done are 8-bit wrapping counters under one lock.
   used = accepted - done: jobs waiting, being synthesised or still playing. */
int     queue_push(const job *j, uint8_t *ticket);   /* 0 ok, -1 full */
int     queue_pop(job *out);                         /* blocks; -1 on shutdown */
void    queue_job_done(void);                        /* done counter += 1 */
int     queue_flush(void);                           /* drops waiting jobs, bumps done for each, returns count */
uint8_t queue_used(void);
void    queue_snapshot(uint8_t *used, uint8_t *done); /* both read under one lock */
void    queue_shutdown(void);                        /* wakes queue_pop with -1 */

#endif
