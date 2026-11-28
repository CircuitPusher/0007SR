# Fonti e attribuzioni

Progetto di studio personale. Il firmware, i manuali e i dati Yamaha non sono redistribuiti (vedi CLAUDE.md).

## Firmware, manuali, dati di fabbrica
- **Yamaha Corporation**: firmware RS7000 OS v1.22 (`0532OS_.PGM`), Owner's Manual e Service Manual, contenuto del
  CD originale (`RS7000FGrp/RS7000 Original CD/`: `AUTOLD_1/2.R2A/.R3A`, `rs7000.pdf`), Service Manual della scheda
  AIEB2 (`YAMAHA_AIEB2_SM/`, con i datasheet dei produttori dei componenti: AKM, Analog Devices, Cypress, Renesas,
  Toshiba, TI). Seiko Epson: manuale tecnico del controller SCSI S1R72104 (`Datasheet/DSA00630339.pdf`, MF1529-01),
  base del controller SCSI del driver MAME (EMULAZIONE.md passo 18). Yamaha, RS7000, RM1x e XG
  sono marchi di Yamaha Corporation; questo progetto non e' affiliato a Yamaha.

## yamaha-rs7000 (riferimento sul firmware)
- https://github.com/JaredCabot/yamaha-rs7000, "the yamaha-rs7000 contributors", licenza **CC BY 4.0**
  (frammenti di codice anche MIT). Versione consultata: commit `322baa9` del 2 novembre 2026.
- Usato in SPEC.md 5d: nomi di funzione ricavati dalle stringhe di assert (`data/symbols.tsv`), mappa hardware
  (SWP30B, ROM, chip select), elenco di cio' che manca nell'immagine del firmware. Le informazioni sono state
  riassunte e adattate (non copiate) e, dove i nostri dati le correggono, la differenza e' segnalata.

## Motif-RS7000_ROM_dumper (dump delle ROM dalla console)
- https://github.com/sneak-thief/Motif-RS7000_ROM_dumper, di **sneak-thief**, licenza **MIT** (solo gli strumenti,
  non i dump). Consultato il 27 novembre 2026. Usati i formati dei file d'uscita e il collegamento a CN23 per
  `scripts/dump2mame.py` e per il driver MAME (EMULAZIONE.md passo 14); nessun codice copiato.

## File dal gruppo Facebook RS7000 (`RS7000FGrp/`)
Scaricati dal [gruppo Facebook dell'RS7000](https://www.facebook.com/groups/145607568841675/). Condivisi nel
gruppo da (elenco fornito dall'utente; non e' indicato chi ha caricato quale file):

- Steven YJ Tsai
- Charles Vestal
- Rogier Hartgring
- Roger Helfers
- Gonzini Gonz
- Jan Vandeweyer
- Riccardo Cappai
- Guillaume Laval

Gli autori nella tabella sotto sono invece quelli scritti nei file stessi.

| File | Autore indicato nel file |
|---|---|
| `rs7k-faq.pdf`, *Unofficial Yamaha RS7000 FAQ* v0.5 (7 gennaio 2002) | curata da **Robert** (firma [RvdK]), dagli archivi della mailing list RS7K su Yahoo Groups e da motifator.com. Ringrazia **Erik Wiese (Ephekt7000)**, fondatore della lista, e **Tom Finegan** (idea e revisione). Altri contributi firmati: Dan Conway, Pman, Klaus, ripe, dayv, Bad Mister, simon leclerc, viccab, Ivan, Ivan K, Leon, Jez, Jeff, Jayson Barrons, Dusty, Daniel, Dan, Cross, Bryan Rodgers, Basil, Magnet, e alcuni contributori firmati solo con un indirizzo email (non riportato qui) |
| `rs7000_mode.pdf`, *RS7000: Mode Definitions and Concepts* | **Phil Clendeninn**, Digital Products Support Group, Yamaha Corporation of America |
| `rs7k-performancehowto.pdf`, *The Yamaha RS7000 Live Performance Howto* v0.2 (2002) | **Timo A. Hummel** |
| `DEMO1-4.R1S` | Song demo RM1x (senza autore nel file; probabilmente di fabbrica Yamaha) |
| `Berkovi.r1a` | file RM1x "tutto" senza autore nel file (il nome del file suggerisce "Berkovi"; contiene un pattern chiamato "indeeper") |
| `RS7000 DrumKits and Hits.csv` | nessun autore nel file |

## Raccolta `Online_Yamaha RS7000/` e virtual ROM
- CD di fabbrica (12 demo, AUTOLD, manuali OS 1.2): **Yamaha Corporation**, come sopra.
- `004 Misc/3rd Party Styles/` (HEUTMITT, PROG-TEC, TRICORDF, archivio `RS7000_technostyles.rar` del 2004): autori
  non indicati nei file.
- `004 Misc/3rd Party Samples/` (DRUMCMN/DRUMTEMP `.R3P` e gli Excel `Drum Lists`): autore della raccolta non
  indicato. I campioni vengono da drum machine di vari produttori (Roland TR-808/909/707/727, Linn, Oberheim DMX,
  E-mu Drumulator, Korg, Boss...): diritti dei rispettivi titolari.
- `vrom/` (creata da `scripts/vrom.py`) contiene WAV estratti da quella libreria, abbinati ai nomi dei kit della
  ROM RS7000 del CSV: **solo uso personale, non redistribuire**.
- `vrom/Samplepack/` (ignorata da git): pacchetti scaricati. "Yamaha RM1X" e "RM1xDrumKits" (preset DecentSampler,
  autore non indicato; suoni dello Yamaha RM1x) sono applicati alla virtual ROM da `scripts/vrom_pack.py`.
  "Yamaha TG500 drum samples" di MartinJanus.com (2013, non redistribuibili): presente, non usato.

- `CPU/sh3comn.cpp`/`.h` (periferiche SH-3, R. Belmont) e `CPU/swp30.cpp`/`.h` (O. Galibert): emulazione Yamaha SWP30/30B dal progetto MAME (https://github.com/mamedev/mame), licenza BSD-3-Clause.
- `CPU/HD6417709F80B.pdf`: SH7709 Hardware Manual, Hitachi/Renesas: non redistribuire.
- `MAME/`: sottoinsieme dei sorgenti MAME (file di build, scripts, 3rdparty, src/emu, lib, osd, frontend, devices, mame/yamaha; commit d66c1c7, 2026-11-25), https://github.com/mamedev/mame, licenza GPL-2.0+ nel complesso, BSD-3 per molti file: vedi le intestazioni dei singoli file.

## Freesound
Suoni CC0 1.0 da https://freesound.org per drum voice senza campione: autori e link in `vrom/freesound_crediti.md`.

## E-mu Planet Phatt e file sparsi
`vrom/Samplepack/E-mu Planet phatt/` ("Phatt Hits", dalla raccolta locale rhythm-lab.com; suoni E-mu) e `more samples/`
(autore non indicato): scelte in `vrom/scelte_locali.json`. Solo uso personale, non redistribuire.
