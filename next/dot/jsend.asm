; SPDX-License-Identifier: MIT
; Copyright (c) 2026 Dan Gibson
; .jsend dot command: send one file from the SD card to the Pi through one 8K RAM
; page that the Pi reads over SPI. No arguments: BASIC's a$ names the file, x$ the
; Pi destination. The result code is left in NR 0x7F (JS_RC_* in jspi_proto.inc).
;
; Page: 32-byte header (jspi_proto.inc), block from byte 32. A step is written as
; block, header bytes 8-19 (block CRC last), zero bytes 20-23, header CRC; the Pi
; acts only on a good header CRC, so the step is whole whenever that CRC is good.
;
; Border: blue and yellow stripes each answer poll and each 512 bytes of the block
; CRC, so a moving transfer and a stalled one look different; every exit puts back
; the border from BORDCR.
;
; Dot command rules (NextZXOS API, "Dot commands"): ORG 0x2000, 8K at most. Exit
; carry clear. Plain Z80 (the test harness runs no Z80N opcodes): Next registers
; are reached through ports 0x243B / 0x253B.
;
; Timing: counted loops at 28 MHz, T-states with no wait states, interrupts left
; as found. A core that adds a wait cycle to 28 MHz reads runs every time long.

        ORG 0x2000

        INCLUDE "../../protocol/jspi_proto.inc"

; esxDOS hooks: RST 0x08 then the hook code; from a dot command HL takes the
; place of IX (NextZXOS API, "The esxDOS-compatible API").
F_OPEN          EQU 0x9A
F_CLOSE         EQU 0x9B
F_READ          EQU 0x9D
F_FSTAT         EQU 0xA1
M_P3DOS         EQU 0x94            ; DE = call, C = bank, call's BC DE HL in the alternates
IDE_BANK        EQU 0x01BD          ; H = 0 ZX memory, L = reason; E = 8K page
BANK_ALLOC      EQU 0x0001          ; H = 0, L = rc_bank_alloc
BANK_FREE       EQU 0x0003          ; H = 0, L = rc_bank_free, E = page
ESX_DRIVE       EQU '*'             ; default drive
ESX_MODE_READ   EQU 0x01            ; esx_mode_read + esx_mode_open_exist
FSTAT_SIZE      EQU 7               ; 4-byte file size in the 11-byte F_FSTAT buffer

