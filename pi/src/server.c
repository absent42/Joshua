/* SPDX-License-Identifier: GPL-3.0-or-later */
#define _POSIX_C_SOURCE 200809L
#include "server.h"

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#include "audio.h"
#include "currah.h"
#include "engine.h"
#include "frame.h"
#include "queue.h"
#include "roms.h"
#include "session.h"
#include "synth.h"
#include "times.h"
#include "vocabs.h"
#ifdef JOSHUA_TEST
#include "test_cmd.h"
#endif

#define MAX_CLIENTS 32
#define READ_CHUNK 256
/* Replies from one READ_CHUNK read: at most READ_CHUNK / 6 + 1 frames of
   up to JP_MAX_REP_PAYLOAD + 6 bytes each. Input is not read while output
   is pending, so this bounds the buffer. */
#define OUT_CAP ((READ_CHUNK / 6 + 1) * (JP_MAX_REP_PAYLOAD + 6))
/* A SPEAK / PHONEME / PIECE held for an audio open is answered within this. */
#define OPEN_LIMIT_MS 750
/* accept is not retried for this long after running out of descriptors. */
#define ACCEPT_BACKOFF_MS 100
/* do_speak result: the reply is held, not sent now. */
#define ST_HELD 0x100

/* A connection's PIECE stream. */
enum {
    STREAM_NONE,    /* a continuing piece is INVALID */
    STREAM_OPEN,    /* a continuing piece plays on, with the stream's engine and voice */
    STREAM_STOPPED, /* STOP came: a continuing piece is queued and plays nothing */
};

typedef struct {
    int fd;
    int dead;
    int closing; /* BYE answered: close once the reply is written */
    int held;    /* a SPEAK / PHONEME / PIECE reply waits on an audio open; input is not parsed */
    size_t out_len;
    size_t in_off, in_len; /* bytes read and not yet parsed */
    jp_parser parser;
    session sess;
    uint16_t pend_len; /* APPEND bytes waiting for a SPEAK / PHONEME / PIECE */
    /* The PIECE stream, kept out of sess for the same reason. Its engine and
       voice are those of its first piece. */
    uint8_t stream;    /* STREAM_ */
    uint8_t stream_engine;
    uint32_t stream_id;
    char stream_voice[JP_VOICE_MAX + 1];
    uint8_t pend[JP_MAX_REQ_PAYLOAD];
    uint8_t in[READ_CHUNK];
    uint8_t out[OUT_CAP];
} client;

/* A request waiting on the audio open. A held client is not parsed, so
   each client has at most one. */
typedef struct {
    client *c;
    uint8_t cmd, seq;
    int stopped;   /* a STOP arrived while parked: on OK the job plays nothing */
    int64_t since; /* ms */
    job j;
} parked_req;

static config *cfg;
static const char *cfg_path;
/* DEFAULTS 1: the session new clients start from, until DEFAULTS 0. */
static session tmpl;
static int tmpl_stored;
/* Clients logged since the daemon started: HELLO request bytes 0 to 3. */
#define SEEN_MAX 16
static uint8_t seen[SEEN_MAX][JP_HELLO_REQ_LEN];
static int n_seen;
static int sig_pipe[2] = { -1, -1 };
static volatile sig_atomic_t sig_stop, sig_reload;
static client *clients[MAX_CLIENTS];
static parked_req parked[MAX_CLIENTS];
static int n_parked;
static int open_fd = -1; /* read end of the pending open's result pipe */
static uint32_t last_stream_id; /* the last given to a first piece; 0 is never given */
static job new_job;             /* the job do_speak built last */
static int64_t accept_at; /* ms; the listener is not polled before this */

static int64_t now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

/* ---- listener ---- */

int server_init(config *c, const char *conf_path)
{
    cfg = c;
    cfg_path = conf_path;
    if (pipe(sig_pipe))
        return -1;
    for (int i = 0; i < 2; i++) {
        fcntl(sig_pipe[i], F_SETFD, FD_CLOEXEC);
        fcntl(sig_pipe[i], F_SETFL, O_NONBLOCK);
    }
    return 0;
}

static void wake_from_signal(void)
{
    int e = errno;
    if (write(sig_pipe[1], "x", 1) < 0) {
        /* pipe full: the loop is already woken */
    }
    errno = e;
}

