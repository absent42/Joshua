# SPDX-License-Identifier: MIT
"""Patch the stock 48K ROM with the Currah stand-in stub; pack the CURRAH file.

Usage: currah_rom.py rom48 stub.bin out.bin
       currah_rom.py pack builddir out   (CURRAH file, layout in currah.inc CF_*, no ROM bytes)

Refuses unless rom48 is the stock 48K ROM (16384 bytes, CRC-32 ddee531f) with its free area
0x386E-0x3CFF all 0xFF, and stub.bin fits before 0x3D00. Writes stub.bin at 0x386E and
retargets the interrupt handler's CALL operand at 0x004B to the stub's interrupt entry.
"""
import re
import sys
import zlib
from pathlib import Path

INC = Path(__file__).resolve().parents[1] / "next" / "currah" / "currah.inc"
ROM_SIZE = 16384
ROM_CRC = 0xDDEE531F
NEEDED = ("CUR_PAGE", "ROM_FREE_END", "ROM_HOOK", "CUR_INT")


def inc_values(path=INC) -> dict[str, int]:
    """Literal EQU values from currah.inc."""
    out = {}
    for line in Path(path).read_text().splitlines():
        m = re.match(r"^(\w+)\s+EQU\s+(0x[0-9A-Fa-f]+|\d+)", line)
        if m:
            out[m.group(1)] = int(m.group(2), 0)
    return out


def patch(rom48: bytes, stub: bytes) -> bytes:
    """The patched image; ValueError if rom48 is not the stock ROM, the stub does not fit or
    currah.inc lacks a literal EQU this needs."""
    v = inc_values()
    for key in NEEDED:
        if key not in v:
            raise ValueError(f"currah.inc has no literal EQU for {key}")
    org, end, hook, entry = (v[k] for k in NEEDED)
    if len(rom48) != ROM_SIZE:
        raise ValueError(f"48K ROM must be {ROM_SIZE} bytes, got {len(rom48)}")
    if any(b != 0xFF for b in rom48[org:end]):
        raise ValueError(f"free area 0x{org:04X}-0x{end - 1:04X} is not all 0xFF")
    crc = zlib.crc32(rom48)
    if crc != ROM_CRC:
        raise ValueError(f"48K ROM CRC-32 is {crc:08x}, stock is {ROM_CRC:08x}")
    if org + len(stub) > end:
        raise ValueError(f"stub is {len(stub)} bytes, does not fit before 0x{end:04X}")
    image = bytearray(rom48)
    image[org:org + len(stub)] = stub
    image[hook:hook + 2] = entry.to_bytes(2, "little")
    return bytes(image)


PACK_KEYS = ("CF_BODY", "CF_WRITER", "CF_STUB", "STUB_AREA", "CF_SIZE", "CUR_PAGE", "ROM_FREE_END")


def pack(dot: bytes, body: bytes, writer: bytes, stub: bytes) -> bytes:
    """The CURRAH file: dot, body and writer zero padded, then the stub 0xFF padded to STUB_AREA,
    at the CF_* offsets. No ROM bytes: the dot patches 48.rom at launch. ValueError naming the
    part that does not fit."""
    v = inc_values()
    for key in PACK_KEYS:
        if key not in v:
            raise ValueError(f"currah.inc has no literal EQU for {key}")
    body_at, writer_at, stub_at, area, size, org, end = (v[k] for k in PACK_KEYS)
    if area != end - org or size != stub_at + area:
        raise ValueError("currah.inc STUB_AREA or CF_SIZE does not match the ROM free area")
    for name, data, cap in (("dot", dot, body_at), ("body", body, writer_at - body_at),
                            ("writer", writer, stub_at - writer_at), ("stub", stub, area)):
        if len(data) > cap:
            raise ValueError(f"{name} is {len(data)} bytes, limit {cap}")
    out = bytearray(size)
    out[:len(dot)] = dot
    out[body_at:body_at + len(body)] = body
    out[writer_at:writer_at + len(writer)] = writer
    out[stub_at:] = stub.ljust(area, b"\xff")
    return bytes(out)


def main_pack(argv):
    if len(argv) != 2:
        print("usage: currah_rom.py pack builddir out", file=sys.stderr)
        return 1
    build, out = (Path(a) for a in argv)
    try:
        data = pack(*((build / n).read_bytes() for n in ("CURRAH", "body.bin", "writer.bin", "stub.bin")))
    except (OSError, ValueError) as e:
        print(f"currah_rom: {e}", file=sys.stderr)
        return 1
    out.write_bytes(data)
    return 0


def main(argv):
    if argv and argv[0] == "pack":
        return main_pack(argv[1:])
    if len(argv) != 3:
        print("usage: currah_rom.py rom48 stub.bin out.bin | pack builddir out",
              file=sys.stderr)
        return 1
    rom48, stub, out = (Path(a) for a in argv)
    try:
        image = patch(rom48.read_bytes(), stub.read_bytes())
    except (OSError, ValueError) as e:
        print(f"currah_rom: {e}", file=sys.stderr)
        return 1
    out.write_bytes(image)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
