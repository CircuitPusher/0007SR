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
   (privilegiato, interrupt mascherati) e parte da `8c010040`. Stub SH a VBR+0x100/0x400/0x600 che scrivono su una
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
5. **Fatto con il passo 4** per la trasmissione (SCI0 -> stdout, righe `console:`); manca la ricezione per poter
   usare i comandi della console. Era: catturare la stampa (`8c016024` o SCI0 38400) su log. **Obiettivo della prima versione: prime righe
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
     `MAME/artwork/rs7000`): schermo, 4 encoder, 22 manopole con il valore, tasti cliccabili, LED e 7 segmenti.
     **Rotella / due dita sul trackpad** sopra un encoder o una manopola per girarla: lo script del layout scrive
     sulla porta di servizio 0x1C000010 del driver.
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
     1,088/3,216/8,586/14,997). Il cambio di frase durante il play (8c0ea5e4) e i modi Song/Chain non sono toccati.
   - **Limiti**: memoria d'onda (motore "A" 0xB40406xx) da conservare per salvare i campioni e, piu' avanti, per
     il suono.
   - Prove automatiche: `scripts/rs7k_seq.lua` (tasti, encoder, schermate, campionamento del PC) con
     `-autoboot_script`. Sulla pagina LOAD i tasti F sono in ordine inverso rispetto al SAVE (OK a destra, F4).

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
- Chiedere al gruppo FB un dump di IC037 (flash, kernel), IC065/IC068 (ROM onde) e ROM stili, solo uso personale.
- Programma della PSR-2000 (`x031420.ic206`, `x031520.ic205`) come possibile riferimento per il kernel.
