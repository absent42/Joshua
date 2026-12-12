# SPDX-License-Identifier: MIT
"""Plain-text NextBASIC to a +3DOS BASIC file, byte for byte as NextZXOS .txt2bas makes it.

Usage: nextbas.py [--keep NAME [--test]] <in.txt> <out.bas>

--keep NAME applies select() first: lines a "#:" marker gives to other programs are dropped.

Tokens are checked against .txt2bas output on the Next (tests/next/fixtures, tokens-txt2bas
covers every keyword and syntax form); the line and directive handling follows the NextZXOS
txt2bas source.

Lines. CR, LF or CR LF end a line; empty lines are skipped; a TAB is a space; other control
characters are refused. A line starting with # is a directive, else a comment: #autostart
(the next numbered line), #autostart N, #autoline N[,step] (the following lines are numbered
from N, step 10 by default, and hold statements only; #autoline alone or 0 stops),
#program NAME (once; the output name comes from the command line). #bank, #bankfile, #code
and a malformed directive are refused. Other lines are: spaces, a line number 1-9999 above
the one before, one optional space, statements. A line of spaces is refused (number 0), as
is a file with no lines. No #autostart gives no autostart (0x8000).

Keywords. Matched in any letter case as whole words, where a digit ends a word (GOTO100,
2MOD3, print1 start with a keyword); a keyword ending in $ or #, or written with its space
(GO TO, DEF FN, OPEN #, CLOSE #), may run into what follows. A number or keyword may
directly follow a token or a number; after a name or $ it continues them. GOTO, GOSUB, DIR,
LS, RAND and CONT store the GO TO, GO SUB, CAT, CAT, RANDOMIZE and CONTINUE tokens; ERROR$,
USR$ and TIME$ store the token then $. Spaces before the first statement and next to a word
keyword are dropped; spaces next to the symbol tokens <= >= <> << >> are kept, as are other
spaces, trailing ones included. REM keeps the rest of the line after one space; a statement
starting with . (dot command) or ; (comment) is kept as written; @name is a label, kept as
written. PRIVATE, unless followed by CLEAR, is followed by a hidden number 0.

Numbers. A number in an ordinary expression is followed by 0x0E and its five-byte form,
placed after any spaces that follow the number. Decimals are converted as the ROM does it:
integer digits by v*10+d, fraction digits by adding d/10^k, then E by repeated squaring of
10; each multiply, divide and add rounds to a 32-bit mantissa, and small integers stay in
the small-integer form while they fit. BIN, @ (binary) and $ (hex) numbers, with an optional
fraction, hide their exact value; one needing over 32 significant bits is refused. BIN
without binary digits hides the value 0 straight after the token. A % expression has no
hidden numbers: it runs from a % where an expression starts to the next , ; : or closing
bracket outside its own brackets, or TO, STEP, THEN or ELSE. A % at a statement start,
after LET, FOR or LOCAL, or after a comma outside brackets in a LET or LOCAL statement is
an assignment target: the = that follows it ends the % expression and the value after it
is ordinary.
"""
import re
import sys
from fractions import Fraction

_TOKENS_48 = (
    "RND INKEY$ PI FN POINT SCREEN$ ATTR AT TAB VAL$ CODE VAL LEN SIN COS TAN ASN ACS ATN LN EXP "
    "INT SQR SGN ABS PEEK IN USR STR$ CHR$ NOT BIN OR AND <= >= <> LINE THEN TO STEP DEF_FN CAT "
    "FORMAT MOVE ERASE OPEN_# CLOSE_# MERGE VERIFY BEEP CIRCLE INK PAPER FLASH BRIGHT INVERSE OVER "
    "OUT LPRINT LLIST STOP READ DATA RESTORE NEW BORDER CONTINUE DIM REM FOR GO_TO GO_SUB INPUT "
    "LOAD LIST LET PAUSE NEXT POKE PRINT PLOT RUN SAVE RANDOMIZE IF CLS DRAW CLEAR RETURN COPY"
).split()
# NextBASIC tokens 0x81-0xA4 (NextBASIC_New_Commands_and_Features, "New keyword tokens");
# 0x83 IFELSE is internal.
_TOKENS_NEXT = (
    "TIME PRIVATE - ENDIF EXIT REF PEEK$ REG DPOKE DPEEK MOD << >> UNTIL ERROR ON DEFPROC ENDPROC "
    "PROC LOCAL DRIVER WHILE REPEAT ELSE REMOUNT BANK TILE LAYER PALETTE SPRITE PWD CD MKDIR RMDIR "
    "SPECTRUM PLAY"
).split()

