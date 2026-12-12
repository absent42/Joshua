; SPDX-License-Identifier: MIT
; CURRAH dot command: prepares the Currah stand-in before the 48K handover.
; Usage: CLEAR 44543 then ../CURRAH -v <version>   launch, version from currah.bas
;        ../CURRAH -c                               check 48.rom only
; The CURRAH file holds this code in its first 8K, then the body page, the
; writer and the ROM stub area at the CF_* offsets in currah.inc. No ROM bytes:
; each launch patches a RAM copy of c:/machines/next/48.rom.
; Launch: refuses unless RAMTOP is below WR_ORG, then unless the version is
; CURRAH_VERSION. Reads 48.rom to WR_IMAGE and refuses unless its CRC-32 is the
; stock ROM's. Opens the link, checks the Pi holds the AL2 and Currah ROMs,
; selects the sp0256 engine with the currah voice, each answered before the
; next step, sets the tape-in flags to
; 0, takes an 8K page from NextZXOS, reads the body from its own file into it,
; the writer to WR_ORG and the stub area to WR_IMAGE+CUR_PAGE, sends the spoken
; greeting, retargets the
; ROM_HOOK CALL to CUR_INT and pokes the page number into the writer at
; WR_PAGE. The link stays open: no BYE. Its idle limit is LINK_IDLE seconds;
; the stand-in sends a request more often than that.
; Check (-c): reads 48.rom in CHUNK pieces through chunk_buf with the same
; CRC-32 check. No RAMTOP or version check, no link, no page, nothing written
; outside this 8K.
; Any failure exits with a one-line error; a page already taken is freed and
; a link already started is closed.
; In launch mode past the RAMTOP check a failure also stores its code at
; DOT_STATUS for the launcher: the byte before each message, or FAIL_ESX for an
; esxDOS error. Check mode stores it in status_sink instead.
; Build: scripts/build-next.ps1 currah, which first writes
; build/speech_dot.asm for the INCLUDE below; then the pack step.
;
; Dot command rules as next/dot/speak.asm: ORG 0x2000, 8K at most, HL =
; arguments or 0; exit carry clear = OK, carry set with A = esxDOS error,
; or carry set, A = 0, HL = message with bit 7 on the last character.
; Plain Z80. Code, variables, buffers and the CRC table all sit in the 8K at
; 0x2000.

        ORG 0x2000

; esxDOS hooks (NextZXOS API, "The esxDOS-compatible API"); HL replaces IX
M_TAPEIN        EQU 0x8B
M_GETHANDLE     EQU 0x8D
M_P3DOS         EQU 0x94
F_OPEN          EQU 0x9A
F_CLOSE         EQU 0x9B
F_READ          EQU 0x9D
F_SEEK          EQU 0x9F
SEEK_SET        EQU 0               ; esx_seek_set
ESX_MODE_READ   EQU 0x01            ; esx_mode_read, esx_mode_open_exist
TAPE_FLAGS      EQU 6               ; M_TAPEIN in_flags: set flags to A

RAMTOP          EQU 23730           ; system variable

; IDE_BANK through M_P3DOS: H' = rc_banktype_zx, L' = reason, E' = page, RAM7
IDE_BANK        EQU 0x01BD
BANK_ZX         EQU 0               ; rc_banktype_zx
RC_BANK_ALLOC   EQU 1
RC_BANK_FREE    EQU 3
P3DOS_RAM       EQU 7

NR_MMU7         EQU 0x57
SLOT7           EQU 0xE000
PAGE_SIZE       EQU 0x2000
CHUNK           EQU 512
ROMS_NEEDED     EQU JP_ROM_AL2|JP_ROM_CURRAH
LINK_IDLE       EQU 255             ; seconds
SP_QUEUE_SIZE   EQU 64              ; SELECT, VOICE and BYE records

; 48.rom: stock CRC-32 (zlib) 0xDDEE531F; CRC_RESIDUE is the register value
; before the final xor with 0xFFFFFFFF
ROM_SIZE        EQU 16384
CRC_RESIDUE     EQU 0x2211ACE0
CRC_POLY        EQU 0xEDB88320      ; reflected

; parse_args results
ARG_BAD         EQU 0
ARG_CHECK       EQU 1
ARG_LAUNCH      EQU 2

