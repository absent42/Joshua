/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef JOSHUA_SYNTH_H
#define JOSHUA_SYNTH_H

/* Starts the synthesis thread: queue_pop, engine speak_*, then
   audio_ring_mark_job_end once per job whatever the engine returned.
   Output is scaled by the job's volume, resampled to AUDIO_RATE stereo
   and written to the audio ring. 0 ok. */
int  synth_start(void);
/* STOP, socket thread only: drops the waiting jobs (queue_flush) and aborts
   the job taken from the queue and not yet marked, if any. A job taken
   after the call is not affected. */
void synth_abort_current(void);

#endif