void server_stop_from_signal(void)
{
    sig_stop = 1;
    wake_from_signal();
}

void server_reload_from_signal(void)
{
    sig_reload = 1;
    wake_from_signal();
}

static void reload_config(void)
{
    static config n;
    if (config_load(&n, cfg_path)) {
        fprintf(stderr, "joshuad: config reload failed, settings unchanged\n");
        return;
    }
    *cfg = n; /* read on this thread only; the audio thread keeps a copy */
    roms_scan(cfg->rom_dir);
    vocabs_rescan(cfg->vocab_dir);
    vocabs_set_default(cfg->tms_vocab);
    audio_set_config(&n);
    times_set(n.log_times);
    fprintf(stderr, "joshuad: config reloaded\n");
}

static int set_nonblock(int fd)
{
    int fl = fcntl(fd, F_GETFL);
    if (fl < 0 || fcntl(fd, F_SETFL, fl | O_NONBLOCK) < 0)
        return -1;
    return fcntl(fd, F_SETFD, FD_CLOEXEC);
}

int server_listen(const char *path)
{
    struct sockaddr_un a;
    struct stat st;
    int fd;

    memset(&a, 0, sizeof a);
    a.sun_family = AF_UNIX;
    if (strlen(path) >= sizeof a.sun_path) {
        fprintf(stderr, "joshuad: socket path too long: %s\n", path);
        return -1;
    }
    strcpy(a.sun_path, path);

    if (lstat(path, &st) == 0) {
        if (!S_ISSOCK(st.st_mode)) {
            fprintf(stderr, "joshuad: %s exists and is not a socket\n", path);
            return -1;
        }
        fd = socket(AF_UNIX, SOCK_STREAM, 0);
        if (fd < 0)
            return -1;
        if (connect(fd, (struct sockaddr *)&a, sizeof a) == 0) {
            close(fd);
            fprintf(stderr, "joshuad: another daemon is listening on %s\n", path);
            return -1;
        }
        int e = errno;
        close(fd);
        if (e != ECONNREFUSED) {
            fprintf(stderr, "joshuad: %s: %s\n", path, strerror(e));
            return -1;
        }
        if (unlink(path)) {
            fprintf(stderr, "joshuad: cannot remove stale %s: %s\n", path, strerror(errno));
            return -1;
        }
        fprintf(stderr, "joshuad: removed stale socket %s\n", path);
    }

    fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0 || bind(fd, (struct sockaddr *)&a, sizeof a) || listen(fd, 8) ||
        set_nonblock(fd)) {
        fprintf(stderr, "joshuad: %s: %s\n", path, strerror(errno));
        if (fd >= 0)
            close(fd);
        return -1;
    }
    return fd;
}

/* ---- clients ---- */

static void accept_clients(int lfd)
{
    for (;;) {
        int fd = accept(lfd, NULL, NULL);
        if (fd < 0) {
            /* Out of descriptors: the connection stays pending, so back off
               rather than spin on a listener that stays readable. */
            if (errno == EMFILE || errno == ENFILE)
                accept_at = now_ms() + ACCEPT_BACKOFF_MS;
            return; /* EAGAIN, or a transient error retried on the next poll */
        }
        int slot = -1;
        for (int i = 0; i < MAX_CLIENTS; i++)
            if (!clients[i]) {
                slot = i;
                break;
            }
        client *c = slot < 0 ? NULL : malloc(sizeof *c);
        if (!c || set_nonblock(fd)) {
            fprintf(stderr, "joshuad: refusing client\n");
            free(c);
            close(fd);
            continue;
        }
        c->fd = fd;
        c->dead = c->closing = c->held = 0;
        c->out_len = c->in_off = c->in_len = 0;
        c->pend_len = 0;
        c->stream = STREAM_NONE;
        jp_parser_init(&c->parser, JP_SYNC_REQ);
        if (tmpl_stored)
            c->sess = tmpl;
        else
            session_init(&c->sess, cfg);
        clients[slot] = c;
    }
}

static void drop_client(int i)
{
    for (int k = 0; k < n_parked;) {
        if (parked[k].c == clients[i]) {
            n_parked--;
            memmove(&parked[k], &parked[k + 1], (size_t)(n_parked - k) * sizeof *parked);
        } else {
            k++;
        }
    }
    close(clients[i]->fd);
    free(clients[i]);
    clients[i] = NULL;
}

