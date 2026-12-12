#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Installs Joshua (joshuad, joshua, voice data, Pico data, service) on AlpineNext.
# Usage: install.sh [--root DIR] [--persist DIR2] [--result FILE] [--no-start]
#   --root DIR      install under DIR (default /)
#   --persist DIR2  also install into DIR2 (the SD card tree); when DIR/media/root-ro
#                   is a mount point it is used without this option
#   --result FILE   one-line result file (default /ram/joshua-install.result)
#   --no-start      do not stop or start the service
# Rewrites files in place so the overlay can go back to read-only. Idempotent.
set -eu

ROOT=/
PERSIST=
RESULT=/ram/joshua-install.result
START=1
R=
VERSION=unknown
STEP="parse arguments"
REMOUNT=
RW_DIR=

# --result is read first, so an argument error is reported in it too.
prev=
for a in "$@"; do
    [ "$prev" != --result ] || RESULT=$a
    prev=$a
done

write_result() {
    mkdir -p "$(dirname "$RESULT")" 2>/dev/null || true
    printf '%s\n' "$1" > "$RESULT" 2>/dev/null || true
}

leave_card() {
    sync
    mount -o remount,ro "$RW_DIR" 2>/dev/null && return 0
    echo 2 > "$R/proc/sys/vm/drop_caches"
    mount -o remount,ro "$RW_DIR"
}

finish() {
    rc=$?
    set +e
    trap - EXIT
    if [ -n "$REMOUNT" ]; then
        if ! leave_card && [ $rc -eq 0 ]; then
            rc=1
            STEP="remount read-only $RW_DIR"
        fi
    fi
    if [ $rc -eq 0 ]; then
        write_result "OK $VERSION"
    else
        write_result "FAIL $STEP"
    fi
    exit $rc
}
trap finish EXIT

usage() {
    echo "usage: install.sh [--root DIR] [--persist DIR2] [--result FILE] [--no-start]" >&2
    exit 2
}

while [ $# -gt 0 ]; do
    case $1 in
    --root) [ $# -ge 2 ] || usage; ROOT=$2; shift 2 ;;
    --persist) [ $# -ge 2 ] || usage; PERSIST=$2; shift 2 ;;
    --result) [ $# -ge 2 ] || usage; RESULT=$2; shift 2 ;;
    --no-start) START=0; shift ;;
    *) usage ;;
    esac
done

case $ROOT in
/*) ;;
*) STEP="--root must be an absolute path"; echo "install.sh: $STEP" >&2; exit 2 ;;
esac
R=$ROOT
while [ "${R%/}" != "$R" ]; do R=${R%/}; done   # R is empty for the real root

PAY=$(cd "$(dirname "$0")" && pwd)
CARD=$R/media/root-ro
SHARE=usr/local/share/joshua
STEP="start"

in_mounts() {
    [ -r "$R/proc/mounts" ] && grep -q " $1 " "$R/proc/mounts"
}

add_to() {
    T=$1
    STEP="create directories under ${T:-/}"
    mkdir -p "$T/opt/nextpi/bin" "$T/usr/local/bin" "$T/etc/init.d" \
        "$T/etc/runlevels/default" "$T/$SHARE/espeak-ng-data" "$T/$SHARE/roms" "$T/$SHARE/pico"
    STEP="copy binaries to ${T:-/}"
    cp "$PAY/joshua" "$T/opt/nextpi/bin/joshua"
    chmod 755 "$T/opt/nextpi/bin/joshua"
    cp "$PAY/joshuad" "$T/usr/local/bin/joshuad"
    chmod 755 "$T/usr/local/bin/joshuad"
    STEP="copy service to ${T:-/}"
    cp "$PAY/joshuad.initd" "$T/etc/init.d/joshuad"
    chmod 755 "$T/etc/init.d/joshuad"
    # OpenRC restores a saved dependency cache at boot and rebuilds it only when
    # a service file is newer. The Pi has no clock chip, so its clock can be
    # behind the cache: the file is dated just after the cache.
    if [ -f "$T/var/cache/rc/deptree" ]; then
        STEP="date service file under ${T:-/}"
        dep=$(stat -c %Y "$T/var/cache/rc/deptree")
        touch -d "@$((dep + 1))" "$T/etc/init.d/joshuad"
    fi
    [ -L "$T/etc/runlevels/default/joshuad" ] ||
        ln -s /etc/init.d/joshuad "$T/etc/runlevels/default/joshuad"
    STEP="copy config to ${T:-/}"
    if [ ! -f "$T/etc/joshua.conf" ]; then
        cp "$PAY/joshua.conf" "$T/etc/joshua.conf"
        chmod 644 "$T/etc/joshua.conf"
    fi
    STEP="copy voice data to ${T:-/}"
    cp -R "$PAY/espeak-ng-data/." "$T/$SHARE/espeak-ng-data/"
    STEP="copy Pico data to ${T:-/}"
    cp -R "$PAY/pico/." "$T/$SHARE/pico/"
    STEP="copy scripts to ${T:-/}"
    for f in next.sh uninstall.sh; do
        cp "$PAY/$f" "$T/$SHARE/$f"
        chmod 755 "$T/$SHARE/$f"
    done
}

STEP="read VERSION"
VERSION=$(head -n 1 "$PAY/VERSION")
[ -n "$VERSION" ] || { STEP="empty VERSION"; exit 1; }

STEP="check package contents"
for f in joshua joshuad joshuad.initd joshua.conf espeak-ng-data pico next.sh uninstall.sh; do
    [ -e "$PAY/$f" ] || { STEP="package is missing $f"; exit 1; }
done

if [ -z "$PERSIST" ] && in_mounts "$CARD"; then
    PERSIST=$CARD
fi

if [ "$START" = 1 ] && [ -z "$R" ] && command -v rc-service >/dev/null 2>&1; then
    STEP="stop joshuad"
    rc-service joshuad stop >/dev/null 2>&1 || true
fi

if [ -n "$PERSIST" ]; then
    if in_mounts "$PERSIST"; then
        echo "Writing to $PERSIST"
        STEP="remount $PERSIST read-write"
        mount -o remount,rw "$PERSIST"
        REMOUNT=1
        RW_DIR=$PERSIST
    fi
    add_to "$PERSIST"
fi
echo "Writing to $ROOT"
add_to "$R"
sync

if [ -n "$REMOUNT" ]; then
    STEP="remount $RW_DIR read-only"
    leave_card
    REMOUNT=
fi

if [ "$START" = 1 ] && [ -z "$R" ]; then
    STEP="start joshuad"
    rc-service joshuad restart
    STEP="daemon did not start"
    tries=10
    until /opt/nextpi/bin/joshua version >/dev/null 2>&1; do
        [ $tries -gt 0 ] || exit 1
        tries=$((tries - 1))
        sleep 1
    done
fi
echo "Joshua $VERSION is installed."
