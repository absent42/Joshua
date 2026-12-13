#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Pi side of the board run. Run on the Pi as root, one section at a time:
#   sh pi.sh install VERSION | b1 | b2 | tone | audio | sp | tms | words [voice] |
#            roms | romtime | romlist | off | boot | link |
#            gone SECS | speech SECS | watch SECS SIZE | pico MD5 LANGS FILES |
#            talkie DMD5 CMD5 | vocab | mark | pieces N | stream FILE | kept | purged |
#            speed WANT | console | daemon stop|start | reboot
# Prints one line per check: "PASS name", "FAIL name: detail" or "INFO name: value".
J=/opt/nextpi/bin/joshua
LOG=/run/joshuad.log
PCM=/proc/asound/card0/pcm0p/sub0/status

pass() { echo "PASS $1"; }
fail() { echo "FAIL $1: $2"; }
info() { echo "INFO $1: $2"; }
# check NAME GOT WANT
check() {
    if [ "$2" = "$3" ]; then pass "$1"; else fail "$1" "got '$2', want '$3'"; fi
}
# check_shape NAME GOT version|ok: any release version; only install checks the exact one
check_shape() {
    case $3 in
    version) re='^joshua [0-9]+\.[0-9]+(\.[0-9]+)? daemon [0-9]+\.[0-9]+ proto 2$' ;;
    *) re='^OK [0-9]+\.[0-9]+(\.[0-9]+)?$' ;;
    esac
    if [ "$(printf '%s\n' "$2" | wc -l)" -eq 1 ] && printf '%s\n' "$2" | grep -Eq "$re"; then
        pass "$1"
    else
        fail "$1" "got '$2'"
    fi
}
up() { awk '{print $1}' /proc/uptime; }
mode() {
    if grep -q root-ro /proc/mounts; then echo read-only; else echo read-write; fi
}
secs() { awk -v a="$1" -v b="$2" 'BEGIN { printf "%.2f", b - a }'; }

# s_install VERSION: the release version installed; HELLO gives the daemon's major.minor
s_install() {
    if [ -z "$1" ]; then
        echo "usage: pi.sh install <version>" >&2
        exit 2
    fi
    V=$1
    MM=$(echo "$1" | cut -d. -f1-2)
    # the report next.sh wrote for the Next's installer
    check result "$(head -n 1 /ram/joshua.rep 2>/dev/null)" "OK $V"
    check installed "$(sed -n 2p /ram/joshua.rep 2>/dev/null)" "T Joshua $V installed"
    check version "$($J version 2>&1)" "joshua $V daemon $MM proto 2"
    info cpu "$(grep -m1 'model name' /proc/cpuinfo | sed 's/.*: //')"
    M=$(mode)
    info mode "$M"
    for f in /usr/local/bin/joshuad /opt/nextpi/bin/joshua; do
        if [ -x "$f" ]; then pass "file $f"; else fail "file $f" missing; fi
        if [ "$M" = read-only ]; then
            if cmp -s "$f" "/media/root-ro$f"; then pass "card copy $f"; else fail "card copy $f" differs; fi
        fi
    done
    for f in /opt/controlpanel-cgi/cgi-bin/services /opt/controlpanel-cgi/cgi-bin/service-ctl \
        /usr/local/bin/alpine-next-setup; do
        check "AlpineNext file untouched: $f" "$(grep -c joshuad "$f" 2>/dev/null)" 0
    done
    check status "$(rc-service joshuad status 2>&1 | sed 's/^ *\* *//')" "status: started"
    check pidfile "$(cat /run/joshuad.pid 2>/dev/null)" "$(pidof joshuad)"
    # the installer's restart: before this script restarts the daemon itself
    check "listening after install" "$(grep 'listening on' $LOG | tail -n 1)" \
        "joshuad $V listening on /run/joshua.sock"
    rc-service joshuad stop >/dev/null 2>&1
    sleep 1
    check stopped "$(pidof joshuad)" ""
    rc-service joshuad start >/dev/null 2>&1
    sleep 3
    check restarted "$(cat /run/joshuad.pid 2>/dev/null)" "$(pidof joshuad)"
    check "data path" "$(grep 'espeak-ng data at' $LOG | tail -n 1)" \
        "joshuad: espeak-ng data at /usr/local/share/joshua/espeak-ng-data"
    check warnings "$(grep -c warning $LOG)" 0
    check listening "$(grep 'listening on' $LOG | tail -n 1)" "joshuad $V listening on /run/joshua.sock"
    if [ -f /ram/joshua/install.sh ]; then
        sh /ram/joshua/install.sh --bogus >/dev/null 2>&1
        check "bad option exit" "$?" 2
        check "bad option result" "$(cat /ram/joshua-install.result)" "FAIL parse arguments"
        rm -f /ram/joshua-install.result
    else
        info "bad option" "skipped, /ram/joshua is gone"
    fi
    a=$(up); sync; info "sync seconds" "$(secs "$a" "$(up)")"
}

