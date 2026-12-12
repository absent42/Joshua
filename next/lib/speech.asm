; SPDX-License-Identifier: MIT
; Copyright (c) 2026 Dan Gibson
; Joshua speech library: talks to joshua link on the Pi over the Pi UART.
; Assembler-neutral. The wrapper sets the origin, includes
; protocol/joshua_proto.inc and defines SP_QUEUE_SIZE before this file.
;
; The program calls speech_start once, then speech_tick regularly with
; A = milliseconds since the last call. The tick opens the link, sends one
; request of at most 64 wire bytes at a time and reads the replies. It never
; waits. No routine here reads or writes ports 0x243B or 0x253B: Next
; registers go through the NEXTREG opcodes; NEXTREG A,reg needs core
; 3.03.03 or later. speech_tick may interrupt any other routine here; the
; other routines must not interrupt each other.
;
; Ports: 0x133B UART status (R) / Tx (W), 0x143B Rx (R), 0x153B UART select,
; 0x163B UART frame.
; Status bits: 0 = Rx has data, 4 = Tx buffer empty.
; The NEXTREG opcodes (ED 91 reg val, ED 92 reg, ED C7 reg) are written with
; defb: ED C7 is NEXTREG A,reg (A = register value).

SP_OFF                  EQU 0   ; not started, or closed
SP_OPENING              EQU 1   ; the open sequence is running
SP_UP                   EQU 2   ; the link is up
SP_WAIT                 EQU 3   ; an open attempt failed, another follows
SP_DOWN                 EQU 4   ; given up; speech_start, speech_attach or speech_restart leaves it

; Library version, sent in the HELLO: the Joshua release in which the
; library last changed behaviour or size.
SP_LIB_MAJOR            EQU 0
SP_LIB_MINOR            EQU 6

; speech_error_cmd for a status from the link rather than a request
SP_CMD_LINK             EQU 0xFF

; Times in milliseconds
SP_T_QUIET              EQU 400         ; after the first line kill
SP_T_KILL2              EQU 10          ; after the second
SP_T_SCAN               EQU 2000        ; HELLO scan
SP_T_TX                 EQU 250         ; Tx buffer not empty
SP_T_REPLY              EQU 250         ; reply wait
SP_T_REPLY_SLOW         EQU 1000        ; reply wait, SPEAK, PHONEME and PIECE
SP_T_PROBE              EQU 60          ; reply wait, the HELLO of speech_attach
SP_T_RETRY              EQU 500         ; between job retries
SP_T_GIVEUP             EQU 10000       ; job retries in all
SP_T_REOPEN             EQU 10000       ; between open attempts
SP_T_STABLE             EQU 10000       ; up this long clears the attempt count
SP_T_POLL               EQU 200         ; STATUS while own speech plays
SP_OPEN_TRIES           EQU 8
SP_RX_BUDGET            EQU 64          ; bytes read per tick
SP_ST_FRAMING           EQU 0x40        ; UART status: framing error since the last read

; The queue is a ring of records in call order, each with a 4-byte header:
; type, length low, length high, utterance number. Types are the command
; of a setting or BYE (payload as sent), JP_CMD_APPEND for a piece of an
; utterance, JP_CMD_SPEAK, JP_CMD_PHONEME or JP_CMD_PIECE for its end, and
; SP_REC_ABORT for an utterance given up by its caller. A PIECE end holds
; the piece's flags byte; with bit 7 clear the same byte is also the first
; byte of the utterance, with bit 7 set (an utterance begun by speech_add)
; the tick sends it first and the utterance again after it. A call writes
; its records and then stores sp_qtail once. sp_qhead is the oldest record
; not yet answered; an utterance stays from sp_qhead on until its end is
; answered, while sp_cur walks through its pieces.
SP_REC_ABORT            EQU 0x7F

; sp_stream: the stream the calls have open
SP_S_OPEN               EQU 1
SP_S_DROPPED            EQU 2   ; a piece lost or the link reopened: the rest is not stored

; speech_listed: the state of the list asked for with speech_list
SP_L_NONE               EQU 0   ; none asked for since the last start
SP_L_PENDING            EQU 1   ; asked for, not yet answered
SP_L_READY              EQU 2   ; the reply payload is in the buffer
SP_L_FAIL               EQU 3   ; refused, or lost with the queue

sp_code_start:

; omit begin: dot
; As speech_start, with the UART as the last speech_start or speech_attach
; left it: reads and writes no port, so it may stand in for a tick in the
; tick's handler, as the way out of DOWN. In: A = idle limit for joshua link
; in seconds (0 = none). Out: A = 0, carry clear. Uses AF, BC, DE, HL.
speech_restart:
        ld e,a
        xor a
        ld (sp_state),a         ; OFF: a tick from here on does nothing
        ld d,a
        push de
        jr sp_st_clear
; omit end

; Start, or start again. In: A = idle limit for joshua link in seconds
; (0 = none). Sets NR 0xA0 bits 5:4 and, when NR 0x7F is 0xFF, the frame
; register and the 115200 prescaler for the video timing in NR 0x11; with
; any other NR 0x7F the UART is left as found. Reads and writes no port
; 0x243B or 0x253B. Out: A = 0, carry clear. Uses AF, BC, DE, HL.
speech_start:
        ld d,0
        jr sp_start
; As speech_start, but the first attempt begins with one HELLO to a link
; left up by a program that ended with speech_leave. Answered within
; SP_T_PROBE, that link is used; otherwise the usual open follows at once,
; and the failed HELLO is neither counted nor recorded. A reply giving a
; protocol version other than 2 is the exception: DOWN, with NOLINK.
speech_attach:
        ld d,4                  ; sp_sub: the confirming HELLO
sp_start:
        ld e,a
        xor a
        ld (sp_state),a         ; OFF: a tick from here on does nothing
        push de
        ld bc,0x153B
        in a,(c)
        and 0x40
        push af
        ld a,0x40
        out (c),a               ; Pi UART
        defb 0xED,0xC7,0xA0     ; NEXTREG A,0xA0: UART to the Pi, other bits
        or 0x30                 ; written back as read; bit 1 reads 0 on
        defb 0xED,0x92,0xA0     ; boards without the SPI slave option
        defb 0xED,0xC7,0x7F     ; NEXTREG A,0x7F
        inc a
        jr nz,sp_st_found       ; NR 0x7F not 0xFF: UART left as found
        ld b,0x16               ; 0x163B: 8N1, no flow control
        ld a,0x18
        out (c),a
        defb 0xED,0xC7,0x11     ; 115200 from the video timing
        and 0x07
        add a,a
        ld l,a
        ld h,0
        ld de,sp_presc_table
        add hl,de
        ld e,(hl)
        inc hl
        ld d,(hl)               ; DE = prescaler, below 0x4000
        ld bc,0x143B
        ld a,e
        and 0x7F
        out (c),a               ; bits 6:0
        ld a,e
        rla
        ld a,d
        rla
        or 0x80
        out (c),a               ; bits 13:7
        inc b                   ; 0x153B: Pi selected, bits 16:14 = 0
        ld a,0x50
        out (c),a
sp_st_found:
        pop af
        ld bc,0x153B
        out (c),a               ; bit 4 clear
sp_st_clear:
        ld hl,sp_vars           ; the queue itself is not cleared
        ld de,sp_vars+1
        ld bc,sp_vars_end-sp_vars-1
        ld (hl),0
        ldir
        ld a,JP_SYNC_REQ
        ld (sp_hbuf),a
        ld hl,sp_q
        ld (sp_qhead),hl
        ld (sp_qtail),hl
        ld (sp_cur),hl
        pop de
        ld a,d
        ld (sp_sub),a
        ld (sp_probe),a         ; not 0 while the probe HELLO is out
        ld a,e
        ld (sp_idle),a          ; A = limit, for the digits below
        ld hl,sp_cmd_text       ; joshua link <limit>
        ld de,sp_cmdline
        ld bc,12
        ldir
        ex de,hl
        ld c,0                  ; digits written
        ld b,100
        call sp_digit
        ld b,10
        call sp_digit
        add a,0x30
        ld (hl),a
        inc hl
        ld (hl),0x0A
        inc hl
        ld de,sp_cmdline
        or a
        sbc hl,de
        ld a,l
        ld (sp_cmdlen),a
        ld a,SP_OPENING
        ld (sp_state),a         ; last: the tick may run from here on
        xor a
        ret

; A = A mod B, the quotient written at HL as a digit unless it is a leading
; zero. C counts digits written. Uses AF, D.
sp_digit:
        ld d,0x30-1
sp_dg_sub:
        inc d
        sub b
        jr nc,sp_dg_sub
        add a,b
        push af
        ld a,d
        cp 0x30
        jr nz,sp_dg_put
        ld a,c
        or a
        jr z,sp_dg_out
sp_dg_put:
        ld (hl),d
        inc hl
        inc c
sp_dg_out:
        pop af
        ret

; One step of the library. In: A = milliseconds since the last call.
; Order: read Rx, add the time, judge timeouts, send. In OFF and DOWN no
; port is touched; otherwise the Pi UART is selected and port 0x153B bit 6
; is put back as found. Uses AF, BC, DE, HL.
speech_tick:
        ld e,a
        ld a,(sp_state)
        or a
        ret z
        cp SP_DOWN
        ret z
        ld d,a
        ld a,e
        ld (sp_ms),a
        ld bc,0x153B
        in a,(c)
        and 0x40
        ld (sp_save_sel),a
        ld a,0x40
        out (c),a               ; bit 4 clear leaves the prescaler alone
        xor a
        ld (sp_done),a
        ld a,d
        cp SP_WAIT
        jr z,sp_tk_wait
        cp SP_UP
        jr z,sp_tk_link
        ld a,(sp_sub)
        cp 4
        jr nc,sp_tk_link        ; the confirming HELLO is an exchange
        call sp_open_step
        jr sp_tk_exit
sp_tk_wait:
        call sp_wait_drop
        ld hl,sp_timer
        call sp_t_add
        ld de,SP_T_REOPEN
        call sp_due
        call nc,sp_open_begin
        jr sp_tk_exit
sp_tk_link:
        call sp_link_step
sp_tk_exit:
        ld bc,0x153B
        ld a,(sp_save_sel)
        out (c),a
        ret

; Add the tick's milliseconds to the 16-bit timer at HL, stopping at 65535.
; Preserves HL. Uses AF.
sp_t_add:
        ld a,(sp_ms)
        add a,(hl)
        ld (hl),a
        ret nc
        inc hl
        inc (hl)
        dec hl
        ret nz
        ld a,0xFF
        ld (hl),a
        inc hl
        ld (hl),a
        dec hl
        ret

; Out: carry clear when the timer at HL has reached DE. Uses AF, HL.
sp_due:
        ld a,(hl)
        inc hl
        ld h,(hl)
        ld l,a
        or a
        sbc hl,de
        ret

; Out: NZ when the Tx buffer is empty. Uses AF, BC.
sp_tx_empty:
        ld bc,0x133B
        in a,(c)
        and 0x10
        ret

