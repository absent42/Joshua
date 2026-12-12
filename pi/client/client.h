/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef JOSHUA_CLIENT_H
#define JOSHUA_CLIENT_H

#include <stddef.h>
#include <stdint.h>

/* Connect to the daemon socket (env JOSHUA_SOCK, default /run/joshua.sock).
 * Returns a file descriptor, or -1 with errno set (ENOENT or ECONNREFUSED: no daemon). */
int jc_connect(void);

/* Send one request and read its reply. Picks its own SEQ. rep must hold
 * JP_MAX_REP_PAYLOAD bytes. Returns 0 on a matching reply, -1 on a socket
 * failure, bad frame, CMD/SEQ mismatch or reply timeout (1000 ms for SPEAK,
 * PHONEME and PIECE, 500 ms otherwise). */
int jc_exchange(int fd, uint8_t cmd, const uint8_t *p, uint16_t len,
                uint8_t *status, uint8_t *rep, uint8_t *rep_len);

/* As jc_exchange, with the caller's SEQ and reply timeout. */
int jc_exchange_seq(int fd, uint8_t cmd, uint8_t seq, const uint8_t *p,
                    uint16_t len, uint8_t *status, uint8_t *rep,
                    uint8_t *rep_len, int timeout_ms);

/* joshua link: relay frames between stdin/stdout and the daemon socket.
 * Requests arrive escaped (frame.h). idle_s above 0: exit when that many
 * seconds pass after a reply with no frame begun.
 * Returns the exit code: 0 BYE, idle limit or EOF between frames, 1 daemon
 * unreachable, 2 protocol violation or EOF inside a frame. */
int jc_link(int idle_s);

/* Helpers shared with vocab_cmd.c. rom_fail prints "<step> <path>: <errno text>" and returns 1.
 * make_dirs creates a path and its parents. card_copy writes dir/fname under the card tree and
 * card_remove deletes it, both doing nothing when the card is not mounted; they return 0 or 1. */
int rom_fail(const char *step, const char *path);
int make_dirs(const char *path);
int card_copy(const char *dir, const char *fname, const uint8_t *data, size_t len);
int card_remove(const char *dir, const char *fname);

/* joshua vocab ...: argv after the word "vocab". */
int cmd_vocab(int argc, char **argv);

#endif
