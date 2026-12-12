/* SPDX-License-Identifier: GPL-3.0-or-later */
#define _POSIX_C_SOURCE 200809L
#include "times.h"

#include <stdatomic.h>
#include <stdio.h>
#include <time.h>

static atomic_int on;

void times_set(int v)
{
    on = v;
}

int times_on(void)
{
    return on;
}

int64_t times_now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

void times_log_at(int64_t ms, const char *event, uint8_t ticket)
{
    if (on)
        fprintf(stderr, "T %lld %s %u\n", (long long)ms, event, ticket);
}

void times_log(const char *event, uint8_t ticket)
{
    if (on)
        times_log_at(times_now(), event, ticket);
}
