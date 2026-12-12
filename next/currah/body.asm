; SPDX-License-Identifier: MIT
; Currah MicroSpeech stand-in body, run from a private 8K page mapped at
; 0x0000-0x1FFF by the ROM stub's interrupt entry. Plain Z80.
; Page layout: 0x0000-0x05FF data and stack, code from BODY_ENTRY (no code
; at 0x0038 or 0x0066), buffers after the code.

        ORG 0

        INCLUDE "currah.inc"
        INCLUDE "../../protocol/joshua_proto.inc"

CB_STACK        EQU 256         ; bytes below BODY_STACK_TOP kept for the stack

        DS BODY_ARMED-$
        ASSERT $ == BODY_ARMED
body_armed:     DB 0            ; 1 = armed by the handover
                DB 0
        ASSERT $ == BODY_SPSAVE
body_spsave:    DW 0            ; caller's SP, kept by the stub

; Link state (body_link.asm)
cb_link_dead:   DB 0            ; 1 = link gone: nothing more is sent
cb_tx_hdr:                      ; request CMD, SEQ, LEN, form byte in send order
cb_tx_cmd:      DB 0
cb_seq:         DB 0            ; SEQ of the last request sent
cb_tx_len:      DW 0
cb_tx_form:     DB 0            ; first payload byte of a CURRAH request
cb_tx_hn:       DB 0            ; bytes of cb_tx_hdr this request sends: 4 or 5
cb_txor:        DB 0            ; request XOR
cb_save_nr:     DB 0            ; port 0x243B on entry
cb_save_sel:    DB 0            ; port 0x153B bit 6 on entry
cb_seq_out:     DB 0            ; SEQ of the oldest request awaiting its reply
cb_rx_st:       DB 0            ; parser: 0 outside a frame, 1 header, 2 payload, 3 XOR
cb_rx_left:     DB 0            ; header or payload bytes still to come
cb_rx_ptr:      DW 0            ; next store in cb_rx_buf
cb_rx_xor:      DB 0            ; reply XOR so far
cb_rx_overflow: DB 0            ; 1 = Rx bytes lost; cleared by the request queue
cb_rx_resync:   DB 0            ; 1 = discard bytes outside a frame until an accepted reply
cb_rx_budget:   DW 0            ; Rx bytes still to read this interrupt
cb_rx_n:        DB 0            ; payload bytes cb_rx_fast set out to take
cb_idle:        DW 0            ; interrupts since the last request was sent
cb_hello_due:   DB 1            ; 1 = the body's own HELLO is still to be sent
cb_hello_seq:   DB 0            ; SEQ the HELLO went with
cb_hello_req:   DB JP_PROTO_VERSION, JP_CLIENT_CURRAH, CB_VERSION_MAJOR, CB_VERSION_MINOR

; Speech buffer state (body_buf.asm)
cb_busy:        DB 0            ; interrupts until the drain takes the next byte
cb_sent_len:    DB 0            ; bytes in cb_sent
cb_cmp_at:      DB 0            ; next byte of cb_sent the send step compares

; Request queue state (body_speech.asm)
cb_q_n:         DB 0            ; entries in cb_q
cb_q_head:      DB 0            ; slot of the oldest entry
cb_q_done:      DB 0            ; entries holding their reply, the oldest ones
cb_out_age:     DB 0            ; interrupts without a reply while an entry awaits one
cb_long_len:    DW 0            ; text whose parse was too long: length, sum
cb_long_sum:    DW 0
cb_err:         DB 0xFF         ; last ERR_NR seen
cb_gate_ok:     DB 0            ; 1 = routine 461's check passed this interrupt
cb_v_s:         DW 0            ; s$'s length word, 0 = no s$
cb_v_keys:      DW 0            ; keys' value, 0 = no keys
cb_s_found:     DB 0            ; 1 = s$ found with 1 to 1023 characters
cb_s_len:       DW 0
cb_s_addr:      DW 0            ; s$ text
cb_s_sum:       DW 0
cb_req_kind:    DB 0
cb_req_wait:    DB 0

body_data_end:
        ASSERT body_data_end <= BODY_STACK_TOP-CB_STACK

        DS BODY_ENTRY-$
        ASSERT $ == BODY_ENTRY  ; code only from here

; Interrupt entry: page in slot 0, SP at BODY_STACK_TOP. Does nothing
; unless armed, nor while the workspace is not protected. Flag bits 7 and 2
; end each interrupt clear, as the unit's handler leaves them: programs
; detect the unit by writing the flags and reading them back. Uses AF, BC,
; DE, HL.
body_entry:
        ld a,(body_armed)
        cp 1
        ret nz
        call cb_guard
        ret c
        ld a,(WS_FLAGS)         ; T=13 B=3
        and 0x7B                ; T=7  B=2  bits 7 and 2 clear
        ld (WS_FLAGS),a         ; T=13 B=3
        call cb_hello           ; 0 the body's own HELLO, before any request
        push ix
        call cb_rx_take         ; 1 Rx and timeout
        call cb_apply           ; 2 reply apply
        call cb_error           ; 3 BASIC report
        call cb_s_step          ; 4 s$
        call cb_keys            ; 5 keys
        pop ix
        call cb_buf_send        ; 6 send
        call cb_heartbeat       ; 7 keep the Pi end of the link alive
        jp cb_drain             ; 8 drain

        INCLUDE "body_link.asm"
        INCLUDE "body_buf.asm"
        INCLUDE "body_speech.asm"

body_code_end:

; Buffers
cb_q:           DS CQ_MAX*CQ_SIZE ; request queue, CQ_SIZE bytes per entry
cb_rx_buf:      DS 4+JP_MAX_REP_PAYLOAD ; reply CMD, SEQ, STATUS, LEN, payload
cb_rep_status:  DB 0            ; accepted reply: STATUS, LEN, payload
cb_rep_len:     DB 0
cb_rep:         DS JP_MAX_REP_PAYLOAD
cb_sent:        DS BUF_CAPACITY ; bytes sent, bit 7 clear, in buffer order

body_end:
        ASSERT body_end <= 0x2000
