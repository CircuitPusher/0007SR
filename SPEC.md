# RS7000 – specifica del motore sequencer

Ricavata dall'analisi del firmware OS v1.22 (CPU SH-3, big-endian) per studio personale e per una riscrittura compatibile (Strategia B). Nessun codice Yamaha e' riportato, solo il comportamento osservato. Le parti non verificate sono marcate **[?]**.

## 1. Base dei tempi

- Risoluzione **480 PPQN**. Tempo in unita' di 0,1 BPM: minimo 10, massimo 3000, predefinito 1200. Periodo di un tick = `60 / (BPM * 480)` s.
- **20 tick = 1 MIDI clock** (24 ppq). 999 misure al massimo.
- Tempo di misura: codice `((num-1)<<3) | den`, den 1=1/16, 2=1/8, 4=1/4. Tick per misura = tick_per_beat[den] * num, con 120/240/480 tick per beat. Tabella di 39 codici (a 0x8038bf8c): 1/16..16/16, 1/8..16/8, 1/4..7/4. Default 0x1c (4/4). Tabella lunghezze misura in tick a 0x8038c034 (ushort, indice = codice).
- Modi (`8c52652a`): 0 Pattern, 1 Chain, 2 Song, 3 fermo/transizione. Song usa le tracce 0-15, Pattern e Chain le tracce 0x10-0x1F. Tracce speciali: 0x20 pattern track, 0x22 tempo, 0x24 scene.

## 2. Modello dati

- **Traccia**: flusso di eventi in blocchi concatenati da 128 byte (tabella di catena a 16 bit; a ogni `addr & 0x7F == 0` si salta al blocco successivo).
- **Parametri di traccia** (record da 0x5c byte; Song a `8c526632 + t*0x5c`, Pattern/Chain a `8c527302 + t*0x5c`). Letti da `seq_GetTrackParam(id, t)`; tra parentesi l'id:
  - Play FX (nomi del manuale, uso verificato nel codice): `[1]` NOTE OFFSET, con segno, sommato alla nota con il note offset del grid groove (4); `[2]` GATE TIME in percentuale (5); `[3]` VELOCITY offset, con segno, sommato con quello del groove e limitato a 1..127 (6); `[4]` BEAT STRETCH, rapporto di tempo, 5 = x1 (7; se cambiato a trasporto fermo e senza registrazione chiama `8c0db846`); `[5]` CLOCK SHIFT in passi da 5 tick (8; il setter sposta subito la posizione della traccia di nuovo - vecchio); `[6]` SWING (9); `[7]` (10) **[?]**: nessun lettore oltre a `seq_GetTrackParam`; `[8]` UNISON = numero di copie extra della nota (11); `[9]` OCTAVER, nota + `[9]`*12 (12); `[0xa]`, `[0xb]` HARMONIZE 1 e 2, nota + valore (13, 14). Le note aggiunte passano da `FUN_8c0dcd70` (chiamato da `FUN_8c0dcc7c` dopo il note-on).
  - MIDI delay: `[0xc]` short DELAY TIME in tick (15, scalato dal beat stretch con `FUN_8c0ddc5a`); `[0xe]` DELAY LEVEL, percentuale della velocity tramite la tabella `0x8038b878`; 0 = nessun delay (16, controllato nel note-on); `[0xf]` REPEAT TIMES, contatore decrementato a ogni ripetizione, 0 = nessun delay (17); `[0x10]` FB VELOCITY sommata a ogni ripetizione (se <= 0 il delay finisce); `[0x11]` FB NOTE (se esce da 1..127 il delay finisce); `[0x12]` FB GATE (`FUN_8c0ddcc8`); `[0x13]` FB CLOCK (18..21).
  - Id 0-2 sono porta/canale di uscita (`seq_GetOutChannel`), 3 = `FUN_8c0d641a`, 0x16 = ultima velocity suonata (`8c527b5e[t]` Song, `8c527b6e[t]` Pattern).
  - `[0x1a]` **Track Play Loop** (id 0x17), solo Song: lo scrive `seq_SetTrPlayLoop`, che funziona solo in modo Song. Vedi 4.5.
  - `[0x1c + 4*slot]` **Grid Groove**, 16 slot (sedicesime della misura) da 4 byte: +0 nota, +1 ritardo in tick, +2 gate, +3 velocity (`seq_Put/GetGridGrvParam`: id 0 -> +0, 2 -> +1, 1 -> +2, 3 -> +3).
- **Section** (0x42 byte, verificato sui file demo, vedi 5c): byte 0 = tempo di misura (codice di 1), byte 1 = **lunghezza in misure - 1** (1..256), poi per le 16 tracce il numero di frase diviso in due byte: `+0x02+t` alto, `+0x12+t` basso. Byte alto 0xFE = traccia vuota, 0xF8 = frase utente (numero = byte basso, 0..255), altrimenti frase preset (categoria = alto >> 3: 0 BD, 1 SD, 2 HH, ...). Il firmware converte la coppia in un numero di frase con `FUN_8c0d3f88`: 0xFE -> 0xFFFF (nessuna), alto & 0xF8 = 0xF8 -> `basso | 0x8000` (utente), altrimenti `base[alto] + basso` con la tabella di short puntata da `8c5265cc` (ROM degli stili). `+0x22+t`: parametro di Patch 2 (`seq_Put/GetPatchParam`, char con segno; scriverlo alza il flag `8c5068a3`) [? uso]. `+0x32+t`: sempre 0 [?]. Entrambi 0 nei 56 stili demo.
- **Frase** (header 0x1a in testa alla catena della frase, verificato sui file): +0x00 nome (8 caratteri + 4 spazi), **+0x0c lunghezza in misure - 1**, **+0x0d codice del tempo di misura** (la vecchia lettura "numeratore-1 / denominatore" era sbagliata), +0x0e/+0x0f bank MSB/LSB e +0x10 program della voce ricordata dalla frase (0x7F/0x7E kit, 0x3F kit di campioni, 0x40 voce), +0x11 = 0x7F, +0x13 = 3 o 7, +0x14 = 3 o 0x94, +0x15..+0x17 [?], +0x18 short = tempo della frase in 0,1 BPM (0 = nessuno). Seguono gli eventi (formato 3), che finiscono con un wait fino alla lunghezza piena e poi F2.
- **Frase e section** (firmware, vedi 4.10): ogni traccia parte dall'inizio della sua frase all'avvio della section; a fine frase (`F2`) la frase **riparte subito da capo**, quindi ogni traccia gira alla lunghezza della propria frase. Alla fine della section le tracce **non** vengono riavviate: si riavviano solo al cambio di section/stile, all'avvio, o alla fine della section se nel frattempo si e' cambiata una frase nel Patch. Quindi una frase piu' corta si ripete (i demo usano frasi da 1-2 misure in section da 8) e frasi di lunghezze diverse girano in modo poliritmico; una frase **piu' lunga della section non viene troncata** e prosegue nel giro successivo (la FAQ dice il contrario, ma il codice non ha un riavvio a fine section) [S: percorso del codice letto, comportamento non provato su macchina].
- **Song** (0x2e): 16 handle di traccia + traccia tempo (+0x24), traccia 0x23 (+0x26), scene (+0x28), blocco di lavoro (+0x2a, vedi 5b). **Chain** (0x24): tempo + 4 handle.
- **Note attive**: voci da 12 byte (byte 0 = traccia, 0xFE = libera; +1/+2 = porte, +3 = nota, +8 = int tick residui). Tre liste, ognuna con il suo contatore; la capacita' e' passata al note-on (`+0xc` della struttura argomento):
  - `8c524de4`, contatore `8c525540`, **124 voci**: riproduzione delle tracce.
  - `8c5253b4`, contatore `8c525542`, **16 voci**: arpeggio (`FUN_8c0de470`).
  - `8c525474`, contatore `8c525544`, **16 voci**: riproduzione aggiuntiva della traccia 0x2e (`FUN_8c0de830`, spenta da `seq_PlayAllNoteOffAdtn`). Probabilmente e' l'ascolto di una frase [?].
- **Stato per traccia** (12 byte a `8c5256f4 + t*12`): `[0]` ushort posizione nella misura, `[4]` int base misura (tick assoluti), `[8]` byte, `[10]` resto della conversione del rapporto di tempo.

## 3. Formato degli eventi di traccia

Ogni evento e' preceduto da un evento di tempo (wait).

| Byte | Significato | Dati |
|---|---|---|
| 0x80-0x9F | wait corto, `b & 0x1F` tick | 0 |
| 0xA0-0xBF | wait lungo, `(b & 0x1F)*128 + byte1` | 1 |
| 0xC0-0xCF | nota, gate a 4 bit nel nibble basso; poi nota, velocity | 2 |
| 0xD0-0xDF | nota, gate a 11 bit | 3 |
| 0xE0-0xEF | nota, gate a 25 bit | 5 |
| 0xF3 | RPN/NRPN: byte1 = flag (bit0: 0 RPN CC100/101, 1 NRPN CC98/99; bit6: invia CC38 = byte4; bit5: invia CC6 = byte5), byte2 = LSB, byte3 = MSB | 5 |
| 0xF5 | tempo `b1 + b2*128` | 2 |
| 0xF9 | scena: tipo (0 carica scena, 1 carica mute, 2 bitmap mute); valore `(b2&3)<<14 \| b3<<7 \| b4` | 4 |
| 0xFA | aftertouch polifonico | 2 |
| 0xFB | control change | 2 |
| 0xFC | program change: byte1 != 0 -> prima CC0 = byte2 e CC32 = byte3; poi programma = byte4 | 4 |
| 0xFD | aftertouch di canale | 1 |
| 0xFE | pitch bend (LSB, MSB) | 2 |
| 0xF6 | **SysEx**: byte successivi < 0x80 fino a un byte >= 0x80, inviato come `F0 ... F7` in blocchi | variabile |
| 0xF2 | fine traccia | 0 |
| 0xF0, 0xF4 | ignorati | 1 |
| 0xF8 | marcatore ignorato | 0 |