currah:
        ld (err_sp),sp
        call parse_args
        cp ARG_CHECK
        jp z,check
        ld b,a                      ; B = ARG_BAD or ARG_LAUNCH
        ld hl,(RAMTOP)
        ld de,WR_ORG
        or a
        sbc hl,de
        ld hl,msg_clear
        jp nc,fail_text             ; RAMTOP >= WR_ORG: DOT_STATUS not protected
        ld hl,DOT_STATUS
        ld (status_at),hl
        ld a,b
        cp ARG_LAUNCH
        ld hl,msg_differ
        jp nz,fail_msg
        ld hl,WR_IMAGE
        ld de,CHUNK                 ; pieces end to end: the whole ROM at WR_IMAGE
        call read_rom
        ld a,1
        ld (link_on),a
        ld a,LINK_IDLE
        call speech_start
        call wait_sent              ; one open attempt
        jr nc,opened
        cp JP_ST_NOLINK
        ld hl,msg_nopi
        jp z,fail_msg
        jp fail_status
opened:
        call speech_hello
        ld de,5
        add hl,de
        ld a,(hl)                   ; HELLO ROM features
        and ROMS_NEEDED
        cp ROMS_NEEDED
        ld hl,msg_noroms
        jp nz,fail_msg
        ld a,JP_ENG_SP0256
        call speech_select
        call nc,wait_sent
        jp c,fail_status
        ld hl,voice
        ld b,voice_end-voice
        call speech_voice
        call nc,wait_sent
        jp c,fail_status
        ld b,TAPE_FLAGS
        xor a                       ; no SCREEN$ pause, no simulation
        rst 0x08
        defb M_TAPEIN
        jp c,fail_esx
        ld l,RC_BANK_ALLOC
        call ide_bank
        ld hl,msg_nopage
        jp nc,fail_msg              ; +3DOS: carry clear = error
        ld a,e
        ld (page),a
        call load_file
        ld hl,greet
        ld bc,greet_end-greet
        call speech_say             ; spoken by the Pi while the launcher waits
        call nc,wait_sent
        jr nc,greeted
        call free_page
        jp fail_status
greeted:
        ld hl,CUR_INT
        ld (WR_IMAGE+ROM_HOOK),hl   ; the interrupt CALL operand
        ld a,(page)
        ld (WR_PAGE),a              ; after the read: the writer holds 0 here
        ld sp,(err_sp)
        xor a
        ret

; -c: every piece to chunk_buf.
check:
        ld hl,chunk_buf
        ld de,0
        call read_rom
        xor a
        ret

; Tick the library until everything queued is answered or the open attempt
; has failed. Out: carry clear; or carry set and A = status.
wait_sent:
        xor a
        jp speech_wait

; Close the link if this run started it, so the Pi's console is not held
; for LINK_IDLE seconds. Keeps AF and HL.
close_link:
        push af
        push hl
        ld a,(link_on)
        or a
        jr z,cl_done
        call speech_close
        call wait_sent
cl_done:
        pop hl
        pop af
        ret

; Errors. A = library status -> message exit.
fail_status:
        ld hl,st_table
fs_loop:
        ld c,(hl)
        inc c
        dec c
        jr z,fs_default
        inc hl
        cp c
        jr z,fs_found
        inc hl
        inc hl
        jr fs_loop
fs_found:
        ld a,(hl)
        inc hl
        ld h,(hl)
        ld l,a
        jr fail_msg
fs_default:
        ld hl,msg_linklost          ; TIMEOUT, NOLINK and anything else
; Custom message exit, HL = message. Unwinds the stack to the entry level.
fail_msg:
        call close_link
        dec hl
        ld a,(hl)                   ; failure code before the message
        inc hl
        ld de,(status_at)
        ld (de),a
fail_text:
        ld sp,(err_sp)
        xor a
        scf
        ret
; esxDOS error exit, A = error code.
fail_esx:
        call close_link
        ld sp,(err_sp)
        ld b,a
        ld a,FAIL_ESX
        ld hl,(status_at)
        ld (hl),a
        ld a,b
        scf
        ret

; Arguments at HL (0 = none), ending at 0x00, 0x0D or ':'. Leading and
; trailing spaces are skipped. Out: A = ARG_CHECK for "-c", ARG_LAUNCH for
; "-v " then CURRAH_VERSION, ARG_BAD for anything else.
parse_args:
        ld a,h
        or l
        ret z                       ; ARG_BAD
pa_lead:
        ld a,(hl)
        cp ' '
        jr nz,pa_opt
        inc hl
        jr pa_lead
