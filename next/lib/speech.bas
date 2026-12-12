' SPDX-License-Identifier: MIT
' Copyright (c) 2026 Dan Gibson
' Boriel ZX Basic binding of the speech library, for NextBuild.
'
'   #define SPEECH_QUEUE_SIZE 1100     optional, before the include; 1100 if not
'   #include "<path>/next/lib/speech.bas"
'
' The library is assembled in place from speech.asm; this file must stay in
' next/lib, beside it. The routines are those of docs/library.md under
' Boriel names: SpeechSay is speech_say, and so on. Status results are the
' library's A: JP_ST_OK (0) or a status code.
'
' Strings are passed as Boriel strings, any bytes: text for SpeechSay, engine
' data for SpeechPhoneme (CHR$ for codes). An empty string passes length 0.
'
' From an interrupt handler only SpeechTick, SpeechState, SpeechFlags,
' SpeechStatus, SpeechMark, SpeechRefresh, SpeechListed and SpeechListLen may
' be called; a tick uses at most 14 bytes of stack.
'
' NextBuild compiles with -W 150 -W 170 -W 190. Without those options zxbc
' reports W150 (parameter never used) and W190 (function should return a
' value) for these wrappers, which pass registers straight through, and
' W170 for those a program does not call.

#pragma once

#ifndef SPEECH_QUEUE_SIZE
#define SPEECH_QUEUE_SIZE 1100
#endif

ASM
        jp speech_bas_end
SP_QUEUE_SIZE EQU SPEECH_QUEUE_SIZE
#include "../../protocol/joshua_proto.inc"
#include "speech.asm"

; HL = Boriel string (0, or a 2-byte length then the bytes) to HL = bytes,
; BC = length.
speech_bas_str:
        ld a,h
        or l
        ld b,a
        ld c,a
        ret z
        ld c,(hl)
        inc hl
        ld b,(hl)
        inc hl
        ret
speech_bas_end:
END ASM

' After the library: the preprocessor would rewrite these names in its source.
#define JP_LINK_IDLE_DEFAULT 10
#define JP_VOICE_MAX 31
#define SP_OFF 0
#define SP_OPENING 1
#define SP_UP 2
#define SP_WAIT 3
#define SP_DOWN 4
#define SP_LIB_MAJOR 0
#define SP_LIB_MINOR 6
#define SP_CMD_LINK 255
#define SP_F_WORK 1
#define SP_F_OWN 2
#define SP_F_SPEAKING 4
#define JP_CMD_HELLO 0
#define JP_CMD_SELECT 1
#define JP_CMD_PARAM 2
#define JP_CMD_SPEAK 3
#define JP_CMD_PHONEME 4
#define JP_CMD_STOP 5
#define JP_CMD_STATUS 6
#define JP_CMD_BYE 7
#define JP_CMD_VOICE 8
#define JP_CMD_ROMS 9
#define JP_CMD_CURRAH 10
#define JP_CMD_APPEND 11
#define JP_CMD_LIST 12
#define JP_CMD_DEFAULTS 13
#define JP_CMD_MARK 14
#define JP_CMD_PIECE 15
#define JP_LIST_VOICES 0
#define JP_LIST_VARIANTS 1
#define JP_LIST_WORDS 2
#define SP_L_NONE 0
#define SP_L_PENDING 1
#define SP_L_READY 2
#define SP_L_FAIL 3
#define JP_ROM_CTS256A 1
#define JP_ROM_AL2 2
#define JP_ROM_012 8
#define JP_ROM_CURRAH 16
#define JP_MAX_REQ_PAYLOAD 1024
#define JP_PIECE_MAX 1023
#define JP_QUEUE_SLOTS 16
#define JP_ENG_ESPEAK 0
#define JP_ENG_PICO 1
' 2 unassigned
#define JP_ENG_SP0256 3
#define JP_ENG_TMS5220 4
#define JP_PARAM_RESET 0
#define JP_PARAM_PITCH 1
#define JP_PARAM_SPEED 2
' 3 and 4 unassigned
#define JP_PARAM_VOLUME 5
#define JP_ST_OK 0
#define JP_ST_TIMEOUT 240
#define JP_ST_NOLINK 241
#define JP_ST_NOROOM 242
#define JP_ST_SPEED 243
#define JP_ST_AUDIOLATE 246
#define JP_ST_AUDIOERR 247
#define JP_ST_NOROM 248
#define JP_ST_NODAEMON 249
#define JP_ST_AUDIOBUSY 250
#define JP_ST_NOENGINE 251
#define JP_ST_BADFRAME 252
#define JP_ST_FULL 253
#define JP_ST_INVALID 254

' FASTCALL: a UByte argument arrives in A, a UInteger in HL; the result goes
' back in A (UByte) or HL (UInteger).

SUB FASTCALL SpeechStart(ByVal idle AS UByte)
    ASM
        jp speech_start
    END ASM
END SUB

SUB FASTCALL SpeechAttach(ByVal idle AS UByte)
    ASM
        jp speech_attach
    END ASM
END SUB

SUB FASTCALL SpeechRestart(ByVal idle AS UByte)
    ASM
        jp speech_restart
    END ASM
END SUB

SUB FASTCALL SpeechTick(ByVal ms AS UByte)
    ASM
        jp speech_tick
    END ASM
END SUB

' Strings: the ordinary convention, so Boriel frees its copy of the string on
' return; the address is at IX+4. The result stays in A over the free.

