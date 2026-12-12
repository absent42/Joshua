/* SPDX-License-Identifier: MIT */
/* Copyright (c) 2026 Dan Gibson */
/* Joshua speech library for z88dk with zsdcc.
   Build with next/lib/speech_z88dk.asm, for example:
     zcc +zxn -vn -clib=sdcc_iy -Inext/lib -Iprotocol game.c next/lib/speech_z88dk.asm -o game -create-app

   Call speech_start once, then speech_tick regularly with the milliseconds
   since the last call (20 from a 50 Hz frame interrupt, 17 at 60 Hz). The
   tick opens the link, reopens it when it is lost and sends what the other
   calls queue; none of it waits. A program with nothing to tick from uses
   speech_wait or speech_pump, which tick while they wait.

   Calls that return unsigned char return 0 for OK or a status code: JP_ST_*
   in protocol/joshua_proto.h. That is the result of queueing only; what the
   Pi answered is read with speech_error.

   speech_tick may interrupt any other call. The other calls must not
   interrupt each other. A program whose interrupt handler calls
   speech_tick must not call speech_pump or speech_wait. */
#ifndef SPEECH_H
#define SPEECH_H

#ifdef __SCCZ80
#error "speech.h needs zsdcc: build with -clib=sdcc_iy or -clib=sdcc_ix"
#endif

/* Link states: the low byte of speech_state. */
#define SP_OFF     0    /* not started, or closed */
#define SP_OPENING 1    /* the open sequence is running */
#define SP_UP      2    /* the link is up */
#define SP_WAIT    3    /* an open attempt failed; another follows */
#define SP_DOWN    4    /* given up; speech_start, speech_attach or speech_restart leaves it */

/* Library version, sent to the Pi in the HELLO. */
#define SP_LIB_MAJOR 0
#define SP_LIB_MINOR 6

/* speech_error_cmd for a status from the link rather than a request. */
#define SP_CMD_LINK 255

/* Flags: the high byte of speech_state. */
#define SP_F_WORK     1 /* something is still to be sent or answered */
#define SP_F_OWN      2 /* speech of this program has not finished playing */
#define SP_F_SPEAKING 4 /* the Pi is speaking, for any program */

/* Seconds without a request before the Pi end of the link exits, so that a
   reset program does not hold the Pi's console. */
#define SPEECH_IDLE_DEFAULT 10

/* Start, or start again. idle: 1..255 seconds, or 0 for no limit (not
   recommended). Keeps the UART speed a tool such as .p3 has set (NR 0x7F
   not 0xFF); otherwise sets 115200, 8N1, no flow control. */
void speech_start(unsigned char idle) __z88dk_fastcall;

/* As speech_start, but first tries a link another program left up with
   speech_leave: one HELLO, answered within 60 ms, and that link is used.
   Otherwise the usual open follows at once, except that a reply giving a
   protocol version other than 2 gives SP_DOWN with NOLINK. A kept link keeps
   the idle limit it was opened with; the library's heartbeat follows idle. */
void speech_attach(unsigned char idle) __z88dk_fastcall;

/* As speech_start, with the UART as the last speech_start or speech_attach
   left it; reads and writes no port. Valid only after one of them. May be
   called from the tick's handler in place of a tick, to leave SP_DOWN. */
void speech_restart(unsigned char idle) __z88dk_fastcall;

/* One step. ms: milliseconds since the last call, 0..255. */
void speech_tick(unsigned char ms) __z88dk_fastcall;

/* Add len bytes to the utterance being built. An utterance is 1..1024
   bytes in all. */
unsigned char speech_add(const void *p, unsigned int len) __z88dk_callee;

/* Add len bytes (0 allowed after speech_add) and end the utterance as text
   or as engine phoneme data. */
unsigned char speech_say(const char *text, unsigned int len) __z88dk_callee;
unsigned char speech_phoneme(const unsigned char *data, unsigned int len) __z88dk_callee;

