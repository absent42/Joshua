/* SPDX-License-Identifier: GPL-3.0-or-later */
/* joshua vocab: install, list, words and remove for TMS5220 vocabulary files. */
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <unistd.h>

#include "client.h"
#include "config.h"
#include "joshua_proto.h"
#include "vocab.h"

#define SOURCE_MAX (32L * 1024 * 1024)
#define MY_VOCAB "my"

static int vusage(void)
{
    fputs("usage: joshua vocab install <file> [name] [5220|5200]\n"
          "       joshua vocab list\n"
          "       joshua vocab words <name>\n"
          "       joshua vocab remove <name>[/WORD]\n", stderr);
    return 2;
}

static void lower(char *s)
{
    for (; *s; s++)
        *s = (char)tolower((unsigned char)*s);
}

/* The whole file into a new buffer (NUL after the data); NULL on any failure. */
static char *slurp(const char *path, size_t *len)
{
    FILE *f = fopen(path, "rb");
    long size;
    char *b = NULL;

    if (!f)
        return NULL;
    if (fseek(f, 0, SEEK_END) == 0 && (size = ftell(f)) >= 0 && size <= SOURCE_MAX &&
        fseek(f, 0, SEEK_SET) == 0 && (b = malloc((size_t)size + 1)) != NULL) {
        if (fread(b, 1, (size_t)size, f) == (size_t)size) {
            b[size] = '\0';
            *len = (size_t)size;
        } else {
            free(b);
            b = NULL;
        }
    }
    fclose(f);
    return b;
}

static int load_config(config *cfg)
{
    const char *conf = getenv("JOSHUA_CONF");

    return config_load(cfg, conf && *conf ? conf : "/etc/joshua.conf");
}

static int voc_path(const config *cfg, const char *name, char *out, size_t cap)
{
    return snprintf(out, cap, "%s/%s.voc", cfg->vocab_dir, name) < (int)cap ? 0 : -1;
}

/* Asks a running daemon to look again. Returns "" when it answered OK, else
   the note to add to the result line. */
static const char *notify_daemon(void)
{
    uint8_t rep[JP_MAX_REP_PAYLOAD], rep_len = 0, st = 0;
    int fd = jc_connect(), rc;

    if (fd < 0)
        return errno == ENOENT || errno == ECONNREFUSED
                   ? "; the daemon is not running and will find it at start"
                   : "; the daemon did not answer and will find it at start or on the next ROMS";
    rc = jc_exchange(fd, JP_CMD_ROMS, NULL, 0, &st, rep, &rep_len);
    close(fd);
    return rc >= 0 && st == JP_ST_OK
               ? "" : "; the daemon did not answer and will find it at start or on the next ROMS";
}

/* Saves v under vocab_dir and copies the file to the card. 0 ok; 1 not saved
   on the Pi; 2 saved on the Pi, not on the card. */
static int store(const config *cfg, const vocab *v)
{
    char path[512], fname[64];
    size_t len = 0;
    char *bytes;
    int rc;

    if (voc_path(cfg, v->name, path, sizeof path) || make_dirs(cfg->vocab_dir) < 0)
        return rom_fail("create", cfg->vocab_dir);
    if (vocab_save(path, v) != 0)
        return rom_fail("write", path);
    if (!(bytes = slurp(path, &len)))
        return rom_fail("read", path) + 1;
    snprintf(fname, sizeof fname, "%s.voc", v->name);
    rc = card_copy(cfg->vocab_dir, fname, (const uint8_t *)bytes, len);
    free(bytes);
    return rc ? 2 : 0;
}

/* store, then ROMS to the daemon whenever the Pi copy changed, the card
   copy or not. Returns store's result; note (if not NULL) gets the daemon's note. */
static int store_told(const config *cfg, const vocab *v, const char **note)
{
    int r = store(cfg, v);
    const char *n;

    if (r != 1) {
        n = notify_daemon();
        if (note)
            *note = n;
    }
    return r;
}

/* Loads <name>.voc; 0 ok, 1 missing (not installed printed), 2 damaged. */
static int load_named(const config *cfg, const char *name, vocab *v, int quiet_missing)
{
    char path[512];

    if (voc_path(cfg, name, path, sizeof path))
        return 1;
    if (access(path, F_OK) != 0) {
        if (!quiet_missing)
            fprintf(stderr, "not installed %s\n", name);
        return 1;
    }
    if (vocab_load(path, v) != 0) {
        fprintf(stderr, "%s: file damaged\n", path);
        return 2;
    }
    return 0;
}

static const char *base_of(const char *file)
{
    const char *s = strrchr(file, '/');

    return s ? s + 1 : file;
}

/* Stem of the file name: no directory, no last extension. */
static void stem_of(const char *file, char *out, size_t cap)
{
    const char *b = base_of(file), *dot = strrchr(b, '.');
    size_t n = dot && dot != b ? (size_t)(dot - b) : strlen(b);

    if (n >= cap)
        n = cap - 1;
    memcpy(out, b, n);
    out[n] = '\0';
}