s_boot() {
    check status "$(rc-service joshuad status 2>&1 | sed 's/^ *\* *//')" "status: started"
    check_shape version "$($J version 2>&1)" version
    info mode "$(mode)"
    info "console speed" "$(stty -F /dev/ttyAMA0 speed 2>/dev/null)"
}

s_b1() {
    if [ -f /ram/joshua-b1.log ]; then info b1 "$(cat /ram/joshua-b1.log)"; else fail b1 "no /ram/joshua-b1.log"; fi
    s_boot
}

s_b2() {
    if [ -f /ram/joshua-b2.log ]; then info b2 "$(cat /ram/joshua-b2.log)"; else fail b2 "no /ram/joshua-b2.log"; fi
    check "kill 0x15" "$(cd /ram && echo k21*)" "k21b"
    check "kill 0x03" "$(cd /ram && echo k3*)" "k3b"
    check "cts hold kept bytes" "$(cd /ram && echo c0*)" "c0"
    check "buffer reset dropped bytes" "$(cd /ram && echo c1*)" "c1*"
    check "link processes" "$(ps | grep -c '[j]oshua link')" 0
    check "gpio 17" "$(gpioinfo -c gpiochip0 17 | awk '{print $NF}')" input
    check_shape "daemon up" "$($J version 2>&1)" version
}

s_tone() {
    setsid play -q -n synth 60 sine 440 </dev/null >/dev/null 2>&1 &
    sleep 2
    check "busy while a tone plays" "$($J say mixing test 2>&1)" "ERROR:250 audio device busy"
    info tone "playing for 60 s"
}

s_audio() {
    info card "$(aplay -l | grep '^card')"
    for w in 5 1; do
        sleep "$w"
        a=$(up)
        $J say one >/dev/null
        n=0
        while ! grep -q RUNNING $PCM; do
            n=$((n + 1))
            [ $n -gt 400 ] && break
        done
        info "first audio after ${w} s idle, seconds" "$(secs "$a" "$(up)")"
        sleep 2
    done
    sed -i 's/^device = .*/device = plughw:0,0/' /etc/joshua.conf
    rc-service joshuad restart >/dev/null 2>&1
    sleep 3
    check "named device" "$($J say plug hardware test 2>&1 | cut -c1-2)" OK
    sleep 3
    check "no open error" "$(grep -c 'alsa open' $LOG)" 0
    sed -i 's/^device = .*/device = default/' /etc/joshua.conf
    rc-service joshuad restart >/dev/null 2>&1
    sleep 3
    check "device restored" "$(grep ^device /etc/joshua.conf)" "device = default"
    T="$(yes Joshua is reading a long sentence aloud for the test | head -n 10 | tr '\n' ' ')"
    $J say "$T" >/dev/null
    info "cpu while speaking" "$(top -b -n 2 -d 10 | grep 'bin/[j]oshuad' | tail -n 1 | awk '{print $(NF-2)}')"
    $J stop >/dev/null 2>&1
    info "free ram KB" "$(free -k | awk '/^Mem/ {print $4}')"
    info "free space KB" "$(df -k / /ram | awk 'NR > 1 {printf "%s %s  ", $6, $4}')"
    [ "$(mode)" = read-only ] && info "card free KB" "$(df -k /media/root-ro | awk 'NR > 1 {print $4}')"
    info "installed KB" "$(du -sk /usr/local/share/joshua | awk '{print $1}')"
    info "daemon memory" "$(grep VmRSS "/proc/$(pidof joshuad)/status" | awk '{print $2, $3}')"
}

s_sp() {
    check_shape version "$($J version 2>&1)" version
    check "allophones accepted" "$($J data -e sp0256 1B072D35 2>&1 | cut -c1-2)" OK
    sleep 2
    check "code above 5C" "$($J data -e sp0256 5D 2>&1)" "ERROR:254 invalid request"
    check "text" "$($J say -e sp0256 hello 2>&1)" "ERROR:248 rom not installed"
    L=$(i=0; while [ $i -lt 400 ]; do printf 05; i=$((i + 1)); done)
    $J data -e sp0256 "$L" >/dev/null
    info "cpu while speaking" "$(top -b -n 2 -d 5 | grep 'bin/[j]oshuad' | tail -n 1 | awk '{print $(NF-2)}')"
    $J stop >/dev/null 2>&1
}

