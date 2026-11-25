# Cap. 2.3 Phrase Recording (manuale p.77-84)

Fonti: manuale p.77-84 (e p.257 per REC COUNT); firmware SPEC 4.6, 4.8, 4.9; prototipo `proto/rs7k/record.py`,
`proto/rs7k/pattern.py`, `proto/rs7k/gui_static/index.html` (pagine `recstb`, `recpatch`, `grid`).
Esito: **OK** = gia' come il manuale; **CORRETTO** = cambiato in questa verifica; **MANCA** = non fatto;
**[?]** = punto del firmware non chiarito.

## Struttura della parte (p.77)

Pagine: Record Standby (PATTERN Play) p.78, Record Standby (PATTERN Patch) p.79, Real-time Record (Replace,
Overdub) p.80, Step Record p.80-83, Grid Step Record p.83-84. Con MEMORY PROTECT = ON non si registra (p.257):
nel prototipo MEMORY PROTECT e' ND, quindi la registrazione e' sempre permessa.

## Record Standby (p.78-79)

| Punto del manuale | Firmware | Prototipo | Esito |
|---|---|---|---|
| [TRACK SELECT] + tasto bianco sceglie la traccia, [REC] apre il Rec Standby | `8c527b0e` traccia Pattern | uguale | OK |
| [REC] dalla pagina Play -> Rec Standby (Play); dalla pagina Patch -> Rec Standby (Patch) | | prima: sempre la pagina Play | CORRETTO |
| [PATTERN] passa da un Rec Standby all'altro (procedura p.80 passi 5-7) | | prima: assente | CORRETTO |
| Knob 1 REC LOOP ON/OFF; OFF = si ferma dopo un giro | | uguale | OK |
| Knob 2 REC TYPE: REPLACE, OVERDUB, STEP, GRIDSTEP | `8c527b10` 0, 1, 3, 4 (2 = PUNCH solo Song); 3 = step e 4 = grid confermati da `seq_SwRecPlaying` | prima: mancava STEP | CORRETTO |
| GRIDSTEP: la pagina Grid Step si apre con [PLAY] (p.83 passo 9) | schermata propria `FUN_8c0e8dea` | prima: si apriva girando la manopola o con [REC] | CORRETTO |
| Knob 3 REC QUANTIZE OFF/60..480, [F3] -> SWING 50-75% / 66-83% | SPEC 4.8 [M=F] | uguale | OK |
| Il quantize si imposta solo con REPLACE/OVERDUB; con STEP Knob 3 = EVENT TYPE | | prima: quantize con ogni tipo | CORRETTO (STEP: EVENT TYPE; GRIDSTEP: `---`) |
| Knob 4 BPM, [F4] decimali | | prima: Knob 4 = LENGTH | CORRETTO |
| LENGTH (5) solo visualizzata, non impostabile in Rec Standby | | prima: impostabile da Knob 4 | CORRETTO (si imposta nella pagina PATTERN Play, [F3]) |
| Patch: Knob 1 BANK MSB, [F1] -> LSB; Knob 2 PGM 001-128; elenco banchi p.79 (`*** ***` = Phrase) | header della frase +0x0e/+0x0f/+0x10 (SPEC 2) | prima: assente | CORRETTO: la voce va nell'header della frase registrata; `*** ***` = la tiene |
| Patch: Knob 3 TRNS ON/OFF (la trasposizione agisce sulla frase) | header +0x14 bit 7 -> `8c526028[t]` all'avvio della traccia [?]; nei file demo il bit non segue il tipo di voce | prima: assente | CORRETTO nel prototipo come campo della frase (`Phrase.trns`) letto all'avvio della traccia; posizione nell'header da confermare [?] |

## Real-time Record (p.80)

| Punto del manuale | Firmware | Prototipo | Esito |
|---|---|---|---|
| [PLAY] avvia dopo il count-in (UTILITY REC COUNT OFF/1-8, p.257) | pre-count, `rec_pre_stop` (SPEC 4.8) | nessun count-in | MANCA: dipende dalla pagina UTILITY System 2 (CLICK MODE, CLICK BEAT, REC COUNT), da fare con la parte Utility |
| REPLACE: il vecchio contenuto viene sostituito; la traccia non suona mentre si registra | `8c52643e` = traccia (SPEC 4.6) | uguale | OK |
| REPLACE registra nella frase utente scelta nel Patch (passo 4) | frase nuova 0xFEFE, poi sostituzione (`FUN_8c0e3a96`); numero di destinazione non letto [?] | frase utente nuova al primo numero libero (la vecchia resta) | DIFFERENZA annotata, da chiarire nel firmware |
| OVERDUB: si aggiunge, il quantize vale anche per i dati esistenti, non al primo giro | `8c015eb4` fusione | uguale (note sentite dal giro dopo) | OK |
| Quantize anche sui controller | | si registrano solo note | MANCA (manopole assegnabili e MIDI IN non registrati) |
| Le tracce si possono cambiare durante la registrazione (passo 11) | `8c527b0c`/`b0e` | prima: traccia fissa | CORRETTO: [TRACK SELECT] + tasto salva le note della traccia e passa all'altra |
| [SHIFT] + tasto cancella quella nota finche' e' tenuto | | prima: assente | CORRETTO: le note di quell'altezza tra pressione e rilascio vengono tolte (anche dalla frase in OVERDUB) |
| [SHIFT] + manopola cancella i dati della manopola | | | MANCA (le manopole non si registrano) |
| [SHIFT] + [JOB] = Undo/Redo | job 00 | | MANCA (job ND) |
| [STOP] finisce e torna a PATTERN Play (o Patch) | `seq_RecRealRecStop` | torna alla pagina da cui si era partiti | CORRETTO (prima sempre Play) |

