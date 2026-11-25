# RS7000 – note dai manuali (Owner's Manual, Service Manual)

Fonti: `Manuals/RS7000_user_manual.pdf` (352 pagine) e `Manuals/RS7000_service_manual.pdf` (99 pagine, Ver.1.2).
Qui solo cio' che serve al motore sequencer, collegato agli indirizzi del firmware (SPEC.md).
**[M]** = detto dal manuale, non ancora verificato nel firmware. **[M=F]** = il manuale conferma cio' che il firmware fa.
I numeri "p." sono le pagine stampate del manuale utente (coincidono con le pagine del PDF).

## 1. Hardware (service manual)

- CPU **HD6417709F80B** = SH7709 (SH-3), 80 MHz (quarzo EXTAL1 10 MHz x8). Conferma la lingua Ghidra SuperH:BE:32.
- Programma in 2 flash da 16 Mbit (IC37 "Program 1", IC79 "Program 2"): sono i **2 blocchi** del `.PGM`
  (l'updater dice "Include : 2 block of OS"). Coerente con blocco 1 + seg2 a 0x80200000.
- **ROM dati IC43 (16 Mbit, "PATTERN" nello schema a blocchi)**: le 5980 frasi preset stanno qui, NON nel `.PGM`.
  Quindi i dati delle frasi preset non sono ricavabili dal file di aggiornamento.
- RAM: SDRAM 64 Mbit (IC23) + SRAM 1 Mbit con batteria (IC34). La SRAM di backup tiene solo il setup di sistema
  (manuale utente: pattern/song si perdono allo spegnimento).
- Generatore di suoni SWP30B (AWM2), 62 voci. MIDI IN/OUT A/OUT B sulle porte SCI della CPU.
- Combinazioni all'accensione: test program = [PATTERN]+[PATT CHAIN]+[UTILITY]; aggiornamento OS = [REC]+[STOP]
  (accetta anche un SMF con il SysEx del kernel); factory set = [OCT DOWN]+[OCT UP]+[STORE].
- Test MIDI: pattern `AA EF 00 55` su IN->OUT A e IN->OUT B (cercabile nel firmware per trovare il codice di test).

## 2. Specifiche del sequencer

- 480 PPQN, BPM 1.0-300.0 [M=F: 10..3000 in 0,1 BPM]. Polifonia massima sequencer **124 note** [M=F: lista da 124 voci].
- Capacita' circa 259.000 note. Pattern: 64 stili x 16 section (A-P), lunghezza 1-256 misure, 256 frasi utente per stile.
  Song: 20, 16 tracce + BPM + scene/mute, 999 misure, tempo di misura variabile per misura. Chain: 20.
- Tempi di misura: 1/16..16/16, 1/8..16/8, **1/4..8/4** [M]. SPEC 1 dice 1/4..7/4 (39 codici): da ricontrollare
  se esiste il codice di 8/4.
- Gate di una nota (Edit): 000:001 .. 999:479, cioe' beat:clock (480 clock per beat).

## 3. Registrazione (p.77-84, 161-163, 184-190)

- **REC TYPE Song**: REPLACE, OVERDUB, PUNCH, STEP, GRID = valori 0..4 di `8c527b10` [M=F per 0, 1, 2: vedi SPEC 4.9;
  3 e 4 seguono l'ordine della tabella di stringhe del firmware]. Con 3 e 4 lo stop esterno e' ignorato.
- REC TYPE Pattern: REPLACE, OVERDUB, STEP, GRIDSTEP (niente punch). Chain: solo REPLACE (STEP solo per la traccia BPM).
- **REC TRACK Song**: TR1-16, **MULTI**, BPM, SCENE. MULTI registra le 16 tracce insieme (canale MIDI n -> traccia n):
  e' quasi certamente il parametro 0x1c (`8c524774`) che mette `8c52643e` = 0xFE [M].
  MULTI non ammette STEP/GRID; BPM non ammette OVERDUB/GRID; SCENE ammette solo REPLACE/PUNCH.
- Punch: IN/OUT da 001:1 a 999:4 (misura:beat).
- REC LOOP (solo Pattern): la frase gira finche' non si preme STOP; con OFF la registrazione finisce dopo un giro.
- REC QUANTIZE: 60/80/120/160/240/320/480, swing 50-75% (binarie) e 66-83% (terzine) [M=F, SPEC 4.8].
  Quantize si applica anche ai controller; in OVERDUB quantizza anche i dati gia' presenti.
- Count-in: UTILITY REC COUNT OFF/1-8 misure. Con arpeggio attivo la registrazione parte senza count-in.
- Chain: un cambio di stile/section si registra una volta per misura, all'inizio della misura successiva.
- Step: STEP 1-9999 clock; gate 1-200%; velocity 1-127 o RND1-4 (valori 128-131). Grid step: 16 posizioni per misura,
  gate 1-999% della sedicesima; oltre i 4 beat si usa OCT UP.
- Overdub "stampa" Grid Groove / Play FX / MIDI Delay sulla frase e poi azzera quei parametri della traccia.

## 4. Parametri di traccia (Play FX, MIDI Delay, Groove)

Mappa del record di traccia da 0x5c byte (SPEC 2), verificata nel codice di riproduzione salvo dove indicato:

| Indice SPEC | Manuale | Range | Verifica |
|---|---|---|---|
| `[1]` | NOTE OFFSET (pagina Note) | -99..+99 semitoni | [M=F] note-on: nota + `[1]` + note offset del groove |
| `[2]` | GATE TIME | 0-200% | [M=F] tabella `i*256/100`, minimo 1 |
| `[3]` | VELOCITY offset | -127..+127, risultato 1..127 | [M=F] `FUN_8c0dcaaa` |
| `[4]` | **BEAT STRETCH** | 25,33,50,66,75,100,125,150,200,300,400% | [M=F] tabella 3,4,...,48 /12, indice 5 = 100% |
| `[5]` | CLOCK SHIFT | -480..+480 clock (passi da 5) | [M=F] il setter sposta la posizione di nuovo - vecchio |
| `[6]` | SWING | -120..+120 clock sulle crome in levare | [M=F] gia' in SPEC 4.3 |
| `[7]` | ? | ? | **[?]** nessun lettore in riproduzione |
| `[8]` | UNISON (OFF, x2..x8) | numero di copie extra | [M=F] `FUN_8c0dcc7c` |
| `[9]` | OCTAVER -10..+10 | nota + valore*12 | [M=F] |
| `[0xa]`, `[0xb]` | HARMONIZE 1, 2 -99..+99 | nota + valore | [M=F] |
| `[0xc]` short | MIDI DELAY TIME 30-1920 | tick, scalato dal beat stretch | [M=F] `FUN_8c0dda90` |
| `[0xe]` | DELAY LEVEL 0-127% | % della velocity; 0 = niente delay | [M=F] note-on e `FUN_8c0ddd10` |
| `[0xf]` | REPEAT TIMES 0-64 | contatore delle ripetizioni | [M=F] |
| `[0x10]` | FB VELOCITY -127..+127 | sommata a ogni ripetizione; <= 0 chiude | [M=F] |
| `[0x11]` | FB NOTE -24..+24, RND | fuori da 1..127 chiude | [M=F] |
| `[0x12]`, `[0x13]` | FB GATE TIME, FB CLOCK -100..+100% | gate e tempo della ripetizione | [M=F] |

Note sul comportamento:
- Beat Stretch: il firmware usa 16/12 = 133% dove il manuale dice 125%. Da verificare quale dei due e' vero.
- Clock shift negativo: le note che finirebbero prima dell'inizio della frase si accumulano all'inizio (p.89).
- MIDI delay, feedback: ogni ripetizione = precedente x FB GATE (o FB CLOCK); esempio 240 con -50% -> 120, 60, 30.
  FB VELOCITY si somma a ogni ripetizione; FB NOTE somma semitoni (RND = casuale).
- **Grid Groove** (16 sedicesime): NOTE OFFSET -99..+99, CLOCK SHIFT -120..+120, GATE OFFSET -120..+120,
  VELO OFFSET -127..+127 [M=F, SPEC 2 `[0x1c + 4*slot]`].
- Play FX e Groove valgono anche per l'arpeggio [M=F, SPEC 4.7].

## 5. Arpeggio e Setup (p.107-110)

- TYPE: OFF, UP, DOWN, ALTER1, ALTER2, RANDOM -> 0..5 [M=F]. ALTER1 = nota di inversione una volta (tipo 3),
  ALTER2 = due volte (tipo 4), come nel firmware.
- SORT ON/OFF = byte 1 [M=F]. Con SORT OFF, DOWN suona dall'ultimo tasto premuto al primo.
- **HOLD ON/OFF = byte 2** dei parametri arpeggio [M=F: al rilascio la nota resta in una bitmap a `8c526588`, SPEC 4.7].
- OCT RANGE 1-4 = byte 3.
- **Knob Assign: 31 manopole** (KNOB SELECT 1-31), ognuna con parametro (CC 1-119 tranne 32, pitch bend, BPM,
  parametri Play FX e MIDI delay) e traccia (AUTO o 01-16). Sono le **31 coppie a `+0x656`** del blocco Song [M].
  Muovere una manopola in play blocca la riproduzione dei dati di quel parametro fino a stop/cambio stile/section.
- **Out Channel**: per traccia, destinazioni TG, MIDI A, MIDI B, ciascuna OFF o 1-16. Sono i **3 byte a `+0x61e`**
  (default `t, FF, t` = TG ch t, MIDI A OFF, MIDI B ch t) [M].

## 6. Pattern, Chain, Song in riproduzione

- UTILITY **PATTERN QUANTIZE**: 1, 1/2, 1/4, 1/8, 1/16 -> quando avviene il cambio di stile/section in Pattern. [M=F: SPEC 4.10, `8c528c93` 0..4 -> misura, 960, 480, 240, 120 tick]
- Chain: STYLE puo' essere OFF (pausa, la catena continua) o END (stop). Tracce PATT, SCENE, BPM.
- JUMP (Song, Pattern, Chain): misura a cui tornare allo stop ([SHIFT]+[STOP] la imposta). [SHIFT]+[PLAY] = ripetizione Song.
- Transpose -36..+36 (Pattern/Chain/Song). TRNS ON/OFF per frase (Pattern Patch). NOTE SHIFT per traccia del pattern -127..+127.
- Mute/Solo: un solo brano in solo alla volta. **TG MUTE MODE** AUDIO/MIDI: con MIDI una nota gia' suonata
  non riparte allo smute; l'uscita MIDI viene comunque spenta.
- **EVENT CHASE**: OFF, PC, PC+PB+CTRL, ALL (tutto tranne le note) quando si parte da un punto qualsiasi.
- PATTERN BPM HOLD: se ON il BPM non cambia cambiando stile.
- Scene: memorizza mixer, voice edit, mute, groove, play FX, MIDI delay, BPM e transpose di tutte le tracce.
  5 scene + 5 mute per Song/stile [M=F: +0x03a e +0x044].

## 7. MIDI (UTILITY p.260-262, appendice p.325-333)

- MIDI SYNC: INTERNAL, MIDI, MTC [M=F: `8c528c88` = 0, 1, 2]. In MTC riceve quarter frame e invia MMC
  (STOP `F0 7F 7F 06 01 F7`, DEFERRED PLAY `06 03`, LOCATE `06 44 06 01 hr mn sc fr ff`). Non invia MTC.
  MTC START OFFSET hh:mm:ss:ff.
- MIDI CLOCK OUT: OFF, A, B, A+B. MIDI CONTROL (start/continue/stop/SPP): OFF, IN, OUT A/B/A+B, IN/OUT A/B/A+B.
- ECHO BACK: OFF, THRU A/B/A+B, REC MONITOR (ritrasmette sul canale/porta della traccia selezionata).
- MIDI FILTER per tipo (note, PB, PC, CC, CAT, PAT, SysEx), sia in uscita sia in ingresso al sequencer.
- **SysEx Section Control** ricevuto dal sequencer: `F0 43 7E 00 ss dd F7` (cambio di section via MIDI). Da cercare nel parser.
- Song Select ricevuto e trasmesso (se MIDI control abilitato) [M=F: limiti < 0x14 in Song, < 0x40 in Pattern].
- Il sequencer trasmette Local Control (CC 122) e i messaggi di modo; RPN = CC101/100 + CC6 **+ CC38**,
  NRPN = CC99/98 + CC6 (senza LSB) [M=F evento 0xF3, ma da verificare se l'NRPN manda anche CC38].
- Identity reply: `F0 7E 7F 06 02 43 00 41 14 04 00 00 00 01 F7`. Model ID parameter change TG: `F0 43 1n 6A ...`.

## 8. File

- PATT `.R2P` (stile: 16 pattern + frasi utente + impostazioni), SONG `.R2S`, ALL `.R2A`; campioni in `.R3P/.R3S/.R3A`.
  Il contenitore su disco e' YSFC, descritto in SPEC 5c [verificato sui file `AUTOLD_*.R2A` di `RS7000FGrp/`].
- Documenti del gruppo FB (`RS7000FGrp/`: FAQ non ufficiale v0.5, "Mode Definitions" Yamaha, Live Performance Howto),
  solo cio' che non e' gia' sopra:
  - Frase piu' corta della traccia: si ripete fino alla fine; piu' lunga: troncata alla fine del pattern. Frasi di
    lunghezze diverse nella stessa section formano cicli propri (12 + 8 + 6 misure -> ciclo di 24) [confermato
    dai demo: frasi da 1-2 misure in section da 8, SPEC 2].
  - Una frase utente vive solo nel suo stile (256 per stile); Copy Pattern riusa le stesse frasi, Copy Track ne crea di nuove.
  - La frase ricorda la voce (bank/program in un header, niente program change negli eventi), lunghezza, tempo di
    misura e TRNS [M=F: header della frase SPEC 2]. CONVERT TO SONG inserisce i PC al primo tick della misura.
  - Cambio di stile: breve buco nel clock (ricarica voci ed effetti per 16 tracce); con VOICE SETUP TO TG = off e'
    istantaneo ma senza cambi di voce.
  - Grid record non suona le altre tracce. Pattern non segue lo SPP (solo il MIDI clock); Song si'.
  - Bug noto (FAQ 17.1): registrare a pezzi le tracce PATT e SCENE della catena sposta o perde note.
- SMF: salvataggio solo **formato 0** dal pattern o dalla Song; caricamento formato 0 e 1 nel pattern/Song corrente.
- RM1x PATT e RM1x SONG solo in caricamento. Auto Load all'accensione: `AUTOLD_1..9.R2A` (tasto bianco 1-9).

## 9. Domande aperte che i manuali aiutano a chiudere

1. ~~Tipi di registrazione~~ (0-2 verificati), resta distinguere 3/4 nel codice e il parametro 0x1c (MULTI).
2. ~~Mappa dei parametri di traccia~~ (verificata), resta `[7]`. I limiti dei valori stanno nell'interfaccia, non nel setter.
3. ~~Byte 2 arpeggio = HOLD~~ (verificato).
4. Beat Stretch 125% (manuale) contro 133% (tabella firmware).
5. Esistenza del tempo di misura 8/4.
6. Parser del SysEx `F0 43 7E 00 ss dd F7`.

## 10. Albero delle funzioni (System Overview, p.52-57) e stato del prototipo

Regola (CLAUDE.md): il prototipo funziona come il manuale. Pagine nell'ordine del manuale, premendo piu' volte lo
stesso tasto. Stato: **F** = fatto nel motore e nella GUI, **G** = solo GUI (anteprima nel browser), **P** = parziale,
**ND** = pagina presente ma "non disponibile". Verifica col motore: riferimenti SPEC.

### PATTERN mode ([PATTERN], 15 sottomodi)
| Sottomodo / pagina | Manuale | Stato | Note e verifica col motore |
|---|---|---|---|
| Pattern Play: STYLE, [F1] METER, SECTION, MEAS, [F3] LENGTH, BPM, [F4] decimali | p.72, figure p.32-33 | F | display come nelle figure: funzioni MASTER EFFECT, stato delle 16 tracce, METER a frazione, cursore = valore in negativo; LED F1/F3/F4 accesi = tasti con funzione nella pagina. METER: 39 tempi del firmware (1/4..7/4; manuale fino a 8/4). Cambio di section al PATTERN QUANTIZE: SPEC 4.10 |
| Patch: PHRASE CAT., PHRASE NO., NOTE SHIFT | p.75, figure p.33-34 | P | display come nelle figure (16 caselle `CAT n NNN`, nome categoria e frase, PHRASE METER/LENGTH); PLAY e tasti neri restano nel Patch (passi 9 e 14); US (utente) e nessuna frase; frasi preset non assegnabili (ROM degli stili assente). NOTE SHIFT = section +0x22, applicato dal motore [M: lettore nel firmware non trovato] |
| Phrase Recording: Standby (Play e Patch), Real Time, Step, Grid Step | p.77-84 | P | verificato pagina per pagina in `VERIFICA/P2-03_phrase_recording.md`: Rec Standby Play/Patch, REPLACE/OVERDUB, cambio traccia e SHIFT+tasto, STEP (note, PB, CC) e GRIDSTEP fatti (`record.py`, SPEC 4.6/4.8); count-in manca |
| Groove: Grid Groove | p.85 | F | SPEC 2, 4.3 |
| Play Effects: Harmonize, Note, Time | p.87-89 | F | SPEC 2, 4.4 |
| MIDI Delay: Delay, Feedback | p.90-92 | F | SPEC 4.13 |
| Mixer: Voice Select, Vol/Pan/Out, EQ, Effect Send | p.93-96 | P | Voice Select = voci del prototipo + kit della virtual ROM (G); Vol/Pan (G); EQ e Effect Send ND |
| Voice Edit: LFO, Portamento, Pitch, EG, Filter | p.97-103 | ND | manopole EG/FILTER del pannello agiscono sull'anteprima (G) |
| Effect: Type, Variation, Delay/Chorus, Reverb | p.104-106 | ND | |
| Setup: Arpeggio, A/D Setup, Knob Assign, MIDI Out Channel | p.107-110 | P | Arpeggio F (SPEC 4.7); MIDI Out Channel: un canale per traccia; A/D e Knob Assign ND |
| Master: Master EQ, Master Effect | p.111-113 | ND | MASTER EFFECT ISOLATION sul pannello (G) |
| Save: Save, Export, Rename, Delete, Format | p.114-124 | P | Save = stile in JSON del prototipo (non `.R2P`); Export = SMF; gli altri ND |
| Load: Load, Import, SCSI Setup, SCSI Comm. | p.126-132 | P | Load = `.R2A`/`.R2P`/JSON, demo, stile vuoto; Import = SMF; SCSI ND |
| Job: Job List (00-36) | p.133-153 | ND | elenco navigabile, nessun job eseguito |
| Phrase Edit: Edit Change, View Filter | p.154-156 | P | solo lista eventi in lettura |

### PATTERN CHAIN mode ([PATT CHAIN], 6 sottomodi)
| Pagina | Manuale | Stato | Note |
|---|---|---|---|
| Pattern Chain (riproduzione) | p.159 | F | SPEC 4.11; GROOVE, PLAY FX ecc. non presenti in questo modo |
| Chain Recording | p.161-163 | ND | |
| Master, Save, Load, Job, Edit | p.164-175 | ND/P | come nel modo Pattern |

### SONG mode ([SONG], 14 sottomodi)
| Pagina | Manuale | Stato | Note |
|---|---|---|---|
| Song Play | p.182 | P | Song da SMF; Song dai file della macchina manca (nessun file Song disponibile) |
| Song Recording, Job, Song Edit | p.184-226 | ND | |
| Groove, Play FX, MIDI Delay, Mixer, Voice Edit, Effect, Setup, Master, Save, Load | p.191-211 | come Pattern | |

### UTILITY mode ([UTILITY], 3 sottomodi) e SAMPLING mode
| Pagina | Manuale | Stato | Note |
|---|---|---|---|
| System: MASTER TUNE, FOOT SWITCH, PATTERN QUANTIZE, MEMORY PROTECT | p.257 | P | PATTERN QUANTIZE (Knob 3) F; gli altri ND |
| MIDI Setup | p.260 | P | porta Web MIDI OUT A, generatore interno on/off (G) |
| MIDI Filter | p.262 | ND | |
| SAMPLING: Sampling, Real Time Loop Remix, Sample Edit / Sample Job | p.228-253 | ND | campioni letti dai file (`r3a.py`) e virtual ROM, senza pagine |

Differenze manuale/firmware note: METER fino a 7/4 (firmware) contro 8/4 (manuale); Beat Stretch 133% contro 125%
(SPEC 7); NOTE SHIFT del Patch non ancora trovato nel codice del motore del firmware.
