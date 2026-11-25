"""Motore real-time in modo Song (SPEC 4): un passo per tick a 480 PPQN.

Riproduce la struttura del firmware:
- contatore per traccia = tick mancanti al prossimo evento; il lettore parte quando va sotto zero (4.2);
- tempo dell'evento calcolato in assoluto da base misura + posizione + grid groove + swing + shift (4.3),
  quindi un evento in ritardo non sposta quelli successivi;
- note attive in una lista da 124 voci con tick residui; note-off "90 nota 00" (4.4);
- MIDI clock F8 ogni 20 tick (5).
"""
from dataclasses import dataclass

from . import events as E
import copy
import random

from .arp import Arpeggiator, ArpParams, STEP_TICKS, GATE_TICKS
from .song import (Song, RATIO_TABLE, RATIO_X1, TICKS_PER_CLOCK, TRANSPOSE_CENTER, NUM_TRACKS, FIXED_MUTES,
                   gate_percent_factor)

MAX_VOICES = 124
MAX_DELAYS = 16           # record di MIDI delay attivi (8c5256c8 < 0x10)
FB_NOTE_RND = 127


def delay_level_factor(level):
    """Tabella 0x8038b878: livello in % -> fattore su 256 (verificata su tutti i 128 valori)."""
    return (level * 256 + 90) // 100


@dataclass
class DelayRec:
    """Record di MIDI delay da 0x18 byte (8c525548): gate, tempo, traccia, nota, velocity, ripetizioni rimaste."""
    track: int
    channel: int
    note: int
    vel: int
    gate: int
    time: int
    left: int
    counter: int = 0
CLOCK_TRACK = -1          # traccia fittizia per F8 nell'uscita
TEMPO_OUT_TRACK = 0x22


