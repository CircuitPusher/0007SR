"""Modo Chain (SPEC 4.11, 5c): catena di stili e section letta dai file .R2A, motore sopra quello Pattern.

Dal firmware (motore Chain FUN_8c0e0dba, lettore seq_PatPlayBkLoopPatt 8c0dacac, avvio FUN_8c0eac98):
- la traccia pattern della catena (0x20) e' fatta di coppie di byte: F4 stile, F3 section, F5 stile | 0x80 [?],
  attesa (byte < 0xD0: (b & 0xF) << 7 | nn), F2 fine, F0/F8 ignorati;
- il lettore legge comandi fino a un'attesa, che si somma al contatore 8c524d50; il contatore scende di 1 a ogni
  fine misura e quando va sotto zero il lettore riparte. All'avvio il contatore parte da 0, si legge e poi si
  toglie 1: quindi un'attesa n = n misure;
- F3/F4/F5 passano (stile, section) a seq_PatPlayBkEnd, che prenota il cambio; il motore lo applica nello stesso
  confine di misura (FUN_8c0db30c -> FUN_8c0db2a2), riavviando tutte le tracce anche se la section e' la stessa;
- F4/F5 seguito da F3 usa quella section; altrimenti resta la section corrente;
- tra un cambio e l'altro le frasi girano alla propria lunghezza come nel modo Pattern, senza riavvio a fine
  section (il motore Chain non ha il contatore di section del Pattern);
- stile 0x7E = OFF (silenzio, la catena continua, misura col tempo globale), 0x7F = END (stop) [M: lo stop non e'
  ancora stato trovato nel codice];
- la traccia BPM della catena e' una normale traccia tempo (F5 lo hi, in 0,1 BPM); la traccia scene (F9) richiama
  scene e mute dello stile corrente (SPEC 4.12).
FUN_8c0db59a contiene un passaggio automatico alla section successiva, ma la sua tabella in ROM (0x8038924d) e'
tutta 0xFF: non fa mai nulla e qui non e' riprodotto.
"""
from dataclasses import dataclass

from . import events as E
from .engine import Engine
from .pattern import PatternEngine, Style, _PatternSong
from .song import DEFAULT_TIMESIG, measure_length

CHAIN_SIG = b'RS7000  CHAIN SQ'
STYLE_OFF = 0x7E
STYLE_END = 0x7F
BLK = 0x80


@dataclass
class Chain:
    name: str = ""
    tempo: int = 1200           # header +0x38, 0,1 BPM
    pattern: bytes = b'\xF2\x00'  # traccia 0x20
    other: bytes = b''          # seconda traccia dell'header [?], vuota o di un blocco nei file visti
    bpm: bytes = b''            # traccia tempo 0x22
    scene: bytes = b''          # traccia scene 0x24 (eventi F9)

    def commands(self):
        """Comandi della traccia pattern: [(op, valore)], op in 'style', 'style80', 'section', 'wait', 'end'."""
        res, d = [], self.pattern
        for i in range(0, len(d) - 1, 2):
            a, b = d[i], d[i + 1]
            if a < 0xD0:
                res.append(('wait', ((a & 0xF) << 7) | b))
            elif a == 0xF4:
                res.append(('style', b))
            elif a == 0xF5:
                res.append(('style80', b))
            elif a == 0xF3:
                res.append(('section', b))
            elif a == 0xF2:
                res.append(('end', 0))
                break
        return res


def chain_from_block(d, p):
    """Blocco "RS7000  CHAIN SQV1.00" a offset p: header 0x80 (nome a +0x20, a +0x30 il numero di blocchi da 128
    byte delle tracce pattern / ? / BPM / scene, a +0x38 il tempo), poi le tracce una dopo l'altra."""
    be16 = lambda o: int.from_bytes(d[o:o + 2], 'big')
    counts = [be16(p + 0x30 + 2 * k) for k in range(4)]
    off, tr = p + BLK, []
    for n in counts:
        tr.append(bytes(d[off:off + n * BLK]))
        off += n * BLK
    return Chain(name=d[p + 0x20:p + 0x30].decode('latin1').rstrip(), tempo=be16(p + 0x38),
                 pattern=tr[0] or b'\xF2\x00', other=tr[1], bpm=tr[2], scene=tr[3])


def load_chains(path):
    with open(path, 'rb') as f:
        d = f.read()
    res, i = [], 0
    while True:
        i = d.find(CHAIN_SIG, i)
        if i < 0:
            return res
        res.append(chain_from_block(d, i))
        i += 1


