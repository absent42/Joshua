; SPDX-License-Identifier: MIT
; Currah stand-in alt ROM writer. In the CURRAH file this code is padded to
; WR_IMAGE-WR_ORG bytes, then the patched 48K image at WR_IMAGE. The dot reads
; both from its own file to WR_ORG and pokes the body page at WR_PAGE; after
; SPECTRUM 48 BASIC calls USR WR_ORG with usr0.bin loaded at 61440.
; Out on refusal: BC = 1 when usr0.bin is not the expected version, BC = 2
; when no page is set; nothing is changed. Otherwise the alt ROM is written
; and it jumps into usr0.bin at 61441, never returning.
; Plain Z80. Next registers through ports 0x243B/0x253B.

        INCLUDE "currah.inc"

USR0_BASE       EQU 61440
USR0_SIG        EQU USR0_JP-8   ; 61685: 11 bytes ending with JP 0x0EDF
NR_MMU0         EQU 0x50
NR_MMU1         EQU 0x51
NR_ALTROM       EQU 0x8C
ALT_WRITE       EQU 0xF0        ; enable, write-only, lock ROM1 and ROM0
ALT_READ        EQU 0xB0        ; enable for reads, lock ROM1 and ROM0
ROM_PAGE        EQU 0xFF        ; MMU value that shows the ROM
ROM_SIZE        EQU 0x4000

        ORG WR_ORG
        jp writer
        ASSERT $ == WR_PAGE
page:   defb 0                  ; body page, set by the CURRAH dot

writer:
        ld hl,USR0_SIG
        ld de,usr0_sig
        ld b,usr0_sig_end-usr0_sig
wr_cmp:
        ld a,(de)
        cp (hl)
        jr nz,wr_bad_usr0
        inc hl
        inc de
        djnz wr_cmp
        ld a,(page)
        or a
        jr z,wr_no_page
        ld (WR_IMAGE+CUR_PAGE),a
        ld hl,CUR_HAND
        ld (USR0_JP+1),hl
        di
        ld bc,0x243B
        in a,(c)
        ld (save_sel),a
        ld a,NR_MMU0
        call nr_get
        ld (save_mmu0),a
        ld a,NR_MMU1
        call nr_get
        ld (save_mmu1),a
        ld a,NR_ALTROM
        call nr_get
        and 0x0F
        ld (save_alt),a
        ld de,NR_MMU0*256+ROM_PAGE
        call nr_set
        ld d,NR_MMU1
        call nr_set
        ld a,(save_alt)
        or ALT_WRITE
        ld e,a
        ld d,NR_ALTROM
        call nr_set
        ld hl,WR_IMAGE
        ld de,0
        ld bc,ROM_SIZE
        ldir
        ld bc,0x243B
        ld a,(save_alt)
        or ALT_READ
        ld e,a
        ld d,NR_ALTROM
        call nr_set
        ld a,(save_mmu0)
        ld e,a
        ld d,NR_MMU0
        call nr_set
        ld a,(save_mmu1)
        ld e,a
        ld d,NR_MMU1
        call nr_set
        ld a,(save_sel)
        out (c),a
        jp USR0_BASE+1

wr_bad_usr0:
        ld bc,1
        ret
wr_no_page:
        ld bc,2
        ret

; Read Next register A. In: BC = 0x243B. Out: A = value, BC = 0x243B.
nr_get:
        out (c),a
        inc b
        in a,(c)
        dec b
        ret

; Write E to Next register D. In: BC = 0x243B. Out: BC = 0x243B. Uses F.
nr_set:
        out (c),d
        inc b
        out (c),e
        dec b
        ret

; usr0.bin from NextZXOS, bytes at 61685 in its copy at 61440
usr0_sig:
        defb 0xED, 0x8A, 0x12, 0xB4, 0xED, 0x8A, 0x0D, 0x6B, 0xC3, 0xDF, 0x0E
usr0_sig_end:
        ASSERT usr0_sig_end-usr0_sig == USR0_JP+3-USR0_SIG

save_sel:       defb 0          ; port 0x243B
save_mmu0:      defb 0
save_mmu1:      defb 0
save_alt:       defb 0          ; NR 0x8C bits 3-0

        ASSERT $ <= WR_IMAGE
