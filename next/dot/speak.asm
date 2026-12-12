; SPDX-License-Identifier: MIT
; Copyright (c) 2026 Dan Gibson
; .speak dot command: send text or engine data to the Joshua daemon on the Pi.
; Usage: .speak [options] [text]   (options in docs/user-guide.md)
; Build: scripts/build-next.ps1 dot, which first writes build/speech_dot.asm
; (speech.asm less the blocks of omit group dot) for the INCLUDE below.
;
; Dot command rules (NextZXOS API, "Dot commands"): ORG 0x2000, 8K at most,
; entry HL = arguments (0 if none) ending at 0x00, 0x0D or ':' outside double
; quotes. Exit carry clear = OK; carry set with A = esxDOS error; or carry
; set, A = 0, HL = message whose last character has bit 7 set.
; Plain Z80. Code, variables and buffers all sit in the 8K at 0x2000.

        ORG 0x2000

; esxDOS hooks: RST 0x08 then the hook code. From a dot command HL takes the
; place of IX (NextZXOS API, "The esxDOS-compatible API" and "Calling
; esxDOS-compatible API hooks"; F_OPEN, F_CLOSE, F_READ, F_FSTAT).
F_OPEN          EQU 0x9A
F_CLOSE         EQU 0x9B
F_READ          EQU 0x9D
F_FSTAT         EQU 0xA1
M_DOSVERSION    EQU 0x88            ; carry set: esxDOS; A not 0: 48K mode
M_P3DOS         EQU 0x94            ; DE = call, C = bank, arguments in the alternates
IDE_INTEGER_VAR EQU 0x01C9          ; B = 0, C = variable, H = 1 set, DE = value
ESX_DRIVE       EQU '*'             ; default drive
ESX_MODE_READ   EQU 0x01            ; esx_mode_read + esx_mode_open_exist
FSTAT_SIZE      EQU 7               ; 4-byte file size in the 11-byte F_FSTAT buffer
SCRATCH_LEN     EQU 11              ; F_FSTAT buffer, or HELLO (6) + STATUS (5)
PIECE_LEN       EQU 256             ; payload buffer: a piece of an utterance, the
                                    ; -f name and its 0, or a LIST frame

; Keyboard half-rows: bit 0 low = key down (CAPS SHIFT and SPACE = BREAK)
KEY_CAPS_ROW    EQU 0xFEFE
KEY_SPACE_ROW   EQU 0x7FFE

; Sinclair characters that differ from ASCII, sent as UTF-8
CH_POUND        EQU 0x60
CH_COPYRIGHT    EQU 0x7F
UTF8_LEAD       EQU 0xC2
UTF8_POUND      EQU 0xA3
UTF8_COPYRIGHT  EQU 0xA9

POLL_MS         EQU 100             ; BREAK is tested this often while waiting
KEEP_IDLE       EQU 5               ; -k without n: idle limit in seconds
SP_QUEUE_SIZE   EQU 1100            ; one 1024-byte utterance and its records

speak:
        ld (err_sp),sp
        ld a,h
        or l
        jp z,show_help
        ld (arg_start),hl
        ld c,0                      ; bit 0 set inside double quotes
find_end:
        ld a,(hl)
        or a
        jr z,found_end
        cp 0x0D
        jr z,found_end
        cp '"'
        jr nz,fe_colon
        inc c
fe_colon:
        cp ':'
        jr nz,fe_next
        bit 0,c
        jr z,found_end
fe_next:
        inc hl
        jr find_end
found_end:
        ld (arg_end),hl
        ld hl,vars
        ld b,vars_end-vars
clear_vars:
        ld (hl),0
        inc hl
        djnz clear_vars
        ld hl,(arg_start)
        call skip_sp
        jp z,show_help              ; only spaces
        call parse                  ; check pass: a bad option exits from inside
        ld a,(flag_a)
        or a
        jr z,names_ok
        ld a,(flag_x)
        ld hl,file_len
        or (hl)
        jp nz,err_badopt            ; -a with -x or -f
names_ok:
        ld a,(var_b)
        or a
        jr z,dos_ok
        rst 8
        defb M_DOSVERSION
        jp c,err_badopt             ; -b needs NextZXOS in NextZXOS mode
        or a
        jp nz,err_badopt
        ld hl,'N'<<8|'X'
        sbc hl,bc                   ; carry clear from OR
        jp nz,err_badopt
dos_ok:

; Text: trim trailing spaces, drop surrounding quotes, convert into payload.
        ld hl,(text_start)
        ld a,h
        or l
        jp z,no_text
        ld de,(arg_end)
trim:
        dec de
        ld a,(de)
        cp ' '
        jr z,trim                   ; stops at text_start, which is not a space
        inc de
        ex de,hl                    ; HL = end, DE = start
        or a
        sbc hl,de
        ld b,h
        ld c,l                      ; BC = length, at least 1
        ld a,(de)
        cp '"'
        jr nz,unquoted
        dec hl
        ld a,h
        or l
        jr z,unquoted               ; a lone quote
        add hl,de                   ; HL = last character
        ld a,(hl)
        cp '"'
        jr nz,unquoted
        inc de
        dec bc
        dec bc
unquoted:
        ld a,b
        or c
        jr z,no_text
        ld a,(file_len)
        ld hl,flag_l
        or (hl)
        jp nz,err_badopt            ; -f or -l, and text together
        ld (text_ptr),de
        ld (text_len),bc
        call convert                ; checked and counted, nothing kept
        ld hl,(cv_count)
        ld (data_len),hl
        ld a,(flag_x)
        ld hl,flag_a
        or (hl)
        ld a,JP_CMD_SPEAK
        jr z,set_cmd
        ld a,JP_CMD_PHONEME
set_cmd:
        ld (data_cmd),a
no_text:
        ld a,(file_len)
        or a
        jr z,nt_nofile
        ld a,(flag_l)
        or a
        jp nz,err_badopt            ; -f and -l together
        call check_file
nt_nofile:
        ld hl,(data_len)
        ld a,h
        or l
        ld hl,flag_q
        or (hl)
        ld hl,flag_i
        or (hl)
        ld hl,flag_l
        or (hl)
        ld hl,dflt_op
        or (hl)
        ld hl,keep_idle
        or (hl)
        ld hl,var_b
        or (hl)
        ld hl,msg_nothing
        jp z,fail_msg

; All checks passed: one open attempt (-k: after a HELLO to a link left up),
; then speech_close on every path but the clean end of a -k run.
        ld a,(keep_idle)
        or a
        jr z,open_plain
        call speech_attach
        jr open_wait
open_plain:
        ld a,JP_LINK_IDLE_DEFAULT
        call speech_start
open_wait:
        xor a
        call speech_wait
        jr nc,opened
        push af
        call speech_close
        pop af
        cp JP_ST_NOLINK
        ld hl,msg_nopi
        jp z,fail_msg
        jp fail_status
opened:
        ld a,1
        ld (pass),a
        call parse                  ; run pass: SELECT / VOICE / PARAM in order
        jp c,run_fail
        ld a,(dflt_op)
        or a
        jr z,no_dflt
        dec a                       ; -R: 0, -S: 1
        call speech_defaults
        jp c,run_fail
        xor a
        call speech_wait
        jp c,run_fail
        call speech_error           ; a setting refused before DEFAULTS
        jp nz,run_fail
no_dflt:
        ld a,(flag_l)
        or a
        call nz,do_list
        jp c,run_fail
        ld a,(flag_q)
        or a
        call nz,speech_stop
        jp c,run_fail
        ld bc,(data_len)
        ld a,b
        or c
        jp z,no_job
        call speech_room
        ld (room_empty),hl
        ld a,(file_len)
        or a
        jp nz,job_file
        call convert                ; pieces go to speech_add from put_byte
        ex de,hl
        ld de,payload
        or a
        sbc hl,de
        ld b,h
        ld c,l                      ; BC = what is left in payload, 1..PIECE_LEN
        ld hl,payload
        ld a,(data_cmd)
        cp JP_CMD_SPEAK
        jr nz,job_phoneme
        call speech_say
        jr job_queued
job_phoneme:
        call speech_phoneme
job_queued:
        jp c,run_fail
        ld a,(flag_w)
        add a,a
        inc a                       ; flag bit 0, and bit 1 with -w
        call job_wait
        jr c,close                  ; BREAK
job_end:
        call speech_error           ; a refused utterance is recorded here
        jp nz,run_fail
        call speech_state
        cp SP_UP
        ld a,JP_ST_NOLINK
        jr nz,run_fail
no_job:
        xor a
        ld (in_stream),a            ; all queued: a later failure does not stop it
        ld a,(flag_i)
        ld hl,var_b
        or (hl)
        jr z,close
        call speech_refresh
        jr c,run_fail
        xor a
        call speech_wait
        jr c,run_fail
        call speech_hello
        ld de,scratch
        ld bc,6
        ldir
        call speech_status
        ld bc,5
        ldir
close:
        ld a,(keep_idle)
        or a
        jr z,close_bye
        ld a,(dflt_op)
        dec a
        jr z,close_bye              ; -R: the next run starts from the configuration
        xor a
        call speech_wait            ; -k: everything sent, then the link is left up
        jr nc,keep_left
        push af                     ; failed: BYE after the reopen, first error kept
        call speech_close
        xor a
        call speech_wait
        pop af
        jr close_fail
keep_left:
        call speech_leave
        jr closed
close_bye:
        call speech_close
        jr c,close_fail
        xor a
        call speech_wait            ; until BYE is answered
        jr c,close_fail
closed:
        ld a,(flag_i)
        or a
        call nz,print_info          ; printed after the link is closed
        ld a,(var_b)
        or a
        call nz,set_var
        jp exit_ok
close_fail:                         ; -i report still printed, then A's status
        push af
        ld a,(flag_i)
        or a
        call nz,print_info
        pop af
        jr fail_status

; Failure after the open: a -f stream is stopped, an utterance left open is
; discarded (an end that would make it over JP_MAX_REQ_PAYLOAD bytes;
; refused when none is open), then BYE. The first error is the one reported.
run_esx:                            ; A = esxDOS error
        ld hl,fail_esx
        jr run_end
run_fail:                           ; A = library status
        ld hl,fail_status
run_end:
        push hl
        push af
        ld a,(in_stream)
        or a
        call nz,speech_stop
        ld bc,JP_MAX_REQ_PAYLOAD+1
        call speech_say
        call speech_close
        xor a
        call speech_wait
        pop af
        ret

; A = library status after a successful open -> message exit.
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
        jr fail_msg

err_badopt:
        ld hl,msg_badopt
        jr fail_msg
err_toolong:
        ld hl,msg_toolong
        jr fail_msg
err_badhex:
        ld hl,msg_badhex
        jr fail_msg
err_badchar:
        ld hl,msg_badchar
; Custom message exit, HL = message. Unwinds the stack to the entry level.
fail_msg:
        ld sp,(err_sp)
        xor a
        scf
        ret
; esxDOS error exit, A = error code.
fail_esx:
        ld sp,(err_sp)
        scf
        ret

show_help:
        ld hl,msg_help
        call puts7
exit_ok:
        ld sp,(err_sp)
        xor a
        ret

; -b: %v = 0 when nothing is speaking, else 1 + the queue slots in use, from
; the STATUS in scratch. In: A = variable + 1. A refused write is Bad option.
set_var:
        dec a
        ld c,a
        ld b,0
        ld h,1                      ; set
        ld de,0
        ld a,(scratch+6)
        or a
        jr z,sv_call
        ld a,(scratch+7)
        ld e,a
        inc de
sv_call:
        exx
        ld de,IDE_INTEGER_VAR
        ld c,0                      ; bank 0
        rst 8
        defb M_P3DOS
        jp nc,err_badopt
        ret

; Walk the arguments. Check pass (pass = 0): validate options, set flags and
; text_start; errors exit. Run pass (pass = 1): send SELECT / VOICE / PARAM,
; each one answered before the next.
; Out: carry clear, A = 0; run pass: carry set and A = status on failure.
parse:
        ld hl,(arg_start)
p_next:
        call skip_sp
        jr z,p_done
        cp '-'
        jr nz,p_text
        call get_tok                ; DE = start, BC = length, HL = after
        ld a,b
        or a
        jp nz,err_badopt
        ld a,c
        cp 2
        jp nz,err_badopt
        inc de
        ld a,(de)
        cp '-'
        jr z,p_dashes               ; "--": text follows
        call p_opt
        ret c
        jr p_next
p_dashes:
        call skip_sp
        jr z,p_done
p_text:
        ld a,(pass)
        or a
        jr nz,p_done
        ld (text_start),hl
p_done:
        xor a
        ret

; Run the handler for option letter A with HL = after the option.
p_opt:
        ld e,a
        push hl
        ld hl,opt_table
p_find:
        ld a,(hl)
        or a
        jp z,err_badopt
        inc hl
        cp e
        jr z,p_found
        inc hl
        inc hl
        jr p_find
p_found:
        ld a,(hl)
        inc hl
        ld h,(hl)
        ld l,a
        ex (sp),hl                  ; HL = parse pointer, handler on the stack
        ret

; Option handlers. In: HL = parse pointer. Out: HL past any value; carry
; clear, or carry set and A = status from a library call (run pass).
opt_e:
        call get_val
        call eng_lookup             ; A = engine id
        ld c,a
        ld a,(pass)
        or a
        ret z
        ld a,c
        push hl
        call speech_select
        jr opt_sent

opt_v:
        call get_qval
        ld a,b
        or a
        jp nz,err_badopt
        ld a,c
        dec a
        cp JP_VOICE_MAX
        jp nc,err_badopt            ; 1..31 characters
        ld a,(pass)
        or a
        ret z
        push hl
        ex de,hl
        ld b,c
        call speech_voice
        jr opt_sent

opt_p:
        ld a,JP_PARAM_PITCH
        jr opt_param
opt_s:
        ld a,JP_PARAM_SPEED
        jr opt_param
opt_vol:
        ld a,JP_PARAM_VOLUME
opt_param:
        push af
        call get_val
        call get_dec
        ld e,a                      ; value
        pop af
        ld d,a                      ; param id
        ld a,(pass)
        or a
        ret z
        ld a,d
        push hl
        call speech_param
; A setting is queued, or refused with carry: wait for its reply. The parse
; pointer is on the stack.
opt_sent:
        jr c,os_done
        xor a
        call speech_wait
os_done:
        pop hl
        ret

opt_f:
        call get_qval
        ld a,b
        or a
        jp nz,err_badopt            ; name under 256 characters
        or c
        jp z,err_badopt             ; empty quoted name
        ld (file_ptr),de
        ld (file_len),bc
        ret                         ; carry clear from OR

opt_x:
        ld de,flag_x
        jr opt_flag
opt_a:
        ld de,flag_a
        jr opt_flag
opt_q:
        ld de,flag_q
        jr opt_flag
opt_w:
        ld de,flag_w
        jr opt_flag
opt_l:
        ld de,flag_l
        jr opt_flag
; -b v: one letter, either case -> var_b = 1..26.
opt_b:
        call get_val
        ld a,b
        or a
        jp nz,err_badopt
        dec c
        jp nz,err_badopt
        ld a,(de)
        or 0x20
        sub 'a'
        cp 26
        jp nc,err_badopt
        inc a
        ld (var_b),a
        or a
        ret

; -k [n]: a token starting with a digit is the idle limit, 1..255.
opt_k:
        ld a,KEEP_IDLE
        ld (keep_idle),a
        call skip_sp
        jr z,ok_done
        sub '0'
        cp 10
        jr nc,ok_done
        call get_tok
        call get_dec
        or a
        jp z,err_badopt
        ld (keep_idle),a
ok_done:
        or a
        ret

opt_ss:
        ld a,2
        jr opt_dflt
opt_rr:
        ld a,1
; -S or -R: dflt_op = 2 or 1; the other one already given is Bad option.
opt_dflt:
        ld e,a
        ld a,(dflt_op)
        or a
        jr z,od_set
        cp e
        jp nz,err_badopt
od_set:
        ld a,e
        ld (dflt_op),a
        or a
        ret
opt_i:
        ld de,flag_i
opt_flag:
        ld a,1
        ld (de),a
        or a
        ret

; Next token as an option value, else Bad option.
get_val:
        call get_tok
        jp c,err_badopt
        ret

; As get_val, but a token opening with '"' runs to the closing quote and is
; returned without the quotes; no closing quote is Bad option.
; Out: DE = start, BC = length, HL = after the token.
get_qval:
        call skip_sp
        jr z,get_val
        cp '"'
        jr nz,get_val
        inc hl
        ld d,h
        ld e,l
gq_loop:
        call at_end
        jp z,err_badopt
        ld a,(hl)
        cp '"'
        jr z,gq_close
        inc hl
        jr gq_loop
gq_close:
        or a
        sbc hl,de
        ld b,h
        ld c,l                      ; length, quotes excluded
        add hl,de
        inc hl                      ; past the closing quote
        or a
        ret

; Skip spaces. Out: Z at the end of the arguments, else A = (HL).
skip_sp:
        call at_end
        ret z
        ld a,(hl)
        cp ' '
        ret nz
        inc hl
        jr skip_sp

; Z when HL = arg_end. Preserves A and the registers.
at_end:
        push de
        ld de,(arg_end)
        or a
        sbc hl,de
        add hl,de
        pop de
        ret

; Next space-separated token. Out: carry set if none; else DE = start,
; BC = length, HL = after it, carry clear. Uses AF.
get_tok:
        call skip_sp
        scf
        ret z
        ld d,h
        ld e,l
gt_loop:
        call at_end
        jr z,gt_end
        ld a,(hl)
        cp ' '
        jr z,gt_end
        inc hl
        jr gt_loop
gt_end:
        push hl
        or a
        sbc hl,de
        ld b,h
        ld c,l
        pop hl
        ret

; Decimal token at DE, BC long -> A = 0..255, else Bad option. Uses BC, DE.
get_dec:
        push hl
        ld hl,0
gd_loop:
        ld a,(de)
        sub '0'
        cp 10
        jp nc,err_badopt
        push bc
        ld b,h
        ld c,l
        add hl,hl
        add hl,hl
        add hl,bc
        add hl,hl                   ; HL * 10
        ld c,a
        ld b,0
        add hl,bc
        pop bc
        ld a,h
        or a
        jp nz,err_badopt
        inc de
        dec bc
        ld a,b
        or c
        jr nz,gd_loop
        ld a,l
        pop hl
        ret

; Two-letter engine code at DE, BC long, any case -> A = engine id, else Bad
; option. Uses BC, DE.
eng_lookup:
        ld a,b
        or a
        jp nz,err_badopt
        ld a,c
        cp 2
        jp nz,err_badopt
        ld a,(de)
        call lower
        ld c,a                      ; C = first letter
        inc de
        ld a,(de)
        call lower
        ld b,a                      ; B = second letter
        push hl
        ld hl,eng_table
el_next:
        ld a,(hl)                   ; name length, 0 ends the table
        or a
        jp z,err_badopt
        inc a
        add a,l
        ld l,a
        jr nc,el_id
        inc h
el_id:                              ; HL at the engine id, then the code
        ld e,(hl)
        inc hl
        ld a,(hl)
        inc hl
        cp c
        jr nz,el_skip
        ld a,(hl)
        cp b
        jr z,el_found
el_skip:
        inc hl
        jr el_next
el_found:
        ld a,e                      ; engine id
        pop hl
        ret

; Fold 'A'..'Z' in A to lower case. Uses F.
lower:
        cp 'A'
        ret c
        cp 'Z'+1
        ret nc
        or 0x20
        ret

; Hex digit in A -> 0..15, else Bad hex. Uses F.
hexdig:
        cp '0'
        jr c,hd_bad
        cp '9'+1
        jr c,hd_digit
        or 0x20
        cp 'a'
        jr c,hd_bad
        cp 'f'+1
        jr nc,hd_bad
        sub 'a'-10
        ret
hd_digit:
        sub '0'
        ret
hd_bad:
        jp err_badhex

; Convert the text at text_ptr, text_len bytes, through put_byte: hex digit
; pairs with -x, names after 0xFF with -a, else the Sinclair pound and
; copyright as UTF-8.
; Out: cv_count = bytes made, DE = after the last one in payload.
convert:
        ld hl,0
        ld (cv_count),hl
        ld de,payload
        ld hl,(text_ptr)
        ld bc,(text_len)
        ld a,(flag_x)
        or a
        jr nz,hex_text
        ld a,(flag_a)
        or a
        jr z,conv
        ld a,0xFF                   ; -a: 0xFF, then the names as typed
        call put_byte
names_loop:
        ld a,b
        or c
        ret z
        ld a,(hl)
        cp 0x80
        jp nc,err_badchar
        call put_byte
        inc hl
        dec bc
        jr names_loop
conv:
        ld a,b
        or c
        ret z
        ld a,(hl)
        cp 0x80
        jp nc,err_badchar
        cp CH_POUND
        jr z,conv_pound
        cp CH_COPYRIGHT
        jr z,conv_copy
        call put_byte
        jr conv_next
conv_pound:
        ld a,UTF8_POUND
        jr conv_utf8
conv_copy:
        ld a,UTF8_COPYRIGHT
conv_utf8:
        push af
        ld a,UTF8_LEAD
        call put_byte
        pop af
        call put_byte
conv_next:
        inc hl
        dec bc
        jr conv

hex_text:                           ; two hex digits per byte
        bit 0,c
        jp nz,err_badhex
hex_loop:
        ld a,b
        or c
        ret z
        ld a,(hl)
        inc hl
        call hexdig
        rlca
        rlca
        rlca
        rlca
        push af                     ; high nibble
        ld a,(hl)
        inc hl
        call hexdig
        ex (sp),hl                  ; H = high nibble, the text pointer kept
        or h
        pop hl
        call put_byte
        dec bc
        dec bc
        jr hex_loop

; Pump until the flag bits in A are clear (bit 0 work waiting, bit 1 own
; speech playing), the link is neither up nor opening, or BREAK.
; Out: carry clear; or carry set on BREAK, after speech_stop, with flag_i
; and var_b cleared. Uses all.
job_wait:
        push af                     ; the mask, kept on the stack
jw_loop:
        ld bc,KEY_CAPS_ROW
        in a,(c)
        rra
        jr c,jw_pump
        ld bc,KEY_SPACE_ROW
        in a,(c)
        rra
        jr c,jw_pump
        pop af
        call speech_stop            ; BREAK: nothing more is said, printed or set
        xor a
        ld (flag_i),a
        ld (var_b),a
        scf
        ret
jw_pump:
        ld bc,POLL_MS
        call speech_pump
        call speech_state           ; A = state, B = flags
        pop de
        push de                     ; D = the mask
        cp SP_UP
        jr z,jw_up
        cp SP_OPENING
        jr nz,jw_end
; The link is being reopened. An utterance still queued is sent again, so
; the failed exchange is no error; one already taken is not sent again.
        call speech_room
        ld de,(room_empty)
        or a
        sbc hl,de
        jr z,jw_end
        ld a,(in_stream)            ; a piece still queued is not sent again:
        or a                        ; the status is kept
        call z,speech_error
        jr jw_loop
jw_up:
        ld a,d
        and b
        jr nz,jw_loop
jw_end:
        pop af
        or a
        ret

; -f after the open: the file again, PIECE_LEN bytes at a time. Up to
; JP_MAX_REQ_PAYLOAD bytes go as one utterance; more as a stream of pieces
; of up to JP_PIECE_MAX, each ended by speech_more and answered before the
; next is read, the last by speech_phoneme. Within a piece each read but the
; last goes by speech_add. A lost piece (any status recorded, or the stream
; dropped at a reopen) stops the run with speech_stop and its status. A file
; shorter than at the check ends early. data_len counts down what is left.
piece_left      EQU text_len        ; bytes left in the piece: -f and text never share a run
job_file:
        call file_open
        jp c,run_esx
        ld hl,(data_len)
        ld de,JP_MAX_REQ_PAYLOAD+1
        sbc hl,de                   ; carry clear from F_OPEN
        add hl,de
        jr c,jf_piece               ; carry: the whole file is one utterance
jf_next:
        ld hl,(data_len)
        ld de,JP_PIECE_MAX+1
        or a
        sbc hl,de
        add hl,de
        jr c,jf_piece               ; carry: the rest fits one piece
        ld hl,JP_PIECE_MAX
jf_piece:
        ld (piece_left),hl
jf_loop:                            ; HL = piece_left, not 0
        ld bc,PIECE_LEN
        ld a,h
        or a
        jr nz,jf_read
        ld c,l                      ; under PIECE_LEN: B = 0, C = L
        ld b,a
jf_read:
        ld a,(handle)
        ld hl,payload
        rst 0x08
        defb F_READ                 ; BC = bytes read
        jr c,jf_esx
        ld hl,(data_len)
        or a
        sbc hl,bc
        ld (data_len),hl
        jr z,jf_last                ; the file is sent
        ld a,b
        or c
        jr z,jf_last                ; nothing read: the file is shorter now
        ld hl,(piece_left)
        sbc hl,bc                   ; carry clear from OR
        ld (piece_left),hl
        ld hl,payload
        jr z,jf_more
        call speech_add
        ld hl,(piece_left)
        jr nc,jf_loop
jf_fail:
        ld hl,run_fail
        jr jf_close
jf_more:
        call speech_more
        jr c,jf_fail
        ld a,1
        ld (in_stream),a            ; failures from here on stop the stream
        call job_wait               ; until the piece is answered
        ld hl,close
        jr c,jf_close               ; BREAK
        call speech_error
        jr nz,jf_fail
        ld a,(sp_stream)
        cp SP_S_DROPPED
        jr nz,jf_next
        ld a,JP_ST_NOLINK           ; dropped at a reopen
        jr jf_fail
jf_last:
        ld hl,payload
        call speech_phoneme
        ld hl,job_queued
        jr jf_close
jf_esx:
        ld hl,run_esx
jf_close:                           ; F_CLOSE, then to HL with A and F kept
        push hl
        push af
        call rf_close
        pop af
        ret

; Count A into cv_count, Too long past JP_MAX_REQ_PAYLOAD, and store it at
; DE and advance. A full payload is first handed to speech_add in the run
; pass, and filled again from its start. Preserves BC, HL. Uses AF, DE.
put_byte:
        push hl
        push af
        ld hl,(cv_count)
        inc hl
        ld (cv_count),hl
        push de
        ld de,JP_MAX_REQ_PAYLOAD+1
        or a
        sbc hl,de
        pop de
        jp nc,err_toolong
        ld hl,payload_end
        or a
        sbc hl,de
        call z,cv_flush
        pop af
        pop hl
        ld (de),a
        inc de
        ret

; The payload is full. Out: DE = payload. Preserves BC. Uses AF, HL.
cv_flush:
        ld a,(pass)
        or a
        jr z,cf_start
        push bc
        ld hl,payload
        ld bc,PIECE_LEN
        call speech_add
        pop bc
        jp c,run_fail
cf_start:
        ld de,payload
        ret

; -f name copied to payload with a 0 terminator, then F_OPEN.
; Out: carry clear, A = handle; or carry set, A = esxDOS error.
file_open:
        ld hl,(file_ptr)
        ld de,payload
        ld bc,(file_len)
        ldir
        xor a
        ld (de),a
        ld a,ESX_DRIVE
        ld hl,payload
        ld b,ESX_MODE_READ
        rst 0x08
        defb F_OPEN
        ld (handle),a
        ret

; -f before the link: the file is opened, its size checked and kept in
; data_len, and closed. F_CLOSE on every path after the open; its own
; failure is ignored. A failed F_OPEN or F_FSTAT exits with its esxDOS
; error code.
check_file:
        call file_open
        jp c,fail_esx
        ld hl,scratch
        rst 0x08
        defb F_FSTAT
        jr c,rf_fail
        ld hl,(scratch+FSTAT_SIZE+2)
        ld a,h
        or l
        jr nz,rf_long
        ld hl,(scratch+FSTAT_SIZE)
        ld (data_len),hl            ; up to 65535 bytes
        ld a,JP_CMD_PHONEME
        ld (data_cmd),a
rf_close:
        ld a,(handle)
        rst 0x08
        defb F_CLOSE
        ret
rf_long:
        call rf_close
        jp err_toolong
rf_fail:
        push af
        call rf_close
        pop af
        jp fail_esx

; -l: the selected engine's voices, then a blank line and its variants, if
; it has any, else the words of the session's vocabulary (TMS5220 only;
; other engines give none). Each name is followed by 0x06, the PRINT comma
; control, so the names print in columns. The library is up and idle, and
; is not ticked while the list runs. Out: carry clear; or carry set,
; A = status. Uses all.
do_list:
        xor a
        ld (list_lead),a            ; A = JP_LIST_VOICES
        call list_names
        ret c
        ld a,0x0D
        call putc                   ; ends the voices
        ld (list_lead),a            ; a blank line before the first variant
        ld a,JP_LIST_VARIANTS
        call list_names
        ret c
        ld a,(list_lead)
        or a
        jr z,dl_end                 ; variants printed
        ld a,JP_LIST_WORDS          ; none: the words, which only the TMS5220 has
        call list_names
        ret c
        ld a,(list_lead)
        or a
