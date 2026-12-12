; SPDX-License-Identifier: MIT
; Copyright (c) 2026 Dan Gibson
; Joshua wire protocol constants. Keep identical to joshua_proto.h.

JP_SYNC_REQ             EQU $AA
JP_SYNC_REP             EQU $A5
JP_MAX_REQ_PAYLOAD      EQU 1024
JP_MAX_REP_PAYLOAD      EQU 255
JP_PROTO_VERSION        EQU 2
JP_QUEUE_SLOTS          EQU 16
; HELLO reply payload length, the same in every protocol version: the Next finds the HELLO by it.
JP_HELLO_LEN            EQU 6
; HELLO request payload: protocol, client kind, version major, minor. These
; 4 bytes are the same in every protocol version.
JP_HELLO_REQ_LEN        EQU 4
; HELLO request byte 1: the kind of client.
JP_CLIENT_LIB           EQU 0
JP_CLIENT_LINK          EQU 1
JP_CLIENT_TOOL          EQU 2
JP_CLIENT_CURRAH        EQU 3
JP_CLIENT_OTHER         EQU 255
; Requests on the UART: a byte below $20, $7F, a double quote or one of
; $ & ' ( ) ; < > \ ` | } goes as JP_ESC then the byte XOR JP_ESC_XOR.
JP_ESC                  EQU $7D
JP_ESC_XOR              EQU $80
; joshua link: seconds without a request before it exits; 0 is no limit.
JP_LINK_IDLE_DEFAULT    EQU 10

JP_CMD_HELLO            EQU $00
JP_CMD_SELECT           EQU $01
JP_CMD_PARAM            EQU $02
JP_CMD_SPEAK            EQU $03
JP_CMD_PHONEME          EQU $04
JP_CMD_STOP             EQU $05
JP_CMD_STATUS           EQU $06
JP_CMD_BYE              EQU $07
JP_CMD_VOICE            EQU $08
JP_CMD_ROMS             EQU $09
JP_CMD_CURRAH           EQU $0A
JP_CMD_APPEND           EQU $0B
JP_CMD_LIST             EQU $0C
JP_CMD_DEFAULTS         EQU $0D
JP_CMD_MARK             EQU $0E
JP_CMD_PIECE            EQU $0F

; LIST request byte 0: the kind of name.
JP_LIST_VOICES          EQU $00
JP_LIST_VARIANTS        EQU $01
JP_LIST_WORDS           EQU $02

; PIECE request byte 0: the flags. FIRST starts a stream, LAST ends it; other bits are 0.
JP_PIECE_FIRST          EQU $01
JP_PIECE_LAST           EQU $02
; Most data bytes in one PIECE request.
JP_PIECE_MAX            EQU 1023

; CURRAH request byte 0: the form. PARSE is followed by 1 to 1023 characters, KEY by a key code.
JP_CURRAH_PARSE         EQU $00
JP_CURRAH_KEY           EQU $01
; CURRAH reply byte 0: the outcome. BAD is followed by the offset of the character, low byte first.
JP_CURRAH_OK            EQU $00
JP_CURRAH_BAD           EQU $01
JP_CURRAH_LONG          EQU $02
; Most bytes in a CURRAH OK reply.
JP_CURRAH_MAX           EQU 249

; HELLO byte 5 and ROMS reply: speech ROMs the daemon holds.
JP_ROM_CTS256A          EQU $01
JP_ROM_AL2              EQU $02
JP_ROM_012              EQU $08
JP_ROM_CURRAH           EQU $10

JP_ST_OK                EQU $00
JP_ST_AUDIOLATE         EQU $F6
JP_ST_AUDIOERR          EQU $F7
JP_ST_NOROM             EQU $F8
JP_ST_NODAEMON          EQU $F9
JP_ST_AUDIOBUSY         EQU $FA
JP_ST_NOENGINE          EQU $FB
JP_ST_BADFRAME          EQU $FC
JP_ST_FULL              EQU $FD
JP_ST_INVALID           EQU $FE

; Local library codes, never sent on the wire.
JP_ST_TIMEOUT           EQU $F0
JP_ST_NOLINK            EQU $F1
JP_ST_NOROOM            EQU $F2
JP_ST_SPEED             EQU $F3

JP_ENG_ESPEAK           EQU 0
JP_ENG_PICO             EQU 1
; 2 unassigned
JP_ENG_SP0256           EQU 3
JP_ENG_TMS5220          EQU 4

JP_PARAM_RESET          EQU 0
JP_PARAM_PITCH          EQU 1
JP_PARAM_SPEED          EQU 2
; 3 and 4 unassigned
JP_PARAM_VOLUME         EQU 5
JP_PARAM_COUNT          EQU 6
JP_VOICE_MAX            EQU 31
