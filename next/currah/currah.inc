; SPDX-License-Identifier: MIT
; Fixed addresses shared by the Currah stand-in, its writer, the launcher and the tests.

; Patched 48K ROM image
CUR_PAGE        EQU 0x386E      ; page byte, 0 = unarmed
CUR_HAND        EQU 0x3870      ; JP handover entry
CUR_INT         EQU 0x3873      ; JP interrupt entry
ROM_HOOK        EQU 0x004B      ; CALL operand retargeted to CUR_INT
ROM_KEYBOARD    EQU 0x02BF
ROM_FREE_END    EQU 0x3D00

; CURRAH file: dot, body page, writer, stub area
CF_DOT          EQU 0x0000      ; dot code, zero padded to CF_BODY
CF_BODY         EQU 0x2000      ; body.bin, zero padded to CF_WRITER
CF_WRITER       EQU 0x4000      ; writer.bin, zero padded to CF_STUB
CF_STUB         EQU 0x4100      ; stub.bin, 0xFF padded to STUB_AREA bytes
STUB_AREA       EQU 0x0492      ; ROM_FREE_END-CUR_PAGE
CF_SIZE         EQU 0x4592      ; CF_STUB+STUB_AREA

; Writer
WR_ORG          EQU 0xAE00      ; JP entry, USR 44544
WR_PAGE         EQU 0xAE03
WR_IMAGE        EQU 0xAF00      ; 48.rom patched by the CURRAH dot, 16384 bytes

; CURRAH dot failure code, above the image and below usr0.bin: PEEK 61439
DOT_STATUS      EQU 0xEFFF

; usr0.bin
USR0_JP         EQU 61693       ; JP 0x0EDF in the RAM copy at 61440

; Body version, sent in its HELLO: the Joshua release in which the body last changed
CB_VERSION_MAJOR EQU 0
CB_VERSION_MINOR EQU 6

; Body page
BODY_ARMED      EQU 0x0080
BODY_SPSAVE     EQU 0x0082
BODY_STACK_TOP  EQU 0x0600
BODY_ENTRY      EQU 0x0600      ; code only from here; 0x0000-0x05FF is data and stack

; Workspace
WS_FLAGS        EQU 0xFF57
WS_PTR          EQU 0xFF54
WS_HEAD         EQU 0xFF51
NEW_RAMTOP      EQU 0xFE57
BUF_CAPACITY    EQU 249
