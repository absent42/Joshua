; SPDX-License-Identifier: MIT
; Currah stand-in body: speech requests. Steps 1-5 of each interrupt: Rx
; replies into the request queue, apply replies from its head, BASIC
; reports, s$ parse requests, key echo requests. Workspace guard first.
; The queue is a ring of CQ_MAX entries from cb_q_head, oldest first.
; Entries awaiting a reply are always the newest ones: replies come in
; request order and are stored in the oldest entry awaiting one.

; BASIC system variables
LAST_K          EQU 23560
ERR_NR          EQU 23610
FLAGS           EQU 23611
VARS            EQU 23627
E_LINE          EQU 23641
RAMTOP          EQU 23730
CHANS_0         EQU 0x5CB6      ; first byte of the channel area, routine 461's check

; Queue entry
CQ_KIND         EQU 0           ; CQ_PARSE or CQ_KEY
CQ_SEQ          EQU 1
CQ_TLEN         EQU 2           ; text length
CQ_SUM          EQU 3           ; text sum, 2 bytes
CQ_STATE        EQU 5           ; CQS_*
CQ_STATUS       EQU 6           ; reply outcome JP_CURRAH_*, 0xFF = refused
CQ_LEN          EQU 7           ; reply bytes after the outcome
CQ_DATA         EQU 8
CQ_SIZE         EQU CQ_DATA+JP_CURRAH_MAX
CQ_MAX          EQU 8
        ASSERT CQ_SIZE == 257   ; cb_q_at: slot * 257 = slot * 256 + slot

CQ_PARSE        EQU 1
CQ_KEY          EQU 2
CQS_WAIT        EQU 0           ; awaiting its reply
CQS_STORED      EQU 1           ; reply stored
CQS_HELD        EQU 2           ; parse reply that does not fit yet

CB_TIMEOUT      EQU 100         ; interrupts without progress, 2 s

; Workspace guard. Out: carry set when RAMTOP >= WS_HEAD (the workspace is
; not protected): nothing else runs this interrupt. Otherwise the buffer is
; emptied, with STOP, when WS_PTR is at or below RAMTOP. Uses AF, BC, DE, HL.
cb_guard:
        ld hl,(RAMTOP)
        ld de,WS_HEAD
        or a
        sbc hl,de
        ccf
        ret c
        ld hl,(RAMTOP)
        ld de,(WS_PTR)
        or a
        sbc hl,de
        jr c,cb_g_ok            ; RAMTOP < WS_PTR
        call cb_empty
cb_g_ok:
        or a
        ret

; Address of entry A (0 = oldest). Out: HL. Uses AF, DE, HL.
cb_q_at:
        ld hl,cb_q_head
        add a,(hl)
        and CQ_MAX-1
        ld h,a
        ld l,a
        ld de,cb_q
        add hl,de
        ret

; Remove the oldest entry, which holds its reply. Uses AF, HL.
cb_q_pop:
        ld hl,cb_q_head
        ld a,(hl)
        inc a
        and CQ_MAX-1
        ld (hl),a
        ld hl,cb_q_n
        dec (hl)
        ld hl,cb_q_done
        dec (hl)
        ret

; Oldest entry awaiting its reply: entry cb_q_done, as the awaiting entries
; are the newest. Out: carry set, A = index and HL = entry when there is
; one. Uses AF, DE, HL.
cb_q_waiting:
        ld a,(cb_q_n)
        ld e,a
        ld a,(cb_q_done)
        cp e
        ret nc
        push af
        call cb_q_at
        pop af
        ret                     ; carry set from cp

; Step 1, Rx: set the interrupt's Rx budget, then store each reply
; cb_rx_poll returns in the oldest entry awaiting one and move cb_seq_out
; to the next. Rx overflow abandons every entry. Then the timeout:
; CB_TIMEOUT interrupts without a reply while an entry awaits one abandons
; every awaiting entry. Uses AF, BC, DE, HL.
cb_rx_take:
        ld hl,CB_RX_BUDGET
        ld (cb_rx_budget),hl
cb_rx_next:
        call cb_rx_poll
        jr nc,cb_rs_done
        ld a,0xFF
        ld (cb_out_age),a       ; progress: counts up to 0 below
        call cb_q_waiting
        jr nc,cb_rx_next        ; none awaits: dropped
        call cb_store
        ld hl,cb_q_done
        inc (hl)
        call cb_q_waiting
        jr nc,cb_rx_next
        inc hl                  ; CQ_SEQ
        ld a,(hl)
        ld (cb_seq_out),a
        jr cb_rx_next
