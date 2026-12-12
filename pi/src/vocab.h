/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Vocabularies: named TMS5220 LPC words, parsed from Talkie sketches and kept in one file. */
#ifndef JOSHUA_VOCAB_H
#define JOSHUA_VOCAB_H

#include <stddef.h>
#include <stdint.h>

#define VOCAB_NAME_MAX 31
typedef struct { char name[VOCAB_NAME_MAX + 1]; uint32_t len; uint8_t *data; } vocab_word;
typedef struct { char name[VOCAB_NAME_MAX + 1]; char chip[5]; uint32_t n; vocab_word *w; } vocab;

/* v is zeroed first. */
int  vocab_parse_source(const char *text, size_t len, vocab *v); /* words in file order; 0 ok, -1 no arrays, -2 no memory */
const char *vocab_known(const vocab *v, const char **chip); /* fixed name of a known Talkie sketch, else NULL; chip, if not NULL, gets its chip */
void vocab_word_name(const char *array, char *out, size_t cap);
int  vocab_name_ok(const char *name);            /* 1 when the vocabulary-name rules hold */
int  vocab_add_word(vocab *v, const char *name, const uint8_t *data, uint32_t len); /* replaces a word of the same name */
const vocab_word *vocab_find(const vocab *v, const char *word); /* without regard to case */
int  vocab_save(const char *path, const vocab *v);  /* 0 ok */
int  vocab_load(const char *path, vocab *v);        /* 0 ok, -1 missing or damaged */
void vocab_free(vocab *v);

#endif
