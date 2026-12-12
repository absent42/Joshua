#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Removes what install.sh installed. Keeps /usr/local/share/joshua/roms, pico and vocab, next.sh
# and uninstall.sh beside it, /etc/joshua.conf and /run/joshuad.log unless --purge
# is given.
# Usage: uninstall.sh [--root DIR] [--persist DIR2] [--no-stop] [--purge]
set -eu

ROOT=/
PERSIST=
STOP=1
PURGE=0

usage() {
    echo "usage: uninstall.sh [--root DIR] [--persist DIR2] [--no-stop] [--purge]" >&2
    exit 2
}

while [ $# -gt 0 ]; do
    case $1 in
    --root) [ $# -ge 2 ] || usage; ROOT=$2; shift 2 ;;
    --persist) [ $# -ge 2 ] || usage; PERSIST=$2; shift 2 ;;
    --no-stop) STOP=0; shift ;;
    --purge) PURGE=1; shift ;;
    *) usage ;;
    esac
done

case $ROOT in
/*) ;;
*) echo "uninstall.sh: --root must be an absolute path" >&2; exit 2 ;;
esac
R=$ROOT
while [ "${R%/}" != "$R" ]; do R=${R%/}; done   # R is empty for the real root

CARD=$R/media/root-ro
SHARE=usr/local/share/joshua
RW_DIR=

in_mounts() {
    [ -r "$R/proc/mounts" ] && grep -q " $1 " "$R/proc/mounts"
}

leave_card() {
    sync
    mount -o remount,ro "$RW_DIR" 2>/dev/null && return 0
    echo 2 > "$R/proc/sys/vm/drop_caches"
    mount -o remount,ro "$RW_DIR"
}

remove_from() {
    T=$1
    rm -f "$T/opt/nextpi/bin/joshua" "$T/usr/local/bin/joshuad" \
        "$T/etc/init.d/joshuad" "$T/etc/runlevels/default/joshuad"
    rm -rf "$T/$SHARE/espeak-ng-data"
    if [ "$PURGE" = 1 ]; then
        rm -f "$T/etc/joshua.conf" "$T/run/joshuad.log"
        rm -rf "$T/$SHARE/roms" "$T/$SHARE/pico" "$T/$SHARE/vocab"
        rm -f "$T/$SHARE/next.sh" "$T/$SHARE/uninstall.sh"
    fi
    rmdir "$T/$SHARE" 2>/dev/null || true
}

if [ -z "$PERSIST" ] && in_mounts "$CARD"; then
    PERSIST=$CARD
fi

if [ -n "$PERSIST" ] && in_mounts "$PERSIST"; then
    mount -o remount,rw "$PERSIST"
    RW_DIR=$PERSIST
    trap 'leave_card' EXIT
fi

if [ "$STOP" = 1 ] && [ -z "$R" ] && command -v rc-service >/dev/null 2>&1; then
    rc-service joshuad stop >/dev/null 2>&1 || true
fi

# The running system first: in read-only mode it is an overlay over the card.
remove_from "$R"
if [ -n "$PERSIST" ]; then
    remove_from "$PERSIST"
fi
sync
if [ -n "$RW_DIR" ]; then
    trap - EXIT
    if ! leave_card; then
        echo "uninstall.sh: files removed, but $RW_DIR is not back to read-only" >&2
        exit 1
    fi
fi
echo "Joshua is removed."