s_tms() {
    check_shape version "$($J version 2>&1)" version
    check "stream accepted" \
        "$($J data -e tms5220 413129d2c3e204c5a4480f8bd3c2225b5342750b8b6c4d09d50f 2>&1 | cut -c1-2)" OK
    sleep 2
    check "text" "$($J say -e tms5220 hello 2>&1)" "ERROR:254 invalid request"
    check "voice 5200" \
        "$($J data -e tms5220 -v 5200 413129d2c3e204c5a4480f8bd3c2225b5342750b8b6c4d09d50f 2>&1 | cut -c1-2)" OK
    sleep 2
    check "unknown voice" "$($J data -e tms5220 -v 9999 0f 2>&1)" "ERROR:254 invalid request"
    P=413129d2c3e2b4b0c8d694501d1493223d2c4e0b8b6c4d09d5413129d2c3e2b4b0c8d694501d1493223d2c4e0b8b6c4d09d5
    L=$(i=0; while [ $i -lt 20 ]; do printf %s $P; i=$((i + 1)); done)0f
    for i in 1 2 3 4; do $J data -e tms5220 "$L" >/dev/null; done
    info "cpu while speaking" "$(top -b -n 2 -d 5 | grep 'bin/[j]oshuad' | tail -n 1 | awk '{print $(NF-2)}')"
    $J stop >/dev/null 2>&1
}