I byte < 0x80 isolati vengono saltati dal lettore.

## 4. Motore

### 4.1 Task principale (`seq_TaskRealPlay` @ 8c0e0268)

Loop infinito: attende il tick, poi legge tre contatori aggiornati dall'ISR: A (`8c526530`) sempre, B (`8c524db4`) solo in play (posizione assoluta in tick), C (`8c524dca`) clock a 24 ppq (metronomo). Con i delta:

1. Scade i gate delle note (4.4) e il MIDI delay (4.13).
2. Se il delta di B e' non nullo, esegue il motore del modo corrente (Song `FUN_8c0e07c8`/`0d34`, Pattern `09d8`/`0be6`, Chain `0dba`): avanza la posizione nella misura; a fine misura sottrae la lunghezza, incrementa la misura e rilegge il tempo di misura. Pattern: vedi 4.10. Aggiorna le tracce tempo e scena, poi scansiona le 16 tracce.
3. `seq_PlayMetro(delta C)`, timer e housekeeping.

### 4.2 Scansione e lettore per traccia

`contatore[t]` = tick mancanti al prossimo evento (negativo = in ritardo). A ogni tick `contatore[t] -= delta`; se < 0 si chiama il lettore (Song `8c0db910`, contatori `8c524d10`, EOR `8c5256ea`; Pattern `8c0dbd38`, contatori `8c524d30`, EOR `8c5256ee`):

```
loop:
  ev = leggi_evento(t)            // FUN_8c08c3d8; FUN_8c0dc6a2 per la traccia in registrazione
  se ev < 0xC0:   // wait
      c = calcola_ritardo(t, delta(ev));   // 4.3  (FUN_8c0deb5c)
      contatore[t] = c - 1
      se contatore[t] >= 0: esci
  altrimenti se ev < 0xF0: se non silenziata -> note_on(t, ev)
  altrimenti se ev == 0xF2: fine_traccia(t); esci
  altrimenti se ev == 0xF6: sysex(t)
  altrimenti: se non silenziata -> play_event(t, ev)
```

Il tempo di un evento e' calcolato in modo **assoluto** (4.3), quindi un task in ritardo recupera i tick persi.
Conseguenza con Track Play Loop: F2 chiude il passo e il lettore riparte dall'inizio al tick dopo, quindi il primo evento di ogni giro esce 1 tick in ritardo. Il ritardo non si accumula e il suo note-off resta al tempo giusto (verificato nel prototipo).

### 4.3 Tempo di un evento (`FUN_8c0debf0`, `FUN_8c0dde40`)

```
d   = delta * tbl[rapporto] / 12   // tbl = 3,4,6,8,9,12,16,18,24,36,48 (tipi 0..10, 0x80389298); tipo 5 = x1;
                                   // resto della divisione per 12 tenuto in stato[10]
pos = pos_nella_misura + d
while pos >= lunghezza_misura: base_misura += lunghezza; pos -= lunghezza   // Song: misura successiva
slot = tabella[pos >> 2]           // 480 voci a 0x8038c3d4 (una misura 4/4): sedicesima piu' vicina 0..15,
                                   // con le ultime 15 voci che tornano a 0 (sedicesima 0 della misura dopo)
pos' = pos + traccia.ritardo[slot] // grid groove +1
se slot dispari: pos' += traccia.swing
ritardo_finale = (base_misura + pos') - adesso + traccia.shift * 5
```

`adesso` = contatore assoluto `8c527b84`. Il tipo di rapporto agisce anche sul gate.

### 4.4 Note-on e note-off

- **Note-on** (`FUN_8c0dc870`): richiede una voce libera. Velocity = velocity + offset di traccia + offset di nota, limitata a 1..127 (`FUN_8c0dcaaa`). Nota con trasposizione e avvolgimento d'ottava (`FUN_8c0dcad6`). Si invia `90|ch nota vel` alle porte della traccia (`FUN_8c0dd6ec`) e si registra la voce con fine = residuo + gate.
- **Gate** (`FUN_8c0dddcc`): `g = gate + gate_slot`, minimo 1, poi `g * pct[traccia.gate] >> 8`, dove `pct[i] = ceil((i*256 - 10) / 100)` per i = 0..200 (verificato contro tutta la tabella a 0x8038b878). Poi swing: slot pari `+swing`, dispari `-swing` (nessun minimo dopo). Se il rapporto != 5 e g > 0: `g = g*tbl[r]/12`. Limite 0x1FFFFFF.
- **Nota evento**: C0 gate = nibble, poi nota, velocity; D0 gate = nibble*128 + b1, poi nota, velocity; E0 gate = nibble<<21 | b1<<14 | b2<<7 | b3, poi nota, velocity (`set_org_note_value`).
- **Trasposizione globale**: `+0x38` del blocco Song (0x40 = nessuna, copiato in `8c528ca1`), sommata solo alle tracce abilitate (`FUN_8c0d503a` [?]); poi avvolgimento d'ottava in 0..127.
- **Note-off** (`FUN_8c0e0fc8`, `1066`, `1120`): a ogni tick si sottrae il delta dal tick di fine di ogni voce attiva; sotto zero `FUN_8c0e13d0` invia `90 nota 00`, scrive l'evento anche sulla traccia in registrazione se si registra, e decrementa il contatore note della traccia.
- **MIDI delay** (`FUN_8c0e11d4`, `FUN_8c0ddd10`): record da 0x18 byte con contatore proprio. A ogni scadenza rigenera la nota (velocity scalata con la tabella percentuale, tempo e nota modificabili) e termina quando `seq_MidiDlyRepeat` restituisce 1.

### 4.5 Fine traccia, tempo, scena

Fine traccia (`FUN_8c0dc6bc`):
- Tracce 0x10-0x1F: il lettore Pattern (`8c0dbd38`) non usa questa funzione: su `F2` chiama `8c0ddecc`, che riavvolge la frase (4.10).
- Tracce Song 0-15 con **Track Play Loop** attivo (`param[0x1a]`): riavvolgono la traccia (`slb_FcbTop`) e continuano. Se la traccia e' quella in registrazione, riavvolgono invece il buffer di registrazione 0x43 (`slb_SetSppEditPlay(0x43,0)`) e sommano il risultato al contatore.
- Tracce Song senza loop: salvano in `8c52644c[t]` la posizione assoluta di fine (base_misura + pos; durante la registrazione in Song si usa `FUN_8c0e85ee`), poi alzano EOR.
- Tracce 0x20-0x24: alzano EOR.

Tracce tempo (0x22) e scena (0x24): stesso schema; 0xF5 chiama `seq_SetTempo`, 0xF9 `seq_LoadScene`/`seq_LoadMute`/`seq_mute_bit_map`. Gli eventi tempo sono ignorati se si registra la traccia tempo (flag `8c52643e` = 0x22) o se si e' slave MIDI clock (`8c528c88` = 1). Gli eventi scena sono ignorati se `8c52643e` = 0x24.

### 4.6 Silenziamento in registrazione (`8c52643e`)

Byte "traccia esclusa dalla riproduzione": 0xFF = nessuna, 0..0x24 = numero di traccia, 0xFE = tutte le tracce Song. Il lettore Song salta note ed eventi se il byte vale la traccia o 0xFE; il lettore Pattern solo se vale la traccia.
- All'avvio della registrazione in tempo reale (`FUN_8c0e1fa6`): se il tipo di registrazione `8c527b10` = 0 (**replace**) vale la traccia in registrazione `8c527b0c`, oppure 0xFE se il parametro di registrazione 0x1c (`8c524774`) e' attivo (probabilmente registrazione multitraccia [?]). Con gli altri tipi vale 0xFF (overdub: si sente la traccia).
- Torna a 0xFF all'avvio di play e allo stop della registrazione (`seq_RecRealRecStop`).
- In breve: la traccia registrata in replace non viene suonata, cosi' il vecchio contenuto non si sente mentre si sovrascrive.

### 4.7 Arpeggio

