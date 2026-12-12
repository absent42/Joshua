#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Fetch, verify, unpack and build eSpeak NG as a static library for the host build.
# Usage: fetch-espeak.sh [--print-hash]
# Each step is skipped when its result already exists; the build runs again when its flags change.
set -eu

VERSION=1.52.0
URL=https://github.com/espeak-ng/espeak-ng/archive/refs/tags/$VERSION.tar.gz
# Matches the hashes published for this tarball by Homebrew (SHA-256) and Alpine aports (SHA-512).
SHA256=bb4338102ff3b49a81423da8a1a158b420124b055b60fa76cfb4b18677130a23

PI=$(cd "$(dirname "$0")/.." && pwd)
TP=$PI/third_party
TARBALL=$TP/espeak-ng-$VERSION.tar.gz
SRC=$TP/espeak-ng-$VERSION
BUILD=$TP/espeak-ng-build

mkdir -p "$TP"

if [ ! -f "$TARBALL" ]; then
    echo "fetch-espeak: downloading $URL"
    wget -q -O "$TARBALL.part" "$URL"
    mv "$TARBALL.part" "$TARBALL"
fi

if [ "${1:-}" = "--print-hash" ]; then
    sha256sum "$TARBALL" | cut -d' ' -f1
    exit 0
fi

if [ -z "$SHA256" ]; then
    echo "fetch-espeak: no expected SHA-256 set in $0" >&2
    exit 1
fi
actual=$(sha256sum "$TARBALL" | cut -d' ' -f1)
if [ "$actual" != "$SHA256" ]; then
    echo "fetch-espeak: SHA-256 mismatch for $TARBALL" >&2
    echo "  expected $SHA256" >&2
    echo "  actual   $actual" >&2
    exit 1
fi

if [ ! -f "$SRC/CMakeLists.txt" ]; then
    if [ -e "$SRC" ]; then
        echo "fetch-espeak: $SRC is incomplete: remove it and run again" >&2
        exit 1
    fi
    echo "fetch-espeak: unpacking"
    # Unpacked aside and renamed when complete: an interrupted run leaves no $SRC.
    PART=$SRC.partial
    rm -rf "$PART"
    mkdir "$PART"
    tar -xzf "$TARBALL" -C "$PART"
    mv "$PART/espeak-ng-$VERSION" "$SRC"
    rmdir "$PART"
fi

# SONIC_LIB/SONIC_INC placeholders stop cmake/deps.cmake fetching sonic from
# git; USE_LIBSONIC=OFF keeps it out of the library.
FLAGS="-DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DUSE_LIBPCAUDIO=OFF -DUSE_LIBSONIC=OFF"
FLAGS="$FLAGS -DUSE_MBROLA=OFF -DUSE_KLATT=ON -DUSE_SPEECHPLAYER=OFF -DUSE_ASYNC=OFF"
FLAGS="$FLAGS -DBUILD_TESTING=OFF -DESPEAK_BUILD_MANPAGES=OFF -DSONIC_LIB=unused -DSONIC_INC=unused"
# Flags of the last finished build; a different set reconfigures the build folder in place.
STAMP=$BUILD/joshua-cmake-flags

if [ ! -f "$BUILD/src/libespeak-ng/libespeak-ng.a" ] || [ ! -d "$BUILD/espeak-ng-data" ] ||
    [ ! -f "$STAMP" ] || [ "$(cat "$STAMP")" != "$FLAGS" ]; then
    echo "fetch-espeak: building"
    # shellcheck disable=SC2086 # FLAGS is a list of words
    cmake -S "$SRC" -B "$BUILD" $FLAGS
    # espeak-ng: the library; data: espeak-ng-data (builds the espeak-ng tool to compile it)
    cmake --build "$BUILD" -j "$(nproc)" --target espeak-ng data
    printf '%s' "$FLAGS" > "$STAMP"
fi

echo "fetch-espeak: ready in $BUILD"
