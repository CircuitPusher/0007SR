# Prototipo del motore RS7000 (Python)

Modello di riferimento del motore in modo Song, Pattern e Chain, scritto seguendo `../SPEC.md`. Python 3 puro, senza dipendenze.
Serve a fissare il comportamento prima del porting su Teensy / Raspberry Pi / Daisy.

## Uso

```
cd proto
python3 -m rs7k.cli demo  demo.mid                                 # brano di prova (batteria ch10 + basso ch2)
python3 -m rs7k.cli play  brano.mid uscita.mid                    # suona e registra l'uscita MIDI
python3 -m rs7k.cli play  brano.mid uscita.mid --tracks 9 --swing 30 --gate 80
python3 -m rs7k.cli play  brano.mid uscita.mid --loop 0 --max-ticks 7680
python3 -m rs7k.cli dump  brano.mid --track 9                      # eventi interni dopo la conversione
python3 -m rs7k.cli pattern ../RS7000FGrp/AUTOLD_1.R2A            # stili e section di un file .R2A/.R2P
python3 -m rs7k.cli pattern ../RS7000FGrp/AUTOLD_1.R2A out.mid --style 0 --sections HHIB [--quantize 4]
python3 -m rs7k.cli chain ../RS7000FGrp/AUTOLD_1.R2A              # catene del file (stile+section x misure)
python3 -m rs7k.cli chain ../RS7000FGrp/AUTOLD_1.R2A out.mid --chain 0   # suona la catena fino a END
python3 -m unittest -v                                             # test
```

La conversione mette una traccia RS7000 per ogni canale MIDI (traccia t = canale t) e i tempi nella traccia 0x22.

## Interfaccia grafica

```
python3 -m rs7k.gui                 # apre http://localhost:8700 con il brano demo
python3 -m rs7k.gui brano.mid       # carica un SMF all'avvio (--port N, --no-browser)
python3 -m rs7k.gui ../RS7000FGrp/AUTOLD_1.R2A   # modo Pattern con gli stili di un file .R2A/.R2P
```

**Modo Chain** (tasto PATT CHAIN, con un file `.R2A` caricato): suona la catena del file fino a END. Il display
mostra catena, step, stile e section correnti con il prossimo step, misura (su totale), BPM e la riga MUTE con le
tracce che la catena silenzia in quel punto (eventi `F9` della traccia scene, gia' applicati nell'uscita del
motore). Knob 1 catena (da fermo), knob 3 misura, knob 4 BPM; i tasti A-J non cambiano section (le decide la
catena). PATTERN torna al modo Pattern.

**Registrazione** (manuale p.77-84, `rs7k/record.py`; confronto col manuale in `../VERIFICA/P2-03_phrase_recording.md`):
LOAD > NUOVO STILE VUOTO (in un `.R2A` caricato si aggiunge in fondo), oppure uno stile esistente. [TRACK SELECT] +
tasto sceglie la traccia, [REC] apre il Rec Standby della pagina in cui si e' (PATTERN Play o Patch); [PATTERN]
passa dall'uno all'altro. Play: Knob 1 REC LOOP, Knob 2 REC TYPE (REPLACE, OVERDUB, STEP,
GRIDSTEP), Knob 3 REC QUANTIZE (OFF, 60-480; [F3] SWING 50-75% o 66-83%; solo REPLACE/OVERDUB), Knob 4 BPM ([F4]
decimali); la LENGTH si vede ma si imposta solo in PATTERN Play. Patch: Knob 1 BANK (`*** ***` = voce della frase,
[F1] LSB), Knob 2 PGM, Knob 3 TRNS: vanno nella frase registrata. [PLAY] avvia: i tasti vengono registrati (tick
alla pressione, gate al rilascio, velocity 100); [TRACK SELECT] + tasto cambia traccia durante la registrazione;
[SHIFT] + tasto cancella quella nota finche' e' tenuto. In REPLACE la traccia registrata tace e allo STOP diventa
una frase utente nuova; in OVERDUB le note vengono aggiunte a ogni giro (e si sentono al giro dopo) e il quantize
vale anche per quelle gia' presenti. Con REC LOOP OFF la registrazione si ferma dopo un giro. [STOP] torna alla
pagina di partenza. GRIDSTEP (si apre con [PLAY]): tasti bianchi 1-16 = sedicesime della misura (premere di nuovo
toglie la nota), SHIFT + tasto = NOTE, knob NOTE / GATE TIME (% della sedicesima) / VELOCITY (1-127, RND1-4) / BPM,
◀◀/▶▶ = misura, [OCT UP]/[OCT DOWN] = beat 5-8 / 1-4 nei tempi lunghi, [PLAY] per ascoltare, [STOP] o [REC] per
uscire. STEP (Knob 3 EVENT TYPE NOTE / PITCH BEND / CC000-119, si apre con [PLAY]): grafico dei beat a 32esimi
con puntatore, Knob POINTER (di uno step per scatto) / STEP (1-59 clock e valori di nota) / VELOCITY o VALUE (anche
KEYBOARD, con le tabelle del firmware) / GATE TIME; note inserite al rilascio dei tasti (accordi), [F1] REST,
[F2] TIE, [F3] DELETE, [F4] BACK DELETE, [PLAY] per ascoltare. SAVE (prima pagina, Save) scarica lo stile in un JSON del prototipo (`.rs7k.json`), che LOAD rilegge; non
e' ancora il formato `.R2P` della macchina. Le note dell'arpeggio non vengono registrate.