static int is_lpc(const char *file)
{
    const char *dot = strrchr(base_of(file), '.');

    return dot && strcasecmp(dot, ".lpc") == 0;
}

/* A .lpc word name: letters, digits and '_' only, so an 8.3 name with '~' is refused. */
static int word_ok(const char *s)
{
    size_t n = strlen(s);

    if (n < 1 || n > VOCAB_NAME_MAX)
        return 0;
    for (; *s; s++)
        if (!(*s >= 'A' && *s <= 'Z') && !(*s >= 'a' && *s <= 'z') &&
            !(*s >= '0' && *s <= '9') && *s != '_')
            return 0;
    return 1;
}

static int install_lpc(const config *cfg, const char *file, const char *name, const char *chip)
{
    char stem[256], path[512];
    const char *note = "";
    vocab v;
    size_t len = 0;
    char *data;
    int rc = 1, r;

    stem_of(file, stem, sizeof stem);
    if (!(data = slurp(file, &len)))
        return rom_fail("read", file);
    if (!word_ok(stem)) {
        fprintf(stderr, "bad name %s\n", stem);
        goto out;
    }
    if (voc_path(cfg, name, path, sizeof path))
        goto out;
    if (access(path, F_OK) == 0) {
        if (load_named(cfg, name, &v, 0))
            goto out;
    } else {
        memset(&v, 0, sizeof v);
        strcpy(v.name, name);
        strcpy(v.chip, "5220");
    }
    if (chip)
        strcpy(v.chip, chip);
    if ((r = vocab_add_word(&v, stem, (const uint8_t *)data, (uint32_t)len)) != 0) {
        fputs("out of memory\n", stderr);
    } else if (!store_told(cfg, &v, &note)) {
        printf("installed %s %u words%s\n", v.name, (unsigned)v.n, note);
        rc = 0;
    }
    vocab_free(&v);
out:
    free(data);
    return rc;
}

static int install_source(const config *cfg, const char *file, const char *name_arg, const char *chip)
{
    char stem[256], name[256];
    const char *known, *kchip = NULL, *note = "";
    vocab v;
    size_t len = 0;
    char *text;
    int r, rc = 1;

    if (!(text = slurp(file, &len)))
        return rom_fail("read", file);
    r = vocab_parse_source(text, len, &v);
    free(text);
    if (r == -1) {
        fprintf(stderr, "no words in %s: it holds no LPC arrays\n", file);
        return 1;
    }
    if (r != 0) {
        fputs("out of memory\n", stderr);
        return 1;
    }
    stem_of(file, stem, sizeof stem);
    /* A known sketch keeps its chip under a name of its own. */
    known = vocab_known(&v, &kchip);
    if (name_arg)
        known = NULL;
    if (name_arg) {
        snprintf(name, sizeof name, "%s", name_arg);
    } else if (known) {
        snprintf(name, sizeof name, "%s", known);
    } else {
        if (strchr(stem, '~')) {
            fprintf(stderr, "rename %s to 8 characters or fewer\n", file);
            goto out;
        }
        snprintf(name, sizeof name, "%s", stem);
    }
    lower(name);
    if (!vocab_name_ok(name)) {
        fprintf(stderr, "bad name %s\n", name_arg ? name_arg : known ? name : stem);
        goto out;
    }
    strcpy(v.name, name);
    strcpy(v.chip, chip ? chip : kchip ? kchip : "5220");
    if (!store_told(cfg, &v, &note)) {
        printf("installed %s %u words%s\n", v.name, (unsigned)v.n, note);
        rc = 0;
    }
out:
    vocab_free(&v);
    return rc;
}

static int vocab_install(int argc, char **argv)
{
    config cfg;
    char name[VOCAB_NAME_MAX + 64] = "";
    const char *chip = NULL;
    struct stat st;

    if (argc < 1 || argc > 3)
        return vusage();
    if (argc == 3) {
        if (strcmp(argv[2], "5220") && strcmp(argv[2], "5200"))
            return vusage();
        chip = argv[2];
    }
    if (argc >= 2) {
        snprintf(name, sizeof name, "%s", argv[1]);
        lower(name);
        if (!vocab_name_ok(name)) {
            fprintf(stderr, "bad name %s\n", argv[1]);
            return 1;
        }
    }
    if (stat(argv[0], &st) == 0 && !S_ISREG(st.st_mode)) {
        fprintf(stderr, "read %s: not a file\n", argv[0]);
        return 1;
    }
    if (load_config(&cfg))
        return 1;
    if (is_lpc(argv[0]))
        return install_lpc(&cfg, argv[0], argc >= 2 ? name : MY_VOCAB, chip);
    return install_source(&cfg, argv[0], argc >= 2 ? name : NULL, chip);
}

