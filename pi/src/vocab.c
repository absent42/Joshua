/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Vocabulary parse, names and file. File layout (integers little-endian):
 *   "JVOC", version 1 (u8), name length (u8), name, chip (4 bytes), word count (u32),
 *   then per word: name length (u8), name, data length (u32), data.
 * The file must end exactly after the last word. */
#include "vocab.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define VOCAB_FILE_MAX (64u << 20)

static int lc(int c)
{
    return c >= 'A' && c <= 'Z' ? c + 32 : c;
}

static int ieq(const char *a, const char *b)
{
    while (*a && lc((unsigned char)*a) == lc((unsigned char)*b)) {
        a++;
        b++;
    }
    return *a == *b;
}

static int isword(int c)
{
    return (c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_';
}

static int isws(int c)
{
    return c == ' ' || c == '\t' || c == '\r' || c == '\n' || c == '\f' || c == '\v';
}

void vocab_word_name(const char *array, char *out, size_t cap)
{
    const char *p = array;
    size_t n;

    if (cap == 0)
        return;
    if (lc((unsigned char)p[0]) == 's' && lc((unsigned char)p[1]) == 'p') {
        const char *q = p + 2;
        while (*q >= '0' && *q <= '9')
            q++;
        p = (q > p + 2 && *q == '_') ? q + 1 : p + 2;
    }
    n = strlen(p);
    if (n > VOCAB_NAME_MAX)
        n = VOCAB_NAME_MAX;
    if (n > cap - 1)
        n = cap - 1;
    memcpy(out, p, n);
    out[n] = '\0';
}

int vocab_name_ok(const char *name)
{
    size_t n = strlen(name);

    if (n < 1 || n > VOCAB_NAME_MAX)
        return 0;
    for (size_t i = 0; i < n; i++) {
        char c = name[i];
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '-'))
            return 0;
    }
    return strcmp(name, "5220") != 0 && strcmp(name, "5200") != 0;
}

void vocab_free(vocab *v)
{
    for (uint32_t i = 0; i < v->n; i++)
        free(v->w[i].data);
    free(v->w);
    memset(v, 0, sizeof *v);
}

int vocab_add_word(vocab *v, const char *name, const uint8_t *data, uint32_t len)
{
    uint8_t *copy;
    vocab_word *w = NULL;

    if (!name || strlen(name) < 1 || strlen(name) > VOCAB_NAME_MAX || (len && !data))
        return -1;
    copy = malloc(len ? len : 1);
    if (!copy)
        return -2;
    if (len)
        memcpy(copy, data, len);
    for (uint32_t i = 0; i < v->n; i++)
        if (ieq(v->w[i].name, name)) {
            w = &v->w[i];
            free(w->data);
            break;
        }
    if (!w) {
        vocab_word *nw = realloc(v->w, ((size_t)v->n + 1) * sizeof *nw);
        if (!nw) {
            free(copy);
            return -2;
        }
        v->w = nw;
        w = &v->w[v->n++];
    }
    memset(w->name, 0, sizeof w->name);
    memcpy(w->name, name, strlen(name));
    w->len = len;
    w->data = copy;
    return 0;
}

const vocab_word *vocab_find(const vocab *v, const char *word)
{
    for (uint32_t i = 0; i < v->n; i++)
        if (ieq(v->w[i].name, word))
            return &v->w[i];
    return NULL;
}

/* chip: the one each plays right on, by ear on the board; soundbites, start and voltmeter unheard */
static const struct { const char *first; uint32_t n; const char *name; const char *chip; } known[] = {
    { "DINER", 1, "diner", "5200" },        { "WHAT_IS_THY_BIDDING", 4, "soundbites", "5220" },
    { "PAUSE1", 165, "acorn", "5220" },     { "THE", 35, "clock", "5220" },
    { "ZERO", 403, "large", "5220" },       { "ZERO", 206, "male", "5220" },
    { "A", 360, "ti99", "5200" },           { "DANGER", 7, "start", "5220" },
    { "ZERO", 24, "voltmeter", "5220" },
};

const char *vocab_known(const vocab *v, const char **chip)
{
    if (v->n == 0)
        return NULL;
    for (size_t i = 0; i < sizeof known / sizeof *known; i++)
        if (known[i].n == v->n && ieq(known[i].first, v->w[0].name)) {
            if (chip)
                *chip = known[i].chip;
            return known[i].name;
        }
    return NULL;
}