static void flush_out(client *c)
{
    size_t off = 0;
    while (off < c->out_len) {
        ssize_t n = write(c->fd, c->out + off, c->out_len - off);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            if (errno != EAGAIN && errno != EWOULDBLOCK)
                c->dead = 1;
            break;
        }
        off += (size_t)n;
    }
    memmove(c->out, c->out + off, c->out_len - off);
    c->out_len -= off;
    if (c->closing && !c->out_len)
        c->dead = 1;
}

static void reply_to(client *c, uint8_t cmd, uint8_t seq, uint8_t status,
                     const uint8_t *p, uint8_t len)
{
    if (c->out_len + (size_t)len + 6 > sizeof c->out) {
        c->dead = 1;
        return;
    }
    c->out_len += jp_encode_rep(c->out + c->out_len, cmd, seq, status, p, len);
}

static void reply(client *c, uint8_t status, const uint8_t *p, uint8_t len)
{
    reply_to(c, c->parser.cmd, c->parser.seq, status, p, len);
}

/* Bytes 0x20..0x7E and well-formed UTF-8 sequences only; C1 controls (U+0080..U+009F) are refused. */
static int text_ok(const uint8_t *p, size_t n)
{
    size_t i = 0;
    while (i < n) {
        uint8_t b = p[i];
        if (b >= 0x20 && b <= 0x7E) {
            i++;
            continue;
        }
        size_t need;
        uint32_t cp, min;
        if ((b & 0xE0) == 0xC0) {
            need = 1; cp = b & 0x1F; min = 0x80;
        } else if ((b & 0xF0) == 0xE0) {
            need = 2; cp = b & 0x0F; min = 0x800;
        } else if ((b & 0xF8) == 0xF0) {
            need = 3; cp = b & 0x07; min = 0x10000;
        } else {
            return 0; /* control byte, DEL, stray continuation or bad lead */
        }
        if (n - i - 1 < need)
            return 0;
        for (size_t k = 1; k <= need; k++) {
            uint8_t cb = p[i + k];
            if ((cb & 0xC0) != 0x80)
                return 0;
            cp = (cp << 6) | (cb & 0x3F);
        }
        if (cp < min || cp > 0x10FFFF || (cp >= 0xD800 && cp <= 0xDFFF))
            return 0;
        if (cp >= 0x80 && cp <= 0x9F)
            return 0;
        i += need + 1;
    }
    return 1;
}

static uint8_t do_select(client *c)
{
    if (c->parser.len != 1 || !engine_id_valid(c->parser.payload[0]))
        return JP_ST_INVALID;
    if (!engine_get(c->parser.payload[0]))
        return JP_ST_NOENGINE;
    c->sess.engine = c->parser.payload[0];
    c->pend_len = 0;
    return JP_ST_OK;
}

/* Payload: offset (2 bytes, low first), then the bytes to place there. The
   pending length becomes offset + count. */
static uint8_t do_append(client *c)
{
    const uint8_t *p = c->parser.payload;
    uint16_t len = c->parser.len;
    if (len < 2)
        return JP_ST_INVALID;
    size_t off = p[0] | (size_t)p[1] << 8, n = (size_t)len - 2;
    if (off > c->pend_len || off + n > JP_MAX_REQ_PAYLOAD)
        return JP_ST_INVALID;
    memcpy(c->pend + off, p + 2, n);
    c->pend_len = (uint16_t)(off + n);
    return JP_ST_OK;
}

/* Whether a SPEAK / PHONEME / PIECE answered st leaves the pending bytes, and
   the PIECE stream state, for a retry. */
static int keeps_pending(uint8_t st)
{
    return st == JP_ST_FULL || st == JP_ST_AUDIOBUSY || st == JP_ST_AUDIOLATE;
}

static uint8_t do_param(client *c)
{
    if (c->parser.len != 2)
        return JP_ST_INVALID;
    const speech_engine *e = engine_get(c->sess.engine);
    if (!e)
        return JP_ST_NOENGINE;
    uint8_t id = c->parser.payload[0], v = c->parser.payload[1];
    if (id == JP_PARAM_RESET) {
        session_reset_params(&c->sess, e);
        return JP_ST_OK;
    }
    if (id >= JP_PARAM_COUNT || !e->check_param || e->check_param(id, v))
        return JP_ST_INVALID;
    c->sess.per_engine[c->sess.engine].param[id] = v;
    if (e->clock_params && (id == JP_PARAM_PITCH || id == JP_PARAM_SPEED))
        c->sess.per_engine[c->sess.engine].param[JP_PARAM_PITCH] =
            c->sess.per_engine[c->sess.engine].param[JP_PARAM_SPEED] = v;
    return JP_ST_OK;
}

