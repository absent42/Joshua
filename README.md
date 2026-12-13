<!-- SPDX-License-Identifier: MIT -->
# Joshua - ZX Spectrum Next Speech Synthesis

### Text to speech with the ZX Spectrum Next's Pi Zero accelerator

Joshua is a text to speech synthesis package that supports modern lightweight text-to-speech engines as well as emulating several retro text to speech chips. It sends text over the Next's UART to the Raspberry Pi Zero accelerator running the Joshua daemon. The Pi speaks it with eSpeak NG, SVOX Pico, SP0256 allophones or TMS5220 LPC, and the sound comes back to the Next over I2S and plays through the Next's own audio outputs, mixed with the AY chips and the beeper.

Joshua is also capable of running ZX Spectrum 48K Currah Speech programs through patching a temporary copy of the Next's 48K ROM to redirect the Currah call to the Pi Zero.

**Supported engines:**
- **eSpeak NG** - English, French, German, Spanish and Italian
- **SVOX Pico** - British English (more via user install)
- **SP0256** - (e.g. Spectrum Currah Speech)
- **TMS5200/5220** (e.g. Acorn/TI99 computers, various arcade games)

Joshua has these parts:

- **Installer:** `install.bas`, `update.bas` and `uninstall.bas`, which set Joshua up on the
  Pi from the Next, with your speech ROMs. KS2/3 Nexts with ZXOS 26.11+ use fast SPI transfer, KS1 use slower UART.
- **dot command:** `.speak` that speaks text from the NextBASIC command line or
  from a program.
- **Currah program launcher:** `currah.bas` and `CURRAH`, which run Currah MicroSpeech programs from their
  TAP files, with the Pi speaking for the Currah unit.
- **Developer libraries:** A Z80 speech library for your own programs, in assembly, in C with z88dk
  or in Boriel ZX Basic with NextBuild.
  It never waits: a game calls it from its frame interrupt and queues speech
  as it goes. See [docs/library.md](docs/library.md).
  The bytes it sends, for a client of your own, are in
  [docs/protocol.md](docs/protocol.md).
- On the Pi, the speech daemon `joshuad` and the client `joshua`.

**Speech ROMs and LPC speech data are not included with the Joshua download. 
For more information on these please go to [condact.xyz](https://condact.xyz/text-to-speech)**

## Download

Download `joshua-<version>.zip` from the repository's Releases page. Unzipped, it
is a folder `joshua-<version>` with these parts:

- `READ-ME-FIRST.txt`, a short list of these parts
- `LICENSE-MIT`, `LICENSE-GPL3` and `LICENSING.md`, the licences
- `joshua`, the folder for the Next's SD card
- `docs`, the user guide, the reference and the developer documentation,
  to read on a PC
- `dev`, the speech library, its examples, the protocol constants and the
  Talkie sketch helper, for your own programs

Copy the `joshua` folder, not the `joshua-<version>` folder around it, to the
Next's SD card and follow [the user guide](docs/user-guide.md).

## Quick Install

1. Put any speech ROMs, Pico languages and Talkie files in the `joshua`
   folder's `roms`, `pico` and `talkie` folders. You can
   skip this and add them later.
2. Copy the `joshua` folder, not the `joshua-<version>` folder around it, onto the
   Next's SD card.
3. Start the Next with the Pi in its socket, and wait 90 seconds for the Pi
   to start.
4. In the NextZXOS Browser, open that folder and press ENTER on
   `install.bas`.

It is recommended to read the full installation instructions included in the [user guide](docs/user-guide.md).

## Documentation

- [docs/user-guide.md](docs/user-guide.md): what you need, speech ROMs,
  install, first use of `.speak`, the demo and examples, and Currah
  MicroSpeech programs.
- [docs/reference.md](docs/reference.md): the installer in detail, every
  `.speak` option, the speech engines, every message and the Pi side.
- [docs/library.md](docs/library.md): the speech library for your own
  programs.
- [docs/protocol.md](docs/protocol.md): the bytes on the link, for a client
  of your own.
- [docs/emulator.md](docs/emulator.md): running Joshua programs in jNext with
  the daemon on the PC.
- [CONTRIBUTING.md](CONTRIBUTING.md): building, tests and commits.

## Building from source

The Next side builds with sjasmplus, PowerShell 7 and Python 3, and the Pi
package with Docker. [CONTRIBUTING.md](CONTRIBUTING.md) gives the build and
release commands, how to run the tests and what they need.

## Licences

- `next/` and `protocol/` (the dot command, the speech library, `speech.h`,
  `speech.bas`, the installer, the examples and the protocol definition):
  MIT. See `LICENSE-MIT`.
- `pi/` (`joshuad`, `joshua`, `JSPI` and the install scripts): GPL-3.0-or-later. See
  `LICENSE-GPL3`. Three files in it, the SP0256 engine, its allophone table
  and the table's header (`sp0256_table.h`), are MIT, from pico-speek. Four
  more, the TMS5220 engine and its tables and the TMS7000 CPU core, are
  BSD-3-Clause, from MAME. Two more, the exact SP0256 emulation, are
  GPL-2.0-or-later, from GmEsoft/SP0256_CTS256A-AL2 (Joseph Zbiciak, Michel
  Bernard), used under GPL-3.0-or-later with the daemon.
- `scripts/` (the build and release scripts, the BASIC tokeniser, the Currah
  ROM tools, the PC stand-in for the Pi and the Talkie sketch helper): MIT.
- `docs/` (the user guide, the reference, the library, protocol and
  emulator documents):
  MIT.
- `tests/` follows the code it tests: `tests/next` is MIT, `tests/pi` is
  GPL-3.0-or-later.

The release zip carries `LICENSE-MIT`, `LICENSE-GPL3` and `LICENSING.md`.

The daemon links eSpeak NG, which is GPL-3.0-or-later, and SVOX Pico, whose
code and en-GB language data are Apache-2.0; the Pi package lists
its components in `NOTICES`, and the source archive of the same version holds
their source. The Next and the Pi are separate programs on separate machines
that exchange frames over a serial line, so the Pi side's licence places no
condition on programs that use the speech library. No speech ROM is part of
Joshua; the ROMs you install are yours. See `LICENSING.md`.
