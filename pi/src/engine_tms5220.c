/* SPDX-License-Identifier: BSD-3-Clause
 * Copyright holders: Frank Palazzolo, Aaron Giles, Jonathan Gevaryahu, Raphael Nabet,
 * Couriersud, Michael Zapf
 * The generator is ported from MAME src/devices/sound/tms5220.cpp
 * (https://github.com/mamedev/mame, commit 8297953c92403285f5d779c898c1de3e15697c7c).
 */
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "engine.h"
#include "tms5220_tables.h"
#include "vocabs.h"

#define TMS_RATE 8000
#define TMS_BLOCK 256
/* Names in one utterance: each takes a byte and a space. */
#define NAMES_MAX (JP_MAX_REQ_PAYLOAD / 2)

typedef struct {
    bool SPEN, DDIS, TALK, TALKD, OLDE, OLDP, inhibit, zpar, uv_zpar, pitch_zero;
    uint8_t new_frame_energy_idx, new_frame_pitch_idx, new_frame_k_idx[10];
    int16_t current_energy, current_pitch, current_k[10];
    uint16_t previous_energy;
    uint8_t subcycle, PC, IP;
    uint16_t pitch_count;
    int32_t u[11], x[10];
    uint16_t RNG;
    int16_t excitation_data;
    const struct tms5100_coeffs *coeff;
    const uint8_t *data;
    size_t nbits, pos;
} tms_state;

static tms_state st;

static bool buffer_empty(void)
{
    return st.pos >= st.nbits;
}

/* The buffer-empty rule of update_fifo_status_and_ints with DDIS set. */
static void update_status(void)
{
    if (st.DDIS && buffer_empty())
        st.TALK = st.SPEN = false;
}

static int read_bits(int count)
{
    int val = 0;

    while (count--) {
        int bit = 0;
        if (st.pos < st.nbits)
            bit = (st.data[st.pos >> 3] >> (st.pos & 7)) & 1;
        val = (val << 1) | bit;
        st.pos++;
    }
    update_status();
    return val;
}

static bool new_frame_stop_flag(void) { return st.new_frame_energy_idx == 0x0f; }
static bool new_frame_silence_flag(void) { return st.new_frame_energy_idx == 0x00; }
static bool new_frame_unvoiced_flag(void) { return st.new_frame_pitch_idx == 0x00; }

static void parse_frame(void)
{
    int i, rep_flag;

    st.uv_zpar = st.zpar = false;
    update_status();
    if (st.DDIS && buffer_empty())
        return;

    st.new_frame_energy_idx = (uint8_t)read_bits(st.coeff->energy_bits);
    update_status();
    if (st.DDIS && buffer_empty())
        return;
    if (st.new_frame_energy_idx == 0 || st.new_frame_energy_idx == 15)
        return;

    rep_flag = read_bits(1);
    st.new_frame_pitch_idx = (uint8_t)read_bits(st.coeff->pitch_bits);
    st.uv_zpar = new_frame_unvoiced_flag();
    update_status();
    if (st.DDIS && buffer_empty())
        return;
    if (rep_flag)
        return;

    for (i = 0; i < 4; i++) {
        st.new_frame_k_idx[i] = (uint8_t)read_bits(st.coeff->kbits[i]);
        update_status();
        if (st.DDIS && buffer_empty())
            return;
    }
    if (st.new_frame_pitch_idx == 0)
        return;

    for (i = 4; i < st.coeff->num_k; i++) {
        st.new_frame_k_idx[i] = (uint8_t)read_bits(st.coeff->kbits[i]);
        update_status();
        if (st.DDIS && buffer_empty())
            return;
    }
}

static int16_t clip_analog(int16_t cliptemp)
{
    if (cliptemp > 2047)
        cliptemp = 2047;
    else if (cliptemp < -2048)
        cliptemp = -2048;
    cliptemp &= ~0xF;
    return (int16_t)((cliptemp << 4) | ((cliptemp & 0x7F0) >> 3) | ((cliptemp & 0x400) >> 10));
}

static int32_t matrix_multiply(int32_t a, int32_t b)
{
    int32_t result;
    while (a > 511) { a -= 1024; }
    while (a < -512) { a += 1024; }
    while (b > 16383) { b -= 32768; }
    while (b < -16384) { b += 32768; }
    result = ((a * b) >> 9);
    return result;
}