FUNCTION SpeechAdd(ByVal text AS String) AS UByte
    ASM
        ld l,(ix+4)
        ld h,(ix+5)
        call speech_bas_str
        call speech_add
    END ASM
END FUNCTION

FUNCTION SpeechSay(ByVal text AS String) AS UByte
    ASM
        ld l,(ix+4)
        ld h,(ix+5)
        call speech_bas_str
        call speech_say
    END ASM
END FUNCTION

FUNCTION SpeechPhoneme(ByVal codes AS String) AS UByte
    ASM
        ld l,(ix+4)
        ld h,(ix+5)
        call speech_bas_str
        call speech_phoneme
    END ASM
END FUNCTION

' A piece of a stream of engine data; SpeechPhoneme ends the stream.
FUNCTION SpeechMore(ByVal codes AS String) AS UByte
    ASM
        ld l,(ix+4)
        ld h,(ix+5)
        call speech_bas_str
        call speech_more
    END ASM
END FUNCTION

' A name over 255 bytes is passed as 255 bytes long, which the library refuses.
FUNCTION SpeechVoice(ByVal name AS String) AS UByte
    ASM
        ld l,(ix+4)
        ld h,(ix+5)
        call speech_bas_str
        ld a,b
        or a
        ld b,c
        jr z,1f
        ld b,255
1:
        call speech_voice
    END ASM
END FUNCTION

FUNCTION FASTCALL SpeechSelect(ByVal engine AS UByte) AS UByte
    ASM
        jp speech_select
    END ASM
END FUNCTION

' The second argument is on the stack under the return address, its value in
' the high byte.
FUNCTION FASTCALL SpeechParam(ByVal id AS UByte, ByVal value AS UByte) AS UByte
    ASM
        pop hl
        ex (sp),hl
        ld e,h
        jp speech_param
    END ASM
END FUNCTION

FUNCTION FASTCALL SpeechDefaults(ByVal store AS UByte) AS UByte
    ASM
        jp speech_defaults
    END ASM
END FUNCTION

FUNCTION FASTCALL SpeechStop() AS UByte
    ASM
        jp speech_stop
    END ASM
END FUNCTION

FUNCTION FASTCALL SpeechClose() AS UByte
    ASM
        jp speech_close
    END ASM
END FUNCTION

SUB FASTCALL SpeechLeave()
    ASM
        jp speech_leave
    END ASM
END SUB

FUNCTION FASTCALL SpeechRefresh() AS UByte
    ASM
        jp speech_refresh
    END ASM
END FUNCTION

' The link state, SP_OFF to SP_DOWN.
FUNCTION FASTCALL SpeechState() AS UByte
    ASM
        jp speech_state
    END ASM
END FUNCTION

' The flags: SP_F_WORK, SP_F_OWN, SP_F_SPEAKING.
FUNCTION FASTCALL SpeechFlags() AS UByte
    ASM
        call speech_state
        ld a,b
    END ASM
END FUNCTION

FUNCTION FASTCALL SpeechError() AS UByte
    ASM
        jp speech_error
    END ASM
END FUNCTION

' The command (JP_CMD_*) of the status the last SpeechError returned, or
' SP_CMD_LINK.
FUNCTION FASTCALL SpeechErrorCmd() AS UByte
    ASM
        jp speech_error_cmd
    END ASM
END FUNCTION

FUNCTION FASTCALL SpeechRoom() AS UInteger
    ASM
        jp speech_room
    END ASM
END FUNCTION

' The address of the 6 HELLO bytes.
FUNCTION FASTCALL SpeechHello() AS UInteger
    ASM
        jp speech_hello
    END ASM
END FUNCTION

' The address of the 5 bytes of the last STATUS reply.
FUNCTION FASTCALL SpeechStatus() AS UInteger
    ASM
        jp speech_status
    END ASM
END FUNCTION

' Asks which word is being heard; the address of the 5 bytes of the last MARK
' reply, then this program's last ticket.
FUNCTION FASTCALL SpeechMark() AS UInteger
    ASM
        jp speech_mark
    END ASM
END FUNCTION

FUNCTION FASTCALL SpeechAudio(ByVal enable AS UByte) AS UByte
    ASM
        jp speech_audio
    END ASM
END FUNCTION

SUB FASTCALL SpeechPump(ByVal ms AS UInteger)
    ASM
        ld b,h
        ld c,l
        jp speech_pump
    END ASM
END SUB

' Queues a LIST of kind JP_LIST_* from the name at index; buf is the address
' of a 255-byte buffer, kept until SpeechListed is no longer SP_L_PENDING.
' The other two arguments are on the stack under the return address, index
' nearest.
FUNCTION FASTCALL SpeechList(ByVal kind AS UByte, ByVal index AS UInteger, ByVal buf AS UInteger) AS UByte
    ASM
        pop bc
        pop de
        pop hl
        push bc
        jp speech_list
    END ASM
END FUNCTION

' The state of the list: SP_L_NONE, SP_L_PENDING, SP_L_READY or SP_L_FAIL.
FUNCTION FASTCALL SpeechListed() AS UByte
    ASM
        jp speech_listed
    END ASM
END FUNCTION

' The payload bytes in the buffer: 0 unless SpeechListed is SP_L_READY.
FUNCTION FASTCALL SpeechListLen() AS UByte
    ASM
        call speech_listed
        ld a,b
    END ASM
END FUNCTION

FUNCTION FASTCALL SpeechWait(ByVal spoken AS UByte) AS UByte
    ASM
        jp speech_wait
    END ASM
END FUNCTION