def grid_slot(pos):
    """Sedicesima piu' vicina della misura, 0..15 (tabella a 0x8038c3d4 per pos < 1920)."""
    return (((pos >> 2) + 15) // 30) % 16


def _cdiv(a, b):
    """Divisione intera con troncamento verso zero, come la divisione con segno di libgcc."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b > 0) else -q


@dataclass
class TrackState:
    """Stato per traccia (12 byte a 8c5256f4 + contatore a 8c524d10)."""
    pos: int = 0            # posizione nella misura
    base: int = 0           # tick assoluto di inizio misura
    measure: int = 0
    slot: int = 0           # slot del grid groove dell'ultimo evento
    rem: int = 0            # resto della conversione del rapporto di tempo
    counter: int = 0
    eor: bool = False       # fine traccia raggiunta
    end_tick: int = -1      # posizione di fine (8c52644c[t])


@dataclass
class Voice:
    track: int
    channel: int
    note: int
    remaining: int          # tick residui al note-off


class Engine:
    def __init__(self, song: Song, send_clock=False):
        self.song = song
        self.send_clock = send_clock
        self.now = 0
        self.states = {t: TrackState() for t in song.tracks}
        self.readers = {t: E.EventReader(d) for t, d in song.tracks.items()}
        self.tempo_reader = E.EventReader(song.tempo_track) if song.tempo_track else None
        self.tempo_counter = 0
        self.tempo_done = self.tempo_reader is None
        self.tempo = song.tempo
        self.voices = []
        self.out = []           # (tick, traccia, bytes MIDI)
        self.tempo_changes = [] # (tick, tempo in 0,1 BPM)
        self.dropped_notes = 0  # note-on scartati per lista piena
        self.delays = []        # MIDI delay in corso (SPEC 4.13)
        # traccia scene 0x24 (seq_PlaySceneLoop)
        self.scene_reader = E.EventReader(song.scene_track) if song.scene_track else None
        self.scene_counter = 0
        self.scene_done = self.scene_reader is None
        # mute e solo (SPEC 4.12): flag per traccia 8c527b28[t], 0x40 mute, 0x20 solo, 0x08 muta in uscita
        self.mute_bits = song.mute_state
        self.solo = None
        self.muted = set()
        self.mute_log = []      # (tick, insieme delle tracce mute in uscita) a ogni cambio
        self.scene_log = []     # (tick, tipo, valore) degli eventi F9 e dei richiami
        self._apply_mute_solo()
        # arpeggio (SPEC 4.7): spento finche' non si chiama arp_on
        self.arp = None
        self.arp_track = 0
        self.arp_velocity = 100       # impostazione VELOCITY della tastiera (8c507f11): 1-127, 128-131 = RND1-4
        self.rng = random.Random(0)

    # ---- uscita ----
    def _emit(self, track, data):
        if track in self.muted:                 # FUN_8c0d4c76: niente uscita MIDI dalle tracce mute
            return
        self.out.append((self.now, track, bytes(data)))

    # ---- mute, solo, scene (SPEC 4.12) ----
    def _apply_mute_solo(self):
        """seq_SetMuteSolo: con un solo attivo suona solo quella traccia, altrimenti decide il bit di mute.
        Una traccia che diventa muta spegne subito le sue note (seq_PlayAllNoteOffTrByMute; in TG MUTE MODE = MIDI
        le voci vengono tolte, quindi allo smute non ripartono). Lo smute non rimanda nulla."""
        new = set()
        for t in range(NUM_TRACKS):
            if self.solo is not None:
                if t != self.solo:
                    new.add(t)
            elif (self.mute_bits >> t) & 1:
                new.add(t)
        for t in sorted(new - self.muted):
            for v in list(reversed(self.voices)):
                if v.track == t:
                    self._emit(t, (0x90 | v.channel, v.note, 0))
                    self.voices.remove(v)
        if new != self.muted or not self.mute_log:
            self.mute_log.append((self.now, frozenset(new)))
        self.muted = new

    def set_mute(self, bitmap):
        """seq_mute_bit_map: bit t a 1 = traccia t muta."""
        self.mute_bits = bitmap & 0xFFFF
        self._apply_mute_solo()

    def toggle_mute(self, t):
        self.set_mute(self.mute_bits ^ (1 << t))

    def set_solo(self, t):
        """seq_ChngSoloOff(t) / seq_SetSoloOff (t = None). Un solo alla volta."""
        self.solo = t
        self._apply_mute_solo()

    def load_mute(self, n):
        """seq_LoadMute: n = 0..4 memoria della Song/stile, 0x81..0x84 maschere fisse."""
        if n < 5:
            bitmap = self.song.mutes[n]
        else:
            bitmap = FIXED_MUTES.get(n, 0)
        self.set_mute(bitmap)

    def load_scene(self, n):
        """seq_LoadScene: tempo, trasposizione, parametri delle 16 tracce (Play FX, groove, MIDI delay...) e mute.
        Una scena vuota non fa nulla. Il canale di uscita e il Track Play Loop restano quelli correnti."""
        sc = self.song.scenes[n] if n < 5 else None
        if sc is None:
            return
        self._set_tempo(sc.tempo)
        self.song.transpose = sc.transpose
        for t, p in enumerate(sc.params[:NUM_TRACKS]):
            old = self.song.param(t)
            new = copy.deepcopy(p)
            new.channel, new.play_loop, new.transpose_enabled = old.channel, old.play_loop, old.transpose_enabled
            self.song.params[t] = new
        self.set_mute(sc.mute)

    def _scene_event(self, ev):
        """play_scene: F9 tipo b2 b3 b4, valore (b2 & 3) << 14 | b3 << 7 | b4."""
        kind, value = ev[1], ((ev[2] & 3) << 14) | (ev[3] << 7) | ev[4]
        self.scene_log.append((self.now, kind, value))
        if kind == 0:
            self.load_scene(value)
        elif kind == 1:
            self.load_mute(value)
        elif kind == 2:
            self.set_mute(value)

    # ---- 4.3 tempo di un evento ----
    def _event_delay(self, t, wait, st=None, now=None):
        st = self.states[t] if st is None else st
        now = self.now if now is None else now
        p = self.song.param(t)
        if p.ratio == RATIO_X1:
            d = wait
        else:
            s = wait * RATIO_TABLE[p.ratio] + st.rem
            d = _cdiv(s, 12)
            st.rem = (s - d * 12) & 0xFF
        st.pos += d
        mlen = self.song.measure_len(st.measure)
        while st.pos >= mlen:
            st.base += mlen
            st.pos -= mlen
            st.measure += 1
            mlen = self.song.measure_len(st.measure)
        st.slot = grid_slot(st.pos)
        pos2 = st.pos + p.grid[st.slot].clock
        if st.slot & 1:
            pos2 += p.swing
        return st.base + pos2 - now + p.clock_shift * 5

    # ---- 4.4 gate ----
    def _gate(self, gate, p, slot):
        g = gate + p.grid[slot].gate
        if g < 1:
            g = 1
        g = (g * gate_percent_factor(p.gate_pct)) >> 8
        if p.swing:
            g = g + p.swing if (slot & 1) == 0 else g - p.swing
        if p.ratio != RATIO_X1 and g > 0:
            g = _cdiv(RATIO_TABLE[p.ratio] * g, 12)
        return min(g, E.MAX_GATE)

    def _patch_shift(self, t):
        """NOTE SHIFT del Patch (modo Pattern); 0 in Song."""
        return 0

    def _note_number(self, note, p, slot, t=None):
        n = note + p.grid[slot].note + p.note_shift + self._patch_shift(t)
        if self.song.transpose != TRANSPOSE_CENTER and p.transpose_enabled:
            n += self.song.transpose - TRANSPOSE_CENTER
        while n > 127:
            n -= 12
        while n < 0:
            n += 12
        return n

    def _note_on(self, t, ev, st=None):
        if len(self.voices) >= MAX_VOICES:
            self.dropped_notes += 1
            return
        st = self.states[t] if st is None else st
        p = self.song.param(t)
        gate, note, vel = E.decode_note(ev)
        vel = max(1, min(127, vel + p.vel_offset + p.grid[st.slot].vel))
        note = self._note_number(note, p, st.slot, t)
        ch = p.channel & 0xF
        self._emit(t, (0x90 | ch, note, vel))
        g = self._gate(gate, p, st.slot)
        self.voices.append(Voice(t, ch, note, st.counter + g))
        self._delay_start(t, ch, note, vel, g, st.counter, p)
        # note aggiuntive del Play FX (FUN_8c0dcc7c): stesso gate, senza il residuo del contatore
        extra = [note] * p.unison
        if p.interval1:
            extra.append(note + p.interval1)
        if p.interval2:
            extra.append(note + p.interval2)
        if p.octave:
            extra.append(note + p.octave * 12)
        for n in extra:
            if len(self.voices) < MAX_VOICES and 0 <= n < 128:
                self._emit(t, (0x90 | ch, n, vel))
                self.voices.append(Voice(t, ch, n, g))
                self._delay_start(t, ch, n, vel, g, st.counter, p)

    def _play_event(self, t, ev):
        ch = self.song.param(t).channel & 0xF
        s = ev[0]
        if s == E.CC:
            self._emit(t, (0xB0 | ch, ev[1], ev[2]))
        elif s == E.BEND:
            self._emit(t, (0xE0 | ch, ev[1], ev[2]))
        elif s == E.PROGRAM:
            if ev[1]:
                self._emit(t, (0xB0 | ch, 0, ev[2]))
                self._emit(t, (0xB0 | ch, 0x20, ev[3]))
            self._emit(t, (0xC0 | ch, ev[4]))
        elif s == E.RPN:
            lsb, msb = (98, 99) if ev[1] & 1 else (100, 101)
            self._emit(t, (0xB0 | ch, lsb, ev[2]))
            self._emit(t, (0xB0 | ch, msb, ev[3]))
            if ev[1] & 0x40:
                self._emit(t, (0xB0 | ch, 38, ev[4]))
            if ev[1] & 0x20:
                self._emit(t, (0xB0 | ch, 6, ev[5]))
        elif s == E.CHAN_AT:
            self._emit(t, (0xD0 | ch, ev[1]))
        elif s == E.POLY_AT:
            self._emit(t, (0xA0 | ch, ev[1], ev[2]))
        elif s == E.TEMPO:
            self._set_tempo(ev[1] + ev[2] * 128)
        # F0, F8, F9 (scene), altri: ignorati nel prototipo

    def _set_tempo(self, v):
        self.tempo = max(10, min(3000, v))
        self.tempo_changes.append((self.now, self.tempo))

    # ---- fine traccia (FUN_8c0dc6bc) ----
    def _end_track(self, t):
        st = self.states[t]
        if self.song.param(t).play_loop:
            self.readers[t].rewind()      # il contatore resta negativo: riparte al tick successivo
            return
        st.end_tick = st.base + st.pos
        st.eor = True
        st.counter = 0

    # ---- 4.2 lettore di traccia ----
    def _read_track(self, t):
        st = self.states[t]
        r = self.readers[t]
        while True:
            ev = r.next()
            s = ev[0]
            if s < 0xC0:
                st.counter = self._event_delay(t, E.wait_value(ev)) - 1
                if st.counter >= 0:
                    return
            elif s < 0xF0:
                self._note_on(t, ev)
            elif s == E.END:
                self._end_track(t)
                return
            elif s == E.SYSEX:
                self._emit(t, bytes((0xF0,)) + ev[1:] + bytes((0xF7,)))
            else:
                self._play_event(t, ev)

    def _read_tempo_track(self):
        r = self.tempo_reader
        while True:
            ev = r.next()
            s = ev[0]
            if s < 0xC0:
                self.tempo_counter += E.wait_value(ev)
                if self.tempo_counter >= 0:
                    return
            elif s == E.END:
                self.tempo_done = True
                return
            elif s == E.TEMPO:
                self._set_tempo(ev[1] + ev[2] * 128)

    # ---- MIDI delay (SPEC 4.13) ----
    def _delay_start(self, t, ch, note, vel, gate, counter, p):
        """FUN_8c0dda90 + FUN_8c0ddd10: un record per nota se DELAY LEVEL e REPEAT TIMES non sono 0 e c'e' posto.
        La prima ripetizione ha gia' velocity x livello, FB NOTE e FB GATE; esce DELAY TIME (scalato dal beat
        stretch) dopo la nota."""
        if not (p.delay_level and p.delay_repeat) or len(self.delays) >= MAX_DELAYS:
            return
        v = max(1, min(127, (vel * delay_level_factor(p.delay_level)) >> 8))
        time = p.delay_time
        if p.ratio != RATIO_X1 and time:                      # FUN_8c0ddc5a / FUN_8c0dde7c
            time = time * RATIO_TABLE[p.ratio] // 12
        if p.fb_note:
            note = self._fb_note(note, p.fb_note)
            if not 1 <= note <= 127:
                return
        if p.fb_gate:
            gate = self._fb_gate(gate, p.fb_gate)
        self.delays.append(DelayRec(t, ch, note, v, gate, time, p.delay_repeat - 1, counter + time))

    def _fb_note(self, note, fb):
        """FUN_8c0ddcf0: RND = nota casuale 16..79 (contatore hardware & 0x3f + 16), altrimenti nota + fb."""
        return (self.rng.getrandbits(6) + 0x10) if fb == FB_NOTE_RND else note + fb

    @staticmethod
    def _fb_gate(gate, pct):
        """FUN_8c0ddcc8: gate + gate * % / 100 (troncato), minimo 1, 25 bit."""
        return max(1, gate + _cdiv(gate * pct, 100)) & 0x1FFFFFF

    def _delay_repeat(self, r):
        """seq_MidiDlyRepeat: True quando il delay finisce (ripetizioni esaurite, velocity <= 0, nota fuori 1..127)."""
        r.left -= 1
        if r.left < 0:
            return True
        p = self.song.param(r.track)
        if p.fb_velocity:
            v = r.vel + p.fb_velocity
            if v < 1:
                return True
            r.vel = min(v, 127)
        if p.fb_note:
            n = self._fb_note(r.note, p.fb_note)
            if not 1 <= n <= 127:
                return True
            r.note = n
        if p.fb_gate:
            r.gate = self._fb_gate(r.gate, p.fb_gate)
        if p.fb_clock:                                        # FUN_8c0ddc82: 5..32767
            r.time = max(5, min(32767, r.time + _cdiv(r.time * p.fb_clock, 100)))
        return False

    def _delay_tick(self):
        """FUN_8c0e11d4, a inizio tick: ogni record scaduto suona la sua nota (se la lista delle voci ha posto),
        prepara la ripetizione successiva e riparte dopo il suo tempo."""
        for r in list(reversed(self.delays)):
            r.counter -= 1
            if r.counter >= 0:
                continue
            if len(self.voices) < MAX_VOICES:
                self._emit(r.track, (0x90 | r.channel, r.note, r.vel))
                self.voices.append(Voice(r.track, r.channel, r.note, r.counter + r.gate))
            done = self._delay_repeat(r)
            r.counter += r.time
            if done:
                self.delays.remove(r)

    # ---- arpeggio (SPEC 4.7) ----
    def arp_on(self, params=None, track=None):
        """[ARPEGGIO ON]: le note dei tasti diventano un arpeggio sulla traccia indicata (traccia in registrazione)."""
        self.arp = Arpeggiator(params or ArpParams(), rng=self.rng)
        if track is not None:
            self.arp_track = track
        self.arp_now = 0              # orologio dell'arpeggio (8c526534), azzerato al primo tasto
        self.arp_state = TrackState() # stato di traccia dell'arpeggio (8c52653c)
        self.arp_counter = 0          # 8c52652e

    def arp_off(self):
        """FUN_8c0d3300: spegne l'arpeggio e svuota le liste (le note gia' suonate finiscono col loro gate)."""
        if self.arp:
            self.arp.clear()
        self.arp = None

    def key_down(self, note, vel=None):
        if self.arp is not None and self.arp.p.type != 0:   # TYPE OFF: nessun arpeggio (manuale p.108)
            self.arp.press(note, self._kbd_velocity() if vel is None else vel)

    def key_up(self, note):
        if self.arp is not None:
            self.arp.release(note)

    def _kbd_velocity(self):
        """FUN_8c05ef26: velocity fissa o RND1-4 (128: 112-127, 129: 96-127, 130: 64-127, 131: 1-127)."""
        v = self.arp_velocity
        if v < 128:
            return v
        r = self.rng.getrandbits(7)
        return {128: 0x70 + (r & 0xF), 129: 0x60 + (r & 0x1F), 130: 0x40 + (r & 0x3F),
                131: max(1, r)}.get(v, 0x58)

    def _arp_tick(self):
        """FUN_8c0de470: finche' l'arpeggio e' attivo, una nota ogni 120 tick del suo orologio, con gate 80, passando
        per il calcolo del tempo (4.3) e il note-on della traccia: swing, grid groove, beat stretch e Play FX valgono."""
        a = self.arp
        if a is None:
            return
        if a.started:                                       # FUN_8c0d3902
            a.started = False
            self.arp_now, self.arp_state, self.arp_counter = 0, TrackState(), 0
        if not a.running:
            return
        t = self.arp_track
        self.arp_counter -= 1
        while self.arp_counter < 0:
            if a.count:
                note = a.next_note()
                ev = E.encode_note(GATE_TICKS, note, self._kbd_velocity())
                self.arp_state.counter = self.arp_counter
                self._note_on(t, ev, st=self.arp_state)
            self.arp_counter = self._event_delay(t, STEP_TICKS, st=self.arp_state, now=self.arp_now) - 1
        self.arp_now += 1

    def _read_scene_track(self):
        r = self.scene_reader
        while True:
            ev = r.next()
            s = ev[0]
            if s < 0xC0:
                self.scene_counter += E.wait_value(ev)
                if self.scene_counter >= 0:
                    return
            elif s == E.END:
                self.scene_done = True
                return
            elif s == E.SCENE:
                self._scene_event(ev)

    def _scene_tick(self):
        if not self.scene_done:
            self.scene_counter -= 1
            if self.scene_counter < 0:
                self._read_scene_track()

    # ---- un tick (seq_TaskRealPlay con delta = 1) ----
    def step(self):
        # 1. scadenza dei gate (FUN_8c0e0fc8): dall'ultima voce alla prima
        for v in list(reversed(self.voices)):
            v.remaining -= 1
            if v.remaining < 0:
                self._emit(v.track, (0x90 | v.channel, v.note, 0))
                self.voices.remove(v)
        self._delay_tick()
        # 2. traccia tempo, poi le tracce (motore Song)
        if not self.tempo_done:
            self.tempo_counter -= 1
            if self.tempo_counter < 0:
                self._read_tempo_track()
        self._scene_tick()
        self._arp_tick()
        for t in sorted(self.states):
            st = self.states[t]
            if st.eor:
                continue
            st.counter -= 1
            if st.counter < 0:
                self._read_track(t)
        # 3. MIDI clock
        if self.send_clock and self.now % TICKS_PER_CLOCK == 0:
            self._emit(CLOCK_TRACK, (0xF8,))
        self.now += 1

    def finished(self):
        return (all(s.eor for s in self.states.values()) and not self.voices and not self.delays and self.tempo_done
                and self.scene_done and not (self.arp and self.arp.running))

    def run(self, max_ticks=None):
        """Suona fino alla fine di tutte le tracce (o fino a max_ticks, necessario con il loop)."""
        while not self.finished():
            if max_ticks is not None and self.now >= max_ticks:
                break
            self.step()
        return self.out

    def seconds_at(self, tick):
        """Tempo in secondi di un tick, con la mappa dei tempi incontrata finora."""
        changes = [(0, self.song.tempo)] + self.tempo_changes
        sec, last_t, last_v = 0.0, 0, changes[0][1]
        for t, v in changes[1:]:
            if t > tick:
                break
            sec += (t - last_t) * 60 / (last_v / 10 * 480)
            last_t, last_v = t, v
        return sec + (tick - last_t) * 60 / (last_v / 10 * 480)
