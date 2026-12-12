/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef JOSHUA_SERVER_H
#define JOSHUA_SERVER_H

#include "config.h"

/* Creates the signal pipe. Call before installing signal handlers. A
   reload rereads conf_path into *c. 0 ok. */
int  server_init(config *c, const char *conf_path);
/* Binds and listens on path. An existing socket nobody answers on is
   removed; a live one is an error. Returns the listener fd, or -1. */
int  server_listen(const char *path);
/* Socket thread: serves until server_stop_from_signal. SPEAK / PHONEME
   while the audio device is closed are held for its open, at most
   OPEN_LIMIT_MS (750 ms). 0, or -1 on error. */
int  server_run(int listen_fd);
/* Async-signal-safe. */
void server_stop_from_signal(void);
/* Async-signal-safe: the socket thread rereads the config file. */
void server_reload_from_signal(void);

#endif