pa_opt:
        cp '-'
        jr nz,pa_bad
        inc hl
        ld a,(hl)
        inc hl
        cp 'c'
        ld c,ARG_CHECK
        jr z,pa_end
        cp 'v'
        jr nz,pa_bad
        ld a,(hl)
        cp ' '
        jr nz,pa_bad
        inc hl
        ld de,CURRAH_VERSION
        ld b,CURRAH_VERSION_END-CURRAH_VERSION
pa_ver:
        ld a,(de)
        cp (hl)
        jr nz,pa_bad
        inc de
        inc hl
        djnz pa_ver
        ld c,ARG_LAUNCH
pa_end:                             ; C = result if only spaces follow
        ld a,(hl)
        inc hl
        cp ' '
        jr z,pa_end
        or a
        jr z,pa_ok
        cp 0x0D
        jr z,pa_ok
        cp ':'
        jr nz,pa_bad
pa_ok:
        ld a,c
        ret
pa_bad:
        xor a                       ; ARG_BAD
        ret

; Open c:/machines/next/48.rom and read ROM_SIZE bytes in CHUNK pieces, the
; first to HL, each next one DE bytes further on, with a CRC-32 over each
; piece; close it. Returns if it is the stock ROM. Otherwise exits: not found
; (any F_OPEN error), not stock (CRC, or fewer bytes than ROM_SIZE), or an
; esxDOS read error. The handle is closed on every path after F_OPEN.
read_rom:
        ld (rom_dst),hl
        ld (rom_step),de
        call make_table
        ld hl,0xFFFF
        ld (crc),hl
        ld (crc+2),hl
        ld a,'*'
        ld hl,rom_name
        ld b,ESX_MODE_READ
        rst 0x08
        defb F_OPEN
        ld hl,msg_norom48
        jp c,fail_msg
        ld (rom_handle),a
        ld a,ROM_SIZE/CHUNK
        ld (rom_left),a
rr_piece:
        ld a,(rom_handle)
        ld hl,(rom_dst)
        ld bc,CHUNK
        rst 0x08
        defb F_READ
        jr c,rr_esx
        ld hl,CHUNK
        or a
        sbc hl,bc
        jr nz,rr_short
        ld hl,(rom_dst)
        ld b,CHUNK>>8
        call crc_pages
        ld hl,(rom_dst)
        ld de,(rom_step)
        add hl,de
        ld (rom_dst),hl
        ld hl,rom_left
        dec (hl)
        jr nz,rr_piece
        call rr_close
        ld hl,(crc)
        ld de,CRC_RESIDUE&0xFFFF
        or a
        sbc hl,de
        jr nz,rr_not_stock
        ld hl,(crc+2)
        ld de,0xFFFF&(CRC_RESIDUE>>16)
        sbc hl,de                   ; carry clear: the low word matched
        ret z
        jr rr_not_stock
rr_short:
        call rr_close
rr_not_stock:
        ld hl,msg_not_stock
        jp fail_msg
rr_esx:
        push af
        call rr_close
        pop af
        jp fail_esx
rr_close:
        ld a,(rom_handle)
        rst 0x08
        defb F_CLOSE
        ret

; crc_tab: the 256 CRC-32 entries, byte n of entry i at crc_tab+n*256+i.
; Changes AF, BC, DE, HL.
make_table:
        ld hl,crc_tab               ; L = entry
mt_entry:
        push hl
        ld e,l                      ; BCDE = entry, B high
        ld d,0
        ld b,d
        ld c,d
        ld l,8
mt_bit:
        srl b
        rr c
        rr d
        rr e
        jr nc,mt_next
        ld a,b
        xor 0xFF&(CRC_POLY>>24)
        ld b,a
        ld a,c
        xor 0xFF&(CRC_POLY>>16)
        ld c,a
        ld a,d
        xor 0xFF&(CRC_POLY>>8)
        ld d,a
        ld a,e
        xor CRC_POLY&0xFF
        ld e,a
mt_next:
        dec l
        jr nz,mt_bit
        pop hl
        ld (hl),e
        inc h
        ld (hl),d
        inc h
        ld (hl),c
        inc h
        ld (hl),b
        ld a,h
        sub 3
        ld h,a
        inc l
        jr nz,mt_entry
        ret

; CRC-32 of B*256 bytes at HL, HL 256-aligned, into (crc). Changes AF, BC,
; DE, HL.
crc_pages:
        ld a,b
        ld (crc_left),a
        ld de,(crc)                 ; BCDE = CRC, B high
        ld bc,(crc+2)
