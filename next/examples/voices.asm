; SPDX-License-Identifier: MIT
; Copyright (c) 2026 Dan Gibson
; List the voices of the Pi's current engine on the screen, one per line.
; The names come in pages of up to 255 bytes. Each is printed with RST 0x10
; after SCR_CT is set to 255, so BASIC's "scroll?" prompt never waits for a
; key while the program runs; SCR_CT is put back as found on every exit.
; Build: sjasmplus --raw=voices.bin voices.asm
; Run:   CLEAR 32767: LOAD "voices.bin" CODE 32768: PRINT USR 32768
; USR returns 0, or the status code of what failed.

        ORG 0x8000

SP_QUEUE_SIZE   EQU 64          ; room for one LIST request
SCR_CT          EQU 0x5C8C

voices:
        ld a,(SCR_CT)
        ld (scr_ct),a
        ld a,JP_LINK_IDLE_DEFAULT
        call speech_start
        ld hl,0
        ld (shown),hl
page:
        ld de,(shown)           ; index of the first name wanted
        ld hl,buf
        ld a,JP_LIST_VOICES
        call speech_list
        jr c,close              ; A = status
        xor a
        call speech_wait        ; until the page is answered
        push af                 ; carry: A = a status recorded during the wait
        call speech_listed
        pop de                  ; D = that status, E bit 0 = its carry
        cp SP_L_READY
        jr z,show               ; answered, after a reopen if need be
        ld a,d
        bit 0,e
        jr nz,close
        call speech_error
        or a
        jr nz,close
        ld a,JP_ST_NOLINK       ; failed with nothing recorded
        jr close
show:
        ld a,(hl)               ; 1 when names remain after this page
        ld (more),a
        inc hl
        dec b
        ld c,0                  ; 1 once this page has printed a name
name:
        ld a,b
        or a
        jr z,end_page
        ld a,255
        ld (SCR_CT),a
chars:
        ld a,b
        or a
        jr z,eol                ; the payload's end also ends a name
        ld a,(hl)               ; each name ends with a 0 byte
        inc hl
        dec b
        or a
        jr z,eol
        call put
        jr chars
eol:
        ld a,13
        call put
        push hl
        ld hl,(shown)
        inc hl
        ld (shown),hl
        pop hl
        ld c,1
        jr name
end_page:
        ld a,(more)
        and c
        dec a
        jr z,page               ; more names remain, and this page had one
        xor a                   ; status 0
close:
        push af
        call speech_close
        xor a
        call speech_wait        ; until BYE is answered
        pop af
        ld c,a
        ld b,0                  ; USR result in BC
        ld a,(scr_ct)
        ld (SCR_CT),a
        ret

put:
        push bc
        push de
        push hl
        rst 0x10
        pop hl
        pop de
        pop bc
        ret

shown:  defw 0                  ; names printed so far
more:   defb 0
scr_ct: defb 0                  ; SCR_CT on entry
buf:    defs 255

        INCLUDE "../../protocol/joshua_proto.inc"
        INCLUDE "../lib/speech.asm"
