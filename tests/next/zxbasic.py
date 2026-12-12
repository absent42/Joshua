# SPDX-License-Identifier: MIT
"""Tokenises 48K BASIC lines into program bytes (keywords 0xA5-0xFF, hidden 0x0E number form)."""
import math
import re

_TOKENS = (
    "RND INKEY$ PI FN POINT SCREEN$ ATTR AT TAB VAL$ CODE VAL LEN SIN COS TAN ASN ACS ATN LN EXP "
    "INT SQR SGN ABS PEEK IN USR STR$ CHR$ NOT BIN OR AND <= >= <> LINE THEN TO STEP DEF_FN CAT "
    "FORMAT MOVE ERASE OPEN_# CLOSE_# MERGE VERIFY BEEP CIRCLE INK PAPER FLASH BRIGHT INVERSE OVER "
    "OUT LPRINT LLIST STOP READ DATA RESTORE NEW BORDER CONTINUE DIM REM FOR GO_TO GO_SUB INPUT "
    "LOAD LIST LET PAUSE NEXT POKE PRINT PLOT RUN SAVE RANDOMIZE IF CLS DRAW CLEAR RETURN COPY"
).split()
KEYWORDS = {t.replace("_", " "): 0xA5 + i for i, t in enumerate(_TOKENS)}
assert len(KEYWORDS) == 0x100 - 0xA5

_PHRASES = sorted((k for k in KEYWORDS if k[0].isalpha()), key=len, reverse=True)
_PHRASE_RE = re.compile(
    "|".join(re.escape(k).replace(r"\ ", r"\s*") if " " in k else re.escape(k) for k in _PHRASES),
    re.IGNORECASE)
_NUM_RE = re.compile(r"(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")
_OPS = ("<=", ">=", "<>")


def number(value: float) -> bytes:
    """Five-byte floating-point form; whole numbers 0-65535 use the small-integer form."""
    if value == int(value) and 0 <= value <= 65535:
        v = int(value)
        return bytes([0, 0, v & 0xFF, v >> 8, 0])
    if value == 0:
        return bytes(5)
    m, e = math.frexp(abs(value))
    mant = round(m * 2 ** 32)
    if mant >= 2 ** 32:
        mant //= 2
        e += 1
    if not -128 <= e <= 127:
        raise ValueError("number out of range")
    if value > 0:
        mant &= 0x7FFFFFFF
    return bytes([e + 128]) + mant.to_bytes(4, "big")


def _tokenise(text: str) -> bytes:
    out = bytearray()
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        prev = text[i - 1] if i else " "
        if c == '"':
            j = i + 1
            while j < n:
                if text[j] == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        j += 2
                        continue
                    break
                j += 1
            out += text[i:j + 1].encode("latin-1")
            i = j + 1
            continue
        if text[i:i + 2] in _OPS:
            out.append(KEYWORDS[text[i:i + 2]])
            i += 2
            continue
        if c.isalpha() and not (prev.isalnum() or prev == "$"):
            m = _PHRASE_RE.match(text, i)
            word = re.match(r"[A-Za-z][A-Za-z0-9]*\$?", text[i:]).group(0)
            if m and (len(m.group(0)) == len(word) or m.group(0).endswith("$")
                      or m.group(0).upper() in ("GO TO", "GO SUB", "DEF FN")):
                key = re.sub(r"\s+", " ", m.group(0).upper())
                if key == "GOTO":
                    key = "GO TO"
                if key == "GOSUB":
                    key = "GO SUB"
                out.append(KEYWORDS[key])
                i += m.end() - i
                if key == "REM":
                    out += text[i:].encode("latin-1")
                    break
                continue
            out += word.encode("latin-1")
            i += len(word)
            continue
        if (c.isdigit() or c == ".") and not (prev.isalnum() or prev == "$"):
            m = _NUM_RE.match(text, i)
            if m:
                out += text[i:m.end()].encode("latin-1")
                out.append(0x0E)
                out += number(float(m.group(0)))
                i = m.end()
                continue
        out.append(ord(c))
        i += 1
    return bytes(out)


def line(num: int, text: str) -> bytes:
    body = _tokenise(text) + b"\x0d"
    return num.to_bytes(2, "big") + len(body).to_bytes(2, "little") + body


def program(lines: list[tuple[int, str]]) -> bytes:
    return b"".join(line(n, t) for n, t in lines)