cp_byte:
        ld a,(hl)
        inc hl
        push hl
        xor e
        ld l,a
        ld h,crc_tab>>8
        ld a,(hl)
        xor d
        ld e,a
        inc h
        ld a,(hl)
        xor c
        ld d,a
        inc h
        ld a,(hl)
        xor b
        ld c,a
        inc h
        ld b,(hl)
        pop hl
        ld a,l
        or a
        jr nz,cp_byte
        ld a,(crc_left)
        dec a
        ld (crc_left),a
        jr nz,cp_byte
        ld (crc),de
        ld (crc+2),bc
        ret

; IDE_BANK in ZX memory through M_P3DOS. In: L = reason, E = page for
; RC_BANK_FREE. Out: carry set = OK, E = page for RC_BANK_ALLOC; carry clear =
; error. BC', DE' and HL' are kept; other registers change.
ide_bank:
        ld a,e
        exx
        push bc
        push de
        push hl
        ld e,a                      ; E' = page
        exx
        ld a,l
        exx
        ld l,a                      ; L' = reason
        ld h,BANK_ZX
        exx
        ld de,IDE_BANK
        ld c,P3DOS_RAM
        rst 0x08
        defb M_P3DOS
        exx
        pop hl
        pop de
        pop bc
        exx
        ret

; Return the page to NextZXOS. Keeps AF.
free_page:
        push af
        ld a,(page)
        ld e,a
        ld l,RC_BANK_FREE
        call ide_bank
        pop af
        ret

; From the dot's own file: the PAGE_SIZE bytes at CF_BODY in CHUNK pieces
; through chunk_buf into the page, then CF_STUB-CF_WRITER bytes at CF_WRITER
; to WR_ORG and the STUB_AREA bytes after them to WR_IMAGE+CUR_PAGE. A read
; short of the count asked is a truncated file. F_CLOSE on every path after
; M_GETHANDLE; the page is freed on every failure.
load_file:
        rst 0x08
        defb M_GETHANDLE            ; A = handle, Fc = 0
        ld (handle),a
        ld de,CF_BODY
        call seek
        jr c,lf_fail
        ld hl,0
        ld (offset),hl
lf_body:
        ld hl,chunk_buf
        ld bc,CHUNK
        call lf_read
        ld (count),bc
        call copy_chunk
        ld a,(offset+1)
        cp PAGE_SIZE>>8
        jr nz,lf_body
        ld de,CF_WRITER
        call seek
        jr c,lf_fail
        ld hl,WR_ORG
        ld bc,CF_STUB-CF_WRITER
        call lf_read
        ld hl,WR_IMAGE+CUR_PAGE
        ld bc,STUB_AREA
        call lf_read
lf_close:
        ld a,(handle)
        rst 0x08
        defb F_CLOSE
        ret
lf_short:
        call lf_close
        call free_page
        xor a
        ld (WR_PAGE),a              ; a partial read must not leave a page number
        ld hl,msg_short
        jp fail_msg
lf_fail:
        push af
        call lf_close
        pop af
        call free_page
        jp fail_esx

; F_READ BC bytes from the own file to HL. Returns with BC = count if all
; came; else exits through lf_fail or lf_short.
lf_read:
        push bc
        ld a,(handle)
        rst 0x08
        defb F_READ
        pop hl
        jr c,lf_fail
        or a
        sbc hl,bc
        jr nz,lf_short
        ret

; F_SEEK the handle to DE from the start of the file. Out: carry set = error,
; A = esxDOS error.
seek:
        ld a,(handle)
        ld bc,0
        ld l,SEEK_SET
        rst 0x08
        defb F_SEEK
        ret

; Copy (count) bytes, 1..CHUNK, from chunk_buf to (offset) in the page via
; slot 7, then advance (offset). Interrupts are off from before the first
; port 0x243B write, and the stack is not touched while the page is mapped,
; so a stack in slot 7 is safe. NR 0x57 and the port 0x243B selection are
; restored. The dot is entered with interrupts on: EI on exit.
copy_chunk:
        di
        ld bc,0x243B
        in a,(c)
        ld (save_sel),a
        ld a,NR_MMU7
        out (c),a
        inc b                       ; 0x253B
        in a,(c)
        ld (save_mmu7),a
        ld a,(page)
        out (c),a                   ; slot 7 = page
        ld hl,(offset)
        ld de,SLOT7
        add hl,de
        ex de,hl
        ld hl,chunk_buf
        ld bc,(count)
        ldir
        ld a,d
        sub SLOT7>>8                ; DE - SLOT7, 0x10000 gives PAGE_SIZE
        ld d,a
        ld (offset),de
        ld bc,0x253B
        ld a,(save_mmu7)
        out (c),a
        dec b                       ; 0x243B
        ld a,(save_sel)
        out (c),a
        ei
        ret

