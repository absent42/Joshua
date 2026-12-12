#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Fetch, verify and unpack SVOX Pico (library source and language data). The Makefile
# compiles its lib folder.
# Usage: fetch-pico.sh [--print-hash]
# Each step is skipped when its result already exists.
set -eu

COMMIT=422a3bb69d5f49f9f791b73d72ea7d8aff78d150
SHORT=422a3bb
URL=https://github.com/jpwhiting/svox-pico/archive/$COMMIT.tar.gz
SHA256=aedf4062e1d04f4d7ef6e8e0cea60361f57599b5c57c4c8d0d94f4f78cb266cb

PI=$(cd "$(dirname "$0")/.." && pwd)
TP=$PI/third_party
TARBALL=$TP/svox-pico-$SHORT.tar.gz
SRC=$TP/svox-pico-$SHORT

mkdir -p "$TP"

if [ ! -f "$TARBALL" ]; then
    echo "fetch-pico: downloading $URL"
    wget -q -O "$TARBALL.part" "$URL"
    mv "$TARBALL.part" "$TARBALL"
fi

if [ "${1:-}" = "--print-hash" ]; then
    sha256sum "$TARBALL" | cut -d' ' -f1
    exit 0
fi

if [ -z "$SHA256" ]; then
    echo "fetch-pico: no expected SHA-256 set in $0" >&2
    exit 1
fi
actual=$(sha256sum "$TARBALL" | cut -d' ' -f1)
if [ "$actual" != "$SHA256" ]; then
    echo "fetch-pico: SHA-256 mismatch for $TARBALL" >&2
    echo "  expected $SHA256" >&2
    echo "  actual   $actual" >&2
    exit 1
fi

if [ ! -f "$SRC/lib/picoapi.h" ]; then
    if [ -e "$SRC" ]; then
        echo "fetch-pico: $SRC is incomplete: remove it and run again" >&2
        exit 1
    fi
    echo "fetch-pico: unpacking"
    # Unpacked aside and renamed when complete: an interrupted run leaves no $SRC.
    PART=$SRC.partial
    rm -rf "$PART"
    mkdir "$PART"
    tar -xzf "$TARBALL" -C "$PART"
    mv "$PART/svox-pico-$COMMIT" "$SRC"
    rmdir "$PART"
fi

echo "fetch-pico: ready in $SRC"
