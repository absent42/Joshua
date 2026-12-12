/* SPDX-License-Identifier: GPL-3.0-or-later */
/* vocab_dump parse <file>: {"known": name|null, "words": [[name, hex], ...]}; exit 1, "no words" on stderr, when no arrays.
 * vocab_dump roundtrip <file> <out>: parse, save, load, print the same JSON from the loaded copy.
 * vocab_dump load <voc>: print the JSON of a saved vocabulary; exit 1 when it is missing or damaged.
 * vocab_dump name <s>: 1 or 0 for vocab_name_ok. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "vocab.h"

static char *slurp(const char *path, size_t *n)
{
    FILE *f = fopen(path, "rb");
    char *b = NULL;
    size_t cap = 0, len = 0, r;

    if (!f)
        return NULL;
    for (;;) {
        if (len == cap) {
            char *nb = realloc(b, cap ? cap * 2 : 65536);
            if (!nb) {
                free(b);
                fclose(f);
                return NULL;
            }
            b = nb;
            cap = cap ? cap * 2 : 65536;
        }
        r = fread(b + len, 1, cap - len, f);
        if (r == 0)
            break;
        len += r;
    }
    fclose(f);
    *n = len;
    return b;
}

static void print(const vocab *v)
{
    const char *chip = "5220";
    const char *k = vocab_known(v, &chip);

    if (k)
        printf("{\"known\": \"%s\", \"chip\": \"%s\", \"words\": [", k, chip);
    else
        printf("{\"known\": null, \"chip\": \"%s\", \"words\": [", chip);
    for (uint32_t i = 0; i < v->n; i++) {
        printf("%s[\"%s\", \"", i ? ", " : "", v->w[i].name);
        for (uint32_t j = 0; j < v->w[i].len; j++)
            printf("%02x", v->w[i].data[j]);
        printf("\"]");
    }
    printf("]}\n");
}

int main(int argc, char **argv)
{
    vocab v, w;
    size_t n = 0;
    char *text;
    int r;

    if (argc == 3 && strcmp(argv[1], "name") == 0) {
        printf("%d\n", vocab_name_ok(argv[2]));
        return 0;
    }
    if (argc == 3 && strcmp(argv[1], "load") == 0) {
        if (vocab_load(argv[2], &w) != 0) {
            fprintf(stderr, "file damaged\n");
            return 1;
        }
        print(&w);
        vocab_free(&w);
        return 0;
    }
    if (argc < 3 || (strcmp(argv[1], "parse") != 0 && strcmp(argv[1], "roundtrip") != 0) ||
        (argv[1][0] == 'r' && argc != 4))
        return 2;
    text = slurp(argv[2], &n);
    if (!text) {
        fprintf(stderr, "cannot read %s\n", argv[2]);
        return 1;
    }
    r = vocab_parse_source(text, n, &v);
    free(text);
    if (r == -1) {
        fprintf(stderr, "no words\n");
        return 1;
    }
    if (r != 0)
        return 1;
    if (argv[1][0] == 'p') {
        print(&v);
        vocab_free(&v);
        return 0;
    }
    strcpy(v.name, "rt");
    if (vocab_save(argv[3], &v) != 0 || vocab_load(argv[3], &w) != 0) {
        fprintf(stderr, "file damaged\n");
        vocab_free(&v);
        return 1;
    }
    print(&w);
    vocab_free(&w);
    vocab_free(&v);
    return 0;
}
