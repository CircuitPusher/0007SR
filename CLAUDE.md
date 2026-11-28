# RS7000 – reverse engineering del motore sequencer (contesto per Claude Code)

Utente italiano (rispondere in italiano), Mac Apple Silicon. Obiettivo: capire il motore real-time del
firmware Yamaha RS7000 (OS v1.22, file `0532OS_.PGM`, 3.624.262 byte, NON incluso: e' di Yamaha, solo studio
personale, niente redistribuzione) per **riscrivere un sequencer compatibile** (Strategia B: il firmware e' solo
riferimento di comportamento) su Teensy / Raspberry Pi / Daisy. Il porting diretto (Strategia A) e' giudicato molto piu' pesante.
Non c'e' una macchina RS7000 per i test: validare con file SMF e con coerenza col codice.

## Regola: il prototipo funziona come il manuale utente
Il prototipo (motore e GUI) deve funzionare come descritto nell'Owner's Manual: stessi modi e sottomodi, stesse
pagine nello stesso ordine (premendo piu' volte un tasto si passa alla pagina successiva), stesse manopole e tasti F
per ogni parametro, stessi range. Riferimento: "Chapter 1, 1. RS7000 System Overview" (p.52-57, albero delle
funzioni) e le pagine di ogni sottomodo; corrispondenze e stato in MANUALI.md 10. Verifica parte per parte del manuale (manuale /
firmware / prototipo, differenze corrette o elencate) in `VERIFICA/` (indice in `VERIFICA/README.md`). Non aggiungere scorciatoie o
comandi che la macchina non ha; una funzione non ancora fatta va mostrata come pagina "non disponibile", non spostata
altrove. Se manuale e firmware divergono, il comportamento del motore segue il firmware e la differenza va annotata.

## Strumenti
- Ghidra 12.2 (macOS ARM, natives compilati, JDK 21 arm64), lingua SuperH:BE:32 (CPU tipo SH-3, big-endian).
- Export decompilati in `exports/` (`RS7000_seq*.c.txt`), prodotti con gli script Ghidra `ExportRange` (indirizzo
  iniziale/finale) ed `ExportNamed` (in `scripts/`). Specifica in `SPEC.md`.
- Mappa indirizzi: blocco 1: offset file X <-> RAM 0x8C00F980+X (gira a 0x8C010000). Seg2 flash 0x200000 letto a
  0x80200000: offset = 0x1e0680 + (addr - 0x80200000). Header 0x680 byte.
- Le funzioni "thunk_FUN_x" sono trampolini; la funzione vera e' x. Le costanti `DAT_*`/`PTR_*` che Ghidra non mostra
  vanno lette dal file con Python (shorts/word big-endian).
- `scripts/resolve_ptrs.py <PGM> exports <out>` fa questo in automatico: crea copie annotate degli export con il valore
  di ogni `PTR_*` (`/*=8c52643e*/`) e di ogni `DAT_*` (`/*=w:short l:word*/`). Conviene fare grep sulle copie annotate.
- `scripts/shdis.py <PGM> <da> <a>`: mini disassemblatore SH (verificato contro Ghidra) che mostra i valori del literal
  pool. Utile quando Ghidra decompila male o una funzione non e' esportata.
- `scripts/ExportAddrs.java` (Ghidra): esporta per indirizzo, crea la funzione se manca, con assembly a scelta.

- `scripts/r2a.py <file>`: lettore dei file dati reali (`.R2A` YSFC: stili, section, frasi, eventi, catene;
  `.R1S` RM1x). Formato in SPEC 5c.
- `scripts/r3a.py <file> [--wav DIR]`: lettore dei campioni `.R3A` (kit, parametri) ed estrazione in WAV.
- `scripts/vrom.py vrom`: **virtual ROM** dei kit di batteria: per ogni suono dei 63 kit ROM (bank 126, nomi dal CSV
  del gruppo FB) sceglie il campione piu' simile della libreria DRUMCMN.R3P (categoria + epoca: Analog 70/80/90 ->
  CR-78/707, 808, 909; "Reverse" = campione rovesciato), piu' lo StandKit GM (127). Scrive `vrom/vrom.json` e
  `vrom/samples/*.wav` (23 MB, campioni di terzi: non redistribuire). La GUI la usa (MIXER > VOICE, canale 10).
- `scripts/vrom_rs7k.py <PGM>`: ROM d'onda virtuale per il driver MAME (`MAME/roms/rs7000/vrom.bin`, da vrom/: non
  redistribuire): forma d'onda dei kit preset -> campione vrom, dalle tabelle del firmware (EMULAZIONE.md passo 13).
  Il driver vuole anche `MAME/roms/rs7000/sin-table.bin` (tabella interna dello SWP30 di MAME, CRC 4305f63c).
- `scripts/pgm2elf.py <PGM> <ELF>`: incapsula i blocchi A e B in un ELF SuperH big-endian (Ghidra lo importa come
  SuperH4:BE:32). `Firmware/rs7000_os122.elf` e' derivato da Yamaha: non redistribuire. (REA non supporta SuperH.)