## Step Record (p.80-83)

Firmware: tipo 3 (`seq_SwRecPlaying` @ 8c0e8cd8 avvia step = 3 e grid = 4: conferma l'ordine delle stringhe di
SPEC 4.9). L'inserimento passo per passo sta nel livello di interfaccia (`sed_*`), non letto oltre
`sed_StepRecCtrlPad` @ 8c0d6a20 (VALUE = KEYBOARD: tabelle tasto -> pitch bend a 0x80388a82 e tasto -> CC a
0x80388a68, sentinella KEYBOARD 0x2000 per il PB). Prototipo: `record.step_*`, `kb_bend`, `kb_cc`, pagina `step`.

| Punto del manuale | Prototipo | Esito |
|---|---|---|
| Rec Standby, STEP: Knob 3 EVENT TYPE = NOTE, PITCH BEND, CC[000]-CC[119] | uguale | CORRETTO |
| [PLAY] apre la pagina Step Rec | uguale | CORRETTO |
| Grafico dei beat: una misura, un rombo per 32esimo, puntatore triangolare sopra | uguale (rombo pieno dove c'e' un evento del tipo scelto) | CORRETTO |
| Knob 1 POINTER 001:01:000 .. lunghezza | si sposta di un passo STEP per scatto [scelta: il manuale non dice di quanto] | CORRETTO [?] |
| Knob 2 STEP: 0001-0059, 32esimo, terzina di 16esimo, 16esimo, terzina di 8avo, 8avo, terzina di 1/4, 1/4, 1/2, intero | uguale; tastierino 1-9999 assente (nessun tastierino nel prototipo) | CORRETTO |
| Knob 3 VELOCITY 1-127, RND1-4 | uguale (RND estratto all'inserimento) | CORRETTO |
| Knob 4 GATE TIME 1-200% dello step | uguale | CORRETTO |
| Note inserite al rilascio dei tasti; accordo = tasti premuti insieme | uguale | CORRETTO |
| [F1] REST: avanza di uno step senza dati | uguale | CORRETTO |
| [F2] TIE: allunga le note precedenti di uno step (anche piu' volte, note puntate) | uguale | CORRETTO |
| [F3] DELETE: toglie le note alla posizione; [F3] tenuto + Knob 1 le toglie lungo il percorso | solo la prima parte (i tasti F non si tengono premuti nel pannello) | PARZIALE |
| [F4] BACK DELETE: indietro di uno step e cancella | uguale | CORRETTO |
| PB/CC: Knob 3 VALUE (-8192..+8191 / 000-127, oppure KEYBOARD), un tasto inserisce e avanza | uguale; KEYBOARD con le tabelle del firmware (test `test_tastiera_pb_cc`) | CORRETTO |
| KEYBOARD PB con [OCT UP] / [OCT DOWN] tenuto: 0..+8191 / -8192..0 | [OCT UP]/[OCT DOWN] del prototipo (ottava della tastiera > 0 o < 0) fanno da "tenuto" | CORRETTO |
| [SHIFT] + manopola = passi da 10 | uguale (vale per tutte le manopole) | OK |
| [PLAY] fa sentire la frase, [STOP] ferma; [STOP] da fermo esce e torna a Play/Patch | uguale | CORRETTO |

## Grid Step Record (p.83-84)

| Punto del manuale | Prototipo | Esito |
|---|---|---|
| 16 tasti bianchi = sedicesime della misura; di nuovo = cancella | uguale | OK |
| Knob 1 NOTE C-2..G8, oppure [SHIFT] + tasto | uguale | OK |
| Knob 2 GATE TIME 1-999% della sedicesima | uguale | OK |
| Knob 3 VELOCITY come nello step: 1-127, RND1-4 (128-131) | prima: solo 1-127 | CORRETTO: RND1-4 = 112-127, 96-127, 64-127, 1-127 al momento dell'inserimento (SPEC 4.7) |
| Knob 4 BPM, [F4] decimali | prima: Knob 4 = misura | CORRETTO |
| Misura successiva/precedente con ▶▶ / ◀◀ | uguale | OK |
| Tempi oltre 4 beat: [OCT UP] = beat 5-8, [OCT DOWN] = beat 1-4 | prima: "OLTRE LA MISURA" | CORRETTO |
| [PLAY] fa sentire la frase (LED PLAY lampeggia), [STOP] ferma; [STOP] da fermo esce | uguale | OK |
| Tasti accesi dove c'e' una nota | sul display, non sui LED dei tasti | OK nel display |

## Da fare dopo questa parte

1. Count-in e click: pagina UTILITY System 2 (parte Utility).
2. Firmware: numero di frase di destinazione in REPLACE; byte TRNS dell'header; passo del POINTER (`sed_*`).
3. Registrazione di manopole assegnabili, pitch bend e MIDI IN in tempo reale; Undo/Redo; [F3] tenuto + Knob 1.
