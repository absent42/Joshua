; SPDX-License-Identifier: MIT
; Currah MicroSpeech stand-in ROM stub, in the stock 48K ROM free area.
; The IM 1 handler's CALL at 0x004A is retargeted to CUR_INT. Plain Z80.

        INCLUDE "currah.inc"

        ORG CUR_PAGE

ERR_SP          EQU 23613
RAMTOP          EQU 23730
NR_MMU0         EQU 0x50
HO_TARGET       EQU 0x0EDF      ; usr0's final jump target
WS_FLAGS_INIT   EQU 0x02        ; the unit's power-on flags 0x82, bit 7 clear

        ASSERT $ == CUR_PAGE
stub_page:      DB 0            ; body page, patched by the writer; 0 = unarmed
                DB 0
        ASSERT $ == CUR_HAND
        jp hand_entry
        ASSERT $ == CUR_INT
        jp int_entry

; Interrupt entry, in place of KEYBOARD. The ROM handler has saved AF, BC,
; DE, HL; IY stays 0x5C3A. Saves IX, the alternate set and the 0x243B
; selection, then runs the body on its own stack with its page in slot 0.
int_entry:
        call ROM_KEYBOARD
        ld a,(stub_page)
        or a
        ret z
        push ix
        ex af,af'
        push af
        exx
        push bc
        push de
        push hl
        ld bc,0x243B
        in a,(c)
        push af                 ; selection
        ld a,NR_MMU0
        out (c),a
        inc b                   ; 0x253B
        ld a,(stub_page)
        out (c),a
        ld (BODY_SPSAVE),sp
        ld sp,BODY_STACK_TOP
        call BODY_ENTRY
        ld sp,(BODY_SPSAVE)
        ld bc,0x243B
        ld a,NR_MMU0
        out (c),a
        inc b                   ; 0x253B
        ld a,0xFF               ; ROM back in slot 0
        out (c),a
        dec b                   ; 0x243B
        pop af
        out (c),a
        pop hl
        pop de
        pop bc
        exx
        pop af
        ex af,af'
        pop ix
        ret

; Handover entry, jumped to by usr0's final JP in place of HO_TARGET.
; In: (SP) = the CLS return usr0 pushed, (ERR_SP) = the slot holding its
; main loop return. Lowers RAMTOP to NEW_RAMTOP, moves both words below it,
; seeds the workspace, arms the body, then continues as usr0 would.
hand_entry:
        di
        pop de                  ; CLS return
        ld hl,(ERR_SP)
        ld a,(hl)
        inc hl
        ld h,(hl)
        ld l,a                  ; word in the ERR_SP slot
        ld sp,NEW_RAMTOP-1
        push hl
        ld (ERR_SP),sp
        push de
        ld hl,NEW_RAMTOP
        ld (RAMTOP),hl
        ld (hl),0x3E
        ld hl,0
        ld (WS_HEAD+1),hl       ; 0xFF52/53
        ld hl,WS_HEAD
        ld (WS_PTR),hl
        ld hl,WS_FLAGS_INIT<<8
        ld (WS_FLAGS-1),hl      ; 0xFF56 = 0, flags
        ld a,(stub_page)
        or a
        jr z,.go
        ld bc,0x243B
        in e,(c)                ; selection
        ld d,NR_MMU0
        out (c),d
        inc b                   ; 0x253B
        out (c),a
        ld a,1
        ld (BODY_ARMED),a
        ld a,0xFF               ; ROM back in slot 0
        out (c),a
        dec b                   ; 0x243B
        out (c),e
.go:
        ei
        jp HO_TARGET

stub_end:
        ASSERT stub_end <= ROM_FREE_END
