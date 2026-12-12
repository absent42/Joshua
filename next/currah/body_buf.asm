; SPDX-License-Identifier: MIT
; Currah stand-in body: speech buffer. Sends the bytes the buffer gains to
; the Pi as PHONEME jobs and drains the buffer on a virtual busy line.
; Buffer: bytes stored downward from WS_HEAD; WS_PTR is the next free byte,
; so the count is WS_HEAD - WS_PTR. cb_sent holds the bytes sent, bit 7
; clear, in buffer order: cb_sent+i matches WS_HEAD-i.

; Bytes queued. Out: HL = WS_HEAD - WS_PTR, 0 when WS_PTR is above
; WS_HEAD; Z set when 0. Uses AF, DE, HL.
cb_count:
        ld de,(WS_PTR)
        ld hl,WS_HEAD
        or a
        sbc hl,de
        ret nc
        ld hl,0
        xor a                   ; Z set
        ret

; Send step: compare the buffer with cb_sent over cb_sent_len (at most
; BUF_CAPACITY bytes are considered). Match: send the bytes beyond the copy
; as one PHONEME and append them to it. Mismatch, or fewer bytes than the
; copy: send STOP, then the whole buffer as one PHONEME, and replace the
; copy. While the buffer holds as many bytes as the copy, CB_CMP bytes are
; compared per interrupt, from cb_cmp_at on and round again, so a change
; that keeps the length is found within BUF_CAPACITY / CB_CMP interrupts.
; Bit 7 is cleared in every byte sent. Uses AF, BC, DE, HL.
CB_CMP          EQU 32

cb_buf_send:
        call cb_count
        ld a,h
        or a
        jr nz,cb_bs_cap
        ld a,l
        cp BUF_CAPACITY+1
        jr c,cb_bs_n
cb_bs_cap:
        ld a,BUF_CAPACITY
cb_bs_n:
        ld c,a                  ; C = n, bytes considered
        ld a,(cb_sent_len)
        ld b,a                  ; B = copy length
        ld a,c
        cp b
        jr c,cb_bs_rewrite      ; fewer bytes than the copy
        jr nz,cb_bs_grown
        or a
        ret z                   ; both empty
        ld a,(cb_cmp_at)
        cp c
        jr c,cb_bs_at
        xor a                   ; round again
cb_bs_at:
        ld e,a                  ; E = first byte compared
        ld a,c
        sub e
        cp CB_CMP
        jr c,cb_bs_few
        ld a,CB_CMP
cb_bs_few:
        ld b,a                  ; B = bytes compared, at least 1
        add a,e
        ld (cb_cmp_at),a
        ld d,0
        ld hl,cb_sent
        add hl,de
        push hl
        ld hl,WS_HEAD
        or a
        sbc hl,de
        pop de                  ; HL = buffer byte, DE = its copy
cb_bs_slice:
        ld a,(de)
        xor (hl)
        add a,a                 ; bit 7 not compared
        jr nz,cb_bs_rewrite
        dec hl
        inc de
        djnz cb_bs_slice
        ret
cb_bs_grown:
        ld hl,WS_HEAD
        ld de,cb_sent
        inc b
        jr cb_bs_next
cb_bs_cmp:
        ld a,(de)
        xor (hl)
        and 0x7F
        jr nz,cb_bs_rewrite
        dec hl
        inc de
cb_bs_next:
        djnz cb_bs_cmp
        ld a,(cb_sent_len)      ; match: HL and DE at the first new byte
        ld b,a
        ld a,c
        sub b
        ret z                   ; nothing new
        ld b,a                  ; B = new bytes
        ld a,c
        ld (cb_sent_len),a
        push de
        jr cb_bs_phoneme
cb_bs_rewrite:                  ; C = n
        push bc
        call cb_stop
        pop bc
        ld a,c
        ld (cb_sent_len),a
        or a
        ret z
        ld b,a                  ; B = n
        ld hl,WS_HEAD
        ld de,cb_sent
        push de
cb_bs_phoneme:                  ; HL = first byte, DE = its place in cb_sent (stacked too), B = count
        ld c,b
cb_bs_copy:
        ld a,(hl)
        and 0x7F
        ld (de),a
        dec hl
        inc de
        djnz cb_bs_copy
        ld b,0                  ; BC = count
        pop hl
        ld a,JP_CMD_PHONEME
        jp cb_send

; Send STOP. Uses AF, BC, DE, HL.
cb_stop:
        ld a,JP_CMD_STOP
        ld bc,0
        jp cb_send

; Empty the buffer, clear cb_sent_len and cb_busy, and send STOP.
; Uses AF, BC, DE, HL.
cb_empty:
        ld hl,WS_HEAD
        ld (WS_PTR),hl
        xor a
        ld (cb_sent_len),a
        ld (cb_busy),a
        jr cb_stop

; Drain step. Count cb_busy down; once it is 0 and the buffer is not empty,
; take the head byte, shift the rest up one, move WS_PTR up one, remove the
; head of cb_sent, and set cb_busy to the byte's duration (low or high clock
; by bit 6, minimum 1). Uses AF, BC, DE, HL.
cb_drain:
        ld hl,cb_busy
        ld a,(hl)
        or a
        jr z,cb_bd_free
        dec (hl)
        ret nz
cb_bd_free:
        call cb_count           ; HL = count, Z when empty
        ret z
        ld a,(WS_HEAD)
        push af                 ; A = head byte
        dec hl                  ; bytes behind the head
        ld a,h
        or l
        jr z,cb_bd_moved
        ld b,h
        ld c,l
        ld hl,WS_HEAD-1
        ld de,WS_HEAD
        lddr
cb_bd_moved:
        ld hl,(WS_PTR)
        inc hl
        ld (WS_PTR),hl
        ld a,(cb_sent_len)
        or a
        jr z,cb_bd_time
        dec a
        ld (cb_sent_len),a
        jr z,cb_bd_time
        ld c,a
        ld b,0
        ld hl,cb_sent+1
        ld de,cb_sent
        ldir
cb_bd_time:
        pop af
        ld c,a
        and 0x3F
        add a,a                 ; code * 2
        bit 6,c
        jr z,cb_bd_lo
        inc a                   ; high clock
cb_bd_lo:
        ld e,a
        ld d,0
        ld hl,cb_durations
        add hl,de
        ld a,(hl)
        or a
        jr nz,cb_bd_set
        inc a
cb_bd_set:
        ld (cb_busy),a
        ret

; Duration in interrupts per code 0-63: low clock, high clock.
cb_durations:
        OPT push --dirbol       ; durations.inc has DB at the line start
        INCLUDE "durations.inc"
        OPT pop
        ASSERT $-cb_durations == 128
