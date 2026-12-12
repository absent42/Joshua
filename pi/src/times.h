/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef JOSHUA_TIMES_H
#define JOSHUA_TIMES_H

#include <stdint.h>

/* log_times: one stderr line per job event, "T <ms> <event> <ticket>", ms
   from the monotonic clock. Off until times_set(1). Any thread. */
void    times_set(int on);
int     times_on(void);
int64_t times_now(void);
void    times_log(const char *event, uint8_t ticket);
void    times_log_at(int64_t ms, const char *event, uint8_t ticket);

#endif
