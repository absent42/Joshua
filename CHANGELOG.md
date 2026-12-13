<!-- SPDX-License-Identifier: MIT -->
# Changelog

Changes to Joshua, newest first. A fix release raises the third number of the
version, as 0.6 to 0.6.1.

## 0.6.1 - not yet released

### Fixed

- eSpeak NG: the language codes `en-gb`, `fr-fr` and `es-mx` now speak. They
  were listed by `.speak -l` and accepted by `-v`, but gave no sound and no
  error. A language code that several voices list now uses the voice with the
  highest priority for it, so `en-gb` and `en` are both English (Great
  Britain).

### Changed

- The version may have a third number for a fix release. `joshua version`,
  the installer's report and the daemon's start-up line in the log show the
  full version. The daemon's version from HELLO stays major and minor, so
  `joshua version` shows `joshua 0.6.1 daemon 0.6 proto 2`. The protocol is
  unchanged.
- Library guide: a TIMEOUT, BADFRAME or NODAEMON against a setting's command
  is a failed exchange, not a refusal; the library sends the setting again
  after the reopen.
- README: a short install section.

### For contributors

- `VERSION` in `pi/Makefile` may be `<major>.<minor>.<patch>`. Editing it
  rebuilds the Pi programs that carry it, and `build-release.sh`, the release
  scripts, the tests and the board tools take it from there.
- `tests/board/pi.sh install` takes the version as an argument and checks
  that the installer's restart started the new daemon.

## 0.6 - 2026-12-12

The first release.

- Pi daemon `joshuad` and client `joshua`, with four engines: eSpeak NG
  (English, French, German, Spanish and Italian, with Klatt and the other
  voice variants), SVOX Pico (British English, more languages by user
  install), SP0256 allophones and TMS5200/5220 LPC with vocabularies and
  streams. The sound returns to the Next over I2S.
- Installer: `install.bas`, `update.bas` and `uninstall.bas`, run from the
  Browser. They send the package over SPI where the Next supports it, else
  over the UART, and install your speech ROMs, Pico languages and Talkie
  vocabularies, refusing damaged files.
- `.speak` dot command: text or allophones, engine, voice, pitch, speed and
  volume options, word marks and a 256-byte buffer.
- Currah MicroSpeech launcher: `currah.bas` and `CURRAH` run Currah programs
  from their TAP files through a patched copy of the 48K ROM, with the Pi
  speaking for the Currah unit.
- Speech library for your own programs, in Z80 assembly, C with z88dk and
  Boriel ZX Basic with NextBuild. It never waits: a game calls it from its
  frame interrupt and queues speech as it goes. Examples, pre-built programs
  and a demo.
- Protocol 2, with the client kind and version in HELLO.
- Documentation: README, user guide, reference, library guide, protocol, and
  build and test instructions in CONTRIBUTING. Licensed under MIT and GPL 3.
