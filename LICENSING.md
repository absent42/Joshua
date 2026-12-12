<!-- SPDX-License-Identifier: MIT -->
# Licensing

- `next\` and `protocol\` (Spectrum Next code and the shared protocol definition): MIT. See `LICENSE-MIT`.
- `docs\` (the user guide, the reference and the library, protocol and emulator documents): MIT.
- `scripts\` (the build and release scripts and the tools), `.github\` and the documents at the top of the repository: MIT.
- `pi\` (Pi Zero daemon and client): GPL-3.0-or-later. See `LICENSE-GPL3`.
- `JSPI` (the static Pi program that receives files from `JSEND`): GPL-3.0-or-later, as part of `pi\`. `JSEND` (the dot command that sends them) is MIT, as part of `next\`.
- `pi\src\engine_sp0256.c`, `pi\src\sp0256_al.h` and `pi\src\sp0256_table.h` are MIT, from pico-speek (Copyright 2026 Memotech-Bill), and are built into the GPL-3.0-or-later daemon.
- `pi\src\engine_tms5220.c` and `pi\src\tms5220_tables.h` are BSD-3-Clause, from MAME, and are built into the GPL-3.0-or-later daemon. The BSD-3-Clause licence text is in `pi\package\NOTICES`. `scripts\lpc-from-talkie.py` is MIT.
- `pi\src\tms7000.c` and `pi\src\tms7000.h` (the TMS7000 CPU core that runs the CTS256A-AL2 program) are BSD-3-Clause, from MAME (copyright holders hap and Tim Lindner, commit 8297953c92403285f5d779c898c1de3e15697c7c), and are built into the GPL-3.0-or-later daemon. The BSD-3-Clause licence text is in `pi\package\NOTICES`.
- `pi\src\sp0256_exact.c` and `pi\src\sp0256_exact.h` (the exact SP0256 emulation) are GPL-2.0-or-later, from GmEsoft/SP0256_CTS256A-AL2 (commit 7d10f77af79be549429b3371b9945b91bc1d5b49, files `sp0256.c` and `sp0256.h`, Copyright (c) 1998-2000, Joseph Zbiciak, with changes by Michel Bernard). They are built into the daemon, which is used under GPL-3.0-or-later; that is allowed because the "or later" terms of GPL-2.0 permit GPL-3.0.
- SVOX Pico (jpwhiting/svox-pico, commit 422a3bb69d5f49f9f791b73d72ea7d8aff78d150, Copyright (C) 2008-2009 SVOX AG) is Apache-2.0. `pi\scripts\fetch-pico.sh` downloads it at build time; its library is linked into the GPL-3.0-or-later daemon, which Apache-2.0 allows under GPL-3.0. The Pi package carries its en-GB language data (`en-GB_ta.bin`, `en-GB_kh0_sg.bin`, Apache-2.0) and its licence text and notice as `NOTICE-SVOX-PICO`. Other Pico languages are not distributed: the user downloads them.
- Joshua distributes no speech ROM. The CTS256A-AL2, SP0256-AL2, SP0256-012 and Currah MicroSpeech ROMs are supplied by the user, are kept on the user's Pi and are not part of any release file or of the source.
- Tests follow the code they test: `tests\next`, `tests\board` and the files at the top of `tests\` are MIT, `tests\pi` is GPL-3.0-or-later. Two files differ from their folder, as their SPDX lines say: `tests\pi\test_lpc_tool.py` tests an MIT script and is MIT, and `tests\board\pi.sh` is GPL-3.0-or-later.

Each source file starts with an `SPDX-License-Identifier` line. No code from `pi\` is copied into `next\` or `protocol\`.

## In a release

- `joshua\SPEAK`, `joshua\JSEND`, `joshua\currah\CURRAH` and the `.bas` files: MIT.
- `joshua\JSPI` and `joshua\joshua-pi-<version>.zip`: GPL-3.0-or-later, with the components listed in the package's `NOTICES`. Their corresponding source is `joshua-pi-<version>-src.tar.gz` on the same GitHub release.
- `joshua\JSPI` is linked statically with musl libc (https://musl.libc.org, Copyright (C) 2005-2020 Rich Felker, et al.), which is under the MIT licence; the licence text is the one in `LICENSE-MIT`.
- `joshua\examples`: the programs are MIT. The built files also hold code from the tools that built them:
  - `c\hello.bin` holds parts of the z88dk C library (https://github.com/z88dk/z88dk), which is under The Clarified Artistic License.
  - `boriel\hello.nex` and `boriel\game.nex` hold the run-time library of Boriel ZX Basic 1.18.7 (https://github.com/boriel-basic/zxbasic, (K) 2008 Jose Rodriguez-Rosa, a.k.a. Boriel), which is under the MIT licence; the licence text is the one in `LICENSE-MIT`.
  - `boriel\game.nex` also holds parts of NextLib v10 by David Saphier (em00k), from NextBuild (https://github.com/em00k/NextBuild).
- `dev\`, `scripts\lpc-from-talkie.py` included: MIT.
- `docs\`: MIT.
