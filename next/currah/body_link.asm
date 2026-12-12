; SPDX-License-Identifier: MIT
; Currah stand-in body: link layer. Sends request frames to joshua link on
; the Pi and parses its replies, one accepted reply per call.
; Ports: 0x133B UART status (R) / Tx (W), 0x143B Rx, 0x153B UART select,
; 0x243B Next register select. Status bits: 0 = Rx has data, 1 = Tx full,
; 2 = Rx bytes lost (clears on read), 5 = head byte follows a lost byte.

CB_TX_POLLS     EQU 1024        ; Tx-full polls per byte, 52 T each
CB_RX_BUDGET    EQU 384         ; Rx bytes parsed per interrupt at most; 231 arrive per 20 ms
CB_RX_GAP       EQU 1024        ; Rx bytes discarded after a loss at most: FIFO 513 plus arrivals
CB_HEARTBEAT    EQU 3000        ; interrupts without a request before a STATUS is sent: the
                                ; Pi end of the link exits after 255 s without one

; Save the port 0x243B selection and the UART select bit, then select the
; Pi UART, as sp_enter does. Uses AF, BC.
cb_enter:
        ld bc,0x243B
        in a,(c)
        ld (cb_save_nr),a
        ld b,0x15               ; 0x153B
        in a,(c)
        and 0x40
        ld (cb_save_sel),a
        ld a,0x40
        out (c),a
        ret

; Restore what cb_enter saved. Preserves AF. Uses BC.
cb_leave:
        push af
        ld bc,0x153B
        ld a,(cb_save_sel)
        out (c),a               ; bit 4 clear
        ld b,0x24               ; 0x243B
        ld a,(cb_save_nr)
        out (c),a
        pop af
        ret

; Send one request frame, SEQ = cb_seq + 1: SYNC, CMD, SEQ, LEN lo, LEN hi,
; payload, XOR of the bytes after SYNC. Every byte after SYNC goes through
; cb_txe, so the frame on the wire can be up to twice as long.
; In: A = cmd, HL = payload, BC = length (0..1024). cb_send_f sends
; cb_tx_form as the first payload byte, then the BC bytes (0..1023) at HL.
; Out: carry clear when sent. Carry set when cb_link_dead is set: nothing
; is sent if it was set on entry; set here when a Tx bound runs out.
; Clears cb_idle. Uses AF, BC, DE, HL.
cb_send_f:
        inc bc
        ld e,5
        jr cb_send_e
cb_send:
        ld e,4
cb_send_e:
        ld d,a
        ld a,(cb_link_dead)
        or a
        scf
        ret nz
        ld a,e
        ld (cb_tx_hn),a
        ld a,d
        ld (cb_tx_cmd),a
        ld (cb_tx_len),bc
        push hl
        ld hl,cb_seq
        inc (hl)
        ld hl,0
        ld (cb_idle),hl
        call cb_enter
        ld a,JP_SYNC_REQ
        ld (cb_txor),a          ; the XOR then starts after SYNC
        call cb_tx
        pop de                  ; DE = payload
        jr c,cb_send_end
        ld hl,cb_tx_hdr
        ld a,(cb_tx_hn)
        ld c,a
        ld b,0
        call cb_tx_n
        jr c,cb_send_end
        ex de,hl
        ld bc,(cb_tx_len)
        ld a,(cb_tx_hn)
        cp 5
        jr nz,cb_send_pl
        dec bc                  ; the form byte went with the header
cb_send_pl:
        call cb_tx_n
        jr c,cb_send_end
        ld a,(cb_txor)
        call cb_txe
cb_send_end:
        jp cb_leave

; Once, while cb_hello_due is set: send the body's own HELLO, before any
; other request, and keep its SEQ in cb_hello_seq. No queue entry is made;
; cb_rx_end judges the reply. Uses AF, BC, DE, HL.
cb_hello:
        ld a,(cb_hello_due)
        or a
        ret z
        xor a
        ld (cb_hello_due),a
        ld a,JP_CMD_HELLO
        ld hl,cb_hello_req
        ld bc,JP_HELLO_REQ_LEN
        call cb_send
        ld a,(cb_seq)
        ld (cb_hello_seq),a
        ret