class ChainEngine(PatternEngine):
    """Motore in modo Chain. styles: gli stili del file (cercati per numero), chain: la catena da suonare.
    start_style/start_section: stile e section correnti all'avvio (8c527b09/8c527b0a), usati se la catena comincia
    senza F4/F3; le catene dei demo cominciano sempre con F4 00 F3 00."""

    def __init__(self, styles, chain: Chain, send_clock=False, start_style=0, start_section=0):
        self.styles = {st.number: st for st in styles}
        self.chain = chain
        self._empty = Style(name='OFF', tempo=chain.tempo)
        Engine.__init__(self, self._song_for(self._empty), send_clock=send_clock)
        if chain.bpm:
            self.tempo_reader = E.EventReader(chain.bpm)
            self.tempo_done = False
        if chain.scene:                                         # traccia scene della catena (stile corrente)
            self.scene_reader = E.EventReader(chain.scene)
            self.scene_done = False
        self.tempo = chain.tempo
        self.style = self._empty
        self.style_no = start_style
        self.section = start_section
        self.quantize = 0
        self.pending = None           # (stile, section) prenotato da seq_PatPlayBkEnd
        self.patch_changed = False
        self.missing = set()
        self.missing_styles = set()
        self.section_log = []         # (tick, section) come nel Pattern
        self.chain_log = []           # (tick, stile, section)
        self.unknown = []             # comandi della catena non riconosciuti o [?] (F5)
        self.stopped = False
        self.measure = 0
        self.measure_left = 0
        self._cpos = 0                # posizione nella traccia pattern (coppie di byte)
        self._chain_eor = False
        # avvio (FUN_8c0eac98): contatore a 0, lettura, poi -1; il cambio prenotato parte subito
        self.wait = 0
        self._read_chain()
        self.wait -= 1
        if self.pending is None:
            self.pending = (STYLE_OFF, 0)
        self._apply_pending()
        self.measure_marks = [(0, self._ts())]                  # (tick di inizio, codice di tempo) di ogni misura

    def _ts(self):
        return self.cur.timesig if self.style is not self._empty else DEFAULT_TIMESIG

    def _song_for(self, style):
        song = _PatternSong(style)
        song.tempo = self.chain.tempo
        return song

    # ---- lettore della traccia pattern (seq_PatPlayBkLoopPatt) ----
    def _pair(self):
        d = self.chain.pattern
        if self._cpos + 1 >= len(d):
            return 0xF2, 0
        a, b = d[self._cpos], d[self._cpos + 1]
        self._cpos += 2
        return a, b

    def _peek(self):
        d = self.chain.pattern
        return d[self._cpos] if self._cpos < len(d) else 0xF2

    def _read_chain(self):
        if self._chain_eor:
            return
        style, sec = self.style_no, self.section
        if self.pending is not None:
            style, sec = self.pending
        while True:
            a, b = self._pair()
            if a < 0xD0:
                self.wait += ((a & 0xF) << 7) | b
                return
            if a == 0xF3:
                sec = b
                self.pending = (style, sec)
            elif a in (0xF4, 0xF5):
                style = b if a == 0xF4 else b | 0x80
                if a == 0xF5:
                    self.unknown.append((self.now, 'F5', b))
                if self._peek() == 0xF3:
                    sec = self._pair()[1]
                self.pending = (style, sec)
            elif a == 0xF2:
                self._chain_eor = True                       # FUN_8c0dafd6: seq_SetEorFlag(0x20)
                return
            elif a not in (0xF0, 0xF8):
                self.unknown.append((self.now, '%02X' % a, b))

    # ---- applicazione del cambio (FUN_8c0db30c / FUN_8c0db2a2) ----
    def _apply_pending(self):
        style_no, sec = self.pending
        self.pending = None
        self.style_no = style_no
        if style_no == STYLE_END:
            for v in self.voices:
                self._emit(v.track, (0x90 | v.channel, v.note, 0))
            self.voices = []
            self.delays = []                                    # lo stop azzera anche il MIDI delay (FUN_8c0dc4fc)
            self.stopped = True
            self.chain_log.append((self.now, style_no, sec))
            return
        st = self.styles.get(style_no)
        if st is None:
            if style_no != STYLE_OFF:
                self.missing_styles.add(style_no)
            st = self._empty
        self.style = st
        self.song = self._song_for(st)
        self.chain_log.append((self.now, style_no, sec))
        self._start_section(sec & 0xF)
        self.measure_left = measure_length(self.cur.timesig if st is not self._empty else DEFAULT_TIMESIG)

    def request_section(self, s):
        raise NotImplementedError('in modo Chain le section le sceglie la catena')

    # ---- un tick (FUN_8c0e0dba con delta = 1) ----
    def step(self):
        if self.stopped:
            self.now += 1
            return
        for v in list(reversed(self.voices)):
            v.remaining -= 1
            if v.remaining < 0:
                self._emit(v.track, (0x90 | v.channel, v.note, 0))
                self.voices.remove(v)
        self._delay_tick()
        if self.now > 0:
            self.measure_left -= 1
            if self.measure_left <= 0:                          # fine misura (flag 8c524dd0)
                self.measure += 1
                self.wait -= 1
                if self.wait < 0:
                    self._read_chain()
                if self.pending is not None:
                    self._apply_pending()                       # azzera measure_left con la nuova section
                    if self.stopped:
                        self.now += 1
                        return
                else:
                    self.measure_left += measure_length(self._ts())
                self.measure_marks.append((self.now, self._ts()))
        if not self.tempo_done:                                 # seq_PlayTempoLoop
            self.tempo_counter -= 1
            if self.tempo_counter < 0:
                self._read_tempo_track()
        self._scene_tick()                                      # seq_PlaySceneLoop
        self._arp_tick()
        for t in range(16):                                     # FUN_8c0e1508
            st = self.states[t]
            if st.eor:
                continue
            st.counter -= 1
            if st.counter < 0:
                self._read_track(t)
        if self.send_clock and self.now % 20 == 0:
            self._emit(-1, (0xF8,))
        self.now += 1

    def finished(self):
        return self.stopped and not self.voices

    def position(self):
        """(stile, section, misura della catena, tick nella misura)."""
        ts = self.cur.timesig if self.style is not self._empty else DEFAULT_TIMESIG
        return self.style_no, self.section, self.measure, measure_length(ts) - self.measure_left