cb_rs_done:
        ld hl,cb_rx_overflow
        ld a,(hl)
        or a
        jr z,cb_rs_age
        xor a
        ld (hl),a
        ld (cb_q_n),a           ; abandon every entry
        ld (cb_q_done),a
        ret
cb_rs_age:
        call cb_q_waiting       ; A = index of the oldest awaiting entry
        ret nc
        ld hl,cb_out_age
        inc (hl)
        ld b,a
        ld a,(hl)
        cp CB_TIMEOUT
        ret c
        ld a,b
        ld (cb_q_n),a           ; abandon the awaiting entries, the newest ones
        ret

; Store the accepted reply (cb_rep_status, cb_rep_len, cb_rep) in entry HL:
; state CQS_STORED; outcome and the bytes after it, or outcome 0xFF when
; the status is not OK or the payload is empty. Uses AF, BC, DE, HL.
cb_store:
        ld de,CQ_STATE
        add hl,de
        ld (hl),CQS_STORED
        inc hl                  ; CQ_STATUS
        ex de,hl
        ld a,(cb_rep_status)
        or a
        jr nz,cb_st_refused
        ld a,(cb_rep_len)
        or a
        jr z,cb_st_refused
        dec a
        cp JP_CURRAH_MAX+1
        jr c,cb_st_len
        ld a,JP_CURRAH_MAX
cb_st_len:
        ld c,a
        ld a,(cb_rep)           ; outcome
        ld (de),a
        inc de
        ld a,c
        ld (de),a               ; CQ_LEN
        inc de
        or a
        ret z
        ld b,0
        ld hl,cb_rep+1
        ldir
        ret
cb_st_refused:
        ld a,0xFF
        ld (de),a
        ret

; Routine 461's check. Out: carry set when FLAGS bit 7 is set (not syntax
; checking) and (CHANS_0) is 0xF4 or 0. Uses AF.
cb_gate:
        ld a,(FLAGS)
        rla
        ret nc
        ld a,(CHANS_0)
        or a
        scf
        ret z
        cp 0xF4
        scf
        ret z
        or a
        ret

; Scan VARS once for s$ and keys. Out: cb_v_s = address of s$'s length
; word, cb_v_keys = address of keys' value, each 0 when not found. Ends at
; the end marker, an unknown tag, a wrap past 0xFFFF or the 256-byte page
; after the one E_LINE is in; a match counts only below E_LINE.
; Uses AF, B, DE, HL.
cb_scan:
        ld hl,0
        ld (cb_v_s),hl
        ld (cb_v_keys),hl
        ld a,(E_LINE+1)
        inc a
        ld b,a                  ; bound, high byte
        ld hl,(VARS)
cb_sc_next:
        ld a,h                  ; T=4  B=1
        cp b                    ; T=4  B=1
        ret nc                  ; T=5  B=1
        ld a,(hl)               ; T=7  B=1
        cp 0x53                 ; T=7  B=2  s$
        jr z,cb_sc_s            ; T=7  B=2
        cp 0xAB                 ; T=7  B=2  long name from k
        jr z,cb_sc_k            ; T=7  B=2
        and 0xE0                ; T=7  B=2
        cp 0x60                 ; T=7  B=2
        jr nz,cb_sc_other       ; T=7  B=2
        ld de,6                 ; T=10 B=3  one letter, 5-byte value
cb_sc_add:
        add hl,de               ; T=11 B=1
        jp nc,cb_sc_next        ; T=10 B=3
        ret
cb_sc_other:
        cp 0xE0
        jr z,cb_sc_for
        cp 0xA0
        jr z,cb_sc_long
        cp 0x40
        ret c                   ; 0x00-0x3F: unknown
        ld a,(hl)
        cp 0x80
        ret z                   ; end marker
cb_sc_len:                      ; string or array: tag, length word, contents
        inc hl
        ld e,(hl)
        inc hl
        ld d,(hl)
        inc hl
        jr cb_sc_add
cb_sc_for:
        ld de,19
        jr cb_sc_add
cb_sc_long:                     ; to the character with bit 7 set
        inc hl
        ld a,h
        cp b
        ret nc
cb_sc_last:
        bit 7,(hl)
        jr z,cb_sc_long
        ld de,6                 ; last character, 5-byte value
        jr cb_sc_add
cb_sc_s:
        call cb_sc_in
        ret nc
        ld d,h
        ld e,l
        inc de
        ld (cb_v_s),de
        jr cb_sc_len