**Virtual ROM dei kit** (`../scripts/vrom.py`, se la cartella `../vrom/` esiste): le tracce di batteria (canale
10, o frase che indica un kit bank 126/127) suonano con campioni veri al posto del sintetizzatore. MIXER > VOICE
(Knob 3) passa dai suoni sintetici ai 37 kit della ROM ricostruiti (StandKit GM, AnlgKit1, RhBox, Techno...). Le
voci e gli effetti dei kit senza un campione restano muti. I campioni si caricano al primo clic. Con la cartella
`../vrom/Samplepack/`, `../scripts/vrom_pack.py` (dopo `vrom.py`) sostituisce i suoni che hanno un campione RM1x con
lo stesso nome (elenco di trovati e mancanti in `../vrom/pack_report.txt`). Applica anche `../vrom/assegnazioni.json` (file di `Samplepack/SFX` e `PERC` assegnati a orecchio con `../vrom/ascolto.html`); Applica infine `../vrom/scelte_freesound.json` (anteprime CC0 cercate con `../scripts/freesound_search.py`, in `freesound_preview/`; serve `afconvert` di macOS);
Poi `../vrom/scelte_locali.json` (file di `Samplepack/` scelti con `ascolto_phatt.html`);
la sezione `voices` di `vrom.json` non e' ancora suonata dalla GUI.

**Manopole**: quelle senza funzione nel prototipo (EFFECT SEND, LFO, PITCH, ENV.DEPTH) sono grigie e lo dicono;
le manopole dati dicono "nessuna funzione in questa pagina" invece di girare a vuoto; i parametri di traccia non
tornano indietro quando si gira veloce (le risposte vecchie del server non sovrascrivono i valori nuovi); col
trackpad uno scatto ogni 12 pixel, lo scorrimento orizzontale e' ignorato. SEQUENCE PLAY FX, riga bassa, manopola 2
= DELAY LEVEL del MIDI delay.

**Memorie SCENE/MUTE** con un `.R2A`: se la memoria del pannello e' vuota, il tasto richiama quella salvata nel file
per lo stile corrente (mute: la bitmap; scene: tempo, trasposizione, parametri delle tracce e mute), con il
messaggio "(FILE)". STORE salva come prima nella memoria del pannello, che ha la precedenza.

