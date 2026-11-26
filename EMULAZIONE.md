# Emulazione dell'hardware RS7000 (MAME) – stato e piano

Decisione del 2026-11-25: invece di procedere pagina per pagina dal manuale, si emula l'hardware e si fa girare il
firmware originale (OS 1.22). L'emulatore fa da **oracolo** per la riscrittura (`proto/`, Strategia B). Dettagli
tecnici in SPEC 5d.

## Fatto
- Passo 0 (fattibilita' kernel): l'OS non chiama mai il kernel direttamente; unico legame un RTOS stile uITRON 3.0
  via `trapa #31` (628 chiamate, 36 codici; -65 = `def_int`). Il kernel si puo' emulare ad alto livello.
- CPU dallo schema: **HD6417709F80B = SH7709 a 80 MHz**. Manuale in `CPU/` (capitoli utili: 4, 6, 10, 11, 12,
  14/16/17, 18-19, 20).
- Scelta: **MAME** (core SH7709 + SCIF, SWP30, SED1330 gia' presenti) invece di un emulatore nostro in Python
  (troppo lento dal vivo) o in C (piu' lavoro, meno fedelta').
- `MAME/`: checkout sparse del repository ufficiale, compila sul Mac (`MAME/psr`, driver PSR-2000).
- Gemello in MAME: `ympsr2000.cpp` (SH7709 + SED1335 + SWP30), modello del nostro driver.
- Datasheet in `Datasheet/` (SED1335, S1R72104 SCSI, memorie, logica, DAC/ADC). Le ROM in `ROM/` (PSR-2000 = solo
  meta' ROM onde; SU700 = SH senza `trapa #31`) non contengono un kernel utile.
- Repository git del progetto creato (materiale Yamaha e di terzi escluso via `.gitignore`).

## Passi scelti
1. **Fatto** (2026-11-26): `scripts/pgm2mame.py` ricostruisce le due flash di programma (IC037 e IC079, 2 MB
   ciascuna, parole 16 bit little-endian come da programmatore) in `MAME/roms/rs7000/`; il .PGM indica gia' le
   destinazioni in flash (A a 0x020000, B a 0x200000) e i checksum (somma dei byte), verificati.
2. Driver `mame_driver/rs7000.cpp` (collegato in `MAME/src/mame/yamaha/`, eseguibile `rs7k`), partendo da
   `ympsr2000.cpp`: SH7709 80 MHz big-endian, RAM 0x0C000000, blocco B a 0x00200000, SWP30 0x14000000, SRAM
   0x18000000, log di ogni accesso sconosciuto.
3. Avvio senza kernel: blocco A in RAM a 0x8C010000, stack e SR impostati, partenza da `8c010040`.
4. Kernel finto: intercettare `trapa #31` (aggancio nel core o routine SH a VBR+0x100 che scrive su un indirizzo
   magico), all'inizio solo log + ritorno 0; poi implementare i servizi man mano (task/scheduler per primo).
5. Console: catturare la stampa (`8c016024` o SCI0 38400) su log. **Obiettivo della prima versione: prime righe
   sulla console e sequenza di creazione dei task nel log dei `trapa`.**
6. Mappa indirizzi: da SPEC 5d e repo yamaha-rs7000; schema del service manual (immagini) quando qualcosa non torna.
7. Poi: timer/interrupt (TMU, SCIF con interrupt da collegare all'INTC), LCD SED1335, pannello (porte, 74LV164,
   latch 574), MIDI, SRAM, SWP30 (log registri, poi suono con `vrom`), SmartMedia/SCSI per caricare gli AUTOLD.

## In sospeso fuori dal codice
- Chiedere al gruppo FB un dump di IC037 (flash, kernel), IC065/IC068 (ROM onde) e ROM stili, solo uso personale.
- Programma della PSR-2000 (`x031420.ic206`, `x031520.ic205`) come possibile riferimento per il kernel.