KEYWORDS = {t.replace("_", " "): 0xA5 + i for i, t in enumerate(_TOKENS_48)}
KEYWORDS.update({t: 0x81 + i for i, t in enumerate(_TOKENS_NEXT) if t != "-"})
assert len(_TOKENS_48) == 0x100 - 0xA5 and len(_TOKENS_NEXT) == 0xA5 - 0x81
_ALIASES = {"GOTO": "GO TO", "GOSUB": "GO SUB", "DIR": "CAT", "LS": "CAT",
            "RAND": "RANDOMIZE", "CONT": "CONTINUE"}

# Keyed by the keyword without spaces, in upper case.
_LOOKUP = {k.replace(" ", ""): v for k, v in KEYWORDS.items()}
_LOOKUP.update({a: KEYWORDS[k] for a, k in _ALIASES.items()})
_WORDS = sorted([k for k in KEYWORDS if k[0].isalpha()] + list(_ALIASES), key=len, reverse=True)
_WORD_RE = re.compile("|".join(re.escape(k).replace(r"\ ", r"\s*") for k in _WORDS), re.I)
_OPS = sorted((k for k in KEYWORDS if not k[0].isalpha()), key=len, reverse=True)
_NUM_RE = re.compile(r"(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")
_HEX_RE = re.compile(r"\$([0-9A-Fa-f]+)(?:\.([0-9A-Fa-f]+))?")
_BIN_RE = re.compile(r"([01]+)(?:\.([01]+))?")
_NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*\$?")
_LETTERS_RE = re.compile(r"[A-Za-z]+\$?")
_DOLLAR = ("ERROR", "USR", "TIME")      # stored as the token then $
_DOLLAR_TOKENS = tuple(KEYWORDS[k] for k in _DOLLAR)
_INT_END = ("TO", "STEP", "THEN", "ELSE")
NO_AUTOSTART = 0x8000


def number(value) -> bytes:
    """Exact five-byte form of an int, float or Fraction; whole numbers 0-65535 use the
    small-integer form; a value with more than 32 significant bits is refused."""
    value = Fraction(value)
    if value.denominator == 1 and 0 <= value <= 0xFFFF:
        v = int(value)
        return bytes([0, 0, v & 0xFF, v >> 8, 0])
    num, den, e = abs(value.numerator), value.denominator, 128
    while num >= den:
        den *= 2
        e += 1
    while 2 * num < den:
        num *= 2
        e -= 1
    mant, rest = divmod(num << 32, den)
    if rest:
        raise ValueError("number not exact in 32 bits: %s" % value)
    return _fp_bytes(_check(e, mant, value < 0))


def _check(e, mant, negative=False):
    if not 0 < e < 256:
        raise ValueError("number out of range")
    return e, mant, negative


def _fp_bytes(fp):
    e, mant, negative = fp
    return bytes([e]) + (mant if negative else mant & 0x7FFFFFFF).to_bytes(4, "big")


# ROM calculator on positive values: an int 0-65535 (small-integer form) or a tuple
# (exponent, 32-bit mantissa with the top bit set, False); exponent 0 is zero.
def _as_fp(a):
    if isinstance(a, tuple):
        return a
    if a == 0:
        return 0, 0, False
    b = a.bit_length()
    return 128 + b, a << (32 - b), False


def _round(mant, e, guard):
    """Round half up on the guard bit; carry into the exponent."""
    mant += guard
    if mant == 1 << 32:
        mant, e = 1 << 31, e + 1
    return _check(e, mant)


def _mul(a, b):
    if not isinstance(a, tuple) and not isinstance(b, tuple) and a * b <= 0xFFFF:
        return a * b
    (ea, ma, _), (eb, mb, _) = _as_fp(a), _as_fp(b)
    if not ma or not mb:
        return 0
    p, e = ma * mb, ea + eb - 128          # 64-bit product
    if p >> 63:
        return _round(p >> 32, e, (p >> 31) & 1)
    return _round(p >> 31, e - 1, (p >> 30) & 1)


