/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * Vector line: cmd seq status payload_hex frame_hex kind valid
 *   status and payload_hex are "-" when absent; kind is req or rep.
 * Stream line: seq <kind> <frame_hex>...  prints one result per frame.
 *   kind esc is a request parser in escaped mode; its frames print as
 *   FRAME <cmd> <seq> <payload_hex>.
 * Encode line: enc <cmd> <seq> <payload_hex>  prints the escaped request.
 */
#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "frame.h"

#define MAXHEX 8192

static size_t unhex(const char *s, uint8_t *out)
{
    size_t n = 0;
    if (strcmp(s, "-") == 0)
        return 0;
    for (; s[0] && s[1]; s += 2) {
        char t[3] = { s[0], s[1], 0 };
        out[n++] = (uint8_t)strtoul(t, NULL, 16);
    }
    return n;
}

static const char *result_name(jp_result r)
{
    switch (r) {
    case JP_FRAME: return "FRAME";
    case JP_BAD_XOR: return "BAD_XOR";
    case JP_VIOLATION: return "VIOLATION";
    default: return "NEED_MORE";
    }
}

/* Feed bytes until the first non-NEED_MORE result. */
static jp_result first_result(jp_parser *p, const uint8_t *f, size_t n)
{
    for (size_t i = 0; i < n; i++) {
        jp_result r = jp_parser_feed(p, f[i]);
        if (r != JP_NEED_MORE)
            return r;
    }
    return JP_NEED_MORE;
}

static int check_vector(const char *line)
{
    static uint8_t payload[MAXHEX], frame[MAXHEX], enc[MAXHEX];
    static jp_parser p;
    static char sp[MAXHEX * 2 + 8], sf[MAXHEX * 2 + 8], status_s[16], kind[8];
    int cmd, seq, valid;

    if (sscanf(line, "%d %d %15s %16000s %16000s %7s %d", &cmd, &seq,
               status_s, sp, sf, kind, &valid) != 7)
        return 0;

    int rep = strcmp(kind, "rep") == 0;
    int has_status = strcmp(status_s, "-") != 0;
    int status = has_status ? atoi(status_s) : 0;
    size_t plen = unhex(sp, payload);
    size_t flen = unhex(sf, frame);

    jp_parser_init(&p, rep ? JP_SYNC_REP : JP_SYNC_REQ);
    jp_result r = first_result(&p, frame, flen);

    if (!valid) {
        jp_result want = (!rep && plen > JP_MAX_REQ_PAYLOAD) ? JP_VIOLATION
                                                              : JP_BAD_XOR;
        return r == want;
    }

    size_t n = rep ? jp_encode_rep(enc, (uint8_t)cmd, (uint8_t)seq,
                                   (uint8_t)status, payload, (uint8_t)plen)
                   : jp_encode_req(enc, (uint8_t)cmd, (uint8_t)seq, payload,
                                   (uint16_t)plen);
    if (n != flen || memcmp(enc, frame, flen) != 0)
        return 0;
    if (r != JP_FRAME)
        return 0;
    if (p.cmd != cmd || p.seq != seq || p.len != plen)
        return 0;
    if (rep && p.status != status)
        return 0;
    return memcmp(p.payload, payload, plen) == 0;
}

static void stream_line(const char *line)
{
    static uint8_t buf[MAXHEX];
    static jp_parser p;
    char kind[8];
    int off = 0;
    size_t n = 0;

    if (sscanf(line, "seq %7s %n", kind, &off) < 1 || off == 0)
        return;
    int esc = strcmp(kind, "esc") == 0;
    jp_parser_init(&p, strcmp(kind, "rep") == 0 ? JP_SYNC_REP : JP_SYNC_REQ);
    jp_parser_escaped(&p, esc);
    char *copy = strdup(line + off);
    for (char *t = strtok(copy, " \r\n"); t; t = strtok(NULL, " \r\n"))
        n += unhex(t, buf + n);
    free(copy);
    for (size_t i = 0; i < n; i++) {
        jp_result r = jp_parser_feed(&p, buf[i]);
        if (r == JP_NEED_MORE)
            continue;
        if (esc && r == JP_FRAME) {
            printf("FRAME %02x %02x", p.cmd, p.seq);
            for (size_t k = 0; k < p.len; k++)
                printf("%s%02x", k ? "" : " ", p.payload[k]);
            putchar(10);
        } else {
            puts(result_name(r));
        }
    }
}

static void enc_line(const char *line)
{
    static uint8_t payload[MAXHEX], out[2 * MAXHEX + 16];
    static char sp[MAXHEX * 2 + 8];
    int cmd, seq;

    if (sscanf(line, "enc %d %d %16000s", &cmd, &seq, sp) != 3)
        return;
    size_t plen = unhex(sp, payload);
    size_t n = jp_encode_req_esc(out, (uint8_t)cmd, (uint8_t)seq, payload, (uint16_t)plen);
    for (size_t i = 0; i < n; i++)
        printf("%02x", out[i]);
    putchar(10);
}

int main(void)
{
    static char line[MAXHEX * 4];
    int idx = 0;

    while (fgets(line, sizeof line, stdin)) {
        if (strncmp(line, "seq ", 4) == 0) {
            stream_line(line);
            continue;
        }
        if (strncmp(line, "enc ", 4) == 0) {
            enc_line(line);
            continue;
        }
        idx++;
        if (check_vector(line))
            puts("ok");
        else
            printf("fail %d\n", idx);
    }
    return 0;
}