static int32_t lattice_filter(void)
{
    st.u[10] = matrix_multiply(st.previous_energy, (st.excitation_data << 6));
    st.u[9] = st.u[10] - matrix_multiply(st.current_k[9], st.x[9]);
    st.u[8] = st.u[9] - matrix_multiply(st.current_k[8], st.x[8]);
    st.u[7] = st.u[8] - matrix_multiply(st.current_k[7], st.x[7]);
    st.u[6] = st.u[7] - matrix_multiply(st.current_k[6], st.x[6]);
    st.u[5] = st.u[6] - matrix_multiply(st.current_k[5], st.x[5]);
    st.u[4] = st.u[5] - matrix_multiply(st.current_k[4], st.x[4]);
    st.u[3] = st.u[4] - matrix_multiply(st.current_k[3], st.x[3]);
    st.u[2] = st.u[3] - matrix_multiply(st.current_k[2], st.x[2]);
    st.u[1] = st.u[2] - matrix_multiply(st.current_k[1], st.x[1]);
    st.u[0] = st.u[1] - matrix_multiply(st.current_k[0], st.x[0]);
    st.x[9] = st.x[8] + matrix_multiply(st.current_k[8], st.u[8]);
    st.x[8] = st.x[7] + matrix_multiply(st.current_k[7], st.u[7]);
    st.x[7] = st.x[6] + matrix_multiply(st.current_k[6], st.u[6]);
    st.x[6] = st.x[5] + matrix_multiply(st.current_k[5], st.u[5]);
    st.x[5] = st.x[4] + matrix_multiply(st.current_k[4], st.u[4]);
    st.x[4] = st.x[3] + matrix_multiply(st.current_k[3], st.u[3]);
    st.x[3] = st.x[2] + matrix_multiply(st.current_k[2], st.u[2]);
    st.x[2] = st.x[1] + matrix_multiply(st.current_k[1], st.u[1]);
    st.x[1] = st.x[0] + matrix_multiply(st.current_k[0], st.u[0]);
    st.x[0] = st.u[0];
    st.previous_energy = (uint16_t)st.current_energy;
    return st.u[0];
}

static void state_init(const struct tms5100_coeffs *coeff, const uint8_t *data, size_t len)
{
    memset(&st, 0, sizeof st);
    st.coeff = coeff;
    st.data = data;
    st.nbits = len * 8;
    st.SPEN = st.TALK = true;
    st.DDIS = true;
    st.zpar = st.uv_zpar = true;
    st.OLDE = st.OLDP = true;
    st.inhibit = true;
    st.new_frame_k_idx[4] = st.new_frame_k_idx[5] = st.new_frame_k_idx[6] = 15;
    st.new_frame_k_idx[7] = st.new_frame_k_idx[8] = st.new_frame_k_idx[9] = 7;
    st.RNG = 0x1FFF;
}

