<!-- SPDX-License-Identifier: MIT -->
# Joshua in an emulator

jNext can start a program of yours in place of the Raspberry Pi on the Next's
Pi header. `scripts\pcpi.py` is such a program: it runs the Joshua daemon on
the PC, in the project's Docker container, so a Next program running in jNext
speaks through it with no board and no Pi.

It is for developing Next programs that use `.speak` or the speech library.
It proves a program's use of the library and the protocol, not the hardware.

## What you need

- Windows, with jNext and NextZXOS on its SD card image. The jNext must run
  the `NEXTREG A,n` opcode (ED C7); jNext 1.5.0 does not.
- Docker Desktop, running.
- Python 3 on PATH, and PowerShell 7.
- This repository, with `build\SPEAK` built (`.\scripts\build-next.ps1`, which
  needs sjasmplus; see [Building](../CONTRIBUTING.md#building) in
  CONTRIBUTING.md).

## Set-up

From PowerShell in the repository, once:

```
.\scripts\pcpi-setup.ps1
```

It builds the `joshua-dev` image, fetches and builds eSpeak NG and SVOX Pico,
and builds the daemon in it (the first run needs the network). It makes the
folder `%USERPROFILE%\.jnext\pcpi` and prints the jNext options to use, for
example:

```
--nextpi --nextpi-dir "C:\Users\you\.jnext\pcpi" --nextpi-qemu "C:\Users\you\.jnext\pcpi\pcpi.cmd"
```

Add them to the jNext command line, or set the same folder and program under
Settings > Preferences > NextPi. `-Dir` puts the folder elsewhere.
`-SkipBuild` makes only the folder.

The folder holds placeholder files: jNext checks that a NextPi download is
there before it starts the program. Nothing is downloaded.

## Use

Start jNext with the options. The daemon starts in a few seconds; the
container ends when jNext does. Put `build\SPEAK` on the card as
`dot/SPEAK`, for example with jNext's
`--sdcard-file-add build\SPEAK --sdcard-file-dest dot/SPEAK --sdcard-file-force`,
then from NextBASIC:

```
.speak -w hello
```

The sound comes out of jNext with the Next's own, a little late: jNext gives
about 100 ms for its own Pi, and the way through Docker adds some. Between
sentences jNext plays silence.

The Pi side is a BusyBox shell on a terminal, with `joshua` on its PATH and
the daemon's socket, settings and log where `joshua` looks for them. So
`.speak`, `.speak -k`, the speech library, `joshua say`, `joshua status` and
`joshua times` work as on AlpineNext. The daemon logs times
(`log_times = 1`) for `joshua times`.

The daemon reads speech ROMs from the repository's `roms` folder, when there
is one (see [Speech ROMs](reference.md#speech-roms) in the reference). Without
them, eSpeak NG and the engines that need no ROM still speak.
`joshua rom install` in the emulator writes into that folder; with no `roms`
folder it writes inside the container, and the ROM is gone when jNext ends.

SVOX Pico speaks the languages fetched into `pi\third_party` by the set-up,
and `joshua pico install` adds to that folder. TMS5220 vocabularies are not
kept: the daemon starts with none, and `joshua vocab install` writes inside
the container, so a vocabulary is gone when jNext ends.

## What differs from the board

- With jNext 1.5.0 the library does not start, as it uses `NEXTREG A,n`.
- Timing is the PC's. The daemon runs in real time; a headless jNext runs
  faster than that, so the Pi looks slower to the Next than on the board.
- There is no AlpineNext beyond Joshua: `.p3` file transfers and its exec
  commands find nothing to answer them.
- The sound is 10 bits, as the Next's I2S input is, and it is heard only
  while NR 0xA2 enables I2S; the speech library sets it.
- Only Windows is handled. On Linux and macOS jNext joins the Pi through a
  pair of FIFOs, which `pcpi.py` does not take yet.

## If it does not speak

- `pcpi: the box stopped` in `qemu.log` in the folder: Docker is not
  running, the image is not built, or the build in the box failed. Run
  `.\scripts\pcpi-setup.ps1` again. The build's errors and the daemon's own
  messages are in the same file, above it; `pcpi_box: joshuad did not
  start` means the daemon failed to start.
- `pcpi: cannot start docker` in `qemu.log`: Docker is not installed, or
  not on PATH.
- `pcpi: no sound` or `pcpi: sound stopped` in `qemu.log`: jNext's sound
  pipe could not be opened or written. The Pi still answers; only its
  sound is lost.
- `pcpi: no -chardev socket in jNext's arguments` in `qemu.log`: jNext
  joined the Pi in a form `pcpi.py` does not take, as on Linux and macOS.
- `.speak` reports "Pi not found": check that jNext was started with the
  options, and that its log says "Raspberry Pi serial link attached to
  UART 1".
