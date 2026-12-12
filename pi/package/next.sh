#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Pi side of install.bas, update.bas and uninstall.bas on the Next: does the work
# and writes a report the BASIC program prints.
# Usage: next.sh install|update [--root DIR] [--in DIR] [--pico DIR] [--talkie DIR] [--report FILE]
#        next.sh uninstall [--root DIR] [--report FILE] [--purge]
#   --root DIR     work under DIR (default /)
#   --in DIR       ROM files named 0, 1, 2 ... (default <root>/ram/jin)
#   --pico DIR     Pico language files named 0, 1, 2 ... (default <root>/ram/jpico)
#   --talkie DIR   Talkie files DIR/<n>/<SHORT NAME>, n = 0, 1 ... (default <root>/ram/jtalk)
#   --report FILE  report file (default <root>/ram/joshua.rep)
# Report, one record per line:
#   OK <version> | FAIL <reason>   first line, at most 31 characters; a longer reason
#                                  goes on at a word break in one T line
#   T <text>                       a line to print, text at most 31 characters, at most 7
#                                  (ROMs, Pico and Talkie lines share them)
#   R <n> <text>                   result for ROM file n, text at most 17 characters, at most 8
#   END                            last line
# Always exits 0 once a report is written.
set -u

MODE=${1:-}
[ $# -gt 0 ] && shift
ROOT=/
ROOTSET=0
IN=
PIN=
TIN=
REPORT=
PURGE=0

usage() {
    echo "usage: next.sh install|update|uninstall [--root DIR] [--in DIR] [--pico DIR] [--talkie DIR] [--report FILE] [--purge]" >&2
    exit 2
}

while [ $# -gt 0 ]; do
    case $1 in
    --root) [ $# -ge 2 ] || usage; ROOT=$2; ROOTSET=1; shift 2 ;;
    --in) [ $# -ge 2 ] || usage; IN=$2; shift 2 ;;
    --pico) [ $# -ge 2 ] || usage; PIN=$2; shift 2 ;;
    --talkie) [ $# -ge 2 ] || usage; TIN=$2; shift 2 ;;
    --report) [ $# -ge 2 ] || usage; REPORT=$2; shift 2 ;;
    --purge) PURGE=1; shift ;;
    *) usage ;;
    esac
