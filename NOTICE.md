# Notice

This is an independent, non-commercial project for **education, preservation and interoperability**, in the
same spirit as MAME. The RS7000 was discontinued many years ago; the aim is to document how it works and to keep
the machine, its file formats and the music made with it usable when the hardware fails. It is not affiliated
with, endorsed by or connected to Yamaha Corporation. Yamaha, RS7000, RM1x and XG are trademarks of Yamaha
Corporation.

The analysis studies the behaviour of the firmware to achieve interoperability with independently written
programs (an emulator and a compatible sequencer), within what EU law allows the lawful user of a program
(Directive 2009/24/EC, articles 5(3) and 6). All code here is written independently: the emulator models the
hardware and supplies its own kernel, the sequencer is a rewrite. No Yamaha code or data is published, and
nothing here is meant to replace buying Yamaha's products or to bypass any protection.

## Licences

| Part | Licence |
|---|---|
| Everything not listed below (documentation, `proto/`, `scripts/`, `VERIFICA/`, `vrom/` metadata) | GNU GPL v3 or later, see `LICENSE` |
| `mame_driver/rs7000.cpp`, `mame_driver/artwork/` | BSD-3-Clause, as required for MAME drivers |
| `CPU/` (copies of MAME source files) and `mame_driver/mame-local.patch` (changes to MAME files) | the licence written in each MAME file (BSD-3-Clause; MAME as a whole is GPL-2.0+) |

## Not here, on purpose

Nothing made by Yamaha is in this repository, and none of it may be added:

- **The firmware.** `0532OS_.PGM` (OS v1.22 updater) is Yamaha's copyrighted software. Get your own copy. The
  scripts work on it locally: `scripts/pgm2mame.py` rebuilds the program flash for MAME, `scripts/pgm2elf.py` and
  `scripts/gdecomp.sh` give a disassembly/decompilation in Ghidra. Decompiled listings are not published.
- **The mask ROMs** (style ROM IC093, wave ROMs IC065/IC068) and the boot kernel. They are in no OS update. They
  can be read from a real unit with the serial console dumper by sneak-thief
  (https://github.com/sneak-thief/Motif-RS7000_ROM_dumper) and converted with `scripts/dump2mame.py`. Do not share
  dumps here, and do not ask for them in issues.
- **Manuals.** `MANUALI.md` is a summary with page references and short quotations, not a copy.
- **Factory data and third-party files** (demo styles, samples, the drum sample libraries used to build the
  virtual wave ROM). Only lists, file names and assignments are here; the audio stays on your disk.

Addresses, names and descriptions of firmware behaviour in `SPEC.md` and the other notes come from our own
analysis and from https://github.com/JaredCabot/yamaha-rs7000 (CC BY 4.0). All sources are listed in `CREDITS.md`.

If you hold rights to something here and want it removed, please open an issue.
