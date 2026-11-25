"""Modo Pattern (SPEC 4.10, 2, 5b-5c): stile, section, frasi e motore.

Il motore riusa quello della Song (lettore per traccia, tempo assoluto, note-on, gate, liste) e aggiunge il
comportamento del motore Pattern del firmware (FUN_8c0e09d8):
- ogni traccia suona la frase assegnata nella section corrente; a fine frase (F2) la frase riparte subito
  (FUN_8c0ddecc), quindi ogni traccia gira alla lunghezza della propria frase;
- a fine section le tracce NON vengono riavviate (si riavviano solo al cambio di section/stile, all'avvio,
  o a fine section se nel frattempo e' cambiata una frase nel Patch);
- il cambio di section richiesto in play viene applicato al confine del PATTERN QUANTIZE (1 misura o
  960/480/240/120 tick), contato dall'inizio della section; al cambio si spengono tutte le note (FUN_8c0ea21e).
"""
from dataclasses import dataclass, field

from . import events as E
from .arp import ArpParams
from .engine import Engine, TrackState
from .song import (Song, Scene, TrackParams, GridSlot, DEFAULT_TIMESIG, DEFAULT_TEMPO, DEFAULT_MUTES,
                   measure_length)

NUM_SECTIONS = 16
PHRASE_HEADER = 0x1A
QUANTIZE_TICKS = (None, 960, 480, 240, 120)   # 0 = una misura (tabella 0x80388710, indice 1..4)

EMPTY = 0xFE        # byte alto della section: traccia vuota
USER = 0xF8         # byte alto della section: frase utente


@dataclass
class Phrase:
    """Frase: header da 0x1a byte (SPEC 2) + eventi (formato SPEC 3)."""
    data: bytes                     # eventi, dal byte 0x1a dell'header in poi (di solito iniziano con F0 00)
    name: str = ""
    measures: int = 1               # +0x0c + 1
    timesig: int = DEFAULT_TIMESIG  # +0x0d
    bank: tuple = (0, 0)            # +0x0e, +0x0f
    program: int = 0                # +0x10
    tempo: int = 0                  # +0x18, 0,1 BPM (0 = nessuno)
    trns: object = None             # TRNS ON/OFF del Rec Standby (Patch), manuale p.79; None = non impostato.
                                    # Nel firmware forse +0x14 bit 7 -> 8c526028[t] all'avvio della traccia [?]

    @property
    def start(self):
        # il firmware salta 0x1c byte dall'inizio della frase: l'header e l'evento F0 00 iniziale
        return 2 if self.data[:1] == b'\xF0' else 0

    @classmethod
    def from_bytes(cls, buf):
        h = buf[:PHRASE_HEADER]
        return cls(data=bytes(buf[PHRASE_HEADER:]), name=h[:12].decode('latin1').rstrip(),
                   measures=h[0x0c] + 1, timesig=h[0x0d], bank=(h[0x0e], h[0x0f]), program=h[0x10],
                   tempo=int.from_bytes(h[0x18:0x1a], 'big'))


def phrase_key(hi, lo):
    """Coppia della section -> chiave della frase: None (vuota), ('U', n) utente, ('P', hi, lo) preset."""
    if hi == EMPTY:
        return None
    if hi & USER == USER:
        return ('U', lo)
    return ('P', hi, lo)


@dataclass
class Section:
    timesig: int = DEFAULT_TIMESIG
    measures: int = 1                                           # byte 1 + 1
    phrases: list = field(default_factory=lambda: [None] * 16)  # chiave per traccia
    patch2: list = field(default_factory=lambda: [0] * 16)      # +0x22: NOTE SHIFT del Patch, -127..127 [M p.75]

    @property
    def length(self):
        return self.measures * measure_length(self.timesig)