# words VOICE: plays every /ram/lpc/*.lpc with that voice, 2 s apart
s_words() {
    for f in /ram/lpc/*.lpc; do
        [ -f "$f" ] || { fail words "none in /ram/lpc"; return; }
        check "$1 $(basename "$f" .lpc)" "$($J data -e tms5220 -v "$1" -f "$f" 2>&1 | cut -c1-2)" OK
        sleep 2
    done
}

RD=/usr/local/share/joshua/roms
VD=/usr/local/share/joshua/vocab
CARD=/media/root-ro

# roms: installs every file in /ram/roms and checks the store
s_roms() {
    check_shape version "$($J version 2>&1)" version
    info "list before" "$($J rom list 2>&1 | tr '\n' ';')"
    head -c 100 /dev/zero >/ram/junk.bin
    check "unknown file" "$($J rom install /ram/junk.bin 2>&1)" "not a known ROM (sizes accepted: 2048, 4096)"
    for f in /ram/roms/*; do
        [ -f "$f" ] || { fail roms "none in /ram/roms"; return; }
        check "install $(basename "$f")" "$($J rom install "$f" 2>&1 | cut -c1-10)" "installed "
    done
    check "list after" "$($J rom list 2>&1 | tr '\n' ';')" \
        "cts256a installed 4096;al2 installed 2048;012 installed 2048;currah installed 2048;"
    M=$(mode)
    info mode "$M"
    for n in cts256a al2 012 currah; do
        if [ -f "$RD/$n.rom" ]; then pass "file $n.rom"; else fail "file $n.rom" missing; fi
        if [ "$M" = read-only ]; then
            if cmp -s "$RD/$n.rom" "$CARD$RD/$n.rom"; then pass "card copy $n.rom"; else fail "card copy $n.rom" differs; fi
        fi
    done
    if [ "$M" = read-only ]; then
        check "card left read-only" "$(awk -v m=$CARD '$2 == m {print substr($4, 1, 2)}' /proc/mounts)" ro
    fi
    check "text, table" "$($J say -e sp0256 hello 2>&1 | cut -c1-2)" OK
    sleep 2
    check "text, al2" "$($J say -e sp0256 -v al2 hello 2>&1 | cut -c1-2)" OK
    sleep 2
    check "text, 012" "$($J say -e sp0256 -v 012 hello 2>&1)" "ERROR:254 invalid request"
    check "codes, 012" "$($J data -e sp0256 -v 012 06 2>&1 | cut -c1-2)" OK
    sleep 3
    check "currah string" "$($J say -e sp0256 -v currah 'he(ll)(oo)' 2>&1 | cut -c1-2)" OK
    sleep 2
    check "currah bad string" "$($J say -e sp0256 -v currah 'he(ll' 2>&1)" "ERROR:254 invalid request"
    check "unknown voice" "$($J say -e sp0256 -v nope hello 2>&1)" "ERROR:254 invalid request"
    check warnings "$(grep -c warning $LOG)" 0
}

# first_audio NAME ARGS...: seconds from the request to the PCM device running
first_audio() {
    name=$1
    shift
    sleep 5
    a=$(up)
    $J "$@" >/dev/null
    n=0
    while ! grep -q RUNNING $PCM; do
        n=$((n + 1))
        [ $n -gt 2000 ] && break
    done
    info "$name, seconds to first audio" "$(secs "$a" "$(up)")"
    sleep 2
    $J stop >/dev/null 2>&1
}

s_romtime() {
    T=$(i=0; while [ $i -lt 23 ]; do printf 'THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG. '; i=$((i + 1)); done | cut -c1-1024)
    check "text length" "${#T}" 1024
    A=$(i=0; while [ $i -lt 1024 ]; do printf A; i=$((i + 1)); done)
    a=$(up); $J rom list >/dev/null; info "rom list seconds" "$(secs "$a" "$(up)")"
    rc-service joshuad restart >/dev/null 2>&1
    sleep 3
    first_audio "table, 1 word, first text after start" say -e sp0256 one
    first_audio "espeak, 1 word" say one
    first_audio "table, 1 word" say -e sp0256 one
    first_audio "table, 1024 bytes" say -e sp0256 "$T"
    first_audio "al2, 1 word" say -e sp0256 -v al2 one
    first_audio "al2, 1024 bytes" say -e sp0256 -v al2 "$T"
    first_audio "table, 1024 letters A" say -e sp0256 "$A"
    $J say -e sp0256 -v al2 "$T" >/dev/null
    sleep 3
    $J stop >/dev/null 2>&1
    n=0
    while grep -q RUNNING $PCM; do
        n=$((n + 1))
        [ $n -gt 2000 ] && break
    done
    check "idle after stop" "$($J status 2>&1 | cut -d' ' -f1-2)" "idle used=0"
    first_audio "currah, 1 word" say -e sp0256 -v currah 'he(ll)(oo)'
    sleep 3
    L=$(i=0; while [ $i -lt 100 ]; do printf 1B072D35; i=$((i + 1)); done)
    $J data -e sp0256 -v al2 "$L" >/dev/null
    info "cpu, al2 codes" "$(top -b -n 2 -d 5 | grep 'bin/[j]oshuad' | tail -n 1 | awk '{print $(NF-2)}')"
    $J stop >/dev/null 2>&1
    sleep 2
    $J say -e sp0256 -v al2 "$T" >/dev/null
    info "cpu, al2 text" "$(top -b -n 2 -d 5 | grep 'bin/[j]oshuad' | tail -n 1 | awk '{print $(NF-2)}')"
    $J stop >/dev/null 2>&1
    sleep 2
    C=$(i=0; while [ $i -lt 40 ]; do printf 'he(ll)(oo) '; i=$((i + 1)); done)
    $J say -e sp0256 -v currah "$C" >/dev/null
    info "cpu, currah" "$(top -b -n 2 -d 5 | grep 'bin/[j]oshuad' | tail -n 1 | awk '{print $(NF-2)}')"
    $J stop >/dev/null 2>&1
    info "daemon memory" "$(grep VmRSS "/proc/$(pidof joshuad)/status" | awk '{print $2, $3}')"
}

# romlist: what the store holds, for use after a power cycle
s_romlist() {
    check_shape version "$($J version 2>&1)" version
    check list "$($J rom list 2>&1 | tr '\n' ';')" \
        "cts256a installed 4096;al2 installed 2048;012 installed 2048;currah installed 2048;"
    info mode "$(mode)"
}

# link: the joshua link processes (pid and command line) and who holds the console
s_link() {
    info "link processes" "$(links)"
    info "link count" "$(ps -o pid,args | grep -c '[j]oshua link')"
    info "console processes" "$(ps -o tty,args | awk '$1 == "204,64" {printf "%s %s %s;", $2, $3, $4}')"
    info "daemon" "$($J version 2>&1)"
    info "files in /ram made by a shell slip" "$(ls /ram | grep -v -E '^(joshua|lpc|roms|junk.bin)' | tr '\n' ' ')"
}

links() { ps -o pid,args | grep '[j]oshua link' | awk '{printf "%s:%s %s %s;", $1, $2, $3, $4}'; }

# gone SECS: seconds until no joshua link process is left, SECS at most
s_gone() {
    a=$(up)
    info "link at start" "$(links)"
    n=0
    while [ "$(ps -o args | grep -c '[j]oshua link')" != 0 ]; do
        n=$((n + 1))
        if [ "$n" -gt "$1" ]; then fail "link gone" "still there after $1 s"; return; fi
        sleep 1
    done
    info "link gone after seconds" "$(secs "$a" "$(up)")"
    info "console processes" "$(ps -o tty,args | awk '$1 == "204,64" {printf "%s %s %s;", $2, $3, $4}')"
}

# speech SECS: for SECS seconds, each change between idle and speaking with the link then
s_speech() {
    a=$(up)
    was=idle
    n=0
    info "link at start" "$(links)"
    while [ "$n" -lt "$1" ]; do
        st=$($J status 2>&1 | cut -d' ' -f1)
        if [ "$st" != "$was" ]; then
            info "$st at seconds" "$(secs "$a" "$(up)") link $(links)"
            was=$st
        fi
        n=$((n + 1))
        sleep 1
    done
    info "link at end" "$(links)"
}

# watch SECS SIZE: waits up to SECS for install.bas or update.bas to make /ram/jpico,
# then prints a line at each change of the package (no, part, or full at SIZE bytes,
# full kept once seen), /ram/jrom.bin (a file being received), the most ROM, Pico and
# Talkie files received so far (next.sh removes them as it writes the report), the
# vocabulary files written since then and the report, with seconds from then, until the
# report is there or SECS more have passed. A file sent by .p3 is there from its first
# byte. Each Talkie file gets a line with its folder, name and size as it lands in
# /ram/jtalk; with the report come the seconds from the first /ram/jname.txt to the last
# Talkie file, from the package unpacked to the report, and from the first vocabulary
# file to the report.
# Run it in the background, its output to a file:
#   nohup sh pi.sh watch 2400 1825110 </dev/null >/ram/watch.txt 2>&1 &
s_watch() {
    n=0
    while [ ! -d /ram/jpico ]; do
        n=$((n + 1))
        if [ "$n" -gt "$1" ]; then fail watch "no /ram/jpico after $1 s"; return; fi
        sleep 1
    done
    a=$(up)
    touch /ram/watch.stamp
    n=0
    last=
    seen=0
    rmax=0
    pmax=0
    pkg=no
    ts=
    te=
    tu=
    v1=
    while [ "$n" -le "$1" ]; do
        [ -z "$ts" ] && [ -f /ram/jname.txt ] && ts=$(up)
        tk=$(ls /ram/jtalk 2>/dev/null | wc -l)
        while [ "$seen" -lt "$tk" ]; do
            for f in /ram/jtalk/$seen/*; do
                [ -f "$f" ] && info "talkie file $seen" "${f##*/} $(($(wc -c <"$f")))"
            done
            seen=$((seen + 1))
            te=$(up)
        done
        vc=$(find $VD -name '*.voc' -newer /ram/watch.stamp 2>/dev/null | wc -l)
        [ -z "$v1" ] && [ "$vc" -gt 0 ] && v1=$(up)
        [ -z "$tu" ] && [ -d /ram/joshua ] && tu=$(up)
        if [ "$pkg" != full ]; then
            pkg=no
            if [ -f /ram/jpkg.zip ]; then
                pkg=part
                [ "$(wc -c < /ram/jpkg.zip)" -ge "$2" ] && pkg=full
            fi
        fi
        jrom=no
        [ -f /ram/jrom.bin ] && jrom=yes
        unz=no
        [ -d /ram/joshua ] && unz=yes
        rn=$(ls /ram/jin 2>/dev/null | wc -l)
        [ "$rn" -gt "$rmax" ] && rmax=$rn
        pn=$(ls /ram/jpico 2>/dev/null | wc -l)
        [ "$pn" -gt "$pmax" ] && pmax=$pn
        rep=no
        [ -f /ram/joshua.rep ] && rep=yes
        now="package $pkg, jrom $jrom, roms $rmax, pico $pmax, talkie $seen, vocab $vc, unpacked $unz, report $rep"
        if [ "$now" != "$last" ]; then
            info "$(secs "$a" "$(up)") s" "$now"
            last=$now
        fi
        if [ "$rep" = yes ]; then
            r=$(up)
            [ -n "$ts" ] && [ -n "$te" ] && info "talkie sends, seconds" "$(secs "$ts" "$te")"
            [ -n "$tu" ] && info "unpacked to report, seconds" "$(secs "$tu" "$r")"
            [ -n "$v1" ] && info "first vocabulary to report, seconds" "$(secs "$v1" "$r")"
            if [ -f /ram/jspi.log ]; then
                while IFS= read -r l; do info jspi "$l"; done </ram/jspi.log
            fi
            return
        fi
        n=$((n + 1))
        sleep 1
    done
    fail watch "no report after $1 s"
}

