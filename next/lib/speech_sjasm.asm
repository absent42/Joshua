; SPDX-License-Identifier: MIT
; Copyright (c) 2026 Dan Gibson
; sjasmplus wrapper for the speech library.

        ORG 0x8000

SP_QUEUE_SIZE           EQU 1100

        INCLUDE "../../protocol/joshua_proto.inc"
        INCLUDE "speech.asm"

        ASSERT sp_presc_end-sp_presc_table == 8*2
        ASSERT sp_rep_lens_end-sp_rep_lens == JP_CMD_PIECE+1
        ASSERT sp_ticket == sp_mark+5   ; speech_mark returns HL = sp_mark, byte 5 is the ticket
