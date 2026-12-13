<!-- SPDX-License-Identifier: MIT -->
# Joshua reference

The detail behind the [user guide](user-guide.md): the installer's screens
and failures, every `.speak` option, the speech engines, the Currah
MicroSpeech stand-in, every message, and the Pi side. The user guide covers
installing Joshua and first use; look things up here.

## Install in detail

### What the installer shows

Press no key while the installer runs: a key press can stop a transfer. It
takes about 1 minute on a board whose core gives the Pi its SPI link (Issue
4 and 5 boards) and about 5 minutes over the serial link otherwise; the
program chooses. It uses the SPI link when the core offers it, the Pi has
`/dev/spidev0.0`, and `JSEND` and `JSPI` are in the `joshua` folder. Over
the serial link it needs about 2 MB free on `C:` while it runs, and over
the SPI link about 100 KB. Over the serial link, add about 3 minutes for
each language in `pico` and about 1 minute for each 250 KB of files in
`talkie`.

While it works it shows `Press no key until it ends.`, `Looking for the
Pi`, then `This takes about 1 minute.` and `Sending the files by SPI
link.`, or over the serial link `This takes about 5 minutes,` and the
extra time for Pico and Talkie files. Then come `Sending the package`,
`Sending` and the name of each ROM, Pico and Talkie file, `Installing on
the Pi` and `Waiting for the Pi`. Over the SPI link the border shows blue
and yellow stripes while a file is sent, and a dot is printed for each
128 KB. Over the serial link, lines from `.p3` come between them. `SPI
link failed: sending by UART` means the rest goes over the serial link,
which takes longer. `.p3` (v3.06) keeps 8 KB of the Next's memory each
time it runs, until a reset, and a serial-link install runs it two or
three times for each file sent: reset the Next before running the installer
again after one. It ends with one screen like this:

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

`Try it: .speak Hello` and `Press any key` sit on the bottom two lines of
the screen, below the report.

- `OK <version>` is the result from the Pi. A line `was` and the old version
  follows `Joshua <version> installed` when Joshua was already there, `was
  unknown` when the old version could not be read.
- `ROMs:` lists the speech ROMs the Pi holds now, `ROMs: none` when it has
  none.
- `Pico:` lists the SVOX Pico languages the Pi holds now. `Pico:`, a
  number and `files not used` counts the files from `pico` that are not
  Pico data, did not arrive, arrived damaged, or are one file of a
  language without the other.
- `Talkie:` lists the vocabularies installed from the `talkie` files, and
  is left out when `talkie` is empty. `Talkie:`, a number and `files not
  used` counts the files that hold no TMS5220 words, did not arrive, or
  are not one of the Talkie library's own vocabularies and have a name
  longer than 8.3 (the Next sends the short name, with `~` in it).
- Then one line for each file sent from `roms`, by its short name, with
  what the Pi said: `installed` and the ROM's name, `not a known ROM`,
  `nothing arrived` or `failed, see log`.
- `roms:`, a number and `not sent` counts the files in `roms` that were
  left out: larger than 8K, beyond the first 8, or not readable. `roms:`
  and a message means the folder could not be listed; the message is
  NextZXOS's.
- `pico:`, a number and `not sent` counts the files in `pico` that were
  left out: beyond the first 12, or not readable. `pico: folder not read`
  means the folder could not be listed. `talkie:` lines mean the same for
  the `talkie` folder.

### Running the installer again

Running the installer again is safe: it replaces the files, installs any ROMs
in `roms`, Pico files in `pico` and Talkie files in `talkie` again, and keeps
your settings in `/etc/joshua.conf` and the ROMs, Pico languages and Talkie
vocabularies already on the Pi. To add a ROM later, put it in `roms` and run
`install.bas` again.

Each run saves a record of its steps in the `joshua` folder: `install.dat`,
`update.dat` or `uninstall.dat`. Send it with a problem report.

### What the install does on the Pi

What the install does on the Pi: the package is unpacked into `/ram/joshua`
and its `next.sh` runs `install.sh` there, with the output in
`/ram/joshua.log`. It writes the files below so that they are there after a
restart, in either of AlpineNext's two modes. In read-only mode (as shipped)
it writes them into the running system and onto the SD card, which it puts
back to read-only afterwards. In read-write mode (after `nextpi-admin_rw`)
the running system is the card, and it writes them once:

- `/opt/nextpi/bin/joshua` (the client, on the console's PATH)
- `/usr/local/bin/joshuad` (the daemon)
- `/etc/init.d/joshuad` and `/etc/runlevels/default/joshuad` (the service,
  started at every boot)
- `/etc/joshua.conf` (settings; an existing file is kept)
- `/usr/local/share/joshua/espeak-ng-data` (voice data),
  `/usr/local/share/joshua/pico` (SVOX Pico languages: en-GB, and any
  already there are kept), `/usr/local/share/joshua/roms` (your speech
  ROMs; empty at first, and anything already in it is kept) and
  `/usr/local/share/joshua/vocab` (TMS5220 vocabularies from `talkie`; any
  already there are kept)
- `/usr/local/share/joshua/next.sh` and `uninstall.sh` (used by
  `uninstall.bas`)

It changes no file of AlpineNext's own, so AlpineNext updates leave it
working.

Then it restarts the service, installs the ROM, Pico and Talkie files that
were sent and writes its result to `/ram/joshua.rep`, which the installer
prints. AlpineNext's own `update` command is not used.

Over the SPI link the installer first sends `JSPI` to `/ram/JSPI` and runs
it; it receives the files from `JSEND` and writes its log to
`/ram/jspi.log`. It is stopped before the install starts and is not
installed.

### If the install fails

The end screen says what happened. Nothing is changed on the Next unless the
Pi reported `OK`.

| The end screen shows | What to do |
| :--- | :--- |
| `Pi not found. Wait 90 s after power-on, then run this again.` | Check that the Pi is in its socket with its card in, wait until it has started, and run the program again. If the SD card file browser in the Pi's web interface is connected, disconnect it first. |
| `No answer from the Pi. Wait 90 s after power-on, then run this again.` | The same. Also press no key while the program runs. |
| `Cannot read the folder` and a message | Start the program from the Browser: open the `joshua` folder and press ENTER on it. |
| `Joshua is not installed. Run install.bas.` | `update.bas` only updates. Run `install.bas`. |
| `Cannot copy the package:` and a message, or a number (32 or 33) over the SPI link | Check that `joshua-pi-<version>.zip` is in the `joshua` folder and can be read, and, over the serial link, that `C:` has 2 MB free. |
| `ROM transfer failed. Nothing was installed.`, `Pico transfer failed. Nothing was installed.` or `Talkie transfer failed. Nothing was installed.` | Run the program again, and press no key while it runs. |
| `Stopped by BREAK. Nothing was changed on the Next.` | Run the program again, and press no key while it runs. |
| `The Pi did not finish. Nothing was changed on the Next. Run this again.` | Run it again. If it repeats, read the log (below). |
| `FAIL Pi script did not finish` | The package did not arrive whole. Copy `joshua-pi-<version>.zip` from the release's `joshua` folder again and run the program again. |
| `FAIL` and anything else | Read the log (below), correct the cause, run the program again. |
| `The Pi refused the first step:` and a message | Restart the Next and the Pi, wait 90 seconds, run the program again. |
| A ROM line ending `not a known ROM` | The file is not a ROM image Joshua knows (see "Speech ROMs"). |
| A ROM line ending `nothing arrived` or `failed, see log` | Run `install.bas` again. If it repeats, read the log (below). |
| `roms:`, a number and `not sent` | Keep at most 8 files in `roms`, each 8K or smaller, and run `install.bas` again. |
| `Pico:`, a number and `files not used` | Put only the two files of each language in `pico`, as downloaded (see "SVOX Pico"), and run `install.bas` again: a file damaged on the way is sent again. |
| `pico:`, a number and `not sent` | Keep at most 12 files (6 languages) in `pico`, check, over the serial link, that `C:` has 2 MB free, and run `install.bas` again. |
| `Talkie:`, a number and `files not used` | Use the Talkie library's own sketches, or give other files names of 8 characters or fewer (see "TMS5220 speech"), and run `install.bas` again. |
| `talkie:`, a number and `not sent` | Keep at most 12 files in `talkie` and run `install.bas` again. |
| `pico: folder not read`, `talkie: folder not read`, or `roms:` and a message | Check the folder on the card and run `install.bas` again. |
| `SPEAK:` and a message | The Pi side is installed. Check that `SPEAK` is in the `joshua` folder and that the card is not full, then run `install.bas` again. |
| `No Currah:` and a message | The install itself worked, but the `CURRAH` file in its `currah` folder could not be opened. To run Currah programs, copy the `currah` folder from the release's `joshua` folder beside `install.bas` and run it again. |
| `Currah:` and any message but `48.rom OK` | The install itself worked. The message is usually `Dot command error`: `48.rom` was not found in `c:/machines/next`, or is not the stock ROM. Put NextZXOS's own `48.rom` there, from a NextZXOS release, or reinstall NextZXOS. Then run `install.bas` again. |
| `Stopped by an error:` and a message | Run the program again from the Browser. If it repeats, report it with the `.dat` file from the `joshua` folder. |
| `Log not saved:` and a message | The run itself is as the screen shows. The card is full or write-protected. |

To read the log, open the Pi's console from the Next with `.p3 -i`, type
`cat /ram/joshua.log`, and press SYM+SPACE to come back to BASIC. Problems
with the SPI link are logged in `/ram/jspi.log`; its last two lines also go
into the `.dat` file when the installer falls back to the serial link.

## Uninstall in detail

`uninstall.bas` ends with a screen like this:

```
Joshua uninstall
OK removed
Joshua is removed
Speech data, settings kept
SPEAK removed
Press any key
```

With Y the report says `Speech data, settings removed`. `SPEAK was not
on the Next` replaces `SPEAK removed` when the dot command was already
gone. `SPEAK:` and a message means the dot command is still there and
could not be erased; the message says why. `FAIL Joshua is not
installed` means the Pi had nothing to remove; `SPEAK` is still removed
from the Next. After any other `FAIL` the screen shows `SPEAK kept`.
After `Pi not found. Nothing was removed.`, `No answer from the Pi` or
`The Pi did not finish. SPEAK was not removed.`, nothing is removed from
the Next: see "If the install fails". `Folder:` and a message at the top
means the `joshua` folder could not be read: start `uninstall.bas` from
the Browser.

After an uninstall answered N you can run `uninstall.bas` again and answer Y
to remove the ROMs, Pico languages, Talkie vocabularies and settings as well;
the report then says `Leftovers removed` in place of `Joshua is removed`.
`Speech data` in the report means the ROMs, Pico languages and Talkie
vocabularies. Y removes them from `/usr/local/share/joshua` only: a `rom_dir`
or `vocab_dir` of your own set in `/etc/joshua.conf` is kept. The `currah`
folder and your ROM files on the card are not touched. The uninstaller sends
nothing to the Pi: it runs the script the install left there.

### Uninstall from the console

This is the manual route, for when `uninstall.bas` cannot be used.

1. In NextBASIC, in the directory that holds the package. `.p3` sends a file
   from the root of C:, so the package is copied there first, under a short
   name. Typed at the prompt, `.p3 -q` reports `C Nonsense in BASIC`; that
   is expected, and the Pi is still found:

   ```
   .p3 -q
   COPY "joshua-pi-<version>.zip" TO "c:/jpkg.zip"
   .p3 /jpkg.zip
   ERASE "c:/jpkg.zip"
   .p3 -i
   ```

2. On the Pi's console:

   ```
   unzip -o /ram/jpkg.zip -d /ram/joshua
   sh /ram/joshua/uninstall.sh
   ```

   It prints `Joshua is removed.` It keeps `/etc/joshua.conf`,
   `/usr/local/share/joshua/roms` (your speech ROMs, so a later install finds
   them), the Pico languages and Talkie vocabularies in
   `/usr/local/share/joshua/pico` and `vocab`, the `next.sh` and
   `uninstall.sh` beside them, and `/run/joshuad.log`; add
   `--purge` to remove them as well. `--purge` removes them from those
   default directories only: a `rom_dir` or `vocab_dir` of your own set in
   `/etc/joshua.conf` is kept.
   Press SYM+SPACE to come back to BASIC.
3. On the Next:

   ```
   ERASE "c:/dot/SPEAK"
   ```

## .speak in full

```
.speak [options] [text]
```

Each run opens a link to the Pi, sends the options in the order given, lists
the voices if `-l` is given, stops any speech first if `-q` is given, sends
the text, waits if `-w` is given, asks for the daemon information if `-i` is
given, and closes the link. Options last for that one run; the next run starts
again from the defaults (the engine named in `/etc/joshua.conf` on the Pi, and
that engine's own voice and parameters), unless `-S` has stored others or `-k`
has kept the link up (see "Speech from a BASIC loop").

`.speak` with no arguments, or with `-h`, prints the help:

```
.speak options: see the user guide
```

Rules for the command line:

- Options come first. Each is a dash and one letter, on its own, followed by
  a space and its value if it takes one. `-v` and `-V` are different options.
- The text starts at the first word that does not begin with `-` and runs to
  the end of the command. Use `--` to start text that begins with a dash.
- The text may be in double quotes. It must be when it contains a colon,
  because BASIC ends a dot command at a colon outside quotes. Quotes round
  the text are removed only when it both starts and ends with one.
- At most 1024 bytes of text, 1023 with `-a`. `£` and `©` are sent as the
  Unicode characters, two bytes each. Character codes 128 and above (block
  graphics, UDGs, keywords) are refused.
- To speak a string variable, use `.$`: `.$ speak t$`.

Send text in lower case: Pico spells out short words written in capitals, such
as YOU, ARE, IN and IS, letter by letter. eSpeak NG
reads them as words, like lower case.

In English `£5` is read "pound 5" by eSpeak NG and "5 pounds" by Pico. Both
read `©` as "copyright", and neither speaks the backquote.

Spanish is spoken with `-v es` (eSpeak NG) or `-e pi -v es-ES` (SVOX Pico,
an optional language, see "SVOX Pico"). Both accept and speak the letters
á é í ó ú ü ñ, their capitals, and ¿ and ¡.

| Option | Meaning | Example |
| :--- | :--- | :--- |
| `-e eng` | Engine, as two letters in any case: `es` (eSpeak NG), `pi` (SVOX Pico), `sp` (SP0256) or `tm` (TMS5220). This release has all four. | `.speak -e pi Hello` |
| `-v name` | Voice: an eSpeak NG language code or voice name, optionally followed by `+` and a variant (see "eSpeak NG variants"), 1 to 31 characters in all, in quotes if it has spaces. For `pico` the voice is a language code such as `en-GB` (see "SVOX Pico"). For `sp0256` the voice is `table` (the default), `al2`, `012` or `currah` (see "Speech ROMs"). For `tms5220` the voice is the chip, `5220` (the default) or `5200`, or the name of a vocabulary (see "TMS5220 speech"). | `.speak -v en+f3 Hello` |
| `-p n` | Pitch, 0 to 255. 128 is the engine's normal pitch. | `.speak -p 200 A high voice` |
| `-s n` | Speed, 0 to 255. For eSpeak NG, 0 is 80 and 255 about 269 words a minute; 128 is 175. | `.speak -s 40 Very slowly` |
| `-V n` | Volume, 0 to 255. 255 is full scale. | `.speak -V 128 Quieter` |
| `-x` | The text is engine data written as pairs of hex digits, no spaces. | `.speak -e sp -x 1B2A35` |
| `-a` | The text is SP0256 allophone names (see "SP0256 allophones"), or on the TMS5220 the names of words (see "TMS5220 speech"). Not with `-x` or `-f`. Other engines answer "Not accepted by engine". | `.speak -e sp -a HH1 EH LL OW` |
| `-f file` | Send a file from the Next's card as engine data, at most 65535 bytes. Up to 1024 bytes go as one utterance; a longer file goes as a stream of pieces of up to 1023 bytes, which only the TMS5220 and SP0256 take ("Not accepted by engine" from others). The run returns once the last piece is queued, which for a long file can take minutes; BREAK stops the speech and ends the run. Not with text. | `.speak -e tm -f "hello.lpc"` |
| `-q` | Stop the speech and empty the queue, before any text in the same run. | `.speak -q` |
| `-w` | Wait until the speech has finished. BREAK (CAPS SHIFT and SPACE) ends the wait and stops the speech. | `.speak -w Game over` |
| `-i` | Print the daemon's version, the engines present, the speech ROMs installed and the queue. | `.speak -i` |
| `-l` | List the voices of the engine, after `-e` if given, then a blank line and its variants. On the TMS5220 the blank line is followed by the words of the vocabulary in use instead. Not with text or `-f`. | `.speak -e tm -v acorn -l` |
| `-k [n]` | Keep the link up when the run ends, for the next `-k` run, which then starts at once. `n` is how many seconds the Pi waits for that run once the speech has finished, 1 to 255; 5 if not given. It counts only when this run opens the link: a kept link keeps the limit it was opened with. A number after `-k` is always taken as `n`: use `--` for text that starts with a number. | `.speak -k Ready` |
| `-S` | Store the settings for every new session: the engine, and each engine's voice and parameters, as they are after the other options. They last until `-R` or until the Pi restarts. Not with `-R`. | `.speak -S -e sp -v al2` |
| `-R` | Go back to the defaults in `/etc/joshua.conf` for every new session. With `-k`, the link is closed at the end. | `.speak -R` |
| `-b v` | Set the NextBASIC integer variable `%v` (a letter) to 0 when nothing is playing or queued, otherwise to 1 plus the number of utterances queued or playing: 2 while one is playing with none behind it. Needs NextZXOS, not 48K mode. A run ended with BREAK leaves `%v` as it was. | `.speak -b s` |
| `--` | The text follows. | `.speak -- -5 degrees` |
| `-h` | Print the help. | `.speak -h` |

Engine data (`-x` and `-f`) is for the SP0256 (allophone codes) and TMS5220
(LPC) engines. eSpeak NG and SVOX Pico take text only and answer engine data
with "Not accepted by engine".

`-i` prints, for example:

```
Joshua daemon <major.minor>
Engines:
 espeak pico sp0256 tms5220
ROMs: cts256a al2
Queue 0/16
```

The ROMs line names the speech ROMs the daemon holds (`cts256a`, `al2`,
`012`, `currah`), or says `none`. See "Speech ROMs" below.

### Link speed

`.speak` never changes a link speed that is set up. Once `.p3 -q` has
matched the Pi's speed (Next register 0x7F is then not 255), `.speak` keeps
that speed and flow control setting. When Next register 0x7F reads 255, as
after a hard reset, `.speak` uses 115200 baud without flow control, the
speed the Pi's console starts at.

Use 115200. On a KS3, `.p3 -b` to a higher speed sets the Pi's console to
it, but the link does not work: `.speak` gives "Pi not found", and `.p3 -q`
does not find the Pi at that speed. Switching the Next off and on starts the
Pi's console at 115200 again.

Each `.speak` types a command on the Pi's console and then uses the console
line for its own data. A program started from that console and still
attached to it can be stopped by this. To keep one running, start it with
`setsid` and with its input and output redirected.

`.speak` gives the console back when it ends; after a `-k` run, once the
speech has finished and the idle limit has passed after it. If the Next is
reset while a `.speak` or a program using the speech library is running, the
console is free again once the link's idle limit has passed since its last
request: 10 seconds for `.speak`, the `n` of `-k n` (5 if not given) after a
`-k` run, and the program's own limit for a library program. If speech is
still playing then, the limit runs again from its end. After a Currah
MicroSpeech program it takes up to 255 seconds. A new `.speak` or library
program does not have to wait: it takes the line over when it starts.

While `.speak` is sending or waiting, BREAK (CAPS SHIFT and SPACE) ends it
and stops the speech. Without `-w`, `.speak` returns as soon as the Pi has
taken the text, and BREAK after that does not stop the speech: use
`.speak -q`.

### From BASIC

```
10 .speak -w Welcome to the game
20 LET s=1500: LET t$="Your score is "+STR$ s
30 .$ speak t$
```

Errors from `.speak` can be trapped with `ON ERROR` like any dot command
error. `ERROR$` then reads "Dot command error", not the message `.speak`
would have shown.

```
10 ON ERROR PRINT "No speech": GO TO 30
20 .speak Hello
30 ON ERROR
```

### Speech from a BASIC loop

Each `.speak` normally opens the link and closes it, which takes about half
a second. With `-k` the link is left up and the next `-k` run uses it
straight away:

```
10 .speak -k -S -e es -v en+f3
20 .speak -k Ready
30 .speak -k -b s: IF %s THEN GO TO 30
```

Line 10 stores the engine and voice, line 20 speaks, and line 30 waits
until the speech has finished.

- A kept link keeps its session: settings given in one `-k` run are still
  in force in the next. A run that needs known settings gives them.
- The link stays up while the speech plays, and then for the idle limit:
  5 seconds, or the `n` of the `-k n` run that opened the link. A `-k` run
  within that time starts at once, so a program that speaks at least every
  5 seconds of silence never waits for the link.
- After the last `-k` run the Pi's console stays with the link until that
  time has passed. Wait that long before using `.p3`.
- A run without `-k` opens a new link and ends the kept one. So does a
  `-k` run once the idle limit has passed.
- A `-k` run that fails once the link is open, or that has `-R`, closes
  the link. One refused before it opens the link, such as "Bad option" or
  "Too long", leaves a kept link as it was.
- A number straight after `-k` is the idle limit: `.speak -k 5 apples`
  says "apples". Write `.speak -k -- 5 apples` to say "5 apples".
- `-b` works only in NextZXOS mode. In 48K mode, or under esxDOS, it is
  "Bad option".

## Engines

### eSpeak NG variants

A variant changes the character of any eSpeak NG voice. Put it after the
voice with a `+`: `.speak -v fr+whisper Bonjour`. `.speak -l` lists the language
codes and the variants of the eSpeak NG data installed.

- Variant names are case-sensitive: write them exactly as listed. A
  numbered variant such as `en+3` is not accepted.
- The voice and the variant together are at most 31 characters. With a long
  variant, use the language code rather than the voice's full name.
- `klatt` to `klatt6` use the Klatt synthesiser in place of eSpeak NG's own.
- eSpeak NG's faint clicks on some consonants, such as the x in "fox", are
  present with every variant. They are in eSpeak NG's own output, not a
  fault in the link or the Pi.

| Group | Variants |
| :--- | :--- |
| Male | `m1` `m2` `m3` `m4` `m5` `m6` `m7` `m8` |
| Female | `f1` `f2` `f3` `f4` `f5` |
| Klatt | `klatt` `klatt2` `klatt3` `klatt4` `klatt5` `klatt6` |
| Other | `Alex` `Alicia` `Andrea` `Andy` `Annie` `AnxiousAndy` `Demonic` `Denis` `Diogo` `Gene` `Gene2` `Henrique` `Hugo` `Jacky` `Lee` `Marco` `Mario` `Michael` `Mike` `Mr serious` `Nguyen` `Reed` `RicishayMax` `RicishayMax2` `RicishayMax3` `Storm` `Tweaky` `UniRobot` `adam` `anika` `anikaRobot` `announcer` `antonio` `aunty` `belinda` `benjamin` `boris` `caleb` `croak` `david` `ed` `edward` `edward2` `fast` `grandma` `grandpa` `gustave` `ian` `iven` `iven2` `iven3` `iven4` `john` `kaukovalta` `linda` `marcelo` `max` `michel` `miguel` `mike2` `norbert` `pablo` `paul` `pedro` `quincy` `rob` `robert` `robosoft` `robosoft2` `robosoft3` `robosoft4` `robosoft5` `robosoft6` `robosoft7` `robosoft8` `sandro` `shelby` `steph` `steph2` `steph3` `travis` `victor` `whisper` `whisperf` `zac` |

A variant name with a space must be in quotes:
`.speak -v "en+Mr serious" Hello`.

### SVOX Pico

SVOX Pico is a second text engine, with a smoother voice than eSpeak NG:
`.speak -e pi Hello`. British English (`en-GB`) comes with Joshua. The voice
is the language code, in any case, `.speak -e pi -v en-GB Hello`, and with no
`-v` the engine speaks `en-GB`, or the first language it holds when `en-GB` is
not there. `.speak -e pi -l` lists the languages installed.

- `-p` and `-s` work as for eSpeak NG, with 128 the engine's normal pitch
  and speed. `-V` sets the volume.
- Word marks (`MARK` in the library) are not given by this engine.
- A `<` in the text is spoken as a space.
- A language code that is valid but not installed, such as `fr-FR`, gives
  "ROM not installed".

Five more languages can be added: `en-US`, `de-DE`, `es-ES`, `fr-FR` and
`it-IT`. Download both files of a language, `<language>_ta.bin` and
`<language>_<speaker>_sg.bin` (for example `fr-FR_ta.bin` and
`fr-FR_nk0_sg.bin`), from
https://github.com/jpwhiting/svox-pico/tree/master/oldbinfiles or
https://android.googlesource.com/platform/external/svox/+/refs/heads/master/pico/lang/.
Put them in the `joshua` folder's `pico` folder and run `install.bas` or
`update.bas`; each language adds about 3 minutes to the run. The files may
have any names: the Pi names them from their contents. Or copy them onto the
Pi and type `joshua pico install <file>` for each on the Pi's console.

With `es-ES` installed, `.speak -e pi -v es-ES` speaks the letters á é í ó ú
ü ñ, their capitals, and ¿ and ¡.

### SP0256 allophones

The `sp0256` engine speaks allophone codes. With the CTS256A-AL2 ROM
installed it also speaks English text (see "Speech ROMs" below). Its default
voice, `table`, synthesises the allophones from a table of filter settings and
needs no ROM.

- Send one code per byte, written as two hex digits with `-x`. The engine
  adds no gaps between allophones, so put in the pause codes (00 to 04)
  where you want them.
- Example: `.speak -e sp -x 1B072D35` says "hello" (HH1 EH LL OW). On the
  Pi: `joshua data -e sp0256 1B072D35`.
- Or write the allophones by name with `-a`: `.speak -e sp -a "HH1 EH LL OW"`
  says the same. Names are separated by spaces and may be in any case. The
  words 40 to 5C are written with `#`, for example `#FORTY`, and any code may
  also be written in decimal, 0 to 92. A misspelt name is refused with "Not
  accepted by engine": check it against the table below. Names work on the
  voices `table` and `al2`. On the Pi:
  `joshua data -e sp0256 -a "HH1 EH LL OW"`.
- `-s` and `-p` are one setting for this engine: it changes only the playback
  rate. 128 is the chip's normal clock, 0 is half speed and pitch, and 255
  is about double.
- Text gives "ROM not installed" until the CTS256A-AL2 is installed. A code
  above 5C is refused with "Not accepted by engine". The other voices take
  other code ranges (see "Speech ROMs").

The codes, in hex:

| Codes | Allophones and words, in order |
| :--- | :--- |
| 00 to 0F | PA1 PA2 PA3 PA4 PA5 OY AY EH KK3 PP JH NN1 IH TT2 RR1 AX |
| 10 to 1F | MM TT1 DH1 IY EY DD1 UW1 AO AA YY2 AE HH1 BB1 TH UH UW2 |
| 20 to 2F | AW DD2 GG3 VV GG1 SH ZH RR2 FF KK2 KK1 ZZ NG LL WW XR |
| 30 to 3F | WH YY1 CH ER1 ER2 OW DH2 SS NN2 HH2 OR AR YR GG2 EL BB2 |
| 40 to 4F | One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen Fourteen Fifteen Sixteen |
| 50 to 5C | Seventeen Eighteen Nineteen Twenty Thirty Forty Fifty Sixty Seventy Eighty Ninety Hundred Thousand |

The pauses at the normal clock are PA1 6.4 ms, PA2 25.6 ms, PA3 44.8 ms,
PA4 96 ms and PA5 198.4 ms.

### Speech ROMs

Joshua ships no speech ROM and cannot provide one. If you own the ROM images
you can install them on the Pi. Each one switches on a feature of the `sp0256`
engine:

| ROM | Size in bytes | CRC-32 | Name in the lists | Gives |
| :--- | :--- | :--- | :--- | :--- |
| CTS256A-AL2 | 4096 | `8a5ee8e0` | `cts256a` | English text on the `sp0256` engine, with the voices `table` and `al2` |
| SP0256-AL2 | 2048 | `b504ac15`, or `df8de0b0` bit-reversed | `al2` | the exact `al2` voice |
| SP0256-012 | 2048 | `0de7579d`, or `8bd786ec` bit-reversed | `012` | the exact `012` voice |
| Currah MicroSpeech program ROM | 2048 | `ce7cf52e` | `currah` | the `currah` voice, together with the SP0256-AL2 |

Joshua recognises a file by its size and its CRC-32, so the file name does
not matter. For the two SP0256 ROMs either bit order of the image is
accepted: the second CRC-32 is that of the image with every byte's bits
reversed. A file that is not one of these images is refused. To check a file
before you install it, compare its CRC-32 with the table, for example with
7-Zip (CRC SHA, then CRC-32) or `crc32 file` on Linux.

To install ROMs, put the files in the `roms` folder of the `joshua` folder and
run `install.bas` (see [Install](user-guide.md#install)). It sends each file
to the Pi and shows the result on the screen. Run it again to add more.

The console route installs one ROM by hand. Put the file in the root of `C:`
and send it to the Pi (`.p3` reads its file from the system drive `C:`,
whatever the current drive), then install it from there. The copy on the
Next's card can be deleted afterwards:

```
.p3 /al2.bin
.p3 -e "joshua rom install /ram/al2.bin"
.speak -i
```

`.speak -i` lists the ROMs the daemon now holds. On the Pi's console the same
install is `joshua rom install <file>`; it must be run as root, as the
`.p3 -e` form and the console already are. And `joshua rom list` shows what is
held, one line per ROM with its name, `installed` or `missing`, and its size:

```
cts256a missing 4096
al2 installed 2048
012 missing 2048
currah missing 2048
```

`joshua rom install` copies the file into `/usr/local/share/joshua/roms` (the
`rom_dir` setting), under the ROM's name with `.rom` added. In AlpineNext's
read-only mode it also writes it onto the SD card, so that it is there after
a restart. It then asks the daemon to look again, and prints one line:

| Line | Meaning |
| :--- | :--- |
| `installed al2` | Copied, and the daemon holds it now. |
| `installed al2; the daemon is not running and will find it at start` | Copied. Start the daemon with `rc-service joshuad start`. |

It exits 0 for these. When it fails it prints the step that failed, or
`not a known ROM (sizes accepted: 2048, 4096)` for a file that is not an
image Joshua knows, and exits 1. `joshua rom list` also makes the daemon look
again, so a ROM file you copied into the directory yourself is found by it.
A ROM file taken away is dropped at the next rescan. A job that was queued
before then and has lost its ROM fails and counts as finished.

#### Voices

The voice of the `sp0256` engine is chosen with `-v`. Each voice needs its
ROMs; without them a request gives "ROM not installed", and a voice name
that is not in the list gives "Not accepted by engine". Voice names are
written exactly as shown, in lower case. `.speak -e sp -l` lists only the
voices whose ROMs are installed.

| Voice | Needs | Text | Engine data (`-x`) |
| :--- | :--- | :--- | :--- |
| `table` (default) | nothing for data, `cts256a` for text | English, through the CTS256A-AL2 | codes 00 to 5C |
| `al2` | `al2`, and `cts256a` for text | English, through the CTS256A-AL2 | codes 00 to 3F |
| `012` | `012` | refused (ROM not installed without `cts256a`, otherwise not accepted) | codes 01 to 2A |
| `currah` | `al2` and `currah` | Currah notation, see below | bytes 00 to 7F |

- `table` synthesises the allophones from its own table. It is the voice
  `.speak -e sp` starts with. Example: `.speak -e sp Hello`
- `al2` plays the allophones through an exact emulation of the SP0256-AL2.
  Codes 00 to 3F are the allophones in the table above, in the same order.
  Example: `.speak -e sp -v al2 Hello`
- `012` plays the SP0256-012, which holds phrases rather than allophones. It
  takes codes only, no text. Codes 01 to 05 are pauses, 06 is "Mattel
  Electronics Presents", and 07 to 2A are the numbers and prompt words. Code
  00 and codes above 2A are refused. Example: `.speak -e sp -v 012 -x 06`
- `currah` is the voice of the Currah MicroSpeech unit: the SP0256-AL2 at the
  unit's two clock speeds, which gives lower-case and upper-case text a slightly
  different pitch and speed from `al2`. Example:
  `.speak -e sp -v currah he(ll)(oo)`

Text sent to `table` and `al2` goes through the CTS256A-AL2, which turns it
into allophone codes, and the voice then speaks the codes. Text sent to
`currah` does not: it is a string in Currah notation, below. `-s` and `-p` are
one setting for every voice, as described above.

Engine data for `currah` is one byte per allophone: bits 0 to 5 are the
allophone (the codes of the table above, 00 to 3F), and bit 6 asks for the
unit's high intonation, so 5B is the 1B allophone, high. As on the unit,
PA1 (code 00) follows the last byte; no other pause is added. Example:
`.speak -e sp -v currah -x 1B073E3500`

#### Currah notation

A `currah` string is spelled like the string the Currah unit takes:

- A letter other than Q and X gives one allophone, the one for that letter.
  A space gives a short pause (PA4), a comma a long one (PA5), an apostrophe
  a very short one (PA2), and a full stop two long ones in a row.
- A group of letters in brackets gives one allophone chosen by the letters
  together: `(ll)`, `(oo)`, `(ee)`, `(ch)`, `(th)`, `(dth)` and so on. For
  most brackets any order of the same letters gives the same allophone, but
  for a few combinations the order matters, so write a bracket in the order
  the examples show. `()` is a short pause. A bracket whose letters match no
  allophone is an error.
- Case is the intonation. A lower-case letter is low intonation. An upper-case
  letter, or any other character, is high. A bracket takes its intonation
  from the case of its letters, so write a bracket all in one case.
  `he(ll)(oo)` is low throughout, `HE(LL)(OO)` is high throughout, and
  `he(LL)(oo)` raises only the `ll`. The pitch glides between the two over
  about a tenth of a second, as on the unit.
- Timing follows the unit: its ROM sends one allophone each 50 Hz frame
  once the one before has ended, and the chip holds the end of a sound
  until the next arrives. Speech is slower than the same allophones under
  `al2`.
- A short low silence is added at the end of every string.
- Digits, Q, X, other characters, a bracket left open and a `)` with no `(`
  are errors. A string with an error is refused whole, with "Not accepted by
  engine", and nothing of it is spoken. A string may be up to 1024 bytes.

Examples: `.speak -e sp -v currah "(dth)is is a test"` and
`.speak -e sp -v currah sp(ee)(ch)`.

#### What a request gives

Requests to the `sp0256` engine are checked in this order; the first test
that fails gives the answer.

| Test | Failure |
| :--- | :--- |
| The voice has its ROMs (`al2`, `012`, or `al2` and `currah`) | ROM not installed |
| Text with `table`, `al2` or `012`: the CTS256A-AL2 is installed | ROM not installed |
| Text with `012`, once the CTS256A-AL2 is installed | Not accepted by engine |
| The text or codes are valid for the voice: not empty, codes in the voice's range, a `currah` string that parses | Not accepted by engine |
| The queue has room | Queue full |

If `.speak -i` shows the ROMs line short of what you expect, the ROM is not
installed or the file is not one Joshua recognises.

### TMS5220 speech

The `tms5220` engine speaks LPC words, as the TMS5220 speech chip did in the
TI-99/4A, the BBC Micro and other machines. You speak by word name: Joshua
looks each name up in a vocabulary on the Pi and plays its LPC data.

Joshua ships no speech data. The words come from the Talkie library, an
Arduino speech library, which holds vocabularies in its example sketches.

#### Install a vocabulary

1. Download Talkie from https://github.com/going-digital/Talkie (Code, then
   Download ZIP) and unpack it.
2. Copy the sketches you want from the unpacked `Talkie/examples` folders into
   the `joshua` folder's `talkie` folder, for example `Vocab_UK_Acorn.ino`. Up
   to 12 files. A sketch can be `.ino`, `.h`, `.hpp`, `.c` or `.cpp`. An
   `.lpc` file (see "Your own words") goes in the same folder.
3. Run `install.bas` or, on a Next that already has Joshua, `update.bas`, from
   the Browser. The report shows the vocabularies it installed as `Talkie:`
   and their names, for example `Talkie: acorn ti99`, and `Talkie: 1 file not
   used` if a file held no words or could not be named (see
   [Install](user-guide.md#install)).
4. Speak a sentence from the vocabulary:

   ```
   .speak -e tm -v acorn -a PLEASE PRESS THE KEY AGAIN
   ```

The vocabularies of the Talkie library itself are named by what they hold, not
by the file name. The others take the file name without its extension, in
lower case. The Next sends a file under its 8.3 name, so give an unknown file
a name of 8 characters or fewer: a longer one arrives with `~` in its name and
is not used. `install.bas` and `update.bas` count it in `Talkie:`, a number
and `files not used`. On the Pi, `joshua vocab install` given such a file
without a name refuses it with `rename ... to 8 characters or fewer`.

| Name | Words | Talkie sketch | Chip | Sample |
| :--- | :--- | :--- | :--- | :--- |
| `acorn` | 165 | `Vocab_UK_Acorn` | 5220 | `PLEASE PRESS THE KEY AGAIN` |
| `ti99` | 360 | `Vocab_US_TI99` | 5200 | `HELLO` |
| `clock` | 35 | `Vocab_US_Clock` | 5220 | `THE TIME IS TEN OCLOCK` |
| `large` | 403 | `Vocab_US_Large` | 5220 | `WARNING DANGER STOP` |
| `male` | 206 | `Vocab_US_Male` | 5220 | `READY GO` |
| `soundbites` | 4 | `Vocab_Soundbites` | 5220, not checked | `HASTA_LA_VISTA` |
| `diner` | 1 | `Demo_Toms_Diner` | 5200 | `DINER` |
| `start` | 7 | `_1_Getting_Started` | 5220, not checked | `DANGER MOTOR FIRE` |
| `voltmeter` | 24 | `_2_Voltmeter` | 5220, not checked | `ONE HUNDRED AND TWENTY VOLTS` |

A vocabulary plays on the chip in its row, chosen by ear; `acorn` sounds
right on both. Any other sketch plays as a TMS5220. If one sounds wrong, try
the other chip: `-v 5220` or `-v 5200` with `vocab/WORD` (see below). On
the 5220, `diner` screeches every few seconds: the data overflows that
chip's filter, as it would on the real chip.

#### Speak words

- `.speak -e tm -v acorn -a WORD WORD ...` speaks the words in order. The
  names are the words' names in the sketch without the `sp`, in any case.
  If digits and `_` follow the `sp`, as in `sp2_FOUR`, they go too (`FOUR`).
  A name such as `sp_T` loses only the `sp`: the word is `_T`. Words of a
  sketch that share a name get `_2`, `_3` after the first.
- `-v` names the vocabulary. To take one word from another vocabulary, write
  `vocab/WORD`: `.speak -e tm -v acorn -a PLEASE ti99/HELLO`.
- `-v 5220` or `-v 5200` plays with that chip and uses no vocabulary. Names
  then need `vocab/WORD`, or the `tms_vocab` setting (see "Settings"), which
  names the vocabulary a bare name uses when the voice names none. A bare name
  with neither is "Not accepted by engine".
- To see the vocabularies and their words: `.speak -e tm -v acorn -l`. It
  lists the voices, `5220`, `5200` and the vocabulary names, then a blank
  line and the words of `acorn`. With `engine = 4` in `/etc/joshua.conf`,
  `.speak -v acorn -l` does the same; `.speak -l` with no `-v` lists the
  words of the `tms_vocab` vocabulary, or none when it is not set.
- `-p` and `-s` are one setting for this engine: it changes only the playback
  rate. 128 is the normal 8000 Hz, 0 is half, and 255 about double.
- `-V` is the volume.

On the Pi: `joshua vocab list` (`acorn 5220 165`), `joshua vocab words acorn`,
`joshua vocab install <file> [name] [5220|5200]` and `joshua vocab remove
<name>[/WORD]` (see "joshua"). A vocabulary is kept in `vocab_dir`. Installing
a sketch again replaces its vocabulary.

#### Your own words

Encode a recording as LPC with an encoder such as python_wizard
(https://github.com/ptwz/python_wizard). Save each word as a file named for
the word, with the extension `.lpc`: `HELLO.lpc`. The name is 8 characters or
fewer, letters, digits and `_`; a file whose name holds anything else, such as
the `~` of a longer name, is not used and counts in `files not used`. Put the
files in the `talkie` folder and run `install.bas`. Each file adds one word to
the vocabulary `my`, replacing a word of the same name:

```
.speak -e tm -v my -a HELLO
```

`joshua vocab install HELLO.lpc` does the same on the Pi, and with a name
after it, `joshua vocab install HELLO.lpc greet`, adds the word to the
vocabulary `greet`. On the Pi a word's file name may be up to 31
characters; the limit of 8 is for files sent from the Next's card.

To make `.lpc` files from a Talkie sketch on the PC, to send from the card
(see "Raw data and streams"), run this from the release's `dev` folder:
`python scripts/lpc-from-talkie.py <sketch.ino> <outdir> [name ...]`. See
[Tools](library.md#tools) for what it needs. It writes one `.lpc` file per
word, up to 65535 bytes a word, and gives words that share a name `_2`, `_3`
after the first.

#### Raw data and streams

You can also send the LPC bytes yourself, as the chip's Speak External command
takes them:

- `.speak -e tm -x <hex>` sends hex digits; `.speak -e tm -f "word.lpc"` sends
  a file from the Next's card; on the Pi, `joshua data -e tms5220 -f word.lpc`.
  `joshua data` also takes `-v`, `-p`, `-s` and `-V`, as `joshua say` does.
- A file is up to 65535 bytes. Up to 1024 bytes go as one request, about 6
  seconds of speech. A longer file streams: it goes in pieces of up to 1023
  bytes that play with no gap. The run returns once the last piece is queued,
  which can take minutes; BREAK stops the speech.
- From a program, `speech_more` in the speech library sends long data in
  pieces (see [library.md](library.md)).
- `-v 5200` plays data encoded for the TMS5200. With `-v` naming a
  vocabulary, data plays on that vocabulary's chip.
- Data with no stop frame ends at its last byte. Plain text, with no `-a`,
  gives "Not accepted by engine".

#### Licence of the words

The vocabularies in the Talkie sketches are speech taken from TI, Acorn and
other products' speech ROMs and from recordings. Their owners have not
licensed them here, so Joshua does not include them: you supply them. Talkie's
own code is GPLv2.

## Currah MicroSpeech programs in detail

A program that turns on the Currah key echo has each key spoken as you press
it.

To leave the program, reset the Next. The Pi's console stays in use by the
speech link for up to 255 seconds after the reset (4 minutes 15 seconds);
`.p3 -i` and other console tools work again after that. `.speak` and
`currah.bas` can be run again at once.

If something is wrong the screen shows `Speech could not be set up.` and one
of these messages. Press any key to finish.

| Message | What to do |
| :--- | :--- |
| `The CURRAH file could not run. Keep it beside currah.bas.` | Run `currah.bas` from the folder that holds `CURRAH`. |
| `The CURRAH file is damaged. Copy it to the card again.` | Copy `CURRAH` from the release's `joshua\currah` folder again. |
| `No reply from the Pi. Check the Pi is fitted and has the Joshua package installed. After power on, wait a minute for the Pi to start, then try again.` | Check the Pi, install Joshua (see [Install](user-guide.md#install)), wait, and try again. |
| `The Pi's speech service is not running. Switch the Next off and on.` | Do as it says. If it repeats, see "Speech daemon not running" under "Messages". |
| `The Pi refused Currah speech. Switch the Next off and on; if it repeats, run install.bas.` | Do as it says: run `install.bas` in the `joshua` folder again (see [Install](user-guide.md#install)). |
| `The Pi lacks the SP0256-AL2 or Currah ROM. Install both: see Speech ROMs in the user guide.` | Put both ROMs in `roms` and run `install.bas` again (see [Install](user-guide.md#install) and "Speech ROMs"). |
| `The Pi stopped answering. Try again; if it repeats, switch the Next off and on.` | Do as it says. |
| `No free memory page. Switch the Next off and on and try again.` | Do as it says. |
| `A card or tape error stopped it. Check the card, try again.` | Check the card and the TAP file. |
| `c:/machines/next/48.rom is missing. Copy NextZXOS's own 48.rom there from a NextZXOS release, or reinstall NextZXOS.` | Do as it says. |
| `The 48.rom in c:/machines/next is not the stock ROM. Restore NextZXOS's own 48.rom from a NextZXOS release, or reinstall.` | Do as it says. |
| `CURRAH and currah.bas are from different releases. Copy both from one Joshua release.` | Copy `CURRAH` and `currah.bas` from the same release. |
| `The Next and the Pi run the link at different speeds. Switch the Next off and on, then try again.` | Do as it says. |

If `currah.bas` shows `usr0.bin not recognised`, the `c:/nextzxos/usr0.bin`
on the card is not one Joshua knows: nothing has been changed, and Currah
programs cannot be run with that NextZXOS. If, after you choose a TAP file,
it shows `no page`, the speech code set up by `currah.bas` was no longer in
memory: reset the Next and run `currah.bas` again.

The `CURRAH` dot command also takes `-c`, which checks `48.rom` and prints
nothing when it is the stock ROM (`install.bas` runs it), and `-v <version>`,
which `currah.bas` uses to make sure the two files match.

### Differences from the Currah unit

- `CLEAR` to an address above 65360: the unit restarts BASIC; here speech
  stops until `currah.bas` is run again.
- The same text assigned to `s$` again before it has been spoken is spoken
  once, not twice.
- Eight texts can wait at once. A ninth is spoken only if it is still in
  `s$` when there is room.
- A key pressed while a text or an earlier key is still waiting for the Pi
  is not echoed.
- While a program has interrupts off, the stand-in's busy timing stops, and
  key echo and `s$` start one interrupt later than on the unit.

## Messages

The first five are found before anything is sent to the Pi, except "Bad
option" for a `-b` variable NextBASIC refuses, which comes at the end.

| Message | Cause | What to do |
| :--- | :--- | :--- |
| Bad option | An unknown option; an option without its value; a value out of range (`-p`, `-s`, `-V` above 255, a voice name over 31 characters, an unknown engine); a `-v` or `-f` value whose quote is not closed; an empty `-f` name or one of 256 characters or more; `-f` together with text; `-a` together with `-x` or `-f`; `-l` together with text or `-f`; `-S` together with `-R`; a `-k` limit of 0 or above 255; `-b` without a single letter; `-b` in 48K mode or under esxDOS, or a variable NextBASIC would not set. | Check the command line against the options table in ".speak in full". |
| Too long | The text or the `-x` data is over 1024 bytes, or the `-f` file is over 65535 bytes. | Split text over several runs. Split a longer `-f` file into files of 65535 bytes or less. |
| Bad hex | `-x` text that is not pairs of hex digits. | Write the data as `1B2A35`, with no spaces. |
| Invalid character | A character code 128 or above in the text. | Remove block graphics, UDGs and keywords from the text. |
| Nothing to say | No text, no `-f` file, and none of `-q`, `-i`, `-l`, `-k`, `-S`, `-R` or `-b`. | Add the text. |
| Pi not found | No answer from the Pi within about 3 seconds: the Pi is missing or still starting, Joshua is not installed on it, the speeds do not match, the video mode has changed since `.p3 -q`, or another program holds the Pi's UART. | Wait until the Pi has started. Run `.p3 -q` and try again. Check the install. |
| Speed differs: switch off/on | No answer from the Pi, and what arrived was garbled: the Next and the Pi run the link at different speeds, as after a hard reset of the Next with the Pi at 460800 from `.p3 -b`. A Pi at a much higher speed, such as 1500000, sends nothing the Next can see and gives "Pi not found". | Switch the Next off and on: the Pi's console starts at 115200 again. `.p3 -q` does not find a Pi at 460800. |
| Speech daemon not running | The Pi answered but `joshuad` is not running. | On the Pi's console: `rc-service joshuad start`. |
| Engine not installed | The engine named by `-e`, or set by `engine` in `/etc/joshua.conf`, did not start on the Pi, for example because its data is missing. | Read the daemon's messages (see "Daemon messages"), and run `install.bas` again. |
| ROM not installed | The request needs a speech ROM that is not installed: the voice's own ROMs, or the CTS256A-AL2 for text on the `sp0256` engine. For `pico`, the language named by `-v` is not installed, or no language is. | Install the ROM (see "Speech ROMs"), check `.speak -i`, or send allophone codes with `-x` to the `table` voice. |
| Queue full | 16 utterances were waiting, and still were after 10 seconds of trying again. A piece of a `-f` stream is tried again with no time limit. BREAK ends the wait. | Use `-w` on earlier runs, or `-q`. |
| Audio device busy | Another program on the Pi is playing sound, such as the tape player, and still was after 10 seconds of trying again. Nothing was queued. | Try again when it has finished. |
| Audio device error | The Pi's audio device could not be opened, for example a wrong `device` in `/etc/joshua.conf`. Nothing was queued. | Check the setting; see "Daemon messages" below. |
| Audio device slow | The audio device took longer than 750 ms to open, each time for 10 seconds of trying again. Nothing was queued. | Check the Pi's audio device; see "Daemon messages" below. |
| Not accepted by engine | The engine refused a setting or the text: an unknown voice, a parameter it does not have, text holding a control character (a code below 32, for example a colour code in a string sent with `.$ speak`), engine data sent to eSpeak NG, an SP0256 code outside the voice's range, text sent to the `012` voice once the CTS256A-AL2 is installed (before that it is "ROM not installed"), a Currah string with an error, a `-v` vocabulary or a word name the `tms5220` engine does not have, or plain text sent to the `tms5220` engine (use `-a` for word names). | Check `-v`, and use `-x` and `-f` only with an engine that takes data. |
| Link lost | The link failed after it was opened: no reply, or a damaged one. | Run the command again. If it keeps happening after `.p3 -b`, switch the Next off and on to go back to 115200. |

After `.p3 -b` has raised the Pi's speed, `.speak` reports "Pi not found",
or after a hard reset "Speed differs: switch off/on", until the Next is
switched off and on. Programs that use the speech library, games among
them, are silent in the same case.

With `-f`, a file that cannot be opened or read gives the system's own file
error report.

## On the Pi

Open the Pi's console from the Next with `.p3 -i`; SYM+SPACE comes back to
BASIC.

### joshua

`joshua` talks to the daemon from the Pi's console. It prints one line (four
for `rom list`, a line a name for `voices`, `vocab list` and `vocab words`)
and exits 0, or prints `ERROR:<code> <text>` and exits 1.
`joshua rom install`, `joshua pico install` and the `joshua vocab` commands
report their own failures on their error output and exit 1. `joshua times`
says what is missing and exits 1.

| Command | Prints |
| :--- | :--- |
| `joshua say [-e engine] [-v voice] [-p n] [-s n] [-V n] [--] text...` | `OK <ticket>` |
| `joshua data [-e engine] [-v voice] [-p n] [-s n] [-V n] [--] hexbytes...` | `OK <ticket>` |
| `joshua data [options] -f file` | `OK <ticket>`. The options are those of the line above. The file is up to 65535 bytes: up to 1024 go as one request, more as a stream of pieces of up to 1023 bytes (TMS5220 and SP0256 data only). A full queue is waited out; `OK <ticket>` is the last piece's. Over 65535 bytes is `ERROR:254 invalid request`. |
| `joshua data [options] -a names...` | `OK <ticket>` |
| `joshua stop` | `OK` |
| `joshua status` | `idle used=0 free=16 engine=0 done=3` (or `speaking ...`) |
| `joshua version` | `joshua <version> daemon <major.minor> proto 2` |
| `joshua times` | `ticket 5: req to play 412 ms, play to end 1830 ms` for the last utterance logged, from `/run/joshuad.log` (`JOSHUA_LOG` names another file). `-` for a step not in the log; `stopped` if it was stopped before its last sound was handed over. Needs `log_times = 1` (see "Settings"); if the log has no times, or the file cannot be read, it says so and exits 1. The log is kept until the Pi restarts, so after `log_times` is turned off it still shows the last utterance logged. |
| `joshua voices [-e engine]` | The engine's voices, one a line, then an empty line and its variants, if it has any |
| `joshua rom list` | One line per ROM: `al2 installed 2048` (see "Speech ROMs") |
| `joshua rom install <file>` | `installed al2`, or a line saying what the daemon did not do (see "Speech ROMs") |
| `joshua pico install <file>` | `installed fr-FR_ta` for one of the twelve SVOX Pico language files, copied into `pico_data` under the name its contents give, with `.bin` added; `Pico file damaged: fr-FR_ta` on the error output, exit 1, when its size or contents differ from the download; `not Pico data`, exit 1, for any other file (see "SVOX Pico") |
| `joshua vocab install <file> [name] [5220\|5200]` | `installed start 7 words` for a Talkie sketch (any file that is not `.lpc`) or an `.lpc` file, with `; the daemon is not running and will find it at start` added when the daemon is not running. A sketch becomes a vocabulary file `<name>.voc` in `vocab_dir`, named `[name]` if given, else for what it holds if it is one of the Talkie library's own vocabularies, else its file name in lower case; an unknown file whose name has `~` in it (a shortened 8.3 name) needs `[name]`, and without it gives `rename <file> to 8 characters or fewer` on the error output, exit 1. An `.lpc` file adds one word, named for its file, to the vocabulary `my`, or to `[name]`; a file name with anything but letters, digits and `_` is `bad name <name>` on the error output, exit 1. The last argument is the chip the data is for; without it a Talkie library vocabulary takes its own chip (see "TMS5220 speech"), an `.lpc` word keeps the chip of the vocabulary it joins, and anything else is 5220. Installing again replaces. `no words in <file>: it holds no LPC arrays` on the error output, exit 1, for a file with no arrays. A copy goes on the SD card as for `rom install`. |
| `joshua vocab list` | One line per vocabulary, `acorn 5220 165` |
| `joshua vocab words <name>` | The vocabulary's words, one a line |
| `joshua vocab remove <name>[/WORD]` | `removed acorn` or `removed my/HELLO`; `not installed <name>` on the error output, exit 1, if it is not there |
| `joshua link [seconds]` | Used by the Next over the UART; not for typing. It exits after that many seconds with no request and no speech playing: 10 when not given, never when 0. |

The error codes are the status codes in decimal: 246 audio device slow, 247
audio device error, 248 rom not installed, 249 daemon not running, 250 audio
device busy, 251 engine not installed, 252 bad frame, 253 queue full, 254
invalid request (also a bad option or value). A wrong command prints the usage
and exits 2.

`joshua` reaches the daemon at `/run/joshua.sock`, or at the path in
`JOSHUA_SOCK`. `rom install`, `pico install` and the `vocab` commands read
`rom_dir`, `pico_data` and `vocab_dir` from `/etc/joshua.conf`, or from the
file named by `JOSHUA_CONF`.

### The service

```
rc-service joshuad status
rc-service joshuad stop
rc-service joshuad start
rc-service joshuad restart
```

### Settings

`/etc/joshua.conf` holds one `key = value` per line. Lines starting with `#`
are comments.

| Key | Default | Meaning |
| :--- | :--- | :--- |
| `device` | `default` | ALSA playback device. |
| `engine` | `0` | Engine for new sessions: 0 is eSpeak NG, 1 is SVOX Pico, 3 is SP0256, 4 is TMS5220. With 3, text sent without `-e` gives "ROM not installed" until the CTS256A-AL2 is installed. With 4, a plain `.speak Hello` gives "Not accepted by engine". Any other value is a bad value. |
| `espeak_data` | `/usr/local/share/joshua/espeak-ng-data` | eSpeak NG voice data directory. |
| `pico_data` | `/usr/local/share/joshua/pico` | SVOX Pico language directory. |
| `rom_dir` | `/usr/local/share/joshua/roms` | Directory of speech ROM files. |
| `vocab_dir` | `/usr/local/share/joshua/vocab` | Directory of TMS5220 vocabulary files, written by `joshua vocab install`. |
| `tms_vocab` | unset | Name of the vocabulary a bare word name uses when the voice names none. |
| `linger_ms` | `2000` | Milliseconds the audio device stays open after the queue empties. Other programs cannot play sound while it is open. |
| `log_times` | `0` | 1 writes a timestamped line to the daemon's messages for each step of each utterance (see "Daemon messages"). |

An unknown key is reported in the daemon's messages and ignored. A bad
value, or a line with no `=`, stops the daemon from starting. Changes take
effect with `rc-service joshuad restart`. A SIGHUP to the daemon applies
every change but `espeak_data` and `pico_data`; a bad value then leaves the
settings as they were and logs `joshuad: config reload failed, settings
unchanged`.

In read-write mode the change is on the SD card and stays after a restart.
In read-only mode the running system's files are in RAM, so to keep a
change after the Pi restarts make it on the card as well:

```
mount -o remount,rw /media/root-ro
vi /media/root-ro/etc/joshua.conf
mount -o remount,ro /media/root-ro
```

`grep -c root-ro /proc/mounts` prints 0 in read-write mode and 2 in
read-only mode.

### Daemon messages

The service writes the daemon's messages to `/run/joshuad.log`. The file
is in RAM in both modes, so the daemon never writes to the SD card while it
runs, and the file starts empty at every boot:

```
cat /run/joshuad.log
```

To watch the messages as they come, run the daemon in the foreground
instead:

```
rc-service joshuad stop
joshuad -f
```

Press CAPS SHIFT and 3 (Ctrl+C) to stop it, then `rc-service joshuad start`.
At start it prints `joshuad: espeak-ng data at
/usr/local/share/joshua/espeak-ng-data`, `joshuad: svox-pico data at
/usr/local/share/joshua/pico` and `joshuad <version> listening on
/run/joshua.sock`. That line, not `joshua version`, shows the version of the
daemon running: `joshua version` gives the installed `joshua` program's
version and the daemon's major.minor only. Audio problems show as `joshuad: alsa open ...`,
`joshuad: audio device busy` or `joshuad: audio open failed: ...`.

With `log_times = 1` each utterance also gives lines of the form
`T <ms> <event> <ticket>`. `ms` is a millisecond clock that counts from an
arbitrary point, so only differences matter, and `ticket` is the number
`joshua say` prints. The events, in order:

| Event | When |
| :--- | :--- |
| `req` | The request for the utterance reached the daemon. When the audio device was closed, the time it takes to open counts after this. |
| `synth` | The engine started on it |
| `pcm` | Its first sound reached the daemon's play buffer |
| `play` | Its first sound was handed to the audio device |
| `end` | Its last sound was handed to the audio device |
| `stop` | A stop request came; the ticket is the last one given out. An utterance stopped before its last sound was handed over has no `end` line. |

The device plays the sound it is handed a short time later, which these
lines do not show. `joshua times` prints the intervals of the last
utterance.

`joshuad` takes `-s socket` (default `/run/joshua.sock`), `-c config`
(default `/etc/joshua.conf`) and `-f` (stay in the foreground). It rereads
the settings on SIGHUP.