dl_end:
        ld a,0x0D
        call z,putc                 ; ends the variants or words, if any printed
; The link may have reached its idle limit while the names printed, at a
; scroll prompt: a LIST past the end of the voices finds out, and reopens
; it, before -q, -i and the close.
        xor a
        ld (list_kd),a
        dec a
        ld l,a
        ld h,a
        ld (list_idx),hl            ; 0xFFFF: no names in the reply
        jp list_fetch

; Print every name of LIST kind A, a page at a time, from index 0. A page
; with no name, or a more byte of 0, ends the kind. A byte outside 0x20 to
; 0x7E prints as '?'. Out: carry clear; or carry set, A = status. Uses all.
list_names:
        ld (list_kd),a
        ld hl,0
        ld (list_idx),hl
ln_page:
        call list_fetch
        ret c
        ld a,(scratch+4)            ; LEN
        or a
        ret z                       ; no more byte: carry clear
        ld b,a
        dec b                       ; name bytes
        ld hl,payload+1
        ld de,0                     ; D: inside a name; E: names ended
ln_byte:
        ld a,b
        or a
        jr z,ln_end_page
        dec b
        ld a,(hl)
        inc hl
        or a
        jr z,ln_name_end
        inc d
        dec d
        jr nz,ln_char
        inc d                       ; a name's first character
        call ln_lead
