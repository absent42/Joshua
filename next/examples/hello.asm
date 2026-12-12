; SPDX-License-Identifier: MIT
; Start the link, say a phrase, wait for it to finish, close.
; This program has no interrupt handler of its own that ticks the library:
; speech_wait does the ticking while it waits.
; Build: sjasmplus --raw=hello.bin hello.asm
; Run:   CLEAR 32767: LOAD "hello.bin" CODE 32768: PRINT USR 32768
; USR returns 0, or the status code of what failed.

        ORG 0x8000

SP_QUEUE_SIZE   EQU 1100        ; room for one utterance of 1024 bytes

hello:
        ld a,JP_LINK_IDLE_DEFAULT
        call speech_start
        ld hl,text
        ld bc,text_end-text
        call speech_say         ; queued; it is sent once the link is up
        jr c,close
        ld a,1
        call speech_wait        ; until it has been spoken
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

text:   defm "Hello from the Spectrum Next."
text_end:

        INCLUDE "../../protocol/joshua_proto.inc"
        INCLUDE "../lib/speech.asm"
