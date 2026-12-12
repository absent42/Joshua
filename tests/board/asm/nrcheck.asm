; SPDX-License-Identifier: MIT
; Board fixture: the library's start-up, its pump and the queue copy.
; Build: tests/board/nr-card.ps1 (sjasmplus --raw=nrcheck.bin nrcheck.asm)
; Run:   CLEAR 32767: LOAD "nrcheck.bin" CODE 32768
;
; 0x8000  start the link, say the count up, wait for it to be heard, say the
;         count down, wait, close. BC = 0, or the first status that failed.
; 0x8003  speech_pump for 2000 ms with the library not started. BC = 0.
; 0x8006  start the link and return at once, with no tick. BC = 0.
;
; The queue has room for the first utterance and 60 bytes more, so the
; second is copied in two spans.

        ORG 0x8000

        jp say_two
        jp pump_2000
        jp start_only

say_two:
        ld a,JP_LINK_IDLE_DEFAULT
        call speech_start
        ld hl,count_up
        ld bc,count_up_end-count_up
        call speech_say
        jr c,close
        ld a,1
        call speech_wait
        jr c,close
        ld hl,count_down
        ld bc,count_down_end-count_down
        call speech_say
        jr c,close
        ld a,1
        call speech_wait
close:
        push af
        call speech_close
        xor a
        call speech_wait
        pop af
        jr c,exit
        xor a
exit:
        ld c,a
        ld b,0
        ret

pump_2000:
        ld bc,2000
        call speech_pump
        ld bc,0
        ret

start_only:
        ld a,JP_LINK_IDLE_DEFAULT
        call speech_start
        ld bc,0
        ret

count_up:
        defm "Counting up. One, two, three, four, five, six, seven, eight, nine, ten, "
        defm "eleven, twelve, thirteen, fourteen, fifteen, sixteen, seventeen, "
        defm "eighteen, nineteen, twenty."
count_up_end:
count_down:
        defm "Counting down. Twenty, nineteen, eighteen, seventeen, sixteen, fifteen, "
        defm "fourteen, thirteen, twelve, eleven, ten, nine, eight, seven, six, five, "
        defm "four, three, two, one."
count_down_end:

SP_QUEUE_SIZE   EQU count_up_end-count_up+8+60
        ASSERT count_down_end-count_down > 60

        INCLUDE "../../../protocol/joshua_proto.inc"
        INCLUDE "../../../next/lib/speech.asm"