cb_sc_k:
        call cb_sc_in
        ret nc
        inc hl
        ld a,(hl)
        cp 'e'
        jr nz,cb_sc_last
        inc hl
        ld a,(hl)
        cp 'y'
        jr nz,cb_sc_last
        inc hl
        ld a,(hl)
        cp 's'|0x80
        jr nz,cb_sc_last
        inc hl
        ld (cb_v_keys),hl
        ld de,5
        jr cb_sc_add

; Carry set when HL is below E_LINE. Uses AF, DE.
cb_sc_in:
        ld de,(E_LINE)
        or a
        sbc hl,de
        add hl,de
        ret

; Routine 461's check, then s$. Out: cb_gate_ok; cb_s_found and carry set
; when s$ is one the unit would parse (1 to 1023 characters, the first not
; * or ?): cb_s_addr, cb_s_len, cb_s_sum. Uses AF, BC, DE, HL.
cb_look:
        xor a
        ld (cb_gate_ok),a
        ld (cb_s_found),a
        call cb_gate
        ret nc
        ld a,1
        ld (cb_gate_ok),a
        call cb_scan
; s$ as the scan found it, again after a stamp.
cb_find_s:
        xor a
        ld (cb_s_found),a
        ld hl,(cb_v_s)
        ld a,h
        or l
        ret z                   ; carry clear
        ld c,(hl)               ; length
        inc hl
        ld b,(hl)
        inc hl
        ld a,b
        cp 4
        ret nc                  ; over 1023, carry clear
        or c
        ret z                   ; empty, carry clear
        ld a,(hl)
        cp '*'
        ret z                   ; stamped, carry clear
        cp '?'
        ret z
        ld (cb_s_addr),hl
        ld (cb_s_len),bc
        ex de,hl
        ld hl,0
        ld a,b
        ld b,c                  ; B = low byte of the count, C = rounds of DJNZ
        ld c,a
        inc b
        dec b
        jr z,cb_fs_sum
        inc c
cb_fs_sum:                      ; rotate left one bit, then add the character
        add hl,hl
        jr nc,cb_fs_add
        inc l
cb_fs_add:
        ld a,(de)
        add a,l
        ld l,a
        jr nc,cb_fs_c
        inc h
cb_fs_c:
        inc de
        djnz cb_fs_sum
        dec c
        jr nz,cb_fs_sum
        ld (cb_s_sum),hl
        ld a,1
        ld (cb_s_found),a
        scf
        ret

; Carry set when s$ was found and is entry IX's text. Uses AF, HL.
cb_match:
        ld a,(cb_s_found)
        or a
        ret z
        ld a,(cb_s_len)
        cp (ix+CQ_TLEN)
        jr nz,cb_m_no
        ld hl,(cb_s_sum)
        ld a,l
        cp (ix+CQ_SUM)
        jr nz,cb_m_no
        ld a,h
        cp (ix+CQ_SUM+1)
        jr nz,cb_m_no
        scf
        ret
cb_m_no:
        or a
        ret

; Append entry IX's reply bytes below WS_PTR and move WS_PTR, with routine
; 885's limit: nothing is written at or below RAMTOP + 1, nor more than
; BUF_CAPACITY bytes queued. Out: carry set, nothing written, when they do
; not fit. Uses AF, BC, DE, HL.
cb_append:
        ld hl,(RAMTOP)
        inc hl
        ld de,WS_HEAD-BUF_CAPACITY
        or a
        sbc hl,de
        add hl,de               ; carry set when RAMTOP + 1 is the lower
        jr nc,cb_apd_low
        ex de,hl
cb_apd_low:
        ex de,hl                ; DE = lowest WS_PTR allowed after the append
        ld hl,(WS_PTR)
        ld c,(ix+CQ_LEN)
        ld b,0
        or a
        sbc hl,bc
        ret c
        or a
        sbc hl,de
        ret c
        ld a,c
        or a
        ret z
        push ix
        pop hl
        ld de,CQ_DATA
        add hl,de
        ld de,(WS_PTR)
cb_apd_lp:
        ld a,(hl)
        ld (de),a
        inc hl
        dec de
        dec c
        jr nz,cb_apd_lp
        ld (WS_PTR),de
        or a
        ret

; Step 2: apply stored replies from the head of the queue, in order, until
; an entry awaits its reply, is held, or is a parse entry while routine
; 461's check fails. Uses AF, BC, DE, HL, IX.
cb_apply:
        call cb_look