# md5sum of each Pico file at the commit pi/scripts/fetch-pico.sh fetches
pico_md5() {
    case $1 in
    de-DE_gl0_sg.bin) echo 9f143c7d101bd09c8f7c74ecc6fc79af ;;
    de-DE_ta.bin) echo ebecee91f2d87e05fe67927403080468 ;;
    en-GB_kh0_sg.bin) echo c1c2ede6a852afc9b2caeeed1c80d5ac ;;
    en-GB_ta.bin) echo b48d6772344d84bb8c1534713d88bc87 ;;
    en-US_lh0_sg.bin) echo 9ca3a4177cdc643c432bcfc3198fad45 ;;
    en-US_ta.bin) echo aa062adee87994b82d41ef209e628db6 ;;
    es-ES_ta.bin) echo 69d0acdc3f51506b58533c81b7a5c68f ;;
    es-ES_zl0_sg.bin) echo 093ef2fad5460a97f4ba318f5119afa6 ;;
    fr-FR_nk0_sg.bin) echo 2f08587e79200e95210b05e75b7c1c1e ;;
    fr-FR_ta.bin) echo 30269c43b1a67bc499f300c2c68ca343 ;;
    it-IT_cm0_sg.bin) echo 29291a92aa9982edbb9378debd4de736 ;;
    it-IT_ta.bin) echo 0b6ced13514c37de3d45d1e6ac6bc1a9 ;;
    *) echo unknown ;;
    esac
}