/* One sample of MAME's process loop. Returns 1 when a sample was made, in *out. */
static bool step(int16_t *out)
{
    const struct tms5100_coeffs *c = st.coeff;
    bool made = false;

    if (st.TALKD) {
        if (st.IP == 0 && st.PC == 12 && st.subcycle == 1) {
            parse_frame();
            if (new_frame_stop_flag()) {
                st.TALK = st.SPEN = false;
                update_status();
            }
            if ((!st.OLDP && new_frame_unvoiced_flag()) ||
                (st.OLDP && !new_frame_unvoiced_flag()) ||
                (st.OLDE && !new_frame_silence_flag()) ||
                (st.OLDP && new_frame_silence_flag()))
                st.inhibit = true;
            else
                st.inhibit = false;
        } else {
            bool inhibit_state = (st.inhibit && (st.IP != 0));
            if (st.subcycle == 2) {
                switch (st.PC) {
                case 0:
                    if (st.IP == 0)
                        st.pitch_zero = false;
                    st.current_energy = (st.current_energy + (((c->energytable[st.new_frame_energy_idx] - st.current_energy) * (1 - inhibit_state)) >> c->interp_coeff[st.IP])) * (1 - st.zpar);
                    break;
                case 1:
                    st.current_pitch = (st.current_pitch + (((c->pitchtable[st.new_frame_pitch_idx] - st.current_pitch) * (1 - inhibit_state)) >> c->interp_coeff[st.IP])) * (1 - st.zpar);
                    break;
                case 2: case 3: case 4: case 5: case 6: case 7: case 8: case 9: case 10: case 11:
                    st.current_k[st.PC - 2] = (st.current_k[st.PC - 2] + (((c->ktable[st.PC - 2][st.new_frame_k_idx[st.PC - 2]] - st.current_k[st.PC - 2]) * (1 - inhibit_state)) >> c->interp_coeff[st.IP])) * (1 - (((st.PC - 2) < 4) ? st.zpar : st.uv_zpar));
                    break;
                default:
                    break;
                }
            }
        }

        if (st.OLDP) {
            if (st.RNG & 1)
                st.excitation_data = ~0x3F;
            else
                st.excitation_data = 0x40;
        } else {
            if (st.pitch_count >= 51)
                st.excitation_data = (int8_t)c->chirptable[51];
            else
                st.excitation_data = (int8_t)c->chirptable[st.pitch_count];
        }

        for (int i = 0; i < 20; i++) {
            int bitout = ((st.RNG >> 12) & 1) ^ ((st.RNG >> 3) & 1) ^
                         ((st.RNG >> 2) & 1) ^ ((st.RNG >> 0) & 1);
            st.RNG <<= 1;
            st.RNG |= bitout;
        }
        int32_t this_sample = lattice_filter();
        while (this_sample > 16383) this_sample -= 32768;
        while (this_sample < -16384) this_sample += 32768;
        *out = clip_analog((int16_t)this_sample);
        made = true;

        st.subcycle++;
        if (st.subcycle == 2 && st.PC == 12) {
            if (st.IP == 7 && st.inhibit)
                st.pitch_zero = true;
            if (st.IP == 7) {
                st.OLDE = new_frame_silence_flag();
                st.OLDP = new_frame_unvoiced_flag();
                st.TALKD = st.TALK;
                update_status();
                if (!st.TALK && st.SPEN)
                    st.TALK = true;
            }
            st.subcycle = 1;
            st.PC = 0;
            st.IP = (st.IP + 1) & 0x7;
        } else if (st.subcycle == 3) {
            st.subcycle = 1;
            st.PC++;
        }
        st.pitch_count++;
        if (st.pitch_count >= st.current_pitch || st.pitch_zero)
            st.pitch_count = 0;
        st.pitch_count &= 0x1FF;
    } else {
        st.subcycle++;
        if (st.subcycle == 2 && st.PC == 12) {
            if (st.IP == 7) {
                st.TALKD = st.TALK;
                update_status();
                if (!st.TALK && st.SPEN)
                    st.TALK = true;
            }
            st.subcycle = 1;
            st.PC = 0;
            st.IP = (st.IP + 1) & 0x7;
        } else if (st.subcycle == 3) {
            st.subcycle = 1;
            st.PC++;
        }
    }
    return made;
}

static int tms5220_check_param(uint8_t id, uint8_t value)
{
    (void)value;
    return id == JP_PARAM_RESET || id == JP_PARAM_PITCH ||
           id == JP_PARAM_SPEED || id == JP_PARAM_VOLUME ? 0 : -1;
}

static bool is_chip(const char *voice)
{
    return strcmp(voice, "5220") == 0 || strcmp(voice, "5200") == 0;
}

static const struct tms5100_coeffs *chip_coeff(const char *chip)
{
    return strcmp(chip, "5200") == 0 ? &T0285_2501E_coeff : &tms5220_coeff;
}

/* The voice names a chip or a vocabulary. */
static int tms5220_check_voice(const char *name)
{
    const vocab *v;

    if (is_chip(name))
        return 0;
    v = vocabs_get(name);
    vocabs_put(v);
    return v ? 0 : -1;
}

/* The vocabulary for bare word names: the voice when it names one, else
   tms_vocab. Counted reference, or NULL. */
static const vocab *session_vocab(const speech_settings *s)
{
    if (s->voice[0] && !is_chip(s->voice))
        return vocabs_get(s->voice);
    return vocabs_get_default();
}

typedef struct {
    const vocab *v;      /* counted reference */
    const vocab_word *w;
} named_word;

static void put_words(named_word *out, size_t n)
{
    for (size_t i = 0; i < n; i++)
        vocabs_put(out[i].v);
}

/* Names after the 0xFF: WORD or vocab/WORD, separated by one or more spaces.
   Fills out with a reference for each; returns the count, or 0 with no
   reference held when the list is empty or a name is unknown. */
static size_t resolve(const speech_settings *s, const uint8_t *data, size_t len,
                      named_word *out)
{
    size_t n = 0, i = 1;

    while (i < len) {
        char tok[2 * VOCAB_NAME_MAX + 2], *word = tok, *slash;
        size_t tl = 0;

        if (data[i] == ' ') {
            i++;
            continue;
        }
        while (i < len && data[i] != ' ') {
            if (data[i] < 0x21 || data[i] > 0x7E || tl == sizeof tok - 1 || n == NAMES_MAX)
                goto bad;
            tok[tl++] = (char)data[i++];
        }
        tok[tl] = '\0';
        slash = strchr(tok, '/');
        if (slash) {
            *slash = '\0';
            word = slash + 1;
            out[n].v = vocabs_get(tok);
        } else {
            out[n].v = session_vocab(s);
        }
        if (!out[n].v)
            goto bad;
        out[n].w = vocab_find(out[n].v, word);
        if (!out[n].w) {
            vocabs_put(out[n].v);
            goto bad;
        }
        n++;
    }
    return n;
bad:
    put_words(out, n);
    return 0;
}

