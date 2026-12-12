; SPDX-License-Identifier: MIT
; Copyright (c) 2026 Dan Gibson
; The speech library without omit groups list, mark, stream and pump, at
; 0x8000: build\speech_min.asm from next/lib/speech_subset.py.

        ORG 0x8000

SP_QUEUE_SIZE           EQU 1100

        INCLUDE "../../protocol/joshua_proto.inc"
        INCLUDE "../../build/speech_min.asm"

        ASSERT sp_presc_end-sp_presc_table == 8*2
        ASSERT sp_rep_lens_end-sp_rep_lens == JP_CMD_PIECE+1
