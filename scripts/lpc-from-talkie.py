# SPDX-License-Identifier: MIT
"""Write one .lpc file per word from a Talkie example sketch.

usage: lpc-from-talkie.py <sketch.ino> <outdir> [name ...]
"""
import re
import sys
from pathlib import Path

MAX_BYTES = 65535
ARRAY = re.compile(r"uint8_t\s+(\w+)\s*\[\s*\]\s*PROGMEM\s*=\s*\{([^}]*)\}\s*;")
BYTE = re.compile(r"0[xX]([0-9A-Fa-f]{1,2})\b")


def strip_comments(text):
    """Remove the leading // of each line, so commented-out arrays are found."""
    return re.sub(r"^[ \t]*//", "", text, flags=re.M)


def parse(text):
    """Return [(name, file stem, data)] in sketch order; repeats get _2, _3."""
    words = []
    seen = {}
    for m in ARRAY.finditer(strip_comments(text)):
        name = m.group(1)
        seen[name] = seen.get(name, 0) + 1
        stem = name if seen[name] == 1 else "%s_%d" % (name, seen[name])
        body = re.sub(r"//[^\n]*", "", m.group(2))
        words.append((name, stem, bytes(int(h, 16) for h in BYTE.findall(body))))
    return words


def main(argv):
    if len(argv) < 3:
        print("usage: lpc-from-talkie.py <sketch.ino> <outdir> [name ...]", file=sys.stderr)
        return 2
    try:
        text = Path(argv[1]).read_text(errors="replace")
    except OSError as e:
        print("cannot read %s: %s" % (argv[1], e.strerror or e), file=sys.stderr)
        return 1
    words = parse(text)
    if not words:
        print("no arrays found in %s" % argv[1], file=sys.stderr)
        return 1
    names = argv[3:]
    have = {w[0] for w in words}
    missing = [n for n in names if n not in have]
    if missing:
        print("not in the sketch: " + " ".join(missing), file=sys.stderr)
        return 1
    out = Path(argv[2])
    out.mkdir(parents=True, exist_ok=True)
    written = 0
    for name, stem, data in words:
        if names and name not in names:
            continue
        if len(data) > MAX_BYTES:
            print("skipped %s: %d bytes, over %d" % (stem, len(data), MAX_BYTES))
            continue
        (out / (stem + ".lpc")).write_bytes(data)
        written += 1
    print("%d files written to %s" % (written, out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
