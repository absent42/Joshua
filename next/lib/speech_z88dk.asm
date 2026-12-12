; SPDX-License-Identifier: MIT
; Copyright (c) 2026 Dan Gibson
; z88dk wrapper for the speech library: section, exports and the C shims
; declared in speech.h. Code and variables share one section.
;
; Shims follow zsdcc's calling convention: a __z88dk_fastcall argument
; arrives in L (char) or HL (int, pointer); __z88dk_callee arguments are on
; the stack, first argument nearest, one byte per char, and the callee
; removes them; the result goes back in L (char) or HL.

        SECTION code_user

        PUBLIC speech_start, speech_tick, speech_add, speech_say
        PUBLIC speech_phoneme, speech_select, speech_param, speech_voice
        PUBLIC speech_stop, speech_close, speech_refresh, speech_state
        PUBLIC speech_error, speech_error_cmd, speech_room, speech_hello, speech_status
        PUBLIC speech_audio, speech_pump, speech_wait
        PUBLIC speech_attach, speech_leave, speech_defaults, speech_mark, speech_restart
        PUBLIC speech_more, speech_list, speech_listed

        PUBLIC _speech_start, _speech_tick, _speech_add, _speech_say
        PUBLIC _speech_phoneme, _speech_select, _speech_param, _speech_voice
        PUBLIC _speech_stop, _speech_close, _speech_refresh, _speech_state
        PUBLIC _speech_error, _speech_error_cmd, _speech_room, _speech_hello, _speech_status
        PUBLIC _speech_audio, _speech_pump, _speech_wait
        PUBLIC _speech_attach, _speech_leave, _speech_defaults, _speech_mark, _speech_restart
        PUBLIC _speech_more, _speech_list, _speech_listed

SP_QUEUE_SIZE           EQU 1100

        INCLUDE "../../protocol/joshua_proto.inc"
        INCLUDE "speech.asm"

; fastcall, char in L, no result
_speech_start:
        ld a,l
        jp speech_start

_speech_attach:
        ld a,l
        jp speech_attach

_speech_restart:
        ld a,l
        jp speech_restart

_speech_tick:
        ld a,l
        jp speech_tick

; fastcall, int in HL, no result
_speech_pump:
        ld b,h
        ld c,l
        jp speech_pump

; fastcall, char in L
_speech_audio:
        ld a,l
        call speech_audio
        ld l,a
        ret

_speech_select:
        ld a,l
        call speech_select
        ld l,a
        ret

_speech_wait:
        ld a,l
        call speech_wait
        ld l,a
        ret

_speech_defaults:
        ld a,l
        call speech_defaults
        ld l,a
        ret

; no argument
_speech_leave:
        jp speech_leave

_speech_stop:
        call speech_stop
        ld l,a
        ret

_speech_close:
        call speech_close
        ld l,a
        ret

_speech_refresh:
        call speech_refresh
        ld l,a
        ret

_speech_error:
        call speech_error
        ld l,a
        ret

_speech_error_cmd:
        call speech_error_cmd
        ld l,a
        ret

; state in the low byte, flags in the high byte
_speech_state:
        call speech_state
        ld l,a
        ld h,b
        ret

; these return HL as it comes
_speech_room:
        jp speech_room

_speech_hello:
        jp speech_hello

_speech_status:
        jp speech_status

_speech_mark:
        jp speech_mark

; callee (unsigned char id, unsigned char value)
_speech_param:
        pop hl
        ex (sp),hl              ; L = id, H = value
        ld a,l
        ld e,h
        call speech_param
        ld l,a
        ret

; fastcall, HL = NUL-terminated name. A name with no NUL in its first 32
; bytes is passed as length 32, which speech_voice refuses.
_speech_voice:
        push hl
        xor a
        ld bc,JP_VOICE_MAX+2
        cpir
        ld a,JP_VOICE_MAX+1
        sub c
        ld b,a                  ; length
        pop hl
        call speech_voice
        ld l,a
        ret

; state in the low byte, payload bytes in the high byte
_speech_listed:
        call speech_listed
        ld l,a
        ld h,b
        ret

; callee (unsigned char kind, unsigned int index, unsigned char *buf): five
; bytes after the return address, read in place and then dropped by moving SP
_speech_list:
        pop bc                  ; return address
        ld hl,0
        add hl,sp
        ld a,(hl)               ; kind
        inc hl
        ld e,(hl)
        inc hl
        ld d,(hl)               ; index
        inc hl
        ld sp,hl
        pop hl                  ; buf
        push bc
        call speech_list
        ld l,a
        ret

; callee (const void *p, unsigned int len)
_speech_add:
        xor a
        jr sp_c_utt
_speech_more:
        ld a,JP_CMD_PIECE
        jr sp_c_utt
_speech_phoneme:
        ld a,JP_CMD_PHONEME
        jr sp_c_utt
_speech_say:
        ld a,JP_CMD_SPEAK
sp_c_utt:
        pop de                  ; return address
        pop hl                  ; p
        pop bc                  ; len
        push de
        call sp_utt             ; shared body of the four
        ld l,a
        ret