def _div(a, b):
    (ea, ma, _), (eb, mb, _) = _as_fp(a), _as_fp(b)
    if not ma:
        return 0
    q, e = (ma << 33) // mb, ea - eb + 128  # 34 quotient bits
    if q >> 33:
        return _round(q >> 2, e + 1, (q >> 1) & 1)
    return _round(q >> 1, e, q & 1)


def _add(a, b):
    if not isinstance(a, tuple) and not isinstance(b, tuple) and a + b <= 0xFFFF:
        return a + b
    (ea, ma, _), (eb, mb, _) = sorted((_as_fp(a), _as_fp(b)), reverse=True)
    d = ea - eb             # the smaller addend is shifted right, rounded on the last bit out
    if d > 32:
        mb = 0
    elif d:
        mb = (mb >> d) + ((mb >> (d - 1)) & 1)
    s = ma + mb
    if s >> 32:
        s, ea = (s >> 1) + (s & 1), ea + 1
    return _check(ea, s)


def _decimal(text):
    """Five-byte form of a decimal number as the ROM computes it."""
    m = re.match(r"(\d*)(?:\.(\d*))?(?:[eE]([+-]?)(\d+))?$", text)
    whole, frac, sign, exp = m.groups()
    v = 0
    for c in whole:
        v = _add(int(c), _mul(v, 10))
    power = 1
    for c in frac or "":
        power = _mul(power, 10)
        v = _add(v, _div(int(c), power))
    if exp:
        n, power = int(exp), 10
        if n > 127:
            raise ValueError("number too big: " + text)
        while True:
            if n & 1:
                v = _div(v, power) if sign == "-" else _mul(v, power)
            n >>= 1
            if not n:
                break
            power = _mul(power, power)
    return number(v) if not isinstance(v, tuple) else _fp_bytes(v)


def _radix(whole, frac, base):
    """Exact five-byte form of a BIN, @ or $ number with an optional fraction."""
    value = Fraction(int(whole, base))
    if frac:
        value += Fraction(int(frac, base), base ** len(frac))
    return number(value)


def _keyword(text, i):
    """(token, end) for the keyword at i, or None."""
    m = _WORD_RE.match(text, i)
    if not m:
        return None
    key = re.sub(r"\s+", "", m.group(0)).upper()
    word = _LETTERS_RE.match(text, i).group(0).upper()     # a digit ends the word
    if word == key + "$" and key in _DOLLAR:
        return _LOOKUP[key], m.end()
    spaced = len(m.group(0)) != len(key)        # GO TO, DEF FN, OPEN #, CLOSE #
    if len(m.group(0)) == len(word) or key.endswith(("$", "#")) or spaced:
        return _LOOKUP[key], m.end()
    return None