- **`scripts/gdecomp.sh`: decompilazione su richiesta senza GUI** (Ghidra headless sull'ELF, progetto
  `~/Ghidra/RS7000_ELF`, separato dal vecchio `~/Ghidra/RS7000`). `gdecomp.sh init` una volta (importa, analizza,
  applica i nomi di `scripts/ghidra/names.tsv`); poi `gdecomp.sh [-a] OUT indirizzo|nome...` scrive pseudo-C (con -a
  anche assembly) e i chiamanti. Contiene anche il blocco B, quindi stringhe e tabelle a 0x802xxxxx si risolvono.
  `names.tsv` = nomi dei nostri export + quelli CONFIRMED di yamaha-rs7000 (i nostri hanno la precedenza).

- **MAME** in `MAME/` (sottoinsieme sparse del repository ufficiale, ignorato da git; aggiungere cartelle con
  `git sparse-checkout add`). Compilazione di un solo driver: `cd MAME && make SUBTARGET=psr
  SOURCES=src/mame/yamaha/ympsr2000.cpp -j8` (servono SDL3 e `pkgconf` da Homebrew; prima volta ~10 min).
  `scripts/pgm2mame.py <PGM> MAME/roms/rs7000` ricostruisce le flash IC037/IC079 (derivate da Yamaha: restano in
  `MAME/`, non nel repository).
  **Driver RS7000**: sorgente in `mame_driver/rs7000.cpp` (nel repository), collegato con un link simbolico in
  `MAME/src/mame/yamaha/rs7000.cpp` e registrato in `MAME/src/mame/mame.lst` (`@source:yamaha/rs7000.cpp`);
  compilare con `make SUBTARGET=rs7k SOURCES=src/mame/yamaha/rs7000.cpp -j8`, avviare con
  `./rs7k rs7000 -rompath roms` (con `-log` scrive `error.log`: senza kernel diventa enorme).
  Vista principale "Panel": sfondo `mame_driver/artwork/rs7000/pannello_cp.png` (grafica dell'utente, da
  `GUI_references/pannello_emulatoreCP.png`, 1956x1611 = 4 px/punto) con sopra solo le parti vive; il pannello
  disegnato dal codice resta nella vista "Disegno".
  Vista "Usata" (macchina vissuta: usura, vetro dell'LCD rotto, adesivi punk/acid tekno originali): grafica da
  `scripts/make_usata.py` (PNG in `mame_driver/artwork/rs7000/usata_*.png`, poi `make_layout.py`), avvio `rs7k.sh usata`.
  Da qualsiasi cartella: `scripts/rs7k.sh [FILE...]` avvia (vista Panel) dopo aver messo i file sulla SmartMedia;
  `rs7k.sh carica|nuova|ls|estrai|midi|console|disco|cd|aiuto` (`console`: il terminale diventa la console seriale SCI0,
  via `-bitb socket` e `nc -l`; per le prove `RS7K_CONSOLE="cmd\ncmd"`) (usa smartmedia.py, solo a MAME chiuso, copia in smartmedia.bak).
  Il driver `ympsr2000.cpp` (SH7709 + SED1335 + SWP30) e' il modello per il nostro driver RS7000.
  Scheda opzionale **AIEB2** emulata (opzione di configurazione, default installata): AS1-AS6 e DIGITAL OUT su un
  altoparlante `aieb` a 8 canali (EMULAZIONE.md passo 16). Service manual e datasheet in `YAMAHA_AIEB2_SM/` (non
  redistribuire; il file "what we learnded.txt" li' dentro contiene ipotesi non verificate, in parte sbagliate).
  **Campionamento** (EMULAZIONE.md passo 17): ingresso A/D = microfono/ingresso audio del Mac via OSD, oppure
  `RS7K_ADC_WAV=file.wav` (in loop) per le prove; registratore dell'SSI e rilettura per SAVE nel driver.
  ROM stili e d'onda vere: dump da una macchina col dumper della console seriale (sneak-thief, EMULAZIONE.md passo 14),
  convertiti da `scripts/dump2mame.py DUMPDIR`; il driver li usa se ci sono.
  `scripts/smartmedia.py crea|ls|estrai|controlla SCHEDA` gestisce la SmartMedia da 32 MB dell'emulatore
  (`MAME/nvram/rs7000/smartmedia`, MAME chiuso); `scripts/rs7k_seq.lua` = prove automatiche (`-autoboot_script`).
  **SCSI** (EMULAZIONE.md passo 18): controller S1R72104 su bus `nscsi`, disco rigido sull'ID 5 (`-hard img`, grezza
  o CHD), CD-ROM sull'ID 4 (`-cdrom file.iso`); il disco si monta da LOAD x3 (MOUNT ID 5, F1).
  `scripts/scsidisk.py crea|ls|estrai IMG` = immagini FAT16 come le formatta la RS7000 (cluster da 16 KB: con
  cluster piccoli il firmware non monta); `rs7k.sh disco FILE...|disco-ls|disco-estrai DIR` (`MAME/scsi/disco.hd`,
  usato a ogni avvio) e `rs7k.sh cd ISO|CARTELLA`. Log dei comandi: `LOG_SCSI` in `KLOG_MASK`.
  MIDI su porte vere: `-midiout1 "IAC Driver Bus 1" -midiin "IAC Driver Bus 2"` (IAC attivo con due bus);
  `swift scripts/midiprobe.swift list|listen PORTA SECONDI|send PORTA [NOTE]` per ascoltare e inviare.

## File dal gruppo FB (`RS7000FGrp/`, non redistribuire)
`AUTOLD_1.R2A` e `RS7000 Original CD/AUTOLD_2.R2A`: 56 stili demo con blocco Pattern, section e frasi utente reali
(dati di prova per il modo Pattern). `DEMO1-4.R1S`: Song RM1x, stesso formato eventi. `.R3A` = campioni.
PDF (FAQ, rs7000_mode, performance howto): poco oltre il manuale, riassunto in MANUALI.md 7.

`Online_Yamaha RS7000/` (raccolta online, non redistribuire): `001 Factory CDs/Yamaha RS7000 BURN/` = 12 demo dei CD
(`01BIGBT4`..`12FUNKRB.R2A`, 1 stile + 1 catena ciascuno, piu' gli AUTOLD gia' noti; le altre cartelle sono copie e .rar),
tutte e 12 le catene suonano fino a END nel prototipo; nessuna Song (`DSNG` vuoto). `004 Misc/3rd Party Styles/*.R2P` =
stili di terzi con sole frasi utente (suonano per intero, nessun preset mancante). `004 Misc/3rd Party Samples/`: due kit di
batteria `.R3P` (DRUMCMN 591 campioni, DRUMTEMP 493; 16 kit = 16 categorie, suoni di drum machine vintage), con
intestazione `A0636 SAMPLE` e campo end a 0 (fatti con un convertitore; `r3a.py` li legge), piu' gli Excel con nota e
nome di ogni campione. Nessuna Song in tutta la raccolta; zip e rar sono copie. `002 Manuals/`: `RS7000V12E.pdf` =
novita' dell'OS 1.2 (section K-P con SHIFT + tasti neri, risoluzione della grid, nuovi filtri, CC79 DISTANCE),
`aieb2.pdf` = service manual della scheda AIEB2; il resto sono copie del manuale o guide gia' viste.

## Riferimento esterno e attribuzioni
https://github.com/JaredCabot/yamaha-rs7000 (CC BY 4.0): documentazione dello stesso firmware, con 222 nomi di
funzione e la mappa hardware. Riassunto e confronto in SPEC 5d. Tutte le fonti (Yamaha, quel repository, autori dei
file del gruppo FB) sono in `CREDITS.md`: tenerlo aggiornato quando si usa materiale di terzi.

## Manuali
`Manuals/` contiene Owner's Manual e Service Manual (PDF, di Yamaha, non redistribuire). Riassunto utile al
sequencer, con le corrispondenze verso gli indirizzi del firmware, in `MANUALI.md` ([M] = solo manuale, [M=F] = confermato).
Per rileggere i PDF: pypdf in un venv (nessun pdftotext installato).

## Stato (fatto)
Formato eventi di traccia, tempo di misura, scansione per traccia con contatore assoluto, timing con
swing/shift/rapporto di tempo, note-on, note-off a liste con gate, MIDI delay, clock/ISR e sync, parser MIDI in
ingresso, trasporto. Vedi SPEC.md per i dettagli e i punti `[?]`.

## Da fare
1. Prototipo del motore: fatto in Python in `proto/` (modi Song, Pattern e Chain, mute/solo/scene, arpeggio, MIDI delay, registrazione Pattern, vedi `proto/README.md`; test con
   `cd proto && python3 -m unittest`). GUI per Song, Pattern e Chain. Prossimi passi: Song dai file
   della macchina, salvataggio in `.R2P`, poi porting C++.
2. Chiarire (vedi SPEC 7): campi [?] del blocco di lavoro Song (SPEC 5b), `F5` e lo stop di END nella catena (SPEC 4.11)
   (formato e ripetizione della frase gia' letti nel firmware, SPEC 4.10 e 5c), MULTI, parametro di traccia `[7]`,
   Beat Stretch 125% contro 133%. (Verificati col manuale: tipi 0-2, parametri Play FX/MIDI delay, HOLD.) (Gia' risolti: Track Play Loop, silenziamento in replace, stop esterno, liste, grid groove, quantize con
   swing, arpeggio.)
3. Eventuali export ancora utili (script `ExportAddrs.java`, per indirizzo; oppure `scripts/shdis.py` per l'assembly
   direttamente dal firmware): `FUN_8c0dc9d8`, `FUN_8c0dcaaa`/`dcad6` (gia in seq_4), `FUN_8c0dd6ec` (invio note),
   `seq_SetTempo`, `seq_SppMoveMidiSpp`.