; Reset the Pi UART's Tx and Rx: frame register with bit 7 set, then clear.
; Other frame bits are kept as found. Uses AF, BC.
sp_empty_buffers:
        ld bc,0x163B
        in a,(c)
        or 0x80
        out (c),a
        and 0x7F
        out (c),a
        ret

; Write E bytes from HL to the UART as they are. Uses AF, BC, E, HL.
sp_out_n:
        ld bc,0x133B
sp_on_next:
        ld a,e
        or a
        ret z
        ld a,(hl)
        out (c),a
        inc hl
        dec e
        jr sp_on_next

; Called with A = UART status of 0x40 or more: a framing error is noted in
; sp_uart_err. An overflow never sets bit 6, so it does not count. Keeps A.
sp_rx_note:
        bit 6,a
        ret z
        ld (sp_uart_err),a
        ret

; Read and discard received bytes, at most SP_RX_BUDGET. Uses AF, BC, E.
sp_rx_drop:
        ld e,SP_RX_BUDGET
sp_rd_next:
        ld bc,0x133B
        in a,(c)
        cp SP_ST_FRAMING
        call nc,sp_rx_note
        rra
        ret nc
        inc b                   ; 0x143B
        in a,(c)
        dec e
        jr nz,sp_rd_next
        ret

; Begin an open attempt. A new session holds no stream: an open one is
; dropped.
sp_open_begin:
; omit begin: stream
        xor a
        call sp_lost_c
; omit end
        xor a
        ld (sp_sub),a
        ld (sp_uart_err),a
        ld h,a
        ld l,a
        ld (sp_timer),hl
        ld a,SP_OPENING
        ld (sp_state),a
        ret

; The open sequence before the confirming HELLO. In: A = sp_sub (0..3).
; 0: empty the buffers, send 0x15. 1: quiet for SP_T_QUIET, send 0x15.
; 2: quiet for SP_T_KILL2, send the command line. 3: scan for the HELLO.
; Every write waits for an empty Tx buffer, SP_T_TX at most.
sp_open_step:
        or a
        jr nz,sp_os_quiet
        call sp_empty_buffers
        ld a,0x15
        ld b,0x13               ; 0x133B
        out (c),a
sp_os_next:
        ld hl,sp_sub
        inc (hl)
        ld hl,0
        ld (sp_timer),hl
        ret
sp_os_quiet:
        cp 3
        jr z,sp_os_scan
        call sp_rx_drop
        ld hl,sp_timer
        call sp_t_add
        ld de,SP_T_QUIET
        ld a,(sp_sub)
        dec a
        jr z,sp_os_wait
        ld de,SP_T_KILL2
sp_os_wait:
        push de
        call sp_due
        pop de
        ret c
        call sp_tx_empty
        jr nz,sp_os_send
        ld hl,SP_T_TX
        add hl,de
        ex de,hl
        ld hl,sp_timer
        call sp_due
        ret c
        ld a,JP_ST_NOLINK
        jp sp_open_fail
sp_os_send:
        ld a,(sp_sub)
        dec a
        jr nz,sp_os_cmd
        ld a,0x15
        out (c),a               ; BC = 0x133B
        jr sp_os_next
sp_os_cmd:
        ld hl,sp_cmdline
        ld a,(sp_cmdlen)
        ld e,a
        call sp_out_n
        ld hl,sp_win
        ld b,JP_HELLO_LEN+6
        xor a
sp_os_clr:
        ld (hl),a
        inc hl
        djnz sp_os_clr
        jr sp_os_next
; A 12-byte sliding window finds the HELLO reply inside whatever the shell
; prints: SYNC, CMD, SEQ 0, STATUS, LEN, payload, XOR.
sp_os_scan:
        ld a,SP_RX_BUDGET
sp_sc_next:
        ld (sp_budget),a
        ld bc,0x133B
        in a,(c)
        cp SP_ST_FRAMING
        call nc,sp_rx_note
        rra
        jr nc,sp_sc_time
        inc b                   ; 0x143B
        in a,(c)
        ld hl,sp_win+1          ; slide the window, new byte last
        ld de,sp_win
        ld bc,JP_HELLO_LEN+5
        ldir
        ld (de),a
        ld a,(sp_win+JP_HELLO_LEN) ; a 6-byte NODAEMON reply ends the window
        cp JP_SYNC_REP
        jr nz,sp_sc_ok
        ld hl,sp_win+JP_HELLO_LEN
        ld de,sp_tpl_nodaemon
        ld b,5
        call sp_chk
        ld a,JP_ST_NODAEMON
        jp z,sp_open_fail
sp_sc_ok:
        ld a,(sp_win)
        cp JP_SYNC_REP
        jr nz,sp_sc_more
        ld hl,sp_win
        ld de,sp_tpl_ok
        ld b,JP_HELLO_LEN+5
        call sp_chk
        jr z,sp_sc_found
sp_sc_more:
        ld a,(sp_budget)
        dec a
        jr nz,sp_sc_next
sp_sc_time:
        ld hl,sp_timer
        call sp_t_add
        ld de,SP_T_SCAN
        call sp_due
        ret c
        ld a,JP_ST_NOLINK
        jp sp_open_fail
sp_sc_found:                    ; the version is judged on the reply to our HELLO
        xor a
        ld (sp_seq),a
        jp sp_os_next

; Test the B + 1 byte frame at HL: XOR of the bytes after SYNC is 0 and the
; first 5 bytes equal the header at DE. Out: Z when both hold.
; Uses AF, B, DE, HL.
sp_chk:
        push hl
        xor a
sp_chk_xor:
        inc hl
        xor (hl)
        djnz sp_chk_xor
        pop hl
        ret nz
        ld b,5
sp_chk_hdr:
        ld a,(de)
        cp (hl)
        ret nz
        inc de
        inc hl
        djnz sp_chk_hdr
        ret

; A tick with the link process there: sub-states 4 (send the confirming
; HELLO), 5 (its reply) and 6 (send again the settings the Pi last accepted)
; of OPENING, and UP.
sp_link_step:
        ld a,(sp_xstate)
        or a
        jr nz,sp_ls_parse
        call sp_rx_drop         ; no request outstanding: dropped
        jr sp_ls_time
sp_ls_parse:
        ld a,SP_RX_BUDGET
sp_ls_rx:
        ld (sp_budget),a
        ld bc,0x133B
        in a,(c)
        rra
        jr nc,sp_ls_time
        inc b                   ; 0x143B
        in e,(c)
        ld a,(sp_xstate)
        or a
        call nz,sp_rx_byte
        ld a,(sp_done)
        or a
        ret nz
        ld a,(sp_budget)
        dec a
        jr nz,sp_ls_rx
sp_ls_time:
        ld hl,sp_xtimer
        call sp_t_add
        ld hl,sp_uptime
        call sp_t_add
        ld hl,sp_retry_t
        call sp_t_add
        ld hl,sp_giveup_t
        call sp_t_add
        ld hl,sp_since
        call sp_t_add
        ld hl,sp_poll_t
        call sp_t_add
        ld a,(sp_xstate)
        or a
        jr z,sp_ls_send
; omit begin: dot list
        ld a,(sp_xcmd)          ; a LIST reply read in part in this tick: the
        cp JP_CMD_LIST          ; wait starts again, not judged
        jr nz,sp_ls_judge
        ld a,(sp_rx_st)
        or a
        jr z,sp_ls_judge        ; no reply begun
        ld a,(sp_budget)
        cp SP_RX_BUDGET
        jr z,sp_ls_judge        ; no byte read in this tick
        ld hl,0
        ld (sp_xtimer),hl
        ret
sp_ls_judge:
; omit end
        ld hl,sp_xtimer
        ld de,(sp_xlimit)
        call sp_due
        ret c
        ld a,JP_ST_TIMEOUT
        jp sp_fail
sp_ls_send:
        call sp_tx_empty
        jr nz,sp_ls_free
        ld hl,sp_xtimer         ; counts while the Tx buffer is not empty
        ld de,SP_T_TX
        call sp_due
        ret c
        ld a,JP_ST_TIMEOUT
        jp sp_fail
sp_ls_free:
        ld hl,0
        ld (sp_xtimer),hl
        ld a,(sp_state)
        cp SP_UP
        jp z,sp_up_send
        ld hl,sp_sub
        ld a,(hl)
        cp 6
        jp z,sp_replay
        inc (hl)                ; 5: one exchange proves both directions and
        ld a,JP_CMD_HELLO       ; tells the link process the Next is there
        ld de,sp_hello_req
        ld b,JP_HELLO_REQ_LEN
        call sp_send
        ld a,(sp_probe)
        or a
        ret z
        ld hl,SP_T_PROBE        ; speech_attach: a link left up answers at once
        ld (sp_xlimit),hl
        ret

; Build one request and write it to the UART. In: A = cmd, DE = payload
; (in the queue, or anywhere else), B = payload bytes (0..255). For APPEND
; the offset sp_u_off goes first and as many of the B bytes are taken as
; keep the frame within 64 wire bytes: 15 at most go on SYNC, the header,
; the offset and the XOR byte. Out: sp_tx_n = payload bytes taken.
; Uses AF, BC, DE, HL.
sp_send:
        ld (sp_xcmd),a
        xor a
        ld (sp_xor),a
        ld a,b
        ld (sp_tx_n),a          ; less the bytes not taken, below
        ld hl,sp_dbuf
        ld c,49                 ; wire bytes left for the payload
sp_sd_data:                     ; HL = next store in sp_dbuf
        ld a,b
        or a
        jr z,sp_sd_hdr
        ld a,(de)
        call sp_esc_q           ; carry: two wire bytes
        jr c,sp_sd_esc
        ld a,c
        or a
        jr z,sp_sd_hdr          ; does not fit
        dec c
        ld a,(de)
        jr sp_sd_raw
sp_sd_esc:
        ld a,c
        cp 2
        jr c,sp_sd_hdr
        dec c
        dec c
        ld (hl),JP_ESC
        inc hl
        ld a,(de)
        xor JP_ESC_XOR
sp_sd_raw:
        ld (hl),a
        inc hl
        ld a,(sp_xor)
        ex de,hl
        xor (hl)
        ex de,hl
        ld (sp_xor),a
        inc de                  ; sp_q_next, in line
        ld a,e
        cp sp_q_end&0xFF
        jr nz,sp_sd_took
        ld a,d
        cp sp_q_end>>8
        jr nz,sp_sd_took
        ld de,sp_q
sp_sd_took:
        dec b
        jr sp_sd_data
sp_sd_hdr:
        ld (sp_dend),hl
        ld a,(sp_tx_n)
        sub b
        ld (sp_tx_n),a
        ld hl,sp_hbuf+1
        ld (sp_txp),hl
        ld hl,sp_seq
        inc (hl)
        ld a,(sp_xcmd)
        call sp_put
        ld a,(sp_seq)
        call sp_put
        ld a,(sp_xcmd)
        cp JP_CMD_APPEND
        ld a,(sp_tx_n)
        jr nz,sp_sd_len
        add a,2
