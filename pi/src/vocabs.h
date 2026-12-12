/* SPDX-License-Identifier: GPL-3.0-or-later */
/* The daemon's loaded TMS5220 vocabularies: loaded at start and by vocabs_rescan.
   vocabs_get, vocabs_put and the default calls are thread safe; vocabs_rescan
   and vocabs_names are for the server thread only. */
#ifndef JOSHUA_VOCABS_H
#define JOSHUA_VOCABS_H

#include <stddef.h>

#include "vocab.h"

/* Loads every <name>.voc in dir and swaps the new set in; a damaged one is
   logged and skipped. Returns the count. Server thread only. */
int  vocabs_rescan(const char *dir);
/* Counted reference, without regard to case; NULL if absent. A reference
   stays valid across rescans until vocabs_put. Any thread. */
const vocab *vocabs_get(const char *name);
void vocabs_put(const vocab *v);
/* The names of the loaded set, sorted; returns the count, of which the first
   cap are written. Names stay valid until the next rescan. Server thread only. */
size_t vocabs_names(const char **out, size_t cap);
/* The vocabulary for bare word names when the voice names none (tms_vocab);
   empty or NULL for none. */
void vocabs_set_default(const char *name);
/* Counted reference to that vocabulary; NULL when unset or not loaded. */
const vocab *vocabs_get_default(void);

#endif
