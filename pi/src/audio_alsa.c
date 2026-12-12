/* SPDX-License-Identifier: GPL-3.0-or-later */
/* ALSA backend: S16LE, 2 channels, 44100 Hz, 100 ms latency, blocking writes. */
#define _DEFAULT_SOURCE
#include "audio.h"

#include <errno.h>
#include <stdio.h>

#include <alsa/asoundlib.h>

#define LATENCY_US 100000
#define IDLE_FRAMES (AUDIO_RATE * 60 / 1000) /* silence kept queued while idle */

static snd_pcm_t *pcm;
static int failed; /* a write failed: close drops instead of draining */

static int a_open(const config *c)
{
    failed = 0;
    /* Non-blocking open: a device in use fails at once with -EBUSY. */
    int rc = snd_pcm_open(&pcm, c->device, SND_PCM_STREAM_PLAYBACK, SND_PCM_NONBLOCK);
    if (rc < 0) {
        pcm = NULL;
        if (rc != -EBUSY)
            fprintf(stderr, "joshuad: alsa open %s: %s\n", c->device, snd_strerror(rc));
        return rc;
    }
    if ((rc = snd_pcm_nonblock(pcm, 0)) < 0 ||
        (rc = snd_pcm_set_params(pcm, SND_PCM_FORMAT_S16_LE, SND_PCM_ACCESS_RW_INTERLEAVED,
                                 AUDIO_CHANNELS, AUDIO_RATE, 1, LATENCY_US)) < 0) {
        fprintf(stderr, "joshuad: alsa setup %s: %s\n", c->device, snd_strerror(rc));
        snd_pcm_close(pcm);
        pcm = NULL;
        return rc;
    }
    return 0;
}

/* An underrun or suspend is recovered and the write retried once; a second
   failure is returned and the caller closes the device. */
static int a_write(const int16_t *stereo, size_t frames)
{
    int retried = 0;
    while (frames) {
        snd_pcm_sframes_t n = snd_pcm_writei(pcm, stereo, (snd_pcm_uframes_t)frames);
        if (n == -EINTR)
            continue;
        if (n < 0) {
            int err = (int)n;
            if ((err == -EPIPE || err == -ESTRPIPE) && !retried) {
                retried = 1;
                fprintf(stderr, "joshuad: alsa underrun\n");
                err = snd_pcm_recover(pcm, err, 1);
                if (err == 0)
                    continue;
            }
            fprintf(stderr, "joshuad: alsa write: %s\n", snd_strerror(err));
            failed = 1;
            return err;
        }
        stereo += (size_t)n * AUDIO_CHANNELS;
        frames -= (size_t)n;
    }
    return 0;
}

static void a_drop(void)
{
    if (pcm) {
        snd_pcm_drop(pcm);
        snd_pcm_prepare(pcm);
    }
}

static void a_close(void)
{
    if (pcm) {
        if (failed)
            snd_pcm_drop(pcm); /* draining a failed stream can block for seconds */
        else
            snd_pcm_drain(pcm);
        snd_pcm_close(pcm);
        pcm = NULL;
    }
}

/* Tops the device buffer up to IDLE_FRAMES of silence: an open stream
   that runs dry underruns, heard as a click. */
static void a_idle(void)
{
    static const int16_t zero[IDLE_FRAMES * AUDIO_CHANNELS];
    snd_pcm_sframes_t queued;
    if (!pcm || failed)
        return;
    if (snd_pcm_delay(pcm, &queued) < 0 || queued < 0)
        queued = 0;
    if (queued < IDLE_FRAMES)
        a_write(zero, (size_t)(IDLE_FRAMES - queued));
}

/* Frames in the device buffer, not yet heard. */
static long a_delay(void)
{
    snd_pcm_sframes_t queued;
    if (!pcm || snd_pcm_delay(pcm, &queued) < 0 || queued < 0)
        return 0;
    return (long)queued;
}

const audio_backend audio_alsa = { a_open, a_write, a_drop, a_close, a_idle, a_delay };