done
case $MODE in install | update | uninstall) ;; *) usage ;; esac
case $ROOT in /*) ;; *) usage ;; esac

R=$ROOT
while [ "${R%/}" != "$R" ]; do R=${R%/}; done   # R is empty for the real root
[ -n "$IN" ] || IN=$R/ram/jin
[ -n "$PIN" ] || PIN=$R/ram/jpico
[ -n "$TIN" ] || TIN=$R/ram/jtalk
[ -n "$REPORT" ] || REPORT=$R/ram/joshua.rep
HERE=$(cd "$(dirname "$0")" && pwd)
J=$R/opt/nextpi/bin/joshua
MAXT=7        # with 8 R lines the report fits the Next's 22 screen rows
MAXR=8
MAXP=12
PICO_T=2      # T lines kept back from the ROM names for the Pico lines
TALK_T=2      # and for the Talkie lines

FIRST=
TL=
NT=0
RL=

cut31() { printf '%s' "$1" | cut -c1-31; }

add_t() {
    [ "$NT" -lt "$MAXT" ] || return 0
    TL="$TL$(printf 'T %s' "$(cut31 "$1")")
"
    NT=$((NT + 1))
}

emit() {
    mkdir -p "$(dirname "$REPORT")" 2>/dev/null
    first=$FIRST
    rest=
    if [ ${#first} -gt 31 ]; then
        first=$(cut31 "$FIRST")
        rest=${FIRST#"$first"}
        case $rest in
        " "*) ;;
        *) case $first in *" "*" "*) first=${first% *}; rest=${FIRST#"$first"} ;; esac ;;
        esac
        rest=${rest# }
    fi
    {
        printf '%s\n' "$first"
        [ -z "$rest" ] || printf 'T %s\n' "$(cut31 "$rest")"
        printf '%s' "$TL"
        printf '%s' "$RL"
        echo END
    } > "$REPORT.tmp"
    mv "$REPORT.tmp" "$REPORT"
}

# T lines "<label>: <names>" of at most 31 characters, at most <left> of them,
# "<label>: none" when there are no names.
# Usage: name_lines LABEL LEFT NAMES
name_lines() {
    label=$1
    left=$2
    names=$3
    [ "$left" -gt 0 ] || return 0
    if [ -z "$names" ]; then
        add_t "$label: none"
        return 0
    fi
    line="$label:"
    used=0
    more=0
    for n in $names; do
        if [ "$more" = 1 ]; then continue; fi
        cand="$line $n"
        if [ ${#cand} -le 31 ]; then
            line=$cand
        elif [ $((used + 1)) -lt "$left" ]; then
            add_t "$line"
            used=$((used + 1))
            line=" $n"
        else
            more=1
        fi
    done
    if [ "$more" = 1 ]; then
        while [ ${#line} -gt 27 ]; do line=${line% *}; done
        line="$line ..."
    fi
    add_t "$line"
}

do_install() {
    had=0
    was=
    if [ -f "$J" ]; then
        had=1
        was=$("$J" version 2>/dev/null | awk 'NR == 1 && $1 == "joshua" { print $2 }')
        [ -n "$was" ] || was=unknown
    fi
    if [ "$MODE" = update ] && [ "$had" = 0 ]; then
        FIRST="FAIL Joshua is not installed"
        emit
        return 0
    fi

    res=
    if [ -f "$HERE/install.sh" ]; then
        if [ "$ROOTSET" = 1 ]; then
            sh "$HERE/install.sh" --result "$REPORT.inst" --root "$ROOT" --no-start
        else
            sh "$HERE/install.sh" --result "$REPORT.inst"
        fi
        res=$(head -n 1 "$REPORT.inst" 2>/dev/null)
        rm -f "$REPORT.inst"
    fi
    case $res in
    "OK "*) ver=${res#OK } ;;
    "FAIL "*) FIRST=$res; emit; return 0 ;;
    *) FIRST="FAIL install.sh gave no result"; emit; return 0 ;;
    esac

    n=0
    while [ "$n" -lt "$MAXR" ] && [ -e "$IN/$n" ]; do
        if [ ! -s "$IN/$n" ]; then
            text="nothing arrived"
        else
            out=$("$J" rom install "$IN/$n" 2>&1)
            rc=$?
            echo "rom $n: $out"
            case $out in
            "installed "*) [ "$rc" = 0 ] && text="installed $(printf '%s' "$out" | awk 'NR == 1 { sub(/;$/, "", $2); print $2 }')" || text="failed, see log" ;;
            *"not a known ROM"*) text="not a known ROM" ;;
            *) text="failed, see log" ;;
            esac
        fi
        RL="$RL$(printf 'R %s %s' "$n" "$(printf '%s' "$text" | cut -c1-17)")
"
        n=$((n + 1))
    done

    unused=0
    plangs=       # language of each Pico file installed
    n=0
    while [ "$n" -lt "$MAXP" ] && [ -e "$PIN/$n" ]; do
        if [ ! -s "$PIN/$n" ]; then
            echo "pico $n: nothing arrived"
            unused=$((unused + 1))
        else
            out=$("$J" pico install "$PIN/$n" 2>&1)
            rc=$?
            echo "pico $n: $out"
            if [ "$rc" = 0 ]; then
                plangs="$plangs $(printf '%s' "$out" | awk 'NR == 1 { split($2, a, "_"); print a[1] }')"
            else
                unused=$((unused + 1))
            fi
        fi
        n=$((n + 1))
    done

    tunused=0
    tnames=       # vocabulary of each Talkie file installed
    n=0
    while [ "$n" -le "$MAXP" ] && [ -d "$TIN/$n" ]; do
        for f in "$TIN/$n"/*; do
            [ -f "$f" ] || continue
            if [ ! -s "$f" ]; then
                echo "talkie $n: nothing arrived"
                tunused=$((tunused + 1))
                continue
            fi
            out=$("$J" vocab install "$f" 2>&1)
            rc=$?
            echo "talkie $n: $out"
            v=
            [ "$rc" != 0 ] || v=$(printf '%s' "$out" | awk 'NR == 1 && $1 == "installed" { print $2 }')
            if [ -n "$v" ]; then
                case " $tnames " in *" $v "*) ;; *) tnames="$tnames $v" ;; esac
            else
                tunused=$((tunused + 1))
            fi
        done
        n=$((n + 1))
    done
    tlines=0
    [ -z "$tnames" ] || tlines=1
    [ "$tunused" = 0 ] || tlines=$((tlines + 1))

    FIRST="OK $ver"
    add_t "Joshua $ver installed"
    [ "$had" = 0 ] || add_t "was $was"
    name_lines ROMs $((MAXT - NT - PICO_T - TALK_T)) \
        "$("$J" rom list 2>/dev/null | awk '$2 == "installed" { print $1 }')"
    picos=$("$J" voices -e pico 2>/dev/null) || picos=
    for l in $plangs; do
        # A file whose language is not held lacks the other file of its pair.
        case " $(echo $picos) " in *" $l "*) ;; *) unused=$((unused + 1)) ;; esac
    done
    left=$((MAXT - NT - tlines))
    [ "$unused" = 0 ] || left=$((left - 1))
    name_lines Pico "$left" "$picos"
    case $unused in
    0) ;;
    1) add_t "Pico: 1 file not used" ;;
    *) add_t "Pico: $unused files not used" ;;
    esac
    [ -z "$tnames" ] || name_lines Talkie 1 "$tnames"
    case $tunused in
    0) ;;
    1) add_t "Talkie: 1 file not used" ;;
    *) add_t "Talkie: $tunused files not used" ;;
    esac
    emit
}

do_uninstall() {
    # Runs from a copy in /ram: the installed copy is among the files removed.
    if [ "$HERE" != "$R/ram/jun" ]; then
        rm -rf "$R/ram/jun"
        if mkdir -p "$R/ram/jun" && cp "$HERE/next.sh" "$HERE/uninstall.sh" "$R/ram/jun/"; then
            set -- uninstall --report "$REPORT"
            [ "$ROOTSET" = 0 ] || set -- "$@" --root "$ROOT"
            [ "$PURGE" = 0 ] || set -- "$@" --purge
            exec sh "$R/ram/jun/next.sh" "$@"
        fi
        rm -rf "$R/ram/jun"
        FIRST="FAIL uninstall failed, see log"
        emit
        return 0
    fi

    rm -rf "$IN" "$PIN" "$TIN" "$R/ram/jpkg.zip"      # left by an install that stopped early
    had=0
    [ ! -f "$J" ] || had=1
    if [ "$had" = 0 ] && [ "$PURGE" = 0 ]; then
        FIRST="FAIL Joshua is not installed"
        emit
        return 0
    fi
    set --
    [ "$ROOTSET" = 0 ] || set -- --root "$ROOT" --no-stop
    [ "$PURGE" = 0 ] || set -- "$@" --purge
    if sh "$HERE/uninstall.sh" "$@"; then
        FIRST="OK removed"
        if [ "$had" = 1 ]; then add_t "Joshua is removed"; else add_t "Leftovers removed"; fi
        if [ "$PURGE" = 1 ]; then add_t "Speech data, settings removed"; else add_t "Speech data, settings kept"; fi
    else
        FIRST="FAIL uninstall failed, see log"
    fi
    emit
}

rm -f "$REPORT" "$REPORT.tmp"
case $MODE in
install | update)
    do_install
    rm -rf "$IN" "$PIN" "$TIN"
    rm -f "$R/ram/jpkg.zip"
    ;;
uninstall)
    do_uninstall
    rm -rf "$R/ram/jun"
    ;;
esac
exit 0
