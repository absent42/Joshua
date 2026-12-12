/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "resample.h"

#include "audio.h"

void resample_reset(resampler *r)
{
    r->pos = 0.0;
    r->last = 0;
}

size_t resample_mono_to_stereo(resampler *r, const int16_t *in, size_t n, int rate_hz,
                               int16_t *out, size_t out_cap)
{
    size_t w = 0;
    if (!n || rate_hz <= 0)
        return 0;
    const double step = (double)rate_hz / AUDIO_RATE;
    double pos = r->pos;
    /* Input sample k sits at position k + 1; position 0 is r->last. */
    while (pos < (double)n) {
        size_t i = (size_t)pos;
        double f = pos - (double)i;
        double a = i ? in[i - 1] : r->last;
        double b = in[i];
        if (w < out_cap) {
            double x = a + (b - a) * f;
            int16_t v = (int16_t)(x < 0 ? -(int)(0.5 - x) : (int)(x + 0.5));
            out[2 * w] = v;
            out[2 * w + 1] = v;
            w++;
        }
        pos += step;
    }
    r->pos = pos - (double)n;
    r->last = in[n - 1];
    return w;
}