sp_sd_len:
        call sp_put             ; LEN low
        xor a
        call sp_put             ; LEN high
        ld a,(sp_xcmd)
        cp JP_CMD_APPEND
        jr nz,sp_sd_xor
        ld a,(sp_u_off)
        call sp_put
        ld a,(sp_u_off+1)
        call sp_put
sp_sd_xor:
        ld hl,(sp_txp)
        ld de,sp_hbuf
        or a
        sbc hl,de
        ld a,l
        ld hl,(sp_dend)
        ld (sp_txp),hl
        push af
        ld a,(sp_xor)
        call sp_put             ; XOR byte, after the payload
        pop af
        ld e,a
        ld hl,sp_hbuf
        call sp_out_n
        ld hl,(sp_txp)
        ld de,sp_dbuf
        or a
        sbc hl,de
        ld e,l
        ld hl,sp_dbuf
        call sp_out_n
        ld hl,SP_T_REPLY
        ld a,(sp_xcmd)
        call sp_is_job
        jr nz,sp_sd_limit
        ld hl,SP_T_REPLY_SLOW   ; SPEAK, PHONEME and PIECE
sp_sd_limit:
        ld (sp_xlimit),hl
        ld hl,0
        ld (sp_xtimer),hl
        ld a,1
        ld (sp_xstate),a
        ret

; Append A to the frame at sp_txp: a byte below 0x20, 0x7F, a double quote
; or one of $ & ' ( ) ; < > \ ` | } goes as JP_ESC then the byte XOR JP_ESC_XOR,
; so no byte the Pi's shell acts on is sent. sp_xor takes the byte as
; given. Preserves BC, DE. Uses AF, HL.
sp_put:
        ld hl,sp_xor
        push af
        xor (hl)
        ld (hl),a
        pop af
        call sp_esc_q
        jr nc,sp_put_raw
        push af
        ld a,JP_ESC
        call sp_put_raw
        pop af
        xor JP_ESC_XOR
sp_put_raw:
        ld hl,(sp_txp)
        ld (hl),a
        inc hl
        ld (sp_txp),hl
        ret

; Out: carry set when A is a byte that is sent escaped. Preserves A.
sp_esc_q:
        cp 0x80
        ret nc
        cp 0x61
        jr c,sp_eq_low
        cp 0x7C                 ; 0x61..0x7B, the lower-case letters: as they are
        jr nc,sp_eq_top
        or a
        ret
sp_eq_low:
        cp 0x20
        ret c
        cp 0x3F
        jr nc,sp_eq_hi
        cp 0x3B
        jr nc,sp_eq_3b
        cp 0x2A
        jr nc,sp_eq_no          ; 0x2A..0x3A
        cp 0x26
        jr nc,sp_eq_yes         ; 0x26..0x29
        cp 0x20
        jr z,sp_eq_no
        bit 0,a
        jr nz,sp_eq_no          ; 0x21, 0x23, 0x25
        jr sp_eq_yes            ; 0x22, 0x24
sp_eq_3b:                       ; 0x3B..0x3E: all but 0x3D
        cp 0x3D
        jr z,sp_eq_no
        jr sp_eq_yes
sp_eq_hi:                       ; 0x3F..0x7F
        cp 0x7C
        jr nc,sp_eq_top
        cp 0x5C
        jr z,sp_eq_yes
        cp 0x60
        jr z,sp_eq_yes
sp_eq_no:
        or a
        ret
sp_eq_top:                      ; 0x7C..0x7F: all but 0x7E
        cp 0x7E
        jr z,sp_eq_no
sp_eq_yes:
        scf
        ret

; One received byte of a reply. In: E = byte. sp_rx_st: 0 waiting for SYNC,
; 1..4 CMD, SEQ, STATUS, LEN, 5 payload, 6 XOR.
sp_rx_byte:
        ld a,(sp_rx_st)
        or a
        jr nz,sp_rb_in
        ld a,e
        cp JP_SYNC_REP
        ret nz
        xor a
        ld (sp_rx_xor),a
        ld hl,sp_reply
        ld (sp_rx_ptr),hl
        inc a
        ld (sp_rx_st),a
        ret
sp_rb_in:
        ld d,a
        ld hl,sp_rx_xor
        ld a,e
        xor (hl)
        ld (hl),a
        ld a,d
        cp 6
        jr z,sp_rb_end
        ld hl,(sp_rx_ptr)
        ld (hl),e
        inc hl
        ld (sp_rx_ptr),hl
        cp 5
        jr z,sp_rb_pay
        inc a
        ld (sp_rx_st),a
        cp 5
        ret nz
; omit begin: dot list
        ld a,(sp_xcmd)          ; the request in hand, not the reply's CMD
        cp JP_CMD_LIST
        jr nz,sp_rb_cap
        ld hl,(sp_l_buf)        ; a LIST payload goes to the caller's buffer
        ld (sp_rx_ptr),hl
        ld a,e
        jr sp_rb_len
sp_rb_cap:
; omit end
        ld a,e                  ; LEN
        cp 7
        jr nc,sp_rb_bad         ; longer than any fixed-length reply
; omit begin: dot list
sp_rb_len:
; omit end
        ld (sp_rx_left),a
        or a
        ret nz
sp_rb_xor_next:
        ld a,6
        ld (sp_rx_st),a
        ret
sp_rb_pay:
        ld hl,sp_rx_left
        dec (hl)
        ret nz
        jr sp_rb_xor_next
sp_rb_end:
        ld a,(sp_rx_xor)
        or a
        jr nz,sp_rb_bad
        ld hl,(sp_reply)        ; L = CMD, H = SEQ
        ld a,(sp_xcmd)
        cp l
        jr nz,sp_rb_bad
        ld a,(sp_seq)
        cp h
        jr nz,sp_rb_bad
        ld a,(sp_reply_status)
        cp JP_ST_BADFRAME       ; the link process may have lost framing
        jr z,sp_fail
        cp JP_ST_NODAEMON
        jr z,sp_fail
        or a
        jr nz,sp_rb_take
        ld a,(sp_xcmd)          ; an OK reply must carry its command's LEN
; omit begin: dot list
        cp JP_CMD_LIST
        jr z,sp_rb_list
; omit end
        ld e,a
        ld d,0
        ld hl,sp_rep_lens
        add hl,de
        ld a,(sp_reply_len)
        cp (hl)
        jr z,sp_rb_take
sp_rb_bad:
        ld a,JP_ST_TIMEOUT
        jr sp_fail
; omit begin: dot list
sp_rb_list:                     ; an OK LIST reply carries the more byte, LEN 1 or more
        ld a,(sp_reply_len)
        or a
        jr z,sp_rb_bad
; omit end
sp_rb_take:
        xor a
        ld (sp_rx_st),a
        ld (sp_xstate),a
        ld h,a
        ld l,a
        ld (sp_since),hl
        ld a,(sp_xcmd)
        or a                    ; JP_CMD_HELLO
        jp nz,sp_reply_up
; The confirming HELLO is answered: audio on, then the settings.
        ld a,(sp_reply_status)
        or a
        jr nz,sp_fail
        ld a,(sp_reply_data)    ; the session's protocol: any other frames
        cp JP_PROTO_VERSION     ; requests differently
        jr nz,sp_rb_proto
        ld hl,sp_reply_data
        ld de,sp_hello
        ld bc,6
        ldir
sp_nr_audio_on:
        defb 0xED,0x91,0xA2,0xD2        ; NEXTREG 0xA2,0xD2
        ld a,6
        ld (sp_sub),a
        xor a
        ld (sp_rp_i),a
        ld (sp_probe),a
        ret
sp_rb_proto:                    ; another protocol: no attempt will do better
        ld a,JP_ST_NOLINK
        ld d,SP_CMD_LINK
        call sp_note
        jp sp_go_down

; A failed exchange or open attempt. In: A = status to record.
sp_fail:
        ld e,a
        ld a,(sp_state)
        cp SP_UP
        ld a,e
        jr nz,sp_open_fail
; Failed exchange while UP: reopen at once. Up for less than SP_T_STABLE
; counts as a failed attempt.
        ld d,SP_CMD_LINK        ; the link's, unless a request awaits its reply
        ld a,(sp_xstate)
        or a
        jr z,sp_fl_note
        ld a,(sp_xcmd)
        ld d,a
sp_fl_note:
        ld a,e
        call sp_note
        ld a,d
        cp SP_CMD_LINK
        jr z,sp_fl_rewind
        cp JP_CMD_BYE
        jp z,sp_go_off
        cp JP_CMD_STOP
        jr nz,sp_fl_job
        ld a,1                  ; STOP unanswered: it goes again once UP
        ld (sp_stop_again),a
        jr sp_fl_rewind
sp_fl_job:
        call sp_is_job
        jr nz,sp_fl_rewind
        call sp_cur_hdr         ; SPEAK, PHONEME or PIECE in flight: it may already
        call sp_consume         ; be queued on the Pi, so it is not sent again
sp_fl_rewind:
        call sp_rewind          ; pieces go again from offset 0
        ld a,(sp_flags)
        and 0x02                ; own speech goes on playing on the Pi
        push af
        call sp_link_clear
        pop af
        ld (sp_flags),a
        ld hl,sp_uptime
        ld de,SP_T_STABLE
        call sp_due
        ld hl,sp_tries
        jr c,sp_fl_count
        ld (hl),0
        jp sp_open_begin
sp_fl_count:
        inc (hl)
        ld a,(hl)
        cp SP_OPEN_TRIES
        jp c,sp_open_begin
        jr sp_go_down

; A failed open attempt. In: A = status to record.
sp_open_fail:
        ld e,a
        ld hl,sp_probe
        ld a,(sp_closing)
        or a
        jr nz,sp_of_count       ; closing: no open follows
        or (hl)
        jr z,sp_of_count
        ld (hl),0               ; the probe found no link: open at once,
        call sp_link_clear      ; nothing recorded or counted
        jp sp_open_begin
sp_of_count:
        ld a,(sp_uart_err)      ; no link, with framing errors: the speeds differ
        or a
        jr z,sp_oc_note
        ld a,e
        cp JP_ST_NOLINK
        jr nz,sp_oc_note
        ld e,JP_ST_SPEED
sp_oc_note:
        ld a,e
        ld d,SP_CMD_LINK
        call sp_note
        call sp_link_clear
        ld a,(sp_closing)
        or a
        jr nz,sp_go_off
        ld (sp_stop_pend),a
        ld (sp_stop_again),a
        ld (sp_refresh),a
        ld hl,sp_failn          ; every utterance queued is dropped in WAIT,
        inc (hl)                ; settings stay
        ld hl,sp_tries
        inc (hl)
        ld a,(hl)
        cp SP_OPEN_TRIES
        jr nc,sp_go_down
        ld hl,0
        ld (sp_timer),hl
        ld a,SP_WAIT
        ld (sp_state),a
        ret
sp_go_down:
        ld a,SP_DOWN
        jr sp_go_end
sp_go_off:
        xor a