/* Add len bytes and end the utterance as a piece of a stream of engine
   data, 1..1023 bytes in all; the first starts the stream. speech_phoneme
   ends the stream with its last piece (0 bytes allowed while a stream is
   open). After a lost piece the rest of the stream stores nothing and
   returns 0. */
unsigned char speech_more(const unsigned char *data, unsigned int len) __z88dk_callee;

/* List states: the low byte of speech_listed. */
#define SP_L_NONE    0  /* no list asked for */
#define SP_L_PENDING 1  /* asked for, not yet answered */
#define SP_L_READY   2  /* answered: the payload is in the buffer */
#define SP_L_FAIL    3  /* the Pi refused or the link was lost */

/* Ask for names of kind JP_LIST_*, starting at the name numbered index. buf
   is 255 bytes and must stay valid until speech_listed is no longer
   SP_L_PENDING. The tick writes the reply there: a more byte (0 or 1)
   followed by the names, one per NUL-terminated string. */
unsigned char speech_list(unsigned char kind, unsigned int index, unsigned char *buf) __z88dk_callee;

/* List state in the low byte, payload bytes in the buffer in the high byte
   (0 unless the state is SP_L_READY). */
unsigned int speech_listed(void);

/* Engine id: JP_ENG_*. */
unsigned char speech_select(unsigned char engine) __z88dk_fastcall;

/* Parameter id JP_PARAM_*, value 0..255. */
unsigned char speech_param(unsigned char id, unsigned char value) __z88dk_callee;

/* NUL-terminated voice name, 1..31 characters. */
unsigned char speech_voice(const char *name) __z88dk_fastcall;

/* Drop every utterance not yet answered and silence the Pi. */
unsigned char speech_stop(void);

/* Close the link once everything queued has been sent. */
unsigned char speech_close(void);

/* End without closing: the state is OFF at once and nothing is sent, so the
   link stays up for its idle limit for a program that calls speech_attach.
   Call it once speech_wait(0) has returned 0; anything still queued is
   dropped. */
void speech_leave(void);

/* 1: this session's settings become those every new session on the Pi
   starts with, for any program. 0: new sessions start from the Pi's
   configuration again. */
unsigned char speech_defaults(unsigned char store) __z88dk_fastcall;

/* Ask for a fresh speech_status. */
unsigned char speech_refresh(void);

/* Link state in the low byte, flags in the high byte. */
unsigned int speech_state(void);

/* The last status the Pi or the link reported since the previous call,
   or 0. */
unsigned char speech_error(void);

/* The command (JP_CMD_*) of the status the last speech_error returned, or
   SP_CMD_LINK. */
unsigned char speech_error_cmd(void);

/* Bytes speech_add can take now. */
unsigned int speech_room(void);

/* 6 bytes from the last open: protocol version, daemon major, minor,
   engines bitmap, queue slots, ROM features bitmap. */
const unsigned char *speech_hello(void);

/* 5 bytes of the last STATUS reply: state (0 idle, 1 speaking), queue
   used, queue free, engine id, done counter. A tick that takes a new reply
   rewrites them. */
const unsigned char *speech_status(void);

/* Ask for a MARK exchange as soon as the link is free, and return the 5
   bytes of the last MARK reply (zeros until one arrives): ticket of the
   job being heard, character position of its word (low, high, from 1),
   the word's length, and 1 while a job is heard (FF 00 00 00 00 when
   none is). A tick that takes a new reply rewrites them. A sixth byte
   follows: the ticket of this program's last utterance the Pi accepted. */
const unsigned char *speech_mark(void);

/* I2S audio from the Pi: 0 off, 1 on. The library turns it on when the
   link comes up. */
unsigned char speech_audio(unsigned char on) __z88dk_fastcall;

/* Tick every 4 milliseconds for ms milliseconds, 0 to 65532 (0 returns at once). */
void speech_pump(unsigned int ms) __z88dk_fastcall;

/* Tick until everything queued is sent (spoken = 0) or has also finished
   playing (spoken = 1). Returns early, with a status, when an open attempt
   fails. */
unsigned char speech_wait(unsigned char spoken) __z88dk_fastcall;

#endif
