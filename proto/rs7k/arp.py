"""Arpeggio (SPEC 4.7): note tenute, ordine, ottave, HOLD e scelta della nota a ogni passo.

Dal firmware:
- parametri (seq_GetArpParam, id 0x2d..0x30): tipo, SORT, HOLD, OCT RANGE; Song +0x64e, Pattern +0xc68 del blocco di
  lavoro (nei 71 stili dei file demo: UP, SORT OFF, HOLD ON, 1 ottava);
- due liste da 16 note: ordine di pressione (8c526568) e ordinata per altezza (8c526548, le note uguali dopo);
- primo tasto con l'arpeggio fermo (FUN_8c0d3902): indice e ottava a 0, reset, orologio dell'arpeggio a 0;
- a ogni passo seq_ArpGetNote: dopo un reset la nota e' lista[0] all'ottava iniziale (OCT RANGE - 1 per DOWN,
  altrimenti 0), poi avanza secondo il tipo (FUN_8c0d3af8 UP, 3b2e DOWN, 3b94 ALTER1/2, 3c48 RANDOM);
  nota = lista[indice] + 12 * ottava, al massimo 127;
- HOLD (FUN_8c0d3398): un tasto lasciato resta nella lista e viene segnato; alla pressione successiva le note
  segnate vengono tolte (FUN_8c0d35d0), quindi un accordo nuovo sostituisce quello tenuto [? quale dei due ingressi
  di FUN_8c0d3468 sia la tastiera]; spegnere HOLD toglie le note segnate;
- senza HOLD, lasciato l'ultimo tasto l'arpeggio si ferma e si azzera (FUN_8c0d389e).
Il passo di tempo (120 tick, gate 80) e l'uscita sono nel motore (Engine._arp_tick).
"""
import random
from dataclasses import dataclass

OFF, UP, DOWN, ALTER1, ALTER2, RANDOM = range(6)
TYPE_NAMES = ("OFF", "UP", "DOWN", "ALTER1", "ALTER2", "RANDOM")
MAX_NOTES = 16
STEP_TICKS = 120          # FUN_8c0de470: una nota ogni sedicesima
GATE_TICKS = 80


@dataclass
class ArpParams:
    type: int = UP            # byte 0
    sort: bool = False        # byte 1
    hold: bool = True         # byte 2
    octaves: int = 1          # byte 3, OCT RANGE 1..4

    @classmethod
    def from_bytes(cls, b):
        return cls(type=b[0] if b[0] < 6 else UP, sort=bool(b[1]), hold=bool(b[2]), octaves=max(1, min(4, b[3])))


class Arpeggiator:
    def __init__(self, params=None, rng=None):
        self.p = params or ArpParams()
        self.rng = rng or random.Random()
        self.order = []           # [(nota, velocity)] nell'ordine di pressione
        self.sorted = []          # note ordinate per altezza
        self.released = set()     # note lasciate ma tenute da HOLD (bitmap 8c526588)
        self.down = set()         # tasti premuti
        self.running = False      # 8c526538
        self.reset = False        # 8c526539
        self.idx = 0              # 8c5265ba
        self.oct = 0              # 8c5265bb
        self.dir_down = False     # 8c5265bd
        self.started = False      # alzato a ogni avvio (il motore azzera l'orologio dell'arpeggio)

    @property
    def count(self):
        return len(self.order)

    # ---- tasti ----
    def press(self, note, vel=100):
        note &= 0x7F
        if self.p.hold:
            self._drop_released()                     # FUN_8c0d35d0
        self.down.add(note)
        if self.count >= MAX_NOTES:
            return
        k = 0                                         # FUN_8c0d3662: prima nota piu' alta, le uguali dopo
        while k < len(self.sorted) and self.sorted[k] <= note:
            k += 1
        self.sorted.insert(k, note)
        self.order.append((note, vel))
        if not self.running:                          # FUN_8c0d3902
            self.idx = self.oct = 0
            self.reset = True
            self.running = True
            self.started = True

    def release(self, note):
        note &= 0x7F
        self.down.discard(note)
        if self.p.hold:
            if any(n == note for n, _ in self.order):
                self.released.add(note)
            return
        self._remove(note)
        if self.running and not self.order:
            self.clear()

    def set_hold(self, on):
        """seq_ChngArpPat id 0x2f: spegnendo HOLD le note gia' lasciate escono dalla lista."""
        self.p.hold = bool(on)
        if not on:
            self._drop_released()
            self.released.clear()
            if self.running and not self.order:
                self.clear()

    def clear(self):
        """FUN_8c0d389e / ARPEGGIO OFF (FUN_8c0d3300): liste vuote, arpeggio fermo."""
        self.order, self.sorted = [], []
        self.released.clear()
        self.running = False
        self.reset = False
        self.idx = self.oct = 0

    def _remove(self, note):
        if note in self.sorted:
            self.sorted.remove(note)                  # FUN_8c0d3782: una sola copia
        for i, (n, _) in enumerate(self.order):
            if n == note:
                del self.order[i]                     # FUN_8c0d3838
                break

    def _drop_released(self):
        for n in sorted(self.released):
            if n not in self.down:
                self._remove(n)
        self.released = {n for n in self.released if n in self.down}

    # ---- seq_ArpGetNote ----
    def next_note(self):
        n, mx, t = self.count, self.p.octaves - 1, self.p.type
        if n == 0:
            return None
        if self.reset:
            self.reset = False
            self.idx = 0
            self.oct = mx if t == DOWN else 0
            self.dir_down = False
        else:
            if t == UP:
                self._up(n, mx)
            elif t == DOWN:
                self._down(n, mx)
            elif t in (ALTER1, ALTER2):
                self._alter(n, mx, t)
            elif t == RANDOM:
                self.idx = self.rng.randrange(n)
                self.oct = self.rng.randrange(mx + 1)
            if self.idx >= n:
                self.idx = 0
            if self.oct > mx:
                self.oct = 0
        notes = self.sorted if self.p.sort else [x for x, _ in self.order]
        return min(127, notes[self.idx] + 12 * self.oct)

    def _up(self, n, mx):                             # FUN_8c0d3af8
        if self.idx < n - 1:
            self.idx += 1
        else:
            self.idx = 0
            self.oct = self.oct + 1 if self.oct < mx else 0

    def _down(self, n, mx):                           # FUN_8c0d3b2e
        if self.idx == 0:
            self.idx = n - 1
            self.oct = mx if self.oct == 0 else self.oct - 1
        else:
            self.idx -= 1
        if self.idx > n - 1:
            self.idx = n - 1

    def _alter(self, n, mx, t):                       # FUN_8c0d3b94
        once = t == ALTER1 and n > 1                  # ALTER1: la nota di inversione non si ripete
        if not self.dir_down:
            if self.idx >= n - 1:
                if self.oct < mx:
                    self.idx = 0
                    self.oct += 1
                else:
                    self.dir_down = True
                    if once:
                        self.idx -= 1
            else:
                self.idx += 1
        else:
            if self.idx == 0:
                if self.oct == 0:
                    self.dir_down = False
                    if once:
                        self.idx += 1
                else:
                    self.idx = n - 1
                    self.oct -= 1
            else:
                self.idx -= 1
        if self.idx > n - 1:
            self.idx = n - 1