/* Bytes of one array body: "//" to end of line skipped, 0x with one or two hex digits as a whole word. */
static int body_bytes(const char *p, const char *end, uint8_t **out, uint32_t *len)
{
    uint8_t *d = NULL;
    size_t n = 0, cap = 0;

    while (p < end) {
        if (p + 1 < end && p[0] == '/' && p[1] == '/') {
            while (p < end && *p != '\n')
                p++;
            continue;
        }
        if (p + 2 < end && p[0] == '0' && (p[1] == 'x' || p[1] == 'X')) {
            const char *q = p + 2;
            int digits = 0, hex = 1, val = 0;
            while (q < end && isword(*q)) {
                if (!isxdigit((unsigned char)*q))
                    hex = 0;
                else if (digits < 2)
                    val = val * 16 + (*q <= '9' ? *q - '0' : lc((unsigned char)*q) - 'a' + 10);
                digits++;
                q++;
            }
            if (hex && digits >= 1 && digits <= 2) {
                if (n == cap) {
                    uint8_t *nd = realloc(d, cap ? cap * 2 : 256);
                    if (!nd) {
                        free(d);
                        return -2;
                    }
                    d = nd;
                    cap = cap ? cap * 2 : 256;
                }
                d[n++] = (uint8_t)val;
                p = q;
                continue;
            }
        }
        p++;
    }
    *out = d;
    *len = (uint32_t)n;
    return 0;
}

static const char *skip_ws(const char *p, const char *end)
{
    while (p < end && isws((unsigned char)*p))
        p++;
    return p;
}

static const char *lit(const char *p, const char *end, const char *s)
{
    size_t n = strlen(s);
    return (size_t)(end - p) >= n && memcmp(p, s, n) == 0 ? p + n : NULL;
}

/* Match "uint8_t NAME [ ] PROGMEM = { body } ;" at p; fills the name and body bounds, returns the end or NULL. */
static const char *match_array(const char *p, const char *end, char *name, size_t cap, const char **b0, const char **b1)
{
    const char *q = lit(p, end, "uint8_t"), *s;
    size_t n;

    if (!q || q >= end || !isws((unsigned char)*q))
        return NULL;
    q = skip_ws(q, end);
    s = q;
    while (q < end && isword((unsigned char)*q))
        q++;
    n = (size_t)(q - s);
    if (n == 0)
        return NULL;
    memcpy(name, s, n < cap - 1 ? n : cap - 1);
    name[n < cap - 1 ? n : cap - 1] = '\0';
    if (!(q = lit(skip_ws(q, end), end, "[")) || !(q = lit(skip_ws(q, end), end, "]")) ||
        !(q = lit(skip_ws(q, end), end, "PROGMEM")) || !(q = lit(skip_ws(q, end), end, "=")) ||
        !(q = lit(skip_ws(q, end), end, "{")))
        return NULL;
    *b0 = q;
    while (q < end && *q != '}')
        q++;
    if (q >= end)
        return NULL;
    *b1 = q++;
    if (!(q = lit(skip_ws(q, end), end, ";")))
        return NULL;
    return q;
}

int vocab_parse_source(const char *text, size_t len, vocab *v)
{
    char *c = malloc(len + 1);
    char (*bases)[VOCAB_NAME_MAX + 1] = NULL;
    size_t cn = 0, bcap = 0, nb = 0;
    const char *p, *end;
    int rc = 0;

    memset(v, 0, sizeof *v);
    strcpy(v->chip, "5220");
    if (!c)
        return -2;
    /* Drop the leading // of each line (and the blanks before it) so commented-out arrays are found. */
    for (size_t i = 0; i < len;) {
        size_t j = i;
        while (j < len && (text[j] == ' ' || text[j] == '\t'))
            j++;
        if (j + 1 < len && text[j] == '/' && text[j + 1] == '/')
            i = j + 2;
        while (i < len && text[i] != '\n')
            c[cn++] = text[i++];
        if (i < len)
            c[cn++] = text[i++];
    }
    c[cn] = '\0';
    p = c;
    end = c + cn;
    while (p < end) {
        char arr[128], word[VOCAB_NAME_MAX + 1], full[VOCAB_NAME_MAX + 1];
        const char *b0, *b1, *m;
        uint8_t *data;
        uint32_t dl;
        int seen = 0, r;

        if (*p != 'u' || (p > c && isword((unsigned char)p[-1])) ||
            !(m = match_array(p, end, arr, sizeof arr, &b0, &b1))) {
            p++;
            continue;
        }
        p = m;
        vocab_word_name(arr, word, sizeof word);
        /* An array named sp or spN_ leaves no word name: skipped. */
        if (!word[0])
            continue;
        for (size_t i = 0; i < nb; i++)
            if (ieq(bases[i], word))
                seen++;
        strcpy(full, word);
        for (int k = seen + 1; k == 1 ? vocab_find(v, full) != NULL : 1; k++) {
            char suf[16];
            size_t sl, bl = strlen(word);
            if (k == 1)
                continue;
            sl = (size_t)snprintf(suf, sizeof suf, "_%d", k);
            if (bl + sl > VOCAB_NAME_MAX)
                bl = VOCAB_NAME_MAX - sl;
            memcpy(full, word, bl);
            strcpy(full + bl, suf);
            if (!vocab_find(v, full))
                break;
        }
        if ((r = body_bytes(b0, b1, &data, &dl)) != 0) {
            rc = r;
            break;
        }
        if (nb == bcap) {
            char (*grown)[VOCAB_NAME_MAX + 1] = realloc(bases, (bcap ? bcap * 2 : 64) * sizeof *grown);
            if (!grown) {
                free(data);
                rc = -2;
                break;
            }
            bases = grown;
            bcap = bcap ? bcap * 2 : 64;
        }
        strcpy(bases[nb++], word);
        r = vocab_add_word(v, full, data, dl);
        free(data);
        if (r != 0) {
            rc = -2;
            break;
        }
    }
    free(c);
    if (rc == 0 && v->n == 0)
        rc = -1;
    free(bases);
    if (rc != 0)
        vocab_free(v);
    return rc;
}