sp_go_end:                      ; A = state: the queue is emptied
        push af
        ld hl,sp_failn
        inc (hl)
        call sp_link_clear
        ld hl,(sp_qtail)
        ld (sp_qhead),hl
        ld (sp_cur),hl
        xor a
        ld (sp_stop_pend),a
        ld (sp_stop_again),a
        ld (sp_refresh),a
        ld (sp_dropping),a
        pop af
        ld (sp_state),a
        ret

; In WAIT, every tick: all utterance records queued so far are to be
; dropped (a call the failing tick interrupted may add one after it), and
; those at the head of the queue leave at once, 8 a tick, so their room is
; free for the next attempt. A setting at the head stays until it is sent.
sp_wait_drop:
        ld hl,(sp_qtail)
        call sp_drop_to
        ld a,8
sp_wd_next:
        ld (sp_budget),a
        ld hl,(sp_cur)
        ld de,(sp_qtail)
        or a
        sbc hl,de
        ret z
        call sp_cur_hdr
        ld a,(sp_rh)
        cp SP_REC_ABORT
        jr z,sp_wd_drop
        cp JP_CMD_APPEND
        jr z,sp_wd_utt
        call sp_is_job
        ret nz
sp_wd_utt:
        ld a,(sp_rh+3)          ; later pieces of the same utterance go too
        ld (sp_bad_uid),a
        ld a,1
        ld (sp_discard),a
sp_wd_drop:
        call sp_consume
        ld a,(sp_budget)
        dec a
        jr nz,sp_wd_next
        ret

; Record status A for speech_error, with the command of the request in
; hand. Changes D only.
sp_note_x:
        push af
        ld a,(sp_xcmd)
        ld d,a
        pop af
; Record status A, command D, for speech_error. Preserves all registers.
sp_note:
        push af
        push hl
        ld l,a
        ld h,d
        ld (sp_err),hl          ; sp_err, sp_err_cmd: one store
        ld hl,sp_errn
        inc (hl)                ; speech_wait and speech_error see it
        pop hl
        pop af
        ret

; Empty both UART buffers and forget the exchange in hand, so nothing held
; back by flow control is sent later. Ends the tick's work. Uses AF, BC.
sp_link_clear:
        call sp_empty_buffers
        xor a
        ld (sp_xstate),a
        ld (sp_rx_st),a
        ld (sp_flags),a
        inc a
        ld (sp_done),a
        ret

; Send again what the Pi last accepted, one request a tick: SELECT, VOICE,
; then each PARAM in id order, but of pitch and speed the one accepted last
; goes last (on the SP0256 and TMS5220 the two are one value). Then UP.
sp_replay:
        ld hl,sp_rp_i
        ld a,(hl)
        inc (hl)
        or a
        jr nz,sp_ry_voice
        ld a,(sp_m_have)
        or a
        jr z,sp_replay
        ld de,sp_m_engine
        ld b,1
        ld a,JP_CMD_SELECT
        jp sp_send
sp_ry_voice:
        dec a
        jr nz,sp_ry_param
        ld a,(sp_m_vlen)
        or a
        jr z,sp_replay
        ld b,a
        ld de,sp_m_voice
        ld a,JP_CMD_VOICE
        jp sp_send
sp_ry_param:                    ; A = 1..5: that id; 6: the one held back
        cp 7
        jr nc,sp_ry_up
        cp 6
        jr z,sp_ry_last
        ld hl,sp_m_last
        cp (hl)
        jr z,sp_replay
        jr sp_ry_id
sp_ry_last:
        ld a,(sp_m_last)
        or a
        jr z,sp_replay
sp_ry_id:
        ld e,a
        ld d,0
        ld hl,sp_m_pset-1
        add hl,de
        ld a,(hl)
        or a
        jr z,sp_replay
        ld hl,sp_m_par-1
        add hl,de
        ld a,(hl)
        ld hl,sp_rp_arg
        ld (hl),e
        inc hl
        ld (hl),a
        ld de,sp_rp_arg
        ld b,2
        ld a,JP_CMD_PARAM
        jp sp_send
sp_ry_up:
        ld hl,0
        ld (sp_uptime),hl
        ld (sp_since),hl
        ld a,SP_UP
        ld (sp_state),a
        ret

; Keep the setting just answered OK for sp_replay. In: sp_rh, sp_pay.
; An accepted SELECT forgets the voice and the values, an accepted PARAM
; RESET the values. Uses AF, BC, DE, HL.
sp_remember:
        ld hl,(sp_pay)
        ld d,(hl)
        call sp_q_next
        ld e,(hl)               ; PARAM value
        ld a,(sp_rh)
        cp JP_CMD_SELECT
        jr nz,sp_rm_param
        ld a,d
        ld (sp_m_engine),a
        ld a,1
        ld (sp_m_have),a
        xor a
        ld (sp_m_vlen),a
sp_rm_clear:
        ld hl,sp_m_pset
        ld b,JP_PARAM_COUNT-1
        xor a
sp_rm_zero:
        ld (hl),a
        inc hl
        djnz sp_rm_zero
        ld (sp_m_last),a
        ret
sp_rm_param:
        cp JP_CMD_PARAM
        jr nz,sp_rm_voice
        ld a,d
        or a                    ; JP_PARAM_RESET
        jr z,sp_rm_clear
        cp JP_PARAM_COUNT
        ret nc
        ld c,a
        ld b,0
        ld hl,sp_m_par-1
        add hl,bc
        ld (hl),e
        ld hl,sp_m_pset-1
        add hl,bc
        ld (hl),1
        cp JP_PARAM_SPEED+1
        ret nc
        ld (sp_m_last),a        ; pitch or speed
        ret
sp_rm_voice:
        cp JP_CMD_VOICE
        ret nz                  ; DEFAULTS: kept by the Pi
        ld a,(sp_rh+1)
        ld (sp_m_vlen),a
        ld b,a
        ld hl,(sp_pay)
        ld de,sp_m_voice
sp_rm_copy:
        ld a,(hl)
        ld (de),a
        inc de
        call sp_q_next
        djnz sp_rm_copy
        ret

; Send what is due while UP, one request: a pending STOP, a STATUS asked for
; by speech_refresh, the STATUS poll while own speech plays, the heartbeat
; STATUS a quarter of the idle limit after the last reply, a MARK asked for
; by speech_mark, then the queue in order. After a STATUS or MARK the queue
; has the next turn.
sp_up_send:
        ld a,(sp_stop_pend)
        or a
        jr z,sp_us_again
        xor a
        ld (sp_stop_pend),a
        ld (sp_stop_again),a
        ld hl,(sp_stop_mark)
        call sp_drop_to
sp_us_stop:
        ld a,JP_CMD_STOP
        ld b,0
        jp sp_send
sp_us_again:
        ld a,(sp_stop_again)
        or a
        jr z,sp_uq_start
        xor a
        ld (sp_stop_again),a
        jr sp_us_stop
; omit begin: dot mark
sp_us_mark:
        res 1,(hl)              ; HL = sp_refresh
        ld a,JP_CMD_MARK
        jr sp_us_ask
; omit end
sp_us_status:
        ld hl,sp_refresh
        res 0,(hl)
        ld hl,0
        ld (sp_poll_t),hl
        ld a,JP_CMD_STATUS
sp_us_ask:                      ; A = STATUS or MARK
        ld hl,sp_st_last
        ld (hl),1
        ld b,0
        jp sp_send
sp_uq_start:
        ld hl,sp_st_last
        ld a,(hl)
        ld (hl),0
        or a
        jr nz,sp_us_queue       ; a STATUS or MARK went last: the queue has this turn
        ld hl,sp_refresh
        bit 0,(hl)
        jr nz,sp_us_status
        ld a,(sp_flags)
        bit 1,a
        jr z,sp_us_beat
        ld hl,sp_poll_t
        ld de,SP_T_POLL
        call sp_due
        jr nc,sp_us_status
sp_us_beat:
        ld a,(sp_idle)
        or a
        jr z,sp_us_ask_mark     ; no limit, no heartbeat
        ld h,a
        ld l,0
        ex de,hl                ; DE = limit * 256
        ld l,a
        ld h,0
        add hl,hl
        ld b,h
        ld c,l
        add hl,hl
        add hl,bc               ; HL = limit * 6
        ex de,hl
        or a
        sbc hl,de
        ex de,hl                ; DE = limit * 250 ms
        ld hl,sp_since
        call sp_due
        jr nc,sp_us_status
sp_us_ask_mark:                 ; after the poll and heartbeat: MARK never starves them
; omit begin: dot mark
        ld hl,sp_refresh
        bit 1,(hl)
        jr nz,sp_us_mark
; omit end
sp_us_queue:
        ld a,8                  ; records dropped in one tick at most
sp_uq_next:
        ld (sp_budget),a
        ld hl,(sp_cur)
        ld a,(sp_dropping)
        or a
        jr z,sp_uq_have
        ld de,(sp_dropto)
        push hl
        or a
        sbc hl,de
        pop hl
        jr nz,sp_uq_have
        xor a
        ld (sp_dropping),a
sp_uq_have:
        ld de,(sp_qtail)
        push hl
        or a
        sbc hl,de
        pop hl
        ret z                   ; nothing queued
        call sp_q_hdr
        ld a,(sp_rh)
        cp SP_REC_ABORT
        jr z,sp_uq_drop
        cp JP_CMD_APPEND
        jr z,sp_uq_utt
        call sp_is_job
        jr z,sp_uq_utt
        ld a,(sp_rh+1)          ; a setting or BYE: the payload as queued
        ld b,a
        ld de,(sp_pay)
        ld a,(sp_rh)
        jp sp_send
sp_uq_utt:
        ld a,(sp_dropping)
        or a
        jr nz,sp_uq_mark
        ld a,(sp_discard)
        or a
        jr z,sp_uq_live
        ld a,(sp_rh+3)
        ld hl,sp_bad_uid
        cp (hl)
        jr z,sp_uq_drop
        xor a
        ld (sp_discard),a       ; another utterance
        jr sp_uq_live
sp_uq_mark:                     ; later pieces of a dropped utterance go too
        ld a,(sp_rh+3)
        ld (sp_bad_uid),a
        ld a,1
        ld (sp_discard),a
sp_uq_drop:
; omit begin: stream
        call sp_lost_q
; omit end
sp_uq_skip:
        call sp_consume
        ld a,(sp_budget)
        dec a
        jr nz,sp_uq_next
        ret
sp_uq_live:
; omit begin: stream
        ld a,(sp_pfx)
        dec a
        jr nz,sp_ul_rec
        ld de,sp_pflags         ; a piece's flags byte, ahead of its utterance
        ld b,1
        ld a,JP_CMD_APPEND
        jp sp_send              ; at offset 0
; omit end
sp_ul_rec:
        ld a,(sp_rh)
        cp JP_CMD_APPEND
        jr nz,sp_uq_job
        ld hl,(sp_rh+1)         ; bytes of the piece not yet sent
        ld de,(sp_cur_off)
        or a
        sbc hl,de
        ld b,l
        ld a,h
        or a
        jr z,sp_uq_piece
        ld b,255