; Status, message
st_table:
        defb JP_ST_NODAEMON
        defw msg_nodaemon
        defb JP_ST_NOENGINE
        defw msg_noengine
        defb JP_ST_NOROM
        defw msg_norom
        defb JP_ST_INVALID
        defw msg_invalid
        defb JP_ST_SPEED
        defw msg_speed
        defb 0

voice:  defm "currah"
voice_end:
greet:  defm "gr(ee)ti(ng)z"         ; Currah string for "greetings"
greet_end:

; Launcher version this dot belongs to: currah.bas runs ../CURRAH -v <it>
CURRAH_VERSION: defm "0.6"
CURRAH_VERSION_END:

rom_name:       defm "c:/machines/next/48.rom", 0

; Messages: DC sets bit 7 on the last character. The byte before each is its
; failure code, read by the launcher (currah.txt) from DOT_STATUS.
FAIL_ESX        EQU 10
msg_clear:      dc "CLEAR 44543 first"
                defb 1
msg_short:      dc "CURRAH file too short"
                defb 2
msg_nopi:       dc "Pi not found"
                defb 3
msg_nodaemon:   dc "Speech daemon not running"
                defb 4
msg_noengine:   dc "Engine not installed"
                defb 5
msg_norom:      dc "ROM not installed"
                defb 6
msg_invalid:    dc "Not accepted by engine"
                defb 7
msg_linklost:   dc "Link lost"
                defb 8
msg_noroms:     dc "Pi lacks the AL2 or Currah ROM"
                defb 9
msg_nopage:     dc "No free 8K page"
                defb 11
msg_norom48:    dc "48.rom not found"
                defb 12
msg_not_stock:  dc "48.rom is not the stock ROM"
                defb 13
msg_differ:     dc "CURRAH and currah.bas differ"
                defb 14
msg_speed:      dc "Speed differs: switch off/on"

; Variables
err_sp:         defw 0              ; SP on entry
status_at:      defw status_sink    ; DOT_STATUS once launch passes RAMTOP
status_sink:    defb 0
handle:         defb 0
link_on:        defb 0              ; 1 = speech_start was called
page:           defb 0
offset:         defw 0              ; bytes copied into the page
count:          defw 0              ; bytes in chunk_buf
save_sel:       defb 0              ; port 0x243B
save_mmu7:      defb 0
rom_handle:     defb 0
rom_dst:        defw 0              ; where the next 48.rom piece goes
rom_step:       defw 0              ; added to rom_dst after each piece
rom_left:       defb 0              ; pieces still to read
crc:            defs 4              ; running CRC-32, low byte first
crc_left:       defb 0              ; 256-byte pages still to CRC

        INCLUDE "../../protocol/joshua_proto.inc"
        INCLUDE "../currah/currah.inc"
        INCLUDE "../../build/speech_dot.asm"     ; speech.asm less the blocks of omit group dot, by build-next.ps1

        ASSERT sp_presc_end-sp_presc_table == 8*2
        ASSERT sp_rep_lens_end-sp_rep_lens == JP_CMD_PIECE+1

; Buffers past the end of the code, inside the 8K page: chunk_buf and crc_tab
; 256-aligned for crc_pages and make_table
dot_end:
chunk_buf       EQU (dot_end+0xFF)&0xFF00
crc_tab         EQU chunk_buf+CHUNK
dot_top         EQU crc_tab+4*256

        ASSERT PAGE_SIZE % CHUNK == 0
        ASSERT CHUNK % 256 == 0
        ASSERT ROM_SIZE % CHUNK == 0 && ROM_SIZE/CHUNK < 256
        ASSERT CF_WRITER-CF_BODY == PAGE_SIZE
        ASSERT WR_ORG+CF_STUB-CF_WRITER <= WR_IMAGE
        ASSERT WR_IMAGE+ROM_SIZE <= DOT_STATUS
        ASSERT STUB_AREA == ROM_FREE_END-CUR_PAGE
        ASSERT CF_SIZE == CF_STUB+STUB_AREA
        ASSERT DOT_STATUS < 61440
        ASSERT dot_top <= 0x4000
