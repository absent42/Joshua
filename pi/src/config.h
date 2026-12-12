/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef JOSHUA_CONFIG_H
#define JOSHUA_CONFIG_H

#include <stdint.h>

#include "vocab.h"

typedef struct {
    char    device[64];
    uint8_t default_engine;
    char    espeak_data[128];
    char    rom_dir[128];
    char    pico_data[128];        /* SVOX Pico language files */
    char    vocab_dir[128];        /* TMS5220 vocabulary files, <name>.voc */
    char    tms_vocab[VOCAB_NAME_MAX + 1]; /* vocabulary for bare word names; empty = none */
    int     linger_ms;
    int     log_times;             /* 1: timestamped job events in the log */
    /* JOSHUA_TEST: */
    char    file_out[128];
    int     pace;                  /* 1: file writes return at the rate the frames would play */
    int     test_open_delay_ms;
    int     test_open_errno;
    int     test_write_fail_after; /* frames written per open before writes fail; 0 = never */
} config;

/* Sets defaults, then reads "key = value" lines. A missing file is not an
   error. An unknown key is reported on stderr and ignored. Returns 0, or -1
   after reporting a bad line on stderr. */
int config_load(config *c, const char *path);

#endif
