/* SPDX-License-Identifier: GPL-3.0-or-later */
#define _DEFAULT_SOURCE
#include "vocabs.h"

#include <dirent.h>
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

/* v first: a vocab pointer handed out is its entry. */
typedef struct {
    vocab v;
    int refs;
    int live; /* in the current set */
} entry;

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static entry **set;
static size_t n_set;
static char def[VOCAB_NAME_MAX + 1];

/* Lock held. Frees an entry no longer in the set and no longer referenced. */
static void drop(entry *e)
{
    if (!e->live && !e->refs) {
        vocab_free(&e->v);
        free(e);
    }
}

static int by_name(const void *a, const void *b)
{
    return strcmp((*(entry *const *)a)->v.name, (*(entry *const *)b)->v.name);
}

/* A new entry for dir/<name>.voc, or NULL when it is damaged or memory runs out. */
static entry *load(const char *dir, const char *name)
{
    char path[512];
    entry *e;

    if ((size_t)snprintf(path, sizeof path, "%s/%s.voc", dir, name) >= sizeof path) {
        fprintf(stderr, "joshuad: vocabulary %s skipped: path too long\n", name);
        return NULL;
    }
    e = calloc(1, sizeof *e);
    if (!e) {
        fprintf(stderr, "joshuad: out of memory loading vocabulary %s\n", name);
        return NULL;
    }
    if (vocab_load(path, &e->v) != 0 ||
        (strcmp(e->v.chip, "5220") != 0 && strcmp(e->v.chip, "5200") != 0)) {
        vocab_free(&e->v);
        free(e);
        fprintf(stderr, "joshuad: vocabulary %s is damaged, skipped: %s\n", name, path);
        return NULL;
    }
    /* The file name is the vocabulary's name. */
    strcpy(e->v.name, name);
    e->live = 1;
    return e;
}

int vocabs_rescan(const char *dir)
{
    entry **ns = NULL, **old;
    size_t nn = 0, cap = 0, on;
    DIR *d = dir && *dir ? opendir(dir) : NULL;

    /* A folder not made yet holds no vocabularies. */
    if (!d && dir && *dir && errno != ENOENT)
        fprintf(stderr, "joshuad: vocabularies not read, none loaded: %s: %s\n", dir, strerror(errno));
    if (d) {
        struct dirent *de;
        while ((de = readdir(d)) != NULL) {
            char name[VOCAB_NAME_MAX + 1];
            size_t l = strlen(de->d_name);
            entry *e;

            if (l < 5 || strcmp(de->d_name + l - 4, ".voc") != 0)
                continue;
            if (l - 4 > VOCAB_NAME_MAX) {
                fprintf(stderr, "joshuad: vocabulary file %s has a bad name, skipped\n", de->d_name);
                continue;
            }
            memcpy(name, de->d_name, l - 4);
            name[l - 4] = '\0';
            if (!vocab_name_ok(name)) {
                fprintf(stderr, "joshuad: vocabulary file %s has a bad name, skipped\n", de->d_name);
                continue;
            }
            if ((e = load(dir, name)) == NULL)
                continue;
            if (nn == cap) {
                entry **g = realloc(ns, (cap ? cap * 2 : 16) * sizeof *g);
                if (!g) {
                    vocab_free(&e->v);
                    free(e);
                    fprintf(stderr, "joshuad: out of memory loading vocabularies, %zu loaded\n", nn);
                    break;
                }
                ns = g;
                cap = cap ? cap * 2 : 16;
            }
            ns[nn++] = e;
        }
        closedir(d);
    }
    if (nn)
        qsort(ns, nn, sizeof *ns, by_name);

    pthread_mutex_lock(&lock);
    old = set;
    on = n_set;
    set = ns;
    n_set = nn;
    for (size_t i = 0; i < on; i++) {
        old[i]->live = 0;
        drop(old[i]);
    }
    pthread_mutex_unlock(&lock);
    free(old);
    return (int)nn;
}

/* Lock held. */
static const vocab *get_locked(const char *name)
{
    for (size_t i = 0; i < n_set; i++)
        if (strcasecmp(set[i]->v.name, name) == 0) {
            set[i]->refs++;
            return &set[i]->v;
        }
    return NULL;
}

const vocab *vocabs_get(const char *name)
{
    const vocab *v;

    if (!name || !*name)
        return NULL;
    pthread_mutex_lock(&lock);
    v = get_locked(name);
    pthread_mutex_unlock(&lock);
    return v;
}

void vocabs_put(const vocab *v)
{
    entry *e = (entry *)v;

    if (!v)
        return;
    pthread_mutex_lock(&lock);
    e->refs--;
    drop(e);
    pthread_mutex_unlock(&lock);
}

size_t vocabs_names(const char **out, size_t cap)
{
    size_t n;

    pthread_mutex_lock(&lock);
    n = n_set;
    for (size_t i = 0; i < n && i < cap; i++)
        out[i] = set[i]->v.name;
    pthread_mutex_unlock(&lock);
    return n;
}

void vocabs_set_default(const char *name)
{
    pthread_mutex_lock(&lock);
    snprintf(def, sizeof def, "%s", name ? name : "");
    pthread_mutex_unlock(&lock);
}

const vocab *vocabs_get_default(void)
{
    const vocab *v = NULL;

    pthread_mutex_lock(&lock);
    if (def[0])
        v = get_locked(def);
    pthread_mutex_unlock(&lock);
    return v;
}