ln_char:
        cp 0x20
        jr c,ln_odd
        cp 0x7F
        jr c,ln_put
ln_odd:
        ld a,'?'
ln_put:
        call putc
        jr ln_byte
ln_name_end:
        ld d,0
        inc e
        ld a,0x06
        call putc
        jr ln_byte
ln_end_page:
        ld a,e
        or a
        ret z                       ; no name: carry clear
        ld hl,(list_idx)
        ld d,0
        add hl,de
        ld (list_idx),hl
        ld a,(payload)              ; more
        or a
        ret z
        jr ln_page

; Print list_lead if it is not 0, then clear it. Preserves AF, BC, DE, HL.
ln_lead:
        push af
        ld a,(list_lead)
        or a
        call nz,putc
        xor a
        ld (list_lead),a
        pop af
        ret

; One LIST exchange for list_kd and list_idx. If it fails, the link is
; opened again, the settings are sent again, and it is tried once more.
; Out: carry clear, the reply payload at payload and its LEN at scratch+4;
; or carry set, A = status. Uses all.
list_fetch:
        call list_xchg
        jr nc,lf_status
        ld a,JP_LINK_IDLE_DEFAULT
        call speech_start
        xor a
        call speech_wait
        ret c
        call parse                  ; pass 1: SELECT / VOICE / PARAM again
        ret c
        call list_xchg
        jr nc,lf_status
        ld a,JP_ST_TIMEOUT
        ret                         ; carry still set
