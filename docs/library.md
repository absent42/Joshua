<!-- SPDX-License-Identifier: MIT -->
# Joshua speech library

A Z80 library that lets a Spectrum Next program speak through Joshua. It
opens a link over the Pi UART to the `joshua link` process on the Pi Zero,
sends text or engine data to the speech daemon, and turns on the Pi's I2S
audio so the speech plays through the Next's outputs. The `.speak` dot
command and the Currah launcher are built on it.

The library never waits. The program calls `speech_start` once and then
`speech_tick` regularly, from a frame interrupt or a main loop, saying how
many milliseconds have passed. Each tick does one small piece of work:
a step of opening the link, one request sent, the replies read. The other
routines only put work in a queue and return at once. If the link is lost
the tick opens it again by itself.

The source uses plain Z80 mnemonics, so sjasmplus and z88dk both assemble
it, and it runs at any CPU speed. It reads and writes Next registers with
the NEXTREG opcodes, given as `defb` bytes, and needs core 3.03.03 or later
for `NEXTREG A,n`.

In a release these files are in the `dev` folder, under the same paths, so
the commands below run from `dev`, as they do from the repository root.

## Files

| File | Contents |
| :--- | :--- |
| `next/lib/speech.asm` | The library, assembler-neutral. Define `SP_QUEUE_SIZE` and include `protocol/joshua_proto.inc` before it. |
| `next/lib/speech_sjasm.asm` | sjasmplus wrapper: the library on its own at 0x8000. |
| `next/lib/speech_subset.py` | Writes a copy of `speech.asm` without the groups of routines a program does not call (see [A smaller library](#a-smaller-library)). |
| `next/lib/speech_z88dk.asm` | z88dk wrapper: section `code_user`, the exports and the C entry points. |
| `next/lib/speech.h` | C declarations for z88dk with zsdcc. |
| `next/lib/speech.bas` | Boriel ZX Basic binding for NextBuild: the library assembled in place, the routines as SUBs and FUNCTIONs, the constants as `#define`s. |
| `protocol/joshua_proto.inc` | Constants for assembly: status codes `JP_ST_*`, command ids `JP_CMD_*`, engine ids `JP_ENG_*`, parameter ids `JP_PARAM_*`, ROM bits `JP_ROM_*`, `JP_LINK_IDLE_DEFAULT`, `JP_VOICE_MAX`, `JP_MAX_REQ_PAYLOAD` and `JP_PIECE_MAX`, and the rest of the protocol's constants (see [protocol.md](protocol.md)). |
| `protocol/joshua_proto.h` | The same constants for C. |
| `next/examples/hello.asm`, `next/examples/hello.c`, `next/examples/hello.bas` | Start, say a phrase, wait for it, close. No interrupt handler. |
| `next/examples/game.asm`, `next/examples/game.bas` | A small game that speaks from its frame interrupt and never waits, in assembly and in NextBuild Boriel. |
| `next/examples/ticker.asm` | The library ticked from an IM 2 frame interrupt; its entry 0x8013 colours the word being heard, with `speech_mark` from the frame handler. |
| `next/examples/voices.asm` | Fetches the selected engine's voices page by page with `speech_list` and prints them, one a line. No interrupt handler. |
| `next/examples/falken.bas` | NextBASIC: a short dialogue spoken with `.speak`. It uses the dot command, not the library. |
| `next/examples/chip.asm` | Selects the SP0256 with the voice `table`, speaks allophone codes with `speech_phoneme`, then a stream of two `speech_more` pieces ended by `speech_phoneme`. |

A release holds each example built, in `joshua\examples`, with a `.bas` loader
beside each code file (see "Examples" in the [user guide](user-guide.md)). The
loaders' sources are in `next/examples/loaders`.

The library takes about 4.1 KB plus the queue: 3939 bytes of code, a
16-byte prescaler table and 276 bytes of variables, then `SP_QUEUE_SIZE`
bytes of queue. It must sit in RAM. It uses the caller's stack and keeps no
fixed addresses.

## Tools

- sjasmplus, for the assembly route ("sjasmplus" below).
- z88dk with zsdcc, for C ("z88dk" below).
- NextBuild, with Boriel ZX Basic, for Boriel ("Boriel ZX Basic (NextBuild)"
  below).
- Python 3, for `next/lib/speech_subset.py` (the smaller library, below) and
  for `scripts/lpc-from-talkie.py`, which makes TMS5220 `.lpc` files from a
  Talkie sketch (see [Your own words](reference.md#your-own-words) in the
  reference).

## Building

### sjasmplus

Define the queue size, then include the constants and the library in your
source, anywhere in RAM:

```
        ORG 0x8000
SP_QUEUE_SIZE   EQU 1100
start:
        ; your program
        INCLUDE "protocol/joshua_proto.inc"
        INCLUDE "next/lib/speech.asm"
```

`SP_QUEUE_SIZE` is the size of the queue in bytes, 64 at least. 1100 holds
one utterance of the largest size, 1024 bytes. See "The queue".

The examples build and run like this:

```
sjasmplus --raw=hello.bin next/examples/hello.asm
```

```
CLEAR 32767: LOAD "hello.bin" CODE 32768: PRINT USR 32768
```

`PRINT USR` shows 0, or the status code of what failed.

### z88dk

Use zsdcc (`-clib=sdcc_iy` or `-clib=sdcc_ix`); `speech.h` stops the build
with sccz80. Add `next/lib/speech_z88dk.asm` to the files and `next/lib` to
the include path. For the constants, also include `joshua_proto.h` and add
`protocol` to the include path. The wrapper sets `SP_QUEUE_SIZE` to 1100.

```
zcc +zxn -vn -clib=sdcc_iy -Inext/lib -Iprotocol game.c next/lib/speech_z88dk.asm -o game -create-app
```

The example, from the folder that holds `next` and `protocol` (the
repository root, or `dev` in a release):

```
zcc +zxn -vn -clib=sdcc_iy -Inext/lib next/examples/hello.c next/lib/speech_z88dk.asm -o hello -create-app
```

### Boriel ZX Basic (NextBuild)

Include `next/lib/speech.bas`; it assembles the library in place from
`speech.asm` beside it and `protocol/joshua_proto.inc` two folders up, so keep
those three files in that layout. `SP_QUEUE_SIZE` is 1100
unless the program defines `SPEECH_QUEUE_SIZE` before the include. Build in
NextBuild as usual (F5). Tested with NextBuild v10 (Boriel ZX Basic 1.18.7).

The source must be on the same drive as NextBuild: its NEX step takes the
path of its own `Tools\sysvars.bin` relative to the source folder, and fails
with `ValueError: path is on mount` across drives. With the files on
another drive, reach it through a junction on NextBuild's drive and open the
`.bas` from there, for example from a Command Prompt:

```
mklink /J C:\joshua D:\joshua
```

```
#define SPEECH_QUEUE_SIZE 1100
#include "../lib/speech.bas"
```

The routines take Boriel names and arguments; strings are Boriel strings of
any bytes, so engine data is built with `CHR$`. A FUNCTION returns the
library's status, `JP_ST_OK` (0) or a code:

| Boriel | Routine |
| :--- | :--- |
| `SpeechStart(idle)`, `SpeechAttach(idle)`, `SpeechRestart(idle)`, `SpeechTick(ms)`, `SpeechLeave()`, `SpeechPump(ms)` | SUBs: `speech_start`, `speech_attach`, `speech_restart`, `speech_tick`, `speech_leave`, `speech_pump` |
| `SpeechAdd(text$)`, `SpeechSay(text$)`, `SpeechPhoneme(codes$)`, `SpeechMore(codes$)`, `SpeechVoice(name$)` | `speech_add`, `speech_say`, `speech_phoneme`, `speech_more`, `speech_voice` |
| `SpeechSelect(engine)`, `SpeechParam(id, value)`, `SpeechDefaults(store)`, `SpeechAudio(enable)` | `speech_select`, `speech_param`, `speech_defaults`, `speech_audio` |
| `SpeechStop()`, `SpeechClose()`, `SpeechRefresh()`, `SpeechWait(spoken)`, `SpeechError()` | `speech_stop`, `speech_close`, `speech_refresh`, `speech_wait`, `speech_error` |
| `SpeechErrorCmd()` | `speech_error_cmd`: a command, not a status |
| `SpeechList(kind, index, buf)` | `speech_list`; `buf` is the address of the 255-byte buffer |
| `SpeechState()`, `SpeechFlags()` | `speech_state`: the state from A, the flags from B |
| `SpeechListed()`, `SpeechListLen()` | `speech_listed`: the list state from A, the bytes in the buffer from B |
| `SpeechRoom()`, `SpeechHello()`, `SpeechStatus()`, `SpeechMark()` | UInteger: the room, or the address of the bytes |

The constants are `#define`s with the names used here: `JP_ST_*`,
`JP_CMD_*`, `JP_ENG_*`, `JP_PARAM_*`, `JP_LIST_*`, `JP_ROM_*`,
`JP_LINK_IDLE_DEFAULT`, `JP_VOICE_MAX`, `JP_MAX_REQ_PAYLOAD`,
`JP_PIECE_MAX`, `JP_QUEUE_SLOTS`, the states `SP_OFF` to `SP_DOWN`, the
list states `SP_L_NONE` to `SP_L_FAIL`, the flags `SP_F_WORK`, `SP_F_OWN`,
`SP_F_SPEAKING`, and `SP_CMD_LINK`.

To tick from the frame interrupt, use NextBuild's `nextlib_ints.bas` with
`CUSTOMISR` and call `SpeechTick` from `MyCustomISR`, as
`next/examples/game.bas` does. Only `SpeechTick`, `SpeechState`,
`SpeechFlags`, `SpeechStatus`, `SpeechMark`, `SpeechRefresh`,
`SpeechListed` and `SpeechListLen` may be called there. Call `SpeechStart`
before `SetUpIM`, which runs the handler once itself. `nextlib.bas` turns
interrupts off when it loads, and `SetUpIM` moves the interrupt to video
line 192: the game enables interrupts and waits for a frame (`EI`, `HALT`)
first, so that the handler's own run ends long before the line interrupt.
To finish, write 0 to Next register 0x22 and go back to IM 1 before
`SpeechClose` and `SpeechWait`, which then tick for themselves.

A NEX is started with nothing to return to, so a NextBuild program must not
run into `END`. `game.bas` and `hello.bas` finish with a soft reset (1 to
Next register 0x02), which goes back to the NextZXOS menu.

NextBuild compiles with `-W 150 -W 170 -W 190`. Outside NextBuild, zxbc
reports W150 and W190 for the wrappers, which pass registers straight to the
library, and W170 for those the program does not call.

### A smaller library

A program that includes `speech.asm` with sjasmplus can leave out the
routines it does not call. The z88dk and Boriel bindings need the whole
library.

```
python next/lib/speech_subset.py my_speech.asm list mark stream pump
```

This writes `my_speech.asm`: `speech.asm` without the groups named. Name
any of the four groups, in any order. (A fifth group, `dot`, is for
Joshua's own dot commands: it leaves out `speech_restart`,
`speech_error_cmd`, `speech_audio`, `speech_mark`, `speech_list` and
`speech_listed`.) The program then includes
`my_speech.asm` in place of `next/lib/speech.asm`, as in "sjasmplus" above.
Write it again after each update of the library.

| Group | Routines left out | Also left out |
| :--- | :--- | :--- |
| `list` | `speech_list`, `speech_listed` | the tick's LIST request and reply code and its variables |
| `mark` | `speech_mark` | the MARK request and reply code, and its variables |
| `stream` | `speech_more` | the PIECE code, the stream state, and the unlimited retry of a piece answered FULL |
| `pump` | `speech_pump`, `speech_wait` | their helpers and the delay loop |

Every routine left in behaves as in the whole library, except that without
`stream` `speech_phoneme` always sends PHONEME, as no stream is ever open.
`speech_phoneme`, `speech_defaults` and `speech_close` are in every build.
A program that leaves out `pump` ticks the library itself, from an
interrupt or a main loop.

Bytes saved, from `sp_code_end` and `sp_vars_end` of builds made with each:

| Left out | Code | Variables | In all |
| :--- | ---: | ---: | ---: |
| `list` | 188 | 7 | 195 |
| `mark` | 35 | 5 | 40 |
| `stream` | 283 | 6 | 289 |
| `pump` | 148 | 3 | 151 |
| all four | 654 | 21 | 675 |

With all four left out the library has 3285 bytes of code and 255 bytes of
variables, against 3939 and 276.

## The smallest session

A program with no interrupt handler or main loop to tick from lets
`speech_wait` do the ticking. This is `next/examples/hello.asm`:

```
        ld a,JP_LINK_IDLE_DEFAULT
        call speech_start
        ld hl,text
        ld bc,text_end-text
        call speech_say         ; queued; it is sent once the link is up
        jr c,close
        ld a,1
        call speech_wait        ; until it has been spoken
close:
        push af
        call speech_close
        xor a
        call speech_wait        ; until BYE is answered
        pop af                  ; carry set: A = the status of what failed
```

```
#include "speech.h"

static const char text[] = "Hello from the Spectrum Next.";

unsigned char say_hello(void)
{
    unsigned char st;

    speech_start(SPEECH_IDLE_DEFAULT);
    st = speech_say(text, sizeof text - 1);
    if (!st)
        st = speech_wait(1);
    speech_close();
    speech_wait(0);
    return st;
}
```

`speech_say` does not wait for the link: the text is queued while the link
is still opening and sent when it is up.

## The interrupt-driven session

A game calls `speech_tick` from its frame interrupt and never waits. This
is the pattern of `next/examples/ticker.asm`:

```
init:   di
        ld a,JP_LINK_IDLE_DEFAULT
        call speech_start       ; before the handler can run
        ; set up IM 2 with frame as the handler
        ei
        ret

frame:  push af
        push bc
        push de
        push hl
        ld a,20                 ; milliseconds since the last call
        call speech_tick
        pop hl
        pop de
        pop bc
        pop af
        ; the rest of the handler
        ei
        reti

speak:  ld hl,text
        ld bc,text_end-text
        jp speech_say           ; returns at once
```

Pass the milliseconds since the last call: 20 at 50 Hz, 17 at 60 Hz, your
timer's period, or a measured figure from a main loop. The library has no
clock of its own; every timeout, retry and heartbeat is a sum of those
figures. A program that passes less time than really passed gets longer
waits. One that passes more gets false timeouts and reopens. 17 at 60 Hz
is 2 percent over the real 16.7 ms, well inside the waits: `joshua link`
answers within 150 ms, 800 ms for SPEAK, PHONEME and PIECE, and the
library waits 250 ms and 1000 ms. The 50 or 60 Hz setting is Next
register 0x05 bit 2; `ticker.asm` reads it. A program that has just
written that bit waits a frame or two before reading it: the register
returns the setting the video last took up, at a frame sync.

Call `speech_start` as early as the program can. Opening the link takes
about half a second when the Pi is ready, and the library retries for
about 90 seconds when it is not, for example while the Pi is still booting.
Speech asked for while the link is opening is sent when it comes up. If
that open attempt fails, it is discarded.

The tick is short when there is nothing to do and longest when it sends a
request. Measured in the test harness at 3.5 MHz: about 1400 T-states for
a tick with the link up and idle, up to about 23000 T-states (6.6 ms)
for a tick that sends a full 64-byte request, and up to about 28300
T-states (8.1 ms) for a tick of an open attempt that reads 64 bytes the Pi
printed. The times divide by 2, 4 and
8 at 7, 14 and 28 MHz. In states OFF and DOWN the tick returns at once.

## Calling convention

Unless its section says otherwise, a routine returns carry clear and A = 0
on OK, or carry set and A = a status code, and uses AF, BC, DE and HL.
None uses IX, IY or the alternate registers, and none changes the interrupt
state. In the paths measured, the deepest a tick goes, it uses 14 bytes of
stack, its return address included, so it fits a small interrupt stack.

The result of a queueing routine says only whether the call was queued.
What the Pi answered arrives later, in a tick, and is read with
`speech_error`.

In C the functions that return `unsigned char` return 0 for OK or the
status code.

## Routines

| Routine | In | What it does |
| :--- | :--- | :--- |
| `speech_start` | A = idle limit in seconds, 0 to 255 | Sets up the UART, clears the library's state and begins opening the link |
| `speech_attach` | A = idle limit in seconds, 0 to 255 | As `speech_start`, but first tries a link left up by `speech_leave` |
| `speech_restart` | A = idle limit in seconds, 0 to 255 | As `speech_start`, with the UART as set; touches no port |
| `speech_tick` | A = milliseconds since the last call, 0 to 255 | Does the next piece of work |
| `speech_add` | HL = bytes, BC = length | Adds bytes to the utterance being built |
| `speech_say` | HL = text, BC = length | Adds the bytes and ends the utterance as text |
| `speech_phoneme` | HL = data, BC = length | Adds the bytes and ends the utterance as engine data; while a stream is open, as its last piece |
| `speech_more` | HL = data, BC = length | Adds the bytes and ends the utterance as a piece of a stream of engine data, more to follow |
| `speech_select` | A = engine id | Queues an engine change |
| `speech_param` | A = parameter id, E = value | Queues a parameter change |
| `speech_voice` | HL = name, B = length | Queues a voice change |
| `speech_defaults` | A = 1 store, 0 reset | Queues a change to the settings new sessions start with |
| `speech_stop` | - | Drops the utterances not yet answered and silences the Pi |
| `speech_close` | - | Closes the link once everything queued has been sent |
| `speech_leave` | - | Ends without closing the link, for a later `speech_attach` |
| `speech_refresh` | - | Asks for a fresh `speech_status` |
| `speech_state` | - | A = link state, B = flags |
| `speech_error` | - | A = the last status recorded since the previous call |
| `speech_error_cmd` | - | A = the command that status came from |
| `speech_room` | - | HL = bytes `speech_add` can take now |
| `speech_hello` | - | HL = the 6 HELLO bytes from the last open |
| `speech_status` | - | HL = the 5 bytes of the last STATUS reply |
| `speech_mark` | - | Asks which word is being heard; HL = the 5 bytes of the last MARK reply, then this program's last ticket |
| `speech_list` | A = kind, DE = index of the first name, HL = a 255-byte buffer | Queues a request for a page of names: voices, variants or words |
| `speech_listed` | - | A = list state, B = bytes of the reply in the buffer, HL = the buffer |
| `speech_audio` | A = 0 off, other = on | Pi audio off or on |
| `speech_pump` | BC = milliseconds, 0 to 65532 (0 returns at once) | Ticks every 4 milliseconds for that long |
| `speech_wait` | A = 0 until sent, 1 until spoken | Ticks until the condition holds or the open attempt has failed |

### speech_start

| | |
| :--- | :--- |
| In | A = idle limit in seconds, 1 to 255, or 0 for no limit |
| Out | A = 0, carry clear |

Call it once before the first tick. It returns at once; the ticks do the
opening. It:

1. Sets Next register 0xA0 bits 5 and 4, which route the UART to the Pi;
   the other bits are kept.
2. Sets the speed, if no tool has. If Next register 0x7F is not 0xFF, a
   tool such as `.p3` has set the link up, and the prescaler and frame
   register are left as they are. If it is 0xFF, the library writes 0x18
   (8N1, no flow control) to the frame register and sets the prescaler for
   115200 baud from Next register 0x11 (see "UART speed and video timing").
   The library never changes the Pi's speed.
3. Clears all library state: the queue, the remembered settings, the last
   error. The state becomes OPENING.

It reads and writes Next registers with the NEXTREG opcodes only, and uses
no port 0x243B or 0x253B. Use `JP_LINK_IDLE_DEFAULT` (10; `SPEECH_IDLE_DEFAULT`
in C) for the idle limit; see "The idle limit and resets".

It may be called again at any time to start afresh, for example after the
state has reached DOWN or after the video timing has changed.

```
        ld a,JP_LINK_IDLE_DEFAULT
        call speech_start
```

```
speech_start(SPEECH_IDLE_DEFAULT);
```

### speech_attach

| | |
| :--- | :--- |
| In | A = idle limit in seconds, 1 to 255, or 0 for no limit |
| Out | A = 0, carry clear |

Does everything `speech_start` does, then the first attempt sends one HELLO
before anything else. If an earlier program ended with `speech_leave`,
`joshua link` is still running and answers within 60 ms; the link is UP
with the Pi's session as that program left it: engine, voice and
parameters. If no valid reply comes in 60 ms the usual open follows at
once, and that failed HELLO is neither counted nor recorded. A reply that
gives a protocol version other than 2 is the exception: state DOWN with
NOLINK, as for an open. A link it
attaches to keeps the limit it was opened with; see "Sharing a link between
programs".

```
        ld a,JP_LINK_IDLE_DEFAULT
        call speech_attach
```

```
speech_attach(SPEECH_IDLE_DEFAULT);
```

### speech_restart

| | |
| :--- | :--- |
| In | A = idle limit in seconds, 1 to 255, or 0 for no limit |
| Out | A = 0, carry clear |

Does what `speech_start` does after setting up the UART: clears all library
state, writes the command line for the idle limit and begins opening the
link. It reads and writes no port, so the UART keeps the settings the last
`speech_start` or `speech_attach` left. Call it only after one of those
in the same run of the program.

Because it touches no port, the tick's handler may call it in place of a
tick. That is the way out of DOWN for a program whose library calls all
live in the handler; see "Leaving DOWN".

```
        ld a,JP_LINK_IDLE_DEFAULT
        call speech_restart
```

```
speech_restart(SPEECH_IDLE_DEFAULT);
```

### speech_tick

| | |
| :--- | :--- |
| In | A = milliseconds since the last call, 0 to 255 |
| Out | Nothing. Uses AF, BC, DE, HL. |

Does the next piece of work and returns. In order: reads up to 64 received
bytes, adds the time, judges timeouts, then sends at most one request, and
only when the UART's Tx buffer is empty. A reply already received is
therefore never timed out, however late the tick ran.

While the state is OPENING, UP or WAIT the tick selects the Pi UART on port
0x153B and puts the selection back before it returns. It never writes port
0x243B. In states OFF and DOWN it touches no port.

```
        ld a,20
        call speech_tick
```

```
speech_tick(20);
```

### speech_add

| | |
| :--- | :--- |
| In | HL = bytes, BC = length, 0 to 1024 |
| Out | OK, or NOLINK, INVALID, NOROOM; nothing is stored on any of the three |

Adds bytes to the utterance being built, so a program can put a sentence
together from parts. `speech_say` or `speech_phoneme` ends the utterance.
The library may start sending the pieces before the utterance is ended.
INVALID means the utterance would pass 1024 bytes; it stays as it was.

```
        ld hl,part1
        ld bc,part1_end-part1
        call speech_add
        ld hl,part2
        ld bc,part2_end-part2
        call speech_say
```

```
speech_add("Score ", 6);
speech_say(digits, n);
```

### speech_say

| | |
| :--- | :--- |
| In | HL = text, BC = length; 0 is allowed after `speech_add` |
| Out | OK, or NOLINK, INVALID, NOROOM |

Adds the bytes and ends the utterance as text. An utterance is 1 to 1024
bytes in all; INVALID means it is empty or would pass 1024, and the
utterance being built is discarded. The text is bytes 0x20 to 0x7E and
well-formed UTF-8.

Send text in lower case: Pico spells out short words written in capitals, such
as YOU, ARE, IN and IS, letter by letter. eSpeak NG
reads them as words, like lower case.

In English `£5` is read "pound 5" by eSpeak NG and "5 pounds" by Pico. Both
read `©` as "copyright", and neither speaks the backquote.

What the Pi makes of the text is reported through `speech_error`: INVALID
for control bytes or text the voice does not take, NOROM, NOENGINE,
AUDIOERR, or FULL, AUDIOBUSY or AUDIOLATE after 10 seconds of retries. On
any of them the utterance was not spoken.

The TMS5220 engine takes no text (INVALID). On the SP0256 engine the voice
decides:

- `table` and `al2`: English text. The Pi turns it into allophone codes
  with the CTS256A-AL2 ROM and the voice speaks them. Without that ROM the
  result is NOROM.
- `012`: NOROM while the CTS256A-AL2 is not installed, and INVALID once it
  is, because the voice takes codes only.
- `currah`: a string in Currah notation, which is not passed through the
  CTS256A-AL2. A letter other than Q and X is one allophone; a space, comma,
  apostrophe or full stop is a pause; the letters in a bracket are looked up
  together and give one allophone (for most brackets any order of the letters
  gives the same one, but for a few combinations the order matters, so write
  brackets as the examples in [Currah notation](reference.md#currah-notation)
  in the reference show); a lower-case letter is low intonation and an
  upper-case letter or other character is high, and a bracket takes its
  intonation from the case of its letters, so write a bracket all in one case.
  A string with an error (Q, X, a digit, another character, an open bracket, a
  stray `)`, a bracket with no matching allophone) gives INVALID.

```
        ld hl,text
        ld bc,text_end-text
        call speech_say
```

```
st = speech_say(text, len);
```

### speech_phoneme

| | |
| :--- | :--- |
| In | HL = engine data, BC = length; 0 is allowed after `speech_add` |
| Out | As `speech_say` |

Adds the bytes and ends the utterance as engine-native data. The SP0256
takes allophone codes, one per byte, and the range depends on the voice; a
code outside it anywhere in the data gives INVALID through `speech_error`
and nothing is spoken:

| Voice | Codes |
| :--- | :--- |
| `table` | 0x00 to 0x5C |
| `al2` | 0x00 to 0x3F |
| `012` | 0x01 to 0x2A: 1 to 5 pauses, 6 "Mattel Electronics Presents", 7 to 0x2A the numbers and prompt words |
| `currah` | 0x00 to 0x7F: bits 0 to 5 the allophone, bit 6 high intonation; no pause is added |

A voice whose ROMs are not installed gives NOROM. The `table` codes are listed
under [SP0256 allophones](reference.md#sp0256-allophones) in the reference.
The TMS5220 takes an LPC stream, as the chip's Speak External command takes
it; data that does not start with 0xFF is not checked, and a stream with no
stop frame ends at its last byte. eSpeak NG and SVOX Pico give INVALID.

Data whose first byte is 0xFF holds names in place of codes: ASCII names
after the 0xFF, separated by one or more spaces.

- SP0256: an allophone name of codes 0x00 to 0x3F (PA1 to BB2, as the table in
  [SP0256 allophones](reference.md#sp0256-allophones) names them), `#` and a
  number word for 0x40 to 0x5C (`#ONE` to `#THOUSAND`), or a decimal number 0
  to 92, in any case. Each name stands for its code, and the codes are checked
  against the voice's range. An unknown name, or names on the voices `012` and
  `currah`, give INVALID.
- TMS5220: word names, `WORD` for a word of the voice's vocabulary (see
  `speech_voice`) or `vocab/WORD` for a word of the installed vocabulary
  `vocab`, in any case. The words play in order. An unknown vocabulary or
  word, no names, or a bare name with no vocabulary set give INVALID.
  `speech_list` with `JP_LIST_WORDS` gives the bare names.

While a stream begun by `speech_more` is open, `speech_phoneme` sends the
stream's last piece instead of a PHONEME: 0 to 1023 bytes in all, so 0
bytes ends the stream with nothing more to say. While the stream is
dropped it stores nothing, returns OK and ends the stream. See "Streams".

```
        ld hl,data
        ld bc,data_end-data
        call speech_phoneme
```

```
st = speech_phoneme(data, sizeof data);
```

### speech_more

| | |
| :--- | :--- |
| In | HL = engine data, BC = length; 1 to 1023 bytes in all, those added with `speech_add` included |
| Out | As `speech_say`; OK with nothing stored while the stream is dropped |

Adds the bytes and ends the utterance as a piece of a stream: engine data
longer than one utterance, sent as pieces that play on one from the next
with no gap. The first `speech_more` since the last stream ended starts a
stream; later ones continue it; `speech_phoneme` ends it with the last
piece. Each piece is a job on the Pi with its own ticket. The TMS5220 and
the SP0256 (codes, or names whole in each piece) take streams; other
engines and TMS5220 names give INVALID through `speech_error` on the first
piece. INVALID from the call means the piece is empty or would pass 1023
bytes, and the utterance being built is discarded; the stream goes on.

```
        ld hl,lpc
        ld bc,1023
        call speech_more        ; NOROOM: tick, then call again
```

```
while ((st = speech_more(p, n)) == JP_ST_NOROOM)
    speech_pump(20);
```

### speech_select

| | |
| :--- | :--- |
| In | A = engine id: `JP_ENG_ESPEAK` (0), `JP_ENG_PICO` (1), `JP_ENG_SP0256` (3), `JP_ENG_TMS5220` (4) |
| Out | OK, or NOLINK, NOROOM, or INVALID inside an utterance begun with `speech_add` |

Queues a change of engine for the utterances queued after it. Through
`speech_error`: NOENGINE (a valid id whose engine is not installed; id 2 is
unassigned and always gives it) or INVALID (an id above 4).

```
        ld a,JP_ENG_ESPEAK
        call speech_select
```

```
st = speech_select(JP_ENG_ESPEAK);
```

### speech_param

| | |
| :--- | :--- |
| In | A = parameter id, E = value 0 to 255 |
| Out | OK, or NOLINK, NOROOM, or INVALID inside an utterance begun with `speech_add` |

Queues a parameter change. Through `speech_error`: INVALID (an id the
engine does not have) or NOENGINE.

| Id | Name | eSpeak NG | SVOX Pico | SP0256 | TMS5220 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `JP_PARAM_RESET` (0) | Reset the selected engine's parameters to its defaults; value ignored | Pitch 128, speed 128, volume 255 | Pitch 128, speed 128, volume 255 | Pitch 128, speed 128, volume 255 | Pitch 128, speed 128, volume 255 |
| `JP_PARAM_PITCH` (1) | Pitch | 0 to 255; 128 is the engine's normal pitch | 0 to 255 = 50 to 200 percent of the normal pitch; 128 is 100 | One value with speed; see below | One value with speed; see below |
| `JP_PARAM_SPEED` (2) | Speed | 0 to 255 = 80 to 269 words a minute; 128 is 175 | 0 to 255 = 20 to 500 percent of the normal speed; 128 is 100 | One value with pitch; see below | One value with pitch; see below |
| 3, 4 | Unassigned | INVALID | INVALID | INVALID | INVALID |
| `JP_PARAM_VOLUME` (5) | Volume | 0 to 255; 255 is full scale | 0 to 255; 255 is full scale | 0 to 255; 255 is full scale | 0 to 255; 255 is full scale |

Each engine keeps its own parameters while the link stays open.

For the SP0256, pitch and speed are one value: setting either sets both, and
the last one set applies. It changes only the playback rate, as a changed
chip clock would: 128 is the normal 10000 Hz, 0 is half and 255 about double.

The TMS5220 is the same: pitch and speed are one value that changes only the
playback rate. 128 is the normal 8000 Hz, 0 is 4000 Hz and 255 is 15914 Hz.

```
        ld a,JP_PARAM_SPEED
        ld e,160
        call speech_param
```

```
st = speech_param(JP_PARAM_SPEED, 160);
```

### speech_voice

| | |
| :--- | :--- |
| In | HL = voice name, B = its length, 1 to 31. No terminator is sent. |
| Out | OK, or NOLINK, NOROOM, or INVALID: a length of 0 or above 31, a character the library does not send in a name, or inside an utterance begun with `speech_add` |

Queues a change of voice. A name may hold the characters 0x20 to 0x7E
except `" $ & ' ( ) ; < > \ | }` and the backquote. Through `speech_error`:
INVALID (unknown voice), NOROM (an SP0256 voice whose ROMs are not
installed, or an SVOX Pico language that is not installed) or NOENGINE.
`speech_list` gives the names the engine has installed.

For eSpeak NG the name is a voice name or a language code, in any case, for
example `en-us` or `fr`. A variant may follow after a `+`, as in `en+f3`,
`fr+whisper` or `en+klatt`: the name of a file in the eSpeak NG data's
`voices/!v` folder, matched exactly. `klatt` to `klatt6` use the Klatt
synthesiser. eSpeak NG's numbered variants, such as `en+3`, give INVALID.

For SVOX Pico the name is a language code, in any case, such as `en-GB` or
`fr-FR`. A well-formed code that is not installed on the Pi gives NOROM.
Until a voice is set the engine speaks `en-GB`, or the first language
installed when `en-GB` is not.

For the TMS5220 the voice is a chip, `5220` or `5200` (for data encoded for
the TMS5200), or the name of a vocabulary installed on the Pi, in any case.
With a vocabulary as the voice, LPC data plays on that vocabulary's chip,
and its words are the bare names `speech_phoneme` takes. With a chip as the
voice, LPC data and every word play on that chip. Until a voice is set, LPC
data plays on the `5220` and each word on its own vocabulary's chip. With a
chip or no voice set, bare names come from the vocabulary named by
`tms_vocab` in `/etc/joshua.conf`, when that is set.

For the SP0256 the voice is `table` (the default), `al2`, `012` or `currah`.
A voice whose ROMs are not installed on the Pi gives NOROM and is not
selected: `al2` needs the SP0256-AL2, `012` the SP0256-012, and `currah`
both the SP0256-AL2 and the Currah MicroSpeech ROM. `table` needs none. The
ROMs are supplied by the user; `speech_hello` reports which are installed.

In C the name is NUL-terminated.

```
        ld hl,voice
        ld b,voice_end-voice
        call speech_voice
        ...
voice:  defm "en-us"
voice_end:
```

```
st = speech_voice("en-us");
```

### speech_defaults

| | |
| :--- | :--- |
| In | A = 1 to store, 0 to reset |
| Out | OK, or NOLINK, NOROOM, or INVALID inside an utterance begun with `speech_add` |

Queues DEFAULTS. With 1, the engine, voice and parameters of this session
when DEFAULTS reaches the Pi become those every new session starts with,
for this program's later opens and for every other client, until the
daemon restarts. With 0, new sessions start again from `/etc/joshua.conf`.
The current session is not changed. Through `speech_error`: INVALID (a
value other than 0 or 1).

Queue it after the settings it is to keep. It is not sent again after a
reopen, as the Pi keeps it.

```
        ld a,1
        call speech_defaults
```

```
st = speech_defaults(1);
```

### speech_stop

| | |
| :--- | :--- |
| In | - |
| Out | OK |

Drops every utterance this program has queued and not yet had answered,
the one being built included, and sends STOP ahead of everything else in
the queue. STOP empties the daemon's whole queue (every client's), stops
the utterance in progress and silences the output. Settings, a queued list
and a queued close stay. Utterances queued after the call are spoken. It
also ends the program's stream, open or dropped: the next `speech_more`
starts a new one.

```
        call speech_stop
```

```
speech_stop();
```

### speech_close

| | |
| :--- | :--- |
| In | - |
| Out | OK, INVALID inside an utterance begun with `speech_add`, or NOROOM when BYE does not fit in the queue |

Queues BYE behind everything already queued. When its reply arrives, or
the exchange fails, the state is OFF and the queue is empty. After the
reply `joshua link` on the Pi has ended; after a failed exchange it ends by
itself at its idle limit. In state WAIT the state becomes OFF at once, which
ends the retries. The audio is left on. To wait for the close, call
`speech_wait` with A = 0 or watch `speech_state`. In OPENING or UP,
outside an utterance begun with `speech_add`, the call ends the program's
stream, open or dropped, even when it returns NOROOM because BYE did not
fit.

```
        call speech_close
```

```
speech_close();
```

### speech_leave

| | |
| :--- | :--- |
| In | - |
| Out | A = 0, carry clear |

Ends without BYE. The state is OFF at once, nothing is sent and anything
still queued is dropped, so call it once `speech_wait` with A = 0 has
returned with carry clear. `joshua link` stays up on the Pi until its idle
limit, for a later `speech_attach`. The audio is left on.

```
        xor a
        call speech_wait
        call nc,speech_leave
```

```
if (speech_wait(0) == 0) speech_leave();
```

### speech_refresh

| | |
| :--- | :--- |
| In | - |
| Out | OK |

Asks for a STATUS exchange as soon as the link is free. When flag bit 0 of
`speech_state` is clear again, `speech_status` holds the fresh reply.

```
        call speech_refresh
```

```
speech_refresh();
```

### speech_state

| | |
| :--- | :--- |
| In | - |
| Out | A = link state, B = flags, carry clear. Uses AF, B, DE, HL. |

See "States and flags". In C the result is an `unsigned int`: the state in
the low byte, the flags in the high byte.

```
        call speech_state
        cp SP_UP
        jr nz,not_up
        ld a,b
        and 3                   ; work waiting, or own speech playing
        jr nz,still_speaking
```

```
unsigned int s = speech_state();
if ((s & 0xFF) == SP_UP && !(s >> 8 & (SP_F_WORK | SP_F_OWN))) { /* our speech is over */ }
```

### speech_error

| | |
| :--- | :--- |
| In | - |
| Out | A = the last status recorded, Z set if none. Carry clear. Uses AF, HL. |

Returns the most recent status the Pi or the link reported since the
previous call, so the next call returns 0 until something new is recorded.
A status recorded by a tick that interrupts the call is returned by that
call or by the next. Only the most
recent one is kept.

```
        call speech_error
        jr nz,something_failed  ; A = status
```

```
st = speech_error();
```

### speech_error_cmd

| | |
| :--- | :--- |
| In | - |
| Out | A = the command (`JP_CMD_*`) of the status the last `speech_error` returned, or `SP_CMD_LINK` (0xFF). Uses AF. |

Tells which request a status came from: a refused `speech_voice`
(`JP_CMD_VOICE`) from refused text (`JP_CMD_SPEAK`), for example. The
answer stays the same until the next `speech_error` call.

| Status recorded by | Command |
| :--- | :--- |
| A reply from the Pi that is not OK to any request: a setting, STOP, STATUS, MARK, LIST, or a piece or end of an utterance, settings sent again during an open included | That request's command. Part of an utterance can be refused as `JP_CMD_APPEND`, before its `JP_CMD_SPEAK` or `JP_CMD_PHONEME` |
| A failed exchange while UP (TIMEOUT, BADFRAME, NODAEMON) with a request awaiting its reply | That request's command |
| A failed exchange while UP with no request awaiting its reply | `SP_CMD_LINK` |
| An open attempt: no Pi, no HELLO, NODAEMON, a failed exchange during the open, another protocol version | `SP_CMD_LINK` |

TIMEOUT, BADFRAME or NODAEMON against a setting's command is a failed
exchange, not a refusal: the Pi did not turn the setting down, and the
library sends it again after the reopen (see "What the library does on
failures"). Only another
status against that command means the Pi refused it.

`SP_CMD_LINK` also comes back when the last `speech_error` returned 0, and
when there has been no `speech_error` call since `speech_start` or
`speech_attach`. A status `speech_wait` returned is returned again by the
next `speech_error`, so `speech_error_cmd` gives its command after that.

```
        call speech_error
        jr z,no_error
        call speech_error_cmd
        cp JP_CMD_VOICE
        jr z,bad_voice          ; the voice name is wrong
```

```
if (speech_error() && speech_error_cmd() == JP_CMD_VOICE) { /* ... */ }
```

### speech_room

| | |
| :--- | :--- |
| In | - |
| Out | HL = bytes `speech_add` can take now, carry clear. Uses AF, DE. |

```
        call speech_room
```

```
unsigned int n = speech_room();
```

### speech_hello

| | |
| :--- | :--- |
| In | - |
| Out | HL = address of 6 bytes |

The reply to the library's own HELLO in the last open. The bytes are
meaningful once the state has been UP.

| Byte | Contents |
| :--- | :--- |
| 0 | Protocol version of the session (2) |
| 1 | Daemon major version |
| 2 | Daemon minor version |
| 3 | Engines present: bit n set for engine id n |
| 4 | Queue slots (16) |
| 5 | ROM features: bit 0 CTS256A-AL2 (text, `JP_ROM_CTS256A`), bit 1 SP0256-AL2 (`JP_ROM_AL2`), bit 3 SP0256-012 (`JP_ROM_012`), bit 4 Currah MicroSpeech ROM (`JP_ROM_CURRAH`); bit 2 is reserved and reads 0 |

```
        call speech_hello       ; HL = the bytes
```

```
const unsigned char *h = speech_hello();
```

### speech_status

| | |
| :--- | :--- |
| In | - |
| Out | HL = address of 5 bytes |

The last STATUS reply. The library asks for one as its heartbeat, every
200 ms while this program's speech is playing, and after `speech_refresh`.
A tick that takes a new reply rewrites the 5 bytes, so a program whose
interrupt handler ticks reads them with interrupts off, or reads them
twice and uses them when both reads agree. After a STATUS the next request
comes from the queue, so status requests never hold speech back.

| Byte | Contents |
| :--- | :--- |
| 0 | State: 0 idle, 1 speaking |
| 1 | Queue used: jobs accepted and not yet over, including the one playing |
| 2 | Queue free |
| 3 | Engine id selected |
| 4 | Done counter |

```
        call speech_status      ; HL = the bytes
```

```
const unsigned char *s = speech_status();
```

### speech_mark

| | |
| :--- | :--- |
| In | - |
| Out | HL = address of 6 bytes, carry clear |

Says which word of the text is being heard, so that a program can
highlight it or move a mouth in step with the sound. Each call asks for a
MARK exchange as soon as the link is free, in OPENING or UP (in other
states it asks nothing), and returns the last reply, zeros until one has
arrived. A tick that takes a new reply rewrites bytes 0 to 4, as for
`speech_status`. A MARK goes after the library's own STATUS requests,
and after a MARK the next request comes from the queue, so calling it
every tick holds back neither speech nor the flags of `speech_state`.

| Byte | Contents |
| :--- | :--- |
| 0 | Ticket of the utterance being heard; 0xFF when byte 4 is 0 |
| 1, 2 | Character position of the word being heard in that utterance's text, low byte first, counted from 1 |
| 3 | The word's length in characters |
| 4 | 1 while an utterance is being heard, else 0 |
| 5 | Ticket the Pi gave this program's last utterance it accepted; 0 before the first |

Bytes 1 to 3 are 0 before an utterance's first word, and for every
utterance on an engine other than eSpeak NG (engine 0), which alone gives
word positions. For ASCII text, position n is the utterance's n-th byte,
counting every `speech_add` piece and then the `speech_say` bytes. The
reply describes the Pi, not only this program: the word heard belongs to
this program's last utterance when byte 0 equals byte 5 and byte 4 is 1.
Byte 5 changes only when the Pi accepts an utterance, so a program that
reads it before `speech_say`, with none of its own utterances queued or
playing, knows its new utterance has been accepted once byte 5 differs.
`next/examples/ticker.asm`, entry 0x8013, does this.

Call it every 2 to 5 frames: a reply comes back within a tick or two, and
words last a tenth of a second or more. The Pi takes its sound device's
buffer, about 100 ms, off what it has written, so the word changes as it
is heard; how close that is on the Next is still to be measured on the
board.

```
        call speech_mark        ; HL = the bytes
        ld a,(hl)               ; ticket heard
        ld de,5
        add hl,de
        cp (hl)                 ; Z: this program's last utterance
```

```
const unsigned char *k = speech_mark();
if (k[4] && k[0] == k[5]) highlight(k[1] | k[2] << 8, k[3]);
```

### speech_list

| | |
| :--- | :--- |
| In | A = kind, `JP_LIST_*` (below), DE = index of the first name wanted, HL = address of a 255-byte buffer |
| Out | OK, or NOLINK, NOROOM, or INVALID: inside an utterance begun with `speech_add`, or while an earlier list is still pending. Nothing is stored on any of the three. |

Queues LIST, a request for a page of the names the engine has installed,
and returns at once. The tick sends it in call order with the settings and
writes the reply into the buffer; `speech_listed` tells when it is there.
The names are those of the engine selected when the LIST reaches the Pi,
so a `speech_select` or `speech_voice` queued before it applies first.

| Kind | Names |
| :--- | :--- |
| `JP_LIST_VOICES` (0) | The voices `speech_voice` takes. eSpeak NG: the language codes, sorted. SVOX Pico: the installed languages, sorted. SP0256: the voices whose ROMs are installed, in the order `table`, `al2`, `012`, `currah`. TMS5220: `5220`, `5200`, then the installed vocabularies, sorted. |
| `JP_LIST_VARIANTS` (1) | eSpeak NG: the variants, sorted. None on the other engines. |
| `JP_LIST_WORDS` (2) | TMS5220: the words bare names come from (see `speech_voice`), in stored order. None on the other engines, or with no vocabulary. |

The library does not check the kind; the Pi answers an unknown kind with
no names. Through `speech_error`: NOENGINE.

Accepted in OPENING, UP and WAIT, as the settings are. One list at a time:
the buffer must stay where it is, in memory the tick can write, until
`speech_listed` no longer reads `SP_L_PENDING`. The request takes 7 bytes
of the queue until it is answered. `speech_stop` leaves it queued, as it
leaves settings, and a failed exchange sends it again after the reopen.

`speech_wait` with A = 0 returns once the list is answered. A status it
returns may come from a reopen the list survived, so judge the list by
`speech_listed`. A program whose interrupt handler ticks polls
`speech_listed` instead.

`next/examples/voices.asm` prints every voice with RST 0x10. It has no
interrupt handler, so nothing ticks while the ROM waits for a key at
"scroll?", and a wait longer than the idle limit loses the link. It sets
SCR_CT (0x5C8C) to 255 before each name, so the ROM never asks, and puts
it back as found when it ends. A page that holds no name ends the listing,
even when its more byte is 1: the next page would start at the same index.

Reading every page, counting the names:

```
        ld de,0                 ; index of the first name
page:   ld (index),de
        ld hl,buf
        ld a,JP_LIST_VOICES
        call speech_list
        jr c,failed             ; A = status
        xor a
        call speech_wait        ; until it is answered
        call speech_listed      ; HL = buf, B = bytes in it
        cp SP_L_READY
        jr nz,no_list           ; speech_error has the reason
        ld c,(hl)               ; 1: names remain after this page
        ld de,(index)
        dec b
        jr z,done               ; no names: the list ends here
name:   inc hl
        ld a,(hl)               ; the names, each ended by 0
        or a
        jr nz,next
        inc de                  ; a name has ended
next:   djnz name
        dec c
        jr z,page               ; DE = index of the next page
done:   ...
index:  defw 0
buf:    defs 255
```

```
static unsigned char buf[256];          /* the reply, and a 0 after it */

unsigned char list_voices(void)
{
    unsigned int index = 0, s;
    unsigned char *p, *end, st;

    do {
        if ((st = speech_list(JP_LIST_VOICES, index, buf)))
            return st;
        st = speech_wait(0);
        s = speech_listed();
        if ((s & 0xFF) != SP_L_READY)
            return st;
        end = buf + (s >> 8);
        *end = 0;                       /* ends a last name that lost its 0 */
        for (p = buf + 1; p < end; p += strlen((char *)p) + 1, index++)
            show((char *)p);
    } while (buf[0] && (s >> 8) > 1);   /* more remain, and this page held a name */
    return 0;
}
```

### speech_listed

| | |
| :--- | :--- |
| In | - |
| Out | A = list state, B = bytes of the reply in the buffer (1 to 255 when the state is `SP_L_READY`, else 0), HL = the buffer address last given to `speech_list`, carry clear. Uses AF, B, HL. |

| State | Value | Meaning |
| :--- | :--- | :--- |
| `SP_L_NONE` | 0 | No list asked for since `speech_start`, `speech_attach` or `speech_restart` |
| `SP_L_PENDING` | 1 | Asked for, not yet answered |
| `SP_L_READY` | 2 | The reply is in the buffer |
| `SP_L_FAIL` | 3 | The Pi refused it (`speech_error` has the status, and `speech_error_cmd` then gives `JP_CMD_LIST`), or the state reached OFF or DOWN before it was answered |

Reading it changes nothing. READY and FAIL stay until the next
`speech_list`, `speech_start`, `speech_attach` or `speech_restart`.

When READY, the buffer holds the reply: byte 0 is 1 when names remain after
those in it, else 0, then whole names, each ended by 0x00. The next page
starts at the index plus the number of names received, which the program
counts. An index at or past the end gives byte 0 as 0 and no names. In
every other state the buffer's contents are undefined: a reply being read,
or a damaged one, may have written to it.

It only reads, so the tick's handler may call it while the main program
uses the other calls, as with `speech_state`. In C the result is an
`unsigned int`: the state in the low byte, the bytes in the high byte.

```
        call speech_listed
        cp SP_L_READY
        jr nz,not_yet           ; HL = the buffer, B = its bytes
```

```
unsigned int s = speech_listed();
if ((s & 0xFF) == SP_L_READY) { /* s >> 8 bytes at buf */ }
```

### speech_audio

| | |
| :--- | :--- |
| In | A = 0: audio off (Next register 0xA2 = 0x02). Any other value: on (0xD2). |
| Out | A = 0, carry clear. Uses AF. |

Works in any state and from any context: it writes the register with the
NEXTREG opcode and touches no port. The library turns the audio on each
time the link comes up. A soft reset turns it off.

```
        xor a
        call speech_audio       ; Pi audio off
```

```
speech_audio(0);
```

### speech_pump

| | |
| :--- | :--- |
| In | BC = milliseconds, 0 to 65532 (0 returns at once) |
| Out | A = 0, carry clear |

Waits 4 milliseconds in a loop scaled by the CPU speed in Next register
0x07, calls `speech_tick` with A = 4, and repeats for the time asked,
rounded up to a multiple of 4. It is for programs with nothing else to
tick from. It works with interrupts on or off and uses no port 0x243B or
0x253B.

The wait allows for the time of a tick that has nothing to send. A tick
that sends a request takes longer, and that time comes on top: measured in
the test harness, one second pumped with the link up and idle takes one
second at 3.5 MHz and at 28 MHz, and the 10 seconds of retries after a
FULL answer take about 10.5 seconds at 3.5 MHz. The library's timeouts
stretch by the same amount.

```
        ld bc,100
        call speech_pump
```

```
speech_pump(100);
```

### speech_wait

| | |
| :--- | :--- |
| In | A = 0: until everything queued is sent and answered. A = 1: until this program's speech has also finished playing. |
| Out | Carry clear, A = 0. Or carry set and A = the status recorded during the wait, or NOLINK if it ended in WAIT or DOWN with none recorded. |

Pumps until the condition holds: flag bit 0 clear for A = 0, bits 0 and 1
both clear for A = 1. It also returns as soon as the state is OFF, WAIT or
DOWN, so one call covers one open attempt and a missing Pi is reported in
about 3 seconds. A status it returns stays readable with `speech_error`.
A = 1 has no time limit of its own: it lasts as long as the speech does.

Called in state WAIT it returns at once. A program that wants to wait
through the retries pumps for the wait between attempts and calls it again:

```
again:  xor a
        call speech_wait
        jr nc,ready
        call speech_state
        cp SP_WAIT
        jr nz,gave_up           ; DOWN, or a refused request
        ld bc,1000
        call speech_pump
        jr again
```

```
st = speech_wait(1);
```

## Commands the library does not send

- ROMS, which makes the daemon read its ROM and vocabulary folders again.
  `joshua rom install` and `joshua vocab install` on the Pi send it. The
  ROM bits in byte 5 of `speech_hello` are those the daemon held at the
  last open; a program that must see ROMs installed while it runs opens the
  link again.
- CURRAH, which turns a Currah MicroSpeech string or key code into the
  bytes the Currah unit would speak, without speaking them. To speak a
  Currah string, select the SP0256 with the voice `currah` and pass the
  string to `speech_say`.

## Library version

`SP_LIB_MAJOR` and `SP_LIB_MINOR` (0 and 6) are defined in `speech.asm`,
`speech.h` and `speech.bas`. They are the Joshua release in which the
library last changed behaviour or size, so a program can report which
library it carries. The library sends them to the Pi in its HELLO, where
the daemon logs them, so that a later daemon can tell which library a
program was built with.

## States and flags

| State | Value | Meaning |
| :--- | :--- | :--- |
| `SP_OFF` | 0 | Not started, or closed |
| `SP_OPENING` | 1 | The open sequence is running |
| `SP_UP` | 2 | The link is up |
| `SP_WAIT` | 3 | An open attempt failed; another follows in 10 seconds |
| `SP_DOWN` | 4 | Given up. `speech_error` holds the reason. Only `speech_start`, `speech_attach` or `speech_restart` leaves it |

| Flag bit | C name | Set when |
| :--- | :--- | :--- |
| 0 | `SP_F_WORK` | Work is waiting: something is in the queue, a request awaits its reply, a stop, refresh or mark is pending, or the state is OPENING |
| 1 | `SP_F_OWN` | An utterance of this program is accepted by the Pi and not yet finished, as of the last STATUS |
| 2 | `SP_F_SPEAKING` | The Pi reports that it is speaking, for any client, as of the last STATUS |

In OFF and DOWN all three read 0. When an exchange fails and the library
reopens the link, bit 1 stays set: the Pi goes on playing, and the first
STATUS after the reopen brings it up to date. Bit 1 clears when the Pi
reports this program's utterance done, or nothing waiting or playing at
all. Both bits clear when an open attempt fails.

Calls made in a state that cannot take them:

| State | `speech_add`, `speech_say`, `speech_phoneme`, `speech_more` | `speech_select`, `speech_param`, `speech_voice`, `speech_defaults`, `speech_list` | `speech_stop`, `speech_close`, `speech_refresh`, `speech_mark` |
| :--- | :--- | :--- | :--- |
| OFF, DOWN | NOLINK, nothing stored | NOLINK, nothing stored | OK, nothing sent; `speech_stop` still ends the stream and the utterance being built |
| WAIT | NOLINK, nothing stored | Queued | `speech_stop`, `speech_refresh` and `speech_mark` OK and nothing sent, but `speech_stop` ends the stream and the utterance being built; `speech_close` goes to OFF at once |
| OPENING, UP | Queued | Queued | Accepted |

The state is judged before the arguments: in OFF and DOWN the answer is
NOLINK whatever was passed.

### Leaving DOWN

DOWN follows 8 failed open attempts in a row, about 90 seconds without a
Pi. A Pi still starting, or Joshua installed or restarted while the program
runs, can take longer. Only `speech_start`, `speech_attach` or
`speech_restart` leaves DOWN, so a program that should recover calls one:
when `speech_state` gives `SP_DOWN`, wait as long as suits the program, for
example 10 seconds, then call it with the same idle limit. A program that
makes all its library calls from the tick's handler calls `speech_restart`
there, in place of a tick: it touches no port, so it is safe whatever the
handler interrupts. All three begin with an empty queue and no remembered
settings: set again what the program needs.

## The queue

The library keeps one queue of what the calls asked for, in call order:
settings, lists, the pieces of utterances, utterance ends and the close.
Its size is `SP_QUEUE_SIZE` bytes.

- Each call's record has a 4-byte header. An utterance of n bytes queued
  with one `speech_say` takes n + 8 bytes; each further `speech_add` piece
  takes 4 more. `speech_room` gives the bytes the next `speech_add` can
  take.
- An utterance stays in the queue until its SPEAK or PHONEME has a final
  answer, because it may have to be sent again. One utterance therefore
  cannot be longer than the queue can hold.
- A call whose bytes do not fit returns NOROOM and stores nothing. The
  program can try again after some ticks, when replies have made room.
  Room is not made for an utterance still being built with `speech_add`
  that fills the queue by itself: end it with `speech_say` or drop it with
  `speech_stop`.
- A setting or a list stays until its reply arrives.
- When an utterance is discarded (`speech_stop`, or an answer that is not
  OK), every piece of it goes, including pieces added afterwards up to and
  including its `speech_say` or `speech_phoneme`. Those later calls still
  return OK.
- A failed open attempt discards every utterance queued, and their room is
  free again within a few ticks. If one was still being built with
  `speech_add`, the next call that would continue it returns NOLINK and
  the utterance is over; the call after that starts a new one.

A program that builds the next utterance while the last one waits for its
answer, such as one that speaks each message as it is printed, needs room
for two: `SP_QUEUE_SIZE` of at least twice the longest utterance's bytes
(n + 8, and 4 more for each further `speech_add` piece), plus each setting
that can be waiting (4 + its payload). The default 1100 holds two
utterances of about 500 bytes. When `speech_room` is too small in the
middle of an utterance, end it there with a `speech_say` of 0 bytes
(`speech_room` always keeps room for that end) and go on in a new utterance
once there is room. Each utterance is spoken on its own, so break where a
pause sounds natural, at the end of a sentence or clause. Room comes back
as earlier utterances are answered; an utterance that fills the queue by
itself never gets more.

An utterance travels as several requests of at most 64 bytes each, one per
tick at most, each answered before the next is sent. A 1024-byte utterance
takes more than 20 exchanges.

### Streams

A stream is engine data longer than one utterance, sent with `speech_more`
in pieces of up to 1023 bytes and ended with `speech_phoneme`. The Pi plays
the pieces on from one another as one sound. A piece of n bytes takes
n + 10 bytes of the queue.

- Streams are for continuous data sent promptly. The Pi never waits for a
  piece: if the next one has not arrived when the last has played, the
  sound stops there and goes on when it comes. Queue the next piece as soon
  as there is room; with the default queue size two pieces of about 500
  bytes fit, one playing while the next is sent.
- A piece answered FULL is sent again every 500 ms with no time limit: a
  stream that fills the Pi's 16 jobs waits while the earlier pieces play,
  and a long SP0256 piece can play for over a minute. `speech_stop` or a
  failed link ends the wait. Once `speech_close` has queued BYE, a piece
  answered FULL keeps the 10-second rule, so the close is not held up for
  ever. AUDIOBUSY and AUDIOLATE always keep the 10-second rule.
- A piece is lost when it is answered other than OK after its retries, or
  is discarded, and when the link reopens while the stream is open (a new
  session holds no stream). The status is recorded for `speech_error`. The
  library then drops the rest of the stream: later `speech_more` calls and
  the `speech_phoneme` that ends the stream store nothing and return OK,
  and pieces already queued, up to the next first piece, are not ended as
  pieces. Their bytes still go over the link as APPEND requests, but no
  PIECE request follows them, so nothing of them plays. A first piece
  still queued at a reopen is sent on the new session, with any continuing
  pieces queued behind it; the Pi ends that stream at its next job on the
  same engine.
- Ending early: a `speech_phoneme` of 0 bytes, with nothing added before it
  with `speech_add`, ends an open stream with an empty last piece, and ends
  a dropped one sending nothing. A program that gives up on a stream after
  an error ends it this way, so that its next `speech_phoneme` is an
  ordinary utterance. With no stream, an empty `speech_phoneme` is INVALID
  as before. `speech_stop` and `speech_close` also end the stream.
- `speech_add` bytes count toward the piece they begin. A piece begun with
  `speech_add` is sent twice over the link when it ends, as its flags byte
  has to go first; a piece in one `speech_more` is sent once.
- `speech_say` while a stream is open is an ordinary SPEAK. On the
  stream's engine it ends the stream on the Pi, whose later pieces then
  play nothing; keep text out of a stream.

## Settings after a reopen

The library remembers what the Pi last accepted: the engine, the voice and
each parameter. When the link has been lost and opened again it sends them
again before anything else, so the program's later speech uses the same
engine and voice. Only the selected engine's settings come back. On the
first open nothing is remembered, and the link starts with the engine named
in `/etc/joshua.conf` on the Pi and each engine's own default voice and
parameters, or with those stored by `speech_defaults`. DEFAULTS itself is
not sent again.

## What the library does on failures

Opening: an attempt sends a line-kill character, waits 400 ms, sends another,
types `joshua link N` on the Pi's console and looks for the HELLO reply for
up to 2 seconds. No line terminator is sent before the command, so nothing
left in the Pi shell's input is run. It then sends its own HELLO, which
carries the protocol version it speaks (2), client kind 0 and the library
version (see "Library version"); byte 0 of the reply is the protocol version
of the session.

| Event | What the library does |
| :--- | :--- |
| An open attempt fails: no HELLO in 2 seconds, the daemon is not running (NODAEMON), or the confirming exchange fails | Empties both UART buffers, discards every queued utterance (settings and a list stay), records NOLINK, NODAEMON or TIMEOUT; SPEED in place of NOLINK when the UART reported framing errors during the attempt. State WAIT for 10 seconds, then another attempt. After 8 failed attempts in a row, state DOWN. |
| The reply to the library's own HELLO gives a protocol version other than 2, as a later daemon that no longer serves protocol 2 does | State DOWN with NOLINK at once, no further attempts |
| The link has been UP for 10 seconds | The count of failed attempts returns to 0. A link that comes up and fails sooner counts as a failed attempt, but reopens at once. |
| No complete reply 250 ms after a request was written (1000 ms for SPEAK, PHONEME and PIECE). A LIST reply that has begun is not timed out while each tick reads some of it: the 250 ms run from the last tick that did. | Failed exchange |
| A reply with a bad checksum, for another request, of the wrong length (for LIST, an OK reply with no payload), or with status BADFRAME or NODAEMON | Failed exchange |
| Failed exchange while UP | Empties both buffers, records TIMEOUT, BADFRAME or NODAEMON, and reopens at once. An utterance whose SPEAK, PHONEME or PIECE was awaiting its reply is discarded, as it may already be queued on the Pi. An utterance still being sent is sent again from its start after the reopen. A setting, a LIST or a STOP awaiting its reply is sent again; the list stays pending. An open stream is dropped (see "Streams"). |
| SPEAK, PHONEME or PIECE answered FULL, AUDIOBUSY or AUDIOLATE | Sent again every 500 ms. After 10 seconds of that the utterance is discarded and the status recorded. A PIECE answered FULL has no time limit until `speech_close` has queued BYE. |
| An utterance answered INVALID, NOROM, NOENGINE or AUDIOERR | The utterance is discarded and the status recorded. A lost piece drops the rest of its stream. |
| A setting answered other than OK | The status is recorded; the queue goes on |
| A LIST answered other than OK | The status is recorded with `JP_CMD_LIST` as its command, `speech_listed` reads FAIL, and the queue goes on |
| The state reaches OFF or DOWN with a list pending | `speech_listed` reads FAIL |
| The close answered, or its exchange failed | State OFF, the queue is emptied. A failed close records its status. |

The library does not tell the program at the moment of a failure. A
program that cares polls `speech_error` now and then, or after
`speech_wait`.

## The idle limit and resets

`joshua link` on the Pi holds the Pi's console while it runs. The idle
limit given to `speech_start` is how long it stays without a request before
it exits and gives the console back. While speech is still queued or
playing on the Pi the limit does not run out: it runs again in full from
the end of the speech.

- A program that keeps ticking keeps its link. With a limit of N seconds
  the library sends a STATUS when N * 250 ms have passed since the last
  reply, so silence never reaches the limit.
- A program ended by a reset stops ticking. `joshua link` exits N seconds
  after its last reply, or after the end of the speech it had queued, and
  the console is free. With the recommended 10, that is 10 seconds after
  the reset when nothing is speaking.
- A program that stops ticking for longer than the limit, for example with
  a long `DI`, loses the link. Its next request goes to the Pi's shell,
  escaped and inert, gets no reply, and the library reopens. Speech asked
  for in that time is sent after the reopen, except an utterance whose
  SPEAK was awaiting its reply.
- 0 means no limit and no heartbeat. It is not recommended: a reset then
  leaves `joshua link` holding the console until the next program opens a
  link.

After a soft reset Next register 0xA2 reads 0x02 (Pi audio off) and the UART
select is back on the ESP. The prescaler and the frame register are kept,
but Next register 0x7F reads 0xFF after a soft reset when the Pi is not at
115200, so `speech_start` sets 115200 and the open attempts fail: with
SPEED when the UART reported framing errors during the attempt, NOLINK
otherwise. Switch the Next off and on: the Pi's console starts at 115200
again (see "UART speed and video timing"). A `joshua link` still running
when a program opens a link is dealt with by the open sequence, which sends
the line-kill character and waits before it starts a new one.

## Sharing a link between programs

Opening a link takes the line kill, a 400 ms quiet, the command and the Pi
starting `joshua link`. A program run again and again, such as
one launched from a BASIC loop, can skip that:

- It starts with `speech_attach` instead of `speech_start`.
- It ends with `speech_wait` (A = 0) and then `speech_leave` instead of
  `speech_close`.

The next program to call `speech_attach` within the idle limit gets the
same `joshua link` and the same Pi session, with the engine, voice and
parameters the last program left. The library's own memory of them starts
empty, so a program that needs a setting sets it. A short idle limit, such
as 3, frees the Pi's console soon after the last program.

A kept link keeps the idle limit it was opened with, but the library's
heartbeat follows the limit passed to `speech_attach`. Programs that share
a link pass the same limit: one that passes a longer limit than the
opener's can go quiet long enough for `joshua link` to exit, and an
utterance sent then is lost.

Once the limit
has passed, or after `speech_close`, `speech_attach` opens a new link as
`speech_start` does, and that session starts from `/etc/joshua.conf` or
from what `speech_defaults` stored.

## Who may call what

- `speech_tick` may be called from an interrupt handler or from the main
  loop. It must not interrupt itself.
- `speech_tick` may interrupt any other library routine at any instruction.
- The other routines must not interrupt each other. Call them all from the
  main program, or all from the same interrupt handler as the tick. The
  exceptions are `speech_state`, `speech_status`, `speech_mark`,
  `speech_refresh` and `speech_listed`: the tick's handler may call them
  while the main program uses the others, as `next/examples/ticker.asm`
  does with `speech_mark`. A `speech_mark` or `speech_refresh` that
  interrupts another of the two can lose or add one request, which the next
  call puts right.
- `speech_start`, `speech_attach`, `speech_pump` and `speech_wait` read and
  write Next registers with the NEXTREG opcodes only. No routine in the
  library reads or writes port 0x243B or 0x253B, so they may be called with
  interrupts on, whatever the handler does with those ports.
- `speech_restart` touches no port. Like `speech_tick`, it may be called
  from the tick's handler, in place of a tick, while the main program makes
  no library call.
- `speech_pump` and `speech_wait` call the tick themselves. A program whose
  interrupt handler calls the tick must not use them.
- While a tick runs, the Pi UART is selected on the UART ports, and
  `speech_start` and `speech_attach` select it for a few instructions. All
  three put the selection back as found. A handler that can interrupt them
  and uses the ESP UART must select it itself and put the selection back.

## Status codes

Returned by a call, or recorded for `speech_error`.

| Code | Name | From | Meaning |
| :--- | :--- | :--- | :--- |
| 0x00 | OK | calls | Done, or queued |
| 0xF0 | TIMEOUT | `speech_error` | An exchange failed: no reply in time, a damaged reply, a reply to another request, or a Tx buffer that did not empty. The library reopens. |
| 0xF1 | NOLINK | calls, `speech_error` | From a call: the state cannot take it. Recorded: an open attempt found no Pi, or the Pi speaks another protocol version. |
| 0xF2 | NOROOM | calls | The library's queue has no room for the call. Nothing was stored. |
| 0xF3 | SPEED | `speech_error` | An open attempt found no Pi, and the UART reported framing errors meanwhile: the Next and the Pi run the link at different speeds, as after a hard reset of the Next with the Pi at 460800 from `.p3 -b`. Switch the Next off and on: the Pi's console starts at 115200 again; `.p3 -q` does not find a Pi at 460800. A Pi at a much higher speed, such as 1500000, delivers nothing and gives NOLINK. Recorded in place of NOLINK, never of another status, so a program that compares `speech_error` with NOLINK to report a missing Pi meets SPEED in this case. |
| 0xF6 | AUDIOLATE | `speech_error` | The audio device took longer than 750 ms to open, for 10 seconds of retries. Not spoken. |
| 0xF7 | AUDIOERR | `speech_error` | The audio device could not be opened. Not spoken. |
| 0xF8 | NOROM | `speech_error` | The request needs a user-supplied ROM that is not installed: the SP0256 voice's own ROMs, or the CTS256A-AL2 for SP0256 text. Also an SVOX Pico language that is not installed. |
| 0xF9 | NODAEMON | `speech_error` | `joshua link` cannot reach the daemon |
| 0xFA | AUDIOBUSY | `speech_error` | Another program on the Pi held the audio device for 10 seconds of retries. Not spoken. |
| 0xFB | NOENGINE | `speech_error` | The engine is not installed |
| 0xFC | BADFRAME | `speech_error` | A request's checksum was wrong at the Pi. The library reopens. |
| 0xFD | FULL | `speech_error` | The daemon's queue (16 jobs) stayed full for 10 seconds of retries. Not spoken. A stream piece is retried without limit instead, until `speech_close` has queued BYE. |
| 0xFE | INVALID | calls, `speech_error` | From a call: a length out of range, a voice name the library does not send, a setting, list or close inside an open utterance, or a list while another is pending. Recorded: an unknown id or value, or data the engine or voice does not take. |

## Request bytes on the UART

Every byte of a request after its first is sent escaped when the Pi's shell
would act on it: a byte below 0x20, 0x7F, or one of
`" $ & ' ( ) ; < > \ | }` and the backquote goes as 0x7D followed by the
byte with bit 7 set. A request that reaches the shell because `joshua link`
has gone therefore holds no line end, command separator, redirection, quote
or substitution: it stays in the shell's line as one word, which the next
open attempt clears with its line-kill characters. The library does this
itself; callers pass text and data unchanged. Replies are not escaped.
The escaped set is the characters BusyBox ash, AlpineNext's console shell,
acts on. Another shell would need more: bash adds ! and braces. Another
program that writes to the Pi's console after a lost link should send 0x15
first.

A request is at most 64 bytes on the wire and is written to the UART's
64-byte Tx buffer whole, in one tick, when that buffer is empty. The
hardware then sends it whatever the CPU does next, so a paused or
interrupted program never leaves half a request on the line.

## UART speed and video timing

The UART's speed is the system clock divided by its prescaler. The library
never changes a link speed that is already set up: if Next register 0x7F is
not 0xFF, `speech_start` keeps the prescaler and frame register as a tool
such as `.p3` left them. If it is 0xFF, `speech_start` sets 115200 baud with
the prescaler for the video timing, read from Next register 0x11 bits 2:0:

| Video timing | System clock, MHz | Prescaler |
| :--- | :--- | :--- |
| 0 (VGA 0, and HDMI) | 28.000 | 243 |
| 1 | 28.571 | 248 |
| 2 | 29.464 | 256 |
| 3 | 30.000 | 260 |
| 4 | 31.000 | 269 |
| 5 | 32.000 | 278 |
| 6 | 33.000 | 286 |

A write of 7 to Next register 0x11 is stored as 0. Use 115200: on a KS3,
`.p3 -b` to a higher speed sets the Pi's console to it, but the open
attempts fail, and `.p3 -q` does not find the Pi at that speed. Switching
the Next off and on starts the Pi's console at 115200 again.

A reopen does not set the speed again. If the video timing changes while
the program runs, call `speech_start` again. The prescaler `.p3` set matches
the video timing it was set in: if the video timing changes after `.p3 -q`,
the old prescaler no longer matches and the open attempts fail. Run
`.p3 -q` again.

`speech_pump` and `speech_wait` count their milliseconds in T-states for a
28.000 MHz system clock. At the other video timings their time runs up to
15 percent short.

## Confirmed on a board

Run on a KS3 at core 3.03.03, HDMI:

- The tick called from an IM 2 frame interrupt, at 50 Hz and at 60 Hz.
- The reopen after a lost link, and the heartbeat against the idle limit.
- The NEXTREG opcode write of register 0xA2 from inside an interrupt
  handler.
- The NEXTREG start-up of `speech_start` and `speech_attach`, with NR 0x7F
  at 0xFF and at another value.
- `speech_pump` timing at each CPU speed: 2000 ms took 104, 102, 101 and
  100 frames at 3.5, 7, 14 and 28 MHz, at 50 Hz.
- An utterance copied across the end of the queue, heard whole.