def tokenise(text: str) -> bytes:
    """One line's statements, without the line number or the closing 0x0D."""
    text = text.lstrip(" ")     # spaces before the first statement are dropped
    out = bytearray()
    spaces = 0              # spaces seen but not yet written
    hidden = b""            # hidden number waiting for the next non-space
    start = True            # at the start of a statement
    target = True           # a % here is an assignment target
    depth = None            # bracket depth inside a % expression, None outside one
    int_target = False      # the % expression is an assignment target
    assign = False          # in a LET or LOCAL statement: a % after a comma is a target
    level = 0               # bracket depth outside a % expression
    binary = False          # the number after BIN is binary
    joined = False          # a name or $ was just written: a letter or digit continues it
    i, n = 0, len(text)

    def put(data, keyword=False):
        nonlocal spaces, hidden
        if not keyword:
            out.extend(b" " * spaces)
        out.extend(hidden + data)
        spaces, hidden = 0, b""

    while i < n:
        c = text[i]
        glued = joined and not spaces
        if c == " ":
            spaces += 1
            i += 1
            continue
        if start and c in ".;":     # dot command, or ; comment
            put(text[i:].encode("latin-1"))
            break
        start, tgt, target, after_bin, binary = False, target or start, False, binary, False
        joined = False
        if c == '"':
            j = i + 1
            while j < n:
                if text[j] == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        j += 2
                        continue
                    break
                j += 1
            put(text[i:j + 1].encode("latin-1"))
            i = j + 1
            continue
        if c == "@" and not (i + 1 < n and text[i + 1] in "01"):
            m = _NAME_RE.match(text, i + 1)
            end = m.end() if m else i + 1
            put(text[i:end].encode("latin-1"))       # label
            i, joined = end, True
            continue
        op = next((o for o in _OPS if text.startswith(o, i)), None)
        kw = _keyword(text, i) if c.isalpha() and not glued else None
        if op:
            put(bytes([KEYWORDS[op]]))
            i += len(op)
            continue
        if kw:
            token, i = kw
            put(bytes([token]), keyword=True)
            if token == KEYWORDS["REM"]:
                out.extend(text[i + (text[i:i + 1] == " "):].encode("latin-1"))
                break
            if text[i:i + 1] == "$" and token in _DOLLAR_TOKENS:     # ERROR$, USR$, TIME$
                out.extend(b"$")
                i += 1
                continue
            while i < n and text[i] == " ":
                i += 1
            if depth == 0 and token in (KEYWORDS[k] for k in _INT_END):
                depth = None
            if token in (KEYWORDS["THEN"], KEYWORDS["ELSE"]):
                depth, start, assign, level = None, True, False, 0
            elif token in (KEYWORDS["LET"], KEYWORDS["FOR"], KEYWORDS["LOCAL"]):
                target, assign = True, token != KEYWORDS["FOR"]
            elif token == KEYWORDS["BIN"] and depth is None:
                binary = text[i:i + 1] in ("0", "1")
                if not binary:                      # no digits: the value 0
                    hidden = b"\x0e" + number(0)
            elif token == KEYWORDS["PRIVATE"]:
                follow = _keyword(text, i) if i < n and text[i].isalpha() else None
                if not follow or follow[0] != KEYWORDS["CLEAR"]:
                    hidden = b"\x0e" + bytes(5)
            continue
        if c.isalpha():
            word = _NAME_RE.match(text, i).group(0)
            put(word.encode("latin-1"))
            i, joined = i + len(word), True
            continue
        if not glued:
            m = None
            if after_bin:
                m = _BIN_RE.match(text, i)
                value = _radix(m.group(1), m.group(2), 2)
            elif c == "@":
                m = _BIN_RE.match(text, i + 1)
                value = _radix(m.group(1), m.group(2), 2)
            elif c == "$":
                m = _HEX_RE.match(text, i)
                value = _radix(m.group(1), m.group(2), 16) if m else None
            elif c.isdigit() or c == ".":
                m = _NUM_RE.match(text, i)
                value = _decimal(m.group(0)) if m else None
            if m:
                after = text[m.end():m.end() + 1]
                if after and after in ".0123456789":
                    raise ValueError("malformed number: " + text)
                put(text[i:m.end()].encode("latin-1"))
                if depth is None:                   # none inside a % expression
                    hidden = b"\x0e" + value
                i = m.end()
                continue
        if c == ":":
            depth, start, assign, level = None, True, False, 0
        elif c == "%" and depth is None:
            depth, int_target = 0, tgt
        elif depth is not None:
            if c in "([{":
                depth += 1
            elif c in ")]}" or (c in ",;" and depth == 0):
                depth = None if depth == 0 or c in ",;" else depth - 1
            elif c == "=" and depth == 0 and int_target:
                depth = None
        if depth is None:
            if c in "([{":
                level += 1
            elif c in ")]}":
                level = max(level - 1, 0)
            elif c == "," and level == 0 and assign:
                target = True
        put(c.encode("latin-1"))
        i, joined = i + 1, c.isalnum() or c == "$"
    out.extend(b" " * spaces + hidden)      # trailing spaces are kept, before a hidden number
    return bytes(out)


def _skip_number(s, i):
    """(value, index) of a line number at i as txt2bas reads it: leading spaces, digits, and
    one space after them; the value is 0 with no digits."""
    while s[i:i + 1] == " ":
        i += 1
    m = re.match(r"\d*", s[i:])
    i += m.end()
    if s[i:i + 1] == " ":
        i += 1
    return int(m.group(0) or 0), i