; System variables (0x5C00 on: MMU2, never the transfer page's slot)
BORDCR          EQU 0x5C48          ; bits 3-5 the border colour
VARS            EQU 23627
FRAMES          EQU 23672
SCR_CT          EQU 0x5C8C          ; scrolls left before the ROM asks scroll?

; Border stripes while it works, in the tape loader's data colours: A = a down
; counter, bit 0 clear blue (1), set yellow (6). Bits 3-4 (MIC, EAR) stay clear.
; Port 0xFE is decoded on A0 alone (zxnext.vhd:2916). 33 T.
        MACRO STRIPE
        rra                         ; 4
        sbc a,a                     ; 4
        and 7                       ; 7
        xor 1                       ; 7
        out (0xFE),a                ; 11
        ENDM

; Next registers (nextreg.txt)
NR_SELECT       EQU 0x243B
NR_SPEED        EQU 0x07            ; write bits 1:0 = speed, 11 = 28 MHz
NR_MMU3         EQU 0x53
NR_MMU5         EQU 0x55
NR_USER         EQU 0x7F
SPEED_28        EQU 3

; Keyboard half-rows (high byte of port 0xFE): bit 0 low = key down
ROW_CAPS        EQU 0xFE            ; CAPS SHIFT
ROW_SPACE       EQU 0x7F            ; SPACE

; Waits: POLLS polls a tick, one tick JS_TICK_MS at 28 MHz.
TICK_T          EQU 28000 * JS_TICK_MS
POLLS           EQU 100
POLL_T          EQU (TICK_T - 51) / POLLS       ; a tick is POLLS * poll + 51
WA_DELAY        EQU (POLL_T - 141 + 8) / 16     ; wait_ans poll: 141 + 16 * delay
WA_EXTRA        EQU 9                           ; answer that does not match: 147 T more
WR_DELAY        EQU (POLL_T - 68 + 8) / 16      ; wait_rel poll: 68 + 16 * delay
HELLO_TICKS     EQU JS_HELLO_MS / JS_TICK_MS
STEP_TICKS      EQU JS_STEP_MS / JS_TICK_MS
ABANDON_TICKS   EQU JS_ABANDON_MS / JS_TICK_MS
RELEASE_TICKS   EQU JS_RELEASE_MS / JS_TICK_MS

        ASSERT WA_DELAY > WA_EXTRA && WA_DELAY < 256 && WR_DELAY < 256

jsend:
        push ix
        ld (entry_sp),sp
        ld a,(BORDCR)
        rrca
        rrca
        rrca
        and 7
        ld (border),a
        ld a,(SCR_CT)
        ld (saved_scr_ct),a
        ld a,NR_SPEED
        call nr_read
        ld (saved_speed),a
        ld a,NR_SPEED
        ld e,SPEED_28
        call nr_write

; a$ and x$ into the dot's own buffers
        ld a,0x40 + 1               ; a$
        ld de,name_a
        call find_str
        jp c,err_args
        ld a,0x40 + 24              ; x$
        ld de,name_x
        call find_str
        jp c,err_args
        ld (x_len),a

        ld hl,(FRAMES)
        ld a,r
        xor l
        ld l,a
        ld (hdr_session),hl

; Open a$ before any wait, so a missing file is reported at once
        ld a,ESX_DRIVE
        ld b,ESX_MODE_READ
        ld hl,name_a
        rst 8
        defb F_OPEN
        jp c,err_open
        ld (handle),a
        ld a,1
        ld (file_open),a
        ld a,(handle)
        ld hl,fstat_buf
        rst 8
        defb F_FSTAT
        jp c,err_open
        ld hl,fstat_buf + FSTAT_SIZE
        ld de,flen
        ld bc,4
        ldir

; One 8K page from NextZXOS
        exx
        ld hl,BANK_ALLOC
        exx
        ld de,IDE_BANK
        ld c,7
        rst 8
        defb M_P3DOS
        jp nc,err_nopage
        ld a,e
        ld (page),a
        ld a,1
        ld (have_page),a
        ld a,e
        cp 10                       ; pages 10, 11 (bank 5) and 14 (bank 7) refused
        jp z,err_nopage
        cp 11
        jp z,err_nopage
        cp 14
        jp z,err_nopage

; MMU5 when SP is below 0xA000, else MMU3: never the stack's slot, and NextZXOS
; calls leave MMU3 and MMU5 in place (its own bas2txt dot uses the same rule).
        ld hl,0
        add hl,sp
        ld a,h
        cp 0xA0
        ld a,NR_MMU5
        ld ix,0xA000
        jr c,slot_set
        ld a,NR_MMU3
        ld ix,0x6000
slot_set:
        ld (page_base),ix           ; IX reloaded from here after each RST 8
        ld (mmu_reg),a
        call nr_read
        ld (saved_mmu),a
        call map_page
        ld a,1
        ld (mapped),a

        push ix
        pop hl
        ld b,JS_HDR
        xor a
clear_hdr:
        ld (hl),a
        inc hl
        djnz clear_hdr
        ld hl,magic
        push ix
        pop de
        ld bc,8
        ldir

; Hello
        ld a,JS_STEP_HELLO
        ld bc,0
        ld hl,zero4
        call send_step
        ld hl,HELLO_TICKS
        ld a,JS_RC_HELLO
        call wait_good

; Name: block x$, file length
        ld hl,name_x
        call block_addr
        ld bc,(x_len)
        ldir
        ld a,JS_STEP_NAME
        ld bc,(x_len)
        ld hl,flen
        call send_step
        call wait_step
        ld a,1
        ld (named),a

; Data: blocks of up to JS_BLOCK_MAX read straight into the page
        ld hl,flen
        ld de,left
        ld bc,4
        ldir
data_loop:
        ld bc,JS_BLOCK_MAX
        ld hl,(left + 2)
        ld a,h
        or l
        jr nz,data_read             ; 64K or more left
        ld hl,(left)
        ld a,h
        or l
        jr z,send_end
        sbc hl,bc                   ; carry clear from OR
        jr nc,data_read
        ld bc,(left)
data_read:
        ld (blk_len),bc
        call block_addr
        ex de,hl
        ld a,(handle)
        rst 8
        defb F_READ
        ld ix,(page_base)
        jp c,err_read
        ld hl,(blk_len)
        or a
        sbc hl,bc
        jp nz,err_read              ; file shorter than its length
        ld a,JS_STEP_DATA
        ld bc,(blk_len)
        ld hl,flen
        call send_step
        call wait_step
        ld bc,(blk_len)
        ld hl,(left)
        or a
        sbc hl,bc
        ld (left),hl
        ld hl,(left + 2)
        ld bc,0
        sbc hl,bc                   ; borrow from the low word
        ld (left + 2),hl
        call progress
        jr data_loop

send_end:
        ld a,JS_STEP_END
        ld bc,0
        ld hl,flen
        call send_step
        call wait_step
        ld a,JS_RC_OK
        jp finish

err_args:
        ld a,JS_RC_ARGS
        jp finish
err_open:
        ld a,JS_RC_OPEN
        jp finish
err_nopage:
        ld a,JS_RC_NOPAGE
        jp finish
err_read:
        call abandon
        ld a,JS_RC_READ
        jp finish

; BREAK: abandon once the name was answered, then wait for both keys up.
on_break:
        ld a,(named)
        or a
        call nz,abandon
        ld a,(border)               ; stripes stop while the keys are held
        out (0xFE),a
        ld hl,RELEASE_TICKS
        call wait_rel
        ld a,JS_RC_BREAK
        ; fall into finish

; finish: A = result code. Every exit: close the file, zero the header, restore
; the MMU register, a new line after any progress dots, free the page, restore
; the speed, code to NR 0x7F, SCR_CT, entry border.
finish:
        ld sp,(entry_sp)
        ld (result),a
        ld a,(file_open)
        or a
        jr z,fin_header
        ld a,(handle)
        rst 8
        defb F_CLOSE
fin_header:
        ld a,(mapped)
        or a
        jr z,fin_free
        ld ix,(page_base)
        push ix
        pop hl
        ld b,JS_HDR
        xor a
fin_zero:
        ld (hl),a
        inc hl
        djnz fin_zero
        call unmap_page
        ld a,(dotted)
        or a
        jr z,fin_free
        ld a,13                     ; new line after the progress dots
        call print_a
fin_free:
        ld a,(have_page)
        or a
        jr z,fin_speed
        ld a,(page)
        exx
        ld e,a
        ld hl,BANK_FREE
        exx
        ld de,IDE_BANK
        ld c,7
        rst 8
        defb M_P3DOS
fin_speed:
        ld a,(saved_speed)
        and 0x07                    ; bits 1:0 speed; bit 2 is the turbo bit on core 3.03
        ld e,a
        ld a,NR_SPEED
        call nr_write
        ld a,(result)
        ld e,a
        ld a,NR_USER
        call nr_write
        ld a,(saved_scr_ct)
        ld (SCR_CT),a
        ld a,(border)               ; the entry border, the last port 0xFE write
        out (0xFE),a
        pop ix
        xor a
        ret

; wait_step / wait_good: wait for the answer; good returns, anything else ends.
; wait_good: HL = limit in ticks, A = code on time-out.
wait_step:
        ld hl,STEP_TICKS
        ld a,JS_RC_STEP
wait_good:
        ld (timeout_rc),a
        ld c,1
        call wait_ans
        jp c,on_break
        or a
        jr z,wg_timeout
        dec a
        ret z                       ; JS_ANS_GOOD
        ld a,JS_RC_FAILED
        jp finish
wg_timeout:
        ld a,(timeout_rc)
        jp finish

; abandon: send the abandon step, wait up to JS_ABANDON_MS for its answer.
abandon:
        ld a,JS_STEP_ABANDON
        ld bc,0
        ld hl,zero4
        call send_step
        ld hl,ABANDON_TICKS
        ld c,0
        jp wait_ans

; send_step: A = step, BC = block length (block already at page + 32),
; HL -> 4-byte file length. Writes the header fields, zeroes 20-23, then the
; header CRC.
send_step:
        ld (hdr_step),a
        ld (hdr_len),bc
        ld de,hdr_flen
        ld bc,4
        ldir
        ld a,(hdr_seq)
        inc a
        jr nz,seq_set
        inc a                       ; after 255 comes 1
seq_set:
        ld (hdr_seq),a
        call block_addr
        ex de,hl
        ld bc,(hdr_len)
        ld de,0xFFFF
        call crc_bytes
        ld (hdr_bcrc),de
        ld hl,hdr
        ld bc,12
        ld de,0xFFFF
        call crc_bytes
        push de
        push ix
        pop hl
        ld de,JS_OFF_SESSION
        add hl,de
        ex de,hl
        ld hl,hdr
        ld bc,12
        ldir
        xor a
        ld (ix+JS_OFF_ECHO),a
        ld (ix+JS_OFF_ECHO+1),a
        ld (ix+JS_OFF_ASEQ),a
        ld (ix+JS_OFF_ANS),a
        pop de
        ld (ix+JS_OFF_HCRC),e
        ld (ix+JS_OFF_HCRC+1),d
        ret

; block_addr: DE = page + 32. HL kept.
block_addr:
        push ix
        ex (sp),hl
        ld de,JS_HDR
        add hl,de
        ex de,hl
        pop hl
        ret

; wait_ans: HL = limit in ticks, C = 1 to end on BREAK, 0 not. Raises the tick
; once a tick, changes the border stripe each poll. Out: carry set = BREAK; else
; A = answer byte, 0 = time-out. An answer counts when byte 23 is not 0 and bytes
; 20-22 equal the session and sequence.
; Poll, answer 0, no BREAK: 141 + 16 * WA_DELAY T (2797 T: 0.0999 ms at 28 MHz).
wait_ans:
wa_tick:
        ld b,POLLS                  ; 7
wa_poll:
        ld a,(ix+JS_OFF_ANS)        ; 19
        or a                        ; 4
        jr nz,wa_got                ; 7 / 12
        ld d,WA_DELAY               ; 7
wa_keys:
        ld a,ROW_CAPS               ; 7
        in a,(0xFE)                 ; 11
        ld e,a                      ; 4
        ld a,ROW_SPACE              ; 7
        in a,(0xFE)                 ; 11
        or e                        ; 4  bit 0 low: both down
        cpl                         ; 4
        and c                       ; 4
        jr nz,wa_break              ; 7
        ld a,b                      ; 4  the poll count picks the stripe
        STRIPE                      ; 33
wa_delay:
        dec d                       ; 4
        jr nz,wa_delay              ; 12 / 7
        djnz wa_poll                ; 13 / 8
        inc (ix+JS_OFF_TICK)        ; 23
        dec hl                      ; 6
        ld a,h                      ; 4
        or l                        ; 4
        jr nz,wa_tick               ; 12
        xor a                       ; carry clear
        ret
wa_break:
        scf
        ret
wa_got:                             ; 147 T over an empty poll, 144 T off the delay
        ld a,(ix+JS_OFF_ECHO)       ; 19
        xor (ix+JS_OFF_SESSION)     ; 19
        ld e,a                      ; 4
        ld a,(ix+JS_OFF_ECHO+1)     ; 19
        xor (ix+JS_OFF_SESSION+1)   ; 19
        or e                        ; 4
        ld e,a                      ; 4
        ld a,(ix+JS_OFF_ASEQ)       ; 19
        xor (ix+JS_OFF_SEQ)         ; 19
        or e                        ; 4
        ld d,WA_DELAY - WA_EXTRA    ; 7
        jr nz,wa_keys               ; 12
        ld a,(ix+JS_OFF_ANS)        ; carry clear from OR
        ret

; wait_rel: HL = limit in ticks; returns when CAPS SHIFT and SPACE are both up
; or at the limit. Raises the tick once a tick.
; Poll: 68 + 16 * WR_DELAY T (2804 T: 0.1001 ms at 28 MHz).
wait_rel:
wr_tick:
        ld b,POLLS                  ; 7
wr_poll:
        ld a,ROW_CAPS               ; 7
        in a,(0xFE)                 ; 11
        ld e,a                      ; 4
        ld a,ROW_SPACE              ; 7
        in a,(0xFE)                 ; 11
        and e                       ; 4
        rra                         ; 4  carry: both up
        ret c                       ; 5
        ld d,WR_DELAY               ; 7
wr_delay:
        dec d                       ; 4
        jr nz,wr_delay              ; 12 / 7
        djnz wr_poll                ; 13 / 8
        inc (ix+JS_OFF_TICK)        ; 23
        dec hl                      ; 6
        ld a,h                      ; 4
        or l                        ; 4
        jr nz,wr_tick               ; 12
        ret

; progress: add the block to the count; print '.' at each 128K.
progress:
        ld hl,(sent)
        ld bc,(blk_len)
        add hl,bc
        ld (sent),hl
        ld a,(sent + 2)
        adc a,0
        bit 1,a                     ; bit 17: 128K
        jr z,pg_keep
        ld (dotted),a               ; not 0: bit 1 set
        res 1,a
        ld (sent + 2),a
        call unmap_page             ; the print routines see the memory BASIC left
        ld a,'.'
        call print_a
        jp map_page
pg_keep:
        ld (sent + 2),a
        ret

; print_a: A = character, by RST 0x10, with SCR_CT set so the ROM never stops at
; scroll?. IX kept, HL lost.
print_a:
        ld hl,SCR_CT
        ld (hl),0xFF
        push ix
        rst 0x10
        pop ix
        ret

map_page:
        ld a,(page)
        jr mmu_set
unmap_page:
        ld a,(saved_mmu)
mmu_set:
        ld e,a
        ld a,(mmu_reg)
        ; fall into nr_write

; nr_write: A = register, E = value. nr_read: A = register, out A = value.
nr_write:
        ld bc,NR_SELECT
        out (c),a
        inc b
        out (c),e
        ret
nr_read:
        ld bc,NR_SELECT
        out (c),a
        inc b
        in a,(c)
        ret

; find_str: A = 0x40 + letter, DE = buffer. Copies the string variable and a 0
; to DE. Out: A = length; carry set when missing, empty or over 255 characters.
; Variable forms: ZX Spectrum BASIC variables area, ended by 0x80.
find_str:
        push de
        ld e,a
        ld hl,(VARS)
fs_next:
        ld a,(hl)
        cp 0x80
        jr z,fs_none
        cp e
        jr z,fs_found
        and 0xE0
        ld bc,6
        cp 0x60                     ; number, one letter
        jr z,fs_skip
        ld bc,19
        cp 0xE0                     ; FOR control variable
        jr z,fs_skip
        cp 0xA0                     ; number, longer name: last letter has bit 7
        jr z,fs_long
        cp 0x40                     ; string
        jr z,fs_len
        cp 0x80                     ; number array
        jr z,fs_len
        cp 0xC0                     ; character array
        jr z,fs_len
fs_none:
        pop de
        scf
        ret
fs_long:
        inc hl
        bit 7,(hl)
        jr z,fs_long
        ld bc,6
        jr fs_skip
fs_len:
        inc hl
        ld c,(hl)
        inc hl
        ld b,(hl)
        inc hl
fs_skip:
        add hl,bc
        jr fs_next
fs_found:
        inc hl
        ld c,(hl)
        inc hl
        ld b,(hl)
        inc hl
        pop de
        ld a,b
        or a
        jr nz,fs_bad                ; over 255
        ld a,c
        or a
        jr z,fs_bad                 ; empty
        push af                     ; A = length, carry clear
        ldir
        xor a
        ld (de),a
        pop af
        ret
fs_bad:
        scf
        ret

; crc_bytes: DE = CRC so far, HL = data, BC = length (0 allowed). Out: DE = CRC,
; HL past the data. CRC-16/CCITT-FALSE MSB first: crc = crc << 8 ^ T[crc >> 8 ^ b].
; 55 T a byte, 20 T a pair for the count: 65 T a byte; a border stripe each 512
; bytes (41 T). IX kept.
        MACRO CRC_BYTE
        ld a,(hl)                   ; 7
        inc hl                      ; 6
        xor d                       ; 4
        ld c,a                      ; 4
        ld a,(bc)                   ; 7  table high byte
        xor e                       ; 4
        ld d,a                      ; 4
        inc b                       ; 4
        ld a,(bc)                   ; 7  table low byte
        ld e,a                      ; 4
        dec b                       ; 4
        ENDM

crc_bytes:
        push ix
        ld a,c
        srl b
        rr c                        ; BC = pairs
        push bc
        pop ix
        ld b,crc_hi >> 8
        rra                         ; carry: odd length
        jr nc,crc_pairs
        CRC_BYTE
crc_pairs:
        ld a,ixl
        or a
        jr z,crc_lo0
        inc ixh                     ; IXL passes first, then 256 each IXH
crc_lo0:
        ld a,ixh
        or a
        jr z,crc_done
crc_loop:
        CRC_BYTE
        CRC_BYTE
        dec ixl                     ; 8
        jr nz,crc_loop              ; 12
        ld a,ixh                    ; each 512 bytes IXH picks the stripe
        STRIPE
        dec ixh
        jr nz,crc_loop
crc_done:
        pop ix
        ret

magic:
        DEFM JS_MAGIC
zero4:
        DEFB 0, 0, 0, 0

; CRC tables, high and low bytes on adjacent 256-byte pages
        ALIGN 256
crc_hi:
crc_i = 0
        DUP 256
crc_v = crc_i << 8
        DUP 8
crc_v = ((crc_v << 1) ^ (((crc_v >> 15) & 1) * 0x1021)) & 0xFFFF
        EDUP
        DEFB crc_v >> 8
crc_i = crc_i + 1
        EDUP
crc_lo:
crc_i = 0
        DUP 256
crc_v = crc_i << 8
        DUP 8
crc_v = ((crc_v << 1) ^ (((crc_v >> 15) & 1) * 0x1021)) & 0xFFFF
        EDUP
        DEFB crc_v & 0xFF
crc_i = crc_i + 1
        EDUP

; Header bytes 8-19 as sent, built here before they go to the page
hdr:
hdr_session:    DEFW 0
hdr_step:       DEFB 0
hdr_seq:        DEFB 0
hdr_len:        DEFW 0
hdr_flen:       DEFS 4
hdr_bcrc:       DEFW 0

entry_sp:       DEFW 0
page_base:      DEFW 0
saved_speed:    DEFB 0
border:         DEFB 0              ; the entry border colour, from BORDCR
saved_scr_ct:   DEFB 0              ; SCR_CT at entry
saved_mmu:      DEFB 0
mmu_reg:        DEFB 0
page:           DEFB 0
have_page:      DEFB 0
mapped:         DEFB 0
file_open:      DEFB 0
handle:         DEFB 0
named:          DEFB 0
dotted:         DEFB 0              ; not 0 once a progress dot was printed
result:         DEFB 0
timeout_rc:     DEFB 0
x_len:          DEFW 0
blk_len:        DEFW 0
flen:           DEFS 4
left:           DEFS 4
sent:           DEFS 3
fstat_buf:      DEFS 11
name_a:         DEFS 256
name_x:         DEFS 256
jsend_end:

        ASSERT jsend_end <= 0x4000