# pico MD5 LANGS FILES: the Pico state after install.bas or update.bas. MD5 is the md5sum
# of joshuad in the package, LANGS the languages joshua voices -e pico lists, joined by
# commas, FILES the number of "pico N: installed" lines next.sh wrote.
s_pico() {
    check_shape report "$(head -n 1 /ram/joshua.rep 2>/dev/null)" ok
    check_shape version "$($J version 2>&1)" version
    check "daemon is the package's" "$(md5sum /usr/local/bin/joshuad | cut -d' ' -f1)" "$1"
    check voices "$($J voices -e pico 2>&1 | tr '\n' ',' | sed 's/,$//')" "$2"
    check "files installed" "$(grep -c '^pico [0-9]*: installed' /ram/joshua.log)" "$3"
    P=/usr/local/share/joshua/pico
    info "pico files" "$(ls $P | tr '\n' ' ')"
    for f in "$P"/*; do
        check "md5 ${f##*/}" "$(md5sum "$f" | cut -d' ' -f1)" "$(pico_md5 "${f##*/}")"
    done
    M=$(mode)
    info mode "$M"
    if [ "$M" = read-only ]; then
        check "card daemon" "$(md5sum $CARD/usr/local/bin/joshuad | cut -d' ' -f1)" "$1"
        check "card pico files" "$(ls $CARD$P | tr '\n' ' ')" "$(ls $P | tr '\n' ' ')"
    fi
    check "data path" "$(grep 'svox-pico data at' $LOG | tail -n 1)" "joshuad: svox-pico data at $P"
    check "pico start failures" "$(grep -c 'svox-pico: cannot start' $LOG)" 0
    check "engine 1 failures" "$(grep -c 'engine 1 failed' $LOG)" 0
    info "daemon memory" "$(grep VmRSS "/proc/$(pidof joshuad)/status" | awk '{print $2, $3}')"
    D=/
    [ "$M" = read-only ] && D=$CARD
    info "card free" "$(df -k $D | awk 'NR == 2 {print $4}') KB"
}

TALKIE_N="acorn 165;clock 35;diner 1;large 403;male 206;ti99 360;"
VOCABS="acorn 5220 165;clock 5220 35;diner 5220 1;large 5220 403;male 5220 206;ti99 5220 360;"
REFUSED="HCSR04.H HCSR04.HPP USDIST~1.INO VOLTME~1.INO "

# talkie DMD5 CMD5: after install.bas with the roms\tms files in talkie. DMD5 and CMD5 are
# the md5sums of joshuad and joshua in the package. Report lines, the Talkie lines of
# /ram/joshua.log, each refused file's short name from /ram/jtalk/<n>/<name>.
s_talkie() {
    R=/ram/joshua.rep
    G=/ram/joshua.log
    check_shape report "$(head -n 1 $R 2>/dev/null)" ok
    check_shape version "$($J version 2>&1)" version
    check "daemon is the package's" "$(md5sum /usr/local/bin/joshuad | cut -d' ' -f1)" "$1"
    check "client is the package's" "$(md5sum $J | cut -d' ' -f1)" "$2"
    L=$(grep '^T Talkie: ' $R | grep -v ' files* not used$')
    info "talkie line" "${L#T }"
    check "talkie line: three names, then ..." "$(printf '%s' "$L" | awk '{print NF - 3, $NF}')" "3 ..."
    check "talkie line names" "$(printf '%s' "$L" | awk '{for (i = 3; i < NF; i++) if (index(" acorn clock diner large male ti99 ", " " $i " ") == 0) print $i}')" ""
    check "talkie not used line" "$(grep -c '^T Talkie: 4 files not used$' $R)" 1
    check "talkie lines in the log" "$(grep -c '^talkie [0-9]*: ' $G)" 10
    check "talkie installed" "$(grep '^talkie [0-9]*: installed ' $G | awk '{print $4, $5}' | sort | tr '\n' ';')" "$TALKIE_N"
    check "talkie refused, short names" "$(grep '^talkie [0-9]*: no words in /ram/jtalk/' $G |
        sed 's|^talkie \([0-9]*\): no words in /ram/jtalk/\([0-9]*\)/\(.*\): it holds no LPC arrays$|\1 \2 \3|' |
        awk '$1 == $2 {print toupper($3)}' | sort | tr '\n' ' ')" "$REFUSED"
    check "talkie folder removed" "$(ls -d /ram/jtalk /ram/jtnew /ram/jname.txt 2>/dev/null)" ""
}

# said ARGS...: the first two characters of joshua data -e tms5220 ARGS, then a stop
said() {
    r=$($J data -e tms5220 "$@" 2>&1 | cut -c1-2)
    $J stop >/dev/null 2>&1
    echo "$r"
}