sp_uq_piece:
        push bc
        ld hl,(sp_pay)
        ld b,d
        ld c,e
        call sp_q_add
        ex de,hl
        pop bc
        ld a,JP_CMD_APPEND
        jp sp_send
sp_uq_job:                      ; the utterance's end: SPEAK, PHONEME or PIECE, empty
        ld a,(sp_retrying)
        or a
        jr z,sp_uq_job_go
        ld hl,sp_retry_t
        ld de,SP_T_RETRY
        call sp_due
        ret c
sp_uq_job_go:
        ld a,(sp_rh)
        ld b,0
        cp JP_CMD_PIECE
        jp nz,sp_send           ; without stream no PIECE is queued: always taken
; omit begin: stream
        ld hl,(sp_pay)
        ld e,(hl)               ; the piece's flags
        ld hl,sp_tk_lost
        bit 0,e
        jr z,sp_uj_lost
        ld (hl),b               ; a first piece: a stream after the loss
sp_uj_lost:
        bit 0,(hl)
        jr nz,sp_uq_skip        ; the rest of a lost stream is not sent
        bit 7,e
        jp z,sp_send            ; the flags went first, in the utterance
        ld a,(sp_pfx)
        or a
        ld a,JP_CMD_PIECE
        jp nz,sp_send           ; the flags went first, by themselves
        ld a,e                  ; the utterance goes again, after the flags
        ld (sp_pfx),a           ; not 0: sp_rewind makes it 1
        and JP_PIECE_FIRST|JP_PIECE_LAST
        ld (sp_pflags),a
        jp sp_rewind
; omit end

; omit begin: dot list
; LIST answered while UP: the length before the state, as speech_listed
; reads the state first. Then it leaves the queue as a setting does.
sp_rp_list:
        ld a,(sp_reply_status)
        or a
        ld a,SP_L_FAIL
        jr nz,sp_rl_state
        ld a,(sp_reply_len)
        ld (sp_l_len),a
        ld a,SP_L_READY
sp_rl_state:
        ld (sp_l_state),a
        jr sp_rp_set
; omit end

; A reply to anything but the confirming HELLO. A = sp_xcmd, the command
; answered. In OPENING it is a setting sent again: a refusal is recorded
; and the settings go on.
sp_reply_up:
        ld a,(sp_state)
        cp SP_UP
        jr nz,sp_rp_note
        ld a,(sp_xcmd)
        cp JP_CMD_APPEND
        jr z,sp_rp_append
        cp JP_CMD_BYE
        jp z,sp_go_off
        call sp_is_job
        jp z,sp_rp_job
        cp JP_CMD_STATUS
        jr z,sp_rp_status
; omit begin: dot mark
        cp JP_CMD_MARK
        jr z,sp_rp_mark
; omit end
; omit begin: dot list
        cp JP_CMD_LIST
        jr z,sp_rp_list
; omit end
        cp JP_CMD_STOP
        jr z,sp_rp_note
; omit begin: dot list
sp_rp_set:
; omit end
        call sp_cur_hdr         ; a setting: answered, so it leaves the queue
        call sp_rp_note
        call z,sp_remember
        jp sp_consume
sp_rp_note:                     ; a status other than OK is recorded. Out: Z if OK
        ld a,(sp_reply_status)
        or a
        ret z
        call sp_note_x
        ret
sp_rp_copy5:                    ; DE = where the reply's 5 payload bytes go
        ld hl,sp_reply_data
        ld bc,5
        ldir
        ret
; omit begin: dot mark
sp_rp_mark:
        call sp_rp_note
        ret nz
        ld de,sp_mark
        jr sp_rp_copy5
; omit end
sp_rp_status:
        call sp_rp_note
        ret nz
        ld de,sp_status
        call sp_rp_copy5
        ld hl,sp_flags
        res 2,(hl)
        ld a,(sp_status)
        or a
        jr z,sp_rs_done
        set 2,(hl)              ; the Pi is speaking, for any client
sp_rs_done:
        ld a,(sp_status+1)      ; nothing waiting or playing on the Pi at all
        or a
        jr z,sp_rs_over
        ld a,(sp_ticket)
        ld b,a
        ld a,(sp_status+4)      ; done counter
        sub b
        and 0x80                ; finished when (done - ticket) AND 0xFF < 0x80
        ret nz
sp_rs_over:
        res 1,(hl)
        ret
sp_rp_append:
        ld a,(sp_reply_status)
        or a
        jr nz,sp_rp_refused
; omit begin: stream
        ld hl,sp_pfx
        ld a,(hl)
        dec a
        jr nz,sp_ra_data
        inc (hl)                ; 2: the flags byte is held, the utterance follows it
        inc a
        ld (sp_u_off),a
        ret
; omit end
sp_ra_data:
        call sp_cur_hdr
        ld a,(sp_tx_n)
        ld e,a
        ld d,0
        ld hl,(sp_u_off)
        add hl,de
        ld (sp_u_off),hl
        ld hl,(sp_cur_off)
        add hl,de
        ld (sp_cur_off),hl
        ld de,(sp_rh+1)
        or a
        sbc hl,de
        ret c                   ; more of this piece to send
        ld hl,(sp_pay)
        ld bc,(sp_rh+1)
        call sp_q_add
        ld (sp_cur),hl
        ld hl,0
        ld (sp_cur_off),hl
        ret
sp_rp_refused:                  ; the utterance is discarded, with the pieces
        call sp_note_x         ; its caller adds later
        call sp_cur_hdr
        ld a,(sp_rh+3)
        ld (sp_bad_uid),a
        ld a,1
        ld (sp_discard),a
        jp sp_rewind
sp_rp_job:
        ld a,(sp_reply_status)
        or a
        jr z,sp_rj_ok
        cp JP_ST_FULL
        jr z,sp_rj_retry
        cp JP_ST_AUDIOBUSY
        jr z,sp_rj_retry
        cp JP_ST_AUDIOLATE
        jr z,sp_rj_retry
sp_rj_drop:
        call sp_note_x
        call sp_cur_hdr
; omit begin: stream
        call sp_lost_q
; omit end
        jr sp_consume
sp_rj_retry:                    ; the Pi keeps the pending text: the empty
        ld e,a                  ; request goes again
        ld a,(sp_retrying)
        or a
        jr z,sp_rj_first
; omit begin: stream
        ld a,(sp_xcmd)          ; FULL on a piece: no limit, the queue
        cp JP_CMD_PIECE         ; empties as the earlier pieces play
; omit end
        jr nz,sp_rj_again       ; without stream NZ is from OR A above: always taken
; omit begin: stream
        ld a,e
        cp JP_ST_FULL
        jr nz,sp_rj_again
        ld a,(sp_closing)       ; unless speech_close is waiting behind it
        or a
        jr nz,sp_rj_again
; omit end
sp_rj_first:
        ld a,1
        ld (sp_retrying),a
        ld hl,0
        ld (sp_giveup_t),hl
sp_rj_again:
        push de
        ld hl,sp_giveup_t
        ld de,SP_T_GIVEUP
        call sp_due
        pop de
        ld a,e
        jr nc,sp_rj_drop
        ld hl,0
        ld (sp_retry_t),hl
        ret
sp_rj_ok:
        ld a,(sp_reply_data)
        ld (sp_ticket),a
        ld hl,sp_flags
        set 1,(hl)
        ld hl,0
        ld (sp_poll_t),hl
sp_rj_consume:
        call sp_cur_hdr
; The record read last, and everything before it, leaves the queue.
sp_consume:
        ld hl,(sp_pay)
        ld bc,(sp_rh+1)
        call sp_q_add
        ld (sp_qhead),hl
; omit begin: stream
        xor a
        ld (sp_pfx),a
; omit end
; The next request starts at sp_qhead, an utterance from its first byte,
; after a piece's flags byte if that went first.
sp_rewind:
        ld hl,(sp_qhead)
        ld (sp_cur),hl
        ld hl,0
        ld (sp_cur_off),hl
        ld (sp_u_off),hl
        xor a
        ld (sp_retrying),a
; omit begin: stream
        ld hl,sp_pfx
        or (hl)
        ret z
        ld (hl),1
; omit end
        ret

; omit begin: stream
; The record read last is a piece left unsent or refused: the rest of its
; stream is not sent, and the stream the calls have open, if the piece is
; of it, is dropped. Other records: nothing. Uses AF, HL.
sp_lost_q:
        ld a,(sp_rh)
        cp JP_CMD_PIECE
        ret nz
        ld a,(sp_rh+3)
        ld hl,sp_s_uid
        sub (hl)
        rla                     ; carry: a piece of an earlier stream
; In: carry clear to drop the stream the calls have open.
sp_lost_c:
        ld hl,sp_tk_lost
        ld (hl),1
        ret c
        ld hl,sp_stream
        ld a,(hl)
        or a
        ret z
        ld (hl),SP_S_DROPPED
        ret
; omit end

; Out: Z when A is SPEAK, PHONEME or PIECE: a job. Keeps A.
sp_is_job:
; omit begin: stream
        cp JP_CMD_PIECE
        ret z
; omit end
        cp JP_CMD_SPEAK
        ret z
        cp JP_CMD_PHONEME
        ret

; Drop every utterance record from sp_qhead up to HL as the queue reaches
; it. Uses AF, HL.
sp_drop_to:
        ld (sp_dropto),hl
        ld a,1
        ld (sp_dropping),a
        jr sp_rewind

; Read the header of the record at sp_cur (sp_cur_hdr) or HL (sp_q_hdr)
; into sp_rh, and the address of its payload into sp_pay.
; Uses AF, B, DE, HL.
sp_cur_hdr:
        ld hl,(sp_cur)
sp_q_hdr:
        ld de,sp_rh
        ld b,4
sp_qh_next:
        ld a,(hl)
        ld (de),a
        inc de
        call sp_q_next
        djnz sp_qh_next
        ld (sp_pay),hl
        ret

; HL = queue address after HL. Preserves BC, DE. Uses AF.
sp_q_next:
        inc hl
        push de
        ex de,hl
        ld hl,sp_q_end
        or a
        sbc hl,de
        ex de,hl
        pop de
        ret nz
        ld hl,sp_q
        ret

; HL = queue address BC bytes after HL (BC below SP_QUEUE_SIZE).
; Preserves BC, DE. Uses AF.
sp_q_add:
        add hl,bc
        push de
        ld de,sp_q_end
        or a
        sbc hl,de
        jr nc,sp_qa_wrap
        add hl,de
        pop de
        ret
sp_qa_wrap:
        ld de,sp_q
        add hl,de
        pop de
        ret

; Out: HL = bytes free in the queue. Uses AF, DE.
sp_q_free:
        ld hl,(sp_qtail)
        ld de,(sp_qhead)        ; one load: the tick may move it
        or a
        sbc hl,de
        jr nc,sp_qf_used
        ld de,SP_QUEUE_SIZE
        add hl,de
sp_qf_used:
        ex de,hl
        ld hl,SP_QUEUE_SIZE-1
        or a
        sbc hl,de
        ret

