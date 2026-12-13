# SPDX-License-Identifier: MIT
"""next/install/joshua.txt and the programs scripts/build-next.ps1 makes from it."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from libhelp import ROOT

SRC = ROOT / "next" / "install" / "joshua.txt"
PKG_VERSION = re.search(r"^VERSION \?= (\S+)$", (ROOT / "pi" / "Makefile").read_text(), re.M).group(1)
BUILD = ROOT / "build"
SHIPPED = {"install": 1, "update": 2, "uninstall": 3}
TEST = {"itest": 1, "utest": 2, "ntest": 3, "stest": 1, "iuart": 1}
# line 1 of each build: (j, t, xf)
FIRST = {**{n: (j, 0, 0) for n, j in SHIPPED.items()},
         "itest": (1, 1, 0), "utest": (2, 1, 0), "ntest": (3, 1, 0),
         "stest": (1, 1, 1), "iuart": (1, 0, 2)}
CHECK = '"killall -q JSPI; [ -c /dev/spidev0.0 ] && echo spi || echo uart"'
START = '"chmod +x /ram/JSPI && /ram/JSPI -l /ram/jspi.log || echo no"'
SWITCH = '"tail -n 2 /ram/jspi.log; killall -q JSPI; rm -rf /ram/jspi.part /ram/jspi.dir; echo ok"'
COUNTS = ['"ls /ram/jin | wc -l"', '"ls /ram/jpico | wc -l"', '"ls /ram/jtalk | wc -l"']


@pytest.fixture(scope="module")
def built():
    r = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(ROOT / "scripts" / "build-next.ps1"), "install"],
        capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stdout + r.stderr
    return {n: (BUILD / (n + ".bas")).read_bytes() for n in list(SHIPPED) + list(TEST)}


def lines():
    """(number, text) of each numbered source line."""
    out = []
    for raw in SRC.read_text(encoding="latin-1").splitlines():
        m = re.match(r" *(\d+) ?(.*)", raw)
        if m:
            out.append((int(m.group(1)), m.group(2)))
    return out


def records(data):
    """BASIC line records (number, body) after the 128-byte +3DOS header."""
    out, i = [], 128
    while i + 4 <= len(data):
        num = int.from_bytes(data[i:i + 2], "big")
        size = int.from_bytes(data[i + 2:i + 4], "little")
        if num > 9999:
            break
        out.append((num, data[i + 4:i + 4 + size]))
        i += 4 + size
    return out


def p3_commands():
    out = []
    for num, text in lines():
        m = re.match(r"\.p3 -a s\$ (.*)$", text) or re.match(r"\.p3 -e (.*)$", text)
        if m:
            out.append((num, m.group(1)))
    return out


def targets(body):
    """Line numbers after GO TO, GO SUB, RESTORE, RUN and LINE in a line record; every GO TO
    and GO SUB must name a number."""
    body = re.sub(rb"\x0e.{5}", b"\x0e", body, flags=re.S)
    assert body.count(b"\xec") + body.count(b"\xed") == len(re.findall(rb"[\xec\xed] *\d+ *\x0e", body)), body
    return [int(n) for n in re.findall(rb"[\xec\xed\xe5\xf7\xca] *(\d+) *\x0e", body)]


def test_targets_exist(built):
    """Every line a build jumps to, calls or restores to is in that build."""
    for n, d in built.items():
        have = {num for num, _ in records(d)}
        named = {t for _, body in records(d) for t in targets(body)}
        assert len(named) > 30, n
        assert named <= have, (n, sorted(named - have))


# test builds hold these lines too, the shipped builds do not (t=1 only)
TEST_ONLY = {1: {640, 9310, 9320, 9330, 9340}, 2: {640, 9310, 9320, 9330, 9340},
             3: {2090, 9310, 9320, 9330, 9340}}


def test_select_refuses_unknown_names():
    import importlib.util
    spec = importlib.util.spec_from_file_location("nextbas", ROOT / "scripts" / "nextbas.py")
    nb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(nb)
    assert nb.select("10 CLS\n#:install\n20 CLS\n#: all\n30 CLS", "update") == "10 CLS\n30 CLS"
    for text, name in (("#: instal\n10 CLS", "install"), ("10 CLS", "itest"), ("#: all test\n10 CLS", "install")):
        with pytest.raises(ValueError):
            nb.select(text, name)


def test_program_lines(built):
    """Each build holds only the lines its program runs: no uninstall section in install
    and update, no folder listing, send or SPI line in uninstall."""
    marks = [ln[2:].split() for ln in SRC.read_text(encoding="latin-1").splitlines() if ln.startswith("#:")]
    assert marks and all(set(m) <= {"install", "update", "uninstall", "test", "all"} for m in marks)
    have = {n: {num for num, _ in records(d)} for n, d in built.items()}
    for n, (j, t, _) in FIRST.items():
        if j < 3:
            assert not have[n] & {180, 2000, 2010, 2130, 2190, 8105, 8330}, n
            assert {200, 930, 1380 if j == 1 else 1390, 7110, 9800}.issubset(have[n]), n
            assert (1390 if j == 1 else 1380) not in have[n], n
        else:
            assert not have[n] & {200, 640, 930, 872, 1160, 7110, 8006, 8310, 8370, 9800, 9850}, n
            assert {180, 2000, 2010, 2130, 2190, 8105, 8330}.issubset(have[n]), n
        assert (TEST_ONLY[j] <= have[n]) if t == 1 else not (TEST_ONLY[j] & have[n]), n


def test_builds_of_one_program(built):
    """Builds of one program differ in line 1 and, for t=1, by the t=1 lines only. Line 12
    is the first line after line 10 in every build."""
    rest = {n: records(d)[1:] for n, d in built.items()}
    for n, (j, t, _) in FIRST.items():
        ship = rest[[s for s, k in SHIPPED.items() if k == j][0]]
        assert [r for r in rest[n] if r[0] not in TEST_ONLY[j]] == ship, n
        assert [r[0] for r in rest[n][:2]] == [10, 12], n
    assert len(rest["uninstall"]) > 50 and len(rest["install"]) > len(rest["uninstall"])
    assert set(built) == set(FIRST)
    for n, d in built.items():
        num, body = records(d)[0]
        assert num == 1, n
        text = re.sub(rb"\x0e.{5}", b"", body, flags=re.S)
        assert text == b"\xf1j=%d:\xf1t=%d:\xf1xf=%d\r" % FIRST[n], n


def test_line_1_has_xf(built):
    for n, d in built.items():
        text = re.sub(rb"\x0e.{5}", b"", records(d)[0][1], flags=re.S)
        xf = int(re.search(rb"\xf1xf=(\d+)\r$", text).group(1))
        assert xf == {"stest": 1, "iuart": 2}.get(n, 0), n
    assert FIRST["stest"][:2] == (1, 1) and FIRST["iuart"][:2] == (1, 0)


def test_autostart_is_line_1(built):
    for n, d in built.items():
        assert int.from_bytes(d[18:20], "little") == 1, n
    assert "#autostart" not in SRC.read_text(encoding="latin-1").lower()


def test_shipped_builds_have_t0(built):
    for n in SHIPPED:
        text = re.sub(rb"\x0e.{5}", b"", records(built[n])[0][1], flags=re.S)
        assert b"t=0" in text and b"xf=0" in text, n


def test_reply_buffer_kept_clear(built):
    """.p3 -a writes the reply at 0xA000: the first variable after line 1 is unused space
    up to 0xB000, and every build ends below 0xA000 (PROG is 23755 under NextZXOS)."""
    first = [(n, t) for n, t in lines() if n > 10][0]
    assert first == (12, "DIM y(1+INT ((45056-PEEK 23641-256*PEEK 23642)/5))")
    assert not any(re.search(r"\by\(", t) for n, t in lines() if n != 12)
    for n, data in built.items():
        assert 23755 + len(data) - 128 + 64 < 0xA000, (n, len(data))


def test_print_width():
    for num, text in lines():
        if text.startswith(".") or "PRINT" not in text:
            continue
        for s in re.findall(r'"([^"]*)"', text):
            assert len(s) <= 32, (num, s)


def test_p3_commands():
    cmds = p3_commands()
    assert len(cmds) >= 8
    for num, cmd in cmds:
        assert len(cmd) < 250, num
        assert ":" not in cmd, num
        assert not re.search(r"\$[A-Za-z_{]", cmd), num
        if re.search(r";|&&|\|\||&", cmd):
            assert cmd.startswith('"') and cmd.endswith('"'), num


def test_p3_alone_on_line():
    for num, text in lines():
        if text.startswith("."):
            continue
        assert not re.search(r"(^|:) *\.[A-Za-z./]", re.sub(r'"[^"]*"', '""', text)), num


def test_pause_after_send():
    ls = lines()
    sends = [i for i, (_, text) in enumerate(ls) if text.startswith(".p3 /")]
    assert len(sends) == 6
    for i in sends:
        assert ls[i + 1][1] == "PAUSE 150", ls[i][0]


def test_fixed_texts():
    text = "\n".join(line for line in SRC.read_text(encoding="latin-1").splitlines()
                     if re.match(r" *\d+ ", line))
    for s in ("FAIL Joshua is not installed", "FAIL Pi script did not finish",
              "/ram/joshua.rep", "/ram/joshua.log"):
        assert s in text, s


def test_pico_listing_and_send():
    text = SRC.read_text(encoding="latin-1")
    cmds = dict(p3_commands())
    assert 'w$+"pico/*.*"' in text and 'w$+"pico/"+n$(n, TO z(n))' in text
    assert any("mv /ram/jrom.bin /ram/jpico/$(ls /ram/jpico | wc -l)" in c for c in cmds.values())
    first = [c for c in cmds.values() if "mkdir -p" in c and "/ram/jin" in c]
    assert len(first) == 1 and "/ram/jpico" in first[0].split("mkdir -p")[0] \
        and "/ram/jpico" in first[0].split("mkdir -p")[1]


def test_pico_report_lines():
    text = SRC.read_text(encoding="latin-1")
    assert '"pico: folder not read"' in text and '"pico: ";nq;" not sent"' in text
    rows = dict(lines())
    assert rows[8304].startswith("IF pe=0 AND nq>0 THEN")


def name_file(name, header=True):
    """c:/jname.txt as SAVE ... DATA k$() writes it after DIM k$(12): the name padded with
    spaces to 12, after the array header and, when header, the 128-byte +3DOS header."""
    data = b"\x01" + (12).to_bytes(2, "little") + name.ljust(12).encode("latin-1")
    return (b"PLUS3DOS\x1a\x01\x00" + bytes(117) if header else b"") + data


def test_talkie_listing_and_send(tmp_path):
    text = SRC.read_text(encoding="latin-1")
    assert 'w$+"talkie/*.*"' in text and 'w$+"talkie/"+n$(n, TO z(n))' in text
    first = [c for c in dict(p3_commands()).values() if "mkdir -p" in c and "/ram/jin" in c]
    assert len(first) == 1
    before, after = first[0].split("mkdir -p")
    for path in ("/ram/jtalk ", "/ram/jtnew ", "/ram/jname.txt"):
        assert path in before, path
    assert "/ram/jtalk" in after

    # each file: the name saved to c:/jname.txt and sent, then the data, then the move line
    ls = lines()
    start = next(i for i, (_, t) in enumerate(ls) if t == "FOR n=21 TO 20+nt")
    end = next(i for i in range(start, len(ls)) if ls[i][1] == "NEXT n")
    body = [t for _, t in ls[start:end]]
    steps = ['DIM k$(12): LET k$=n$(n)', "SAVE z$ DATA k$()", ".p3 /jname.txt", ".p3 /jrom.bin", '.p3 -a s$ "']
    at = [next(i for i, t in enumerate(body) if s in t) for s in steps]
    assert at == sorted(at), steps
    assert body[body.index(".p3 /jname.txt") + 1] == "PAUSE 150"
    assert body[body.index(".p3 /jrom.bin") + 1] == "PAUSE 150"
    move = body[at[-1]][len('.p3 -a s$ "'):-1]

    # the move line in a shell, for two files: /ram/jtalk/<n>/<short name>, the count as reply
    path = os.environ.get("PATH", "")
    git = shutil.which("git")
    if git and not shutil.which("sh"):          # Git for Windows: its sh and tools in usr/bin
        path = str(Path(git).resolve().parents[1] / "usr" / "bin") + os.pathsep + path
    sh = shutil.which("sh", path=path)
    if sh is None:
        pytest.skip("sh not found")
    ram = tmp_path / "ram"
    (ram / "jtalk").mkdir(parents=True)
    sent = [("VOCAB_~1.INO", b"first", True), ("ACORN.LPC", b"second", False)]

    def run_move():
        return subprocess.run([sh, "-c", move.replace("/ram/", ram.as_posix() + "/")], capture_output=True,
                              text=True, stdin=subprocess.DEVNULL, env={**os.environ, "PATH": path})
    for k, (short, data, header) in enumerate(sent, 1):
        (ram / "jrom.bin").write_bytes(data)
        (ram / "jname.txt").write_bytes(name_file(short, header))
        r = run_move()
        assert r.stdout.split() == [str(k)], r.stdout + r.stderr
    assert sorted(p.relative_to(ram).as_posix() for p in ram.rglob("*") if p.is_file()) == \
        ["jtalk/0/VOCAB_~1.INO", "jtalk/1/ACORN.LPC"]
    assert (ram / "jtalk/0/VOCAB_~1.INO").read_bytes() == b"first"
    assert (ram / "jtalk/1/ACORN.LPC").read_bytes() == b"second"
    # the name file did not arrive: nothing is moved, so the count stays and the transfer fails
    (ram / "jrom.bin").write_bytes(b"third")
    r = run_move()
    assert r.stdout.split() == ["2"], r.stdout + r.stderr
    assert sorted(p.name for p in (ram / "jtalk").iterdir()) == ["0", "1"]


def test_talkie_report_lines():
    text = SRC.read_text(encoding="latin-1")
    assert '"talkie: folder not read"' in text and '"talkie: ";nu;" not sent"' in text
    rows = dict(lines())
    assert rows[8300].startswith('IF j$="" AND ns>0 THEN')
    assert rows[8306].startswith("IF te=1 THEN") and rows[8308].startswith("IF te=0 AND nu>0 THEN")
    # T lines go to the screen as they are, so a Talkie line is shown
    assert rows[8280] == 'IF LEN x$>=3 THEN IF x$( TO 2)="T " THEN LET x$=x$(3 TO )'
    # the largest install report: 7 T lines (next.sh MAXT) and 8 R lines
    report = ["OK 0.6", "T Joshua 0.6 installed", "T was 0.6", "T ROMs: cts256a al2 012 currah",
              "T  longromname05 longromname06", "T Pico: en-GB de-DE", "T Talkie: acorn ti99 large",
              "T Talkie: 1 file not used"] + ["R %d installed rom%d" % (n, n) for n in range(8)]
    # after the report, the lines of one group are exclusive: one screen row each
    groups = [(8295, 8300), (8302, 8304), (8306, 8308), (8310, 8320, 8330, 8340, 8350), (8390,)]
    printing = [n for n, t in lines() if 8295 <= n < 9000 and re.search(r"PRINT (?!#0)|GO SUB 91[05]0", t)]
    assert printing == [n for g in groups for n in g]
    # the hint and the key prompt are in the lower screen
    assert 'PRINT #0;AT 0,0;x$;AT 1,0;"Press any key";' in rows[8420]
    assert '"Try it: .speak Hello"' in rows[8400] and '"Log not saved: "' in rows[8402]
    assert 1 + len(report) + len(groups) <= 22


def test_roms_folder_error_reaches_report():
    rows = dict(lines())
    assert "GO TO 8295" in rows[8220] and "GO TO 8295" in rows[8260]
    assert rows[8295].startswith('IF j$<>"" THEN')


def test_uninstall_prompt_names_talkie():
    rows = dict(lines())
    prompt = ["Also remove speech ROMs, Pico", "languages, Talkie vocabularies", "and settings?",
              "Press Y or N."]
    assert ": ".join('PRINT "%s"' % s for s in prompt) in rows[2010]
    assert all(len(s) <= 32 for s in prompt)


def test_install_time_text():
    text = SRC.read_text(encoding="latin-1")
    line60 = dict(lines())[60]
    for s in ("This takes about 5 minutes,", "3 more per added Pico language,",
              "1 more per 250K of talkie files.", "This takes about 1 minute."):
        assert '"%s"' % s in text and len(s) <= 32, s
        assert s not in line60, s
    assert "about 3 minutes" not in text


def test_break_text():
    text = SRC.read_text(encoding="latin-1")
    for s in ("Stopped by BREAK.", "Nothing was changed on the Next."):
        assert '"%s"' % s in text and len(s) <= 32, s


def test_spi_lines():
    cmds = p3_commands()
    found = [c for _, c in cmds]
    for c in [CHECK, START, SWITCH] + COUNTS:
        assert c in found, c
    for num, cmd in cmds:      # the rules of test_p3_commands
        assert len(cmd) < 250 and ":" not in cmd and not re.search(r"\$[A-Za-z_{]", cmd), num
        if re.search(r";|&&|\|\||&", cmd):
            assert cmd.startswith('"') and cmd.endswith('"'), num
    ls = lines()
    texts = [t for _, t in ls]
    send = texts.index(".p3 /JSPI")
    assert texts.index('.p3 -a s$ ' + CHECK) < send
    assert texts[send + 1] == "PAUSE 150"
    assert texts.index('.p3 -a s$ ' + START) > send


def test_spi_screen_lines():
    """The SPI path says so once the receiver answered, and the switch to UART says so too."""
    rows = dict(lines())
    on = rows[896]
    rec = 'LET m$="spi": LET d$="on": GO SUB 9000'
    say = 'PRINT "Sending the files by SPI link."'
    assert on.startswith("POKE 23692,255: IF xs=1 THEN ") and rec in on and say in on
    assert on.index('PRINT "This takes about 1 minute."') < on.index(rec) < on.index(say) < on.index("GO TO 900")
    assert 'PRINT "Sending the package"' in rows[900]
    switch = rows[7200]
    assert 'POKE 23692,255: PRINT "SPI link failed: sending by UART"' in switch
    assert switch.startswith("LET xs=0")
    text = SRC.read_text(encoding="latin-1")
    assert text.count("SPI link failed") == 1 and text.count("Sending the files by SPI link.") == 1


def test_receiver_stopped_at_early_endings():
    """ja=1 from the receiver's start until a command that stops it; the end routine stops it
    when ja=1, under its own error trap, before the log is saved."""
    ls = lines()
    rows = dict(ls)
    texts = [t for _, t in ls]
    assert "LET ja=0" in rows[30]
    start = texts.index('.p3 -a s$ ' + START)
    assert "LET ja=1" in texts[start - 1] and texts[start - 1].index("LET ja=1") < texts[start - 1].index("IF ")
    assert "LET ja=0" in rows[7200] and "killall -q JSPI" in rows[7210]
    assert rows[1360].startswith("LET ja=0: ")
    end = [(n, t) for n, t in ls if 8000 <= n < 8010]
    assert [t for _, t in end] == [
        "ON ERROR",
        "IF ja=0 THEN GO TO 8010",
        'LET ja=0: LET m$="spistop": LET d$="1": GO SUB 9000: POKE 23692,255: ON ERROR GO TO 8008',
        '.p3 -e "killall -q JSPI"',
        "ON ERROR"]
    assert [n for n, _ in end] == [8000, 8002, 8004, 8006, 8008]
    assert all(n in (30, 876, 1360, 7200, 8004) for n, t in ls if re.search(r"\bLET ja=", t))


def test_jspi_copy_skipped_at_c_root():
    """At the root of C, w$+"JSPI" is c:/JSPI itself: no COPY and no erase."""
    ls = lines()
    texts = [t for _, t in ls]
    first = next(i for i, t in enumerate(texts) if 'LET z$="c:/JSPI"' in t)
    copy = next(i for i in range(first, len(texts)) if "GO SUB 9800" in texts[i])
    guard = [t for t in texts[first:copy]
             if 'w$(1)="c"' in t and 'w$(1)="C"' in t and 'w$(2 TO )=":/"' in t and "LEN w$=3" in t]
    assert len(guard) == 1 and guard[0].endswith("THEN LET jz=1")
    assert any("LET jz=0" in t for t in texts[first:copy])
    assert texts[copy] == "IF jz=0 THEN GO SUB 9800"
    send = texts.index(".p3 /JSPI")
    start = texts.index('.p3 -a s$ ' + START)
    erases = [t for t in texts[send:start] if "GO SUB 9850" in t]
    assert len(erases) == 1 and "IF jz=0 THEN GO SUB 9850" in erases[0]
    assert erases[0].endswith("IF jz=0 THEN GO SUB 9850")
    assert all(868 <= n <= 876 for n, t in ls if re.search(r"\bjz\b", t))


def jsend_at():
    ls = lines()
    at = [i for i, (_, t) in enumerate(ls) if "../JSEND" in t]
    assert len(at) == 1
    return ls, at[0]


def test_jsend_has_local_trap():
    ls, i = jsend_at()
    assert ls[i][1] == "../JSEND"
    assert "ON ERROR" in ls[i - 1][1] and "GO TO 7900" not in ls[i - 1][1]
    assert "GO SUB 9700" in ls[i + 1][1] and "REG 127" in ls[i + 1][1]
    assert any("REG 127,jq" in t for _, t in ls[i + 1:i + 3])


def test_reg_127_zeroed_before_jsend():
    ls, i = jsend_at()
    assert any("REG 127,0" in t for _, t in ls[i - 2:i])


def test_start_lines_stop_receiver():
    starts = [c for _, c in p3_commands() if "next.sh install;" in c or "next.sh update;" in c]
    assert len(starts) == 2
    for c in starts:
        assert c.startswith('"killall -q JSPI; (unzip') and len(c) < 250, c


def test_cleanup_names_spi_files():
    first = [c for _, c in p3_commands() if "mkdir -p" in c and "/ram/jin" in c]
    assert len(first) == 1 and len(first[0]) < 250
    rm = first[0].split("mkdir -p")[0]
    for path in ("/ram/JSPI ", "/ram/jspi.log ", "/ram/jspi.part ", "/ram/jspi.dir"):
        assert path in rm, path


def test_sp_only_for_speak():
    """sp is set at the start (line 30) and by the SPEAK result only."""
    for num, text in lines():
        if "LET sp=" in text:
            assert num == 30 or 1500 <= num <= 1600 or 2240 <= num <= 2320, num


def test_destinations():
    text = SRC.read_text(encoding="latin-1")
    for s in ('"/ram/jpkg.zip"', '"/ram/jin/"+STR$ c', '"/ram/jpico/"+STR$ c',
              '"/ram/jtalk/"+STR$ c+"/"'):
        assert s in text, s


def test_counters_set_before_any_exit():
    """Every variable the end routine reads for Pico is set on line 30, before uninstall branches off."""
    first = dict(lines())[30]
    for v in ("np=0", "nq=0", "pe=0", "nt=0", "nu=0", "te=0"):
        assert "LET " + v in first, v


def test_no_version_token_left(built):
    for n, d in built.items():
        assert b"@VERSION@" not in d, n
    assert ("joshua-pi-%s.zip" % PKG_VERSION).encode() in built["install"]
