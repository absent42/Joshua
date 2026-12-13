<!-- SPDX-License-Identifier: MIT -->
# Contributing

## What to install

- sjasmplus (the CI uses v1.24.1), for the Next code.
- PowerShell 7 (`pwsh`), for the Next build and release scripts.
- Python 3.12 or later, then `python -m pip install -r requirements-dev.txt`.
- Docker, for the Pi tests and the Pi package. On Windows, run the Docker
  commands below from Git Bash.

## Local paths

Copy `local.env.example` to `local.env` and set the paths you have. The tests
and the PowerShell scripts read it; a variable already set (not empty) in the
environment wins. Save it as UTF-8. `local.env` is ignored by git: never commit
it. Without a path, the tests that need it skip and name the variable.

## Building

The Next code, from PowerShell in the repository:

```
.\scripts\build-next.ps1
```

This writes `build\SPEAK`, `build\JSEND`, `build\speech_lib.bin`,
`install.bas`, `update.bas`, `uninstall.bas` and `demo.bas` in `build`, the
examples, and `CURRAH` and its parts in `build\currah`; each assembled file
has a `.sym` file beside it. It also writes the test builds, which are not
released: `itest.bas`, `utest.bas`, `ntest.bas`, `stest.bas`, `iuart.bas`
and `dtest.bas`, the board check menu `nb.bas`, and the test fixtures in
`build\fixtures`. The version that install, update and uninstall show is the
whole `VERSION` value in `pi\Makefile`, such as `0.6` or `0.6.1`; `-Version`
overrides it. sjasmplus comes
from `SJASMPLUS` (see "Local paths"), else from PATH.

`-Target lib`, `dot`, `fixtures`, `currah`, `install`, `examples` or
`prebuilt` builds one part. `-Target dot` builds `SPEAK` and `JSEND`, and
first writes `build\speech_dot.asm`, the library the dot commands include
(below).

`.\scripts\build-next.ps1 -Target lib` in PowerShell builds the library on
its own at 0x8000 as `build\speech_lib.bin` with `build\speech_lib.sym`; it
also writes `build\speech_min.asm`, `.bin` and `.sym`, the library with
groups list, mark, stream and pump left out.
`-Target examples` builds `build\hello.bin`, `build\ticker.bin`,
`build\game.bin`, `build\voices.bin` and `build\chip.bin`, each with a
`.sym`.

`-Target prebuilt` builds the examples a release holds ready made, `hello.c`
(z88dk) and `hello.bas` and `game.bas` (NextBuild), into `next\prebuilt` with
the hashes of their sources. It needs `Z88DK_DIR` and `NEXTBUILD_DIR`, with
NextBuild on the repository's drive, and is not part of the default target.
Run it and commit `next\prebuilt` whenever `python scripts\prebuilt.py check`
reports a difference: it hashes each example it builds, `next\lib\speech.asm`,
the wrapper for its route (`speech_z88dk.asm` and `speech.h`, or `speech.bas`)
and `protocol\joshua_proto.inc`. `release.ps1` runs the check and stops when
it fails.

The dot commands use a smaller build of the library: `build-next.ps1`
writes `build\speech_dot.asm` with `next\lib\speech_subset.py`, which drops
from `speech.asm` the blocks of omit group `dot`: the lines between
`; omit begin: dot` and `; omit end` (a begin line may name several
groups, lower-case, separated by spaces; blocks do not nest). They hold
`speech_restart`, `speech_mark`, `speech_error_cmd`, `speech_audio`,
`speech_list`, `speech_listed` and the code only they use. Keep those
markers in step when changing the library.

`<version>` below is the release version, the `VERSION` line in `pi\Makefile`:
`<major>.<minor>` or `<major>.<minor>.<patch>`, digits only. A fix release
raises the patch number, as 0.6 to 0.6.1; editing the line rebuilds the Pi
programs that carry it. Both scripts refuse any other version. HELLO carries
major and minor only, so `joshua version` shows `joshua 0.6.1 daemon 0.6 proto
2`. The library (`SP_LIB_MAJOR`,
`SP_LIB_MINOR` in `speech.asm`, `speech.h` and `speech.bas`), the Currah body
(`CB_VERSION_MAJOR`, `CB_VERSION_MINOR` in `next/currah/currah.inc`) and the
CURRAH launcher (`CURRAH_VERSION` in `next/dot/currah.asm`, and `../CURRAH -v`
in `next/currah/currah.txt`) carry their own versions, major.minor only: the release in which
each last changed. `tests/next/test_versions.py` checks that the library's
three copies agree and that none is newer than the release.

The Pi package, from Git Bash in the repository (Docker, emulated ARMv6):

```
bash pi/scripts/build-release.sh <version>
```

It writes `build/release/joshua-pi-<version>.zip`, the matching source
archive `build/release/joshua-pi-<version>-src.tar.gz`, and
`build/release/JSPI`, the static receiver the installer sends to the Pi.
Unless their archives are already in `pi/third_party`, it downloads eSpeak
NG and SVOX Pico.

The release folder and zip, from PowerShell, once the Pi package and `JSPI`
exist. It runs `build-next.ps1` itself:

```
.\scripts\release.ps1 -Version <version>
```