cb_ap_next:
        ld a,(cb_q_n)
        or a
        ret z
        xor a
        call cb_q_at
        push hl
        pop ix
        ld a,(ix+CQ_STATE)
        or a
        ret z                   ; awaiting its reply
        ld a,(ix+CQ_KIND)
        cp CQ_KEY
        jr z,cb_ap_key
        ld a,(cb_gate_ok)
        or a
        ret z                   ; waits at the head with its reply
        call cb_match
        ld a,(ix+CQ_STATUS)
        jr nc,cb_ap_changed
        cp JP_CURRAH_OK
        jr z,cb_ap_ok
        cp JP_CURRAH_LONG
        jr z,cb_ap_long
        cp JP_CURRAH_BAD
        jr nz,cb_ap_drop
        ld a,(ix+CQ_LEN)
        cp 2
        jr c,cb_ap_qmark
        ld e,(ix+CQ_DATA)       ; offset of the ?
        ld d,(ix+CQ_DATA+1)
        ld hl,(cb_s_len)        ; the entry's text, as cb_match found
        scf
        sbc hl,de
        jr c,cb_ap_qmark        ; not inside the text
        ld hl,(cb_s_addr)
        add hl,de
        ld (hl),'?'
cb_ap_qmark:
        ld a,'?'
        jr cb_ap_stamp
cb_ap_long:                     ; not requested again for this text
        ld hl,(cb_s_len)        ; cb_match found this entry's text in s$
        ld (cb_long_len),hl
        ld hl,(cb_s_sum)
        ld (cb_long_sum),hl
        jr cb_ap_drop
cb_ap_ok:
        ld a,(cb_q_n)
        dec a
        jr nz,cb_ap_old         ; a newer entry is behind it
        call cb_append
        jr c,cb_ap_hold
        ld a,'*'
cb_ap_stamp:
        ld hl,(cb_s_addr)
        ld (hl),a
        call cb_find_s          ; s$ changed: look again for the entries behind
        jr cb_ap_drop
cb_ap_hold:                     ; retried each interrupt until it fits
        ld (ix+CQ_STATE),CQS_HELD
        ret
cb_ap_changed:                  ; A = outcome; BAD and LONG do nothing
        cp JP_CURRAH_OK
        jr nz,cb_ap_drop
cb_ap_old:                      ; appended if it fits; a held entry is dropped
        ld a,(ix+CQ_STATE)
        cp CQS_HELD
        call nz,cb_append
        jr cb_ap_drop
cb_ap_key:
        ld a,(ix+CQ_STATUS)
        or a
        call z,cb_key_apply
cb_ap_drop:
        call cb_q_pop
        jp cb_ap_next

; Key reply in entry IX against the buffer as it stands: no bytes (no
; entry for the key), leave the buffer; empty, queue the echo; last byte
; bit 7 set (a key echo), empty with STOP, then queue it; other speech,
; drop it. Uses AF, BC, DE, HL.
cb_key_apply:
        ld a,(ix+CQ_LEN)
        or a
        ret z
        call cb_count
        jr z,cb_ka_put
        ld hl,(WS_PTR)
        inc hl
        bit 7,(hl)
        ret z
        call cb_empty
cb_ka_put:
        jp cb_append

; Step 3: a new report in ERR_NR empties the buffer and sends STOP, once
; per report. While a report shows, the buffer is kept empty, as the unit's
; drain does. Uses AF, BC, DE, HL.
cb_error:
        ld a,(ERR_NR)
        ld hl,cb_err
        ld b,(hl)
        ld (hl),a
        inc a
        ret z                   ; 0xFF: no report
        dec a
        cp b
        jp nz,cb_empty
        ld hl,WS_HEAD
        ld (WS_PTR),hl
        xor a
        ld (cb_sent_len),a
        ret

; Z set when s$ is the text whose parse was found too long. Uses AF, DE, HL.
cb_s_long:
        ld hl,(cb_long_len)
        ld de,(cb_s_len)
        or a
        sbc hl,de
        ret nz
        ld hl,(cb_long_sum)
        ld de,(cb_s_sum)
        or a
        sbc hl,de
        ret

; Step 4: when routine 461's check passes, s$ is one the unit would parse
; (first character not * or ?) and it was not found too long: with the
; link dead, stamp it * with no speech; otherwise, when the queue has room
; and its text is not the newest queued parse entry's, request a parse.
; Uses AF, BC, DE, HL.
cb_s_step:
        ld a,(cb_link_dead)
        or a
        jr nz,cb_ss_dead
        ld a,(cb_q_n)
        cp CQ_MAX
        ret nc
        ld a,(cb_s_found)       ; as cb_apply left it, after any stamp
        or a
        ret z
        call cb_s_long
        ret z