@dataclass
class Style:
    name: str = ""
    tempo: int = DEFAULT_TEMPO
    sections: list = field(default_factory=lambda: [Section() for _ in range(NUM_SECTIONS)])
    phrases: dict = field(default_factory=dict)                 # chiave -> Phrase
    params: list = field(default_factory=lambda: [TrackParams(channel=t) for t in range(16)])
    mutes: list = field(default_factory=lambda: list(DEFAULT_MUTES))   # +0x234: 5 memorie di mute
    scenes: list = field(default_factory=lambda: [None] * 5)          # 5 scene (file da 0x9e6 dopo il blocco)
    mute_state: int = 0                                                # +0x32 [?], sempre 0 nei demo
    arp: ArpParams = field(default_factory=ArpParams)                  # +0xc68: tipo, SORT, HOLD, OCT RANGE
    transpose: int = 0x40                                       # trasposizione globale (0x40 = nessuna)
    number: int = 0                                             # header +0x18 (usato dalle catene)

    def phrase(self, key):
        return self.phrases.get(key) if key else None


def _s8(b):
    return b - 256 if b > 127 else b


def track_params_from_record(rec, channel):
    """Record parametri di traccia da 0x5c byte (SPEC 2) -> TrackParams. MIDI delay e loop non usati qui."""
    p = TrackParams(channel=channel)
    p.note_shift = _s8(rec[1])
    p.gate_pct = rec[2]
    p.vel_offset = _s8(rec[3])
    p.ratio = rec[4]
    p.clock_shift = _s8(rec[5])
    p.swing = _s8(rec[6])
    p.unison = rec[8]
    p.octave = _s8(rec[9])
    p.interval1 = _s8(rec[0xa])
    p.interval2 = _s8(rec[0xb])
    p.delay_time = int.from_bytes(rec[0xc:0xe], 'big')
    p.delay_level, p.delay_repeat = rec[0xe], rec[0xf]
    p.fb_velocity, p.fb_note, p.fb_gate, p.fb_clock = (_s8(x) for x in rec[0x10:0x14])
    p.grid = [GridSlot(note=_s8(rec[0x1c + 4 * s]), clock=_s8(rec[0x1d + 4 * s]),
                       gate=_s8(rec[0x1e + 4 * s]), vel=_s8(rec[0x1f + 4 * s])) for s in range(16)]
    return p


