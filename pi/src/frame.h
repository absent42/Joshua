/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef JOSHUA_FRAME_H
#define JOSHUA_FRAME_H

#include <stddef.h>
#include <stdint.h>

#include "joshua_proto.h"

/* Returns len + 6. out must hold len + 6 bytes. */
size_t jp_encode_req(uint8_t *out, uint8_t cmd, uint8_t seq,
                     const uint8_t *p, uint16_t len);
/* 1 when b is escaped in a request on the UART. */
int jp_escaped(uint8_t b);
/* The request as sent on the UART. Returns its length; out must hold
   2 * (len + 5) + 1 bytes. */
size_t jp_encode_req_esc(uint8_t *out, uint8_t cmd, uint8_t seq,
                         const uint8_t *p, uint16_t len);
size_t jp_encode_rep(uint8_t *out, uint8_t cmd, uint8_t seq, uint8_t status,
                     const uint8_t *p, uint8_t len);

typedef enum { JP_NEED_MORE, JP_FRAME, JP_BAD_XOR, JP_VIOLATION } jp_result;

typedef struct {
    int kind; /* JP_SYNC_REQ or JP_SYNC_REP */
    uint8_t cmd, seq, status; /* status is valid for replies only */
    uint16_t len;
    uint8_t payload[JP_MAX_REQ_PAYLOAD];
    uint8_t in_esc; /* the byte last fed was the JP_ESC prefix */
    /* private state */
    uint8_t state;
    uint8_t xor_acc;
    uint16_t got;
    uint8_t escaped;
} jp_parser;

void jp_parser_init(jp_parser *p, int kind);
/* After jp_parser_init: on, bytes after SYNC are read as escaped, and a
   byte of the set met raw or a bad byte after JP_ESC is JP_VIOLATION. */
void jp_parser_escaped(jp_parser *p, int on);
jp_result jp_parser_feed(jp_parser *p, uint8_t byte);

#endif