# vocab: the vocabularies from the roms\tms files, their card copies, and the names the
# board run speaks, each accepted and stopped at once
s_vocab() {
    check_shape version "$($J version 2>&1)" version
    M=$(mode)
    info mode "$M"
    check "tms_vocab unset" "$(grep -c '^ *tms_vocab' /etc/joshua.conf)" 0
    check list "$($J vocab list 2>&1 | tr '\n' ';')" "$VOCABS"
    check voices "$($J voices -e tms5220 2>&1 | tr '\n' ',' | sed 's/,$//')" "5220,5200,acorn,clock,diner,large,male,ti99"
    check "words diner" "$($J vocab words diner 2>&1)" DINER
    for v in acorn clock diner large male ti99; do
        if [ -f "$VD/$v.voc" ]; then pass "file $v.voc"; else fail "file $v.voc" missing; fi
        if [ "$M" = read-only ]; then
            if cmp -s "$VD/$v.voc" "$CARD$VD/$v.voc"; then pass "card copy $v.voc"; else fail "card copy $v.voc" differs; fi
        fi
    done
    check "damaged vocabularies" "$(grep -c 'is damaged' $LOG)" 0
    check "acorn sentence" "$(said -v acorn -a PLEASE PRESS THE KEY AGAIN)" OK
    check "borrowed word" "$(said -v acorn -a PLEASE ti99/HELLO)" OK
    check "diner by name" "$(said -v diner -a DINER)" OK
    check "demo acorn" "$(said -v acorn -a please press the key again)" OK
    check "demo ti99" "$(said -v ti99 -a hello how are you)" OK
    check "demo large" "$(said -v large -a ready check the fuel and the engine)" OK
    for c in 5220 5200; do
        check "$c acorn" "$(said -v $c -a acorn/PLEASE acorn/PRESS acorn/THE acorn/KEY acorn/AGAIN)" OK
        check "$c clock" "$(said -v $c -a clock/THE clock/TIME clock/IS clock/TEN clock/OCLOCK)" OK
        check "$c large" "$(said -v $c -a large/WARNING large/DANGER large/STOP)" OK
        check "$c male" "$(said -v $c -a male/READY male/SET male/GO)" OK
        check "$c ti99" "$(said -v $c -a ti99/HELLO ti99/HOW ti99/ARE ti99/YOU)" OK
        check "$c diner" "$(said -v $c -a diner/DINER)" OK
    done
    check "bare name, no vocabulary" "$($J data -e tms5220 -a HELLO 2>&1)" "ERROR:254 invalid request"
    check "unknown word" "$($J data -e tms5220 -v acorn -a NOSUCHWORD 2>&1)" "ERROR:254 invalid request"
    check "unknown vocabulary" "$($J data -e tms5220 -v nosuch -a HELLO 2>&1)" "ERROR:254 invalid request"
    info "daemon memory" "$(grep VmRSS "/proc/$(pidof joshuad)/status" | awk '{print $2, $3}')"
}

done_count() { $J status 2>&1 | sed -n 's/.* done=\([0-9]*\).*/\1/p'; }

# idle SECS: waits until nothing is playing or queued, SECS at most
idle() {
    n=0
    while [ "$($J status 2>&1 | cut -d' ' -f1)" != idle ]; do
        n=$((n + 1))
        [ "$n" -gt "$1" ] && return 1
        sleep 1
    done
    return 0
}

# mark: the done counter and the log's length now, for pieces
s_mark() {
    d=$(done_count)
    echo "$d $(wc -l <$LOG)" >/ram/pi-mark
    check "done counter read" "${d:+yes}" yes
}

# pieces N: once idle, N jobs done since mark and no piece left unplayed
s_pieces() {
    [ -f /ram/pi-mark ] || { fail pieces "no /ram/pi-mark: run pi.sh mark first"; return; }
    read -r d0 l0 </ram/pi-mark
    idle 300 || fail idle "still speaking after 300 s"
    check "jobs done since mark" "$((($(done_count) - d0 + 256) % 256))" "$1"
    check "pieces not played" "$(tail -n +$((l0 + 1)) $LOG | grep -c 'piece not played')" 0
}

# stream FILE: plays FILE with joshua data -f on the 5220: over 1024 bytes it goes as pieces
# of up to 1023 bytes. Each piece is a job: the done counter moves by the number of pieces.
s_stream() {
    [ -f "$1" ] || { fail stream "no $1"; return; }
    s=$(($(wc -c <"$1")))
    p=1
    [ "$s" -gt 1024 ] && p=$(((s + 1022) / 1023))
    info size "$s"
    info pieces "$p"
    idle 30 || fail idle "still speaking after 30 s"
    d0=$(done_count)
    l0=$(wc -l <$LOG)
    a=$(up)
    check sent "$($J data -e tms5220 -v 5220 -f "$1" 2>&1 | cut -c1-2)" OK
    info "seconds to the last piece queued" "$(secs "$a" "$(up)")"
    idle 600 || fail idle "still speaking after 600 s"
    info "seconds to idle" "$(secs "$a" "$(up)")"
    check "jobs done" "$((($(done_count) - d0 + 256) % 256))" "$p"
    check "pieces not played" "$(tail -n +$((l0 + 1)) $LOG | grep -c 'piece not played')" 0
}