static uint8_t do_voice(client *c)
{
    uint16_t n = c->parser.len;
    if (n < 1 || n > JP_VOICE_MAX)
        return JP_ST_INVALID;
    char name[JP_VOICE_MAX + 1];
    for (uint16_t i = 0; i < n; i++) {
        uint8_t b = c->parser.payload[i];
        if (b < 0x20 || b > 0x7E)
            return JP_ST_INVALID;
        name[i] = (char)b;
    }
    name[n] = '\0';
    const speech_engine *e = engine_get(c->sess.engine);
    if (!e)
        return JP_ST_NOENGINE;
    if (!e->check_voice)
        return JP_ST_INVALID;
    int vr = e->check_voice(name);
    if (vr > 0)
        return (uint8_t)vr;
    if (vr)
        return JP_ST_INVALID;
    memcpy(c->sess.per_engine[c->sess.engine].voice, name, (size_t)n + 1);
    return JP_ST_OK;
}

/* CURRAH: parses text or looks up a key with the Currah ROM tables; speaks nothing. */
static uint8_t do_currah(client *c, uint8_t *p, uint8_t *n)
{
    static uint8_t rom[ROM_MAX_SIZE];
    const uint8_t *q = c->parser.payload;
    uint16_t len = c->parser.len;
    size_t bad_at = 0;
    int r;

    if (!len || (q[0] == JP_CURRAH_PARSE ? len < 2 : q[0] != JP_CURRAH_KEY || len != 2))
        return JP_ST_INVALID;
    if (roms_copy(ROM_CURRAH, rom, sizeof rom) != CURRAH_ROM_LEN)
        return JP_ST_NOROM;
    if (q[0] == JP_CURRAH_KEY)
        r = currah_key(rom, q[1], p + 1, JP_CURRAH_MAX);
    else
        r = currah_parse_at(rom, q + 1, (size_t)len - 1, p + 1, JP_CURRAH_MAX, &bad_at);
    if (r >= 0) {
        p[0] = JP_CURRAH_OK;
        *n = (uint8_t)(1 + r);
    } else if (r == -1 && q[0] == JP_CURRAH_PARSE) {
        p[0] = JP_CURRAH_BAD;
        p[1] = (uint8_t)bad_at;
        p[2] = (uint8_t)(bad_at >> 8);
        *n = 3;
    } else {
        p[0] = JP_CURRAH_LONG;
        *n = 1;
    }
    return JP_ST_OK;
}

/* Opens a result pipe and asks the audio thread to open the device. */
static int request_open(void)
{
    int p[2];
    if (pipe(p)) {
        fprintf(stderr, "joshuad: pipe: %s\n", strerror(errno));
        return -1;
    }
    fcntl(p[0], F_SETFD, FD_CLOEXEC);
    fcntl(p[1], F_SETFD, FD_CLOEXEC);
    open_fd = p[0];
    audio_request_open(p[1]);
    return 0;
}

/* Holds the request until the pending open, started here if none is, returns. */
static int park(client *c, const job *j)
{
    if (open_fd < 0 && request_open())
        return JP_ST_AUDIOERR;
    parked_req *p = &parked[n_parked++];
    p->c = c;
    p->cmd = c->parser.cmd;
    p->seq = c->parser.seq;
    p->stopped = 0;
    p->since = now_ms();
    p->j = *j;
    c->held = 1;
    return ST_HELD;
}

/* Speaks the pending bytes followed by the payload: SPEAK, PHONEME or
   PIECE (cmd). A status, or ST_HELD when the reply waits on an audio open.
   On OK, new_job holds the job's piece flags and stream id. */
