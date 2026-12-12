# SPDX-License-Identifier: GPL-3.0-or-later
"""TMS7000 core (pi/src/tms7000.c) on short hand-assembled programs.

Every expected value is worked out by hand from the MAME handlers
(mamedev/mame 8297953c92403285f5d779c898c1de3e15697c7c, src/devices/cpu/tms7000)
and cites the file and line. Flags: C 0x80, N 0x40, Z 0x20, I 0x10
(tms7000.h:172-175). SET_C/SET_NZ/SET_CNZ are tms7000op.cpp:11-13.

The runner resets the CPU first: 17 cycles (trap 0 at tms7000.cpp:324-327,
14 cycles at tms7000op.cpp:580, plus 3), SP 0xFF then two pushes leave SP
0x01 (tms7000.h:167), so stack pushes land at 0x02 upwards. Port writes at
reset (tms7000.cpp:304-314) go out masked by the direction registers
(tms7000.cpp:605): A, C, D 0x00 and B 0xFF (tms7000.cpp:218, 307-309).
Port A reads 0xA5 in the runner, other ports 0xFF (tms7000.cpp:122).
IDLE (tms7000op.cpp:668) is 6 cycles and ends a run with nothing pending.
"""
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PROG = ROOT / "build" / "pi-host" / "tms7000_run"

ORG = 0xF000
RESET = 17
IDLE = 6
RESET_PORTS = [[0, 0x00], [1, 0xFF], [2, 0x00], [3, 0x00]]


def image(org, chunks):
    """Bytes from org to the end of the last chunk; chunks is {addr: [bytes]}."""
    end = max(a + len(b) for a, b in chunks.items())
    mem = bytearray(end - org)
    for a, b in chunks.items():
        mem[a - org:a - org + len(b)] = bytes(b)
    return bytes(mem)


