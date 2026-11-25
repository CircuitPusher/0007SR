"""Formato degli eventi di traccia (SPEC 3): codifica, decodifica e lettore."""

# byte di dati per gli stati 0xF0-0xFF (tabella del lettore, SPEC 3)
_F_LEN = {0xF0: 1, 0xF1: 0, 0xF2: 0, 0xF3: 5, 0xF4: 1, 0xF5: 2, 0xF6: 0, 0xF7: 0,
          0xF8: 0, 0xF9: 4, 0xFA: 2, 0xFB: 2, 0xFC: 4, 0xFD: 1, 0xFE: 2, 0xFF: 0}

END = 0xF2
SYSEX = 0xF6
TEMPO = 0xF5
SCENE = 0xF9
RPN = 0xF3
POLY_AT = 0xFA
CC = 0xFB
PROGRAM = 0xFC
CHAN_AT = 0xFD
BEND = 0xFE

MAX_LONG_WAIT = 31 * 128 + 127   # 4095
MAX_GATE = 0x1FFFFFF             # 25 bit


def data_len(status):
    if status < 0xA0:
        return 0
    if status < 0xC0:
        return 1
    if status < 0xD0:
        return 2
    if status < 0xE0:
        return 3
    if status < 0xF0:
        return 5
    return _F_LEN[status]


def is_wait(status):
    return status < 0xC0


def is_note(status):
    return 0xC0 <= status < 0xF0


def wait_value(ev):
    """Valore di un evento wait (FUN_8c0debcc)."""
    b = ev[0]
    if b < 0xA0:
        return b & 0x1F
    return (b & 0x1F) * 128 + ev[1]


def encode_wait(n):
    """Una o piu' attese per n tick (n >= 0)."""
    out = bytearray()
    while n > MAX_LONG_WAIT:
        out += bytes((0xBF, 0x7F))
        n -= MAX_LONG_WAIT
    if n < 32:
        out.append(0x80 | n)
    else:
        out += bytes((0xA0 | (n >> 7), n & 0x7F))
    return bytes(out)


def encode_note(gate, note, vel):
    """Nota con il formato piu' corto che contiene il gate (C0/D0/E0)."""
    if not 0 <= gate <= MAX_GATE:
        raise ValueError(f"gate fuori limite: {gate}")
    if gate < 16:
        return bytes((0xC0 | gate, note & 0x7F, vel & 0x7F))
    if gate < 2048:
        return bytes((0xD0 | (gate >> 7), gate & 0x7F, note & 0x7F, vel & 0x7F))
    return bytes((0xE0 | ((gate >> 21) & 0xF), (gate >> 14) & 0x7F, (gate >> 7) & 0x7F, gate & 0x7F,
                  note & 0x7F, vel & 0x7F))


def decode_note(ev):
    """(gate, nota, velocity) di un evento nota (set_org_note_value)."""
    b = ev[0]
    if b < 0xD0:
        return b & 0xF, ev[1], ev[2]
    if b < 0xE0:
        return (b & 0xF) * 128 + ev[1], ev[2], ev[3]
    gate = (b & 0xF) * 0x200000 + ev[1] * 0x4000 + ev[2] * 0x80 + ev[3]
    return gate, ev[4], ev[5]


def encode_tempo(tempo_x10):
    return bytes((TEMPO, tempo_x10 & 0x7F, (tempo_x10 >> 7) & 0x7F))


def encode_cc(cc, val):
    return bytes((CC, cc & 0x7F, val & 0x7F))


def encode_bend(value14):
    return bytes((BEND, value14 & 0x7F, (value14 >> 7) & 0x7F))


def encode_program(prog, bank=None):
    """Program change; bank = (msb, lsb) opzionale (byte1 != 0 -> invia anche CC0/CC32)."""
    if bank is None:
        return bytes((PROGRAM, 0, 0, 0, prog & 0x7F))
    return bytes((PROGRAM, 1, bank[0] & 0x7F, bank[1] & 0x7F, prog & 0x7F))


def encode_chan_at(val):
    return bytes((CHAN_AT, val & 0x7F))


def encode_poly_at(note, val):
    return bytes((POLY_AT, note & 0x7F, val & 0x7F))


def encode_sysex(body):
    """SysEx: solo i byte interni (< 0x80), senza F0/F7."""
    if any(b >= 0x80 for b in body):
        raise ValueError("SysEx con byte >= 0x80")
    return bytes((SYSEX,)) + bytes(body)


class EventReader:
    """Lettore sequenziale di una traccia (FUN_8c08c3d8, versione a memoria lineare).

    Salta i byte < 0x80 isolati; oltre la fine restituisce sempre F2.
    """

    def __init__(self, data):
        self.data = bytes(data)
        self.pos = 0

    def rewind(self):
        self.pos = 0

    def next(self):
        d = self.data
        while self.pos < len(d) and d[self.pos] < 0x80:
            self.pos += 1
        if self.pos >= len(d):
            return bytes((END,))
        status = d[self.pos]
        self.pos += 1
        if status == SYSEX:
            start = self.pos
            while self.pos < len(d) and d[self.pos] < 0x80:
                self.pos += 1
            return bytes((SYSEX,)) + d[start:self.pos]
        n = data_len(status)
        ev = bytes((status,)) + d[self.pos:self.pos + n]
        self.pos += n
        return ev


def iter_events(data):
    """Tutti gli eventi di una traccia fino a F2 compreso."""
    r = EventReader(data)
    while True:
        ev = r.next()
        yield ev
        if ev[0] == END:
            return


def describe(ev):
    s = ev[0]
    if is_wait(s):
        return f"wait {wait_value(ev)}"
    if is_note(s):
        g, n, v = decode_note(ev)
        return f"nota {n} vel {v} gate {g}"
    names = {END: "fine", SYSEX: "sysex", TEMPO: "tempo", SCENE: "scena", RPN: "rpn/nrpn", POLY_AT: "poly AT",
             CC: "CC", PROGRAM: "program", CHAN_AT: "AT canale", BEND: "pitch bend"}
    name = names.get(s, f"0x{s:02X}")
    if s == TEMPO:
        return f"tempo {(ev[1] + ev[2] * 128) / 10:.1f}"
    return name + (" " + " ".join(f"{b:02X}" for b in ev[1:]) if len(ev) > 1 else "")
