<!-- SPDX-License-Identifier: MIT -->
# Joshua user guide

Joshua is speech synthesis for the ZX Spectrum Next. The Next sends text over
its Pi UART to the Raspberry Pi Zero in the Next's Pi socket, the Pi speaks
it, and the sound plays through the Next's own audio outputs. This guide
covers installing a release and first use. The [reference](reference.md)
holds the detail: every option, engine and message, and the Pi side.

With nothing added, Joshua speaks English, French, German, Spanish and
Italian with eSpeak NG, British English with SVOX Pico, and SP0256
allophones with its `table` voice.

## What you need

- A ZX Spectrum Next with core 3.03.03 or later, running NextZXOS.
- A Raspberry Pi Zero or Zero 2 W in the Next's Pi socket, running AlpineNext
  0.5.8 or later from its own SD card. The original NextPi distribution is
  not supported.
- AlpineNext's dot commands in `C:/dot` on the Next, in particular `.p3`.
  AlpineNext's `1_setup.bas` copies them there.
- For Currah MicroSpeech programs only: NextZXOS's own stock `48.rom` in
  `c:/machines/next`.

## Speech ROMs

Some voices need files that Joshua does not ship: speech ROM images, more
SVOX Pico languages and Talkie vocabularies. You get them yourself if you
want what they give; everything else works without them.