def run(code, org=ORG, extra=None, steps=200, irqs=()):
    chunks = {org: code}
    chunks.update(extra or {})
    args = [str(PROG), "%04x" % org, image(org, chunks).hex(), str(steps)]
    for line, at in irqs:
        args += ["irq", str(line), "at", str(at)]
    r = subprocess.run(args, capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def check(out, exp):
    ram = bytes.fromhex(out["ram"])
    assert len(ram) == 128
    assert out["a"] == ram[0] and out["b"] == ram[1]
    for k, v in exp.items():
        if k == "r":
            for addr, val in v.items():
                assert ram[addr] == val, "R%d" % addr
        else:
            assert out[k] == v, k


def case(name, code, exp, **kw):
    return pytest.param(code, kw, exp, id=name)


# ---------------------------------------------------------------- moves
MOVES = [
    case("mov_forms", [
        0x22, 0x5A,        # MOV %>5A,A     am_i2a 7 (tms7000op.cpp:113), op_mov (270)
        0xC0,              # MOV A,B        am_a2b 6 (47)
        0xD0, 0x10,        # MOV A,R16      am_a2r 8 (60)
        0xD1, 0x11,        # MOV B,R17      am_b2r 7 (79)
        0x72, 0x81, 0x12,  # MOV %>81,R18   am_i2r 9 (125)
        0x42, 0x12, 0x13,  # MOV R18,R19    am_r2r 10 (105)
        0x12, 0x13,        # MOV R19,A      am_r2a 8 (93): A=81
        0x52, 0x00,        # MOV %0,B       am_i2b 7 (119)
        0x32, 0x10,        # MOV R16,B      am_r2b 8 (99): B=5A
        0x62,              # MOV B,A        am_b2a 5 (67): A=5A, CNZ(5A)=0 (273)
        0x01,              # IDLE at F014
    ], {"a": 0x5A, "b": 0x5A, "sr": 0x00, "pc": 0xF014,
        "r": {0x10: 0x5A, 0x11: 0x5A, 0x12: 0x81, 0x13: 0x81},
        "cycles": RESET + 7 + 6 + 8 + 7 + 9 + 10 + 8 + 7 + 8 + 5 + IDLE}),
    case("movd", [
        0x52, 0x05,              # MOV %5,B
        0x88, 0x12, 0x34, 0x21,  # MOVD %>1234,R33  movd_dir 15 (510); write_r16 hi to R32 (tms7000.h:151)
        0x98, 0x21, 0x31,        # MOVD R33,R49     movd_ind 14 (526); read_r16 R32:R33 (tms7000.h:150)
        0xA8, 0x12, 0xFF, 0x41,  # MOVD %>12FF(B),R65  movd_inx 17 (518): 12FF+5=1304; CNZ(13)=0
        0x01,                    # IDLE at F00D
    ], {"b": 0x05, "sr": 0x00, "pc": 0xF00D,
        "r": {0x20: 0x12, 0x21: 0x34, 0x30: 0x12, 0x31: 0x34, 0x40: 0x13, 0x41: 0x04},
        "cycles": RESET + 7 + 15 + 14 + 17 + IDLE}),
    case("lda", [
        0x8A, 0xF0, 0x41,        # LDA @>F041       lda_dir 11 (460): A=80
        0xD0, 0x10,              # MOV A,R16
        0x52, 0x02,              # MOV %2,B
        0xAA, 0xF0, 0x40,        # LDA @>F040(B)    lda_inx 13 (468): F042 -> 7F
        0xD0, 0x11,              # MOV A,R17
        0x88, 0xF0, 0x43, 0x21,  # MOVD %>F043,R33
        0x9A, 0x21,              # LDA *R33         lda_ind 10 (476): F043 -> 11
        0xD0, 0x12,              # MOV A,R18
        0x8A, 0xF0, 0x40,        # LDA @>F040       A=00, CNZ(0)=Z (465)
        0x01,                    # IDLE at F017
    ], {"a": 0x00, "b": 0x02, "sr": 0x20, "pc": 0xF017, "writes": [],
        "r": {0x10: 0x80, 0x11: 0x7F, 0x12: 0x11},
        "cycles": RESET + 11 + 8 + 7 + 13 + 8 + 15 + 10 + 8 + 11 + IDLE},
        extra={0xF040: [0x00, 0x80, 0x7F, 0x11]}),
    case("sta", [
        0x22, 0xC3,              # MOV %>C3,A
        0x8B, 0x20, 0x00,        # STA @>2000       sta_dir 11 (485)
        0x52, 0x02,              # MOV %2,B
        0xAB, 0x20, 0x00,        # STA @>2000(B)    sta_inx 13 (493): 2002
        0x88, 0x20, 0x05, 0x23,  # MOVD %>2005,R35
        0x9B, 0x23,              # STA *R35         sta_ind 10 (501); CNZ(C3)=N (506)
        0x01,                    # IDLE at F010
    ], {"a": 0xC3, "b": 0x02, "sr": 0x40, "pc": 0xF010,
        "writes": [[0x2000, 0xC3], [0x2002, 0xC3], [0x2005, 0xC3]],
        "cycles": RESET + 7 + 11 + 7 + 13 + 15 + 10 + IDLE}),
    case("stack", [
        0x52, 0x40,        # MOV %>40,B
        0x0D,              # LDSP           ldsp 5 (688): SP=40
        0x22, 0x9C,        # MOV %>9C,A
        0xB8,              # PUSH A         push_a 6 (632): [41]=9C
        0x52, 0x07,        # MOV %7,B
        0xC8,              # PUSH B         push_b 6 (640): [42]=07
        0x72, 0xE1, 0x10,  # MOV %>E1,R16   sr=N
        0xD8, 0x10,        # PUSH R16       push_r 8 (648): [43]=E1
        0x0E,              # PUSH ST        push_st 6 (656): [44]=40
        0x07,              # SETC           sr=A0
        0x08,              # POP ST         pop_st 6 (624): sr=40&F0=40
        0xD9, 0x11,        # POP R17        pop_r 8 (616): R17=E1
        0xC9,              # POP B          pop_b 6 (608): B=07
        0xB9,              # POP A          pop_a 6 (600): A=9C, CNZ=N
        0x09,              # STSP           stsp 6 (694): B=40, flags kept
        0x01,              # IDLE at F016
    ], {"sp": 0x40, "a": 0x9C, "b": 0x40, "sr": 0x40, "pc": 0xF016,
        "r": {0x11: 0xE1, 0x41: 0x9C, 0x42: 0x07, 0x43: 0xE1, 0x44: 0x40},
        "cycles": RESET + 7 + 5 + 7 + 6 + 7 + 6 + 9 + 8 + 6 + 5 + 6 + 8 + 6 + 6 + 6 + IDLE}),
    case("xchb", [
        0x22, 0x80,        # MOV %>80,A
        0x52, 0x01,        # MOV %1,B
        0xB6,              # XCHB A         am_a 5 + 1 (222): A=01, B=80
        0x72, 0xB3, 0x10,  # MOV %>B3,R16
        0xD6, 0x10,        # XCHB R16       am_r 7 + 1: R16=80, B=B3, CNZ(80)=N
        0x01,              # IDLE at F00A
    ], {"a": 0x01, "b": 0xB3, "sr": 0x40, "pc": 0xF00A, "r": {0x10: 0x80},
        "cycles": RESET + 7 + 7 + 6 + 9 + 8 + IDLE}),
    case("tsta", [
        0x22, 0x01,  # MOV %1,A
        0x07,        # SETC           sr=A0 (700)
        0xB0,        # TSTA           am_a2a 6 (41), op_mov: CNZ(01)=0, carry cleared
        0x01,
    ], {"a": 0x01, "sr": 0x00, "cycles": RESET + 7 + 5 + 6 + IDLE}),
    case("tstb", [
        0x52, 0xB3,  # MOV %>B3,B
        0x07,        # SETC
        0xC1,        # TSTB           am_b2b 6 (73): CNZ(B3)=N
        0x01,
    ], {"b": 0xB3, "sr": 0x40, "cycles": RESET + 7 + 5 + 6 + IDLE}),
    case("clr", [
        0x22, 0x55,        # MOV %>55,A
        0x52, 0x66,        # MOV %>66,B
        0x72, 0x77, 0x10,  # MOV %>77,R16
        0xB5,              # CLR A          am_a 5, op_clr (157)
        0xC5,              # CLR B          am_b 5
        0xD5, 0x10,        # CLR R16        am_r 7; CNZ(0)=Z
        0x01,
    ], {"a": 0x00, "b": 0x00, "sr": 0x20, "r": {0x10: 0x00},
        "cycles": RESET + 7 + 7 + 9 + 5 + 5 + 7 + IDLE}),
]


@pytest.mark.parametrize("code,kw,exp", MOVES)
def test_moves(code, kw, exp):
    check(run(code, **kw), exp)


# ---------------------------------------------------------------- arithmetic
ARITH = [
    # op_add (239): t=80+80=100 -> C (bit 8), Z
    case("add_carry_zero", [0x22, 0x80, 0x28, 0x80, 0x01],
         {"a": 0x00, "sr": 0xA0, "cycles": RESET + 7 + 7 + IDLE}),
    # op_add: t=80 -> N
    case("add_negative", [0x22, 0x40, 0x28, 0x40, 0x01], {"a": 0x80, "sr": 0x40}),
    # MOV clears C; SETC; op_adc (232): 10+1+1=12
    case("adc_carry_in", [0x22, 0x10, 0x07, 0x29, 0x01, 0x01],
         {"a": 0x12, "sr": 0x00, "cycles": RESET + 7 + 5 + 7 + IDLE}),
    # op_sub (292): t=0, SET_NZ Z, SET_C(~0) sets C (no borrow)
    case("sub_zero_no_borrow", [0x22, 0x05, 0x2A, 0x05, 0x01], {"a": 0x00, "sr": 0xA0}),
    # op_sub: t=3-5=FFFE: N from bit 7, SET_C(~FFFE) clear (borrow)
    case("sub_borrow", [0x22, 0x03, 0x2A, 0x05, 0x01], {"a": 0xFE, "sr": 0x40}),
    # MOV clears C; op_sbb (284): 10-5-!0=0A, C set
    case("sbb_borrow_in", [0x22, 0x10, 0x2B, 0x05, 0x01], {"a": 0x0A, "sr": 0x80}),
    # op_cmp (253): t=0 -> Z, C; A kept (WB_NO)
    case("cmp_equal", [0x22, 0x30, 0x2D, 0x30, 0x01], {"a": 0x30, "sr": 0xA0}),
    # op_cmp: t=30-40=FFF0 -> N, no C
    case("cmp_less", [0x22, 0x30, 0x2D, 0x40, 0x01], {"a": 0x30, "sr": 0x40}),
    # cmpa_dir 12 (435): 40-30=10 -> C only
    case("cmpa_dir", [0x22, 0x40, 0x8D, 0xF0, 0x40, 0x01],
         {"a": 0x40, "sr": 0x80, "cycles": RESET + 7 + 12 + IDLE},
         extra={0xF040: [0x30]}),
    # op_inc (172): FF+1=100 -> C, Z
    case("inc_wrap", [0x22, 0xFF, 0xB3, 0x01], {"a": 0x00, "sr": 0xA0}),
    # op_dec (164): 0-1=FFFF -> N, no C
    case("dec_wrap", [0x22, 0x00, 0xB2, 0x01], {"a": 0xFF, "sr": 0x40}),
    # op_dec: 1-1=0 -> Z, C
    case("dec_to_zero", [0x22, 0x01, 0xB2, 0x01], {"a": 0x00, "sr": 0xA0}),
    # MOVD %>0100,R17; decd_r 11 (424): 0100-1=00FF, SET_NZ(00) Z, SET_C(~0) C
    case("decd_r_byte_borrow", [0x88, 0x01, 0x00, 0x11, 0xDB, 0x11, 0x01],
         {"r": {0x10: 0x00, 0x11: 0xFF}, "sr": 0xA0,
          "cycles": RESET + 15 + 11 + IDLE}),
    # decd_b 9 (415): pair A:B 0200-1=01FF; SET_NZ(01) 0, SET_C(~1) C
    case("decd_b", [0x22, 0x02, 0x52, 0x00, 0xCB, 0x01],
         {"a": 0x01, "b": 0xFF, "sr": 0x80, "cycles": RESET + 7 + 7 + 9 + IDLE}),
    # decd_a 9 (406): pair R255:A, R255 unmapped reads 0 (tms7000.h:50,
    # tms7000.cpp:66); 0000-1 -> A=FF; t>>8=FFFFFF: N, no Z, SET_C(~) clear
    case("decd_a", [0x22, 0x00, 0xBB, 0x01], {"a": 0xFF, "sr": 0x40}),
    # op_dac (310): 75+48: low 13>=10 d=1, high 11>9 d|=4 -> +66: 123 -> 23,
    # CNZ(23)=0 then d>2 sets C (329)
    case("dac_decimal_carry", [0x22, 0x75, 0x2E, 0x48, 0x01],
         {"a": 0x23, "sr": 0x80, "cycles": RESET + 7 + 7 + 2 + IDLE}),
    # SETC (c=!C=0); op_dsb (335): 23-48: 3<8 d=1, 2<4 d|=4 -> -66: 75,
    # CNZ(75)=0, d>2 so C stays clear (borrow)
    case("dsb_decimal_borrow", [0x22, 0x23, 0x07, 0x2F, 0x48, 0x01],
         {"a": 0x75, "sr": 0x00, "cycles": RESET + 7 + 5 + 7 + 2 + IDLE}),
    # op_mpy (261): FF*FF=FE01 to A:B (write_mem16 at 0), CNZ(FE)=N, 7+39 cycles
    case("mpy", [0x22, 0xFF, 0x2C, 0xFF, 0x01],
         {"a": 0xFE, "b": 0x01, "sr": 0x40, "cycles": RESET + 7 + 7 + 39 + IDLE}),
]


@pytest.mark.parametrize("code,kw,exp", ARITH)
def test_arithmetic(code, kw, exp):
    check(run(code, **kw), exp)


# ---------------------------------------------------------------- logic, shifts
LOGIC = [
    case("and", [0x22, 0xF0, 0x23, 0x3C, 0x01], {"a": 0x30, "sr": 0x00}),       # op_and (246)
    case("and_zero", [0x22, 0xF0, 0x23, 0x0F, 0x01], {"a": 0x00, "sr": 0x20}),
    case("or", [0x22, 0x80, 0x24, 0x01, 0x01], {"a": 0x81, "sr": 0x40}),        # op_or (277)
    case("xor", [0x22, 0xFF, 0x25, 0x0F, 0x01], {"a": 0xF0, "sr": 0x40}),       # op_xor (300)
    case("xor_zero", [0x22, 0x5A, 0x25, 0x5A, 0x01], {"a": 0x00, "sr": 0x20}),
    case("inv", [0x22, 0x5A, 0xB4, 0x01], {"a": 0xA5, "sr": 0x40}),             # op_inv (179)
    # op_rl (186): 81<<1|1=103 -> C from bit 8, N from bit 7 (0)
    case("rl", [0x22, 0x81, 0xBE, 0x01], {"a": 0x03, "sr": 0x80}),
    # SETC; op_rlc (193): 40<<1|1=81 -> N
    case("rlc", [0x22, 0x40, 0x07, 0xBF, 0x01], {"a": 0x81, "sr": 0x40}),
    # op_rr (200): 01 -> 0|100|80=180 -> C, N
    case("rr", [0x22, 0x01, 0xBC, 0x01], {"a": 0x80, "sr": 0xC0}),
    # MOV clears C; op_rrc (207): 01 -> 100 -> C, Z
    case("rrc", [0x22, 0x01, 0xBD, 0x01], {"a": 0x00, "sr": 0xA0}),
    # SETC; op_rrc: 02 -> 1|200|80=281 -> N, no C
    case("rrc_carry_in", [0x22, 0x02, 0x07, 0xBD, 0x01], {"a": 0x81, "sr": 0x40}),
    # op_swap (214): 1E -> 01|1E0=1E1 -> C, N; am_a 5 + 3
    case("swap", [0x22, 0x1E, 0xB7, 0x01],
         {"a": 0xE1, "sr": 0xC0, "cycles": RESET + 7 + 5 + 3 + IDLE}),
]


@pytest.mark.parametrize("code,kw,exp", LOGIC)
def test_logic_and_shifts(code, kw, exp):
    check(run(code, **kw), exp)


# ---------------------------------------------------------------- ADD modes
# Each adds 10 and 05: 15, CNZ(15)=0. Opcode table tms7000.cpp:662-752.
ADD_MODES = [
    case("r2a", [0x72, 0x10, 0x20, 0x22, 0x05, 0x18, 0x20, 0x01],           # ADD R32,A
         {"a": 0x15, "sr": 0, "pc": 0xF007, "cycles": RESET + 9 + 7 + 8 + IDLE}),
    case("r2b", [0x72, 0x10, 0x20, 0x52, 0x05, 0x38, 0x20, 0x01],           # ADD R32,B
         {"b": 0x15, "sr": 0, "pc": 0xF007, "cycles": RESET + 9 + 7 + 8 + IDLE}),
    case("r2r", [0x72, 0x10, 0x20, 0x72, 0x05, 0x21, 0x48, 0x20, 0x21, 0x01],  # ADD R32,R33
         {"r": {0x20: 0x10, 0x21: 0x15}, "sr": 0, "pc": 0xF009,
          "cycles": RESET + 9 + 9 + 10 + IDLE}),
    case("i2a", [0x22, 0x05, 0x28, 0x10, 0x01],                             # ADD %>10,A
         {"a": 0x15, "sr": 0, "pc": 0xF004, "cycles": RESET + 7 + 7 + IDLE}),
    case("i2b", [0x52, 0x05, 0x58, 0x10, 0x01],                             # ADD %>10,B
         {"b": 0x15, "sr": 0, "pc": 0xF004, "cycles": RESET + 7 + 7 + IDLE}),
    case("i2r", [0x72, 0x05, 0x21, 0x78, 0x10, 0x21, 0x01],                 # ADD %>10,R33
         {"r": {0x21: 0x15}, "sr": 0, "pc": 0xF006, "cycles": RESET + 9 + 9 + IDLE}),
    case("b2a", [0x22, 0x05, 0x52, 0x10, 0x68, 0x01],                       # ADD B,A
         {"a": 0x15, "b": 0x10, "sr": 0, "pc": 0xF005,
          "cycles": RESET + 7 + 7 + 5 + IDLE}),
]


@pytest.mark.parametrize("code,kw,exp", ADD_MODES)
def test_addressing_modes_add(code, kw, exp):
    check(run(code, **kw), exp)


# ---------------------------------------------------------------- branches
# Flag set-ups: (bytes, cycles); MOV is am_i2a 7, ADD 7
S0 = ([0x22, 0x01], 7)              # sr 00
SN = ([0x22, 0x80], 7)              # sr 40
SZ = ([0x22, 0x00], 7)              # sr 20
SC = ([0x22, 0x80, 0x28, 0x81], 14)  # 80+81=101: sr 80

# Conditions, tms7000.cpp:854-860. jmp 3 + shortbranch 2, +2 taken
# (tms7000op.cpp:361-376). Not taken runs MOV %>11,R16 (am_i2r 9).
JCC = [
    ("jn_taken", 0xE1, SN, True), ("jn_not", 0xE1, S0, False),
    ("jz_taken", 0xE2, SZ, True), ("jz_not", 0xE2, S0, False),
    ("jc_taken", 0xE3, SC, True), ("jc_not", 0xE3, S0, False),
    ("jp_taken", 0xE4, S0, True), ("jp_not_n", 0xE4, SN, False), ("jp_not_z", 0xE4, SZ, False),
    ("jpz_taken", 0xE5, SZ, True), ("jpz_not", 0xE5, SN, False),
    ("jnz_taken", 0xE6, S0, True), ("jnz_not", 0xE6, SZ, False),
    ("jnc_taken", 0xE7, S0, True), ("jnc_not", 0xE7, SC, False),
]


def jcc_case(name, op, setup, taken):
    return case(name, setup[0] + [op, 0x03, 0x72, 0x11, 0x10, 0x01], {
        "r": {0x10: 0x00 if taken else 0x11},
        "pc": ORG + len(setup[0]) + 5,
        "cycles": RESET + setup[1] + (3 + 2 + 2 if taken else 3 + 2 + 9) + IDLE,
    })


BRANCHES = [jcc_case(*j) for j in JCC] + [
    case("jmp", [0xE0, 0x03, 0x72, 0x11, 0x10, 0x01],   # JMP +3
         {"r": {0x10: 0x00}, "pc": 0xF005, "cycles": RESET + 3 + 2 + 2 + IDLE}),
    case("br", [
        0x8C, 0xF0, 0x06,        # F000 BR @>F006      br_dir 10 (535)
        0x72, 0x11, 0x10,        # F003 skipped
        0x52, 0x03,              # F006 MOV %3,B
        0xAC, 0xF0, 0x0B,        # F008 BR @>F00B(B)   br_inx 12 (541): F00E
        0x72, 0x11, 0x10,        # F00B skipped
        0x88, 0xF0, 0x17, 0x21,  # F00E MOVD %>F017,R33
        0x9C, 0x21,              # F012 BR *R33        br_ind 9 (547)
        0x72, 0x11, 0x10,        # F014 skipped
        0x01,                    # F017 IDLE
    ], {"r": {0x10: 0x00, 0x20: 0xF0, 0x21: 0x17}, "b": 0x03, "pc": 0xF017,
        "cycles": RESET + 10 + 7 + 12 + 15 + 9 + IDLE}),
    case("call_rets", [
        0x8E, 0xF0, 0x20,        # F000 CALL @>F020      call_dir 14 (554)
        0x88, 0xF0, 0x20, 0x21,  # F003 MOVD %>F020,R33
        0x9E, 0x21,              # F007 CALL *R33        call_ind 13 (570)
        0x52, 0x10,              # F009 MOV %>10,B
        0xAE, 0xF0, 0x10,        # F00B CALL @>F010(B)   call_inx 16 (562): F020
        0x01,                    # F00E IDLE
    ], {"r": {0x10: 0x03, 0x02: 0xF0, 0x03: 0x0E}, "sp": 0x01, "sr": 0x00, "pc": 0xF00E,
        # each call: INC R16 (am_r 7) and RETS 7 (593); push16 at 02, 03
        "cycles": RESET + 14 + 14 + 15 + 13 + 14 + 7 + 16 + 14 + IDLE},
        extra={0xF020: [0xD3, 0x10, 0x0A]}),
    # TRAP 23 = E8: trap(op << 1) (tms7000.cpp:865), vector FF00|D0 (tms7000op.cpp:582)
    case("trap", [0xE8, 0x01],
         {"r": {0x10: 0x77, 0x02: 0xFF, 0x03: 0x01}, "sp": 0x01, "pc": 0xFF01,
          "cycles": RESET + 14 + 9 + 7 + IDLE},
         org=0xFF00, extra={0xFF10: [0x72, 0x77, 0x10, 0x0A], 0xFFD0: [0xFF, 0x10]}),
    # op_djnz (379): A 3 -> 2, 1 (taken, am_a 5 + 2 + 2), 0 (not taken, 5 + 2)
    case("djnz", [
        0x22, 0x03,  # F000 MOV %3,A
        0xD3, 0x10,  # F002 INC R16
        0xBA, 0xFC,  # F004 DJNZ A,F002
        0x01,        # F006 IDLE
    ], {"a": 0x00, "r": {0x10: 0x03}, "sr": 0x00, "pc": 0xF006,
        "cycles": RESET + 7 + (7 + 9) + (7 + 9) + (7 + 7) + IDLE}),
    case("jmp_back", [0xE0, 0x04, 0x72, 0x11, 0x10, 0x01, 0xE0, 0xFA],
         {"r": {0x10: 0x11}, "pc": 0xF005, "cycles": RESET + 7 + 7 + 9 + IDLE}),
    case("jnz_back", [0x22, 0x01, 0xE6, 0x04, 0x72, 0x11, 0x10, 0x01, 0xE6, 0xFA],
         {"r": {0x10: 0x11}, "pc": 0xF007, "cycles": RESET + 7 + 7 + 7 + 9 + IDLE}),
]


@pytest.mark.parametrize("code,kw,exp", BRANCHES)
def test_branches(code, kw, exp):
    check(run(code, **kw), exp)


# ---------------------------------------------------------------- bit tests
# op_btjo t=p1&p2, op_btjz t=~p1&p2, branch when t!=0 (tms7000op.cpp:386-400).
# Not taken runs MOV %>11,R16.
SKIP = [0x72, 0x11, 0x10, 0x01]
BITS = [
    case("btjo_taken", [0x22, 0x0C, 0x26, 0x04, 0x03] + SKIP,       # BTJO %4,A
         {"r": {0x10: 0x00}, "sr": 0x00, "pc": 0xF008,
          "cycles": RESET + 7 + 7 + 2 + 2 + IDLE}),
    case("btjo_not", [0x22, 0x0C, 0x26, 0x01, 0x03] + SKIP,
         {"r": {0x10: 0x11}, "pc": 0xF008, "cycles": RESET + 7 + 7 + 2 + 9 + IDLE}),
    case("btjz_taken", [0x22, 0x0C, 0x27, 0x01, 0x03] + SKIP,       # BTJZ %1,A
         {"r": {0x10: 0x00}, "sr": 0x00, "pc": 0xF008,
          "cycles": RESET + 7 + 7 + 2 + 2 + IDLE}),
    case("btjz_not", [0x22, 0x0C, 0x27, 0x08, 0x03] + SKIP,
         {"r": {0x10: 0x11}, "pc": 0xF008, "cycles": RESET + 7 + 7 + 2 + 9 + IDLE}),
    # BTJOP A,P4: am_a2p 10 (53), p1=read_p(4)=A5 (tms7000.cpp:522), A5&20 -> taken
    case("btjop_a_p4_taken", [0x22, 0x20, 0x86, 0x04, 0x03] + SKIP,
         {"r": {0x10: 0x00}, "sr": 0x00, "port_reads": [[0, 0xA5]], "ports": RESET_PORTS,
          "cycles": RESET + 7 + 10 + 2 + 2 + IDLE}),
    # BTJZP %1,P4: am_i2p 11 (133), ~A5&01=0 -> not taken
    case("btjzp_imm_p4_not", [0xA7, 0x01, 0x04, 0x03] + SKIP,
         {"r": {0x10: 0x11}, "port_reads": [[0, 0xA5]], "pc": 0xF007,
          "cycles": RESET + 11 + 2 + 9 + IDLE}),
    # BTJZP %2,P4: ~A5&02=02 -> taken
    case("btjzp_imm_p4_taken", [0xA7, 0x02, 0x04, 0x03] + SKIP,
         {"r": {0x10: 0x00}, "port_reads": [[0, 0xA5]], "pc": 0xF007,
          "cycles": RESET + 11 + 2 + 2 + IDLE}),
    # MOVP %>0E,P6 sets the port B latch; BTJOP B,P6: am_b2p 9 (86), port B
    # reads the latch (ddr FF, tms7000.cpp:522): 0E&01=0 -> not taken
    case("btjop_b_p6_latch", [0xA2, 0x0E, 0x06, 0x52, 0x01, 0x96, 0x06, 0x03] + SKIP,
         {"r": {0x10: 0x11}, "port_reads": [[1, 0xFF], [1, 0xFF]],
          "ports": RESET_PORTS + [[1, 0x0E]], "pc": 0xF00B,
          "cycles": RESET + 11 + 7 + 9 + 2 + 9 + IDLE}),
]


@pytest.mark.parametrize("code,kw,exp", BITS)
def test_bit_tests(code, kw, exp):
    check(run(code, **kw), exp)


# ---------------------------------------------------------------- peripheral file
# AM_WB reads read_p(r) before write_p (tms7000op.cpp:18-20, 53-58, 86-91,
# 133-139); port write sends data & ddr and sets the latch (tms7000.cpp:600-608).
PERIPH = [
    case("movp_a_p6", [0x22, 0x3C, 0x82, 0x06, 0x01],       # MOVP A,P6 am_a2p 10
         {"ports": RESET_PORTS + [[1, 0x3C]], "port_reads": [[1, 0xFF]], "sr": 0x00,
          "cycles": RESET + 7 + 10 + IDLE}),
    case("movp_b_p6", [0x52, 0x99, 0x92, 0x06, 0x01],       # MOVP B,P6 am_b2p 9
         {"ports": RESET_PORTS + [[1, 0x99]], "port_reads": [[1, 0xFF]], "sr": 0x40,
          "cycles": RESET + 7 + 9 + IDLE}),
    case("movp_p4_a", [0x80, 0x04, 0x01],                   # MOVP P4,A am_p2a 9 (141)
         {"a": 0xA5, "sr": 0x40, "ports": RESET_PORTS, "port_reads": [[0, 0xA5]],
          "cycles": RESET + 9 + IDLE}),
    case("movp_p6_b", [0xA2, 0x5A, 0x06, 0x91, 0x06, 0x01],  # MOVP %>5A,P6; MOVP P6,B am_p2b 8
         {"b": 0x5A, "sr": 0x00, "ports": RESET_PORTS + [[1, 0x5A]],
          "port_reads": [[1, 0xFF], [1, 0xFF]], "cycles": RESET + 11 + 8 + IDLE}),
    case("andp_orp_xorp", [
        0xA2, 0xF0, 0x06,  # MOVP %>F0,P6   am_i2p 11: F0
        0x22, 0x3C,        # MOV %>3C,A
        0x83, 0x06,        # ANDP A,P6      am_a2p 10: F0&3C=30
        0xA4, 0x0F, 0x06,  # ORP %>0F,P6    am_i2p 11: 30|0F=3F
        0x52, 0xFF,        # MOV %>FF,B
        0x95, 0x06,        # XORP B,P6      am_b2p 9: 3F^FF=C0, CNZ(C0)=N
        0x01,
    ], {"a": 0x3C, "b": 0xFF, "sr": 0x40,
        "ports": RESET_PORTS + [[1, 0xF0], [1, 0x30], [1, 0x3F], [1, 0xC0]],
        "port_reads": [[1, 0xFF]] * 4,
        "cycles": RESET + 11 + 7 + 10 + 11 + 7 + 9 + IDLE}),
]


@pytest.mark.parametrize("code,kw,exp", PERIPH)
def test_peripheral_ops(code, kw, exp):
    check(run(code, **kw), exp)


# ---------------------------------------------------------------- status
STATUS = [
    case("eint", [0x05, 0x01], {"sr": 0xF0, "cycles": RESET + 5 + IDLE}),        # eint (681)
    case("dint", [0x05, 0x06, 0x01], {"sr": 0x00, "cycles": RESET + 5 + 5 + IDLE}),  # dint (675)
    case("setc", [0x22, 0x80, 0x07, 0x01], {"sr": 0xA0}),                        # setc (700): N cleared
    case("clrc", [0x22, 0x01, 0x07, 0xB0, 0x01], {"sr": 0x00}),                  # TSTA (tms7000.cpp:802)
    case("nop", [0x07, 0x00, 0x01],                                              # nop 5 (663)
         {"sr": 0xA0, "pc": 0xF002, "cycles": RESET + 5 + 5 + IDLE}),
    case("stsp_after_ldsp", [0x52, 0x7E, 0x0D, 0xC5, 0x09, 0x01],               # CLR B then STSP
         {"sp": 0x7E, "b": 0x7E, "sr": 0x20, "cycles": RESET + 7 + 5 + 5 + 6 + IDLE}),
]


@pytest.mark.parametrize("code,kw,exp", STATUS)
def test_status(code, kw, exp):
    check(run(code, **kw), exp)


# ---------------------------------------------------------------- interrupts
# The runner raises a line before the numbered step (0-based) and lowers it
# after the step that takes it. IOCNT0: d0 INT1 enable, d1 flag, d4 INT3
# enable, d5 flag (tms7000.cpp:545-548); flag follows the line
# (tms7000.cpp:372-382). check_interrupts (384) scans INT1 first; do_interrupt
# (409) costs 19, or 17 from IDLE with PC stepped past it, pushes ST then PC,
# clears ST, vectors at FFFC - 2*line (INT1 FFFC, INT3 FFF8). reti 9 (585).
INTS = [
    case("int3_taken_and_reti", [
        0x22, 0x55,        # FF00 MOV %>55,A
        0xA2, 0x10, 0x00,  # FF02 MOVP %>10,P0   INT3 enable
        0x05,              # FF05 EINT           sr F0
        0x01,              # FF06 IDLE           step 3; INT3 raised before step 4
        0x01,              # FF07 IDLE           after RETI
    ], {"a": 0x00, "sr": 0xF0, "sp": 0x01, "pc": 0xFF07, "steps": 10,
        # pushed ST F0 at 02, PC FF07 at 03-04; handler pushed ST 00 at 05
        "r": {0x10: 0x99, 0x02: 0xF0, 0x03: 0xFF, 0x04: 0x07, 0x05: 0x00},
        "cycles": RESET + 7 + 11 + 5 + IDLE + 17 + 6 + 6 + 9 + 9 + IDLE},
        org=0xFF00, irqs=[(3, 4)], extra={
            0xFF20: [0x0E,              # PUSH ST   ST is 00 in the handler
                     0xB9,              # POP A     A=00
                     0x72, 0x99, 0x10,  # MOV %>99,R16
                     0x0B],             # RETI
            0xFFF8: [0xFF, 0x20]}),
    case("int3_masked_latched", [
        0x05,              # FF00 EINT
        0x00,              # FF01 NOP            INT3 raised before this step
        0x80, 0x00,        # FF02 MOVP P0,A      A=IOCNT0=20: flag latched, not enabled
        0xA2, 0x10, 0x00,  # FF04 MOVP %>10,P0   (20&2A)|10=30; pf_w check takes INT3
        0x01,              # FF07 IDLE
    ], {"a": 0x20, "sr": 0x10, "sp": 0x01, "pc": 0xFF07, "steps": 7,
        # MOVP P0,A: CNZ keeps I, ST 10 pushed at 02, PC FF07 at 03-04
        "r": {0x10: 0x99, 0x02: 0x10, 0x03: 0xFF, 0x04: 0x07},
        "cycles": RESET + 5 + 5 + 9 + 11 + 19 + 9 + 9 + IDLE},
        org=0xFF00, irqs=[(3, 1)], extra={
            0xFF20: [0x72, 0x99, 0x10, 0x0B],  # MOV %>99,R16; RETI
            0xFFF8: [0xFF, 0x20]}),
    case("int1_before_int3", [
        0xA2, 0x11, 0x00,  # FF00 MOVP %>11,P0   INT1 and INT3 enable
        0x00,              # FF03 NOP            both raised before this step
        0x05,              # FF04 EINT           eint check takes INT1
        0x01,              # FF05 IDLE
    ], {"sr": 0xF0, "sp": 0x01, "pc": 0xFF05, "steps": 10,
        # INT1 handler runs first (R17=1), its RETI check takes INT3 (R18=2)
        "r": {0x10: 0x02, 0x11: 0x01, 0x12: 0x02, 0x02: 0xF0, 0x03: 0xFF, 0x04: 0x05},
        "cycles": RESET + 11 + 5 + 5 + 19 + 7 + 10 + 9 + 19 + 7 + 10 + 9 + IDLE},
        org=0xFF00, irqs=[(1, 1), (3, 1)], extra={
            0xFF20: [0xD3, 0x10, 0x42, 0x10, 0x11, 0x0B],  # INC R16; MOV R16,R17; RETI
            0xFF30: [0xD3, 0x10, 0x42, 0x10, 0x12, 0x0B],  # INC R16; MOV R16,R18; RETI
            0xFFF8: [0xFF, 0x30],
            0xFFFC: [0xFF, 0x20]}),
    case("iocnt0_clear_relatches", [0x00, 0xA2, 0x20, 0x00, 0x80, 0x00, 0x01],
         {"a": 0x20}, org=0xFF00, irqs=[(3, 0)]),
]


@pytest.mark.parametrize("code,kw,exp", INTS)
def test_interrupts(code, kw, exp):
    check(run(code, **kw), exp)


# ---------------------------------------------------------------- reset
def test_reset():
    # device_reset (tms7000.cpp:294-328): ports written while reset is held,
    # ST 0, SP FF, then opcode FF (trap 0, vector FFFE) pushes the PC (0 after
    # start, tms7000.cpp:209) into R0:R1, SP 01; 14 + 3 cycles.
    out = run([0x01], org=0x1234, steps=0)
    check(out, {"pc": 0x1234, "sp": 0x01, "sr": 0x00, "a": 0x00, "b": 0x00,
                "ports": RESET_PORTS, "port_reads": [], "writes": [],
                "steps": 0, "cycles": RESET})