static uint8_t tms5220_check_request(const speech_settings *s, int is_phoneme,
                                     const uint8_t *data, size_t len)
{
    named_word words[NAMES_MAX];
    size_t n;

    if (!data) {
        /* A voice naming a vocabulary that a rescan removed. */
        if (s->voice[0] && tms5220_check_voice(s->voice))
            return JP_ST_INVALID;
        return JP_ST_OK;
    }
    /* Names are not streamed; a continuing piece's 0xFF is raw data. */
    if (!is_phoneme || is_phoneme == ENGINE_REQ_MORE_PIECE || !len || data[0] != 0xFF)
        return JP_ST_OK;
    if (is_phoneme == ENGINE_REQ_FIRST_PIECE)
        return JP_ST_INVALID;
    n = resolve(s, data, len, words);
    put_words(words, n);
    return n ? JP_ST_OK : JP_ST_INVALID;
}

/* Names of a JP_LIST_ kind for this session: the voices, then the
   vocabularies sorted; or the words of the session's vocabulary. */
static size_t tms5220_list_session(const speech_settings *s, uint8_t kind, uint16_t index,
                                   uint8_t *buf, size_t cap, uint8_t *more)
{
    const char **names;
    size_t r = 0;

    *more = 0;
    if (kind == JP_LIST_VOICES) {
        size_t n = vocabs_names(NULL, 0), m;
        names = malloc((n + 2) * sizeof *names);
        if (!names) {
            fprintf(stderr, "joshuad: out of memory listing TMS5220 voices\n");
            return 0;
        }
        names[0] = "5220";
        names[1] = "5200";
        m = vocabs_names(names + 2, n);
        r = engine_list_page(names, 2 + (m < n ? m : n), index, buf, cap, more);
        free(names);
    } else if (kind == JP_LIST_WORDS) {
        const vocab *v = session_vocab(s);
        if (v && v->n) {
            if ((names = malloc(v->n * sizeof *names)) != NULL) {
                for (uint32_t i = 0; i < v->n; i++)
                    names[i] = v->w[i].name;
                r = engine_list_page(names, v->n, index, buf, cap, more);
                free(names);
            } else {
                fprintf(stderr, "joshuad: out of memory listing the words of %s\n", v->name);
            }
        }
        vocabs_put(v);
    }
    return r;
}

static int peek_bits(size_t at, int count)
{
    int val = 0;

    for (at += st.pos; count--; at++)
        val = (val << 1) | ((st.data[at >> 3] >> (at & 7)) & 1);
    return val;
}

/* Whether the next frame's bits, and at least one bit after them, are in
   the data so far: the bit after decides buffer-empty. */
static bool frame_ready(void)
{
    const struct tms5100_coeffs *c = st.coeff;
    size_t avail = st.pos < st.nbits ? st.nbits - st.pos : 0;
    size_t need = (size_t)c->energy_bits;
    int energy, i;

    if (avail <= need)
        return false;
    energy = peek_bits(0, c->energy_bits);
    if (energy == 0 || energy == 15)
        return true;
    need += 1 + (size_t)c->pitch_bits;
    if (avail <= need)
        return false;
    if (peek_bits((size_t)c->energy_bits, 1))
        return true;
    for (i = 0; i < 4; i++)
        need += (size_t)c->kbits[i];
    if (peek_bits((size_t)c->energy_bits + 1, c->pitch_bits))
        for (; i < c->num_k; i++)
            need += (size_t)c->kbits[i];
    return avail > need;
}

/* Steps the decoder until its speech ends (*ended set), or, with more data
   to come, until the next frame is not all in the data so far. */
static int run(int rate, bool more, bool *ended, pcm_sink sink, void *ctx)
{
    int16_t buf[TMS_BLOCK];
    size_t n = 0;

    *ended = false;
    for (;;) {
        bool talking = st.TALKD;
        int16_t v;

        if (more && talking && st.IP == 0 && st.PC == 12 && st.subcycle == 1 &&
            !frame_ready())
            break;
        if (step(&v)) {
            buf[n++] = v;
            if (n == TMS_BLOCK) {
                if (sink(ctx, buf, n, rate))
                    return 1;
                n = 0;
            }
        }
        if (talking && !st.TALKD) {
            *ended = true;
            break;
        }
    }
    if (n && sink(ctx, buf, n, rate))
        return 1;
    return 0;
}