; Count this interrupt in cb_idle. At CB_HEARTBEAT, with no entry awaiting
; its reply, send STATUS; the count stays one short while it cannot be sent.
; No entry is made for it, so its reply is dropped like a PHONEME reply.
; Uses AF, BC, DE, HL.
cb_heartbeat:
        ld hl,(cb_idle)
        inc hl
        ld de,CB_HEARTBEAT
        or a
        sbc hl,de
        jr nc,cb_hb_due
        add hl,de
        ld (cb_idle),hl
        ret
cb_hb_due:
        call cb_q_waiting
        ret c
        ld a,JP_CMD_STATUS
        ld bc,0
        jp cb_send

; Send A as a byte of a request after SYNC: a byte below 0x20, 0x7F or one
; of " $ & ' ( ) ; < > \ ` | } goes as JP_ESC then the byte XOR
; JP_ESC_XOR, so no byte the Pi's shell acts on is sent. cb_txor takes the
; byte as given. Out: as cb_tx. Preserves BC, DE, HL.
cb_txe:
        cp 0x20
        jr c,cb_txe_esc
        jr z,cb_tx              ; space
        cp 0x3F
        jr nc,cb_txe_hi
        cp 0x3B
        jr nc,cb_txe_3b
        cp 0x2A
        jr nc,cb_tx             ; 0x2A..0x3A
        cp 0x26
        jr nc,cb_txe_esc        ; 0x26..0x29
        bit 0,a
        jr nz,cb_tx             ; 0x21, 0x23, 0x25
        jr cb_txe_esc           ; 0x22, 0x24
cb_txe_3b:                     ; 0x3B..0x3E: all but 0x3D
        cp 0x3D
        jr z,cb_tx
        jr cb_txe_esc
cb_txe_hi:                     ; 0x3F..0xFF
        cp 0x7C
        jr nc,cb_txe_top
        cp 0x5C
        jr z,cb_txe_esc
        cp 0x60
        jr nz,cb_tx
        jr cb_txe_esc
cb_txe_top:                    ; 0x7C..0xFF: all below 0x80 but 0x7E
        cp 0x7E
        jr z,cb_tx
        cp 0x80
        jr nc,cb_tx
cb_txe_esc:
        push af
        ld a,JP_ESC
        call cb_tx
        jr c,cb_txe_fail
        pop af
        xor JP_ESC_XOR
        call cb_tx
        ret c
        ld a,(cb_txor)
        xor JP_ESC ^ JP_ESC_XOR ; leaves the byte as given
        ld (cb_txor),a          ; carry clear
        ret
cb_txe_fail:
        inc sp
        inc sp
        ret

; Send BC bytes from HL through cb_txe (0 sends nothing). Out: carry set
; when a Tx bound ran out. Uses AF, BC, HL.
cb_tx_n:
        ld a,b
        or c
        ret z                   ; carry clear from OR
        ld a,(hl)
        call cb_txe
        ret c
        inc hl
        dec bc
        jr cb_tx_n

; Send A once Tx is not full, polling at most CB_TX_POLLS times, and XOR it
; into cb_txor. Out: carry clear when sent; carry set and cb_link_dead set
; when the bound ran out. Preserves BC, DE, HL.
cb_tx:
        push hl
        push de
        push bc
        ld d,a                  ; D = byte
        ld hl,CB_TX_POLLS
        ld bc,0x133B
cb_tx_poll:
        in a,(c)
        and 0x02
        jr z,cb_tx_free
        dec hl
        ld a,h
        or l
        jr nz,cb_tx_poll
        inc a
        ld (cb_link_dead),a
        scf
        jr cb_tx_out
cb_tx_free:
        out (c),d
        ld a,(cb_txor)
        xor d                   ; clears carry
        ld (cb_txor),a
cb_tx_out:
        pop bc
        pop de
        pop hl
        ret

; Read Rx bytes into the reply parser, reading the status before each byte,
; at most cb_rx_budget bytes, which cb_rx_take sets once per interrupt.
; Out: carry set when a reply with a good XOR and SEQ = cb_seq_out is
; complete: cb_rep_status, cb_rep_len and cb_rep hold it and later bytes
; stay in the FIFO; call again once it is applied. Carry clear when the
; FIFO is empty, the budget is spent (setting cb_link_dead spends it), or
; cb_link_dead was set on entry (nothing read).
; Status bit 2 or 5: parser reset, cb_rx_overflow and cb_rx_resync set.
; Bit 2 also discards the FIFO until it reads empty, at most CB_RX_GAP
; bytes, and spends the budget: the bytes lost came after those it held.
; Uses AF, BC, DE, HL.
cb_rx_poll:
        ld a,(cb_link_dead)
        or a
        ret nz                  ; carry clear from OR
        call cb_enter           ; carry clear
        ld bc,0x133B
        in a,(c)
        bit 0,a
        jr nz,cb_rx_first
        bit 2,a
        jp z,cb_leave           ; empty, nothing lost