- Parametri (id 0x2d..0x30, `seq_GetArpParam`): Song `8c526c22..25`, Pattern `8c5278f2..f5`. Byte 0 = tipo (0 OFF, poi vedi sotto). Byte 1 = SORT: 0 -> note nell'ordine in cui sono state suonate (`8c526568`, velocity in `8c526578`); != 0 -> note ordinate per altezza (`8c526548`, velocity in `8c526558`). Byte 2 = **HOLD**. Byte 3 = OCT RANGE N (1-4). Id 0x31 = `8c527b92`, globale: arpeggio acceso (tasto [ARPEGGIO ON]).
- HOLD (`8c0d3398`): al rilascio di un tasto, se `8c527b92` != 0 e HOLD != 0, la nota viene segnata in una bitmap da 128 bit a `8c526588` (4 word, bit `nota & 31` della word `nota >> 5`, maschere a `0x8038b6b4`) invece di essere tolta; altrimenti si chiama la rimozione (`8c015cf0`). `8c526588` e `8c526598` sono due bitmap da 128 bit azzerate insieme (`8c0d3574`).
- Note tenute: due buffer da 16 byte (0xFF = vuoto), al massimo 16 note. L'inserimento ordinato (`8c0d3662`) cerca il primo posto vuoto o con nota piu' alta, sposta in su il resto e inserisce; le note uguali vanno dopo. La rimozione (`8c0d3782` ordinato, `8c0d3838` ordine di suonata) compatta il buffer. Ci sono altri buffer da 16 a `8c526588/98/a8` [?].
- Stato: `8c5265bc` numero di note tenute n, `8c5265ba` indice nota, `8c5265bb` ottava corrente, `8c5265bd` direzione (up/down), `8c526539` = reset. Con un accordo nuovo: indice 0, direzione su, ottava 0 (ottava N-1 se il tipo e' 2).
- A ogni passo (`seq_ArpGetNote`): se non c'e' reset si avanza secondo il tipo, con `max = N-1`:
  - **1 Up** (`FUN_8c0d3af8`): indice +1; dopo l'ultima nota indice 0 e ottava +1, che dopo `max` torna a 0.
  - **2 Down** (`FUN_8c0d3b2e`): indice -1; da 0 si passa a n-1 e ottava -1, che da 0 torna a `max`.
  - **3 / 4 Up-Down** (`FUN_8c0d3b94`): sale come Up fino all'ultima nota dell'ottava `max`, poi scende come Down fino alla prima nota dell'ottava 0, e cosi' via. Con il tipo **3** (e n > 1) la nota di inversione non si ripete (l'indice fa subito un passo nell'altra direzione); con il tipo **4** si ripete.
  - **5 Random** (`FUN_8c0d3c48`): indice e ottava casuali. Si usa la divisione `FUN_8c0eafe4` con il valore del registro hardware 0xFFFFFEA4 (probabilmente un contatore di timer) come sorgente casuale.
  - Poi i limiti: indice >= n -> 0; ottava > max -> 0.
- Nota = `buffer[indice] + ottava*12`, al massimo 127. La prima nota dopo un reset e' `buffer[0]` all'ottava iniziale, senza passo.
- Passo (`FUN_8c0de470`): finche' ci sono note tenute ne genera una ogni **120 tick (1/16)** con **gate 80 tick**, sulla traccia in registrazione (o sulla traccia 0/0x10 se e' una traccia speciale). Usa lista 2 e lo stesso calcolo del tempo di 4.3, quindi swing e grid groove della traccia. In Song chiama il note-on Song, altrimenti `FUN_8c0dd79c` (quindi anche Play FX e mute della traccia).
- **Orologio proprio** (letto 2026-11-24): l'arpeggio e' una traccia virtuale con stato `8c52653c` (posizione, base, slot), contatore `8c52652e` e "ora" `8c526534`. Il primo tasto con l'arpeggio fermo (`FUN_8c0d3902`) azzera stato, contatore e ora e alza il reset: **la prima nota esce subito e le altre ogni 120 tick da quel momento**, non sulla griglia del brano; swing e grid groove si calcolano sulla posizione dell'arpeggio. `FUN_8c0deb5c(traccia, 120, contatore, stato, ora)` calcola il passo successivo con `FUN_8c0debf0` (4.3).
- **Velocity** (`FUN_8c05ef26`): l'impostazione VELOCITY della tastiera (`8c507f11`, la stessa dello step record): 1-127, oppure 128-131 = RND1-4: 112-127, 96-127, 64-127, 1-127 (casuale dal contatore hardware); altri valori 88.
- **Reset di DOWN**: dopo un reset l'indice e' 0 e l'ottava e' OCT RANGE - 1, quindi la prima nota di DOWN e' la **piu' bassa all'ottava piu' alta**, poi la discesa riparte dalla piu' alta (es. C-E-G, 2 ottave: C5, G4, E4, C4, G5...). Comportamento del codice, da confermare su una macchina.
- **HOLD** (`FUN_8c0d3468`, `FUN_8c0d35d0`): alla pressione di un tasto le note lasciate (segnate in `8c526598` e `8c526588`) vengono tolte, quindi un accordo nuovo sostituisce quello tenuto; spegnere HOLD (`seq_ChngArpPat` 0x2f) toglie le note gia' lasciate. `FUN_8c0d3468` ha due ingressi (`8c0d3330`, `8c0d3364`): solo uno toglie le note lasciate prima di aggiungere [? quale sia la tastiera]. `FUN_8c0d3300` = ARPEGGIO OFF: svuota tutto.
- **Parametri nei file**: Pattern `+0xc68` del blocco di lavoro (Song `+0x64e`). Nei 71 stili dei file demo e di terzi: UP, SORT OFF, HOLD ON, OCT RANGE 1.
- Prototipo: `proto/rs7k/arp.py` (note) e `Engine._arp_tick` (tempo e uscita); nella GUI la stessa logica gira dal vivo nel browser.

### 4.8 Quantize di registrazione

- Parametri (`seq_SetRecQtzParam`): id 0x32 -> `8c528c8e` valore 0..7; id 0x33 -> `8c528c8f` swing in percentuale, limitato a [min, max] del valore; `8c528c84` = scostamento di swing gia' calcolato.

| valore | griglia | tick | swing min-max |
|---|---|---|---|
| 0 | spento | - | - |
| 1 | 1/32 | 60 | 50-75 |
| 2 | 1/16 terzina | 80 | 66-83 |
| 3 | 1/16 | 120 | 50-75 |
| 4 | 1/8 terzina | 160 | 66-83 |
| 5 | 1/8 | 240 | 50-75 |
| 6 | 1/4 terzina | 320 | 66-83 |
| 7 | 1/4 | 480 | 50-75 |