lf_status:
        or a
        ret z
        scf
        ret

; Send LIST and read its reply, with the Pi UART selected and port 0x153B
; bit 6 put back after. Out: carry clear, A = reply status; or carry set
; when the Tx buffer is not empty, a byte does not come, or the reply is
; damaged or for another request. Uses all.
list_xchg:
        ld bc,0x153B
        in a,(c)
        and 0x40
        ld (list_sel),a
        ld a,0x40
        out (c),a
        call lx_body
        ld bc,0x153B
        push af
        ld a,(list_sel)
        out (c),a
        pop af
        ret

lx_body:
        call sp_rx_drop             ; bytes that belong to no reply
        call sp_tx_empty
        scf
        ret z
        ld hl,payload               ; the request, escaped, built at payload
        ld (hl),JP_SYNC_REQ
        inc hl
        ld (sp_txp),hl
        xor a
        ld (sp_xor),a
        ld a,JP_CMD_LIST
        call sp_put
        ld hl,sp_seq
        inc (hl)
        ld a,(hl)
        ld (list_seq),a
        call sp_put
        ld a,3
        call sp_put                 ; LEN low
        xor a
        call sp_put                 ; LEN high
        ld a,(list_kd)
        call sp_put
        ld a,(list_idx)
        call sp_put
        ld a,(list_idx+1)
        call sp_put
        ld a,(sp_xor)
        call sp_put                 ; XOR: the byte written is the sum before
        ld hl,(sp_txp)
        ld de,payload
        or a
        sbc hl,de
        ld e,l                      ; 17 bytes at most
        ld hl,payload
        call sp_out_n
        ld hl,scratch               ; SYNC, CMD, SEQ, STATUS, LEN
        ld b,5
