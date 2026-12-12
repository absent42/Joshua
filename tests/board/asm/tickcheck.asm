; SPDX-License-Identifier: MIT
; Board fixture: the library ticked from an IM 2 frame handler that times
; each tick in raster lines and, when asked, calls speech_restart in place of
; a tick while the state is DOWN.
; Build: tests/board/owed-card.ps1 (sjasmplus --raw=tickcheck.bin tickcheck.asm)
; Run:   CLEAR 32767: LOAD "tickcheck.bin" CODE 32768, then USR 32768 once.
;
; 0x8000  measure the raster lines of a frame at 28 MHz, start the library,
;         then tick it from the handler. BC = the frame's raster lines.
; 0x8003  say 1000 bytes of text. BC = 0, or the status.
; 0x8006  say "Restarted from the frame interrupt." BC = 0, or the status.
; 0x8009  BC = flags * 256 + link state.
; 0x800C  BC = speech_error.
; 0x800F  handler off: IM 1, no more ticks.
; 0x8012  byte: the most raster lines one tick took since it was set to 0.
; 0x8013  byte: set it to 1, and the handler, finding the state DOWN, calls
;         speech_restart in place of a tick and sets it back to 0.
; 0x8014  byte: speech_restart calls made by the handler.
; 0x8015  word: raster lines in a frame.
;
; The handler reads NR 0x1E and 0x1F through port 0x243B and puts the
; selection back before it returns. Lines are 228 T at 3.5 MHz in the 128K
; and +3 timings (zxula_timing.vhd: c_max_hc 455 at 7 MHz). The interrupt
; table is at 0xBE00 to 0xBF00 and the handler's jump at 0xBDBD.

        ORG 0x8000

SP_QUEUE_SIZE   EQU 1100

        jp init
        jp say_long
        jp say_short
        jp get_state
        jp get_error
        jp handler_off
max_lines:
        defb 0
arm:
        defb 0
restarts:
        defb 0
frame_lines:
        defw 0

IM2_TABLE       EQU 0xBE00
IM2_JUMP        EQU 0xBDBD

init:
        di
        ld bc,0x243B
        in a,(c)
        push af                 ; the selection, put back at the end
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
        ld a,0x07               ; NR 0x07 bits 1:0: the CPU speed set
        out (c),a
        inc b
        in a,(c)
        and 0x03
        ld e,a
        ld a,3                  ; 28 MHz: no raster line is missed
        out (c),a
        push de
        call frame_measure
        pop de
        ld bc,0x243B
        ld a,0x07
        out (c),a
        inc b
        out (c),e
        dec b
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
        ld bc,(frame_lines)
        ret

; The frame's raster lines: the last line before line 0 comes again, plus 1.
; Interrupts off. Uses AF, BC, DE, HL.
frame_measure:
        call line_now
        ld a,h
        or l
        jr nz,frame_measure     ; to line 0
fm_leave:
        call line_now
        ld a,h
        or l
        jr z,fm_leave           ; and past it
        ld de,0
fm_next:
        call line_now
        ld a,h
        or l
        jr z,fm_done
        or a
        sbc hl,de
        add hl,de
        jr c,fm_next            ; below the highest seen
        ld d,h
        ld e,l
        jr fm_next
fm_done:
        inc de
        ld (frame_lines),de
        ret

; HL = the raster line (NR 0x1E bit 0, NR 0x1F), read again when NR 0x1E
; changed meanwhile. Uses AF, BC.
line_now:
        ld bc,0x243B
        ld a,0x1E
        out (c),a
        inc b
        in h,(c)
        dec b
        ld a,0x1F
        out (c),a
        inc b
        in l,(c)
        dec b
        ld a,0x1E
        out (c),a
        inc b
        in a,(c)
        xor h
        and 0x01
        jr nz,line_now
        ld a,h
        and 0x01
        ld h,a
        ret

frame:
        push af
        push bc
        push de
        push hl
        ld bc,0x243B
        in a,(c)
        ld (sel_save),a
        ld a,(arm)
        or a
        jr z,fr_tick
        call speech_state
        cp SP_DOWN
        jr nz,fr_tick
        xor a
        ld (arm),a
        ld hl,restarts
        inc (hl)
        ld a,JP_LINK_IDLE_DEFAULT
        call speech_restart     ; in place of this frame's tick
        jr fr_out
fr_tick:
        call line_now
        push hl
        ld a,(tick_ms)
        call speech_tick
        call line_now
        pop de
        or a
        sbc hl,de
        jr nc,fr_lines
        ld de,(frame_lines)     ; the count wrapped at the frame's end
        add hl,de
fr_lines:
        ld a,h
        or a
        ld a,l
        jr z,fr_max
        ld a,0xFF
fr_max:
        ld hl,max_lines
        cp (hl)
        jr c,fr_out
        ld (hl),a
fr_out:
        ld bc,0x243B
        ld a,(sel_save)
        out (c),a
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
        jr say_hl

say_short:
        ld hl,restarted
        ld bc,restarted_end-restarted
say_hl:
        call speech_say
        ld c,a
        ld b,0
        ret

get_state:
        call speech_state
        ld c,a                  ; B = flags
        ret

get_error:
        call speech_error
        ld c,a
        ld b,0
        ret

handler_off:
        di
        im 1
        ei
        ld bc,0
        ret

tick_ms:        defb 20
sel_save:       defb 0
restarted:      defm "Restarted from the frame interrupt."
restarted_end:
phrase:         defm "The quick brown fox jumps over the dog. "
phrase_end:
long_text:
        defs 1000

        INCLUDE "../../../protocol/joshua_proto.inc"
        INCLUDE "../../../next/lib/speech.asm"

        ASSERT phrase_end-phrase == 40
        ASSERT max_lines == 0x8012 && arm == 0x8013 && restarts == 0x8014 && frame_lines == 0x8015
        ASSERT (IM2_JUMP>>8) == (IM2_JUMP&0xFF)
        ASSERT $ <= IM2_JUMP