- Algoritmo (`FUN_8c0e00a4(pos, q)`): `rel = pos - inizio` (`8c5258b0`, minimo 0); `i = tab_round[q][rel >> shift[q]]` (shift 1,1,1,2,2,3,3,4 a 0x8038a6ac; le tabelle di indici a 0x803897ac per le griglie binarie e a 0x80389f2c per le terzine arrotondano alla linea piu' vicina); `pos_q = griglia[q][i]` (0x8038a7c8, 65 short per valore, multipli del passo). Se lo swing e' diverso dal minimo del valore, la linea viene spostata (letto in assembly):
  ```
  B = tab_B[q][i]   // inizio della coppia: binarie 0,0,2,2,4,4...   terzine 0,1,0,3,4,3,6...
  A = tab_A[q][i]   // fine della coppia:   binarie 0,2,2,4,4,6...   terzine 0,1,3,3,4,6,6...
  pos_q = griglia[q][B] + (griglia[q][A] - griglia[q][B]) * swing / 100   // divisione intera con segno
  ```
  (tabelle a 0x8038a736/0x8038a6b4 binarie, 0x8038a777/0x8038a6f5 terzine; puntatori a 0x8c1b6c0c e 0x8c1b6bec). Le linee pari non si muovono (A = B). Per le griglie binarie ogni linea dispari va a `swing%` del doppio passo, quindi a 50% resta dov'e'. Per le terzine si sposta solo la terza linea di ogni gruppo, verso il `swing%` del triplo passo; la seconda resta ferma.
- Risultato `inizio + pos_q - 1`, perche' la posizione registrata e' B+1.
- `FUN_8c0eae88` e' la divisione con segno di libgcc (r1 / r0). `8c528c84 = (swing - min) * 256 / (max - min)`, un fattore 0..256, viene scritto ma negli export non viene letto [?].
- Usato da `FUN_8c0e2a12` sulla posizione di registrazione; con `8c528c8e` = 0 si usa B+1 senza quantize.
- Stop durante il pre-count (`rec_pre_stop`): azzera lo stato di registrazione (`8c527b04`, `8c527b58`, `8c527b05`), ferma il motore, torna alla posizione di partenza (Song/Chain `FUN_8c0e5ab0(8c524c6c)`, Pattern `FUN_8c0e5c7a(8c524c70)`) e spegne i LED 0x95/0x94.

### 4.9 Registrazione: variabili

`8c52652c` stato di registrazione (0 = no), `8c527b0c` traccia in registrazione (Song; Pattern = `8c527b0e` + 0x10), `8c527b58` != 0 = registrazione in corso.

`8c527b10` tipo di registrazione (`seq_SetRecParam` id 0x1b -> `seq_ChangeRecMode`), nell'ordine della tabella di stringhe del firmware `REPLACE OVERDUB PUNCH STEP GRID` (a 0x803535d8, voci da 8 byte):
- **0 REPLACE**, **1 OVERDUB**: tempo reale (in `seq_RecModeOn`, ramo Pattern, solo con 0 e 1 si chiama `FUN_8c0ea17c`, con gli altri `FUN_8c0e5c7a`). Con 1 (`FUN_8c0e1d94`) si tiene la frase esistente; con gli altri tipi si parte da una frase nuova (0xFEFE). Con 0 e 2 i dati registrati sostituiscono quelli vecchi (`FUN_8c0e3a96`), con gli altri si fondono (`8c015eb4`).
- **2 PUNCH** (solo Song): `FUN_8c0e07c8` chiama `FUN_8c0e4e52` a ogni misura mentre si registra; `FUN_8c0e3c78` calcola il punto da misura `8c527b00` e beat `8c527b03`; `FUN_8c0e442c` copia solo gli eventi tra punch-in (`8c524c64`) e punch-out (`8c524c68`).
- **3 STEP**, **4 GRID** (grid step): hanno schermate proprie (`FUN_8c0e8cd8` = `seq_SwRecPlaying`, `FUN_8c0e8dea`); lo stop esterno li ignora. `seq_SwRecPlaying` ([PLAY] nella pagina di step) distingue 3 = step (`FUN(1)`) e 4 = grid (`FUN(2)`), come l'ordine delle stringhe. Step con VALUE = KEYBOARD (`sed_StepRecCtrlPad` @ 8c0d6a20): tasto 0..25 -> pitch bend dalla tabella di short a 0x80388a82 (-4096..+4096, 341 a semitono, tasto 12 = 0; sentinella KEYBOARD 0x2000) o CC dalla tabella di byte a 0x80388a68 (0..127 a passi di 5/6).
- Pattern usa gli stessi valori senza il 2 (il menu mostra REPLACE, OVERDUB, STEP, GRID); `seq_ChangeRecMode` con valori 1-4 copia il tempo di misura della frase nella section.
- Parametro 0x1c (`8c524774`): REC TRACK MULTI (tabella di stringhe `SINGL`/`MULTI` subito prima) [?, dedotto dal manuale e dall'effetto 0xFE]. Parametri con `seq_Set/GetRecParam` (id 0x15-0x1d, 0x0d, 0x0e, 0x40-0x42).

Prototipo della registrazione Pattern: `proto/rs7k/record.py` (REPLACE = frase utente nuova, OVERDUB = fusione con quantize anche dei dati esistenti, quantize di 4.8 con la formula al posto delle tabelle di indici).

### 4.10 Modo Pattern: frasi, section, cambio di section

Letto con `scripts/gdecomp.sh` (2026-11-24).

- **Motore** (`FUN_8c0e09d8`; `0be6` e' la variante usata durante la registrazione, `8c527b58` != 0), a ogni delta:
  1. posizione nella misura `8c527b8e` += delta; oltre la lunghezza della misura `8c524dda` la sottrae, misura
     `8c527b88` + 1, oltre `8c527b90` (lunghezza della section - 1) torna a 0; alza i flag di schermo
     `8c524dd0`/`8c527be4`. Solo conteggio: non tocca le tracce.
  2. contatore di quantize `8c524da8` += delta; oltre `8c526448` lo sottrae e somma il passo all'inizio `8c5258b0`;
     se c'e' un cambio in attesa (`FUN_8c0db542`, struttura `8c528bb0`: [0] stile, [1] section, [2] nuovo stile,
     [3] nuova section) lo applica (`FUN_8c0db20c` stile, `FUN_8c0db2a2` section), che riavvia tutte le tracce.
  3. contatore di section `8c524da0` -= delta; sotto zero: se `8c526431` = 0 aggiunge la lunghezza della section
     `8c526440` e basta; altrimenti recupera le tracce fino al confine (`FUN_8c0e15be`) e le **riavvia tutte**
     (`FUN_8c0ea21e`, che azzera `8c526431`).
  4. scansione delle 16 tracce 0x10-0x1F (`FUN_8c0e1508`): salta quelle con EOR (`8c5256ee`), contatori `8c524d30`.
- **Parametri della section corrente** (`FUN_8c0d5b14`): `8c524dda` = lunghezza misura dal codice di tempo,
  `8c527b90` = byte 1 della section, `8c526440` = (byte 1 + 1) x misura, `8c526448` = passo del **PATTERN QUANTIZE**:
  impostazione `8c528c93` = 0 -> una misura, 1..4 -> 960, 480, 240, 120 tick (tabella `0x80388710`). Con stile
  0x7E/0x7F (OFF/END) si usa il tempo di misura globale.
- **Avvio di una traccia** (`FUN_8c0ea2d4`, per tutte e 16 da `FUN_8c0ea21e`): byte alto 0xFE -> traccia vuota (EOR);
  altrimenti numero di frase (`FUN_8c0d3f88`) in `8c5264f6[t]`, carica la frase saltando l'header (+0x1c: header
  0x1a + l'evento `F0 00` iniziale), azzera lo stato della traccia con base = inizio section `8c5258b4`, contatore
  iniziale = CLOCK SHIFT x 5 + ritardo dello slot 0 del grid groove; `FUN_8c0da278` legge l'header della frase:
  +0x14 bit 7 -> `8c526028[t]` (probabilmente TRNS ON/OFF [?]), +0x14 & 7 -> `8c526038[t]` [?].
- **Fine frase** (`F2` nel lettore Pattern -> `FUN_8c0ddecc`): se la traccia e' in registrazione riavvolge il
  buffer 0x43; se e' cambiata una frase nel Patch durante il play (`8c526431`), carica subito la frase nuova
  (`FUN_8c0ea5e4`); altrimenti **riavvolge la stessa frase** (`slb_FcbTop`, +0x1c) e il lettore riprende al tick dopo
  (come il Track Play Loop della Song, 4.2: il primo evento esce 1 tick in ritardo, senza accumulo).
- **Cambio di frase nel Patch** (`seq_PutPatchParam` id 0/1 = byte alto/basso): se si sta suonando alza `8c526431`,
  quindi la frase nuova parte alla fine della frase in corso, e alla fine della section tutte le tracce ripartono.
- **Traccia pattern della catena**: vedi 5c e 4.11.

### 4.11 Modo Chain

Letto con `scripts/gdecomp.sh` e `scripts/shdis.py` (2026-11-24). Prototipo: `proto/rs7k/chain.py`.

- **Motore** (`FUN_8c0e0dba`), a ogni delta: posizione nella misura `8c527b8c` += delta; oltre la lunghezza
  `8c524dd4` la sottrae, somma la lunghezza all'inizio `8c5258b0`, misura `8c527b88` + 1 (fino a 999; codice di tempo
  della misura dalla tabella `8c52604a`), alza `8c524dd0`/`8c527be4`. Se `8c524dd0`: contatore d'attesa
  `8c524d50` - 1 e, se va sotto zero, `seq_PatPlayBkLoopPatt`; poi `FUN_8c0db59a`. Traccia tempo
  (`seq_PlayTempoLoop`). Se c'e' un cambio prenotato (`FUN_8c0db542`) lo applica **nello stesso confine di misura**
  (`FUN_8c0e15be` recupero, `FUN_8c0db30c`). Traccia scene. Scansione delle 16 tracce (`FUN_8c0e1508`). Non c'e' il
  contatore di section del Pattern: tra un cambio e l'altro le frasi girano alla propria lunghezza.
- **Attesa = misure.** All'avvio (`FUN_8c0eac98`) `8c524d50` = 0, lettura della catena, poi - 1. L'attesa letta si
  somma a -1, quindi `C0 n` dura esattamente n fini di misura. Confermato dai demo: le attese di 8 cadono sulle
  section da 8 misure, quelle di 1 sui fill da 1 misura, quella di 2 sulla section H da 2 misure.
- **Lettore** (`seq_PatPlayBkLoopPatt`): parte con stile = `8c527b09` e section = `8c527b0a` correnti. Byte < 0xD0 =
  attesa (fine lettura); `F3 nn` -> `seq_PatPlayBkEnd(stile, nn)`; `F4 ss` -> stile ss, `F5 ss` -> stile ss | 0x80
  [? mai visto nei file]; con `F4`/`F5`, se la coppia dopo e' `F3` la legge subito e usa quella section, altrimenti
  tiene la section corrente; `F2` -> `seq_SetEorFlag(0x20)`; `F0`/`F8` ignorati. I comandi valgono solo se non si sta
  registrando la traccia pattern (`8c52643e` != 0x20).
- **Prenotazione** (`seq_PatPlayBkEnd`, struttura `8c528bb0`): [1] = 1 (cambio di section), [2] stile, [3] section,
  [8] = 0. `FUN_8c0db30c` copia [2]/[3] in `8c527b09`/`8c527b0a` e, poiche' [0] (cambio di stile) e' 0, chiama
  `FUN_8c0db2a2`: **riavvia tutte le tracce anche se la section e' la stessa** (i fill ripetuti `F3 08 C0 01` dei
  demo ripartono a ogni misura). [0] e [1] sono letti da `FUN_8c0db4da`/`4e8`, [8] (stop) da `FUN_8c0db4f6`.
- `FUN_8c0db59a`: dopo un cambio mette in [4] un valore dalla tabella ROM `0x8038924d` indicizzata per section e in
  [6] le misure della section - 1; alla scadenza 0xFE = END, < 0x10 = passa a quella section. La tabella e' tutta
  0xFF: **funzione inattiva** nell'OS 1.22.
- **OFF / END**: stile 0x7E/0x7F; `FUN_8c0db30c` non legge i dati della section e la misura usa il tempo globale.
  OFF = silenzio, la catena continua; END = stop come nel manuale [M: il punto del codice che ferma il trasporto non
  e' ancora stato trovato; [8] viene alzato solo da `FUN_8c0db59a`].

### 4.12 Mute, solo e scene

Letto con `scripts/gdecomp.sh` (2026-11-24). Prototipo: `proto/rs7k/engine.py` (mute, solo, F9), scene lette in
`proto/rs7k/pattern.py`.

- **Flag per traccia** `8c527b28[t]` (0..15 Song, 0x10..0x1F Pattern/Chain): 0x40 = mute, 0x20 = solo,
  0x08 = muta in uscita (stato effettivo), 0x80 alzato all'avvio della traccia [?].
- `seq_mute_bit_map(b)`: **bit t a 1 = traccia t muta** (0x40), poi `seq_SetMuteSolo`. `get_mute_bit` fa l'inverso.
- `seq_SetMuteSolo`: con il solo attivo (`8c527b5c` != 0) suona solo la traccia `8c527b0c`, le altre sono mute;
  altrimenti decide 0x40. Per ogni traccia che diventa muta `FUN_8c0d9c4e`: se TG MUTE MODE = AUDIO
  (`8c528ca4` = 0) muta la parte del generatore (`seq_ConfVcePartMute(1, parte)`), poi
  `seq_PlayAllNoteOffTrByMute` manda i note-off delle sue note; in modo MIDI toglie anche le voci dalla lista, in
  AUDIO le lascia segnate. Lo smute (`FUN_8c0d9c9a`) toglie solo il mute della parte: **nessuna nota riparte**.
- **Uscita** (`FUN_8c0d4c76`, chiamata da `FUN_8c0dd6ec` e da tutte le uscite di traccia): se la traccia ha 0x08
  non manda nulla a MIDI A/B; il generatore interno riceve ancora i messaggi solo in modo AUDIO (con la parte a
  volume zero, quindi allo smute le note tenute tornano udibili). Per un sequencer MIDI: traccia muta = nessuna
  uscita, note-off immediati al mute.
- `seq_LoadMute(n)`: n = 0..4 memoria (Song `+0x3a` = `8c52660e`, Pattern/Chain `+0x234` = `8c526ebe`); 0x81 =
  FFFF, 0x82 = 00FF, 0x83 = FF00, 0x84 = 0. Default delle memorie FFFF, 00FF, FF00, 0, 0.
- `seq_SetSoloOff` / `seq_ChngSoloOff(t)`: un solo alla volta (toglie 0x20 a tutte e lo mette a t).
- **Evento F9** (solo nella traccia scene 0x24 di Song e Chain, `seq_PlaySceneLoop` -> `play_scene`): tipo 0
  `seq_LoadScene`, 1 `seq_LoadMute`, 2 `seq_mute_bit_map`; valore `(b2 & 3) << 14 | b3 << 7 | b4`. Nel demo
  `INTELL HOP audio` la catena alterna `FFCF` e `0` ogni 240 tick (effetto stutter che lascia suonare le tracce 5-6).
- **Scena** (buffer `8c5281ac`, `seq_StoreScene`/`seq_LoadScene`; 5 per Song e per stile; vuota = handle 0xFEFE,
  non fa nulla):

| Offset | Dim. | Contenuto |
|---|---|---|
| +0x000 | 2 | tempo in 0,1 BPM (`8c527b06`, scritto da `FUN_8c0d5d34`) |
| +0x002 | 2 | trasposizione globale (`8c528ca1`, 0x40 = nessuna) |
| +0x004 | 2 | mute (`get_mute_bit` / `seq_mute_bit_map`) |
| +0x006 | 16 x 0x5c | record dei parametri di traccia (Play FX, MIDI delay, grid groove...). Song: ricopiati tranne il byte 0x1a (Track Play Loop); Pattern: ricopiati interi |
| +0x5c6 | 16 x 0x42 | solo Pattern: le 16 section, salvate ma **non ricaricate** da `FUN_8c0da030` |

  Song = 0x5c6 byte, Pattern = 0x9e6. Nei file `.R2A` le scene presenti seguono il blocco di lavoro Pattern
  arrotondato a 26 pezzi (0xd00), ognuna arrotondata a 20 pezzi (0xa00). Nei demo solo lo stile 0 di ogni file ha
  scene: stesso tempo e parametri dello stile, cambiano solo i mute.

### 4.13 MIDI delay

Letto con `scripts/gdecomp.sh` e `scripts/shdis.py` (2026-11-24). Prototipo: `proto/rs7k/engine.py` (`_delay_start`,
`_delay_tick`, `_delay_repeat`).

- **Creazione** (note-on Song `FUN_8c0dc870` e note aggiuntive `FUN_8c0dcd70` -> `FUN_8c0dda90`; in Pattern
  `FUN_8c0dd99e`): se DELAY LEVEL `[0xe]` != 0 e REPEAT TIMES `[0xf]` != 0 e ci sono meno di **16 record**
  (contatore `8c5256c8`), un record da 0x18 byte (`8c525548`): +0 gate (quello finale della nota), +4 tempo,
  +6 traccia, +7 nota, +8 velocity (quella finale), +9 ripetizioni rimaste. Vale anche per UNISON/OCTAVER/HARMONIZE
  e per l'arpeggio.
- **Prima ripetizione** (`FUN_8c0ddd10`): velocity = velocity x tabella `0x8038b878` [livello] >> 8, limitata a
  1..127 (la tabella e' esattamente `(livello*256 + 90) / 100`); tempo = DELAY TIME `[0xc]` scalato dal beat stretch
  (`FUN_8c0ddc5a`: x RATIO_TABLE / 12 se il rapporto non e' x1); se FB NOTE != 0 la nota cambia gia' qui (fuori da
  1..127: niente delay); se FB GATE != 0 cambia gia' qui il gate; ripetizioni = REPEAT - 1. Il contatore parte da
  tempo + residuo del contatore della nota: la prima ripetizione esce DELAY TIME dopo la nota.
- **A ogni tick** (`FUN_8c0e11d4`, subito dopo la scadenza dei gate): ogni record scaduto suona la nota con il suo gate
  (se la lista delle voci ha posto), poi `seq_MidiDlyRepeat` e contatore += tempo (gia' aggiornato).
- **`seq_MidiDlyRepeat`**: ripetizioni - 1, sotto zero fine; FB VELOCITY `[0x10]` sommata (<= 0 fine, > 127 -> 127);
  FB NOTE `[0x11]` (fuori da 1..127 fine); FB GATE `[0x12]`: gate += gate x % / 100 (troncato), minimo 1;
  FB CLOCK `[0x13]` (`FUN_8c0ddc82`): tempo += tempo x % / 100, limitato a 5..32767. I parametri sono quelli correnti
  della traccia a ogni ripetizione.
- **FB NOTE = RND** (valore 127, `FUN_8c0ddcf0`): la nota diventa **casuale tra 16 e 79** (contatore hardware & 0x3f
  + 16), non nota + spostamento casuale.
- Quindi, rispetto all'esempio del manuale: FB GATE -50% dalla prima ripetizione (240 -> 120, 60, 30); FB CLOCK -50%
  solo dalla seconda (ripetizioni a 240, 360, 420 dalla nota).
- Le note del delay escono come le altre dalla traccia (mute compreso), senza Play FX. Lo stop del motore
  (`FUN_8c0dc4fc`, riferimento a `8c5256c8` in `8c0dc584`) azzera i record; il cambio di section no.
- Nei file: un solo uso, la scena 1 di IBIZA (traccia 16: 960 tick, 68%, 1 ripetizione), richiamata dalla catena alla
  misura 72.

## 5. Sincronizzazione e trasporto

- ISR `FUN_8c0e058c` (TMU1, SH-3): un interrupt per tick. Modo sync (`8c528c88`): 0 interno, 1 slave MIDI clock, 2 probabile MTC.
- **Interno**: ogni 20 tick invia `F8` (`FUN_8c0d4d80`).
- **Slave `F8`**: il timer corre libero, ma al massimo 20 tick per ogni `F8`. A ogni `F8` (`FUN_8c0e893c`) i contatori ricevono i tick mancanti (21 - n), n riparte da 1 e si sveglia il task.
- Parser in ingresso (`FUN_8c03f5ca`, un byte per chiamata): `F8` clock (`FUN_8c03f7da`, inoltra ai thru), `FA` start (`FUN_8c0e887c`), `FB` continue (`FUN_8c0e88aa`), `FC` stop (`FUN_8c0e88d8` -> `FUN_8c0e89f2`), `F2` SPP `b1 + b2*128` (`FUN_8c0e89a4` -> `seq_SppMoveMidiSpp`), `F1` MTC (`seq_RxMidiMtc`), `F3` song select (< 0x14 in Song, < 0x40 in Pattern), `F0`/`F7` SysEx (max 256 byte), `C0`/`D0` a un dato. Start/continue/stop usano un blocco (9) e controllano che la sync sia abilitata e il modo != 2.
- **Stop esterno** (`FUN_8c0e89f2`): alza `8c52996c` (stop in corso). Se si sta suonando (`8c52643f` != 0):
  - senza registrazione: `FUN_8c0e9ba8` (ferma il motore, play = 0, spegne il LED 0x95) e aggiorna lo schermo. In Pattern, se c'e' un cambio di pattern o di section in attesa, lo applica (`FUN_8c0ea17c`).
  - in registrazione con tipo 3 o 4: non fa nulla (sblocca il blocco 9 ed esce lasciando `8c52996c` = 1, forse un difetto del firmware).
  - in registrazione: con punch (`8c527b8b` != 0xFF) chiama `FUN_8c0e9c7c` (chiude il punch, `seq_RecModeOff`). Altrimenti, se lo stato `8c527b04` = 1 (pre-count/attesa), chiama `rec_pre_stop`, se no `FUN_8c0e9c24` (spegne i LED 0x95/0x94, ferma il motore, `seq_RecRealRecStop`).
  - A differenza del tasto STOP (`seq_SwStop`) **non** torna alla posizione di partenza: la posizione resta per un eventuale Continue.
- **Arresto del motore** (`FUN_8c0e9d60`): la posizione B viene arrotondata al MIDI clock successivo (`B = (B/20 + 1)*20 - 1`), si calcola la posizione per lo SPP (`8c524dbc`), si invia `FC` alle uscite, si sveglia il task e si spengono tutte le note (`FUN_8c0dc4fc` -> `seq_PlayAllNoteOff`).

## 5b. Dati Song e trasferimento su file

### Blocco di lavoro della Song (0x6b6 byte)

Il blocco "intestazione" della Song non e' un header di file. E' il **blocco di lavoro** della Song corrente in RAM, a `8c5265d4..8c526c89` (subito dopo inizia l'area Pattern a `8c526c8a`, lunga 0xcd0). Ogni Song lo tiene in una sua catena di blocchi, con l'handle a `+0x2a` del record Song (`8c5258c0 + n*0x2e`; 0xFEFE = nessuno). I default sono in ROM a `0x8038cb82`, e `FUN_8c0d82fa` ("Song vuota?") confronta con loro tutto tranne `+0x4e` e `+0x656`.

| Offset | Dim. | Contenuto | Default |
|---|---|---|---|
| +0x000 | 0x30 | stringa ASCII di identificazione | `"A0532   1.00"` + spazi |
| +0x030 | 2 | tempo della Song in 0,1 BPM (10..3000, `FUN_8c0d5c78`) | 1200 |
| +0x032 | 2 | bitmap a 16 bit, un bit per traccia: per ogni bit a 1 il byte di traccia in `8c527b28[t]` vale 0x40, altrimenti 0 [?] | 0 |
| +0x034 | 4 | ? | 0 |
| +0x038 | 1 | trasposizione globale, 0x40 = nessuna (copiata in `8c528ca1`, vedi 4.4) | 0x40 |
| +0x039 | 1 | tempo di misura (codice di 1) | 0x1c (4/4) |
| +0x03a | 5x2 | 5 memorie di mute, bitmap a 16 bit (`seq_LoadMute`) | FFFF, 00FF, FF00, 0, 0 |
| +0x044 | 5x2 | 5 handle di scena (`seq_Store/LoadScene`; ogni scena e' un file a parte di 0x5c6 byte) | FEFE |
| +0x04e | 0x10 | 14 byte da `FUN_8c0bb7ac(0)` (tabella ROM 0x8036db3b) [?] | `01 01 5A 40 00 00 00 00 5A 40 00 00 00 00` |
| +0x05e | 16x0x5c | parametri delle 16 tracce (sezione 2) | gate 100%, rapporto 5, `[0xd]`=120, `[0xf]`=3 |
| +0x61e | 16x3 | uscita per traccia (`seq_GetOutChannel`, id 0-2) | `t, FF, t` |
| +0x64e | 8 | arpeggio (4.7) | tipo 1 (Up), ordine 0, `[2]`=1, ottave 1 |
| +0x656 | 0x60 | 31 coppie (codice, 0) da `FUN_8c0bb7ac(1)` (tabella ROM 0x8036db49): probabilmente l'assegnazione di manopole e controlli [?] | 83 84 85 81 87 82 4C ... |

### Blocco di lavoro Pattern (0xcd0 byte a `8c526c8a`)

Stesso schema, mappa completa confermata sui 56 stili dei file demo (5c):

| Offset | Dim. | Contenuto | Valore nei demo |
|---|---|---|---|
| +0x000 | 0x30 | `"A0532   0.10    "` + nome dello stile (16) + 16 `*` | |
| +0x030 | 2 | tempo in 0,1 BPM | 640..1450 |
| +0x032 | 2 | ? | sempre 0 |
| +0x034 | 256x2 | handle delle frasi utente (catene di blocchi; 0xFEFE = vuota); rimappati al caricamento | |
| +0x234 | 5x2 | 5 memorie di mute, bit a 1 = traccia muta (4.12) | FFFF, 00FF, FF00, 0, 0 se non toccate |
| +0x23e | 5x2 | 5 handle di scena (file da 0x9e6) | FEFE o handle |
| +0x248 | 0x10 | blocco di `FUN_8c0bb7ac(0)` [?] | `01 01 5A 40 00 00 00 7F 5A 40 00 00 00 7F 00 00` |
| +0x258 | 16x0x42 | section A..P (sezione 2) | |
| +0x678 | 16x0x5c | parametri di traccia (sezione 2) | gate 100, rapporto 5, short `[0xc]`=120, `[0xf]`=3 |
| +0xc38 | 16x3 | uscita per traccia | `t, FF, t` |
| +0xc68 | 8 | arpeggio | `01 00 01 01 ...` |
| +0xc70 | 0x60 | knob assign (`FUN_8c0bb7ac(1)`) | `83 00 84 00 85 00 ...` |

### Trasferimento (`seq_PutBlockSeqFile` / `seq_GetBlockSeqFile`)

- **Put** = file -> sequencer (caricamento). **Get** = sequencer -> file (salvataggio). Nella prima stesura le direzioni erano invertite. Tipo 0 Song, 1 Pattern, 2 Chain, tramite tabelle di funzioni. A ogni chiamata passa un pezzo; `8c51aafc` conta i pezzi, `8c51ab00` e' il totale.
- **Get** (salvataggio): alla prima chiamata `FUN_8c0b31ec` chiama `FUN_8c0b1b9c(n, tipo)`, che per la Song:
  1. copia il blocco di lavoro nel buffer `8c51ab68` (`FUN_8c07e3cc`: legge la catena di `+0x2a`; se e' vuota mette i default con `FUN_8c0d67f6`);
  2. per le tracce 0-15 e poi tempo (0x22), 0x23 e scene (0x24) mette in `8c51ab04[...]` il numero di blocchi della catena (`FUN_8c08de22`: segue la tabella dei collegamenti `8c50cc50`, dove 0xFFFF = fine);
  3. totale = 1 + somma dei blocchi.
- **Ordine dei pezzi**: il blocco di lavoro (1 pezzo da 0x6b6 byte), poi ogni traccia non vuota (`FUN_8c0b22d2` salta quelle con 0 blocchi) nell'ordine 0..15, 0x22, 0x23, 0x24, un pezzo per blocco da 128 byte di eventi (formato 3).
- **Put** (caricamento): `FUN_8c0b24fa` azzera lo stato; `sqf_LoadSongSeqData` scrive ogni traccia in una catena nuova e ne mette l'handle nel record Song. Alla fine `FUN_8c0b2f26`:
  - Song: salva il blocco di lavoro in una catena nuova (`FUN_8c07eaa8`: (len-1)/128 blocchi pieni + l'ultimo, quindi 14 blocchi per 0x6b6; se la memoria e' piena libera tutto e restituisce 0xFFFF6F80) e ne mette l'handle in `+0x2a` del record Song;
  - Pattern: prima rimappa i 256 handle delle frasi (`+0x34`) con quelli nuovi (`8c51b8f2`), poi salva 0xcd0 byte nella tabella dei pattern `8c525c58 + n*4`;
  - se `8c51b8e8` = 0xFF, mette a 0xFEFE i 5 handle di scena, perche' le scene non sono nel file;
  - chiude (`FUN_8c0b1b70`).
- Il contenitore su disco e' descritto in 5c. Esiste anche un caricatore di Song e frasi RM1x (`sqf_LoadSongRm1xData`).

## 5c. File su disco (verificato sui file reali)

File di riferimento (dal gruppo Facebook, in `RS7000FGrp/`, non redistribuire): `AUTOLD_1.R2A` (39 stili demo, uguale a quello del CD), `RS7000 Original CD/AUTOLD_2.R2A` (17 stili), i `.R3A` sono i campioni. Lettore: `scripts/r2a.py`.

- **Contenitore YSFC** (come gli altri strumenti Yamaha): a 0x00 `"A0532 ALL       Ver 01.00"`, a 0x30 `"YSFC"`, a 0x80 directory di coppie (tag 4 byte, offset 32 bit). Ogni chunk: tag, dimensione 32 bit, 0x18 byte 0xFF, poi voci da 0x20 byte. Chunk `E***` = indice (nome 16 byte, numero, dimensione, offset, id a 32 bit), `D***` = dati con voci che ripetono l'id. Tipi: `ROT` radice, `CPT` tabella PC comune, `SNG` Song, `SMT`, `PST`, `PTN` dati sequencer degli stili, `PMT` voci e mixer degli stili (`"RS7000  PATT  VCV1.00"`), `PPT`, `PCH` catene, `WFM` campioni, `SYS` sistema.
- **Stile** = blocco `"RS7000  PATT  SQV1.00"`, cioe' i pezzi di `seq_GetBlockSeqFile` tipo 1 uno dopo l'altro:
  1. header 0x80: firma (0x18), +0x18 short numero dello stile, +0x1e short **numero totale di pezzi da 128 byte**, +0x20 nome (16) + 16 `*`, +0x42 5 short = dimensione di ogni scena (0x9e6 o 0);
  2. +0x80: 256 short = numero di blocchi da 128 byte di ogni frase utente (0 = vuota); fine header a 0x280 = 5 pezzi;
  3. le frasi non vuote nell'ordine, ognuna su n blocchi (header 0x1a + eventi);
  4. il blocco di lavoro 0xcd0 (26 pezzi), con gli handle +0x34 ancora quelli della macchina che ha salvato;
  5. le scene presenti (0x9e6, 20 pezzi ciascuna; il blocco di lavoro occupa 0xd00, vedi 4.12).
  Totale pezzi = 5 + blocchi delle frasi + 26 + 20 x scene (verificato: 0xd6 = 5 + 83 + 26 + 100).
- **Catena** = `"RS7000  CHAIN SQV1.00"`, a +0x1f il numero di pezzi, nome a +0x20, a +0x30 4 short = blocchi da 128
  byte delle tracce pattern / ? / BPM / scene (1,0,1,3 e 1,1,1,2 nei demo; il totale + 1 = pezzi), a +0x38 il tempo
  in 0,1 BPM; poi le tracce da +0x80, una dopo l'altra. La traccia scene contiene eventi `F9` come quella della Song. La traccia pattern usa coppie di byte: `F4 ss` stile (0x7E = OFF, 0x7F = END, come nel manuale), `F3 nn` section, `F5 ss` stile con il bit 7 alzato [?], `C0..CF nn` attesa `(b & 0xF) << 7 | nn` in **misure** (4.11), `F2` fine (`FUN_8c0dafd6`), `F0`/`F8` ignorati. Lettore: `seq_PatPlayBkLoopPatt` (`8c0dacac`), chiamato dal motore Chain `8c0e0dba`; `F3`/`F4`/`F5` passano stile e section a `seq_PatPlayBkEnd` (con `F4`/`F5` legge in anticipo un `F3` che segue). Segue la traccia BPM (`F0 00 F5 78 0A F2` = 140.0).
- **RM1x** (`.R1S` Song, `.R1A` tutto, firma `"YQ5SNG     V1.00"`/`"YQ5ALL"`): header 0x80 con a +0x20 il numero di blocchi di ogni traccia, poi le tracce in blocchi da 128 byte con **lo stesso formato eventi** (3). Le 4 demo `DEMO1-4.R1S` (100-290 misure) sono utili come prova del modo Song.

### Campioni (`.R3A`/`.R3P`/`.R3S`, firma `"A0532 SAMPLE"`)

Verificato su `AUTOLD_1.R3A` (5 kit, 177 record) e `AUTOLD_2.R3A` (4 kit, 192 record): la struttura copre i file fino
all'ultimo byte. Lettore ed estrazione in WAV: `scripts/r3a.py`.

- Header 0x80 come gli altri file (`"A0532 SAMPLE"`, `"Ver 01.00"`, `"YSFC"` a 0x30). A 0x80 un long = 0x3D in
  entrambi i file [?]. Niente directory di chunk.
- **0x200: tabella dei kit**, voci da 16 byte: long offset del primo record, long numero di record, 8 byte 0xFF;
  finisce con 0xFFFFFFFF. I nomi dei kit stanno nel `.R2A` (chunk `EWFM`/`DWFM`, es. `BkTrnS01`..`S05`, indice 0..n-1).
- **Record** (uno per canale), allineato a 16 byte: long dimensione in byte dei dati, 12 byte 0xFF, 0x40 byte di
  parametri, poi i dati: **PCM 16 bit con segno, big-endian, mono**. Lunghezza del record = arrotonda16(0x50 + dim.).
- **Parametri** (offset dall'inizio del blocco da 0x40; i valori a nibble sono un nibble per byte, il piu'
  significativo prima):

| Off. | Contenuto | Note |
|---|---|---|
| +0x00 | 0..9 | [?] varia dentro lo stesso kit |
| +0x01 | tasto del campione | i kit slice partono da 52 (Slice + Seq) |
| +0x02 | 1 | |
| +0x11..+0x15 | **fine** (ultimo campione), 5 nibble | = campioni - (+0x39) |
| +0x16..+0x17 | 0, 1 | |
| +0x18..+0x1d | indirizzo nella memoria d'onda, 6 nibble | progressivo; inutile fuori dalla macchina |
| +0x20 | 0x20 | |
| +0x21, +0x23 | tasto basso e alto dell'intervallo (= +0x01) | +0x22 0 o 1 [?] |
| +0x24 | 0 o 1 | [?] |
| +0x25 | 0x7F | probabilmente livello |
| +0x26, +0x27 | **pitch**: semitoni e 1/128 di semitono, 0x40 = 0 | 0x40/0x40 = 44,1 kHz; 0x3A/0x79 = -5,555 semitoni = **32 kHz** (ingresso digitale); frequenza = 44100·2^(pitch/12) |
| +0x2c..+0x30, +0x33..+0x37 | inizio e fine del loop, 5 nibble | nei demo sempre 0 e = fine |
| +0x39 | campioni dopo la fine (3 o 4) | |
| +0x3a | pan: 0 sinistro, 0x7F destro, 0x40 mono | **stereo = due record consecutivi** con lo stesso tasto (correlazione L/R 0,98) |
| +0x3b | 1 = record sinistro di una coppia stereo | |
| +0x3d..+0x3f | 0xFF | |

- **Collegamento con le frasi**: nelle frasi degli stili "audio" la voce e' bank 0x40/0x00 e il **program = numero del
  kit** (verificato su 19 frasi: dove le note di una frase stanno in un solo kit, e' quello del program; due note su
  19 frasi cadono fuori dal kit e restano mute) [S]. Le frasi sono Slice + Seq: note da 52 in su, una per fetta.
- Le fette sono piu' lunghe dello spazio tra le note (es. BRK TRANCE traccia 2: 1,5 volte a 140 BPM): il loop
  originale era piu' lento e il gate tronca ogni fetta, come previsto per Slice + Seq quando si alza il BPM.

## 5d. Riferimento esterno: yamaha-rs7000

Repository https://github.com/JaredCabot/yamaha-rs7000 (CC BY 4.0, commit `322baa9`, vedi CREDITS.md): analisi
statica dello stesso firmware v1.22, non un emulatore. Copia locale non inclusa; i suoi indirizzi usano le stesse
viste (blocco A a 0x8C010000, blocco B a 0x80200000). Le parti utili qui, riassunte.

**Nomi di funzione che i nostri export non avevano** (`data/symbols.tsv`, ricavati dalle stringhe di assert;
C = confermato, S = speculativo secondo loro):

| Indirizzo | Nome | Conf. | Interesse |
|---|---|---|---|
| `8c0e7da2` | `get_last_event_patt` | C | ultimo evento di una frase/traccia Pattern |
| `8c0e6b5a` | `spp_patt_fwd` | C | spostamento in avanti nel Pattern |
| `8c0e673a`/`67ea` | `spp_seq_bwd` | S | spostamento all'indietro |
| `8c0e3830` | `check_illeagal_phrase` | C | controllo del numero di frase (section) |
| `8c08892c` | `copy_pattern_all_section` | C | job Copy Pattern |
| `8c07e5e0` | `lib_load_sPat_hd_2` | C | caricamento dell'header Pattern |
| `8c07e460`/`e52a` | `slb_LoadSpatHead1` | S | idem |
| `8c0dc08c` | `seq_PlayAllNoteOffPat` | C | note-off di tutte le tracce Pattern |
| `8c0df264` | `seq_SetPlayParam` | C | parametri di riproduzione |
| `8c0e8dea` | `seq_SwPlayRecording` | C | tasto PLAY durante la registrazione. **Da ricontrollare**: in 4.9 `FUN_8c0e8dea` era letta come schermata GRID |
| `8c071d30` | `edit_PatternChainTrOpen` | C | apertura della traccia pattern della catena (utile per 5c) |
| `8c08e73a` | `slice_patt` | C | Slice + Seq |
| `8c07bd54` | `sed_PhraseChangeGridNumLimit` | C | limiti in grid |
| `8c0b12d6` | `sqf_LoadPatternRm1xSeqData` | C | import pattern RM1x |
| `8c0e0268` | `seq_IntrTempoTimer` | S | per noi `seq_TaskRealPlay` (4.1) |

Gia' noti anche a loro e presenti negli export: `seq_PatPlayBkLoopPatt` (chiamato dal motore, candidato per il
loop della frase nella section), `seq_LoadPhHead`, `seq_Get/PutPhParam`, `seq_Get/PutSectionParam`, `seq_CalPlayBeat`.

**Dove i nostri dati li correggono** (da segnalare eventualmente come issue):
- `F6`: per loro "fine frase / punto di loop" (`0x8C0DCE60`). `FUN_8c0dce60` legge i byte < 0x80 e li invia come
  `F0 ... F7` a blocchi: e' **SysEx** (3).
- `0x09E6` nell'header del blocco (loro domanda aperta 8): e' la dimensione di una scena Pattern; il conteggio dei
  pezzi dei file AUTOLD torna esatto (5c).
- `F4`: per loro forse un program change; nella traccia pattern delle catene e' la scelta dello stile (5c).
- Il lettore `8c0db910` per loro e' "pattern player"; per noi e' il lettore Song (4.2) [da ricontrollare].

**Per un'eventuale emulazione dell'intera macchina** (non la Strategia B), secondo il loro lavoro:
- Mancano in ogni `.PGM`: il **kernel** (flash 0x000000-0x01FFFF: avvio, bus/cache, caricatore, font 12x16), le
  **ROM delle forme d'onda** (IC065 WAVE-L e IC068 WAVE-H, 2 x 64 Mbit), la **ROM degli stili** IC093 (le 5.980
  frasi preset). Servono dump da una macchina vera; i `.R3A` contengono solo i campioni utente dei demo.
- Generatore **SWP30B** (AWM2 + effetti MEG in silicio, nessun microcodice caricato): registri a
  `0xB4000000 + canale*0x80 + reg*2`, 64 canali x 64 registri, circa 39 registri scritti per voce, significato
  non noto. Memoria d'onda raggiungibile solo tramite due motori di trasferimento (`0xB4000000`, `0xB4040000`).
- Altro hardware: LCD SED1335 240x64 (il font e' nel firmware, `0x80356B1C`), MIDI su SCIF1/2 (`0xA4000140`/`150`),
  timer TMU, SCSI, SmartMedia, SRAM a batteria `0xB8000000`, console seriale 38400 8N1 su SCI0.
- **Intestazione del .PGM e flash** (2026-11-26): a 0x7C la lunghezza del file; voci a 0x80 e 0x90 = 6 byte
  `00 ff..`, checksum 16 bit (**somma dei byte** del blocco, verificata), indirizzo e lunghezza **nella flash**:
  blocco A -> flash 0x020000 (0x1E0000 byte, fino a 0x200000), blocco B -> flash 0x200000 (0x1946C6 byte). La flash di
  programma e' quindi di 4 MB: IC037 "PROGRAM 1" (MBM29F160, 2 MB) = 0x000000-0x1FFFFF con kernel (0-0x1FFFF) +
  blocco A, IC079 "PROGRAM 2" = 0x200000-0x3FFFFF con il blocco B. Il blocco A gira in RAM a 0x8C010000: lo copia
  il kernel. `scripts/pgm2mame.py` ricostruisce le due flash per MAME (kernel e spazio libero a 0xFF).
- **Studio di fattibilita' sul kernel (passo 0 dell'emulazione, 2026-11-25, analisi statica):**
  - L'OS **non chiama mai il codice del kernel direttamente**: nessun caricamento di indirizzo verso
    0x80000000-0x8001FFFF / 0xA0000000-0xA001FFFF seguito da `jsr`/`jmp` (i valori 0x8000000x trovati sono costanti,
    es. confronti a `8c016fa0`). Nessun accesso alla RAM bassa 0x8C000000-0x8C00FFFF via literal. Il font 12x16 del
    kernel non e' letto dall'OS per indirizzo.
  - L'OS **non imposta il VBR** (nessun `ldc Rn,VBR`): la tabella delle eccezioni e' del kernel.
  - L'unico legame e' un **RTOS stile uITRON 3.0 tramite `trapa #31`**: codice funzione negativo in r0, parametri
    in r4-r7 (o un pacchetto in memoria), esito in r0. **628 chiamate, 36 codici diversi** (piu' 45 siti con r0
    non ricavato da un `mov #imm`). I piu' usati: -55 (82), -53 (80), -48 (77), -85 (36), -49 (36), -37 (32).
    Confermato: **-65 (0xBF) = `def_int`** (definisce un gestore di interrupt): a `8c0106d4` l'OS registra i propri
    gestori per INTEVT 0x400 (TMU0, `8c0bba3e`), 0x420 (TMU1, `8c0e058c` = ISR del clock, 4.x), 0x440, 0x600,
    0x620, 0x800, 0x880, 0x8A0, 0x8E0, 0x960. Quindi gli interrupt li gestisce l'OS; il kernel fa solo da smistatore.
  - Da contesto interrupt l'OS chiama il kernel saltando a mano a VBR+0x100 con EXPEVT=0x160 e TRA=0x7C
    (`8c011acc`), cioe' simulando un `trapa #31`.
  - Avvio: il blocco A inizia con la stringa di versione "1.22" e padding; il codice parte a `8c010040`
    (init porte `0xA4000126`, `0xA4000080`, PFC, azzeramento BSS e copia dati da tabelle a `8032f158`-`8032f170`,
    stampa sulla console con `8c016024`).
  - **Conclusione:** il kernel mancante si puo' sostituire con un'emulazione ad alto livello: tabella delle
    eccezioni finta, gestione di `trapa #31` in Python/C (task, semafori, flag, mailbox, ritardi, `def_int`) e
    smistamento degli interrupt ai gestori registrati con `def_int`. Lavoro da fare: dare un nome ai 36 codici
    (specifica uITRON 3.0 + uso nel codice) e capire quali task crea l'OS e quali erano configurati nel kernel.
- **CPU** (dallo schema): **HD6417709F80B = Hitachi SH7709, 80 MHz** (SH-3, QFP208).
- **Manuale SH7709** (`CPU/HD6417709F80B.pdf`, Hitachi, 721 pagine; tabella dei registri in Appendice B, p.695).
  Registri interni caricati dal firmware come letterali (indicativo: mancano gli accessi base+spiazzamento, e
  alcuni valori 0xFFFFFExx sono costanti negative): BSC (BCR1/2, WCR2, MCR, refresh), CPG (FRQCR), INTC (ICR0,
  IPRA/B, IRR0, INTEVT2), TMU 0-2, DMAC 0-2 (+DMAOR), porte C/E/G/H (PxCR, PCDR), SCI, A/D (ADCSR, ADDRAH), CMT.
  Le porte MIDI a `0xA4000140`/`150` sono IrDA (SCIF1) e SCIF (SCIF2) del 7709, usate come UART.
- **Periferiche SH-3 in MAME** (`CPU/sh3comn.cpp`, BSD-3, R. Belmont): TMU e DMAC riusano le implementazioni SH-4
  (funzionanti); in `sh3comn.cpp` SCI, IrDA, porte I/O e A/D sono solo registri memorizzati con log. Pero' il MAME
  attuale (`MAME/`, commit d66c1c7) ha il device **`SH7709`** e **`sh7709_scif.cpp`** (SCIF1/2 a `0x04000140`/`150`,
  solo asincrono, FIFO, baud), ma l'INTC SH3 non ha ancora le sorgenti di interrupt SCIF: vanno collegate (il MIDI
  quasi certamente lavora a interrupt). Da scrivere noi: interrupt SCIF, SCI (console), porte (pannello), A/D. Capitoli del manuale che servono: 4 (eccezioni),
  6 (INTC), 10 (BSC, solo mappa), 11 (DMAC), 12 (TMU), 14/16/17 (SCI/SCIF/IrDA), 18-19 (PFC/porte), 20 (A/D).
- **Gemello in MAME: `MAME/src/mame/yamaha/ympsr2000.cpp`** (Yamaha PSR-2000, 2001, O. Galibert): **SH7709 +
  SED1335 + SWP30**, come la RS7000. Stato NOT_WORKING / NO_SOUND, ma e' il modello naturale del nostro driver
  (mappa: programma a 0, RAM a 0x0C000000, LCDC a 0x14400000, porte MIDI). Il suo dump di programma e' completo
  (parte da 0, quindi con il kernel): potrebbe usare lo stesso RTOS e fare da riferimento per il kernel mancante.
  Le ROM non sono nel repository MAME.
- **SWP30B in MAME** (`CPU/swp30.cpp`/`.h`, sorgente MAME, BSD-3, O. Galibert): AWM2 + mixer + DSP MEG (384 passi,
  programma caricato dalla CPU tramite i registri di controllo 0x21-0x25). Indirizzo = canale*0x80 + reg*2, uguale
  alla nostra mappa a `0xB4000000`; i registri di controllo sono negli slot 0x0E/0x0F di ogni riga
  (`slot = 0x40*(idx>>1) | 0xE | (idx&1)`). Il firmware usa registri per canale 0x00-0x17, 0x20-0x2A, 0x32-0x3D e di
  controllo 0x00-0x1A, 0x29-0x2A, 0x40-0x4C (letterali), tabella dei 64 canali a `8032cc98`. Da verificare: se l'OS
  carica un programma MEG (la nota "nessun microcodice" sopra viene da yamaha-rs7000 e va ricontrollata), e i
  registri di controllo 0x40-0x4C, che MAME non mappa (forse specifici del 30B). Il device MAME richiede anche
  `sin-table.bin` (tabella interna del chip, dump dal set MU100).
- Per il modo Pattern della Strategia B la conseguenza pratica e' che le frasi preset non sono disponibili: dei
  file demo suonano solo le frasi utente.

## 6. Piano di riscrittura

1. Parser del formato dati (2, 3) e convertitore da SMF.
2. Clock a 480 PPQN con il rapporto di tempo; generatore di `F8`.
3. Lettore per traccia con contatore assoluto (4.2-4.3).
4. Liste note-on/note-off con gate (4.4).
5. Sync MIDI (5) e trasporto.
6. Verifica con file SMF e, se possibile, confronto con dump reali.

## 7. Da chiarire

Risolti: loop di traccia (4.5), silenziamento (4.6), stop esterno (5), capacita' delle liste (2), grid groove (2, 4.3), quantize con swing (4.8), arpeggio (4.7).

Verificati nel firmware con l'aiuto del manuale (dettagli in `MANUALI.md`): tipi di registrazione 0-2 (4.9), mappa dei parametri di traccia (2), HOLD e bitmap dell'arpeggio (4.7).

Ipotesi dal manuale ancora da verificare:
- Tipi 3 = STEP e 4 = GRID (solo ordine delle stringhe); parametro 0x1c = REC TRACK MULTI.
- Blocco Song `+0x656` = Knob Assign (31 manopole); `+0x61e` = canale per TG / MIDI A / MIDI B (0xFF = OFF).
- Parametro di traccia `[7]` (id 10): non letto dalla riproduzione; il manuale non ha un quinto parametro nella pagina Harmonize.
- Discrepanze: Beat Stretch 125% nel manuale contro 16/12 = 133% nella tabella; tempo di misura 8/4 nel manuale contro 7/4 (39 codici).

Risolti con i file reali (5c): mappa del blocco Pattern, record section (lunghezza, numero di frase), header della frase, contenitore su disco `.R2A`.

Restano:
- Campi `[?]` del blocco di lavoro Song (5b): +0x032, +0x034, +0x04e. Blocco Pattern: +0x032 (sempre 0), +0x248; section +0x22/+0x32 (sempre 0); header della frase +0x11, +0x13..+0x17.
- Campioni (5c): +0x00 dei parametri, il long a 0x80 del file, la frequenza dei campioni Lo-Fi (22/11/5 kHz: forse nel pitch, non ce ne sono nei demo).
- Catena (4.11): significato di `F5` (stile | 0x80), dove END ferma il trasporto, la seconda traccia dell'header.
- Scene (4.12): se il tempo della scena (`8c527b06`) cambia subito il tempo in riproduzione; uso del flag 0x80 di
  `8c527b28`; blocco Song/Pattern `+0x032` come mute iniziale.
  (Risolto: l'attesa e' in misure.)
- Frase piu' lunga della section: il codice dice che non viene troncata (4.10); da confermare su una macchina.
- Section `+0x22` (parametro di Patch 2): chi lo legge.
- Arpeggio: quale ingresso di `FUN_8c0d3468` usa la tastiera (HOLD), buffer `8c5265a8`; se l'arpeggio gira anche a trasporto fermo (l'ora `8c526534` avanza in `seq_TaskRealPlay`).
- Distinguere nel codice 3 STEP / 4 GRID; parametro 0x1c `8c524774`.
- Parametro di traccia `[7]`.