def style_from_block(d, p):
    """Blocco "RS7000  PATT  SQV1.00" a offset p di un file .R2A/.R2P (SPEC 5c) -> Style."""
    be16 = lambda o: int.from_bytes(d[o:o + 2], 'big')
    st = Style(name=d[p + 0x20:p + 0x30].decode('latin1').rstrip(), number=be16(p + 0x18))
    off = p + 0x280
    for k in range(256):
        n = be16(p + 0x80 + 2 * k)
        if n:
            st.phrases[('U', k)] = Phrase.from_bytes(d[off:off + n * 0x80])
            off += n * 0x80
    w = off
    if d[w:w + 5] != b'A0532':
        raise ValueError('blocco di lavoro Pattern non trovato')
    st.tempo = be16(w + 0x30)
    st.mute_state = be16(w + 0x32)
    st.arp = ArpParams.from_bytes(d[w + 0xc68:w + 0xc6c])
    st.mutes = [be16(w + 0x234 + 2 * k) for k in range(5)]
    for s in range(NUM_SECTIONS):
        b = w + 0x258 + s * 0x42
        sec = st.sections[s]
        sec.timesig, sec.measures = d[b], d[b + 1] + 1
        sec.phrases = [phrase_key(d[b + 2 + t], d[b + 0x12 + t]) for t in range(16)]
        sec.patch2 = [_s8(x) for x in d[b + 0x22:b + 0x32]]
    for t in range(16):
        out = d[w + 0xc38 + 3 * t]
        st.params[t] = track_params_from_record(d[w + 0x678 + t * 0x5c:w + 0x678 + (t + 1) * 0x5c],
                                                out if out < 16 else t)
    # scene: dopo il blocco di lavoro arrotondato a 26 pezzi (0xd00), una per ogni slot con dimensione != 0,
    # ognuna arrotondata a 20 pezzi (0xa00)
    s = w + WORK_PIECES * 0x80
    for k in range(5):
        size = be16(p + 0x42 + 2 * k)
        if size:
            st.scenes[k] = scene_from_bytes(d[s:s + size], st.params)
            s += -(-size // 0x80) * 0x80
    return st


WORK_PIECES = 26     # blocco di lavoro Pattern 0xcd0 -> 26 pezzi da 128 byte


def scene_from_bytes(b, params=None):
    """Buffer di scena (SPEC 4.12): tempo, trasposizione, mute, 16 record di traccia, [16 section]."""
    be16 = lambda o: int.from_bytes(b[o:o + 2], 'big')
    chans = [p.channel for p in params] if params else list(range(16))
    sc = Scene(tempo=be16(0), transpose=b[3], mute=be16(4))
    sc.params = [track_params_from_record(b[6 + t * 0x5c:6 + (t + 1) * 0x5c], chans[t]) for t in range(16)]
    sc.sections = bytes(b[0x5c6:0x9e6])
    return sc


def load_styles(path):
    """Tutti gli stili di un file .R2A/.R2P."""
    with open(path, 'rb') as f:
        d = f.read()
    res, i = [], 0
    while True:
        i = d.find(b'RS7000  PATT  SQ', i)
        if i < 0:
            return res
        res.append(style_from_block(d, i))
        i += 1


class _PatternSong(Song):
    """Adattatore per il motore: la lunghezza della misura e' quella della section corrente."""

    def __init__(self, style):
        super().__init__(tracks={t: b'' for t in range(16)}, params={t: style.params[t] for t in range(16)},
                         tempo=style.tempo, transpose=style.transpose, name=style.name,
                         mutes=style.mutes, scenes=style.scenes, mute_state=style.mute_state)
        self.cur_timesig = DEFAULT_TIMESIG

    def measure_len(self, measure):
        return measure_length(self.cur_timesig)


class _PhraseReader(E.EventReader):
    def __init__(self, phrase):
        super().__init__(phrase.data)
        self.start = phrase.start
        self.pos = self.start

    def rewind(self):
        self.pos = self.start


class PatternEngine(Engine):
    """Motore in modo Pattern. Le tracce 0..15 del prototipo corrispondono alle tracce 0x10..0x1F."""

    def __init__(self, style: Style, section=0, quantize=0, send_clock=False):
        super().__init__(_PatternSong(style), send_clock=send_clock)
        self.style = style
        self.quantize = quantize
        self.section = section
        self.pending = None           # section richiesta, applicata al confine del quantize
        self.patch_changed = False    # 8c526431
        self.missing = set()          # frasi assegnate ma non disponibili (preset: ROM degli stili assente)
        self.section_log = []         # (tick, section) a ogni avvio di section
        self._start_section(section)

    # ---- parametri della section corrente (FUN_8c0d5b14) ----
    @property
    def cur(self):
        return self.style.sections[self.section]

    def _quantize_len(self):
        q = QUANTIZE_TICKS[self.quantize] if self.quantize else None
        return q or measure_length(self.cur.timesig)

    # ---- avvio di tutte le tracce (FUN_8c0ea21e / FUN_8c0ea2d4) ----
    def _start_section(self, s):
        for v in self.voices:                                 # seq_PlayAllNoteOff
            self._emit(v.track, (0x90 | v.channel, v.note, 0))
        self.voices = []
        self.section = s
        self.song.cur_timesig = self.cur.timesig
        self.section_start = self.now
        self.section_left = self.cur.length
        self.quant_left = self._quantize_len()
        self.patch_changed = False
        self.section_log.append((self.now, s))
        for t in range(16):
            self._start_track(t)

    def _start_track(self, t):
        key = self.cur.phrases[t]
        ph = self.style.phrase(key)
        st = TrackState(base=self.now)
        if ph is None:
            if key is not None:
                self.missing.add(key)
            st.eor = True
        else:
            self.readers[t] = _PhraseReader(ph)
            p = self.song.param(t)
            if ph.trns is not None:                           # FUN_8c0da278: flag di trasposizione dalla frase [?]
                p.transpose_enabled = ph.trns
            st.counter = p.clock_shift * 5 + p.grid[0].clock
        self.states[t] = st

    # ---- fine frase (FUN_8c0ddecc) ----
    def _end_track(self, t):
        if self.patch_changed:                                # FUN_8c0ea5e4: carica la frase ora assegnata
            ph = self.style.phrase(self.cur.phrases[t])
            if ph is None:
                self.states[t].eor = True
                return
            self.readers[t] = _PhraseReader(ph)
            return
        self.readers[t].rewind()                              # la stessa frase riparte al tick dopo

    def _patch_shift(self, t):
        """PATTERN Patch, NOTE SHIFT (manuale p.75): semitoni sulle note della frase della traccia. Nel firmware il
        lettore di section +0x22 non e' stato trovato [M]."""
        return self.cur.patch2[t] if t is not None and 0 <= t < 16 else 0

    # ---- comandi ----
    def request_section(self, s):
        """Cambio di section in play: avviene al prossimo confine del PATTERN QUANTIZE."""
        self.pending = s

    def set_phrase(self, track, key, section=None):
        """Cambio di frase nel Patch (seq_PutPatchParam id 0/1) durante il play."""
        sec = self.style.sections[self.section if section is None else section]
        sec.phrases[track] = key
        self.patch_changed = True

    # ---- un tick ----
    def step(self):
        # gate (come nella Song)
        for v in list(reversed(self.voices)):
            v.remaining -= 1
            if v.remaining < 0:
                self._emit(v.track, (0x90 | v.channel, v.note, 0))
                self.voices.remove(v)
        self._delay_tick()
        restarted = False
        if self.now > self.section_start:
            # 2. confine del quantize con cambio in attesa
            self.quant_left -= 1
            if self.quant_left <= 0:
                self.quant_left += self._quantize_len()
                if self.pending is not None:
                    s, self.pending = self.pending, None
                    self._start_section(s)
                    restarted = True
            # 3. fine section: riavvio solo se e' cambiata una frase nel Patch
            if not restarted:
                self.section_left -= 1
                if self.section_left <= 0:
                    if self.patch_changed:
                        self._start_section(self.section)
                    else:
                        self.section_left += self.cur.length
        self._arp_tick()
        # 4. scansione delle 16 tracce (FUN_8c0e1508)
        for t in range(16):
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
        return False                                          # il Pattern gira finche' non si ferma

    def position(self):
        """(section, misura, tick nella misura) relativi all'inizio della section."""
        rel = (self.now - self.section_start) % self.cur.length
        ml = measure_length(self.cur.timesig)
        return self.section, rel // ml, rel % ml


def run_timeline(style, start, requests=(), horizon=None, quantize=0):
    """Suona lo stile dalla section start, con richieste di cambio [(tick, section)], fino a horizon tick."""
    eng = PatternEngine(style, section=start, quantize=quantize)
    if horizon is None:
        horizon = eng.cur.length
    for tick, s in sorted(requests):
        if tick >= horizon:
            break
        eng.run(max_ticks=tick)
        eng.request_section(s)
    eng.run(max_ticks=horizon)
    return eng


def measure_grid(style, section_log, horizon):
    """Inizi delle misure e codici di tempo fino a horizon, seguendo gli avvii di section del motore."""
    starts, codes = [], []
    marks = list(section_log) + [(horizon, None)]
    for (t0, s), (t1, _) in zip(marks, marks[1:]):
        ts = style.sections[s].timesig
        ml = measure_length(ts)
        t = t0
        while t < t1:
            starts.append(t)
            codes.append(ts)
            t += ml
    return starts, codes