/* Plays data from a fresh decoder start to its stop frame or last byte. */
static int play(const struct tms5100_coeffs *coeff, const uint8_t *data, size_t len,
                int rate, pcm_sink sink, void *ctx)
{
    bool ended;

    state_init(coeff, data, len);
    return run(rate, false, &ended, sink, ctx);
}

static int speed_rate(const speech_settings *s)
{
    return (int)lround((double)TMS_RATE *
                       pow(2.0, ((int)s->param[JP_PARAM_SPEED] - 128) / 128.0));
}

/* The chip for raw data: the voice's, or its vocabulary's; NULL when the
   vocabulary is gone. */
static const struct tms5100_coeffs *raw_coeff(const speech_settings *s)
{
    const struct tms5100_coeffs *c;
    const vocab *v;

    if (s->voice[0] == '\0' || is_chip(s->voice))
        return chip_coeff(s->voice);
    v = vocabs_get(s->voice);
    if (!v)
        return NULL;
    c = chip_coeff(v->chip);
    vocabs_put(v);
    return c;
}

/* Raw data plays on the voice's chip, or its vocabulary's. Names play the
   words in order, each on the voice's chip or else its own vocabulary's,
   holding references from here so a rescan cannot free them. */
static int tms5220_speak_phonemes(const speech_settings *s, const uint8_t *data,
                                  size_t len, pcm_sink sink, void *ctx)
{
    static named_word words[NAMES_MAX];
    const struct tms5100_coeffs *coeff;
    int rate = speed_rate(s);
    int rc = 0;

    if (len && data[0] == 0xFF) {
        size_t n = resolve(s, data, len, words);
        if (!n)
            return -1;
        for (size_t i = 0; i < n && !rc; i++)
            rc = play(chip_coeff(is_chip(s->voice) ? s->voice : words[i].v->chip),
                      words[i].w->data, words[i].w->len, rate, sink, ctx);
        put_words(words, n);
        return rc;
    }
    coeff = raw_coeff(s);
    if (!coeff)
        return -1;
    return play(coeff, data, len, rate, sink, ctx);
}

/* The held stream: its id (0 for none), whether its speech has ended, and
   its unread bits, which are under a frame plus a piece. */
static uint32_t held_id;
static bool held_ended;
static uint8_t held_data[JP_PIECE_MAX + 16];

/* Raw data in pieces plays as one PHONEME of all of it: a piece that is not
   last stops before a frame not all in the data so far, and the next piece
   appends to the unread bits. */
static int tms5220_speak_piece(const speech_settings *s, uint32_t stream_id, uint8_t flags,
                               const uint8_t *data, size_t len, pcm_sink sink, void *ctx)
{
    bool last = flags & JP_PIECE_LAST, ended;
    size_t keep;
    int rc = 0;

    if (flags & JP_PIECE_FIRST) {
        const struct tms5100_coeffs *coeff = raw_coeff(s);
        held_id = 0;
        /* check_request refuses a first piece of names. */
        if (!coeff)
            return -1;
        state_init(coeff, held_data, 0);
        held_id = stream_id;
        held_ended = false;
    } else if (!held_id || stream_id != held_id) {
        return 0;
    }
    if (!held_ended) {
        keep = st.nbits / 8 - st.pos / 8;
        if (keep + len > sizeof held_data) {
            held_id = 0;
            return -1;
        }
        memmove(held_data, held_data + st.pos / 8, keep);
        if (len)
            memcpy(held_data + keep, data, len);
        st.pos &= 7;
        st.nbits = (keep + len) * 8;
        rc = run(speed_rate(s), !last, &ended, sink, ctx);
        held_ended = ended;
    }
    if (last || rc)
        held_id = 0;
    return rc;
}

static void tms5220_end_stream(void)
{
    held_id = 0;
}

const speech_engine engine_tms5220 = {
    .id = JP_ENG_TMS5220,
    .name = "tms5220",
    .defaults = { [JP_PARAM_PITCH] = 128, [JP_PARAM_SPEED] = 128,
                  [JP_PARAM_VOLUME] = 255 },
    .init = NULL,
    .check_param = tms5220_check_param,
    .check_voice = tms5220_check_voice,
    .check_request = tms5220_check_request,
    .text_status = 0,
    .clock_params = 1,
    .speak_text = NULL,
    .speak_phonemes = tms5220_speak_phonemes,
    .list_session = tms5220_list_session,
    .speak_piece = tms5220_speak_piece,
    .end_stream = tms5220_end_stream,
};