cb_rx_first:                    ; A = status
        ld de,(cb_rx_budget)
        ld h,a
        ld a,d
        or e                    ; clears carry
        ld a,h
        jr nz,cb_rx_top
        bit 2,a                 ; spent: only a loss is acted on
        jr nz,cb_rx_gap
        jr cb_rx_out
cb_rx_loop:                     ; DE = budget left
        ld a,d
        or e
        jr z,cb_rx_out          ; spent, carry clear from OR
        ld bc,0x133B
        in a,(c)
cb_rx_top:                      ; A = status, BC = 0x133B, DE = budget left (not 0)
        ld h,a
        ld a,(cb_rx_st)
        cp 2
        ld a,h
        jr z,cb_rx_fast         ; payload
cb_rx_stat:                     ; A = status, BC = 0x133B, DE = budget left (not 0)
        bit 2,a
        jr nz,cb_rx_gap
        bit 5,a
        call nz,cb_rx_lost
        rrca
        jr nc,cb_rx_out         ; empty, carry clear
        ld b,0x14               ; 0x143B
        in a,(c)
        dec de
        call cb_rx_byte
        jr nc,cb_rx_loop
cb_rx_out:                      ; DE = budget left; flags kept
        ld (cb_rx_budget),de
        jp cb_leave
cb_rx_gap:
        call cb_rx_lost
        ld de,CB_RX_GAP
cb_rx_gap_next:                 ; BC = 0x133B, 69 T per byte
        in a,(c)
        rrca
        jr nc,cb_rx_gap_end     ; empty, carry clear
        inc b                   ; 0x143B
        in a,(c)
        dec b                   ; 0x133B
        dec de
        ld a,d
        or e                    ; clears carry
        jr nz,cb_rx_gap_next
cb_rx_gap_end:
        ld de,0                 ; nothing more this interrupt
        jr cb_rx_out

; Payload bytes, state 2. In: A = status just read, DE = budget left (not
; 0), BC = 0x133B. Takes up to min(cb_rx_left, budget) bytes while the
; status shows one clean byte (bit 0 set, bits 2 and 5 clear), pointer, XOR
; and count in registers.
cb_rx_fast:
        push af
        ld (cb_rx_budget),de
        ld a,(cb_rx_left)
        inc d
        dec d
        jr nz,cb_rx_f_n         ; budget over 255
        cp e
        jr c,cb_rx_f_n
        ld a,e                  ; budget at most left
cb_rx_f_n:                      ; A = bytes to take, 1 to 255
        ld (cb_rx_n),a
        ld e,a
        ld a,(cb_rx_xor)
        ld d,a
        ld hl,(cb_rx_ptr)
        pop af
        jr cb_rx_pl_in
cb_rx_pl:                       ; HL = store, D = XOR, E = bytes to take; 85 T per byte
        in a,(c)
cb_rx_pl_in:
        and 0x25
        dec a
        jr nz,cb_rx_pl_stat     ; not one clean byte
        inc b                   ; 0x143B
        in a,(c)
        dec b                   ; 0x133B
        ld (hl),a
        xor d
        ld d,a
        inc hl
        dec e
        jp nz,cb_rx_pl
        call cb_rx_pl_save
        jr cb_rx_loop
cb_rx_pl_stat:                  ; A = (status AND 0x25) - 1
        inc a
        push af
        call cb_rx_pl_save
        pop af
        jr cb_rx_stat

; Keep the payload state after cb_rx_fast. In: HL = next store, D = XOR,
; E = bytes not taken. Out: DE = budget left, BC = 0x133B; state 3 once
; the payload is complete. Uses AF, HL.
cb_rx_pl_save:
        ld (cb_rx_ptr),hl
        ld a,d
        ld (cb_rx_xor),a
        ld a,(cb_rx_n)
        sub e                   ; bytes taken
        ld c,a
        ld b,0
        ld hl,cb_rx_left
        ld a,(hl)
        sub c
        ld (hl),a
        jr nz,cb_rx_ps_budget
        ld a,3
        ld (cb_rx_st),a
cb_rx_ps_budget:
        ld hl,(cb_rx_budget)
        or a
        sbc hl,bc
        ex de,hl
        ld bc,0x133B
        ret