It writes `build\release\joshua-<version>\` and
`build\release\joshua-<version>.zip`: `joshua` (the card files), `docs`
(`user-guide.md`, `reference.md`, `library.md`, `protocol.md`) and `dev` (the
tracked files of `next/lib`, `next/examples` and `protocol`, and
`scripts/lpc-from-talkie.py`, under the same paths), with `READ-ME-FIRST.txt`
and the licences at the top. The workflow `.github/workflows/release.yml`
does the same on a Linux runner and attaches the zip and
`joshua-pi-<version>-src.tar.gz` to a release. It runs when a release is
published on GitHub, never on a push. The release tag must be `v<version>`,
matching the `VERSION` line in `pi/Makefile`, or the workflow fails and
attaches nothing.

## Running tests

Build the Next code first (above): the tests in `tests/next` read its output
in `build`. Then run one file, or one test, at a time:

```
python -m pytest -q tests/next/test_dot.py
python -m pytest -q tests/next/test_dot.py::test_no_args_help
```

A whole-directory run is refused unless `FULL_SUITE=1` is set. From Git Bash:

```
FULL_SUITE=1 python -m pytest -q tests/next
```

From PowerShell, set it first with `$env:FULL_SUITE = '1'`.

The Pi tests run in the dev container. Build it, eSpeak NG and SVOX Pico once:

```
docker build -t joshua-dev -f pi/Dockerfile.dev pi
MSYS_NO_PATHCONV=1 docker run --rm -v "$PWD:/src" -w /src joshua-dev sh pi/scripts/fetch-espeak.sh
MSYS_NO_PATHCONV=1 docker run --rm -v "$PWD:/src" -w /src joshua-dev sh pi/scripts/fetch-pico.sh
```

Then, for one file:

```
MSYS_NO_PATHCONV=1 docker run --rm -v "$PWD:/src" -w /src joshua-dev sh -c "make -C pi host && python3 -m pytest -q -p no:cacheprovider tests/pi/test_link.py"
```

To run the ROM tests, mount your speech ROM folder and name it with
`-v "/path/to/roms:/roms:ro" -e ROM_DIR=/roms`. For the Talkie tests, mount
Talkie's `examples` tree, or a flat folder of its sketches, the same way and
set `TALKIE_DIR`.
`MSYS_NO_PATHCONV=1` is only needed in Git Bash.

## What the tests need

| Tests | Need | Set |
|---|---|---|
| `tests/next` | the Next build (above); `test_release.py` also runs sjasmplus | `SJASMPLUS` or PATH |
| `tests/next` 48K, Currah and release tests | NextZXOS's `48.rom` and `usr0.bin` | `NEXTZXOS_DIR`, or `ZX48_ROM` and `USR0_BIN` |
| `tests/next` Currah tests | the Currah MicroSpeech ROM and its programs | `CURRAH_ROM`, `PROGRAMS` (default `roms/currah.rom`, `roms/programs`) |
| `tests/next/test_lib_api.py` C tests | z88dk | `Z88DK_DIR` |
| `tests/next/test_boriel.py`, `tests/next/test_game.py` Boriel cases | NextBuild | `NEXTBUILD_DIR` |
| `tests/next/test_prebuilt.py` rebuild tests | z88dk, NextBuild | `Z88DK_DIR`, `NEXTBUILD_DIR` |
| `tests/next/test_release.py` zip tests | the Pi package, built as above | - |
| `tests/pi` ROM tests | the speech ROMs (see [Speech ROMs](docs/reference.md#speech-roms) in the reference) | `ROM_DIR` in the container |
| `tests/pi/test_tms5220.py`, `test_vocab.py`, `test_vocab_client.py`, `test_tms_names.py`, `test_streams.py` Talkie tests | Talkie's `examples` tree or a flat folder of its sketches | `TALKIE_DIR` in the container |
| `tests/board` emulator tools | jNext (it must run the `NEXTREG A,n` opcode, ED C7; 1.5.0 does not) and NextZXOS; `emu_speak.py` also Docker and `scripts\pcpi-setup.ps1` run once | `JNEXT`, `NEXTZXOS_DIR` |
| `tests/board/card.ps1` | Talkie's `examples` tree or a flat folder of its sketches, for the TMS5220 words | `TALKIE_DIR` |
| `tests/board/p3_replay.py` | the board's Pi | `JOSHUA_PI_PW` |

No ROM image is part of the repository or of a release. Never commit one.

## Continuous integration

`.github/workflows/test.yml` runs on a push to main and on every pull
request. It builds the Next code and runs `tests/next`, then runs `tests/pi`
in the dev container. Tests that need a ROM, an emulator, z88dk, NextBuild
or the board skip there.

## Commits

- Write the test first and watch it fail, then make it pass.
- One change per commit. A short subject line, then a summary of what changed;
  no story of how you got there.
- Each new source file starts with an `SPDX-License-Identifier` line: MIT in
  `next/`, `protocol/`, `scripts/`, `docs/` and `tests/next`, GPL-3.0-or-later
  in `pi/` and `tests/pi`; a test follows the code it tests, so a test of an
  MIT script is MIT wherever it sits. A Markdown file takes it as an HTML comment on its
  first line. See `LICENSING.md`.
- Text only in code, comments and documentation: no emoji, and a plain `-`
  rather than a long dash.