lx_hdr:
        call lx_byte
        ret c
        ld (hl),a
        inc hl
        djnz lx_hdr
        ld a,(scratch+4)
        ld b,a
        ld hl,payload
        or a
        jr z,lx_end
lx_pay:
        call lx_byte
        ret c
        ld (hl),a
        inc hl
        djnz lx_pay
lx_end:
        call lx_byte                ; XOR
        ret c
        ld c,a
        ld hl,scratch
        ld a,(hl)
        cp JP_SYNC_REP
        jr nz,lx_bad
        inc hl
        ld a,(hl)
        cp JP_CMD_LIST
        jr nz,lx_bad
        inc hl
        ld a,(list_seq)
        cp (hl)
        jr nz,lx_bad
        ld hl,scratch+1
        ld b,4
        xor a
lx_x_hdr:
        xor (hl)
        inc hl
        djnz lx_x_hdr
        ld e,a
        ld a,(scratch+4)
        or a
        ld b,a
        ld a,e
        jr z,lx_x_end
        ld hl,payload
lx_x_pay:
        xor (hl)
        inc hl
        djnz lx_x_pay
lx_x_end:
        cp c
        jr nz,lx_bad
        ld a,(scratch+3)            ; status
        cp JP_ST_BADFRAME
        jr z,lx_bad                 ; the request was damaged: reopen
        or a                        ; carry clear
        ret