static int do_speak(client *c, uint8_t cmd, uint8_t *ticket)
{
    static uint8_t whole[JP_MAX_REQ_PAYLOAD];
    job *j = &new_job;
    int is_piece = cmd == JP_CMD_PIECE, is_phoneme = cmd != JP_CMD_SPEAK;
    size_t total = (size_t)c->pend_len + c->parser.len;
    /* A piece's flags are its utterance's first byte. */
    uint8_t flags = !is_piece || !total ? JP_PIECE_FIRST
                    : c->pend_len ? c->pend[0] : c->parser.payload[0];
    int req = !is_piece ? is_phoneme
              : flags & JP_PIECE_FIRST ? ENGINE_REQ_FIRST_PIECE : ENGINE_REQ_MORE_PIECE;
    const speech_engine *e = engine_get(c->sess.engine);
    /* No job from an earlier request is left for piece_answered. */
    j->piece = 0;
    j->stream_id = 0;
    j->stopped = 0;
    if (!e)
        return JP_ST_NOENGINE;
    const speech_settings *s = &c->sess.per_engine[c->sess.engine];
    if (e->check_request) {
        uint8_t st = e->check_request(s, req, NULL, 0);
        if (st != JP_ST_OK)
            return st;
    }
    if (!is_phoneme && !e->speak_text)
        return e->text_status ? e->text_status : JP_ST_INVALID;
    if (is_piece ? !e->speak_piece : is_phoneme && !e->speak_phonemes)
        return JP_ST_INVALID;
    if (!total || total > JP_MAX_REQ_PAYLOAD)
        return JP_ST_INVALID;
    memcpy(whole, c->pend, c->pend_len);
    memcpy(whole + c->pend_len, c->parser.payload, c->parser.len);
    const uint8_t *data = whole + is_piece;
    size_t len = total - (size_t)is_piece;
    /* Pieces: no other flag bits; no data only in a last piece that is not first. */
    if (is_piece && ((flags & ~(JP_PIECE_FIRST | JP_PIECE_LAST)) ||
                     (!len && flags != JP_PIECE_LAST)))
        return JP_ST_INVALID;
    if (!is_phoneme && !text_ok(data, len))
        return JP_ST_INVALID;
    if (!len) {
        /* An empty last piece: no data to check. */
    } else if (e->check_request) {
        uint8_t st = e->check_request(s, req, data, len);
        if (st != JP_ST_OK)
            return st;
    } else if (is_phoneme && e->check_phonemes && e->check_phonemes(data, len)) {
        return JP_ST_INVALID;
    }
    j->piece = is_piece ? (uint8_t)(flags | QUEUE_PIECE) : 0;
    if (is_piece && !(flags & JP_PIECE_FIRST)) {
        if (c->stream == STREAM_NONE)
            return JP_ST_INVALID;
        j->stream_id = c->stream_id;
        /* Stopped: queued as usual; STOP dropped the engine's held stream,
           so the piece plays nothing and is counted done in its turn. */
        if (c->stream == STREAM_OPEN &&
            (c->sess.engine != c->stream_engine || strcmp(s->voice, c->stream_voice)))
            return JP_ST_INVALID;
    }
    if (queue_used() >= JP_QUEUE_SLOTS)
        return JP_ST_FULL;
    if (is_piece && (flags & JP_PIECE_FIRST)) {
        if (!++last_stream_id)
            ++last_stream_id;
        j->stream_id = last_stream_id;
    } else if (!is_piece) {
        j->stream_id = 0;
    }
    j->engine = c->sess.engine;
    j->is_phoneme = (uint8_t)is_phoneme;
    j->req_ms = times_now();
    j->s = *s;
    j->len = (uint16_t)len;
    memcpy(j->data, data, len);
    /* Behind parked requests, so jobs are pushed in arrival order. */
    if (!n_parked) {
        int r = audio_push_if_open(j, ticket);
        if (r <= 0)
            return r ? JP_ST_FULL : JP_ST_OK;
    }
    return park(c, j);
}

/* A PIECE answered st (j: its job; stopped: a STOP came while it was
   parked) sets the session's stream state. */
static void piece_answered(client *c, const job *j, uint8_t st, int stopped)
{
    if (keeps_pending(st))
        return;
    if (st != JP_ST_OK || (j->piece & JP_PIECE_LAST)) {
        c->stream = STREAM_NONE;
    } else if (j->piece & JP_PIECE_FIRST) {
        c->stream = stopped ? STREAM_STOPPED : STREAM_OPEN;
        c->stream_id = j->stream_id;
        c->stream_engine = j->engine;
        memcpy(c->stream_voice, j->s.voice, sizeof c->stream_voice);
    } else if (stopped) {
        c->stream = STREAM_STOPPED;
    }
}

