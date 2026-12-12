/* SPDX-License-Identifier: MIT */
/* Copyright (c) 2026 Dan Gibson */
/* Joshua wire protocol constants. Keep identical to joshua_proto.inc. */
#ifndef JOSHUA_PROTO_H
#define JOSHUA_PROTO_H

#define JP_SYNC_REQ 0xAA
#define JP_SYNC_REP 0xA5
#define JP_MAX_REQ_PAYLOAD 1024
#define JP_MAX_REP_PAYLOAD 255
#define JP_PROTO_VERSION 2
#define JP_QUEUE_SLOTS 16
/* HELLO reply payload length, the same in every protocol version: the Next finds the HELLO by it. */
#define JP_HELLO_LEN 6
/* HELLO request payload: protocol, client kind, version major, minor. These
   4 bytes are the same in every protocol version. */
#define JP_HELLO_REQ_LEN 4
/* HELLO request byte 1: the kind of client. */
#define JP_CLIENT_LIB 0
#define JP_CLIENT_LINK 1
#define JP_CLIENT_TOOL 2
#define JP_CLIENT_CURRAH 3
#define JP_CLIENT_OTHER 255
/* Requests on the UART: a byte below 0x20, 0x7F or one of
   " $ & ' ( ) ; < > \ ` | } goes as JP_ESC then the byte XOR JP_ESC_XOR. */
#define JP_ESC 0x7D
#define JP_ESC_XOR 0x80
/* joshua link: seconds without a request before it exits; 0 is no limit. */
#define JP_LINK_IDLE_DEFAULT 10

#define JP_CMD_HELLO 0x00
#define JP_CMD_SELECT 0x01
#define JP_CMD_PARAM 0x02
#define JP_CMD_SPEAK 0x03
#define JP_CMD_PHONEME 0x04
#define JP_CMD_STOP 0x05
#define JP_CMD_STATUS 0x06
#define JP_CMD_BYE 0x07
#define JP_CMD_VOICE 0x08
#define JP_CMD_ROMS 0x09
#define JP_CMD_CURRAH 0x0A
#define JP_CMD_APPEND 0x0B
#define JP_CMD_LIST 0x0C
#define JP_CMD_DEFAULTS 0x0D
#define JP_CMD_MARK 0x0E
#define JP_CMD_PIECE 0x0F

/* LIST request byte 0: the kind of name. */
#define JP_LIST_VOICES 0x00
#define JP_LIST_VARIANTS 0x01
#define JP_LIST_WORDS 0x02

/* PIECE request byte 0: the flags. FIRST starts a stream, LAST ends it; other bits are 0. */
#define JP_PIECE_FIRST 0x01
#define JP_PIECE_LAST 0x02
/* Most data bytes in one PIECE request. */
#define JP_PIECE_MAX 1023

/* CURRAH request byte 0: the form. PARSE is followed by 1 to 1023 characters, KEY by a key code. */
#define JP_CURRAH_PARSE 0x00
#define JP_CURRAH_KEY 0x01
/* CURRAH reply byte 0: the outcome. BAD is followed by the offset of the character, low byte first. */
#define JP_CURRAH_OK 0x00
#define JP_CURRAH_BAD 0x01
#define JP_CURRAH_LONG 0x02
/* Most bytes in a CURRAH OK reply. */
#define JP_CURRAH_MAX 249

/* HELLO byte 5 and ROMS reply: speech ROMs the daemon holds. */
#define JP_ROM_CTS256A 0x01
#define JP_ROM_AL2 0x02
#define JP_ROM_012 0x08
#define JP_ROM_CURRAH 0x10

#define JP_ST_OK 0x00
#define JP_ST_AUDIOLATE 0xF6
#define JP_ST_AUDIOERR 0xF7
#define JP_ST_NOROM 0xF8
#define JP_ST_NODAEMON 0xF9
#define JP_ST_AUDIOBUSY 0xFA
#define JP_ST_NOENGINE 0xFB
#define JP_ST_BADFRAME 0xFC
#define JP_ST_FULL 0xFD
#define JP_ST_INVALID 0xFE

/* Local library codes, never sent on the wire. */
#define JP_ST_TIMEOUT 0xF0
#define JP_ST_NOLINK 0xF1
#define JP_ST_NOROOM 0xF2
#define JP_ST_SPEED 0xF3

#define JP_ENG_ESPEAK 0
#define JP_ENG_PICO 1
/* 2 unassigned */
#define JP_ENG_SP0256 3
#define JP_ENG_TMS5220 4

#define JP_PARAM_RESET 0
#define JP_PARAM_PITCH 1
#define JP_PARAM_SPEED 2
/* 3 and 4 unassigned */
#define JP_PARAM_VOLUME 5
#define JP_PARAM_COUNT 6
#define JP_VOICE_MAX 31

#endif
