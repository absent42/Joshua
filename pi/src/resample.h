/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef JOSHUA_RESAMPLE_H
#define JOSHUA_RESAMPLE_H

#include <stddef.h>
#include <stdint.h>

/* Linear interpolation from an engine's mono rate to AUDIO_RATE stereo.
   pos: next output frame's position in input samples, where 0 is last and
   1 is the first sample of the next call's input. */
typedef struct { double pos; int16_t last; } resampler;

/* Start of a job: the stream starts from silence. */
void   resample_reset(resampler *r);
/* Frames written to out (same signal on both channels). One call yields at
   most n * AUDIO_RATE / rate_hz + 2 frames; frames past out_cap are dropped. */
size_t resample_mono_to_stereo(resampler *r, const int16_t *in, size_t n, int rate_hz,
                               int16_t *out, size_t out_cap);

#endif