/* Log a client's HELLO bytes the first time they are seen, for the first
   SEEN_MAX distinct clients since the daemon started. */
static void note_client(const uint8_t *h)
{
    for (int i = 0; i < n_seen; i++)
        if (!memcmp(seen[i], h, JP_HELLO_REQ_LEN))
            return;
    if (n_seen == SEEN_MAX)
        return;
    memcpy(seen[n_seen++], h, JP_HELLO_REQ_LEN);
    fprintf(stderr, "joshuad: client kind %u protocol %u version %u.%u\n", h[1], h[0], h[2], h[3]);
}

static void handle_request(client *c)
{
    uint8_t p[JP_MAX_REP_PAYLOAD];
    uint8_t n = 0, st = JP_ST_INVALID;
    uint16_t len = c->parser.len;

    switch (c->parser.cmd) {
    case JP_CMD_HELLO:
        if (len < JP_HELLO_REQ_LEN)
            break;
        note_client(c->parser.payload);
        /* The session's version: the lower of the client's and the highest,
           or the lowest when that is above the client's. This daemon's lowest
           and highest are both JP_PROTO_VERSION. */
        p[0] = JP_PROTO_VERSION;
        p[1] = JOSHUA_VERSION_MAJOR;
        p[2] = JOSHUA_VERSION_MINOR;
        p[3] = engines_bitmap();
        p[4] = JP_QUEUE_SLOTS;
        p[5] = roms_features();
        n = 6;
        st = JP_ST_OK;
        break;
    case JP_CMD_ROMS:
        if (len)
            break;
        roms_scan(cfg->rom_dir);
        vocabs_rescan(cfg->vocab_dir);
        p[0] = roms_features();
        n = 1;
        st = JP_ST_OK;
        break;
    case JP_CMD_SELECT:
        st = do_select(c);
        break;
    case JP_CMD_PARAM:
        st = do_param(c);
        break;
    case JP_CMD_VOICE:
        st = do_voice(c);
        break;
    case JP_CMD_CURRAH:
        st = do_currah(c, p, &n);
        break;
    case JP_CMD_APPEND:
        st = do_append(c);
        break;
    case JP_CMD_LIST: {
        const speech_engine *e = engine_get(c->sess.engine);
        if (len != 3)
            break;
        if (!e) {
            st = JP_ST_NOENGINE;
            break;
        }
        uint16_t index = (uint16_t)(c->parser.payload[1] | c->parser.payload[2] << 8);
        p[0] = 0;
        n = 1;
        if (e->list_session)
            n += (uint8_t)e->list_session(&c->sess.per_engine[c->sess.engine],
                                          c->parser.payload[0], index, p + 1, sizeof p - 1, &p[0]);
        else if (e->list)
            n += (uint8_t)e->list(c->parser.payload[0], index, p + 1, sizeof p - 1, &p[0]);
        st = JP_ST_OK;
        break;
    }
    case JP_CMD_SPEAK:
    case JP_CMD_PHONEME:
    case JP_CMD_PIECE: {
        int r = do_speak(c, c->parser.cmd, &p[0]);
        if (r == ST_HELD)
            return;
        st = (uint8_t)r;
        if (st == JP_ST_OK)
            n = 1;
        if (c->parser.cmd == JP_CMD_PIECE)
            piece_answered(c, &new_job, st, 0);
        if (!keeps_pending(st))
            c->pend_len = 0;
        break;
    }
    case JP_CMD_STOP: {
        if (len)
            break;
        uint8_t used, done;
        queue_snapshot(&used, &done);
        times_log("stop", (uint8_t)(done + used)); /* the last ticket issued */
        synth_abort_current();
        audio_flush();
        for (int k = 0; k < n_parked; k++)
            parked[k].stopped = 1;
        for (int k = 0; k < MAX_CLIENTS; k++)
            if (clients[k] && clients[k]->stream == STREAM_OPEN)
                clients[k]->stream = STREAM_STOPPED;
        c->pend_len = 0;
        st = JP_ST_OK;
        break;
    }
    case JP_CMD_STATUS: {
        if (len)
            break;
        uint8_t used, done;
        queue_snapshot(&used, &done);
        /* used covers a job pushed and not yet taken by the synthesis thread. */
        p[0] = (uint8_t)(used > 0 || audio_busy());
        p[1] = used;
        p[2] = (uint8_t)(JP_QUEUE_SLOTS - used);
        p[3] = c->sess.engine;
        p[4] = done;
        n = 5;
        st = JP_ST_OK;
        break;
    }
    case JP_CMD_MARK:
        if (len)
            break;
        audio_mark(p);
        n = 5;
        st = JP_ST_OK;
        break;
    case JP_CMD_DEFAULTS:
        if (len != 1 || c->parser.payload[0] > 1)
            break;
        tmpl_stored = c->parser.payload[0];
        if (tmpl_stored)
            tmpl = c->sess;
        st = JP_ST_OK;
        break;
    case JP_CMD_BYE:
        if (len)
            break;
        c->closing = 1;
        st = JP_ST_OK;
        break;
#ifdef JOSHUA_TEST
    case JT_CMD_DUMP: {
        if (len)
            break;
        const speech_settings *ss = &c->sess.per_engine[c->sess.engine];
        size_t vl = strlen(ss->voice);
        p[0] = c->sess.engine;
        memcpy(p + 1, ss->param, JP_PARAM_COUNT);
        memcpy(p + 1 + JP_PARAM_COUNT, ss->voice, vl);
        n = (uint8_t)(1 + JP_PARAM_COUNT + vl);
        st = JP_ST_OK;
        break;
    }
#endif
    default:
        break;
    }
    reply(c, st, p, n);
}

