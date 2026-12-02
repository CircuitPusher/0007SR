# RS7000 preservation and emulation

An educational and preservation project, in the spirit of MAME: documenting how the Yamaha RS7000 groove
sequencer/sampler (2000, firmware OS v1.22) works, so that the machine, its files and the music made with it stay
usable after the hardware is gone. It is non-commercial and not affiliated with Yamaha.

Two goals:

1. **A compatible sequencer engine**, rewritten from the firmware's behaviour and the Owner's Manual, for small
   hardware (Teensy, Raspberry Pi, Daisy). A Python prototype with a web GUI exists (`proto/`).
2. **A MAME driver** that runs the original firmware (`mame_driver/rs7000.cpp`).

Most of the notes are in Italian. Issues and pull requests in English or Italian are welcome.

You need your own copy of Yamaha's OS updater `0532OS_.PGM`. Nothing from Yamaha is included: see `NOTICE.md`.

## Status

**MAME driver**
- Boots the original OS with a replacement uITRON 3.0 kernel written in the driver (the real boot kernel is in
  no OS update); the serial console prints the same boot log as a real unit.
- LCD (SED1335), panel with keys, LEDs, encoders and knobs (clickable layout), MIDI in/out on real ports,
  SmartMedia (load and save), SCSI hard disk and CD-ROM (S1R72104 controller, images made with
  `scripts/scsidisk.py`), sampling (A/D input, SSI recorder, sample save), optional AIEB2 board (outputs AS1-AS6
  and digital), SWP30B sound through MAME's `swp30` (with fixes to its effect DSP), serial console with input
  (the firmware's debug commands).
- Two panel views: "Panel" and "Usata" (a worn, stickered machine, made by `scripts/make_usata.py`).
- **Missing: the mask ROMs.** Without the style ROM the preset phrases can be played as empty tracks; without the
  wave ROMs the preset drum kits use a virtual wave ROM built from sample libraries (`scripts/vrom*.py`, samples
  not included) and the melodic preset voices are silent. Dumps from a real unit, made with
  [Motif-RS7000_ROM_dumper](https://github.com/sneak-thief/Motif-RS7000_ROM_dumper), are used automatically after
  `scripts/dump2mame.py` (see `EMULAZIONE.md`, step 14).

**Sequencer prototype** (`proto/`, Python 3, no dependencies): Song, Pattern and Chain modes, mute/solo/scenes,
arpeggiator, MIDI delay, pattern recording, reads the machine's `.R2A`/`.R2P` style files. Tests:
`cd proto && python3 -m unittest`.

## Documents

| File | Contents |
|---|---|
| `SPEC.md` | firmware specification: memory map, track event format, timing, sequencer engine, file formats |
| `EMULAZIONE.md` | MAME driver: hardware, kernel replacement, step-by-step log |
| `MANUALI.md` | Owner's/Service Manual summary with firmware addresses |
| `VERIFICA/` | manual vs firmware vs prototype checks, part by part |
| `proto/README.md` | prototype usage |
| `CREDITS.md` | all sources and attributions |

## Building the MAME driver

```bash
git clone --depth 1 https://github.com/mamedev/mame MAME
ln -s ../../../../mame_driver/rs7000.cpp MAME/src/mame/yamaha/rs7000.cpp
(cd MAME && git apply ../mame_driver/mame-local.patch)
python3 scripts/pgm2mame.py 0532OS_.PGM MAME/roms/rs7000
cd MAME && make SUBTARGET=rs7k SOURCES=src/mame/yamaha/rs7000.cpp -j8
./rs7k rs7000 -rompath roms
```

Also add `@source:yamaha/rs7000.cpp` followed by a line `rs7000` to `MAME/src/mame/mame.lst`. On macOS the build
needs SDL3 and `pkgconf` (Homebrew). MAME's `swp30` also wants its internal table `roms/rs7000/sin-table.bin`.
`scripts/rs7k.sh` starts the emulator and manages the SmartMedia image.

## Firmware analysis

`scripts/pgm2elf.py` wraps the two program blocks of the `.PGM` in a SuperH big-endian ELF for Ghidra;
`scripts/gdecomp.sh` decompiles on demand (headless) and applies the names in `scripts/ghidra/names.tsv`;
`scripts/shdis.py` is a small SH disassembler that shows literal pool values.

## Licence

GPL-3.0-or-later, except the MAME driver (BSD-3-Clause) and MAME files: see `NOTICE.md`.
