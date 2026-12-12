; SPDX-License-Identifier: MIT
; A small game that speaks while it plays: the library is ticked from the
; frame interrupt and the game only queues lines.
; Build: sjasmplus --raw=game.bin game.asm
; Run:   CLEAR 32767: LOAD "game.bin" CODE 32768: RANDOMIZE USR 32768
;
; Catch the falling ball with the bat. O and P move the bat, Q quits, SPACE
; starts a new game after three misses. A catch says the score and a miss
; says "Missed.", unless this program's speech is still playing.
;
; The interrupt table is at 0xBE00 to 0xBF00 and the handler's jump at
; 0xBDBD: below 0xC000, so both stay mapped whatever NextZXOS pages in at
; 0xC000.

        ORG 0x8000

SP_QUEUE_SIZE   EQU 1100

IM2_TABLE       EQU 0xBE00
IM2_JUMP        EQU 0xBDBD
SCREEN          EQU 0x4000
ATTRS           EQU 0x5800
CHARS           EQU 23606           ; system variable: the font address - 256
ATTR_PLAIN      EQU 0x38            ; white paper, black ink
ATTR_BAT        EQU 0x08            ; blue paper
ATTR_BALL       EQU 0x10            ; red paper
BAT_ROW         EQU 22
BALL_TOP        EQU 2
BAT_MAX         EQU 29
DELAY_START     EQU 8
DELAY_MIN       EQU 2
MISSES_MAX      EQU 3

game:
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
        jr z,game_ms
        ld a,17
game_ms:
        ld (tick_ms),a
        pop af
        out (c),a
        ld a,JP_LINK_IDLE_DEFAULT
        call speech_start       ; before the handler can run
        call new_game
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
game_loop:
        halt
        call play
        jr nc,game_loop
        di
        im 1
        ei
        call speech_close
        xor a
        call speech_wait        ; until BYE is answered
        ld bc,0
        ret

; The frame handler: ticks the library, then the ROM's own handler.
frame:
        push af
        push bc
        push de
        push hl
        ld a,(tick_ms)
        call speech_tick
        pop hl
        pop de
        pop bc
        pop af
        jp 0x0038               ; the ROM's keyboard and frame counter

; One frame of the game. Out: carry set when Q is pressed.
play:
        ld hl,frames
        inc (hl)
        ld bc,0xFBFE
        in a,(c)
        rrca
        ccf
        ret c                   ; Q
        ld bc,(ATTR_PLAIN<<8)|ATTR_PLAIN
        call paint
        ld a,(gameOver)
        or a
        jr z,play_on
        ld bc,0x7FFE
        in a,(c)
        rrca
        call nc,new_game        ; SPACE
        jr play_draw
play_on:
        call move_bat
        call fall
        ld a,(score)            ; delay = 8 - score / 5, not below 2
        ld b,DELAY_START
play_div:
        sub 5
        jr c,play_delay
        dec b
        ld c,a
        ld a,b
        cp DELAY_MIN
        ld a,c
        jr nz,play_div
play_delay:
        ld a,b
        ld (delay),a
play_draw:
        ld bc,(ATTR_BAT<<8)|ATTR_BALL
        call paint
        call row0_text
        call row0_draw
        or a
        ret

; On odd frames O moves the bat left and P right.
move_bat:
        ld a,(frames)
        rrca
        ret nc
        ld bc,0xDFFE
        in e,(c)
        ld hl,batX
        bit 1,e
        jr nz,move_right
        ld a,(hl)
        or a
        jr z,move_right
        dec (hl)
move_right:
        bit 0,e
        ret nz
        ld a,(hl)
        cp BAT_MAX
        ret nc
        inc (hl)
        ret

; The ball falls a row every delay frames; on the bat's row it is caught or
; missed, and a new ball starts.
fall:
        ld hl,fallT
        inc (hl)
        ld a,(delay)
        dec a
        cp (hl)
        ret nc                  ; fallT < delay
        ld (hl),0
        ld hl,ballY
        inc (hl)
        ld a,(hl)
        cp BAT_ROW
        ret nz
        ld a,(batX)
        ld b,a
        ld a,(ballX)
        sub b
        cp 3
        jr nc,fall_miss         ; ballX < batX wraps above 2
        ld hl,score
        inc (hl)
        ld a,(hl)
        ld de,line
        call decimal
        call say_line
        jr new_ball
fall_miss:
        ld hl,misses
        inc (hl)
        ld a,(hl)
        cp MISSES_MAX
        jr nc,game_over
        ld hl,t_missed
        ld bc,t_missed_end-t_missed
        call say_optional
        jr new_ball

game_over:
        ld a,1
        ld (gameOver),a
        call speech_stop
        ld hl,t_over
        ld de,line
        ld bc,t_over_end-t_over
        ldir
        ld a,(score)
        call decimal
        ld a,'.'
        ld (de),a
        inc de
        call say_line_now
        jr new_ball

