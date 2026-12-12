/* SPDX-License-Identifier: MIT */
/* Copyright (c) 2026 Dan Gibson */
/* Joshua SPI file-transfer page layout and codes. Keep identical to jspi_proto.inc. */
#ifndef JSPI_PROTO_H
#define JSPI_PROTO_H

/* Page header, little-endian fields. Block follows at JS_HDR. */
#define JS_MAGIC "JOSHSPI1"
#define JS_HDR 32
#define JS_BLOCK_MAX 8160
/* Next to Pi. */
#define JS_OFF_SESSION 8
#define JS_OFF_STEP 10
#define JS_OFF_SEQ 11
#define JS_OFF_LEN 12
#define JS_OFF_FLEN 14
#define JS_OFF_BCRC 18
/* Pi to Next: echoed session, answered seq, answer. */
#define JS_OFF_ECHO 20
#define JS_OFF_ASEQ 22
#define JS_OFF_ANS 23
/* Next-side tick byte. */
#define JS_OFF_TICK 24
/* Header CRC over bytes 8 to 19. */
#define JS_OFF_HCRC 25

#define JS_STEP_HELLO 1
#define JS_STEP_NAME 2
#define JS_STEP_DATA 3
#define JS_STEP_END 4
#define JS_STEP_ABANDON 5

#define JS_ANS_GOOD 1
#define JS_ANS_FAILED 2

/* Result codes. */
#define JS_RC_OK 1
#define JS_RC_OPEN 0x20
#define JS_RC_READ 0x21
#define JS_RC_NOPAGE 0x30
#define JS_RC_HELLO 0x31
#define JS_RC_STEP 0x32
#define JS_RC_FAILED 0x33
#define JS_RC_ARGS 0x34
#define JS_RC_BREAK 0x40

/* Timeouts and intervals in milliseconds. */
#define JS_HELLO_MS 5000
#define JS_STEP_MS 10000
#define JS_TICK_MS 10
#define JS_ABANDON_MS 2000
#define JS_RELEASE_MS 5000

#endif