| You get it yourself | Gives | Put it in | Details |
| :--- | :--- | :--- | :--- |
| CTS256A-AL2 ROM | English text on the SP0256 engine | `joshua\roms` | [Speech ROMs](reference.md#speech-roms) |
| SP0256-AL2 ROM | the exact `al2` voice | `joshua\roms` | [Speech ROMs](reference.md#speech-roms) |
| SP0256-012 ROM | the exact `012` voice | `joshua\roms` | [Speech ROMs](reference.md#speech-roms) |
| Currah MicroSpeech program ROM | the `currah` voice and Currah MicroSpeech programs, with the SP0256-AL2 | `joshua\roms` | [Speech ROMs](reference.md#speech-roms) |
| SVOX Pico languages (`en-US`, `de-DE`, `es-ES`, `fr-FR`, `it-IT`) | more SVOX Pico voices | `joshua\pico` | [SVOX Pico](reference.md#svox-pico) |
| Talkie sketches | TMS5220 words by name | `joshua\talkie` | [TMS5220 speech](reference.md#tms5220-speech) |
| Your own `.lpc` words | your own TMS5220 words | `joshua\talkie` | [Your own words](reference.md#your-own-words) |

**For more information on these please go to [condact.xyz](https://condact.xyz/text-to-speech)**

Put the files in those folders before you run `install.bas`, or add them
later and run it again. `roms` takes up to 8 files, each 8K or smaller;
`pico` up to 12 files, the two files of each language as downloaded; and
`talkie` up to 12 files. The file names in `roms` do not matter. A voice
whose ROM is missing gives "ROM not installed".

## Install

The release is a zip. Unzipped, it is a folder `joshua-<version>`, where
`<version>` is the release version, for example 0.6 or 0.6.1, with these
parts:

- `READ-ME-FIRST.txt`, a short list of these parts
- `LICENSE-MIT`, `LICENSE-GPL3` and `LICENSING.md`, the licences
- `joshua`, the folder for the Next's SD card
- `docs`, this guide, the reference and the developer documentation, to read
  on a PC
- `dev`, the speech library, its examples, the protocol constants and the
  Talkie-to-.lpc converter (`scripts\lpc-from-talkie.py`), for your own
  programs (see [library.md](library.md))

The `joshua` folder holds:

- `SPEAK`, the `.speak` dot command
- `JSEND`, the dot command the installer uses to send files over the SPI link
- `JSPI`, the small program the installer sends to the Pi to receive them
- `install.bas`, `update.bas` and `uninstall.bas`
- `demo.bas`, a demo of the voices (see "Demo")
- `joshua-pi-<version>.zip`, the package for the Pi
- `roms`, an empty folder for your speech ROMs
- `pico`, an empty folder for more SVOX Pico languages
- `talkie`, an empty folder for TMS5220 vocabularies: Talkie sketch files
  (`.ino`) and `.lpc` files
- `currah`, with `CURRAH` and `currah.bas`, for Currah MicroSpeech programs
  (see "Currah MicroSpeech programs")
- `examples`, example programs ready to run (see "Examples")

To install:

1. Put any speech ROMs, Pico languages and Talkie files in the `joshua`
   folder's `roms`, `pico` and `talkie` folders (see "Speech ROMs"). You can
   skip this and add them later.
2. Copy the `joshua` folder, not the `joshua-<version>` folder around it, onto the
   Next's SD card, for example to `C:/joshua`. Any drive and folder will do.
   Keep the names and the folder layout inside it as they are. `docs` and
   `dev` stay on the PC. Over the serial link the installer needs about 2 MB
   free on `C:` while it runs; over the SPI link, about 100 KB.
3. Start the Next with the Pi in its socket, and wait 90 seconds for the Pi
   to start.
4. In the NextZXOS Browser, open that folder and press ENTER on
   `install.bas`. It starts by itself. Then press no key until it ends: a key
   press can stop a transfer. It takes about 1 minute on a board whose core
   gives the Pi its SPI link (Issue 4 and 5 boards) and about 5 minutes over
   the serial link otherwise, more with Pico and Talkie files; the program
   chooses.
5. It ends with one screen like this:

   ```
   Joshua install
   OK <version>
   Joshua <version> installed
   ROMs: cts256a al2 012 currah
   Pico: en-GB
   Talkie: acorn ti99
   AL2.BIN: installed al2
   SPEAK installed
   Currah: 48.rom OK
   Try it: .speak Hello
   Press any key
   ```

   `OK` and the version mean that the Pi side is installed. The lines below
   them list the ROMs and Pico languages the Pi holds, the Talkie
   vocabularies installed from this run's `talkie` files (no `Talkie:` line
   when none were sent), and what happened to each ROM file sent. "What the installer shows" in the
   reference explains every line
   ([reference.md](reference.md#what-the-installer-shows)).
6. Press any key. The Next goes to the NextBASIC editor. Try it:

   ```
   .speak Hello
   ```

Running the installer again is safe: it keeps your settings and the ROMs,
Pico languages and Talkie vocabularies already on the Pi. Each run saves a
record of its steps in the `joshua` folder: `install.dat`, `update.dat` or
`uninstall.dat`. Send it with a problem report.

### If the install fails

The end screen says what happened. Nothing is changed on the Next unless the
Pi reported `OK`. The common cases:

| The end screen shows | What to do |
| :--- | :--- |
| `Pi not found. Wait 90 s after power-on, then run this again.` | Check that the Pi is in its socket with its card in, wait until it has started, and run the program again. If the SD card file browser in the Pi's web interface is connected, disconnect it first. |
| `No answer from the Pi. Wait 90 s after power-on, then run this again.` | The same. Also press no key while the program runs. |
| `Stopped by BREAK. Nothing was changed on the Next.` | Run the program again, and press no key while it runs. |
| `ROM transfer failed. Nothing was installed.`, `Pico transfer failed. Nothing was installed.` or `Talkie transfer failed. Nothing was installed.` | Run the program again, and press no key while it runs. |
| `The Pi did not finish. Nothing was changed on the Next. Run this again.` | Run it again. If it repeats, read the log (see the reference). |

Every other message, and how to read the log, is under "If the install
fails" in the reference ([reference.md](reference.md#if-the-install-fails)).

## Using .speak

```
.speak [options] [text]
```

| Command | What it does |
| :--- | :--- |
| `.speak Hello` | Says "Hello" with the default engine and voice. |
| `.speak -w Game over` | Says it and waits until the speech has finished. |
| `.speak "Ready: press a key"` | Text with a colon must be in quotes: BASIC ends a dot command at a colon. |
| `.speak -v fr Bonjour` | French, with eSpeak NG. |
| `.speak -v en+f3 Hello` | An eSpeak NG voice with a variant, here a female one. |
| `.speak -e pi Hello` | SVOX Pico. |
| `.speak -p 200 -s 160 Hello` | A higher pitch and a faster speed. |
| `.speak -e sp -a HH1 EH LL OW` | SP0256 allophones by name, on the `table` voice, which needs no ROM. |
| `.speak -q` | Stops the speech. |
| `.speak -i` | Prints the daemon's version, the engines and the speech ROMs installed. |
| `.$ speak t$` | Speaks the string variable `t$`. |

The options:

| Option | Meaning |
| :--- | :--- |
| `-e eng` | Engine: `es` (eSpeak NG), `pi` (SVOX Pico), `sp` (SP0256) or `tm` (TMS5220). |
| `-v name` | Voice: for eSpeak NG a language code such as `en` or `fr`, with an optional variant such as `+f3`; for SVOX Pico a language such as `en-GB`; for the SP0256 `table`, `al2`, `012` or `currah`; for the TMS5220 the chip or a vocabulary. |
| `-p n`, `-s n`, `-V n` | Pitch, speed and volume, 0 to 255. 128 is the normal pitch and speed, 255 full volume. |
| `-w` | Wait until the speech has finished. BREAK ends the wait and stops the speech. |
| `-q` | Stop the speech and empty the queue. |
| `-i` | Print the daemon information. |
| `-l` | List the voices of the engine. |
| `-x`, `-a`, `-f file` | Send engine data in hex, SP0256 allophone or TMS5220 word names, or a file of engine data. |
| `-k [n]` | Keep the link up, so that the next `-k` run starts at once. |
| `-S`, `-R` | Store the settings for every new session; go back to the defaults. |
| `-b v` | Set the integer variable `%v` to 0 when nothing is playing or queued, otherwise above 0. |
| `--` | The text follows: for text that starts with a dash, or with a number after `-k`. |
| `-h` | Print the help. |

Options last for that one run: the next run starts again from the defaults,
unless `-S` has stored others or `-k` has kept the link up. Every option in
full, the rules for the command line and the limits are under ".speak in full"
in the reference ([reference.md](reference.md#speak-in-full)).

- Send text in lower case: SVOX Pico spells out short words written in
  capitals, such as YOU and IS, letter by letter.
- eSpeak NG gives a faint click on some consonants, such as the x in "fox".
  It is in eSpeak NG's own output and is not a fault in the link or the Pi.

From a BASIC program:

```
10 .speak -w Welcome to the game
20 LET s=1500: LET t$="Your score is "+STR$ s
30 .$ speak t$
```

Each `.speak` opens the link and closes it, which takes about half a second.
A program that speaks often can keep the link up with `-k`: see "Speech from
a BASIC loop" in the reference
([reference.md](reference.md#speech-from-a-basic-loop)).

## Demo

Once Joshua is installed, press ENTER on `demo.bas` in the `joshua` folder. Its
menu plays the voices of the eSpeak NG, SP0256 and TMS5220 engines. Press 1
to 7 for an item, or Q to quit:

1. eSpeak NG in each language the package holds: English, American English,
   French, German, Spanish and Italian.
2. eSpeak NG variants, then the Klatt synthesiser.
3. English text on the `sp0256` engine, through the CTS256A-AL2.
4. SP0256 allophones written by name, on the `table` voice.
5. The ROM voices: `al2`, `currah` and `012`.
6. A line typed while it is spoken: the text is queued with `-k`, and
   `.speak -k -b s` is run again and again until `%s` reads 0. At the end it
   shows how many of those checks ran and how long each took.
7. Talkie words by name on the `tms5220` engine, from the `acorn`, `ti99`
   and `large` vocabularies.

Each line shows the `.speak` options it uses, then its text. BREAK stops the
speech and goes back to the menu. After BREAK or an error the menu shows
`Stopped:` and the error report. Items 3 and 5 need speech ROMs (see
"Speech ROMs"), and item 7 needs those vocabularies installed from the
`talkie` folder (see [TMS5220 speech](reference.md#tms5220-speech)). When a
line cannot play, the demo runs `.speak -q` to see whether the Pi answers:

- `Not played: needs` and a ROM or engine: the Pi answered, so the line's ROM,
  voice or engine is missing. The demo goes on to the next line.
- `No answer. Is the Pi started and Joshua installed?`: `.speak -q` failed as
  well. The item ends.

## Examples

The `examples` folder of the `joshua` folder holds the programs of the speech
library, each ready to run. Joshua must be installed first. In the Browser,
open the file named in the last column:

| Folder | Program | What it does | Open |
| :--- | :--- | :--- | :--- |
| `asm` | `hello` | Starts the link, says a phrase, waits for it and closes. | `hello.bas` |
| `asm` | `game` | A small game that speaks from its frame interrupt and never waits. | `game.bas` |
| `asm` | `ticker` | Says a sentence and colours each word as it is heard. | `ticker.bas` |
| `asm` | `voices` | Lists the voices of the selected engine, one a line. | `voices.bas` |
| `asm` | `chip` | Speaks SP0256 allophone codes, then a stream, with the voice `table`. | `chip.bas` |
| `c` | `hello` | The `hello` program written in C. | `hello.bas` |
| `boriel` | `hello`, `game` | The same two programs written in Boriel ZX Basic. | `hello.nex`, `game.nex` |
| `basic` | `falken` | A conversation in BASIC: the computer types and speaks its lines. | `falken.bas` |

Each `.bas` file in `asm` and `c` loads the `.bin` file beside it and runs it,
so keep the two together. When `hello`, `voices` or `chip` ends, the screen
shows `Finished.`; any other result is `Failed: status` and a status code,
which the library document lists under "Status codes" (see
[library.md](library.md#status-codes)). The `ticker` loader waits for the Pi
first and asks for a reset to finish. The Boriel programs are NEX files: a NEX
has no BASIC to return to, so they end with a reset of the Next.

`falken.bas` speaks through `.speak`. Without `.speak` installed it runs
without speech.

## Currah MicroSpeech programs

Joshua can run ZX Spectrum 48K Currah MicroSpeech programs on the Next and speak through the
Pi. The Next loads the program in 48K mode, and the Pi speaks in place of the
Currah unit.

What you need:

- Joshua installed, with the SP0256-AL2 and the Currah MicroSpeech program ROM
  installed on the Pi (see "Speech ROMs").
- NextZXOS's own stock `48.rom` in `c:/machines/next`.
- The `currah` folder of the `joshua` folder, on the card. Keep `CURRAH` and
  `currah.bas` together in it. Put the programs' TAP files in it or anywhere
  else on the card.

To run a program:

1. In the NextZXOS Browser, move to the `currah` folder and press ENTER on
   `currah.bas`. Or, in NextBASIC, `CD` to the folder and `LOAD "currah.bas"`.
2. The screen shows `Currah MicroSpeech for the Next` and `Setting up speech
   on the Pi...`.
3. When it is ready it shows `Done. The Currah speech code is loaded and the
   Pi is set to the Currah voice.` and `Next, choose the .TAP file of a Currah
   MicroSpeech program. It loads in 48K mode and speaks through the Pi.` The Pi
   says "greetings" in the Currah voice to show it is working. Press
   any key.
4. Choose the program's TAP file in the file browser. The program loads and
   runs in 48K mode. If you leave the browser without choosing, the screen
   shows `cancelled`. The Pi's console then stays in use by the speech link
   for up to 255 seconds, as after a reset.

To leave the program, reset the Next. The Pi's console stays in use by the
speech link for up to 255 seconds after the reset (4 minutes 15 seconds);
`.p3 -i` and other console tools work again after that. `.speak` and
`currah.bas` can be run again at once.

If something is wrong the screen shows `Speech could not be set up.` and a
message. The messages, and the differences from the Currah unit, are under
"Currah MicroSpeech programs in detail" in the reference
([reference.md](reference.md#currah-microspeech-programs-in-detail)).

## Updating to a new release

1. Copy the new release's `joshua` folder onto the card, over the old one or
   beside it.
2. In the Browser, press ENTER on its `update.bas` and press no key until it
   ends. It does what `install.bas` does, and stops with `Joshua is not
   installed. Run install.bas.` when the Pi has no Joshua. The end screen
   shows the new version, `was` and the old one, the ROMs and Pico
   languages the Pi holds, and the Talkie vocabularies installed from this
   run's `talkie` files.
   It replaces `SPEAK` and the Pi package and keeps your settings and the
   speech ROMs, Pico languages and Talkie vocabularies already on the Pi, so
   `roms`, `pico` and `talkie` may stay empty. If the new
   release needs a ROM you do not have yet, the `ROMs:` line shows it is
   missing: put the file in `roms` and run `update.bas` again.
3. Copy the new `CURRAH` and `currah.bas` over the old ones in your `currah`
   folder. Other files in that folder, such as TAP files, stay. The two must
   come from the same release; `currah.bas` says so if they do not.

## Uninstall

1. Start the Next with the Pi in its socket and wait 90 seconds. In the
   Browser, open the `joshua` folder and press ENTER on `uninstall.bas`.
2. It asks `Also remove speech ROMs, Pico languages, Talkie vocabularies and
   settings? Press Y or N.` Press Y to
   remove everything, or N to keep `/etc/joshua.conf`,
   `/usr/local/share/joshua/roms`, the Pico languages in
   `/usr/local/share/joshua/pico` and the Talkie vocabularies in
   `/usr/local/share/joshua/vocab` on the Pi so that a later install finds
   them. Then press no key until it ends.
3. It ends with a report, `Joshua is removed` and `SPEAK removed` when all
   went well. "Uninstall in detail" in the reference explains the report and
   gives the route from the Pi's console
   ([reference.md](reference.md#uninstall-in-detail)).

## Common messages

| Message | Cause | What to do |
| :--- | :--- | :--- |
| Pi not found | No answer from the Pi within about 3 seconds: the Pi is missing or still starting, Joshua is not installed on it, the speeds do not match, the video mode has changed since `.p3 -q`, or another program holds the Pi's UART. | Wait until the Pi has started. Run `.p3 -q` and try again. Check the install. |
| Speed differs: switch off/on | No answer from the Pi, and what arrived was garbled: the Next and the Pi run the link at different speeds. | Switch the Next off and on: the Pi's console starts at 115200 again. |
| Speech daemon not running | The Pi answered but `joshuad` is not running. | On the Pi's console: `rc-service joshuad start`. |
| ROM not installed | The request needs a speech ROM that is not installed, or for SVOX Pico a language that is not installed. | Install the ROM (see "Speech ROMs") and check `.speak -i`. |
| Not accepted by engine | The engine refused a setting or the text, for example an unknown voice. | Check `-v`. |

Every message, with all its causes, is under "Messages" in the reference
([reference.md](reference.md#messages)).

## More

- [reference.md](reference.md): the installer in detail, every `.speak`
  option, the speech engines, the Currah MicroSpeech stand-in, every message,
  and the `joshua` command, settings and messages on the Pi.
- [library.md](library.md): the speech library for your own programs.
- [protocol.md](protocol.md): the bytes on the link, for a client of your
  own.
