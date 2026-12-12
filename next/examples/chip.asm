; SPDX-License-Identifier: MIT
; Copyright (c) 2026 Dan Gibson
; Select the SP0256 engine and speak to it in its own data: first one
; utterance of allophone codes, then a stream. The voice "table" needs no
; ROM. A stream is for data longer than one utterance: each speech_more
; sends a piece, and speech_phoneme sends the last.
; Build: sjasmplus --raw=chip.bin chip.asm
; Run:   CLEAR 32767: LOAD "chip.bin" CODE 32768: PRINT USR 32768
; USR returns 0, or the status code of what failed.

        ORG 0x8000

SP_QUEUE_SIZE   EQU 1100        ; room for one utterance of 1024 bytes

chip:
        ld a,JP_LINK_IDLE_DEFAULT
        call speech_start
        ld a,JP_ENG_SP0256
        call speech_select
        jr c,close
        ld hl,voice
        ld b,voice_end-voice
        call speech_voice       ; the voice that needs no ROM
        jr c,close
        ld a,JP_PARAM_SPEED
        ld e,140
        call speech_param
        jr c,close
        ld hl,hello
        ld bc,hello_end-hello
        ld a,1
        call queue              ; allophones: HH1 EH LL OW PA4
        jr c,close
        ld a,1
        call speech_wait        ; until it has been spoken
        jr c,close
        ld hl,piece1
        ld bc,piece1_end-piece1
        xor a
        call queue              ; first piece of the stream
        jr c,close
        ld hl,piece2
        ld bc,piece2_end-piece2
        xor a
        call queue
        jr c,close
        ld hl,last
        ld bc,last_end-last
        ld a,1
        call queue              ; the last piece ends the stream
        jr c,close
        ld a,1
        call speech_wait
close:
        push af
        call speech_close
        xor a
        call speech_wait        ; until BYE is answered
        pop af
        jr c,exit               ; A = status
        xor a
exit:
        ld c,a
        ld b,0                  ; USR result in BC
        ret

; Queue HL, BC with speech_more (A = 0) or speech_phoneme (A = 1). Only
; NOROOM is retried, after pumping 20 ms to let the queue drain, and only
; while work waits. Out: carry set and A = status on any other failure.
queue:
        ld (q_kind),a
        ld (q_data),hl
        ld (q_len),bc
try:
        ld hl,(q_data)
        ld bc,(q_len)
        ld a,(q_kind)
        or a
        jr z,try_more
        call speech_phoneme
        jr try_done
try_more:
        call speech_more
try_done:
        ret nc
        cp JP_ST_NOROOM
        scf
        ret nz                  ; any other status
        call speech_state
        bit 0,b
        ld a,JP_ST_NOROOM
        scf
        ret z                   ; nothing waits: it is bigger than the queue
        ld bc,20
        call speech_pump
        jr try

q_kind: defb 0
q_data: defw 0
q_len:  defw 0

voice:  defm "table"
voice_end:
hello:  defb 0x1B, 0x07, 0x2D, 0x35, 0x03
hello_end:
piece1: defb 0x10, 0x20, 0x30, 0x01
piece1_end:
piece2: defb 0x05, 0x15, 0x25
piece2_end:
last:   defb 0x40, 0x5C, 0x02
last_end:

        INCLUDE "../../protocol/joshua_proto.inc"
        INCLUDE "../lib/speech.asm"
