/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "frame.h"

#include <string.h>

static uint8_t xor_bytes(const uint8_t *b, size_t n)
{
    uint8_t x = 0;
    while (n--)
        x ^= *b++;
    return x;
}

size_t jp_encode_req(uint8_t *out, uint8_t cmd, uint8_t seq,
                     const uint8_t *p, uint16_t len)
{
    out[0] = JP_SYNC_REQ;
    out[1] = cmd;
    out[2] = seq;
    out[3] = (uint8_t)(len & 0xFF);
    out[4] = (uint8_t)(len >> 8);
    if (len)
        memcpy(out + 5, p, len);
    out[5 + len] = xor_bytes(out + 1, 4 + (size_t)len);
    return (size_t)len + 6;
}

int jp_escaped(uint8_t b)
{
    return b < 0x20 || b == 0x7F || (b < 0x80 && strchr("\"$&'();<>\\`|}", b) != NULL);
}

size_t jp_encode_req_esc(uint8_t *out, uint8_t cmd, uint8_t seq,
                         const uint8_t *p, uint16_t len)
{
    const uint8_t hdr[4] = { cmd, seq, (uint8_t)(len & 0xFF), (uint8_t)(len >> 8) };
    uint8_t x = xor_bytes(hdr, 4) ^ xor_bytes(p, len);
    size_t n = 0;

    out[n++] = JP_SYNC_REQ;
    for (size_t i = 0; i < 5 + (size_t)len; i++) {
        uint8_t b = i < 4 ? hdr[i] : i < 4 + (size_t)len ? p[i - 4] : x;
        if (jp_escaped(b)) {
            out[n++] = JP_ESC;
            b ^= JP_ESC_XOR;
        }
        out[n++] = b;
    }
    return n;
}

size_t jp_encode_rep(uint8_t *out, uint8_t cmd, uint8_t seq, uint8_t status,
                     const uint8_t *p, uint8_t len)
{
    out[0] = JP_SYNC_REP;
    out[1] = cmd;
    out[2] = seq;
    out[3] = status;
    out[4] = len;
    if (len)
        memcpy(out + 5, p, len);
    out[5 + len] = xor_bytes(out + 1, 4 + (size_t)len);
    return (size_t)len + 6;
}

enum { S_SYNC, S_CMD, S_SEQ, S_STATUS, S_LEN_LO, S_LEN_HI, S_PAYLOAD, S_XOR };

void jp_parser_init(jp_parser *p, int kind)
{
    p->kind = kind;
    p->cmd = p->seq = p->status = 0;
    p->len = 0;
    p->state = S_SYNC;
    p->xor_acc = 0;
    p->got = 0;
    p->in_esc = 0;
    p->escaped = 0;
}

void jp_parser_escaped(jp_parser *p, int on)
{
    p->escaped = (uint8_t)(on != 0);
}

/* State after the header is complete. */
static uint8_t after_header(const jp_parser *p)
{
    return p->len ? S_PAYLOAD : S_XOR;
}

jp_result jp_parser_feed(jp_parser *p, uint8_t b)
{
    int req = (p->kind == JP_SYNC_REQ);

    if (p->escaped && p->state != S_SYNC) {
        if (p->in_esc) {
            p->in_esc = 0;
            b ^= JP_ESC_XOR;
            if (b >= 0x80 || !jp_escaped(b)) {
                p->state = S_SYNC;
                return JP_VIOLATION;
            }
        } else if (b == JP_ESC) {
            p->in_esc = 1;
            return JP_NEED_MORE;
        } else if (jp_escaped(b)) {
            p->state = S_SYNC;
            return JP_VIOLATION;
        }
    }
    switch (p->state) {
    case S_SYNC:
        if (b != (uint8_t)p->kind)
            return JP_VIOLATION;
        p->xor_acc = 0;
        p->got = 0;
        p->len = 0;
        p->state = S_CMD;
        return JP_NEED_MORE;
    case S_CMD:
        p->cmd = b;
        p->xor_acc ^= b;
        p->state = S_SEQ;
        return JP_NEED_MORE;
    case S_SEQ:
        p->seq = b;
        p->xor_acc ^= b;
        p->state = req ? S_LEN_LO : S_STATUS;
        return JP_NEED_MORE;
    case S_STATUS:
        p->status = b;
        p->xor_acc ^= b;
        p->state = S_LEN_LO;
        return JP_NEED_MORE;
    case S_LEN_LO:
        p->len = b;
        p->xor_acc ^= b;
        if (req) {
            p->state = S_LEN_HI;
        } else {
            p->state = after_header(p);
        }
        return JP_NEED_MORE;
    case S_LEN_HI:
        p->len |= (uint16_t)b << 8;
        p->xor_acc ^= b;
        if (p->len > JP_MAX_REQ_PAYLOAD) {
            p->state = S_SYNC;
            return JP_VIOLATION;
        }
        p->state = after_header(p);
        return JP_NEED_MORE;
    case S_PAYLOAD:
        p->payload[p->got++] = b;
        p->xor_acc ^= b;
        if (p->got == p->len)
            p->state = S_XOR;
        return JP_NEED_MORE;
    default: /* S_XOR */
        p->state = S_SYNC;
        return b == p->xor_acc ? JP_FRAME : JP_BAD_XOR;
    }
}