**Modo Pattern** (anche da LOAD con un file `.R2A`/`.R2P`): pagina PATTERN con stile, section, misura e frase di
ogni traccia (U = utente, P = preset, che resta muta). Tasti A-J = section (SHIFT + A-F = K-P, come nell'OS 1.2): da fermo sceglie la section di partenza,
in play chiede il cambio, che avviene al confine del PATTERN QUANTIZE. Come a p.72 del manuale: Knob 1 STYLE (da
fermo) o, dopo [F1], METER della section (39 tempi del firmware: 1/16..16/16, 1/8..16/8, 1/4..7/4); Knob 2 SECTION;
Knob 3 MEAS (posizione) o, dopo [F3], LENGTH (1-256 misure); Knob 4 BPM, [F4] per i decimali. I LED di F1/F3/F4
indicano il cursore. Il PATTERN QUANTIZE (1, 1/2, 1/4, 1/8, 1/16) si regola in UTILITY System, Knob 3, come sulla
macchina. Le modifiche vanno al server una dopo l'altra e vale solo l'ultima risposta.

**Albero delle funzioni** (manuale p.52-57, regola in `../CLAUDE.md`): ogni tasto di sottomodo, premuto piu' volte, passa
alle sue pagine nell'ordine del manuale; quelle non ancora fatte mostrano "non disponibile" e la pagina del manuale.
[PATTERN] alterna PATTERN Play e **Patch** (display ridisegnati sulle figure del manuale p.32-34) (Knob 1 PHRASE CAT. --- / US, Knob 2 PHRASE NO. 1-256, Knob 3 NOTE SHIFT
-127..127, applicato dal motore). MIXER: Voice Select (BANK SYNTH / 126 DRUM / 127 GM DRUM, PROGRAM) / Vol-Pan-Out / EQ /
Effect Send. SETUP: Arpeggio / A/D / Knob Assign / MIDI Out Channel. SAVE: Save (stile JSON) / Export (SMF) / Rename /
Delete / Format. LOAD: Load / Import (SMF) / SCSI. UTILITY: System / MIDI Setup / MIDI Filter. In PATTERN CHAIN ci sono
solo REC, MASTER, SAVE, LOAD, JOB, EDIT. Stato di ogni pagina in `../MANUALI.md` 10. `tests/test_gui.py` controlla anche
la sintassi dello script della pagina con `node --check`. STOP riparte dalla section corrente. Il server calcola 32 misure
in avanti e il browser chiede di estendere il calcolo mentre suona. PLAY FX, groove e setup agiscono sulle tracce
della section di partenza (i parametri valgono per tutto lo stile).

Server locale con la sola libreria standard (`rs7k/gui.py`) + pagina `rs7k/gui_static/index.html`, che riproduce il
pannello frontale descritto nel manuale (pp. 12-19): LCD 240x64 a punti con le pagine Song Play, Play FX (Harmonize /
Note / Timing), Grid Groove, Mixer, Setup (MIDI OUT CH), Edit (lista eventi), Save/Load SMF e Utility; Knob 1-4 e F1-F4;
SEQUENCE PLAY FX con SELECT; trasporto con display LED del BPM; MODE e SUB MODE; SCENE/MUTE con 5 memorie; tastiera a 16
tasti con le sezioni A-J per traccia, mute/solo, transpose e note; TAP e PAD. Le combinazioni con SHIFT seguono il manuale
(SHIFT+PLAY ripetizione, SHIFT+STOP jump, SHIFT+MUTE solo, SHIFT per piu' sedicesime nel groove).

Il motore gira in Python a ogni modifica; il browser suona l'uscita con un generatore WebAudio interno (al posto del
generatore della macchina: TRACK VOLUME, FILTER, EG, MIXER e MASTER EFFECT ISOLATION agiscono su questo) e/o la manda a
una porta Web MIDI (OUT A, da UTILITY; Chrome/Edge). Le sezioni non ricostruite
(Sampling, Voice Edit, Effect, Job) lo segnalano sul display. Sotto il pannello c'e' un monitor opzionale col piano
roll dell'uscita, che sulla macchina non esiste.

## Moduli

| File | Contenuto | SPEC |
|---|---|---|
| `rs7k/events.py` | formato eventi: wait, note C0/D0/E0, CC, PC, RPN, SysEx...; lettore | 3 |
| `rs7k/song.py` | parametri di traccia, grid groove, tempi di misura, tabelle ricostruite | 1, 2, 5b |
| `rs7k/engine.py` | motore a un passo per tick: contatori, tempo assoluto, gate, liste note, loop, F8; mute, solo, scene, F9; MIDI delay; passo dell'arpeggio | 4, 4.7, 4.12, 4.13, 5 |
| `rs7k/pattern.py` | modo Pattern: stile, section, frasi, caricamento da `.R2A`, motore | 4.10, 2, 5c |
| `rs7k/arp.py` | arpeggio: liste delle note, tipi, HOLD, ottave (il passo di tempo e' in `engine.py`) | 4.7 |
| `rs7k/record.py` | registrazione Pattern: stile vuoto, REPLACE/OVERDUB, REC QUANTIZE con swing, STEP, GRIDSTEP, salvataggio JSON | 4.6, 4.8, 4.9 |
| `rs7k/chain.py` | modo Chain: catene da `.R2A`, attese in misure, cambi al confine di misura, OFF/END, tracce BPM e scene | 4.11, 5c |
| `rs7k/smf.py` | lettura/scrittura SMF formato 0/1 | - |
| `rs7k/convert.py` | SMF -> Song, uscita del motore -> SMF | - |
| `rs7k/gui.py` | interfaccia grafica (server HTTP + `gui_static/index.html`) | - |

## Cosa c'e'

- Contatore per traccia con tempo assoluto; rapporto di tempo (BEAT STRETCH) con resto; swing; clock shift; grid groove (nota, clock, gate, velocity per sedicesima).
- Note-on con offset di velocity e nota, trasposizione globale, avvolgimento d'ottava; gate con percentuale, swing, rapporto, limite 25 bit.
- Lista note da 124 voci (le note in piu' vengono scartate e contate); note aggiuntive UNISON / OCTAVER / HARMONIZE.
- Fine traccia con Track Play Loop; traccia tempo; MIDI clock ogni 20 tick (`--clock`).
- Modo Pattern (SPEC 4.10): ogni traccia ripete la propria frase alla sua lunghezza (poliritmi), nessun riavvio a fine
  section; cambio di section al confine del PATTERN QUANTIZE con spegnimento delle note; cambio di frase nel Patch
  durante il play (parte a fine frase, risincronizza tutto a fine section); clock shift e groove dello slot 0
  all'avvio della traccia. Caricamento degli stili dai file `.R2A`: le frasi utente suonano, quelle preset no
  (la ROM degli stili non c'e', vengono contate come mancanti).

- Modo Chain (SPEC 4.11, solo da riga di comando): catene lette dai file `.R2A`, stile e section cambiano a fine
  misura dopo l'attesa (in misure), ogni comando riavvia tutte le tracce, OFF silenzia, END ferma, traccia BPM della
  catena. Provato sulle due catene demo (91 e 73 misure).

- Mute, solo e scene (SPEC 4.12) nel motore: bit a 1 = traccia muta, nessuna uscita MIDI e note-off immediati al
  mute, nessuna nota riaccesa allo smute; un solo alla volta; memorie di mute (5 + maschere fisse 0x81-0x84);
  scene lette dai file `.R2A` (tempo, trasposizione, parametri delle 16 tracce, mute); eventi `F9` della traccia
  scene in Song e Chain (nella GUI mute e solo restano quelli del browser).

- Arpeggio (SPEC 4.7, `rs7k/arp.py`): UP, DOWN, ALTER1/2, RANDOM, SORT, HOLD, OCT RANGE 1-4, al massimo 16 note;
  nel motore (`Engine.arp_on`, `key_down`, `key_up`) una nota ogni 120 tick dal primo tasto, gate 80, con swing,
  grid groove, Play FX e mute della traccia; velocity fissa o RND1-4. Parametri letti dagli stili (`Style.arp`).
  Nella GUI: [ARPEGGIO ON] e tastiera; [SETUP] apre la pagina Arpeggio (TYPE, SORT, HOLD, OCT RANGE), la prima di SETUP. Dal vivo nel browser si applicano swing, NOTE OFFSET, VELOCITY e GATE TIME della traccia selezionata.

- MIDI delay (SPEC 4.13): DELAY TIME/LEVEL/REPEAT e feedback VELOCITY, NOTE (anche RND), GATE, CLOCK, al massimo 16
  delay attivi, beat stretch sul tempo, parametri letti dagli stili e dalle scene. Nella GUI [MIDI DELAY] (due
  pagine: Delay e Feedback) sulla traccia selezionata; il delay e' calcolato dal motore, quindi si sente in
  riproduzione ed entra nell'export SMF.

## Cosa manca

- Mute/solo del pannello applicati dal browser e non dal motore (quelli della catena invece si'), voci delle frasi e campioni `.R3A`, registrazione in Song e Chain, note dell'arpeggio in registrazione, salvataggio in `.R2P`, count-in, sync slave, SPP.
- Porte di uscita: ogni traccia ha un solo canale MIDI.
- Tempi di misura oltre 1920 tick: lo slot del grid groove usa la stessa formula modulo 16 [?].

`tests/test_demos.py` usa la raccolta `../Online_Yamaha RS7000/` se presente: le 12 catene dei CD demo (fino a END,
numero di misure ed eventi F9, cambi sui confini di misura, nessuna nota da tracce mute) e i 3 stili `.R2P` di terzi.

I test `TestTabelleFirmware` confrontano le formule con le tabelle del firmware se `../Firmware/0532OS_.PGM` esiste,
altrimenti vengono saltati. Nessun dato del firmware e' copiato nel codice.