typedef struct { char name[VOCAB_NAME_MAX + 1]; char chip[5]; uint32_t n; } entry;

static int by_name(const void *a, const void *b)
{
    return strcmp(((const entry *)a)->name, ((const entry *)b)->name);
}

static int vocab_list(void)
{
    config cfg;
    DIR *d;
    struct dirent *e;
    entry *list = NULL;
    size_t n = 0, cap = 0;

    if (load_config(&cfg))
        return 1;
    notify_daemon();
    if (!(d = opendir(cfg.vocab_dir)))
        return 0;
    while ((e = readdir(d)) != NULL) {
        size_t l = strlen(e->d_name);
        char path[512];
        vocab v;

        if (l < 5 || e->d_name[0] == '.' || strcmp(e->d_name + l - 4, ".voc") ||
            snprintf(path, sizeof path, "%s/%s", cfg.vocab_dir, e->d_name) >= (int)sizeof path ||
            vocab_load(path, &v) != 0)
            continue;
        if (n == cap) {
            entry *nl = realloc(list, (cap ? cap * 2 : 16) * sizeof *nl);
            if (!nl) {
                vocab_free(&v);
                break;
            }
            list = nl;
            cap = cap ? cap * 2 : 16;
        }
        memcpy(list[n].name, v.name, sizeof list[n].name);
        memcpy(list[n].chip, v.chip, sizeof list[n].chip);
        list[n++].n = v.n;
        vocab_free(&v);
    }
    closedir(d);
    if (n)
        qsort(list, n, sizeof *list, by_name);
    for (size_t i = 0; i < n; i++)
        printf("%s %s %u\n", list[i].name, list[i].chip, (unsigned)list[i].n);
    free(list);
    return 0;
}

static int vocab_words(const char *arg)
{
    config cfg;
    char name[VOCAB_NAME_MAX + 64];
    vocab v;

    snprintf(name, sizeof name, "%s", arg);
    lower(name);
    if (!vocab_name_ok(name)) {
        fprintf(stderr, "bad name %s\n", arg);
        return 1;
    }
    if (load_config(&cfg) || load_named(&cfg, name, &v, 0))
        return 1;
    for (uint32_t i = 0; i < v.n; i++)
        puts(v.w[i].name);
    vocab_free(&v);
    return 0;
}

static int vocab_remove(const char *arg)
{
    config cfg;
    char name[VOCAB_NAME_MAX + 64], path[512], fname[128], gone[VOCAB_NAME_MAX + 1];
    const char *word = NULL;
    char *slash;
    vocab v;
    int rc = 1, r;

    snprintf(name, sizeof name, "%s", arg);
    if ((slash = strchr(name, '/')) != NULL) {
        *slash = '\0';
        word = slash + 1;
    }
    lower(name);
    if (!vocab_name_ok(name) || (word && !*word)) {
        fprintf(stderr, "bad name %s\n", arg);
        return 1;
    }
    if (load_config(&cfg))
        return 1;
    if (voc_path(&cfg, name, path, sizeof path))
        return 1;
    snprintf(fname, sizeof fname, "%s.voc", name);
    if (!word) {
        if (access(path, F_OK) != 0) {
            fprintf(stderr, "not installed %s\n", name);
            return 1;
        }
        if (unlink(path) != 0)
            return rom_fail("remove", path);
        if (card_remove(cfg.vocab_dir, fname)) {
            notify_daemon();
            fprintf(stderr, "removed %s from the Pi, not from the card\n", name);
            return 1;
        }
        notify_daemon();
        printf("removed %s\n", name);
        return 0;
    }
    if ((r = load_named(&cfg, name, &v, 1)) != 0) {
        if (r == 1)
            fprintf(stderr, "not installed %s\n", arg);
        return 1;
    }
    const vocab_word *w = vocab_find(&v, word);
    if (!w) {
        fprintf(stderr, "not installed %s\n", arg);
    } else {
        size_t at = (size_t)(w - v.w);

        memcpy(gone, w->name, sizeof gone);
        free(v.w[at].data);
        memmove(&v.w[at], &v.w[at + 1], (v.n - at - 1) * sizeof *v.w);
        v.n--;
        if (!store_told(&cfg, &v, NULL)) {
            printf("removed %s/%s\n", name, gone);
            rc = 0;
        }
    }
    vocab_free(&v);
    return rc;
}

int cmd_vocab(int argc, char **argv)
{
    if (argc >= 1 && !strcmp(argv[0], "install"))
        return vocab_install(argc - 1, argv + 1);
    if (argc == 1 && !strcmp(argv[0], "list"))
        return vocab_list();
    if (argc == 2 && !strcmp(argv[0], "words"))
        return vocab_words(argv[1]);
    if (argc == 2 && !strcmp(argv[0], "remove"))
        return vocab_remove(argv[1]);
    return vusage();
}
