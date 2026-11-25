"""Modello dati della Song (SPEC 2 e 5b): parametri di traccia, tempi di misura, tracce."""
from dataclasses import dataclass, field

PPQN = 480
TICKS_PER_CLOCK = 20
DEFAULT_TIMESIG = 0x1C          # 4/4
DEFAULT_TEMPO = 1200            # 0,1 BPM
DEFAULT_MUTES = (0xFFFF, 0x00FF, 0xFF00, 0, 0)   # memorie di mute di default; bit t a 1 = traccia t muta
# seq_LoadMute: numeri oltre le 5 memorie = maschere fisse
FIXED_MUTES = {0x81: 0xFFFF, 0x82: 0x00FF, 0x83: 0xFF00, 0x84: 0}
TRANSPOSE_CENTER = 0x40
TEMPO_TRACK = 0x22
NUM_TRACKS = 16

# rapporto di tempo: tick moltiplicati per RATIO_TABLE[r] / 12; r = 5 -> x1
RATIO_TABLE = (3, 4, 6, 8, 9, 12, 16, 18, 24, 36, 48)
RATIO_X1 = 5

_TICKS_PER_BEAT = {1: 120, 2: 240, 4: 480}


def timesig_code(num, den):
    """Codice tempo di misura ((num-1)<<3) | den, den in {1:1/16, 2:1/8, 4:1/4}."""
    den_code = {16: 1, 8: 2, 4: 4}[den]
    return ((num - 1) << 3) | den_code


def timesig_decode(code):
    num = (code >> 3) + 1
    den = {1: 16, 2: 8, 4: 4}[code & 7]
    return num, den


def measure_length(code):
    return _TICKS_PER_BEAT[code & 7] * ((code >> 3) + 1)


def gate_percent_factor(pct):
    """Fattore in 1/256 della percentuale gate 0..200 (riproduce la tabella del firmware a 0x8038b878)."""
    return -(-(pct * 256 - 10) // 100)


@dataclass
class GridSlot:
    """Uno dei 16 slot del grid groove (una sedicesima della misura)."""
    note: int = 0
    clock: int = 0
    gate: int = 0
    vel: int = 0


@dataclass
class TrackParams:
    """Record parametri di traccia (0x5c byte). Tra parentesi l'offset nel record."""
    note_shift: int = 0        # [1]
    gate_pct: int = 100        # [2] 0..200
    vel_offset: int = 0        # [3]
    ratio: int = RATIO_X1      # [4] indice in RATIO_TABLE
    clock_shift: int = 0       # [5] passi da 5 tick
    swing: int = 0             # [6] tick
    unison: int = 0            # [8] copie aggiuntive della stessa nota
    octave: int = 0            # [9] nota aggiuntiva a +12*octave
    interval1: int = 0         # [0xa] nota aggiuntiva a +interval1
    interval2: int = 0         # [0xb] nota aggiuntiva a +interval2
    # MIDI delay (SPEC 4.13): attivo se delay_level e delay_repeat sono entrambi diversi da 0
    delay_time: int = 240      # [0xc] short, 30..1920 tick
    delay_level: int = 0       # [0xe] 0..127 % della velocity
    delay_repeat: int = 0      # [0xf] 0..64
    fb_velocity: int = 0       # [0x10] -127..127, sommata a ogni ripetizione dopo la prima
    fb_note: int = 0           # [0x11] -24..24, 127 = RND (nota casuale 16..79)
    fb_gate: int = 0           # [0x12] -100..100 %
    fb_clock: int = 0          # [0x13] -100..100 %, dalla seconda ripetizione
    play_loop: bool = False    # [0x1a] Track Play Loop
    grid: list = field(default_factory=lambda: [GridSlot() for _ in range(16)])  # [0x1c + 4*slot]
    channel: int = 0           # uscita (+0x61e del blocco Song), qui semplificata a un canale MIDI
    transpose_enabled: bool = True   # FUN_8c0d503a: la traccia segue la trasposizione globale [?]


@dataclass
class Song:
    tracks: dict = field(default_factory=dict)        # numero traccia 0..15 -> bytes eventi
    params: dict = field(default_factory=dict)        # numero traccia -> TrackParams
    tempo_track: bytes = b""                          # traccia 0x22
    tempo: int = DEFAULT_TEMPO                        # +0x30, 0,1 BPM
    transpose: int = TRANSPOSE_CENTER                 # +0x38, 0x40 = nessuna
    timesigs: list = field(default_factory=list)      # codice per misura; oltre la fine vale l'ultimo
    name: str = ""
    scene_track: bytes = b""                          # traccia 0x24 (eventi F9)
    mute_state: int = 0                               # +0x32: mute all'avvio, bit t = traccia t muta [?]
    mutes: list = field(default_factory=lambda: list(DEFAULT_MUTES))   # +0x3a: 5 memorie di mute
    scenes: list = field(default_factory=lambda: [None] * 5)           # 5 scene (Scene o None)

    def param(self, t):
        if t not in self.params:
            self.params[t] = TrackParams(channel=t)
        return self.params[t]

    def timesig_at(self, measure):
        if not self.timesigs:
            return DEFAULT_TIMESIG
        return self.timesigs[min(measure, len(self.timesigs) - 1)]

    def measure_len(self, measure):
        return measure_length(self.timesig_at(measure))

    def measure_start(self, measure):
        return sum(self.measure_len(m) for m in range(measure))


@dataclass
class Scene:
    """Scena (seq_StoreScene/LoadScene, SPEC 4.12): buffer a 8c5281ac. Song 0x5c6 byte, Pattern 0x9e6."""
    tempo: int = DEFAULT_TEMPO          # +0: 8c527b06, 0,1 BPM
    transpose: int = TRANSPOSE_CENTER   # +2: 8c528ca1
    mute: int = 0                       # +4: bitmap, bit t = traccia t muta
    params: list = field(default_factory=list)   # +6: 16 TrackParams (record da 0x5c)
    sections: bytes = b""               # solo Pattern, +0x5c6: 16 section da 0x42 (salvate, non ricaricate)
