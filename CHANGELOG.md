<!-- SPDX-License-Identifier: MIT -->
# Changelog

Changes to Joshua, newest first. A fix release raises the third number of the
version, as 0.6 to 0.6.1.

## 0.6.1 - 2026-12-13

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

Joshua v0.6: text to speech for the ZX Spectrum Next via the Pi Zero accelerator

- Pi daemon joshuad and client joshua: eSpeak NG (English, French, German,
  Spanish, Italian, Klatt and variants), SVOX Pico, SP0256 allophones and
  TMS5200/5220 LPC with vocabularies and streams; audio returned over I2S
- Installer: install.bas, update.bas and uninstall.bas, SPI transfer with
  UART fallback, speech ROM install with damaged-file checks
- .speak dot command: text, allophones, engine and voice options, speed,
  word marks, 256-byte buffer
- Currah MicroSpeech launcher: currah.bas and CURRAH run Currah programs
  from TAP files through a patched copy of the 48K ROM
- Speech library for Z80 assembly, z88dk C and Boriel ZX Basic: non-blocking,
  tick-driven, NEXTREG start-up, queued utterances, examples and pre-built
  programs, demo
- Protocol 2 with HELLO client kind and version
- Docs: README, user guide, reference, library, protocol, CONTRIBUTING,
  licensing (MIT and GPL3)
- Tests, PC stand-in for the Pi for jNext, CI workflow, release zip layout
