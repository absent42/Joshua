; SPDX-License-Identifier: MIT
; Test fixture for tests/next/harness.py. Plain Z80, assembled at 0x8000.

UART_TX     EQU 0x133B          ; R status, W transmit
UART_RX     EQU 0x143B          ; R receive, W prescaler low 14 bits
UART_SEL    EQU 0x153B          ; bit 6 = 1 selects the Pi UART
UART_FRAME  EQU 0x163B
NR_SELECT   EQU 0x243B

ST_RX_AVAIL EQU 0x01
ST_TX_FULL  EQU 0x02

            ORG 0x8000

; Select the Pi UART, read one byte, write it back twice.
; Out: carry clear on success, carry set if a wait expired.
echo:
            call select_pi
            call rx_byte
            ret c
            ld e,a
            call tx_byte
            ret c
            ld a,e
            jp tx_byte

select_pi:
            ld bc,UART_SEL
            ld a,0x40           ; bit 4 clear: prescaler top bits untouched
            out (c),a
            ret

; Wait up to 65536 polls for a received byte.
; Out: A = byte, carry clear; carry set on timeout. Uses BC, HL.
rx_byte:
            ld hl,0
.wait:
            ld bc,UART_TX
            in a,(c)
            and ST_RX_AVAIL
            jr nz,.ready
            dec hl
            ld a,h
            or l
            jr nz,.wait
            scf
            ret
.ready:
            ld b,high UART_RX
            in a,(c)
            or a
            ret

; Wait up to 65536 polls for Tx not full, then send A.
; Out: carry clear on success, carry set on timeout. Uses BC, D, HL; keeps E.
tx_byte:
            ld d,a
            ld hl,0
.wait:
            ld bc,UART_TX
            in a,(c)
            and ST_TX_FULL
            jr z,.ready
            dec hl
            ld a,h
            or l
            jr nz,.wait
            scf
            ret
.ready:
            out (c),d           ; carry clear from AND
            ret

; 35011 T-states including the RET: 10 + 1346 * 26 - 5 + 10.
delay:
            ld bc,1346
.loop:
            dec bc
            ld a,b
            or c
            jr nz,.loop
            ret

spin:
            jr spin

; A = byte, written to the Tx port without waiting.
send:
            ld bc,UART_TX
            out (c),a
            ret

; Out: A = status of the selected UART.
status:
            ld bc,UART_TX
            in a,(c)
            ret

; Out: A = byte from the Rx port.
recv:
            ld bc,UART_RX
            in a,(c)
            ret

; A = frame register value.
set_frame:
            ld bc,UART_FRAME
            out (c),a
            ret

get_frame:
            ld bc,UART_FRAME
            in a,(c)
            ret

; A = register, E = value.
nr_write:
            ld bc,NR_SELECT
            out (c),a
            inc b
            out (c),e
            ret

; A = register. Out: A = value.
nr_read:
            ld bc,NR_SELECT
            out (c),a
            inc b
            in a,(c)
            ret

; BC = port. Out: A = value read.
in_port:
            in a,(c)
            ret

; BC = port, A = value.
out_port:
            out (c),a
            ret

; esxDOS call 0x9A, then HL = 0x1234 with A and flags as the call left them.
esx:
            rst 0x08
            db 0x9A
            ld hl,0x1234
            ret