lx_bad:
        scf
        ret

; Wait for a received byte, at least 500 ms at any CPU speed, longer when
; interrupts are taken: the poll loop is 49 T an iteration (IN 12, RRA 4,
; JR 7, DEC HL 6, LD 4, OR 4, JR 12), LX_POLLS of them are 500 ms at
; 3.5 MHz, and the pass count doubles with each speed step in sp_speed,
; which speech_wait sets. Out: A = byte, carry clear; or carry set.
; Preserves BC, HL. Uses AF, DE.
LX_POLLS        EQU 35714
lx_byte:
        push bc
        push hl
        ld a,(sp_speed)
        ld e,1
        or a
        jr z,lb_go
lb_scale:
        sla e
        dec a
        jr nz,lb_scale
lb_go:
        ld bc,0x133B
lb_pass:
        ld hl,LX_POLLS
lb_poll:
        in a,(c)
        rra
        jr c,lb_got
        dec hl
        ld a,h
        or l
        jr nz,lb_poll
        dec e
        jr nz,lb_pass
        pop hl
        pop bc
        scf
        ret
lb_got:
        inc b                       ; 0x143B
        in a,(c)
        pop hl
        pop bc
        or a                        ; carry clear
        ret

; -i report from the HELLO payload at scratch and STATUS payload at scratch+6.
print_info:
        ld hl,msg_daemon
        call puts7
        ld a,(scratch+1)            ; daemon major
        call putdec
        ld a,'.'
        call putc
        ld a,(scratch+2)            ; daemon minor
        call putdec
        ld hl,msg_engines
        call puts7
        ld hl,eng_table