; Write a record header at HL. In: A = type, BC = length. Out: HL = address
; of the payload. Preserves BC, DE. Uses AF.
sp_w_hdr:
        ld (hl),a
        call sp_q_next
        ld (hl),c
        call sp_q_next
        ld (hl),b
        call sp_q_next
        ld a,(sp_uid)
        ld (hl),a
        jp sp_q_next

; The routines below return carry clear and A = 0 on OK, carry set and
; A = status otherwise: NOLINK in a state that cannot take the call (judged
; before the arguments), INVALID, or NOROOM when the queue is full, with
; nothing stored. A result of the request itself is read with speech_error.
; They use AF, BC, DE, HL.

; Add HL, BC (0..1024 bytes) to the utterance being built (speech_add), or
; add them and end it as text (speech_say) or as engine data
; (speech_phoneme). An utterance is 1 to 1024 bytes in all.
;
; speech_more ends it as a piece of a stream: the first since the last
; stream ended starts one. A piece is 1 to 1023 bytes in all. While a
; stream is open speech_phoneme ends it, sending the last piece (0 to 1023
; bytes); speech_stop and speech_close end it too. While it is dropped (a
; piece lost, or the link reopened) speech_more and the speech_phoneme that
; ends it store nothing and return OK.
speech_add:
        xor a
        jr sp_utt
; omit begin: stream
speech_more:
        ld a,JP_CMD_PIECE
        jr sp_utt
; omit end
speech_phoneme:
        ld a,JP_CMD_PHONEME
        jr sp_utt
speech_say:
        ld a,JP_CMD_SPEAK
; Also entered by the z88dk wrapper: A = 0, JP_CMD_SPEAK, JP_CMD_PHONEME or
; JP_CMD_PIECE (not in a build without group stream); HL, BC as above.
sp_utt:
        ld (sp_w_end),a
        ld a,(sp_failn)         ; read before the state: an attempt that
        ld (sp_w_gen),a         ; fails from here on is seen by the next call
        ld a,(sp_state)
        dec a
        cp 2                    ; OPENING or UP
        jr c,sp_ut_state
sp_ut_nolink:
        xor a
        ld (sp_utt_open),a
        ld a,JP_ST_NOLINK
        scf
        ret
sp_ut_state:
        ld (sp_w_src),hl
        ld (sp_w_len),bc
; omit begin: stream
        ld a,0x80
        ld (sp_w_flags),a       ; not a piece
; omit end
        ld hl,0
        ld a,(sp_utt_open)
        or a
        jr z,sp_ut_total
        ld a,(sp_utt_gen)       ; its earlier pieces went with a failed open
        ld e,a                  ; attempt: the utterance is over
        ld a,(sp_w_gen)
        cp e
        jr nz,sp_ut_nolink
        ld hl,(sp_utt_len)
sp_ut_total:
        add hl,bc
        jp c,sp_ut_big
        ex de,hl                ; DE = length of the utterance with these
        ld hl,JP_MAX_REQ_PAYLOAD
; omit begin: stream
        ld a,(sp_stream)
        ld c,a
; omit end
        ld a,(sp_w_end)
; omit begin: stream
        ld b,JP_PIECE_LAST
        cp JP_CMD_PHONEME
        jr z,sp_ut_phon
        cp JP_CMD_PIECE
        jr nz,sp_ut_cmp
        ld a,c
        sub 1
        ld a,0
        rla                     ; first with no stream open, else continuing
        ld b,a
        jr sp_ut_piece
sp_ut_phon:
        inc c
        dec c
        jr z,sp_ut_cmp          ; no stream: a PHONEME
sp_ut_piece:                    ; B = flags, C = stream
        ld a,c
        cp SP_S_DROPPED
        jp z,sp_ut_gone
        ld a,(sp_utt_open)
        rrca                    ; bit 7: the flags are not in the utterance
        or b
        ld (sp_w_flags),a
        ld a,JP_CMD_PIECE
        ld (sp_w_end),a
        ld hl,JP_PIECE_MAX
        ld a,b
        xor JP_PIECE_LAST       ; 0: a last piece, which may be empty
; omit end
sp_ut_cmp:                      ; A = 0 when the utterance may be empty
        or a
        sbc hl,de
        jp c,sp_ut_big
        or a
        jr z,sp_ut_fit
        ld a,d
        or e
        jp z,sp_ut_empty
sp_ut_fit:
        ld (sp_w_total),de
        ld hl,(sp_w_len)        ; room for the piece, and for the end record
        ld bc,4                 ; whenever that comes
; omit begin: stream
        ld a,(sp_w_end)
        cp JP_CMD_PIECE
        jr nz,sp_ut_room
        ld c,10                 ; a piece: two headers and its flags twice
        jr sp_ut_need
; omit end
sp_ut_room:
        ld a,h
        or l
        jr z,sp_ut_need
        add hl,bc
sp_ut_need:
        add hl,bc
        push hl
        call sp_q_free
        pop de
        or a
        sbc hl,de
        ld a,JP_ST_NOROOM
        ret c
        ld a,(sp_utt_open)
        or a
        jr nz,sp_ut_write
        ld hl,sp_uid
        inc (hl)
        ld a,(sp_w_gen)
        ld (sp_utt_gen),a
sp_ut_write:
        ld hl,(sp_qtail)
        ld bc,(sp_w_len)
        ld de,(sp_w_src)
; omit begin: stream
        ld a,(sp_w_flags)
        rla
        jr c,sp_ut_data         ; no flags byte ahead of the bytes
        inc bc
        ld a,JP_CMD_APPEND
        call sp_w_hdr
        ld a,(sp_w_flags)
        ld (hl),a
        call sp_q_next
        dec bc
        jr sp_ut_copy
; omit end
sp_ut_data:
        ld a,b
        or c
        jr z,sp_ut_end
        ld a,JP_CMD_APPEND
        call sp_w_hdr
sp_ut_copy:
        ld a,b
        or c
        jr z,sp_ut_end
        ex de,hl                ; HL = source, DE = queue
        push hl
        ld hl,sp_q_end
        sbc hl,de               ; room before the end; carry clear from the OR C
        sbc hl,bc
        jr nc,sp_ut_one         ; the bytes fit before the end
        push hl                 ; room - count, negative
        add hl,bc
        ld b,h
        ld c,l                  ; BC = room
        pop hl
        ex (sp),hl              ; HL = source, stack = room - count
        ldir                    ; up to the end
        ld de,sp_q
        pop bc
        xor a
        sub c
        ld c,a
        sbc a,a
        sub b
        ld b,a                  ; BC = count - room
        ldir                    ; the rest from the start
        ex de,hl
        jr sp_ut_end
sp_ut_one:
        pop hl
        ldir
        ex de,hl
        ld a,h
        cp sp_q_end>>8
        jr nz,sp_ut_end
        ld a,l
        cp sp_q_end&0xFF
        jr nz,sp_ut_end
        ld hl,sp_q
sp_ut_end:
        ld a,(sp_w_end)
        or a
        jr z,sp_ut_open
        ld bc,0
; omit begin: stream
        cp JP_CMD_PIECE
        jr nz,sp_ut_endw
        inc c                   ; the flags again, for the tick
        call sp_w_hdr
        ld a,(sp_w_flags)
        ld (hl),a
        ld e,a
        call sp_q_next
        ld a,e
        and JP_PIECE_FIRST|JP_PIECE_LAST
        jr z,sp_ut_commit       ; a continuing piece: the stream as the tick left it
        ld a,(sp_uid)
        ld (sp_s_uid),a         ; before the state: the tick reads it after
        ld a,e
        and JP_PIECE_FIRST      ; first: open; last: none
        ld (sp_stream),a
        jr sp_ut_commit
; omit end
sp_ut_endw:
        call sp_w_hdr
sp_ut_commit:
        ld (sp_qtail),hl        ; one store: the tick sees all of it or none
        xor a
        ld (sp_utt_open),a
        ret
sp_ut_open:
        ld (sp_qtail),hl
        ld hl,(sp_w_total)
        ld (sp_utt_len),hl
        ld a,1
        ld (sp_utt_open),a
        xor a
        ret
; omit begin: stream
sp_ut_gone:                     ; the stream is dropped: nothing is stored,
        bit 1,b                 ; and its end leaves no stream
        jr z,sp_ut_abort
        xor a
        ld (sp_stream),a
; omit end
; Give up the utterance being built, if one is: an ABORT record.
; Out: A = 0, carry clear. Uses AF, BC, HL.
sp_ut_abort:
        ld hl,sp_utt_open
        xor a
        cp (hl)
        ld (hl),a
        ret z
        ld hl,(sp_qtail)        ; 4 bytes are free: every piece kept them
        ld a,SP_REC_ABORT
        ld bc,0
        call sp_w_hdr
        ld (sp_qtail),hl
        xor a
        ret
sp_ut_big:                      ; over the limit: speech_add leaves the
        ld a,(sp_w_end)         ; utterance as it was, an end discards it
        or a
        call nz,sp_ut_abort
        jr sp_ut_invalid
sp_ut_empty:
        xor a
        ld (sp_utt_open),a
sp_ut_invalid:
        ld a,JP_ST_INVALID
        scf
        ret

; DEFAULTS. In: A = 1, the session's settings become those every new
; session starts with; 0, new sessions start from the Pi's configuration.
; Not sent again after a reopen: the Pi keeps them.
speech_defaults:
        ld (sp_w_arg),a
        ld a,JP_CMD_DEFAULTS
        ld bc,1
        jr sp_set_arg

; SELECT. In: A = engine id.
speech_select:
        ld (sp_w_arg),a
        ld a,JP_CMD_SELECT
        ld bc,1
        jr sp_set_arg

; PARAM. In: A = parameter id, E = value.
speech_param:
        ld (sp_w_arg),a
        ld a,e
        ld (sp_w_arg+1),a
        ld a,JP_CMD_PARAM
        ld bc,2
sp_set_arg:
        ld hl,sp_w_arg
; Queue a setting. In: A = cmd, HL = payload, BC = length (0..31).
; Refused inside an open utterance: a SELECT between the pieces would
; empty the Pi's pending text.
sp_set:
        ld e,a
        ld a,(sp_state)
        dec a
        cp 3                    ; OPENING, UP or WAIT
        ld a,JP_ST_NOLINK
        ccf
        ret c
        ld a,e
sp_set_rec:
        ld (sp_w_end),a
        ld (sp_w_src),hl
        ld a,(sp_utt_open)
        or a
        jr nz,sp_ut_invalid
        push bc
        call sp_q_free
        pop bc
        ld de,4
        or a
        sbc hl,de
        jr c,sp_set_full
        sbc hl,bc
        jr c,sp_set_full
; omit begin: dot list
sp_set_write:                   ; sp_w_end, sp_w_src and BC as above
; omit end
        ld hl,(sp_qtail)
        ld a,(sp_w_end)
        call sp_w_hdr
        ld de,(sp_w_src)
        ld a,c
        or a
        jr z,sp_set_commit
        ld b,c