/* Parses buffered input until it is used up or the client is held. */
static void feed(client *c)
{
    while (c->in_off < c->in_len && !c->dead && !c->closing && !c->held) {
        switch (jp_parser_feed(&c->parser, c->in[c->in_off++])) {
        case JP_FRAME:
            handle_request(c);
            break;
        case JP_BAD_XOR:
            reply(c, JP_ST_BADFRAME, NULL, 0);
            break;
        case JP_VIOLATION:
            fprintf(stderr, "joshuad: protocol violation, closing client\n");
            c->dead = 1;
            break;
        default:
            break;
        }
    }
    if (c->in_off == c->in_len)
        c->in_off = c->in_len = 0;
}

/* Parses input left over from before a hold, then sends what it produced. */
static void resume(client *c)
{
    if (c->in_off < c->in_len && !c->dead) {
        feed(c);
        if (!c->dead)
            flush_out(c);
    }
}

static void read_client(client *c)
{
    ssize_t r = read(c->fd, c->in, sizeof c->in);
    if (r == 0) {
        c->dead = 1;
        return;
    }
    if (r < 0) {
        if (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR)
            c->dead = 1;
        return;
    }
    c->in_off = 0;
    c->in_len = (size_t)r;
    feed(c);
    if (!c->dead)
        flush_out(c);
}

/* Sends a held reply. On OK the job is pushed now; if a STOP came while it
   was parked, it plays nothing and is counted done in its turn. The caller
   then resumes the client, whose left-over input may park it again. */
static void answer_parked(parked_req *p, uint8_t st)
{
    client *c = p->c;
    uint8_t ticket = 0, n = 0;
    if (st == JP_ST_OK) {
        p->j.stopped = (uint8_t)p->stopped;
        int r = audio_push_if_open(&p->j, &ticket);
        if (r == 0)
            n = 1;
        else
            st = r < 0 ? JP_ST_FULL : JP_ST_AUDIOERR;
    }
    reply_to(c, p->cmd, p->seq, st, &ticket, n);
    if (p->j.piece)
        piece_answered(c, &p->j, st, p->stopped);
    if (!keeps_pending(st))
        c->pend_len = 0;
    c->held = 0;
    if (!c->dead)
        flush_out(c);
}

/* Requests parked OPEN_LIMIT_MS ago or more are answered AUDIOLATE. A client
   parked again on resume is appended to parked[] and has not expired. */
static void expire_parked(void)
{
    int64_t now = now_ms();
    for (int k = 0; k < n_parked;) {
        if (now - parked[k].since < OPEN_LIMIT_MS) {
            k++;
            continue;
        }
        parked_req p = parked[k];
        n_parked--;
        memmove(&parked[k], &parked[k + 1], (size_t)(n_parked - k) * sizeof *parked);
        answer_parked(&p, JP_ST_AUDIOLATE);
        resume(p.c);
    }
}

