/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Finds a sender's page in the Next's RAM and serves its steps. */
#ifndef JSPI_RECV_H
#define JSPI_RECV_H

#include <stdio.h>

struct recv_cfg {
    const char *root;    /* in front of every /ram/ path */
    const char *lockdir; /* holds nextspi.lock */
    int idle_s;
    FILE *log;           /* NULL for none */
};

/* Returns 0 once idle_s seconds pass with no hello answered and no page served. */
int recv_run(const struct recv_cfg *cfg);

#endif