sp_set_copy:
        ld a,(de)
        ld (hl),a
        inc de
        call sp_q_next
        djnz sp_set_copy
sp_set_commit:
        ld (sp_qtail),hl
        xor a
        ret
sp_set_full:
        ld a,JP_ST_NOROOM
        scf
        ret

; VOICE. In: HL = name, B = length (1..31), every byte 0x20 to 0x7E and
; none that is sent escaped; no terminator is sent.
speech_voice:
        ld a,(sp_state)
        dec a
        cp 3
        ld a,JP_ST_NOLINK
        ccf
        ret c
        ld a,b
        dec a
        cp JP_VOICE_MAX
        jp nc,sp_ut_invalid     ; B = 0 or above 31
        push hl
        ld c,b
sp_vo_check:
        ld a,(hl)
        cp 0x80
        jr nc,sp_vo_bad
        call sp_esc_q
        jr c,sp_vo_bad
        inc hl
        djnz sp_vo_check
        pop hl
        ld a,JP_CMD_VOICE
        jr sp_set_rec           ; BC = length
sp_vo_bad:
        pop hl
        jp sp_ut_invalid

; omit begin: dot list
; LIST, queued in call order with the settings: the tick sends it and
; writes the reply payload to the buffer, and speech_listed gives its state.
; In: A = kind (JP_LIST_*), DE = index of the first name, HL = a 255-byte
; buffer, kept in place and writable while speech_listed reads SP_L_PENDING.
; Out: as the calls above; INVALID inside an utterance begun with speech_add,
; or while a list is pending. Uses AF, BC, DE, HL.
speech_list:
        ld c,a                  ; kind
        ld a,(sp_state)
        dec a
        cp 3                    ; OPENING, UP or WAIT
        ld a,JP_ST_NOLINK
        ccf
        ret c
        ld a,(sp_l_state)
        cp SP_L_PENDING
        jp z,sp_ut_invalid
        ld a,(sp_utt_open)
        or a
        jp nz,sp_ut_invalid
        push hl
        push de
        call sp_q_free          ; preserves C
        ld de,4+3
        or a
        sbc hl,de
        pop hl                  ; HL = index
        pop de                  ; DE = buffer
        jr c,sp_set_full
        ld (sp_l_arg+1),hl      ; the request payload: kind, index low, high
        ld a,c
        ld (sp_l_arg),a
        ld a,SP_L_PENDING       ; the state, then the address, then sp_qtail:
        ld (sp_l_state),a       ; the tick's handler never reads READY with
        ld (sp_l_buf),de        ; the new buffer
        ld hl,sp_l_arg
        ld (sp_w_src),hl
        ld a,JP_CMD_LIST
        ld (sp_w_end),a
        ld bc,3
        jp sp_set_write

; Out: A = SP_L_NONE, SP_L_PENDING, SP_L_READY or SP_L_FAIL, B = payload
; bytes in the buffer (1 to 255 when SP_L_READY, else 0), HL = the buffer
; address last given to speech_list, carry clear. A list pending reads
; SP_L_FAIL once the state is OFF or DOWN. Reads only, so the tick's handler
; may call it. Uses AF, B, HL.
speech_listed:
        ld b,0
        ld a,(sp_l_state)       ; read once: the tick stores the length first
        cp SP_L_PENDING
        jr z,sp_ld_link
        cp SP_L_READY
        jr nz,sp_ld_out
        ld hl,sp_l_len
        ld b,(hl)
        jr sp_ld_out
sp_ld_link:
        ld a,(sp_state)
        dec a
        cp 3                    ; OPENING, UP or WAIT: still pending
        ld a,SP_L_PENDING
        jr c,sp_ld_out
        ld a,SP_L_FAIL
sp_ld_out:
        ld hl,(sp_l_buf)
        or a
        ret
; omit end

; Drop every utterance not yet answered, the one being built included, and
; send STOP ahead of the queue. Settings and BYE stay queued.
speech_stop:
        ld a,(sp_state)
        dec a
        cp 2                    ; OPENING or UP
        jr nc,sp_stop_out
        ld hl,(sp_qtail)
        ld (sp_stop_mark),hl
        ld a,1
        ld (sp_stop_pend),a     ; after the mark: the tick acts on this
sp_stop_out:
        xor a
        ld (sp_utt_open),a
; omit begin: stream
        ld (sp_stream),a        ; the stream ends: the next piece is a first
; omit end
        ret

; Ask for a STATUS exchange as soon as the link is free; speech_status then
; has its reply. Nothing is done unless the state is OPENING or UP.
speech_refresh:
        ld c,1
sp_ask:                         ; C = the sp_refresh bit to set
        ld a,(sp_state)
        dec a
        cp 2
        jr nc,sp_rf_out
        ld hl,sp_refresh
        ld a,(hl)
        or c
        ld (hl),a
sp_rf_out:
        xor a
        ret

; Out: HL = the 5 payload bytes of the last STATUS reply.
speech_status:
        ld hl,sp_status
        ret

; omit begin: dot mark
; Ask for a MARK exchange as soon as the link is free, as speech_refresh
; does for STATUS. Out: HL = the 5 payload bytes of the last MARK reply,
; zeros until one arrives, then the ticket of this program's last utterance
; accepted by the Pi.
speech_mark:
        ld c,2
        call sp_ask
        ld hl,sp_mark
        ret
; omit end

; End without BYE: the state is OFF at once and nothing is sent, so joshua
; link stays up until its idle limit for a program that calls
; speech_attach. Call it once speech_wait (A = 0) has returned with carry
; clear; anything still queued is dropped. Out: A = 0, carry clear.
speech_leave:
        xor a
        ld (sp_state),a
        ret

; Queue BYE behind everything queued; after its reply the state is OFF.
; In WAIT the state is OFF at once. Refused inside an open utterance.
speech_close:
        ld a,(sp_state)
        or a
        ret z
        cp SP_DOWN
        jr z,sp_cl_ok
        cp SP_WAIT
        jr nz,sp_cl_queue
        xor a
        ld (sp_state),a
        ret
sp_cl_queue:
        ld a,(sp_utt_open)
        or a
        jp nz,sp_ut_invalid
; omit begin: stream
        ld (sp_stream),a        ; A = 0: the stream ends
; omit end
        inc a
        ld (sp_closing),a       ; an open attempt that fails now ends in OFF
        ld a,JP_CMD_BYE
        ld bc,0
        call sp_set_rec
        ret nc
        ld hl,sp_closing
        ld (hl),0               ; A and flags kept
        ret
sp_cl_ok:
        xor a
        ret

; Out: HL = bytes speech_add can take now, carry clear. Uses AF, DE.
speech_room:
        call sp_q_free
        ld de,8                 ; a piece's header and the end record
        or a
        sbc hl,de
        ret nc
        ld hl,0
        or a
        ret

; Out: A = link state, B = flags (bit 0 work waiting, bit 1 own speech not
; finished, bit 2 Pi speaking), carry clear. Uses AF, B, DE, HL.
speech_state:
        ld b,0
        ld hl,(sp_qhead)
        ld de,(sp_qtail)
        or a
        sbc hl,de
        jr nz,sp_ss_work
        ld a,(sp_stop_pend)
        or a
        jr nz,sp_ss_work
        ld a,(sp_stop_again)
        or a
        jr nz,sp_ss_work
        ld a,(sp_refresh)
        or a
        jr nz,sp_ss_work
        ld a,(sp_xstate)
        or a
        jr nz,sp_ss_work
        ld a,(sp_state)
        cp SP_OPENING
        jr nz,sp_ss_out
sp_ss_work:
        inc b
sp_ss_out:
        ld a,(sp_flags)         ; read last: a tick that takes the reply in
        or b                    ; between sets bit 1 after the work was seen
        ld b,a
        ld a,(sp_state)
        or a
        jr z,sp_ss_none         ; OFF and DOWN: nothing is sent, so nothing
        cp SP_DOWN              ; waits
        ret nz
sp_ss_none:
        ld b,0
        or a
        ret

; omit begin: pump
; Call speech_tick every 4 milliseconds for BC milliseconds, 0 to 65532
; (0 returns at once), rounded up to a multiple of 4, with A = 4. For
; programs that have no interrupt or main loop to tick from; a program
; whose interrupt handler calls speech_tick must not use it. Reads NR
; 0x07 for the CPU speed with NEXTREG A,0x07 and uses no port 0x243B or
; 0x253B. Works with interrupts on or off. Out: A = 0, carry clear.
; Uses AF, BC, DE, HL.
speech_pump:
        push bc
        call sp_pm_speed
        pop bc
        inc bc
        inc bc
        inc bc
        srl b
        rr c
        srl b
        rr c
        ld a,b
        or c
        ret z                   ; A = 0, carry clear
sp_pm_next:
        push bc
        call sp_pm_one
        pop bc
        dec bc
        ld a,b
        or c
        jr nz,sp_pm_next
        ret

; sp_speed = CPU speed code from NR 0x07 bits 5:4 (0 = 3.5 MHz .. 3 = 28 MHz).
sp_pm_speed:
        defb 0xED,0xC7,0x07     ; NEXTREG A,0x07
        rrca
        rrca
        rrca
        rrca
        and 0x03
        ld (sp_speed),a
        ret

; Wait 4 milliseconds less an idle tick, then one tick. The loop is 26 T an
; iteration (DEC HL 6, LD 4, OR 4, JR 12): 544 of them are 14144 T, 4.04 ms
; at 3.5 MHz with a 28.000 MHz master clock, and the count doubles with each
; speed step. A tick with nothing to send takes about 1400 T at any speed,
; SP_PM_TICK iterations, and returns at once in OFF and DOWN. A tick that
; sends a request takes longer, and that time comes on top.
SP_PM_TICK              EQU 54
sp_pm_one:
        ld hl,544
        ld a,(sp_speed)
        or a
        jr z,sp_po_tick
sp_po_scale:
        add hl,hl
        dec a
        jr nz,sp_po_scale
sp_po_tick:
        ld a,(sp_state)
        or a
        jr z,sp_po_wait
        cp SP_DOWN
        jr z,sp_po_wait
        ld de,-SP_PM_TICK
        add hl,de
sp_po_wait:
        dec hl
        ld a,h
        or l
        jr nz,sp_po_wait
        ld a,4
        jp speech_tick

; Pump until everything queued is sent and answered (A = 0), or until this
; program's speech has also finished playing (A = 1). Returns early when
; the state is OFF, WAIT or DOWN, so one call covers one open attempt.
; Out: carry clear, A = 0; or carry set and A = the status recorded during
; the wait (speech_error still returns it), or NOLINK if it ended in WAIT
; or DOWN with none recorded. Same rules as speech_pump.
speech_wait:
        ld (sp_wt_mode),a
        ld a,(sp_errn)
        ld (sp_wt_errn),a
        call sp_pm_speed
sp_wt_next:
        call speech_state
        or a
        jr z,sp_wt_end
        cp SP_WAIT
        jr nc,sp_wt_end
        ld a,(sp_wt_mode)
        or a
        ld a,b
        jr z,sp_wt_sent
        and 0x03
        jr sp_wt_test
