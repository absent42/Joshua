# SPDX-License-Identifier: MIT
"""Write speech.asm without the blocks of the named omit groups.

Usage: python speech_subset.py OUT NAME [NAME ...]

A block is the lines between "; omit begin: <names>" and "; omit end"; it
is dropped when any of its names is in NAME. Blocks do not nest. Marker
lines are never written. OUT gets LF line ends and a final newline.
"""
import re
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent / "speech.asm"
BEGIN = re.compile(r";\s*omit begin:(.*)$")
END = re.compile(r";\s*omit end$")


def subset(lines, names):
    names = set(names)
    out, open_names, seen = [], None, set()
    for n, line in enumerate(lines, 1):
        t = line.strip()
        if t.startswith("; omit begin") or t.startswith(";omit begin"):
            m = BEGIN.match(t)
            group = m.group(1).split() if m else []
            if open_names is not None:
                raise ValueError("line %d: omit begin inside a block" % n)
            if not group or not all(re.fullmatch(r"[a-z]+", g) for g in group):
                raise ValueError("line %d: omit begin needs lower-case group names" % n)
            open_names = set(group)
            seen |= open_names
        elif t.startswith("; omit end") or t.startswith(";omit end"):
            if not END.match(t):
                raise ValueError("line %d: malformed omit end" % n)
            if open_names is None:
                raise ValueError("line %d: omit end with no block open" % n)
            open_names = None
        elif open_names is None or not (open_names & names):
            out.append(line)
    if open_names is not None:
        raise ValueError("omit begin without an omit end")
    unknown = names - seen
    if unknown:
        raise ValueError("no block names: " + " ".join(sorted(unknown)))
    return out


def split_lines(text):
    """Split on LF only, dropping a CR before it and one empty tail after the last LF."""
    lines = [s[:-1] if s.endswith("\r") else s for s in text.split("\n")]
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def main(argv):
    if len(argv) < 3:
        print("usage: speech_subset.py OUT NAME [NAME ...]", file=sys.stderr)
        return 1
    try:
        kept = subset(split_lines(SRC.read_text(encoding="utf-8")), argv[2:])
    except ValueError as e:
        print("speech.asm: %s" % e, file=sys.stderr)
        return 1
    try:
        with open(argv[1], "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(kept) + "\n")
    except OSError as e:
        print("speech_subset.py: cannot write %s: %s" % (argv[1], e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