class _Directives:
    """#autostart, #autoline and #program; other directives are refused."""

    def __init__(self):
        self.autostart, self.pending = NO_AUTOSTART, False
        self.auto, self.step, self.programs = 0, 10, 0

    def run(self, raw):
        m = re.match(r"#([^\x00-\x20]*)", raw)
        word, rest = m.group(1), raw[m.end():]
        word = "".join(ch.lower() if "A" <= ch <= "Z" else ch for ch in word)
        bad = ValueError("bad directive: " + raw)
        if word == "autostart":
            v, i = _skip_number(rest, 0)
            if v > 9999 or rest[i:].strip(" "):
                raise bad
            if v:
                self.autostart, self.pending = v, False
            else:
                self.pending = True
        elif word == "autoline":
            v, i = _skip_number(rest, 0)
            step = 10
            if v and rest[i:].lstrip(" ").startswith(","):
                step, i = _skip_number(rest, rest.index(",", i) + 1)
            if v > 9999 or not 0 < step <= 9999 or rest[i:].strip(" "):
                raise bad
            self.auto, self.step = v, step
        elif word == "program":
            self.programs += 1
            if self.programs > 1:
                raise ValueError("more than one #program")
            if not rest.strip(" "):
                raise bad
        elif word in ("bank", "bankfile", "code"):
            raise ValueError("#%s is not supported: %s" % (word, raw))

    def number(self, raw):
        """(line number, statements) of a program line."""
        if self.auto:
            num = self.auto
            self.auto = self.auto + self.step if self.auto + self.step <= 0xFFFF else 0
            body = raw
        else:
            num, i = _skip_number(raw, 0)
            body = raw[i:]
        if self.pending:
            self.autostart, self.pending = num, False
        return num, body


def convert(text: str) -> bytes:
    """+3DOS BASIC file (128-byte header, program, no variables) from the plain text."""
    prog = bytearray()
    state = _Directives()
    last = 0
    for raw in re.split(r"\r|\n", text):
        if not raw:
            continue
        raw = raw.replace("\t", " ")
        if any(ord(ch) < 0x20 for ch in raw):
            raise ValueError("control character in line: " + repr(raw))
        if raw.startswith("#"):
            state.run(raw)
            continue
        num, body = state.number(raw)
        if not 0 < num <= 9999:
            raise ValueError("bad line number: " + raw)
        if num <= last:
            why = "duplicated" if num == last else "out of order"
            raise ValueError("line number %s: %d" % (why, num))
        last = num
        line = tokenise(body) + b"\x0d"
        prog += num.to_bytes(2, "big") + len(line).to_bytes(2, "little") + line
    if not prog:
        raise ValueError("no program lines")
    size = len(prog)
    head = bytearray(128)
    head[0:11] = b"PLUS3DOS\x1a\x01\x00"
    head[11:15] = (128 + size).to_bytes(4, "little")
    head[15] = 0                                    # BASIC program
    head[16:18] = size.to_bytes(2, "little")
    head[18:20] = state.autostart.to_bytes(2, "little")
    head[20:22] = size.to_bytes(2, "little")        # variables offset: none
    head[127] = sum(head[:127]) & 0xFF
    return bytes(head + prog)


PROGRAMS = {"install", "update", "uninstall"}


def select(text: str, name: str, test: bool = False) -> str:
    """text with only the lines of program name. A line "#: words" starts a block that runs
    to the next marker; the block is kept when its program names include name or it has
    none, and, when test is one of the words, only if test. "#: all" keeps every line again.
    Lines before the first marker are kept; marker lines are dropped."""
    if name not in PROGRAMS:
        raise ValueError("unknown program: " + name)
    keep, out = True, []
    for raw in re.split(r"\r\n|\r|\n", text):
        if raw.startswith("#:"):
            words = raw[2:].split()
            if not words or ("all" in words and words != ["all"]) or set(words) - PROGRAMS - {"all", "test"}:
                raise ValueError("bad marker: " + raw)
            names = [w for w in words if w not in ("all", "test")]
            keep = (not names or name in names) and (test or "test" not in words)
            continue
        if keep:
            out.append(raw)
    return "\n".join(out)


def main(argv):
    args, name, test = argv[1:], None, False
    if args[:1] == ["--keep"] and len(args) >= 2:
        name, args = args[1], args[2:]
        if args[:1] == ["--test"]:
            test, args = True, args[1:]
    if len(args) != 2:
        print("usage: nextbas.py [--keep NAME [--test]] <in.txt> <out.bas>", file=sys.stderr)
        return 2
    with open(args[0], "rb") as f:
        text = f.read().decode("latin-1")
    try:
        if name is not None:
            text = select(text, name, test)
        data = convert(text)
    except ValueError as e:
        print("nextbas: " + str(e), file=sys.stderr)
        return 1
    with open(args[1], "wb") as f:
        f.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
