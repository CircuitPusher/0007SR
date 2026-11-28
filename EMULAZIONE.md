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
2. **Fatto** (2026-11-26): `mame_driver/rs7000.cpp` (link simbolico in `MAME/src/mame/yamaha/`, voce aggiunta a
   `MAME/src/mame/mame.lst`, eseguibile `MAME/rs7k`). SH7709 a 80 MHz big-endian; flash 0x000000-0x5FFFFF
   (IC037, IC079, IC093 non disponibile), SDRAM 8 MB a 0x0C000000, LCDC SED1335 a 0x14080000 (+0 stato/dati,
   +2 comando/lettura), SRAM a batteria 128 KB a 0x18000000 (nvram), gli altri slot di /CS4, /CS5, /CS6 registrano
   ogni accesso (`-log`). Mappa degli slot dal repo yamaha-rs7000 (`reference/08-hardware.md`).
   Verificato: `-verifyroms` OK; senza kernel la CPU parte dalla flash vuota e arriva a 0x020000 (inizio del
   blocco A), quindi ROM e ordine dei byte sono giusti. Attenzione: senza kernel il log cresce di GB al minuto.
3. **Fatto** (2026-11-26): avvio senza kernel. Al reset il driver copia il blocco A (flash 0x020000) in RAM a
   0x8C010000, scrive il codice di avvio 0 a 0x8C01003E, imposta VBR 0x8C000000, SP 0x8C00F000, SR 0x400000F0
   (privilegiato, interrupt mascherati; dal passo 18 maschera 0) e parte da `8c010040`. Stub SH a VBR+0x100/0x400/0x600 che scrivono su una
   porta "magica" in area 7 (0x1C000000): il driver legge EXPEVT/TRA, registra ogni `trapa #31` (codice e r4-r7
   del banco 0) e risponde E_OK; `ext_tsk`, altre eccezioni e interrupt fermano la CPU. A/D minimo (conversione
   immediata, valori a meta' scala) al posto dello stub di MAME.
   **Risultato:** la console stampa le prime 19 righe della trascrizione originale, da `[CNS] cns start!` a
   `init EMIDOS` (piu' `[SPM] SRAM is destroyed!` / `Factory Set!`, normale con SRAM vuota). Poi l'OS interroga
   il controller SCSI (registro 0x140C0016) in un ciclo di `tslp_tsk(3)`: serve il tempo nel kernel (passo 4) e
   una risposta del controller SCSI. Nuovi codici: -37 `tslp_tsk`, -53 `wai_sem` (per numerazione uITRON 3.0).
   Per leggere la console finche' manca il passo 5: estrarre le scritture `SCTDR` da `error.log`.
4. **Fatto** (2026-11-26): kernel uITRON 3.0 sostitutivo nel driver. Task con contesto completo (banco 0, r8-r15,
   SPC/SSR, PR, GBR, MAC), coda dei pronti per priorita' (main = task 1, priorita' 1), ciclo idle a VBR+0x800
   (`trapa #0x80`), ritorno dai gestori (`trapa #0x81`) e dei task (`trapa #0x82`); semafori, flag, mailbox, pool
   a dimensione variabile (a 0x8C600000), sleep/wakeup, sospensione, timeout. **Tempo**: dall'orologio emulato,
   tick di 2 ms (la funzione "attendi ms" `8c11770c` chiama `tslp_tsk((ms+1)/2)`; il gestore TMU0 fa `trapa #26`
   ogni due interrupt da 1 ms). **Interrupt**: quelli del TMU arrivano dall'INTC di MAME (VBR+0x600); SCI0 e IRQ1
   (SCSI) sono sorgenti "virtuali" del driver, consegnate all'uscita dal kernel; ogni gestore registrato con
   `def_int` gira con l'SR del pacchetto ({attr, gestore, SR}) e un livello almeno pari a quello della sorgente.
   Periferiche aggiunte: SCI0 della console (TX, interrupt TXI), controller SCSI S1R72104 con bus vuoto (le
   selezioni finiscono in timeout dopo 250 ms, IRQ1). Log del kernel su stdout con `-verbose` (non usare `-log`:
   il core di MAME registra ogni lettura di EXPEVT/TRA).
   **Risultato:** l'avvio arriva fino al prompt `CNS >`; le 61 righe della trascrizione originale sono identiche,
   nessun servizio sconosciuto. 15 task creati (con priorita' diverse: SEQR 4, MIDI 5, KBDP 5, PMON 6, IDLE 11,
   DISP 8, DETG 3, DEEF 7, AMTR 10, DEBG 1, SMD 9, LSM 9, WDT 10, AIT 10, LED 2 - non "tutte 1" come nel repo
   esterno, che leggeva l'attributo), 14 avviati. L'LCD mostra la schermata di avvio "YAMAHA / MUSIC PRODUCTION
   STUDIO / RS7000"; il resto del display aspetta pannello e altre periferiche.
   Codici aggiunti: -104 `tget_blk` (p_blk, pool, dimensione, timeout), -141 `pget_blk`, -143 `rel_blk`,
   -171 `twai_sem`, -57/-61/-63 `cre_mbx`/`rcv_msg`/`snd_msg`, -47 `clr_flg`, -21 `exd_tsk`, -25 `ter_tsk` (dalla
   numerazione e dagli argomenti). Non ancora visti in uso: -107, -110, -13 e quelli del Test Program.
5. **Fatto con il passo 4** per la trasmissione (SCI0 -> stdout, righe `console:`). **Ricezione fatta**
   (2026-11-27): il firmware registra ERI `4e0` -> `8c016398` e RXI `500` -> `8c016400`; RXI legge RDR, azzera RDRF
   e mette il byte in un anello da 16 (`8c500254`, indici `8c1b20e0`/`8c1b20e4`); la lettura (`8c016292`) dorme con
   `get_tid` + `slp_tsk` e RXI la sveglia con `wup_tsk`. Il task della console e' DEBG (ID 32, priorita' 1).
   Nel driver: RDR, RDRF, RXI ed ERI sorgenti virtuali; un timer a 3840 Hz (38400 baud, 10 bit) passa un carattere
   alla volta, e solo con RDR libero (le sorgenti virtuali sono servite all'uscita dal kernel, almeno ogni 1 ms,
   piu' tardi che sul chip: senza attesa il secondo carattere finiva in overrun). Invio dell'host (LF) -> CR.
   Sorgenti: **bitbanger** di MAME (`-bitb socket.127.0.0.1:PORTA`, MAME e' il client: serve prima un server, es.
   `nc -l 127.0.0.1 4321`; anche l'uscita va sul socket) e **`RS7K_CONSOLE="cmd\ncmd"`** (scritto dopo il primo
   `CNS >`, per le prove). `scripts/rs7k.sh console` fa tutto (terminale = console). Attenzione: la porta 7000 su
   macOS e' del ricevitore AirPlay. Provati: `?` (aiuto), `db` (chiede `Address ? : 0x`, poi stampa la memoria: a
   8c010040 il codice d'avvio), `t` e `c`. La console non fa l'eco dei tasti. `t` stampa solo l'intestazione e `c`
   valori senza senso: leggono le tabelle del kernel originale, che il nostro kernel sostitutivo non riempie
   (nessun servizio sconosciuto chiamato). Utile per provare il dumper di sneak-thief (passo 14) sull'emulatore,
   con un ponte socket <-> pty (non fatto). Era: catturare la stampa (`8c016024` o SCI0 38400) su log. **Obiettivo della prima versione: prime righe
   sulla console e sequenza di creazione dei task nel log dei `trapa`.**
6. Mappa indirizzi: da SPEC 5d e repo yamaha-rs7000; schema del service manual (immagini) quando qualcosa non torna.
7. Poi: timer/interrupt (TMU, SCIF con interrupt da collegare all'INTC), LCD SED1335, pannello (porte, 74LV164,
   latch 574), MIDI, SRAM, SWP30 (log registri, poi suono con `vrom`), SmartMedia/SCSI per caricare gli AUTOLD.

6. **Pannello e display, prima parte** (2026-11-26): l'interfaccia del firmware funziona. Lo schermo mostra la
   pagina principale del modo Pattern; i tasti SONG, PATTERN e UTILITY cambiano modo e pagina come sulla macchina
   (UTIL "System 1/4": MASTER TUNE, FOOT SWITCH, PATTERN QUANTIZE, MEMORY PROTECT). Fatto:
   - **Idle con `sleep`**: da circa 1x a 8x il tempo reale (con l'automounter che interroga la SCSI scende a ~1,1x).
   - **Matrice tasti**: riga one-hot scritta a 0x14180000, colonne lette a 0x18100000, **1 = premuto** (lo stub
     precedente leggeva 0xFF: per il firmware erano tutti premuti). 88 posizioni come porte MAME con i nomi del
     firmware; tasti predefiniti (F1-F12 sono riservati a MAME, Home/Fine mancano sui Mac): pad 1-8 = 1-8,
     9-16 = Q-I, sezioni A-J = A-L e ;, F1-F4 = Z X C V, PATTERN/PATT CH/SONG/UTILITY = B N M ,, EDIT/JOB/STORE =
     O P [, PLAY = spazio, STOP = Invio, REC = \, < = freccia su, << >> = frecce sinistra/destra, EXIT = Backspace,
     SHIFT = Maiusc sinistro, OCT -/+ = - e =.
   - **LED**: uscite MAME `led_XX` (codice = parola*16 + bit, letti dal buffer di refresh 0x8C5068DE) e `digit0-3`
     (7 segmenti). Correzione al repo esterno: 0x14100000 e' la **selezione della riga** (one-hot, attiva bassa,
     10 righe) e 0x14140000 sono i **dati** (refresh 8c03c304), non il contrario. Manca ancora un layout grafico.
   - **Porte MIDI SCIF1/SCIF2** (0x04000140/150, interrupt 0x8A0/0x8E0 e 0x920/0x960): senza l'interrupt di
     trasmissione il task DETG (priorita' 3) restava in attesa attiva di spazio nel buffer MIDI e bloccava tutti i
     task sotto di lui, compreso il display. I byte trasmessi sono raccolti (log LOG_MIDI), non ancora su una porta.
   - **SWP30B, solo quanto serve all'avvio**: registri memorizzati; motore d'accesso alla memoria d'onda "B" (ctrl
     0x04-0x0B: indirizzo e conteggio in parole da 32 bit, 0x5000 scrittura, 0x9000 lettura a raffica, dato
     consolidato sulla meta' bassa) con memoria sparsa; contatore libero ctrl 0x19 (0x61E, usato per le pause,
     44,1 kHz assunti); ctrl 0x41 (0x101E, bit di occupato, letto 0). Il test della memoria campioni scrive a
     0x1000000/0xF00000 e rilegge 0x1000000/0x1000400. Seconda finestra 0x14040000 (motore "A"): registri
     memorizzati, trasferimenti completati subito (posizione 0x33C/0x33E letta 0xFFFF). Lo SWP30 di MAME non e'
     usato: gli manca la lettura 0x9000 e richiede la tabella interna `sin-table.bin`.
   - **`trapa #29`**: seconda interfaccia di servizio, codici 0x80xx (0x8009 display, 0x8004/05/10/12 Test Program,
     0x8030/38/39/3A LSM, 0x800C), probabilmente servizi residenti nel kernel; per ora risposta "fatto".
   - Diagnostica: con `-verbose`, all'uscita lo stato di ogni task (attesa, oggetto, PC, PR) e dei flag.
   - Prova automatica dei tasti: script Lua con `-autoboot_script` (porte `:ROWn`, campi col nome del tasto).

7. **Velocita'** (2026-11-26): misurata con `sample` di macOS e con statistiche del kernel (`-verbose`).
   - **Clock delle periferiche sbagliato in MAME**: il core SH ricava Pphi da `set_sh4_clock()`, non dal clock del
     device; senza, usa i valori SH-4 (Pphi 50 MHz) e TMU0/1/2 davano 2494/2394/249 interrupt al secondo invece di
     1000/960/100 (il sequencer e il tick del kernel andavano 2,5 volte troppo veloci). Ora `set_sh4_clock(80 MHz)`:
     997/957/100. Lo stesso difetto c'e' nel driver PSR-2000 di MAME.
   - Il firmware non lascia mai la CPU ferma: il task IDLE (priorita' 11) sveglia SEQR in continuo (~260.000
     `wup_tsk`/`set_flg`/`wai_flg`/`tslp_tsk` al secondo). E' il comportamento della macchina; ogni giro costa due
     cambi di contesto del kernel sostitutivo.
   - Kernel piu' veloce: registri letti/scritti direttamente nel blocco di stato del core (`m_sh2_state`, pubblico)
     invece di `state_int`; timeout controllati solo quando scade il primo; statistiche solo con `-verbose`.
   - Risultato: senza limitatore da ~113% a ~130%; con il limitatore tempo reale (~99-100%, prima 86-91%). L'82%
     del tempo e' ora nel codice SH emulato (il firmware stesso): ulteriori guadagni dipendono dal DRC di MAME.

8. **Encoder, manopole e pannello grafico** (2026-11-26):
   - **Encoder** (Knob 1-4 sotto l'LCD): il CPLD presenta su PTF un impulso per scatto (bit 7-n) e la direzione
     (bit 3-n, 1 = su); il firmware (8c05ad66, 8c05bed2, ~34 letture/s) conta +1/-1 e azzera il latch con un impulso
     su PEDR bit 0. Il lettore del repo esterno (8c05bda0) e' solo del Test Program. Verificato: SONG, JUMP, MEAS, BPM
     e STYLE cambiano nel verso giusto.
   - **Display completo**: il firmware mostra insieme il livello testo (0x0A00, glifi nella CG RAM 0xF000) e quello
     grafico (0x0000) in EX-OR; il SED1330 di MAME ne disegna uno solo, quindi i numeri e i testi piccoli mancavano.
     La composizione ora e' nel driver.
   - **Manopole**: mux scelto da PCDR bit 7-6 (lo stub MAME della porta C non rileggeva il valore: gestito nel
     driver). Mappa ricavata nell'emulatore dai CC MIDI di fabbrica e dall'LCD (commento in `rs7000.cpp`): ch1 mandate
     (DRY/VARI 94, DELAY/CHO 93, REVERB 91), ch2 TRACK VOL 7 / LFO SPEED 76 / LFO DEPTH 16, ch3 ATTACK 73 / DECAY 75 /
     SUSTAIN 18, ch4 RELEASE 72 / PITCH BEND / PORTAMENTO 5, ch5 CUTOFF 74 / RESONANCE 71 / ENV DEPTH 19, ch6 Control
     Knob 1-3, slot 7 Control Knob 4; ch0 (slot 0, 8, 16) BEAT STRETCH / CLOCK SHIFT / SWING per esclusione, da
     verificare. Il firmware trasmette sempre MIDI clock (F8) e active sensing (FE).
   - **Pannello grafico** `mame_driver/artwork/rs7000/default.lay` (generato da `scripts/make_layout.py`, collegato in
     `MAME/artwork/rs7000`). **Rifatto il 2026-11-27 come la macchina vera**: posizioni lette dal disegno
     vettoriale del pannello nell'Owner's Manual (p.12 parte alta, p.16 parte bassa, riportata in scala 1,112), con
     tutti i riquadri, le barre nere, le scritte, la legenda dei sottomodi, la finestra dell'LCD con le scale. Tutti gli
     77 tasti della matrice piu' EFFECT ON/OFF sono cliccabili, tutti i 68 LED e il display BPM si accendono, le 22 manopole
     mostrano l'indice nella posizione corrente (elemento animato, stato 0-255), gli encoder girano.
     Comandi: **rotella / due dita sul trackpad** oppure **trascinamento verticale** su manopole, encoder e selettore;
     clic sui nomi del selettore MASTER EFFECT; SHIFT anche col Maiusc sinistro. MASTER VOLUME regola il volume di
     MAME; REC VOLUME gira ma non fa nulla (ingresso analogico). PAD 1/2 sono disegnati ma non collegati (ingresso
     non ancora emulato). Lo script del layout scrive sulla porta di servizio 0x1C000010 del driver (tipo 4 =
     posizione del selettore).
   - **Selettore MASTER EFFECT e EFFECT ON/OFF** (2026-11-27): il selettore e' un commutatore a 8 posizioni sulla
     riga 9 della matrice (0x48 ISOLATION ... 0x4F SLICE), sempre un contatto chiuso: il driver lo tiene in
     `m_effsel` (uscita `effsel`), non piu' come 8 tasti. EFFECT ON/OFF (codice 0x58) e' sul bit 0 di PDDR
     (lettura 8c05bc2c), attivo alto: verificato, ogni pressione accende/spegne il LED EFFECT (PCDR bit 5, attivo basso: led_on 8c03c840 lo azzera).
     Tastiera: E. La posizione del selettore all'avvio e' ISOLATION (non viene ricordata tra una sessione e l'altra).
   - **Patch locale a MAME** (`mame_driver/mame-local.patch`, da riapplicare con `git apply` dopo un aggiornamento):
     in gioco MAME scartava gli eventi della rotella; ora li passa alla vista del layout
     (`layout_view::set_wheel_moved_callback`, anche in Lua). L'ingresso mouse di MAME (`-mouse`) non si puo' usare
     perche' cattura il puntatore.

9. **MIDI su porte vere** (2026-11-26): tre porte MAME, `-midiin` (MIDI IN -> SCIF1), `-midiout1` (SCIF1 ->
   MIDI OUT A), `-midiout2` (SCIF2 -> MIDI OUT B). MAME lavora a bit (31250 baud, 8N1): nel driver un ricevitore
   (fronte di start, campionamento a meta' bit) e un trasmettitore con coda per porta. `-midiin` accetta anche un
   file `.mid`/`.syx`; `-midiout` solo porte del sistema (`./rs7k -listmidi`). Verificato con un file `.mid`: le
   note entrano, il firmware le riceve (interrupt RXI 0x8A0) e le ritrasmette su MIDI OUT A con gli stessi tempi.
   Il firmware manda sempre MIDI clock e active sensing su OUT A. Per le porte vere sul Mac serve almeno il
   driver IAC attivo (Configurazione MIDI Audio) o un'interfaccia MIDI. Dopo aver aggiunto `#include` di nuovi
   device, rigenerare il build (`REGENIE=1`) e, se il link fallisce, cancellare `liboptional.a` del sottotarget.

   **Prova con il driver IAC** (2026-11-26, due bus: Bus 1 = uscita della RS7000, Bus 2 = ingresso, per evitare
   il giro chiuso dato che il firmware ritrasmette il MIDI IN): `scripts/midiprobe.swift` (CoreMIDI, `list`,
   `listen`, `send`). Clock 47-48/s (117-120 BPM) e active sensing continui a velocita' reale; PLAY/STOP danno
   FA/FC e poi i reset dei controller (B0-BF 40 00 / 42 00). 96 note inviate su Bus 2 tornano tutte su Bus 1
   (192 messaggi, nessun errore); in una prova precedente una velocity e' uscita 0x16 invece di 0x64 (1 su 208,
   non ripetuta). Visti anche buchi di ~0,7 s nel clock lato host (il clock emulato resta a 48/s: MAME rallenta e
   poi recupera) e, in due prove con caricamento da SmartMedia, nessun clock fino a ~85 s (non riprodotto).
   Con uno stile caricato e le frasi preset lette dalla ROM mancante il sequencer resta indietro: vedi l'opzione
   "Preset phrases" al passo 11.

10. **Velocita' con la finestra** (2026-11-26): misure senza limitatore, prima: ~123% senza finestra, ~103% con.
   Il disegno non era la causa (provati backend video accel/bgfx, frameskip, refresh a 30 Hz, accesso diretto alla
   RAM dell'LCD: nessun guadagno; accorciare il timeout SCSI peggiora, perche' l'automounter riscansiona prima).
   La causa e' il ping-pong del task IDLE (seq_TaskIdleCtrl, priorita' 11) che sveglia SEQR ~130.000 volte al
   secondo. **Opzione "Idle task speedup"** (Machine Configuration, attiva di default): dopo ogni `wup_tsk` di SEQR
   il task IDLE aspetta un tick. Verificato identico con e senza: MIDI clock (48/s a 120 BPM), PLAY (MEAS 002 a
   14 s, 004 a 18 s), schermate dei test di tasti ed encoder. Risultato: **~850% senza finestra, ~270% con la
   finestra**; servizi del kernel da ~270.000 a ~4.600 al secondo. Diagnostica nuova con `-verbose`: frequenza del
   MIDI clock in uscita ogni 2 secondi.

11. **SmartMedia, caricamento e salvataggio** (2026-11-26): il firmware monta una scheda, elenca i file, carica
   stili `.R2A` con i campioni `.R3A` e salva `.R2P`/`.R3P`.
   - **Hardware** (driver 8c122a38-8c130b90, task SMD): dati 0xB8080000; latch di controllo 0xB80C0000 in sola
     scrittura (bit 0 scheda selezionata, 2 ALE, 3 CLE, 5 alimentazione; il bit 4 viene azzerato prima
     dell'accensione); su PCDR bit 1 = scrivibile (0 = bollino di protezione; 8c130ec0 lo legge 8 volte a 50 ms),
     bit 2 = occupato, bit 3 = scheda inserita. La scheda e' una NAND da 32 MB (ID EC 75, pagine 512+16, 32 pagine
     per blocco, `SAMSUNG_K9F5608U0B` di MAME) tenuta come NVRAM in `MAME/nvram/rs7000/smartmedia`. Opzioni
     "SmartMedia card" e "SmartMedia write protect" in Machine Configuration.
   - **Formato** come da SSFDC, verificato sul firmware: firma CIS di 10 byte (`0x803942dc`), ECC Toshiba (tabella
     `0x803941dc` identica a quella calcolata, routine 8c12f954; prima meta' di pagina nei byte 14/13/15 dello spare,
     seconda nei 9/8/10), numero di blocco logico nei byte 6-7 e 11-12 con parita' pari, zone da 1024/1000 blocchi;
     spazio logico CHS 500/8/16 (8c123060), MBR, FAT12 dal settore 35. All'inserimento il firmware legge ID e
     spare dei 1023 blocchi della zona 0, poi MBR, settore di avvio, FAT e root.
   - **`scripts/smartmedia.py`**: `crea` (immagine con i file nella root), `ls`, `estrai`, `controlla` (ECC,
     indirizzi, mappa). Le pagine scritte dal firmware passano il controllo: ECC e indirizzi coincidono.
   - **Memoria campioni**: il caricatore (8c1859d4) scrive parole su 0xB404061C/E e attende lo stato 0xB40407FE
     (bit 13/9 FIFO piena, bit 12/8 trasferimento finito): il driver risponde 0x1100. Il salvataggio rilegge la
     memoria d'onda con il **DMAC** (canale 0, CHCR 0x4448, sorgente 0xB404063C) e aspetta l'interrupt DEI0: il DMAC
     di MAME copia, ma il suo INTC per SH3 non da' priorita' a DEI (IPRE ignorato), quindi DEI0-3 sono sorgenti
     virtuali del driver (CHCR IE e TE).
   - **Verificato**: pagina LOAD (tipo ALL) elenca i file; 01BIGBT4.R2A + .R3A si carica ("BIG BEAT 4 audio",
     112 BPM, sezione A di 8 misure, come `r2a.py`); senza il suo `.R3A` il firmware risponde "Illegal File". SAVE
     PATT scrive BIG_BEAT.R2P (31264 byte) e .R3P: lo stile coincide con quello dell'R2A tranne 4 byte a +0x20 di
     ogni blocco e alcuni campi sparsi; i campioni del .R3P sono a zero perche' la memoria d'onda non e' conservata.
   - **Frasi preset senza ROM stili**: le frasi preset vengono dalla ROM IC093 (manca, e MAME non la lascia
     uniforme). Senza rimedio, con PLAY il sequencer stampa "[SEQ] play_event(): Illegal Seq Event! 0xff" per ogni
     evento preset (60.000 righe in 13 s), resta indietro e non prende STOP. Riempire la ROM di 0xF2 non basta (le
     tabelle diventano numeri FCB illegali). Opzione **"Preset phrases (style ROM not dumped)" = "Empty tracks"**
     (predefinita): nell'avvio di traccia 8c0ea2d4, copiato in RAM, il test "byte alto == 0xFE" diventa "byte alto
     != 0xF8" (3 parole: `mov #-8,r0`, `exts.b r4,r1`, `bf/s`), quindi ogni traccia senza frase utente e' vuota.
     Verificato su IAC: nessun errore, START/STOP presi, la frase U001 di 01BIGBT4 (traccia 16) esce a tempo con
     note e velocity del file (tick 963/2880/7690/13436 a 112 BPM = 1,075/3,214/8,58/15,00 s, misurati
     1,088/3,216/8,586/14,997). I modi Song/Chain non sono toccati.
     **Cambio di frase (2026-11-28)**: anche 8c0ea5e4 (cambio di frase della traccia, usato da Step Record e dalla
     pagina Patch) e la sua gemella 8c0ea704 leggevano le frasi preset dalla tabella in ROM (`*0x8c5265d0`, cancellata:
     0xFFFFFFFF), quindi il cursore di lettura 23 (`8c50ca28`) partiva da 0x1B e il lettore di eventi (8c08c3d8)
     scorreva l'area di boot (0xFF) fino alla stringa di versione a flash 0x20000, copiandola oltre il buffer
     dell'evento sullo stack di PMON. Effetto: in STEP, dopo ~15 note PMON tornava a 0x20202020 e tutto si fermava
     (display, tasti, suono). Con la stessa opzione i due salti "frase preset" (`bt` a 8c0ea668 e 8c0ea77c) vanno al
     ramo "traccia vuota". Verificato: 150 note in STEP, STOP, PLAY, STOP senza blocchi. Altri 16 punti leggono la
     stessa tabella (nomi e info delle frasi preset) e non sono toccati.
   - **Limiti**: (risolto ai passi 12 e 17: la memoria d'onda e' conservata e riletta, i campioni salvati sono
     quelli veri.)
   - Prove automatiche: `scripts/rs7k_seq.lua` (tasti, encoder, schermate, campionamento del PC) con
     `-autoboot_script`. Sulla pagina LOAD i tasti F sono in ordine inverso rispetto al SAVE (OK a destra, F4).

12. **Suono** (2026-11-26): lo SWP30 di MAME (`sound/swp30`) e' collegato al driver e suona. Serve la sua tabella
   interna `sin-table.bin` (CRC 4305f63c, usata solo dagli LFO del MEG) in `MAME/roms/rs7000/` (non nel repository).
   - Registri 0x14000000-0x14001FFF al device; restano del driver il motore d'accesso "B" (ctrl 0x04-0x0B, con la
     lettura a raffica 0x9000 che il device non ha), il contatore ctrl 0x19 (0x61E) e il bit di occupato ctrl 0x41
     (0x101E). Niente piu' mirror 0x3E000 sulla finestra (non visti accessi). Memoria d'onda dello SWP30 = la memoria
     sparsa del driver (32M parole da 32 bit, pagine da 64K).
   - **Caricamento campioni, motore "A"** (8c1859d0): modo 0x204 (1 = canale 1, 2 = canale 2, 3 = entrambi
     alternati), indirizzo 0x23C/0x23E o 0x27C/0x27E **in unita' da 16 bit dall'inizio della RAM campioni**, dimensione
     in parole da 32 bit 0x25C/0x25E o 0x29C/0x29E, 0x206 = 0x100 avvio / 0 fine, campioni a 16 bit nella FIFO
     0x61C/0x61E. La RAM campioni per lo SWP30 parte dalla parola **0x1000000** (verificato: il primo campione di
     01BIGBT4.R3A, caricato a 0, va in key-on a 0x1000000; il successivo a 0xD8 dopo 0x6C parole). Due campioni per
     parola, prima la meta' bassa (come legge lo SWP30).
   - **Verificato**: 01BIGBT4 caricato dalla SmartMedia, PATTERN, PLAY: le tracce di campioni suonano (audio vero,
     correlazione tra campioni vicini 0,92-0,99, nessun clipping), con pause dove le tracce usano voci preset (ROM
     d'onda IC065/IC068 mancante: restano mute). Velocita' senza finestra ~540% (prima ~850%).
   - Traccia dei key-on con `LOG_WAVE` in `KLOG_MASK` (slot, indirizzo, start, loop, pitch) e degli upload "A".
   - Da fare: voci preset (una ROM d'onda virtuale da `vrom/` richiederebbe le tabelle delle forme d'onda del
     firmware), controllo di volumi ed effetti. (Rilettura per il salvataggio: fatta al passo 17.)

13. **Voci preset dalla ROM virtuale `vrom/`** (2026-11-26): i kit di batteria preset suonano con i campioni di vrom.
   - **Tabelle del firmware** (la ROM d'onda serve solo per i campioni: tutti i parametri sono nella flash):
     - kit: banco 126 programma p -> indice `T[p-1]`, tabella di 63 byte a **0x803882A6** (8c0c4c10, 8c0cfbe0);
       banco 127 (StandKit) -> 0; banco 64 = kit utente. Tabella dei banchi di voci **0x802DD570** (8 byte: base,
       conteggio; voci tipo 1 da 0x166 byte, kit tipo 2 da 0xD26 byte, 8c147a56): voce 32 = kit, base
       **0x80200088**, 59 kit (0x3B).
     - kit = 0x66 byte d'intestazione + 96 tasti da 0x22 byte, tasto = nota - 12 (8c142f4e); byte 0 del tasto:
       bit 7 attivo, bit 6-5 tipo (0 = forma d'onda preset); +4 = numero della forma d'onda (8c1429d4).
     - voce normale: 0x8A byte + 2 elementi da 0x6E (bit 7 attivo, +2 numero della forma d'onda, 8c1444dc).
     - forma d'onda n < 0x3F0 -> indice u16 a **0x803272E0** + 2n -> elementi da 0x24 byte da **0x803156F4**
       (8c143590): +0 nota radice, +4 campioni prima del punto di loop, +8 loop, +0xC indirizzo in parole,
       +0x10 formato, +0x12/+0x13 note (bit 7 di +0x13 = ultimo), +0x14/+0x15 velocity, +0x23 bit 0 = coppia stereo.
     - registri di slot dello SWP30 visti al key-on: +0x2C indirizzo (bit 31-30 formato, 29-27 scala) = punto di
       loop, +0x24 start (bit 30 = senza loop, 24 bit bassi = campioni prima dell'indirizzo), +0x28 loop
       (bit 31 rovescio, 30-24 intonazione fine, 24 bit = lunghezza), +0x22 pitch (0x3C00 = 1:1 a 44,1 kHz).
   - **Coerenza con vrom**: con la tabella T, 50 kit danno lo stesso nome vrom per la stessa forma d'onda nel
     60-90% delle note (il resto sono nomi diversi della stessa forma d'onda nel CSV). Non tornano i kit di
     categoria BD/HH&Cy/SD/Tom/Perc2 (T = 0-4, kit con 62-73 tasti, mentre il CSV ne elenca 120-128): forse il
     firmware li costruisce altrove, da chiarire. SFX Kit1/2/3 hanno poca corrispondenza.
   - **`scripts/vrom_rs7k.py <PGM>`** -> `MAME/roms/rs7000/vrom.bin` (31 MB, campioni di terzi: non nel
     repository): per ogni forma d'onda dei kit il campione vrom scelto a maggioranza dalle coppie kit/nota;
     465 forme d'onda su 524, 456 indirizzi ROM, 362 campioni (mono, 16 bit, frequenza originale).
   - **Driver**: `vrom.bin` letto dal rompath; PCM nella zona ROM della memoria d'onda (parola 0, sotto
     0xF00000 del test di memoria). Al key-on (tap su ctrl 0x10) uno slot con indirizzo ROM presente nella tabella
     viene reindirizzato al campione: indirizzo, lunghezza, loop sui 64 campioni a zero che seguono, pitch naturale
     del campione (l'intonazione per tasto del firmware si perde). Inviluppo, filtro, volume e pan restano del
     firmware. Opzione "Virtual wave ROM" in Machine Configuration. Gli elementi di lunghezza 0 (silenzio) restano.
   - **Verificato**: pad in KEY-BRD sul pattern vuoto (16 tasti, 16 campioni diversi); stile di terzi HEUTMITT.R2P
     (solo frasi utente, kit 126:21/22/23/62) caricato dalla SmartMedia: 342 key-on su 648 nella ROM virtuale,
     audio continuo; i restanti sono campioni utente o tre forme d'onda di voci melodiche (546, 13 = ciclo
     d'oscillatore in loop, 606). Velocita' ~450% senza finestra.
   - SmartMedia ricreata con 01BIGBT4, 03MINML2, 10MADHOP, AUTOLD_1/2 (con i loro .R3A), HEUTMITT e PROG-TEC
     (con .R3P). Nella pagina LOAD il tipo predefinito e' PATT; Knob 1 (E0) sceglie il file.
   - Da fare: voci melodiche (le 16 voci di vrom sono SFX/percussioni; la corrispondenza banco LSB -> voce non
     torna ancora), forme d'onda d'oscillatore sintetizzate, intonazione relativa per tasto, kit di categoria.

14. **ROM vere dai dump della console** (2026-11-27): il dumper di sneak-thief
   (https://github.com/sneak-thief/Motif-RS7000_ROM_dumper, MIT, provato su una RS7000 vera con OS 1.22) legge la
   macchina dalla console seriale SCI0 (connettore **CN23**, non montato: pin 2 TXD0, 3 RXD0, 4 GND; R148/R149 da
   ponticellare; adattatore USB-seriale a **3,3 V**, 38400 baud) con i soli comandi `db` (memoria) e `wd` (onde).
   `mem` da' `cs0_flash_00000000.bin` (6 MB nell'ordine della CPU = IC037 + IC079 + IC093, 2-3 ore), `wave` da'
   `wave_words_lo_hi.bin` (0x400000 parole SWP30 da 32 bit big-endian, 16 MB, 5-6 ore). L'autore non distribuisce i dump.
   - **`scripts/dump2mame.py DUMPDIR [OUTDIR] [--pgm 0532OS_.PGM] [--swap-halves]`** scrive in `MAME/roms/rs7000/`:
     `rs7000_ic093.bin` (ROM stili), `rs7000_ic065.bin` (bit 15-0) e `rs7000_ic068.bin` (bit 31-16) a parole 16 bit
     little-endian, e `rs7000_kernel.bin` (0x000000-0x01FFFF, solo per studio). Con `--pgm` confronta il resto della
     flash con l'OS. L'ordine delle meta' della parola d'onda e' un'ipotesi del dumper: `--swap-halves` le scambia.
   - **Driver**: guarda se i file ci sono (MAME, se manca un file NO_DUMP, lascia dati indefiniti nella regione).
     Con `rs7000_ic093.bin` le frasi preset si leggono dalla ROM (la modifica "Empty tracks" non si applica); senza,
     l'area resta a 0xFF. Con IC065 e IC068 le parole d'onda 0-0x3FFFFF vengono dai file, letti direttamente (non
     dalla regione "swp30") e la ROM virtuale non si carica. Il kernel vero non si usa: resta il nostro.
   - Provato con dump finti (stili a schema noto, onde con valori noti ogni 4096 parole): rilevamento, valori letti
     dal driver e avvio fino alla console in entrambi i casi. Non provato con dump veri (non ne abbiamo).

15. **Master Effect LO-FI** (2026-11-27): con LO-FI acceso l'uscita era zero esatto (con DRC e senza). Il programma
   MEG che il firmware carica (passi 0xC0-0x11F) usa due bit che MAME non conosceva (solo questo effetto, gli
   altri programmi non li hanno):
   - **bit 0x20** = memorizza il risultato `p` come "flag" (sui confronti `contatore - N`, `x - soglia`, `x + soglia`);
   - **bit 0x3F** = **salto condizionale in avanti**: niente calcolo di `p`; destinazione nei bit 0x10-0x18;
     condizione: con 0x1B si salta se il segno del flag e' uguale a 0x1A (1 = negativo), senza 0x1B si salta se c'e'
     0x19 (codici visti: 0C = se negativo, 08 = se non negativo, 02 = sempre). Le istruzioni saltate non fanno nulla
     (le scritture gia' in pipeline arrivano lo stesso).
   Senza i salti il limitatore scriveva sempre la soglia in r01 -> DC -> filtrata a zero. Ricavato dalla struttura del
   programma (sample&hold con contatore r60, limitatore di pendenza su r01/r02, con destinazioni d9->dd, e5->e8,
   e7->ec, ea->ec, ee->f1, f0/f3->f5); la codifica delle condizioni e' dedotta, non documentata. Implementato in
   `CPU/swp30.cpp` (interprete, DRC con scritture ritardate protette solo se il programma ha salti, disassemblatore).
   **Verificato**: in MAME l'uscita con LO-FI non e' piu' zero (DRC e interprete danno lo stesso livello); una
   simulazione Python del programma scaricato (sinusoide in ingresso) da' -9 dB a 440 Hz e -37 dB a 6 kHz.
   Non confrontato con una macchina vera. Prova: `scripts/rs7k_seq.lua` con l'azione `S<n>` (selettore MASTER
   EFFECT, 6 = LO-FI) e `EFFECT ON/OFF`.
16. **Scheda AIEB2** (2026-11-27): opzione I/O (6 uscite ASSIGNABLE OUT, DIGITAL/OPTICAL IN e OUT) su CN16.
   Fonti: service manual AIEB2 e datasheet in `YAMAHA_AIEB2_SM/` (non redistribuire), service manual RS7000 (test
   10-11 e 16-17), Owner's Manual p.20 e 110 (OUTPUT SEL). Dal firmware:
   - **Interfaccia CPU**: un solo latch a 8 bit in scrittura a `0xB8140000` (/CS6 slot 5) e due ingressi su PGDR.
     Latch: bit 0 clock seriale (impulso 1->0, `8c114f70`), bit 4 dato (LSB prima), bit 1 = carico del DIR2 (a 0 il
     DIR2 manda 32 bit di stato su **PGDR bit 3**, `8c11509c`), bit 2 basso = parola di 25 bit alla GAW (`8c114cfe`,
     campi presi dalla SRAM `0x18000028-2B` e impacchettati da `8c0fc216`: 1 bit da 0x2B, 4 x 3 bit da 0x2A,
     4 x 2 bit da 0x29, 4 x 1 bit da 0x28), bit 2 e 3 bassi = parole di 6 o 34 bit al lato trasmissione
     (`8c114f9a`, DIT2/SRC [?]), bit 5 = prova di presenza: la scheda lo rimanda **invertito su PGDR bit 2**.
   - **Rilevamento** (`8c114d98`, chiamato all'avvio da `8c010178` con argomento 0): scrive bit 5 = 1 e poi 0, legge
     PGDR bit 2; risultato 3 (0 poi 1) = presente, altrimenti -40000. La console stampa "AIEB1 exist" o
     "AIEB1 is not exist". Nessuna firma da leggere: la parola "RMSX" (0x524D5358) che il firmware manda e' il nome
     in codice del firmware ("Welcome to the RMSx console world"), scritta al trasmettitore insieme a 0x504.
   - Il tone generator tiene un suo flag (`8c0ac6cc` -> `0x8C517963`) che allarga i range di alcuni parametri
     (es. sorgente di campionamento DIGITAL/OPTICAL, `8c0ac254`).
   - **Audio**: OUTPUT SEL della traccia sceglie una riga della tabella di rotte del mixer SWP30 a `802dd9b6`
     (codici di uscita `802dd970`: 00 L&R, 08/09/0A AS1&2/3&4/5&6, 40-45 AS1-AS6). Misurato in MAME: AS1&2 =
     uscita 9 del mixer, che rientra come MEG m22/m23 e va su **MELO 4**; AS3&4 = **MELO 5**; AS5&6 = **MELO 6**; le
     uscite mono usano un lato della coppia (AS1 = sinistro di MELO 4). **MELO 7** porta il mix stereo (identico al
     DAC, con effetti master): usato per DIGITAL/OPTICAL OUT. Le uscite AS non hanno Master EQ/Effect, come dice il
     manuale.
   Nel driver: opzione "AIEB2 I/O expansion board" (default Installed), latch e PGDR, registro dei frame seriali
   (`LOG_AIEB`, con `-verbose`), altoparlante `aieb` a 8 canali (AS1-AS6, DIGITAL L/R) mappato solo su richiesta
   dall'OSD (scheda audio multicanale; con `-wavwrite` finiscono nel WAV dopo i 2 canali principali). MAME scala le
   MELO 32 volte sotto i DAC: guadagno 32 sulle rotte. **Verificato** con `01BIGBT4` (section A, solo traccia 16):
   L&R -> DIGITAL uguale al principale; AS1&2, AS3&4, AS5&6 e AS5 escono solo sui jack giusti; senza scheda il
   firmware stampa "is not exist" e le uscite sono mute.
   Mancano [?]: il livello della GAW (0/+6/+12/+18 dB, probabilmente i campi da 0x29: UTILITY "AS1&2 OUT LEVEL" e
   "STEREO OUT LEVEL") non e' applicato; DIGITAL/OPTICAL IN e' sempre muto (stato del DIR2 letto come 0); i test 16-17
   del Test Program (anello DIT->DIR) non sono emulati.

17. **Campionamento** (2026-11-27): SAMPLING (tasto STANDBY/START/STOP) registra dall'ingresso A/D, i campioni
   suonano e si salvano sulla SmartMedia. Fonti: block diagram del service manual (p.15: l'ADC PCM1800 entra solo
   in **MELI0** dello SWP30B; l'**SSI** IC057 SLA512TH, finestra `0x14040000`, sta tra SWP30B, DAC e DRAM d'onda),
   firmware 8c185c10/8c185d34 (avvio), 8c185ea4 (stato), 8c185f48 (stop), 8c173452/8c17359c/8c17398e (pagina).
   - **Registratore dell'SSI**: 0x204 bit 1-0 = 0 canale A, 1 canale B, 2 entrambi (stereo, B subito dopo A);
     inizio 0x33C/0x33E (A) e 0x37C/0x37E (B) in unita' da 16 bit nella RAM campioni (come l'upload: parola SWP30
     0x1000000 + meta'), lunghezza 0x35C/0x35E e 0x39C/0x39E in parole da 32 bit; 0x206 bit 0 = registra, bit 1 =
     circolare (pre-registrazione prima del trigger: il firmware guarda la posizione che torna indietro); senza
     bit 1 il canale si ferma alla fine. Riletti, 0x33C/0x37C danno la **posizione corrente** (prima il driver
     rispondeva sempre 0xFFFF). 0x3E0/0x3E2/0x3E4 = livelli d'ingresso, il firmware ne prende il valore assoluto:
     qui picco con segno dall'ultima lettura (3E4 = media L/R, non usato dalla pagina). La scala che fa scattare
     il trigger e' `picco a 16 bit >> 8` (livello 64 = -6 dB: con 16000 non scattava, con 30000 si').
   - **Ingresso del registratore = MELO port 0** dello SWP30B, rimandato su **MELI port 4** (MELI8/9): in attesa il
     firmware instrada MELI0/1 -> MELO0 e ascolta MELI8/9 -> MEG m2e/m2f (monitor). Il primo canale dell'SSI (A,
     0x3E0, MELI8) e' lo slot "destro" del port nello swp30 di MAME: con gli slot in ordine il monitor, i meter L/R
     e il campione stereo riprodotto uscivano tutti a specchio.
   - **Motore di lettura** (8c185770, e 8c0fd6xx col DMAC usato da SAVE): canale 1 0x2BC/0x2BE + 0x2DC/0x2DE,
     canale 2 0x2FC/0x2FE + 0x31C/0x31E, avvio 0x206 = 0x1000, dati dalle FIFO 0x63C/0x63E. I bit 13-12 di 0x204
     (00 / 10 / 11 = canale 1 / uno / entrambi) **non** scelgono ROM o RAM come ipotizza `reference/08-hardware.md`
     5.2: SAVE usa 00 sulla RAM campioni.
   - **Calibrazione** 8c172ee4: suona l'onda 0 della ROM (tabelle 0x803156F4/0x803272E0), registra il canale A, lo
     rilegge col motore B e se e' tutto zero imposta `0x8C5B6870` = 1, che scambia i canali in tutta la pagina.
     Nelle prove resta 0.
   - **SWP30** (`CPU/swp30.*`): aggancio per campione `set_melo_hook` (MELO dopo il mixer, piu' `meli_ext` sommato
     agli ingressi MELI) usato dal driver per l'SSI e per l'ingresso di prova.
   - **Ingresso A/D**: dispositivo `MICROPHONE` di MAME ("adin", 2 canali) su MELI0/1, collegato dall'OSD a un
     ingresso audio del Mac (CoreAudio lo supporta; scelta nel menu Audio di MAME, non provato dal vivo). Per le
     prove `RS7K_ADC_WAV=file.wav` (PCM 16/24 bit, mono o stereo, qualsiasi frequenza, in loop dall'avvio) si somma
     all'ingresso. Il guadagno MIC/LINE e REC VOLUME sono analogici: non emulati.
   - **Verificato** (stile BRK TRANCE, pagina Sampling Setup KIT / 44.1K / A/D INPUT / STEREO, trigger LEVEL 64):
     meter in attesa, "Waiting For Trigger" -> "RECORDING" quando il tono supera la soglia, forma d'onda disegnata
     dal firmware (raffiche da 0,5 s); con un tono a 440 Hz solo a sinistra: monitor in attesa a sinistra, il
     campione (tasto C3 = tasto 6 in KEY-BRD) suona a sinistra (`-wavwrite`); SAVE PATT scrive `BRK_TRAN.R3P` con
     un kit nuovo (tasto 60, stereo, 136116 frame = 3,1 s): il record con pan 1 contiene il tono (ampiezza 29999 su
     30000), l'altro e' muto. `r3a.py` ora accetta i pan 1/127 dei campioni nuovi.
   - Prova: `RS7K_ADC_WAV=tono.wav RS7K_SEQ="18:STANDBY,21:F4,24:STANDBY,27:STANDBY,29:SAVE,31:F1,33:F1,90:exit"`
     con `scripts/rs7k_seq.lua` (azioni nuove `mix` = rotte del mixer e registri dell'SSI, `m<hex>` = memoria).
     Salvare con uno stile che ha gia' 4 MB di campioni richiede circa un minuto emulato.
   - Mancano [?]: DIGITAL/OPTICAL IN della AIEB2 (sorgente di campionamento con la scheda) e RESAMPLING non provati
     (il percorso nel mixer dovrebbe essere lo stesso: MELO port 0); i tipi KIT+NOTE e SLICE+SEQ e il Sample Edit
     non provati; tempi del trigger e scala esatta dei livelli non confrontati con una macchina.

18. **SCSI: disco rigido e CD-ROM** (2026-11-28): LOAD, SAVE e FORMAT su un disco SCSI, LOAD da CD-ROM. Fonti:
   manuale tecnico Epson S1R72104 MF1529-01 (`Datasheet/DSA00630339.pdf`) e il driver del firmware
   (8c1011ec-8c1025b0, transazione 8c117820, gestore IRQ1 8c101454, automounter AMTR 8c10aa9e).
   - **Controller** `s1r72104_device` nel driver (prima: stub con bus vuoto), initiator su un bus `nscsi` di MAME:
     RS7000 sull'ID 6 (SELF ID di fabbrica), **disco rigido sull'ID 5** (MOUNT ID di fabbrica, `-hard immagine`,
     grezza o CHD, letta e scritta), **CD-ROM sull'ID 4** (`-cdrom file.iso|.cue|.chd`); gli altri ID liberi
     (`-scsi:N dispositivo`, menu Slot Devices). Comandi del chip: selezioni 09/0A/0B (arbitraggio, timeout da
     SELTIME x 2^15 x 50 ns), 12-1A (comando, dati DMA e non-DMA, stato, messaggi), Abort, Assert_RST/ATN,
     Negate_ACK; il modo target (SCSI Comm. con il PC) no: Wait_Selection resta in attesa fino ad Abort.
   - Il firmware comanda il chip "a mano": legge le fasi da SCSICTL (MSG/IO/CD) e mette i byte di comando e
     messaggio nella FIFO. Tre comportamenti necessari, non scritti nel manuale del chip:
     1. dopo l'**ultimo byte di un comando ACK resta asserito** (il firmware lo aspetta a 8c101f0e dopo la fase
        comando e chiama sempre Negate_ACK, 0x11, dopo ogni fase); un comando di trasferimento lo rilascia;
     2. l'interrupt **BUS FREE** (SCSIINT1 bit 3) anche fuori da un comando, quando il target libera il bus dopo
        COMMAND COMPLETE: l'ISR mette 8c546bd8 = 1 e 8c117820 chiude la transazione; senza, ogni transazione
        finiva con -586 e i dispositivi venivano scartati (tabella vuota con il comando `vs` della console);
     3. l'interrupt deve arrivare **subito**: il firmware guarda il flag appena vede il bus libero. IRQ1 va quindi
        anche alla linea IRL1 dell'INTC di MAME, solo per entrare nel kernel (l'ingresso abbassa la linea e il
        gestore parte come sorgente virtuale, sopra la maschera corrente).
   - **Correzione al kernel (passo 3)**: main partiva con la maschera interrupt a 15 ("finche' main li abilita"),
     ma "enable interrupts" del firmware programma solo gli IPR (una sorgente a priorita' 0 non interrompe): main
     si aspetta la maschera a 0. Con 15 la scansione del bus fatta da main non vedeva mai IRQ1 in tempo. Ora SR =
     0x40000000 all'avvio; avvio, console, SmartMedia e velocita' invariati.
   - **Dati**: comandi, messaggi e letture brevi in PIO (FIFO, NDMASIZE <= 255: INQUIRY, READ CAPACITY, settore
     0); i trasferimenti lunghi col **DMAC a richiesta esterna** (canale 0, CHCR RS = 0000, 0x4048 lettura /
     0x21049 scrittura, parole da 16 bit) sulla porta PDMA `0xB41C0000` (CONFIG0 0xAC: porta slave, SWAP = primo
     byte su PD15-8; in 8 bit, PCTR bit 5, la porta e' `0x90000000`). Il DMAC di MAME non fa la richiesta esterna:
     il driver sposta le parole quando il chip le ha (callback drq) e mette TE. Con la memoria d'onda come
     sorgente o destinazione (0xB404xxxx) i campioni vanno direttamente fra disco e SWP30.
   - **Formato del disco**: quello della FORMAT LOGICAL della macchina (provata su immagini da 30, 100 e 500 MB):
     MBR, partizione FAT16 tipo 06 dal settore 63 non attiva, OEM "EMI-DOS", 512 voci di root, cluster da 32
     settori (64 oltre 16384 cluster). Un disco FAT16 fatto con cluster da 4 settori non si monta (resta
     "********"). Prima della formattazione il firmware manda MODE SELECT (15), MODE SENSE (1A) e un comando 06
     (vendor, il disco di MAME risponde CHECK CONDITION e la formattazione va avanti).
     `scripts/scsidisk.py crea|ls|estrai` fa e legge queste immagini.
   - **Uso**: il disco va montato dalla pagina SCSI Setup (LOAD x3: MOUNT ID con la Knob 1, F1); l'automounter
     altrimenti sceglie il primo ID che risponde (con il CD vuoto sull'ID 4 sceglie quello: la pagina LOAD mostra
     "4:CDU-76"). `scripts/rs7k.sh disco FILE...` mette i file su `MAME/scsi/disco.hd` (usato a ogni avvio),
     `rs7k.sh cd ISO|CARTELLA` avvia con un CD.
   - **Verificato**: LOAD ALL di 01BIGBT4.R2A + .R3A dal disco ("BIG BEAT 4 audio", 112 BPM, sezione A di 8
     misure, 340 READ(10) via DMA); SAVE PATT sul disco scrive BIG_BEAT.R2P (31264 byte, come sulla SmartMedia)
     e BIG_BEAT.R3P **identico byte per byte** al .R3A caricato (687 WRITE(10)); FORMAT LOGICAL su un'immagine
     vuota; LOAD ALL di 03MINML2 da un ISO sul CD-ROM ("MINIMAL 2 audio", 139 BPM come `r2a.py`). Velocita':
     60 s emulati in ~16 s con disco e CD, come prima.
   - Log: `LOG_SCSI` in `KLOG_MASK` (comandi del chip, byte di comando, stato e messaggio, fine dei DMA).
   - Mancano [?]: modo target e SCSI Comm. (TWE Wave Editor), riselezione, trasferimento sincrono (SYNCMODE
     ignorato: tutto asincrono), partizioni oltre la prima e dischi > 2 GB, cartelle create dalla macchina non
     provate; il significato del comando 06 della formattazione.

## Riferimenti per i passi 3-5 (repo yamaha-rs7000, `reference/02-os-architecture.md`)
- Codici `trapa #31` (uITRON 3.0) gia' nominati: cre_tsk -17, sta_tsk -23, ext_tsk -22, slp_tsk -38, wup_tsk -39,
  cre_flg -41, wai_flg -46, set_flg -48, cre_sem -49, sig_sem -55, def_int -65, loc_cpu -8, unl_cpu -7, dly_tsk 0xAB,
  get_tim 0xAC, cre_mpl 0x77 (via mov.w), ecc.
- 15 task creati da `create_task` `8c010D30` (ID 2-6, 9-13, 16, 20, 30-32, tutti priorita' 1), 14 avviati.
- **Trascrizione completa dell'avvio** sulla console SCI0 (da "[CNS] cns start!" a "CNS >"): e' il criterio di
  successo del passo 5. `cns_printf` = `8c016024`.
- Il kernel lascia a `0x8C01003E` (u16) il codice di avvio: 0 = normale, 1 = Test Program, 2 = Factory Set.
- TMU: ch0 1 ms (tick del kernel, gestore `8c0bba3e`), ch1 960 Hz (sequencer), ch2 10 ms; Pphi = 20 MHz.

## In sospeso fuori dal codice
- Trovare un proprietario disposto a usare il dumper (passo 14) e a passarci i dump per uso personale (gruppo FB).
- Programma della PSR-2000 (`x031420.ic206`, `x031520.ic205`) come possibile riferimento per il kernel.