sp_wt_sent:
        and 0x01
sp_wt_test:
        jr z,sp_wt_end
        call sp_pm_one
        jr sp_wt_next
sp_wt_end:
        ld a,(sp_errn)
        ld hl,sp_wt_errn
        cp (hl)
        jr nz,sp_wt_err
        ld a,(sp_state)
        cp SP_WAIT
        ld a,0
        ccf
        ret nc                  ; OFF, OPENING or UP
        ld a,JP_ST_NOLINK
        ret
sp_wt_err:
        ld a,(sp_err)
        scf
        ret
; omit end

; Out: A = the last status recorded since the previous call, Z and A = 0 if
; none. Carry clear. Uses AF, HL. A tick that records one during the call
; is reported by this call or the next. Keeps its command for
; speech_error_cmd.
speech_error:
        ld hl,sp_err_seen
        ld a,(sp_errn)
        cp (hl)
        ld (hl),a
        ld hl,(sp_err)          ; L = status, H = its command: one load
        jr nz,sp_er_got
        ld hl,SP_CMD_LINK*256   ; none
sp_er_got:
; omit begin: dot
        ld a,h
        inc a                   ; kept as command + 1, so 0 reads SP_CMD_LINK
        ld (sp_err_seen_cmd),a
; omit end
        ld a,l
        or a
        ret

; omit begin: dot
; Out: A = the command (JP_CMD_*) of the status the last speech_error
; returned; SP_CMD_LINK when it returned 0, when the status came from the
; link, and when there has been no speech_error since speech_start or
; speech_attach. Uses AF.
speech_error_cmd:
        ld a,(sp_err_seen_cmd)
        dec a
        ret
; omit end

; Out: HL = the 6 HELLO payload bytes of the last open.
speech_hello:
        ld hl,sp_hello
        ret

; omit begin: dot
; NR 0xA2: A = 0 writes 0x02 (off), any other A writes 0xD2 (on). Port
; 0x243B is not written. Out: carry clear, A = 0. Uses AF.
speech_audio:
        or a
        ld a,0x02
        jr z,sp_nr_audio_a
        ld a,0xD2
sp_nr_audio_a:
        defb 0xED,0x92,0xA2             ; NEXTREG 0xA2,A
        xor a
        ret
; omit end

sp_cmd_text:
        defm "joshua link "
; HELLO request payload: protocol, client kind, library version
sp_hello_req:
        defb JP_PROTO_VERSION, JP_CLIENT_LIB, SP_LIB_MAJOR, SP_LIB_MINOR
; HELLO reply headers: SYNC, CMD, SEQ, STATUS, LEN
sp_tpl_ok:
        defb JP_SYNC_REP, JP_CMD_HELLO, 0, JP_ST_OK, JP_HELLO_LEN
sp_tpl_nodaemon:
        defb JP_SYNC_REP, JP_CMD_HELLO, 0, JP_ST_NODAEMON, 0
; Reply payload length of an OK reply, indexed by command
sp_rep_lens:
        defb JP_HELLO_LEN       ; JP_CMD_HELLO
        defb 0                  ; JP_CMD_SELECT
        defb 0                  ; JP_CMD_PARAM
        defb 1                  ; JP_CMD_SPEAK
        defb 1                  ; JP_CMD_PHONEME
        defb 0                  ; JP_CMD_STOP
        defb 5                  ; JP_CMD_STATUS
        defb 0                  ; JP_CMD_BYE
        defb 0                  ; JP_CMD_VOICE
        defb 0                  ; JP_CMD_ROMS, not sent
        defb 0                  ; JP_CMD_CURRAH, not sent
        defb 0                  ; JP_CMD_APPEND
        defb 0                  ; JP_CMD_LIST: not used, LEN 1 to 255
        defb 0                  ; JP_CMD_DEFAULTS
        defb 5                  ; JP_CMD_MARK
        defb 1                  ; JP_CMD_PIECE
sp_rep_lens_end:

sp_code_end:

; 115200 prescaler by NR 0x11 AND 7: timings 0..6 clock 28.000 to 33.000 MHz,
; a write of 7 is stored as 0, HDMI runs in timing 0 (core nextreg.txt, 0x11).
sp_presc_table:
        defw 243, 248, 256, 260, 269, 278, 286, 243
sp_presc_end:

; Variables
sp_state:       defb 0          ; SP_OFF .. SP_DOWN
sp_vars:                        ; cleared by speech_start from here
sp_sub:         defb 0          ; step of the open sequence, 0..6
sp_timer:       defw 0          ; ms in the open step, or in WAIT
sp_tries:       defb 0          ; failed attempts in a row
sp_uptime:      defw 0          ; ms since the link came up
sp_err:         defb 0          ; last status recorded
sp_err_cmd:     defb 0          ; its command: read with sp_err as one word
sp_flags:       defb 0          ; speech_state bits 1 and 2
sp_idle:        defb 0          ; idle limit in seconds
sp_ms:          defb 0          ; this tick's milliseconds
sp_done:        defb 0          ; the state changed in this tick
sp_save_sel:    defb 0          ; port 0x153B bit 6 on entry
sp_budget:      defb 0          ; Rx bytes left in this tick
sp_seq:         defb 0
sp_xstate:      defb 0          ; 1 while a request awaits its reply
sp_xcmd:        defb 0          ; its command
sp_xtimer:      defw 0          ; ms waiting for the reply, or for Tx empty
sp_xlimit:      defw 0          ; reply wait
sp_xor:         defb 0
sp_txp:         defw 0          ; frame write pointer
sp_dend:        defw 0          ; end of the payload in sp_dbuf
sp_tx_n:        defb 0          ; payload bytes in the request
sp_u_off:       defw 0          ; bytes of the utterance the Pi holds
sp_rx_st:       defb 0
sp_rx_xor:      defb 0
sp_rx_left:     defb 0
sp_rx_ptr:      defw 0
sp_cmdlen:      defb 0
sp_cmdline:     defs 17         ; joshua link 255, 0x0A
sp_win:         defs JP_HELLO_LEN+6 ; HELLO scan window
sp_hello:       defs 6          ; HELLO payload of the last open
sp_hbuf:        defs 13         ; request SYNC and header as sent
sp_dbuf:        defs 51         ; request payload and XOR as sent
sp_reply:                       ; reply CMD, SEQ, STATUS, LEN, payload
sp_reply_cmd:   defb 0
sp_reply_seq:   defb 0
sp_reply_status: defb 0
sp_reply_len:   defb 0
sp_reply_data:  defs 6
sp_qhead:       defw 0          ; oldest record not yet answered
sp_qtail:       defw 0          ; where the next record goes
sp_cur:         defw 0          ; record the next request comes from
sp_cur_off:     defw 0          ; bytes of that piece the Pi holds
sp_rh:          defs 4          ; record header read last
sp_pay:         defw 0          ; address of its payload
sp_uid:         defb 0          ; utterance number of the last one begun
sp_utt_open:    defb 0          ; an utterance is begun and not ended
sp_utt_len:     defw 0          ; its bytes so far
sp_stop_pend:   defb 0          ; STOP to send
sp_stop_mark:   defw 0          ; sp_qtail when speech_stop was called
sp_dropping:    defb 0          ; utterance records are dropped up to
sp_dropto:      defw 0          ; this queue address
sp_discard:     defb 0          ; records of utterance sp_bad_uid are dropped
sp_bad_uid:     defb 0
sp_retrying:    defb 0          ; the job was answered FULL, AUDIOBUSY or AUDIOLATE
sp_retry_t:     defw 0          ; ms since that answer
sp_giveup_t:    defw 0          ; ms since the first such answer
sp_closing:     defb 0          ; speech_close was called
sp_w_end:       defb 0          ; arguments of the call being queued
sp_w_src:       defw 0
sp_w_len:       defw 0
sp_w_total:     defw 0
sp_w_arg:       defs 2
sp_refresh:     defb 0          ; bit 0: STATUS asked for by speech_refresh; bit 1: MARK by speech_mark
sp_since:       defw 0          ; ms since the last reply
sp_poll_t:      defw 0          ; ms since the last STATUS was sent
sp_status:      defs 5          ; payload of the last STATUS reply
; omit begin: dot mark
sp_mark:        defs 5          ; payload of the last MARK reply
; omit end
sp_ticket:      defb 0          ; ticket of the last job accepted: speech_mark's byte 5
sp_rp_i:        defb 0          ; next step of sp_replay
sp_rp_arg:      defs 2          ; PARAM payload it sends
sp_m_have:      defb 0          ; an engine is remembered
sp_m_engine:    defb 0
sp_m_vlen:      defb 0          ; length of the remembered voice name, or 0
sp_m_voice:     defs JP_VOICE_MAX
sp_m_pset:      defs JP_PARAM_COUNT-1   ; id 1.. is remembered
sp_m_par:       defs JP_PARAM_COUNT-1   ; its value
sp_m_last:      defb 0          ; of pitch and speed, the id accepted last
sp_errn:        defb 0          ; counts statuses recorded
; omit begin: pump
sp_speed:       defb 0          ; NR 0x07 bits 5:4, for speech_pump
; omit end
sp_probe:       defb 0          ; speech_attach's HELLO is out
; omit begin: pump
sp_wt_mode:     defb 0          ; speech_wait: its argument
sp_wt_errn:     defb 0          ; and sp_errn when it began
; omit end
sp_err_seen:    defb 0          ; sp_errn at the last speech_error
sp_uart_err:    defb 0          ; not 0: a framing error was read in this open attempt
; omit begin: dot
sp_err_seen_cmd: defb 0         ; command + 1 of the status it returned, or 0
; omit end
sp_stop_again:  defb 0          ; a STOP went unanswered: it is sent again
sp_st_last:     defb 0          ; a STATUS or MARK was the last request while UP
sp_failn:       defb 0          ; counts open attempts failed and queues emptied
sp_w_gen:       defb 0          ; sp_failn at the start of an utterance call
sp_utt_gen:     defb 0          ; and when the utterance being built began
; omit begin: stream
sp_w_flags:     defb 0          ; flags of the piece being queued; 0x80: not a piece
sp_stream:      defb 0          ; 0 none, SP_S_OPEN, SP_S_DROPPED: the calls' stream
sp_s_uid:       defb 0          ; utterance number of its first piece
sp_tk_lost:     defb 0          ; a piece was lost: pieces up to a first are not sent
sp_pfx:         defb 0          ; 1: a piece's flags go next, by themselves; 2: they went
sp_pflags:      defb 0          ; those flags
; omit end
; omit begin: dot list
sp_l_state:     defb 0          ; SP_L_NONE .. SP_L_FAIL
sp_l_len:       defb 0          ; payload bytes of the LIST reply taken
sp_l_buf:       defw 0          ; the buffer speech_list was given
sp_l_arg:       defs 3          ; LIST payload being queued
; omit end
sp_vars_end:
sp_q:           defs SP_QUEUE_SIZE
sp_q_end:
