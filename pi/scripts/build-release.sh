#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Builds the Pi release package for ARMv6 hard-float musl.
# Usage: build-release.sh <version>      (run from Git Bash or any POSIX shell with Docker)
# <version> is <major>.<minor> or <major>.<minor>.<patch> and must be VERSION in pi/Makefile.
# Output in build/release/: joshua-pi-<version>.zip, joshua-pi-<version>-src.tar.gz and JSPI.
# The build runs in an emulated ARM container (alpine:3.23, linux/arm/v6); the
# same script re-enters itself there with --inner.
set -eu

ESPEAK_VERSION=1.52.0
IMAGE=alpine:3.23

fail() {
    echo "build-release: $*" >&2
    exit 1
}

if [ "${1:-}" = "--inner" ]; then
    INNER=1
    shift
else
    INNER=0
fi

V=${1:-}
[ -n "$V" ] || fail "usage: build-release.sh <major.minor[.patch]>"
SHAPE="version must be <major>.<minor> or <major>.<minor>.<patch>, digits only"
case $V in
*[!0-9.]* | .* | *. | *..* | *.*.*.*) fail "$SHAPE" ;;
*.*) ;;
*) fail "$SHAPE" ;;
esac
MADE=$(sed -n 's/^VERSION ?= *\([^ ]*\).*$/\1/p' "$(dirname "$0")/../Makefile")
[ "$V" = "$MADE" ] || fail "version $V but pi/Makefile has VERSION $MADE"

if [ "$INNER" = 0 ]; then
    REPO=$(cd "$(dirname "$0")/../.." && pwd)
    HOSTREPO=$REPO
    if (cd "$REPO" && pwd -W) >/dev/null 2>&1; then
        HOSTREPO=$(cd "$REPO" && pwd -W)
    fi
    mkdir -p "$REPO/build/release"
    HOSTOUT=$HOSTREPO/build/release
    START=$(date +%s)
    MSYS_NO_PATHCONV=1 docker run --rm --platform linux/arm/v6 \
        -v "$HOSTREPO:/src:ro" -v "$HOSTOUT:/out" "$IMAGE" \
        sh /src/pi/scripts/build-release.sh --inner "$V"
    END=$(date +%s)
    echo "build-release: done in $((END - START)) s"
    ls -l "$REPO/build/release/joshua-pi-$V.zip" "$REPO/build/release/joshua-pi-$V-src.tar.gz" \
        "$REPO/build/release/JSPI"
    exit 0
fi

# ---- inside the ARM container ----
W=/tmp/w
STAGE=$W/stage
REL=$W/rel
OUT=/out
TARBALL=espeak-ng-$ESPEAK_VERSION.tar.gz
PICO_TARBALL=svox-pico-422a3bb.tar.gz
PICO_DIR=svox-pico-422a3bb

echo "build-release: installing packages"
apk add --no-cache build-base cmake alsa-lib-dev linux-headers zip tar wget ca-certificates >/dev/null

mkdir -p "$W"
tar -C /src -cf - --exclude=pi/third_party --exclude=__pycache__ \
    pi protocol LICENSE-GPL3 LICENSE-MIT | tar -C "$W" -xf -
mkdir -p "$W/pi/third_party"
for t in "$TARBALL" "$PICO_TARBALL"; do
    if [ -f "/src/pi/third_party/$t" ]; then
        cp "/src/pi/third_party/$t" "$W/pi/third_party/$t"
    fi
done

echo "build-release: eSpeak NG"
(cd "$W/pi" && sh scripts/fetch-espeak.sh)

echo "build-release: SVOX Pico"
(cd "$W/pi" && sh scripts/fetch-pico.sh)

echo "build-release: joshuad and joshua"
(cd "$W/pi" && make -j "$(nproc)" release VERSION="$V" REL_OUT="$REL")
strip "$REL/joshuad" "$REL/joshua" "$REL/JSPI"

echo "build-release: checking libraries and architecture"
for b in joshuad joshua; do
    # Captured first: a readelf failure inside a pipeline or for list is not seen.
    dyn=$(readelf -d "$REL/$b") && [ -n "$dyn" ] || fail "readelf -d $b failed"
    attrs=$(readelf -A "$REL/$b") && [ -n "$attrs" ] || fail "readelf -A $b failed"
    for lib in $(printf '%s\n' "$dyn" | sed -n 's/.*Shared library: \[\(.*\)\]/\1/p'); do
        case $lib in
        libasound.so.2 | libc.musl-armhf.so.1) ;;
        *) fail "$b needs $lib" ;;
        esac
    done
    arch=$(printf '%s\n' "$attrs" | sed -n 's/^ *Tag_CPU_arch: *//p' | head -n 1)
    case $arch in
    v4 | v4T | v5T | v5TE | v5TEJ | v6 | v6K | v6KZ) ;;
    *) fail "$b architecture is '$arch', above v6" ;;
    esac
    echo "  $b: arch $arch"
    printf '%s\n' "$dyn" | grep NEEDED | sed 's/^/  /'
done

echo "build-release: checking JSPI"
dyn=$(readelf -d "$REL/JSPI") && [ -n "$dyn" ] || fail "readelf -d JSPI failed"
attrs=$(readelf -A "$REL/JSPI") && [ -n "$attrs" ] || fail "readelf -A JSPI failed"
if printf '%s\n' "$dyn" | grep -q NEEDED; then
    fail "JSPI is not static"
fi
arch=$(printf '%s\n' "$attrs" | sed -n 's/^ *Tag_CPU_arch: *//p' | head -n 1)
case $arch in
v4 | v4T | v5T | v5TE | v5TEJ | v6 | v6K | v6KZ) ;;
*) fail "JSPI architecture is '$arch', above v6" ;;
esac
JSPI_SIZE=$(wc -c < "$REL/JSPI")
[ "$JSPI_SIZE" -le 73728 ] || fail "JSPI is $JSPI_SIZE bytes, over 73728"
echo "  JSPI: arch $arch, $JSPI_SIZE bytes"

echo "build-release: staging"
mkdir -p "$STAGE/espeak-ng-data" "$STAGE/pico"
cp "$REL/joshuad" "$REL/joshua" "$STAGE/"
for f in install.sh uninstall.sh next.sh joshuad.initd joshua.conf NOTICES; do
    cp "$W/pi/package/$f" "$STAGE/$f"
done
cp "$W/LICENSE-GPL3" "$STAGE/LICENSE-GPL3"
cp "$REL/JSPI" "$OUT/JSPI"
printf '%s\n' "$V" > "$STAGE/VERSION"
chmod 755 "$STAGE/joshua" "$STAGE/joshuad" "$STAGE/install.sh" "$STAGE/uninstall.sh" "$STAGE/next.sh" \
    "$STAGE/joshuad.initd"
chmod 644 "$STAGE/joshua.conf" "$STAGE/NOTICES" "$STAGE/LICENSE-GPL3" "$STAGE/VERSION"

# Voice data limited to en, fr, de, es, it and their dictionaries.
SD=$W/pi/third_party/espeak-ng-build/espeak-ng-data
DD=$STAGE/espeak-ng-data
for f in intonations phondata phondata-manifest phonindex phontab; do
    cp "$SD/$f" "$DD/$f"
done
for l in en fr de es it; do
    cp "$SD/${l}_dict" "$DD/${l}_dict"
done
# voices/ holds the variants, shared by all languages.
cp -R "$SD/voices" "$DD/voices"
(cd "$SD/lang" && find . -type f) | while read -r f; do
    case ${f##*/} in
    en | en-* | fr | fr-* | de | de-* | es | es-* | it | it-*)
        mkdir -p "$DD/lang/$(dirname "$f")"
        cp "$SD/lang/$f" "$DD/lang/$f"
        ;;
    esac
done
[ -f "$DD/lang/gmw/en" ] || fail "voice data is missing lang/gmw/en"

# SVOX Pico: en-GB only; the user adds other languages.
for f in en-GB_ta.bin en-GB_kh0_sg.bin; do
    cp "$W/pi/third_party/$PICO_DIR/oldbinfiles/$f" "$STAGE/pico/$f"
done
chmod 644 "$STAGE/pico/"*
cp "$W/pi/third_party/$PICO_DIR/lib/NOTICE" "$STAGE/NOTICE-SVOX-PICO"
chmod 644 "$STAGE/NOTICE-SVOX-PICO"

echo "build-release: archives"
rm -f "$OUT/joshua-pi-$V.zip" "$OUT/joshua-pi-$V-src.tar.gz"
(cd "$STAGE" && zip -r -q -X "$OUT/joshua-pi-$V.zip" .)

SRCDIR=$W/srcpkg/joshua-pi-$V-src
mkdir -p "$SRCDIR"
tar -C "$W" -cf - --exclude=pi/third_party pi protocol LICENSE-GPL3 LICENSE-MIT |
    tar -C "$SRCDIR" -xf -
mkdir -p "$SRCDIR/pi/third_party"
cp "$W/pi/third_party/$TARBALL" "$SRCDIR/pi/third_party/$TARBALL"
cp "$W/pi/third_party/$PICO_TARBALL" "$SRCDIR/pi/third_party/$PICO_TARBALL"
tar -C "$W/srcpkg" -czf "$OUT/joshua-pi-$V-src.tar.gz" "joshua-pi-$V-src"

echo "build-release: smoke test"
printf 'espeak_data = %s\npico_data = %s\n' "$DD" "$STAGE/pico" > /tmp/j.conf
rm -f /tmp/j.sock
"$STAGE/joshuad" -f -s /tmp/j.sock -c /tmp/j.conf > /tmp/joshuad.log 2>&1 &
DPID=$!
n=0
# The socket exists from bind; "listening" is logged once the worker threads run.
while ! grep -q "listening on" /tmp/joshuad.log && kill -0 "$DPID" 2>/dev/null &&
    [ $n -lt 300 ]; do
    sleep 1
    n=$((n + 1))
done
GOT=$(JOSHUA_SOCK=/tmp/j.sock "$STAGE/joshua" version 2>&1) || true
PICO=$(JOSHUA_SOCK=/tmp/j.sock "$STAGE/joshua" voices -e pico 2>&1) || true
kill -TERM "$DPID" 2>/dev/null || true
wait "$DPID" 2>/dev/null || true
echo "  daemon log:"
sed 's/^/    /' /tmp/joshuad.log
echo "  joshua version: $GOT"
echo "  joshua voices -e pico: $PICO"
# The daemon field is what HELLO carries: major.minor.
WANT="joshua $V daemon $(echo "$V" | cut -d. -f1-2) proto 2"
[ "$GOT" = "$WANT" ] || fail "smoke test: expected '$WANT'"
[ "$PICO" = en-GB ] || fail "smoke test: expected Pico voice en-GB, got '$PICO'"
if grep -q "no usable data\|failed to start" /tmp/joshuad.log; then
    fail "smoke test: daemon reported a start failure"
fi
echo "build-release: smoke test passed"
ls -l "$OUT/joshua-pi-$V.zip" "$OUT/joshua-pi-$V-src.tar.gz" "$OUT/JSPI"