static void put32(uint8_t *p, uint32_t x)
{
    p[0] = (uint8_t)x;
    p[1] = (uint8_t)(x >> 8);
    p[2] = (uint8_t)(x >> 16);
    p[3] = (uint8_t)(x >> 24);
}

static uint32_t get32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

int vocab_save(const char *path, const vocab *v)
{
    char tmp[4096];
    FILE *f;
    uint8_t hdr[6], cnt[4], chip[4] = { 0 };
    int bad = 0;

    if (strlen(path) + 5 > sizeof tmp)
        return -1;
    snprintf(tmp, sizeof tmp, "%s.tmp", path);
    f = fopen(tmp, "wb");
    if (!f)
        return -1;
    memcpy(hdr, "JVOC", 4);
    hdr[4] = 1;
    hdr[5] = (uint8_t)strlen(v->name);
    bad |= fwrite(hdr, 1, 6, f) != 6;
    bad |= fwrite(v->name, 1, hdr[5], f) != hdr[5];
    for (int i = 0; i < 4 && v->chip[i]; i++)
        chip[i] = (uint8_t)v->chip[i];
    bad |= fwrite(chip, 1, 4, f) != 4;
    put32(cnt, v->n);
    bad |= fwrite(cnt, 1, 4, f) != 4;
    for (uint32_t i = 0; i < v->n && !bad; i++) {
        uint8_t nl = (uint8_t)strlen(v->w[i].name), dl[4];
        put32(dl, v->w[i].len);
        bad |= fwrite(&nl, 1, 1, f) != 1;
        bad |= fwrite(v->w[i].name, 1, nl, f) != nl;
        bad |= fwrite(dl, 1, 4, f) != 4;
        bad |= v->w[i].len && fwrite(v->w[i].data, 1, v->w[i].len, f) != v->w[i].len;
    }
    bad |= fclose(f) != 0;
    if (bad || rename(tmp, path) != 0) {
        remove(tmp);
        return -1;
    }
    return 0;
}

int vocab_load(const char *path, vocab *v)
{
    FILE *f = fopen(path, "rb");
    uint8_t *b;
    long sz;
    size_t pos, nl;
    uint32_t n;

    memset(v, 0, sizeof *v);
    if (!f)
        return -1;
    if (fseek(f, 0, SEEK_END) != 0 || (sz = ftell(f)) < 0 || (unsigned long)sz > VOCAB_FILE_MAX ||
        fseek(f, 0, SEEK_SET) != 0) {
        fclose(f);
        return -1;
    }
    b = malloc((size_t)sz + 1);
    if (!b || fread(b, 1, (size_t)sz, f) != (size_t)sz) {
        free(b);
        fclose(f);
        return -1;
    }
    fclose(f);
    if (sz < 14 || memcmp(b, "JVOC", 4) != 0 || b[4] != 1)
        goto bad;
    nl = b[5];
    if (nl > VOCAB_NAME_MAX || (size_t)sz < 6 + nl + 8)
        goto bad;
    memcpy(v->name, b + 6, nl);
    if (!vocab_name_ok(v->name))
        goto bad;
    memcpy(v->chip, b + 6 + nl, 4);
    n = get32(b + 10 + nl);
    pos = 14 + nl;
    if (n > ((size_t)sz - pos) / 5)
        goto bad;
    for (uint32_t i = 0; i < n; i++) {
        char name[VOCAB_NAME_MAX + 1] = { 0 };
        uint32_t dl;
        size_t wl;

        if (pos + 1 > (size_t)sz)
            goto bad;
        wl = b[pos++];
        if (wl < 1 || wl > VOCAB_NAME_MAX || pos + wl + 4 > (size_t)sz)
            goto bad;
        memcpy(name, b + pos, wl);
        pos += wl;
        dl = get32(b + pos);
        pos += 4;
        if (dl > (size_t)sz - pos)
            goto bad;
        if (vocab_add_word(v, name, b + pos, dl) != 0)
            goto bad;
        pos += dl;
    }
    if (pos != (size_t)sz || v->n != n)
        goto bad;
    free(b);
    return 0;
bad:
    free(b);
    vocab_free(v);
    return -1;
}