/* The pending open returned st. With nobody parked, a success just leaves
   the device open. Every parked request is answered, in arrival order,
   before any client is resumed; requests in resumed input are handled as new. */
static void open_result(uint8_t st)
{
    static parked_req batch[MAX_CLIENTS];
    if (st == JP_ST_OK && n_parked && !audio_is_open()) {
        /* Closed again before the jobs were pushed: open once more. */
        if (request_open() == 0)
            return;
        st = JP_ST_AUDIOERR;
    }
    int n = n_parked;
    memcpy(batch, parked, (size_t)n * sizeof *batch);
    n_parked = 0;
    for (int k = 0; k < n; k++)
        answer_parked(&batch[k], st);
    for (int k = 0; k < n; k++)
        resume(batch[k].c);
}

static void read_open_result(void)
{
    uint8_t st;
    ssize_t r = read(open_fd, &st, 1);
    if (r < 0 && errno == EINTR)
        return;
    close(open_fd);
    open_fd = -1;
    open_result(r == 1 ? st : JP_ST_AUDIOERR);
}

/* Milliseconds until the oldest parked request expires; -1 if none. */
static int park_timeout(void)
{
    if (!n_parked)
        return -1;
    int64_t first = parked[0].since;
    for (int k = 1; k < n_parked; k++)
        if (parked[k].since < first)
            first = parked[k].since;
    int64_t left = first + OPEN_LIMIT_MS - now_ms();
    return left < 0 ? 0 : (int)left;
}

int server_run(int lfd)
{
    struct pollfd pf[3 + MAX_CLIENTS];
    int idx[3 + MAX_CLIENTS];
    int rc = 0;

    for (;;) {
        nfds_t n = 0, open_k = 0;
        int64_t accept_wait = accept_at - now_ms();
        int timeout = park_timeout();
        if (accept_wait > 0 && (timeout < 0 || accept_wait < timeout))
            timeout = (int)accept_wait;
        pf[n].fd = sig_pipe[0];
        pf[n].events = POLLIN;
        n++;
        pf[n].fd = accept_wait > 0 ? -1 : lfd; /* negative: ignored by poll */
        pf[n].events = POLLIN;
        n++;
        if (open_fd >= 0) {
            open_k = n;
            pf[n].fd = open_fd;
            pf[n].events = POLLIN;
            n++;
        }
        nfds_t first_client = n;
        for (int i = 0; i < MAX_CLIENTS; i++) {
            client *c = clients[i];
            /* Held: not read; only pending output is sent. */
            if (!c || (c->held && !c->out_len))
                continue;
            pf[n].fd = c->fd;
            /* Pending output: wait for it to drain before reading more. */
            pf[n].events = c->out_len ? POLLOUT : POLLIN;
            idx[n] = i;
            n++;
        }
        if (poll(pf, n, timeout) < 0) {
            if (errno == EINTR)
                continue;
            fprintf(stderr, "joshuad: poll: %s\n", strerror(errno));
            rc = -1;
            break;
        }
        if (pf[0].revents) {
            char b[16];
            while (read(sig_pipe[0], b, sizeof b) > 0)
                ;
        }
        if (sig_stop)
            break;
        if (sig_reload) {
            sig_reload = 0;
            reload_config();
        }
        if (pf[1].revents & POLLIN)
            accept_clients(lfd);
        for (nfds_t k = first_client; k < n; k++) {
            if (!pf[k].revents)
                continue;
            client *c = clients[idx[k]];
            if (c->out_len) {
                flush_out(c);
                if (!c->out_len && !c->held)
                    resume(c);
            } else if (!c->held) {
                read_client(c);
            }
            if (c->dead)
                drop_client(idx[k]);
        }
        expire_parked();
        if (open_k && pf[open_k].revents)
            read_open_result();
        for (int i = 0; i < MAX_CLIENTS; i++)
            if (clients[i] && clients[i]->dead)
                drop_client(i);
    }

    for (int i = 0; i < MAX_CLIENTS; i++)
        if (clients[i])
            drop_client(i);
    if (open_fd >= 0) {
        close(open_fd);
        open_fd = -1;
    }
    return rc;
}