# gone_or_kept WANT FILE...: each FILE missing (WANT gone) or there (WANT kept), live and,
# in read-only mode, on the card
gone_or_kept() {
    want=$1
    shift
    M=$(mode)
    for f in "$@"; do
        for t in "" "$CARD"; do
            [ -z "$t" ] || [ "$M" = read-only ] || continue
            got=kept
            [ -e "$t$f" ] || [ -L "$t$f" ] || got=gone
            check "${t:+card }$want $f" "$got" "$want"
        done
    done
}

# kept: after uninstall.bas without purge; program files gone, speech data and settings kept
s_kept() {
    check report "$(head -n 1 /ram/joshua.rep 2>/dev/null)" "OK removed"
    check "report lines" "$(sed -n '2,3p' /ram/joshua.rep | tr '\n' ';')" "T Joshua is removed;T Speech data, settings kept;"
    check running "$(pidof joshuad)" ""
    info mode "$(mode)"
    gone_or_kept gone /opt/nextpi/bin/joshua /usr/local/bin/joshuad /etc/init.d/joshuad
    gone_or_kept kept /etc/joshua.conf $VD/acorn.voc $VD/clock.voc $VD/diner.voc $VD/large.voc \
        $VD/male.voc $VD/ti99.voc $RD/cts256a.rom $RD/al2.rom $RD/012.rom $RD/currah.rom \
        /usr/local/share/joshua/next.sh
}

# purged: after uninstall.bas with purge, run after kept; speech data and settings gone
s_purged() {
    check report "$(head -n 1 /ram/joshua.rep 2>/dev/null)" "OK removed"
    check "report lines" "$(sed -n '2,3p' /ram/joshua.rep | tr '\n' ';')" "T Leftovers removed;T Speech data, settings removed;"
    check running "$(pidof joshuad)" ""
    info mode "$(mode)"
    gone_or_kept gone /etc/joshua.conf $VD $RD /usr/local/share/joshua/pico /usr/local/share/joshua/next.sh
}

# speed WANT: the console speed, against WANT
s_speed() {
    check "console speed" "$(stty -F /dev/ttyAMA0 speed 2>/dev/null)" "$1"
}

# console: restart the console shell so getty starts it again at 115200; a stty from
# SSH alone is undone by the shell, which puts back its own saved settings
s_console() {
    ps -o pid,args | grep '[j]oshua link' | awk '{print $1}' | xargs -r kill
    for d in /proc/[0-9]*; do
        if [ "$(readlink $d/fd/0 2>/dev/null)" = /dev/ttyAMA0 ] && grep -q login $d/cmdline 2>/dev/null; then
            kill "${d#/proc/}"
        fi
    done
    sleep 3
    s_speed 115200
}

# daemon stop: no joshua link and no joshuad, so an open gets the NODAEMON reply
s_daemon() {
    case $1 in
    stop)
        ps -o pid,args | grep '[j]oshua link' | awk '{print $1}' | xargs -r kill
        rc-service joshuad stop >/dev/null 2>&1
        sleep 1
        check "daemon stopped" "$(pidof joshuad)" ""
        check "no link" "$(ps -o args | grep -c '[j]oshua link')" 0
        ;;
    start)
        rc-service joshuad start >/dev/null 2>&1
        sleep 3
        check "daemon started" "$(cat /run/joshuad.pid 2>/dev/null)" "$(pidof joshuad)"
        check_shape version "$($J version 2>&1)" version
        ;;
    *) fail daemon "want stop or start" ;;
    esac
}
s_reboot() {
    info pi rebooting
    reboot
}
s_off() {
    info pi "powering off"
    poweroff
}

case ${1:-} in
install) s_install "${2:-}" ;;
boot | b1 | b2 | tone | audio | sp | tms | roms | romtime | romlist | off | link | console | reboot) "s_$1" ;;
vocab | mark | kept | purged) "s_$1" ;;
talkie) s_talkie "$2" "$3" ;;
pieces) s_pieces "${2:-24}" ;;
stream) s_stream "$2" ;;
daemon) s_daemon "$2" ;;
speed) s_speed "$2" ;;
watch) s_watch "${2:-2400}" "${3:-1825110}" ;;
pico) s_pico "$2" "$3" "$4" ;;
words) s_words "${2:-5220}" ;;
gone) s_gone "${2:-30}" ;;
speech) s_speech "${2:-60}" ;;
*)
    echo "usage: pi.sh install VERSION|boot|b1|b2|tone|audio|sp|tms|words [voice]|roms|romtime|romlist|off|link|gone SECS|speech SECS|watch SECS SIZE|pico MD5 LANGS FILES|talkie DMD5 CMD5|vocab|mark|pieces N|stream FILE|kept|purged|speed WANT|console|daemon stop|start|reboot" >&2
    exit 2
    ;;
esac
