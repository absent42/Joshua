/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Parts of SVOX Pico language file names, shared by the engine and the client:
   <lang>_ta.bin and <lang>_<speaker>_sg.bin. */
#ifndef JOSHUA_PICO_NAMES_H
#define JOSHUA_PICO_NAMES_H

#include <ctype.h>
#include <stddef.h>

#define PICO_LANG_MAX 8
#define PICO_SPEAKER_MAX 8

/* A language code: 2 to 8 letters and '-'. */
static inline int pico_lang_ok(const char *s, size_t n)
{
    if (n < 2 || n > PICO_LANG_MAX)
        return 0;
    for (size_t i = 0; i < n; i++)
        if (!isalpha((unsigned char)s[i]) && s[i] != '-')
            return 0;
    return 1;
}

/* A speaker code: 1 to 8 letters and digits. */
static inline int pico_speaker_ok(const char *s, size_t n)
{
    if (n < 1 || n > PICO_SPEAKER_MAX)
        return 0;
    for (size_t i = 0; i < n; i++)
        if (!isalnum((unsigned char)s[i]))
            return 0;
    return 1;
}

#endif