; Rx bytes lost: reset the parser, set cb_rx_overflow and cb_rx_resync.
; Preserves AF, BC, DE, HL.
cb_rx_lost:
        push af
        xor a
        ld (cb_rx_st),a
        inc a
        ld (cb_rx_overflow),a
        ld (cb_rx_resync),a
        pop af
        ret

; Parse Rx byte A. A reply: SYNC, CMD, SEQ, STATUS, LEN, payload, XOR of
; the bytes after SYNC. Payload bytes (state 2) go through cb_rx_fast, not
; here. Out: carry set when it completed an accepted reply; DE = 0 (no
; budget left) when it set cb_link_dead, otherwise preserved.
; Uses AF, BC, HL.
cb_rx_byte:
        ld c,a                  ; C = byte
        ld a,(cb_rx_st)
        or a
        jr nz,cb_rx_in
        ld a,c                  ; outside a frame
        cp JP_SYNC_REP
        jr z,cb_rx_sync
        ld a,(cb_rx_resync)
        or a
        ret nz                  ; resync: discarded, carry clear
        inc a
        ld (cb_link_dead),a
        ld de,0
        ret                     ; carry clear from OR
cb_rx_sync:
        ld hl,cb_rx_buf
        ld (cb_rx_ptr),hl
        ld a,4
        ld (cb_rx_left),a
        ld a,1
        ld (cb_rx_st),a
        xor a                   ; clears carry
        ld (cb_rx_xor),a
        ret
cb_rx_in:                       ; A = state, 1 header or 3 XOR
        ld b,a
        ld a,(cb_rx_xor)
        xor c
        ld (cb_rx_xor),a
        ld a,b
        cp 3
        jr z,cb_rx_end
        ld hl,(cb_rx_ptr)
        ld (hl),c
        inc hl
        ld (cb_rx_ptr),hl
        ld hl,cb_rx_left
        dec (hl)
        jr z,cb_rx_step
        xor a                   ; clears carry
        ret
cb_rx_step:                     ; header done, HL = cb_rx_left
        ld a,(cb_rx_buf+3)      ; LEN
        or a
        jr z,cb_rx_to_xor       ; no payload
        ld (hl),a
        ld a,2
        jr cb_rx_set
cb_rx_to_xor:
        ld a,3
cb_rx_set:
        ld (cb_rx_st),a
        or a                    ; clears carry
        ret
cb_rx_end:                      ; XOR byte taken
        xor a
        ld (cb_rx_st),a
        ld a,(cb_rx_xor)
        or a
        ret nz                  ; bad XOR: dropped, carry clear
        ld a,(cb_rx_buf+2)      ; STATUS
        cp JP_ST_NODAEMON
        jr z,cb_rx_nodaemon
        ld hl,cb_rx_buf         ; CMD
        ld a,(hl)
        cp JP_CMD_HELLO
        jr nz,cb_rx_seq
        inc hl                  ; SEQ
        ld a,(cb_hello_seq)
        cp (hl)
        jr nz,cb_rx_seq
        inc hl                  ; the body's HELLO answered: STATUS OK, LEN
        ld a,(hl)               ; JP_HELLO_LEN and protocol 2, tested in that
        or a                    ; order so an empty reply reads no stale byte;
        jr nz,cb_rx_nodaemon    ; anything else ends the link
        inc hl
        ld a,(hl)
        cp JP_HELLO_LEN
        jr nz,cb_rx_nodaemon
        inc hl
        ld a,(hl)
        cp JP_PROTO_VERSION
        jr nz,cb_rx_nodaemon
        jr cb_rx_drop
cb_rx_seq:
        ld a,(cb_seq_out)
        ld hl,cb_rx_buf+1       ; SEQ
        cp (hl)
        jr nz,cb_rx_drop        ; resync stays: a stray SYNC can make a good XOR
        xor a
        ld (cb_rx_resync),a     ; an accepted reply ends resync
        push de
        inc hl
        inc hl                  ; LEN
        ld c,(hl)
        ld b,0
        inc bc
        inc bc                  ; STATUS, LEN and payload
        dec hl                  ; STATUS
        ld de,cb_rep_status
        ldir
        pop de
        scf
        ret
cb_rx_nodaemon:
        ld a,1
        ld (cb_link_dead),a
        ld de,0
cb_rx_drop:
        or a                    ; clears carry
        ret