pi_engine:
        ld a,(hl)                   ; name length, 0 ends the table
        or a
        jr z,pi_queue
        ld c,a
        ld b,0
        push hl
        add hl,bc
        inc hl
        ld b,(hl)                   ; engine id
        ld a,(scratch+3)            ; engines-present bitmap
        inc b
pi_bit:
        rrca
        djnz pi_bit                 ; carry = bit id
        pop hl
        jr nc,pi_skip
        ld a,' '
        call putc
        push hl
        ld b,c
pi_name:
        inc hl
        ld a,(hl)
        call putc
        djnz pi_name
        pop hl
pi_skip:                            ; HL += name length + 4
        ld b,0
        add hl,bc
        inc hl
        inc hl
        inc hl
        inc hl
        jr pi_engine
pi_queue:
        ld hl,msg_roms
        call puts7
        ld a,(scratch+5)            ; ROM features bitmap
        ld e,a
        ld d,0                      ; nonzero once a name is printed
        ld hl,rom_table
pi_rom:
        ld a,(hl)                   ; bit mask, 0 ends the table
        inc hl
        or a
        jr z,pi_rom_end
        and e
        jr z,pi_rom_skip
        ld d,a
        call puts7
        jr pi_rom
pi_rom_skip:
        ld a,(hl)
        inc hl
        or a
        jp p,pi_rom_skip            ; to the last character
        jr pi_rom
pi_rom_end:
        ld a,d
        or a
        jr nz,pi_rom_done
        ld hl,msg_none
        call puts7
pi_rom_done:
        ld hl,msg_queue
        call puts7
        ld a,(scratch+7)            ; STATUS queue used
        call putdec
        ld a,'/'
        call putc
        ld a,JP_QUEUE_SLOTS
        call putdec
        ld a,0x0D
        jp putc

; Print the bit-7 terminated string at HL. Uses AF, HL.
puts7:
        ld a,(hl)
        inc hl
        or a
        jp m,p7_last
        call putc
        jr puts7
p7_last:
        and 0x7F
        jp putc

; Print A (0..255) in decimal without leading zeros. Uses AF, BC, DE.
putdec:
        ld d,0                      ; set once a digit is printed
        ld b,100
        call pd_digit
        ld b,10
        call pd_digit
        ld d,1                      ; the units digit always prints
        ld b,1
pd_digit:                           ; A = value, B = place. Out: A = remainder.
        ld c,'0'
pd_sub:
        sub b
        jr c,pd_got
        inc c
        jr pd_sub
pd_got:
        add a,b
        ld e,a
        ld a,c
        cp '0'
        jr nz,pd_put
        bit 0,d
        jr z,pd_skip