cb_ss_queued:                   ; newest parse entry
        ld a,(cb_q_n)
        ld c,a
cb_ss_lp:
        ld a,c
        or a
        jr z,cb_ss_send
        dec c
        ld a,c
        call cb_q_at
        ld a,(hl)
        cp CQ_PARSE
        jr nz,cb_ss_lp
        inc hl
        inc hl                  ; CQ_TLEN
        ld a,(cb_s_len)
        cp (hl)
        jr nz,cb_ss_send
        inc hl
        ld de,(cb_s_sum)
        ld a,e
        cp (hl)
        jr nz,cb_ss_send
        inc hl
        ld a,d
        cp (hl)
        ret z
cb_ss_send:
        ld a,JP_CURRAH_PARSE
        ld (cb_tx_form),a
        ld hl,(cb_s_addr)
        ld bc,(cb_s_len)
        ld a,CQ_PARSE
        jr cb_request
cb_ss_dead:
        ld a,(cb_s_found)
        or a
        ret z
        call cb_s_long
        ret z
        ld hl,(cb_s_addr)
        ld (hl),'*'
        ret

; Step 5: keys sets or clears the key echo flag when routine 461's check
; passes. With key echo on, a new key (FLAGS bit 5) not yet seen for this
; press (workspace flag bit 4) is requested when no report shows, the queue
; is empty and the buffer holds no other speech. Uses AF, BC, DE, HL.
cb_keys:
        ld a,(cb_gate_ok)       ; as cb_apply left it, with the scan
        or a
        jr z,cb_k_echo
        ld hl,(cb_v_keys)
        ld a,h
        or l
        jr z,cb_k_echo
        ld a,(hl)               ; 0 or 1 in the integer form: 0, 0, n, 0, 0
        inc hl
        or (hl)
        inc hl
        inc hl
        or (hl)
        inc hl
        or (hl)
        jr nz,cb_k_echo
        dec hl
        dec hl
        ld a,(hl)
        ld hl,WS_FLAGS
        or a
        jr z,cb_k_off
        dec a
        jr nz,cb_k_echo
        set 1,(hl)
        jr cb_k_echo
cb_k_off:
        res 1,(hl)
cb_k_echo:
        ld hl,WS_FLAGS
        bit 1,(hl)
        ret z
        ld a,(FLAGS)
        and 0x20
        jr nz,cb_k_new
        res 4,(hl)              ; no new key: the press is over
        ret
cb_k_new:
        bit 4,(hl)
        ret nz                  ; this press is handled
        set 4,(hl)
        ld a,(ERR_NR)
        inc a
        ret nz                  ; a report shows: the unit's drain empties the echo
        ld a,(cb_q_n)
        or a
        ret nz
        call cb_count
        jr z,cb_k_send
        ld hl,(WS_PTR)
        inc hl
        bit 7,(hl)
        ret z                   ; other speech: dropped
cb_k_send:
        ld a,JP_CURRAH_KEY
        ld (cb_tx_form),a
        ld hl,LAST_K
        ld bc,1
        ld a,CQ_KEY
; Send a CURRAH request, cb_tx_form then BC bytes from HL, and queue an
; entry of kind A for it, text length (low byte) and sum from cb_s_len and
; cb_s_sum. Nothing is queued when the link is dead. Uses AF, BC, DE, HL.
cb_request:
        ld (cb_req_kind),a
        push hl
        push bc
        call cb_q_waiting
        sbc a,a                 ; 0xFF when an entry awaits its reply
        ld (cb_req_wait),a
        pop bc
        pop hl
        ld a,JP_CMD_CURRAH
        call cb_send_f
        ret c
        ld a,(cb_q_n)
        call cb_q_at
        ld a,(cb_req_kind)
        ld (hl),a               ; CQ_KIND
        inc hl
        ld a,(cb_seq)
        ld b,a
        ld (hl),a               ; CQ_SEQ
        inc hl
        ld a,(cb_s_len)
        ld (hl),a               ; CQ_TLEN
        inc hl
        ld de,(cb_s_sum)
        ld (hl),e               ; CQ_SUM
        inc hl
        ld (hl),d
        inc hl
        ld (hl),CQS_WAIT
        ld hl,cb_q_n
        inc (hl)
        ld a,(cb_req_wait)
        or a
        ret nz
        ld (cb_out_age),a       ; none awaited: the timeout starts here
        ld a,b
        ld (cb_seq_out),a
        ret
