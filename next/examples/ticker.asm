; SPDX-License-Identifier: MIT
; The library ticked from the frame interrupt, the way a game uses it.
; Build: sjasmplus --raw=ticker.bin ticker.asm
; Run:   CLEAR 32767: LOAD "ticker.bin" CODE 32768, then RANDOMIZE USR 32768
; once and PRINT USR of the other entries.
;
; 0x8000  start the library, then tick it from an IM 2 handler. May be
;         called again, for example after a 50 / 60 Hz change.
; 0x8003  say 1000 bytes of text. Returns 0, or the status.
; 0x8006  wait for the link, write 0x12 to port 0x243B, speak a phrase,
;         wait for it to end, then return the port 0x243B selection * 256
;         + NR 0xA2, or 65535 if the link did not come up.
; 0x8009  keep interrupts off for 15 seconds.
; 0x800C  returns flags * 256 + link state.
; 0x800F  write 0x12 to port 0x243B, wait 100 frames, return the selection.
; 0x8012  one byte: the milliseconds passed to each tick, 20 or 17.
; 0x8013  say "Shall we play a game?" and, from the frame handler, colour
;         the word being heard on screen line 0, where the caller has
;         printed the sentence at column 0. Only the sentence's own job is
;         coloured. Returns 0, the say status, 65535 if the link is not
;         up, or 65534 while this program's earlier speech is unfinished.
; 0x8016  one byte: how many times the coloured word changed.
; 0x8017  one byte: 1 while the colouring runs; it ends when the speech
;         has been heard, or after 1000 frames.
;
; The interrupt table is at 0xBE00 to 0xBF00 and the handler's jump at
; 0xBDBD: below 0xC000, so both stay mapped whatever NextZXOS pages in at
; 0xC000.

        ORG 0x8000

SP_QUEUE_SIZE   EQU 1100

        jp init
        jp say_long
        jp reg_test
        jp di_long
        jp get_state
        jp reg_control
tick_ms:
        defb 20
        jp words
w_count:
        defb 0
w_on:
        defb 0

IM2_TABLE       EQU 0xBE00
IM2_JUMP        EQU 0xBDBD
ATTR_LINE0      EQU 0x5800
ATTR_PLAIN      EQU 0x38            ; paper white, ink black
ATTR_WORD       EQU 0x0F            ; paper blue, ink white

init:
        di
        ld bc,0x243B
        in a,(c)
        push af
        ld a,0x05               ; NR 0x05 bit 2: 1 = 60 Hz
        out (c),a
        inc b
        in a,(c)
        dec b
        and 0x04
        ld a,20                 ; milliseconds a frame
        jr z,init_ms
        ld a,17
init_ms:
        ld (tick_ms),a
        pop af
        out (c),a
        ld a,JP_LINK_IDLE_DEFAULT
        call speech_start       ; before the handler can run
        ld hl,IM2_TABLE
        ld de,IM2_TABLE+1
        ld bc,256
        ld (hl),IM2_JUMP>>8
        ldir
        ld a,0xC3               ; JP frame
        ld (IM2_JUMP),a
        ld hl,frame
        ld (IM2_JUMP+1),hl
        ld a,IM2_TABLE>>8
        ld i,a
        im 2
        ei
        ld bc,0
        ret

; The handler reads no Next register and never writes port 0x243B, so it
; cannot disturb register code it interrupts.
frame:
        push af
        push bc
        push de
        push hl
        ld a,(tick_ms)
        call speech_tick
        ld a,(w_on)
        or a
        call nz,w_frame
        pop hl
        pop de
        pop bc
        pop af
        jp 0x0038               ; the ROM's keyboard and frame counter

say_long:
        ld de,long_text
        ld a,25
say_fill:
        ld hl,phrase
        ld bc,phrase_end-phrase
        ldir
        dec a
        jr nz,say_fill
        ld hl,long_text
        ld bc,1000
        call speech_say
        ld c,a
        ld b,0
        ret

reg_test:
        call speech_state
        cp SP_OPENING
        jr nz,reg_opened
        halt
        jr reg_test
reg_opened:
        cp SP_UP
        ld bc,0xFFFF
        ret nz
        ld bc,0x243B
        ld a,0x12
        out (c),a
        ld hl,phrase
        ld bc,phrase_end-phrase
        call speech_say
reg_wait:
        halt
        call speech_state
        cp SP_UP
        jr nz,reg_read
        ld a,b
        and 0x03
        jr nz,reg_wait
reg_read:
        ld bc,0x243B
        in h,(c)                ; the selection as the ticks left it
        ld a,0xA2
        out (c),a
        inc b
        in l,(c)
        ld b,h
        ld c,l
        ret

