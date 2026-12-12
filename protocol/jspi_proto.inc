; SPDX-License-Identifier: MIT
; Copyright (c) 2026 Dan Gibson
; Joshua SPI file-transfer page layout and codes. Keep identical to jspi_proto.h.

; Page header, little-endian fields. Block follows at JS_HDR.
; Use as: DEFM JS_MAGIC
    DEFINE JS_MAGIC "JOSHSPI1"
JS_HDR                  EQU 32
JS_BLOCK_MAX            EQU 8160
; Next to Pi.
JS_OFF_SESSION          EQU 8
JS_OFF_STEP             EQU 10
JS_OFF_SEQ              EQU 11
JS_OFF_LEN              EQU 12
JS_OFF_FLEN             EQU 14
JS_OFF_BCRC             EQU 18
; Pi to Next: echoed session, answered seq, answer.
JS_OFF_ECHO             EQU 20
JS_OFF_ASEQ             EQU 22
JS_OFF_ANS              EQU 23
; Next-side tick byte.
JS_OFF_TICK             EQU 24
; Header CRC over bytes 8 to 19.
JS_OFF_HCRC             EQU 25

JS_STEP_HELLO           EQU 1
JS_STEP_NAME            EQU 2
JS_STEP_DATA            EQU 3
JS_STEP_END             EQU 4
JS_STEP_ABANDON         EQU 5

JS_ANS_GOOD             EQU 1
JS_ANS_FAILED           EQU 2

; Result codes.
JS_RC_OK                EQU 1
JS_RC_OPEN              EQU $20
JS_RC_READ              EQU $21
JS_RC_NOPAGE            EQU $30
JS_RC_HELLO             EQU $31
JS_RC_STEP              EQU $32
JS_RC_FAILED            EQU $33
JS_RC_ARGS              EQU $34
JS_RC_BREAK             EQU $40

; Timeouts and intervals in milliseconds.
JS_HELLO_MS             EQU 5000
JS_STEP_MS              EQU 10000
JS_TICK_MS              EQU 10
JS_ABANDON_MS           EQU 2000
JS_RELEASE_MS           EQU 5000