pd_put:
        ld d,1
        call putc
pd_skip:
        ld a,e
        ret

; Print A with RST 0x10 (NextZXOS API, "Calling external ROM routines").
; Preserves AF, BC, DE, HL.
putc:
        push af
        push bc
        push de
        push hl
        rst 0x10
        pop hl
        pop de
        pop bc
        pop af
        ret

; Option letter, handler
opt_table:
        defb 'e'
        defw opt_e
        defb 'v'
        defw opt_v
        defb 'p'
        defw opt_p
        defb 's'
        defw opt_s
        defb 'V'
        defw opt_vol
        defb 'x'
        defw opt_x
        defb 'a'
        defw opt_a
        defb 'f'
        defw opt_f
        defb 'q'
        defw opt_q
        defb 'w'
        defw opt_w
        defb 'i'
        defw opt_i
        defb 'l'
        defw opt_l
        defb 'k'
        defw opt_k
        defb 'b'
        defw opt_b
        defb 'S'
        defw opt_ss
        defb 'R'
        defw opt_rr
        defb 'h'
        defw show_help
        defb 0

; Name length, name for -i, engine id, lower-case two-letter code for -e
eng_table:
        defb 6
        defm "espeak"
        defb JP_ENG_ESPEAK
        defm "es"
        defb 4
        defm "pico"
        defb JP_ENG_PICO
        defm "pi"
        defb 6
        defm "sp0256"
        defb JP_ENG_SP0256
        defm "sp"
        defb 7
        defm "tms5220"
        defb JP_ENG_TMS5220
        defm "tm"
        defb 0

; Status, message
st_table:
        defb JP_ST_NODAEMON
        defw msg_nodaemon
        defb JP_ST_NOENGINE
        defw msg_noengine
        defb JP_ST_NOROM
        defw msg_norom
        defb JP_ST_FULL
        defw msg_full
        defb JP_ST_AUDIOBUSY
        defw msg_audiobusy
        defb JP_ST_AUDIOERR
        defw msg_audioerr
        defb JP_ST_AUDIOLATE
        defw msg_audiolate
        defb JP_ST_INVALID
        defw msg_invalid
        defb JP_ST_SPEED
        defw msg_speed
        defb 0

; Messages: DC sets bit 7 on the last character.
msg_badopt:     dc "Bad option"
msg_toolong:    dc "Too long"
msg_badhex:     dc "Bad hex"
msg_badchar:    dc "Invalid character"
msg_nothing:    dc "Nothing to say"
msg_nopi:       dc "Pi not found"
msg_nodaemon:   dc "Speech daemon not running"
msg_speed:      dc "Speed differs: switch off/on"
msg_noengine:   dc "Engine not installed"
msg_norom:      dc "ROM not installed"
msg_full:       dc "Queue full"
msg_audiobusy:  dc "Audio device busy"
msg_audioerr:   dc "Audio device error"
msg_audiolate:  dc "Audio device slow"
msg_invalid:    dc "Not accepted by engine"
msg_linklost:   dc "Link lost"
msg_daemon:     dc "Joshua daemon "
msg_engines:
        defb 0x0D
        defm "Engines:"
        defb 0x0D|0x80
msg_roms:
        defb 0x0D
        dc "ROMs:"
msg_none:       dc " none"
; Feature bit mask, name. Bit 2 is reserved.
rom_table:
        defb 0x01
        dc " cts256a"
        defb 0x02
        dc " al2"
        defb 0x08
        dc " 012"
        defb 0x10
        dc " currah"
        defb 0
msg_queue:
        defb 0x0D
        dc "Queue "
msg_help:
        defm ".speak options: see the user guide"
        defb 0x0D|0x80

; Variables cleared on entry
vars:
pass:           defb 0              ; 0 check, 1 run
text_start:     defw 0              ; 0 = no text
file_len:       defw 0              ; 0 = no -f
data_len:       defw 0
room_empty:     defw 0              ; speech_room with nothing queued
flag_x:         defb 0
flag_a:         defb 0
flag_q:         defb 0
flag_w:         defb 0
flag_i:         defb 0
flag_l:         defb 0
dflt_op:        defb 0              ; 0, 1 -R, 2 -S
keep_idle:      defb 0              ; -k: idle limit, 0 = no -k
var_b:          defb 0              ; -b: variable + 1, 0 = no -b
in_stream:      defb 0              ; -f: 1 from the first piece sent to the last answered
vars_end:
err_sp:         defw 0              ; SP on entry
arg_start:      defw 0
arg_end:        defw 0              ; the terminator
file_ptr:       defw 0
data_cmd:       defb 0
handle:         defb 0
text_ptr:       defw 0              ; text after trimming and unquoting
text_len:       defw 0
cv_count:       defw 0              ; bytes made by the conversion so far
list_kd:        defb 0             ; -l: JP_LIST_ kind being listed
list_idx:       defw 0              ; index of the next name wanted
list_lead:      defb 0              ; printed before the kind's first name, 0 none
list_seq:       defb 0              ; SEQ of the LIST request sent
list_sel:       defb 0              ; port 0x153B bit 6 on entry to an exchange

        INCLUDE "../../protocol/joshua_proto.inc"
        INCLUDE "../../build/speech_dot.asm"     ; speech.asm less the blocks of omit group dot, by build-next.ps1

        ASSERT sp_presc_end-sp_presc_table == 8*2
        ASSERT sp_rep_lens_end-sp_rep_lens == JP_CMD_PIECE+1

; Buffers past the end of the file, inside the 8K page
dot_end:
payload         EQU dot_end
payload_end     EQU payload+PIECE_LEN
scratch         EQU payload_end

        ASSERT scratch+SCRATCH_LEN <= 0x4000