new_game:
        call speech_stop
        ld hl,t_ready
        ld bc,t_ready_end-t_ready
        call speech_say
        xor a
        ld (score),a
        ld (misses),a
        ld (fallT),a
        ld (gameOver),a
        ld a,14
        ld (batX),a
        ld a,DELAY_START
        ld (delay),a
        ld hl,0xACE1
        ld (seed),hl
        ld hl,SCREEN
        ld de,SCREEN+1
        ld bc,6143
        ld (hl),0
        ldir
        ld hl,ATTRS
        ld de,ATTRS+1
        ld bc,767
        ld (hl),ATTR_PLAIN
        ldir
new_ball:
        ld hl,(seed)            ; 16-bit xorshift: x ^= x << 7, x >> 9, x << 8
        ld a,h
        rra
        ld a,l
        rra
        xor h
        ld h,a
        ld a,l
        rra
        ld a,h
        rra
        xor l
        ld l,a
        xor h
        ld h,a
        ld (seed),hl
        ld a,l
        and 31
        ld (ballX),a
        ld a,BALL_TOP
        ld (ballY),a
        ret

; Say line up to DE, if nothing of this program is queued or playing.
say_line:
        call line_text
; Say HL, BC bytes, under the same condition.
say_optional:
        push hl
        push bc
        call speech_state
        ld a,b
        pop bc
        pop hl
        and 0x03                ; work waiting, or own speech not finished
        ret nz
        jp speech_say
; Say line up to DE.
say_line_now:
        call line_text
        jp speech_say
; Out: HL = line, BC = DE - line.
line_text:
        ld hl,line
        ex de,hl
        or a
        sbc hl,de
        ld b,h
        ld c,l
        ex de,hl
        ret

; A in decimal to DE, no leading zeros. Out: DE past the digits. Uses AF,
; BC, HL.
decimal:
        ld c,0                  ; nonzero once a digit is written
        ld b,100
        call decimal_digit
        ld b,10
        call decimal_digit
        add a,'0'
        ld (de),a
        inc de
        ret
decimal_digit:
        ld h,'0'
decimal_sub:
        sub b
        jr c,decimal_got
        inc h
        jr decimal_sub
decimal_got:
        add a,b
        ld l,a
        ld a,h
        cp '0'
        jr nz,decimal_put
        inc c
        dec c
        jr z,decimal_skip
decimal_put:
        ld (de),a
        inc de
        ld c,1
decimal_skip:
        ld a,l
        ret

; Bat cells to B, ball cell to C.
paint:
        ld a,(ballY)
        ld l,a
        ld h,0
        add hl,hl
        add hl,hl
        add hl,hl
        add hl,hl
        add hl,hl
        ld a,(ballX)
        or l
        ld l,a
        ld de,ATTRS
        add hl,de
        ld (hl),c
        ld a,(batX)
        add a,(ATTRS+BAT_ROW*32)&0xFF
        ld l,a
        ld h,(ATTRS+BAT_ROW*32)>>8
        ld (hl),b
        inc l
        ld (hl),b
        inc l
        ld (hl),b
        ret

; Row 0's text: SCORE at column 0, MISSED at 10, the link at 22.
row0_text:
        ld hl,row0
        ld de,row0+1
        ld bc,31
        ld (hl),' '
        ldir
        ld hl,t_score
        ld de,row0
        ld bc,t_score_end-t_score
        ldir
        ld a,(score)
        call decimal
        ld hl,t_misses
        ld de,row0+10
        ld bc,t_misses_end-t_misses
        ldir
        ld a,(misses)
        call decimal
        call speech_state
        ld hl,t_speech
        ld bc,t_speech_end-t_speech
        cp SP_UP
        jr z,row0_link
        cp SP_WAIT
        ret c                   ; OFF or OPENING: blank
        ld hl,t_nospeech
        ld bc,t_nospeech_end-t_nospeech
row0_link:
        ld de,row0+22
        ldir
        ret

; Row 0's text to the screen in the font CHARS names.
row0_draw:
        ld hl,row0
        ld de,SCREEN
row0_char:
        push hl
        ld l,(hl)
        ld h,0
        add hl,hl
        add hl,hl
        add hl,hl
        ld bc,(CHARS)
        add hl,bc               ; HL = the glyph
        push de
        ld b,8
row0_line:
        ld a,(hl)
        ld (de),a
        inc hl
        inc d                   ; next pixel line
        djnz row0_line
        pop de
        pop hl
        inc hl
        inc e
        bit 5,e
        jr z,row0_char          ; until column 32
        ret

tick_ms:        defb 20
score:          defb 0
misses:         defb 0
batX:           defb 0
ballX:          defb 0
ballY:          defb 0
gameOver:       defb 0
fallT:          defb 0
delay:          defb 0
frames:         defb 0
seed:           defw 0
row0:           defs 32
line:           defs 32

t_ready:        defm "Ready."
t_ready_end:
t_missed:       defm "Missed."
t_missed_end:
t_over:         defm "Game over. You scored "
t_over_end:
t_score:        defm "SCORE "
t_score_end:
t_misses:       defm "MISSED "
t_misses_end:
t_speech:       defm "SPEECH"
t_speech_end:
t_nospeech:     defm "NO SPEECH"
t_nospeech_end:

        INCLUDE "../../protocol/joshua_proto.inc"
        INCLUDE "../lib/speech.asm"

        ASSERT (IM2_JUMP>>8) == (IM2_JUMP&0xFF)
        ASSERT $ <= IM2_JUMP