reg_control:
        ld bc,0x243B
        ld a,0x12
        out (c),a
        ld b,100
reg_frames:
        halt
        djnz reg_frames
        ld bc,0x243B
        in a,(c)
        ld c,a
        ld b,0
        ret

di_long:
        ld bc,0x243B
        in a,(c)
        push af
        ld a,0x07               ; NR 0x07 bits 5:4: CPU speed
        out (c),a
        inc b
        in a,(c)
        dec b
        rrca
        rrca
        rrca
        rrca
        and 0x03
        ld e,a
        pop af
        out (c),a
        di
        ld bc,15000             ; milliseconds
di_ms:
        ld hl,134               ; 26 T an iteration: about 1 ms at 3.5 MHz
        ld a,e
        or a
        jr z,di_wait
di_scale:
        add hl,hl
        dec a
        jr nz,di_scale
di_wait:
        dec hl
        ld a,h
        or l
        jr nz,di_wait
        dec bc
        ld a,b
        or c
        jr nz,di_ms
        ei
        ret                     ; BC = 0

get_state:
        call speech_state
        ld c,a                  ; B = flags
        ret

words:
        call speech_state
        ld e,b                  ; flags
        cp SP_UP
        ld bc,0xFFFF
        ret nz
        dec c                   ; BC = 0xFFFE
        bit 1,e
        ret nz                  ; own speech not finished: its ticket would be taken for the sentence's
        call speech_mark
        ld de,5
        add hl,de
        ld a,(hl)
        ld (w_tk0),a            ; the last ticket accepted before the sentence's
        ld hl,game
        ld bc,game_end-game
        call speech_say
        ld c,a
        ld b,0
        ret c                   ; BC = the status
        di                      ; the handler reads these
        call w_plain
        xor a
        ld (w_count),a
        ld (w_last),a
        ld (w_seen),a
        ld (w_phase),a
        ld hl,1000
        ld (w_left),hl
        inc a
        ld (w_on),a
        ei
        ret                     ; BC = 0

; From the frame handler while w_on is set: every second frame asks which
; word is heard and colours it. A word outside line 0 is not coloured.
w_frame:
        ld hl,(w_left)
        dec hl
        ld (w_left),hl
        ld a,h
        or l
        jr z,w_end
        ld hl,w_phase
        inc (hl)
        bit 0,(hl)
        ret nz
        call speech_mark        ; HL = ticket, position low, high, length, heard, own ticket
        ld a,(hl)
        ld de,5
        add hl,de
        cp (hl)
        jr nz,w_idle            ; another job heard, or none
        ld a,(w_tk0)
        cp (hl)
        ret z                   ; the sentence is not accepted yet
        dec hl
        ld a,(hl)
        or a
        jr z,w_idle
        ld (w_seen),a
        dec hl
        ld c,(hl)               ; C = length
        dec hl
        ld a,(hl)
        or a
        ret nz                  ; position 256 or more
        dec hl
        ld a,(hl)
        or a
        ret z                   ; before the first word
        ld hl,w_last
        cp (hl)
        ret z                   ; the same word
        ld (hl),a
        ld hl,w_count
        inc (hl)
        ld e,a
        call w_plain
        ld a,e
        dec a                   ; column
        cp 32
        ret nc
        ld l,a
        ld h,ATTR_LINE0>>8
        ld a,c
        or a
        ret z
        ld b,a
w_paint:
        ld (hl),ATTR_WORD
        inc l
        bit 5,l
        ret nz                  ; end of the line
        djnz w_paint
        ret
w_idle:
        ld a,(w_seen)
        or a
        ret z                   ; not heard yet
w_end:
        xor a
        ld (w_on),a
w_plain:                        ; line 0 back to plain. Uses B, HL.
        ld hl,ATTR_LINE0
        ld b,32
w_plain_1:
        ld (hl),ATTR_PLAIN
        inc l
        djnz w_plain_1
        ret

w_last: defb 0                  ; position of the word coloured
w_seen: defb 0                  ; the speech has been heard
w_phase:
        defb 0
w_left: defw 0                  ; frames before the colouring gives up
w_tk0:  defb 0                  ; the last ticket accepted before the sentence's
game:   defm "Shall we play a game?"
game_end:

phrase: defm "The quick brown fox jumps over the dog. "
phrase_end:
long_text:
        defs 1000

        INCLUDE "../../protocol/joshua_proto.inc"
        INCLUDE "../lib/speech.asm"

        ASSERT phrase_end-phrase == 40
        ASSERT tick_ms == 0x8012
        ASSERT w_count == 0x8016 && w_on == 0x8017
        ASSERT (IM2_JUMP>>8) == (IM2_JUMP&0xFF)
        ASSERT $ <= IM2_JUMP
