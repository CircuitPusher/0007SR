"""Registrazione di frasi nel modo Pattern (SPEC 4.6, 4.8, 4.9; manuale p.77-84).

- stile vuoto e frasi utente nuove (al massimo 256 per stile);
- REPLACE: i dati registrati sostituiscono la frase, che parte nuova (0xFEFE nel firmware); OVERDUB: si fondono
  con quelli esistenti e, con il quantize acceso, anche i dati esistenti vengono quantizzati (manuale p.79);
- REC QUANTIZE (FUN_8c0e00a4): linea della griglia piu' vicina; con lo swing la linea dispari (binarie) o la terza
  di ogni gruppo (terzine) si sposta a swing% della coppia/del gruppo;
- GRID STEP: una nota per sedicesima, gate in % della sedicesima (1-999), si toglie premendo di nuovo.
Le frasi sono nel formato del firmware (SPEC 3): F0 00, eventi, attesa fino alla lunghezza piena, F2.
"""
from . import events as E
from .pattern import Phrase, Style, Section, USER

QUANT_STEPS = (None, 60, 80, 120, 160, 240, 320, 480)    # REC QUANTIZE 0..7 (SPEC 4.8)
TRIPLET = {2, 4, 6}
SWING_RANGE = {False: (50, 75), True: (66, 83)}
MAX_USER_PHRASES = 256
NEW_SECTION_MEASURES = 4                                  # LENGTH di una section nuova [scelta del prototipo]


def quantize(tick, q, swing=None):
    """FUN_8c0e00a4 (SPEC 4.8) con la formula al posto delle tabelle di indici."""
    if not q:
        return tick
    g, trip = QUANT_STEPS[q], q in TRIPLET
    lo, hi = SWING_RANGE[trip]
    swing = lo if swing is None else max(lo, min(hi, swing))
    i = (tick + g // 2) // g
    pos = i * g
    if swing != lo:
        if not trip and i % 2 == 1:
            b = i - 1
            pos = b * g + (2 * g * swing) // 100
        elif trip and i % 3 == 2:
            b = i - 2
            pos = b * g + (3 * g * swing) // 100
    return pos


def new_style(number, name=None):
    st = Style(name=name or f"NEW STYLE {number + 1:02d}", number=number)
    for sec in st.sections:
        sec.measures = NEW_SECTION_MEASURES
    return st


def phrase_events(ph):
    """Eventi di una frase come [(tick, evento)] senza attese, F0 iniziale e F2."""
    res, tick = [], 0
    for ev in E.iter_events(ph.data[ph.start:]):
        if E.is_wait(ev[0]):
            tick += E.wait_value(ev)
        elif ev[0] != E.END:
            res.append((tick, ev))
    return res


def phrase_notes(ph):
    """[(tick, nota, velocity, gate)] di una frase."""
    out = []
    for tick, ev in phrase_events(ph):
        if E.is_note(ev[0]):
            g, n, v = E.decode_note(ev)
            out.append((tick, n, v, g))
    return out


def build_phrase(events, length, name, measures, timesig):
    """Frase da [(tick, evento)]: eventi ordinati (stabile), tick fuori lunghezza riportati dentro."""
    out, last = bytearray(b'\xF0\x00'), 0
    for tick, ev in sorted(((t % length, e) for t, e in events), key=lambda x: x[0]):
        out += E.encode_wait(tick - last) + ev
        last = tick
    out += E.encode_wait(length - last) + b'\xF2'
    return Phrase(data=bytes(out), name=name, measures=measures, timesig=timesig)


def _free_user(style):
    used = {k[1] for k in style.phrases if k[0] == 'U'}
    for n in range(MAX_USER_PHRASES):
        if n not in used:
            return n
    raise ValueError("256 frasi utente gia' usate in questo stile")


RND_VEL = {128: (112, 127), 129: (96, 127), 130: (64, 127), 131: (1, 127)}   # RND1-4 (FUN_8c05ef26, SPEC 4.7)


def velocity(v, rng=None):
    """VELOCITY di step/grid step (manuale p.82): 1-127, oppure 128-131 = RND1-4, estratta all'inserimento."""
    import random
    v = int(v)
    if v in RND_VEL:
        return (rng or random).randint(*RND_VEL[v])
    return max(1, min(127, v))


def _note_ev(note, vel, gate):
    return E.encode_note(max(1, min(E.MAX_GATE, int(gate))), int(note) & 0x7F, max(1, min(127, int(vel))))


def _erased(tick, note, erase, length):
    """[SHIFT] + tasto in registrazione (manuale p.80): (nota, da, a) toglie le note di quell'altezza tra la
    pressione e il rilascio (posizioni nella frase, anche a cavallo della fine)."""
    for n, t0, t1 in erase:
        if n != note:
            continue
        t0, t1 = int(t0) % length, int(t1) % length
        if (t0 <= tick < t1) if t0 <= t1 else (tick >= t0 or tick < t1):
            return True
    return False


def record(style, section, track, notes, mode="replace", q=0, swing=None, erase=(), voice=None, trns=None):
    """Scrive le note registrate [(tick nella frase, nota, velocity, gate)] nella frase della traccia.
    REPLACE e frase preset o vuota: frase utente nuova. erase = [(nota, da, a)] cancellati con [SHIFT] + tasto.
    voice = (MSB, LSB, programma 0-127) e trns = TRNS ON/OFF dal Rec Standby (Patch); None = come la frase.
    Restituisce la chiave della frase."""
    sec = style.sections[section]
    length = sec.length
    key = sec.phrases[track]
    old = style.phrase(key) if key and key[0] == 'U' else None
    events = []
    if mode == "overdub" and old is not None:
        for tick, ev in phrase_events(old):
            if E.is_note(ev[0]) and erase and _erased(tick, E.decode_note(ev)[1], erase, length):
                continue
            if q and E.is_note(ev[0]):
                tick = quantize(tick, q, swing)
            events.append((tick, ev))
    for tick, n, v, g in notes:
        if erase and _erased(int(tick), n, erase, length):
            continue
        events.append((quantize(int(tick), q, swing) if q else int(tick), _note_ev(n, v, g)))
    if old is not None and mode == "overdub":
        new_key = key
    else:
        new_key = ('U', _free_user(style))
    name = old.name if old is not None and new_key == key else f"USER{new_key[1] + 1:03d}"
    ph = build_phrase(events, length, name, sec.measures, sec.timesig)
    _keep_voice(ph, old, voice, trns)
    style.phrases[new_key] = ph
    sec.phrases[track] = new_key
    return new_key


def _keep_voice(ph, old, voice=None, trns=None):
    """Voce e TRNS della frase: quelli del Rec Standby (Patch), altrimenti quelli della frase precedente."""
    if old is not None:
        ph.bank, ph.program, ph.trns = old.bank, old.program, old.trns
    if voice is not None:
        ph.bank, ph.program = (int(voice[0]) & 0x7F, int(voice[1]) & 0x7F), int(voice[2]) & 0x7F
    if trns is not None:
        ph.trns = bool(trns)


def grid_toggle(style, section, track, tick, note, vel=100, gate_pct=80, voice=None, trns=None):
    """GRID STEP: mette o toglie una nota con quella altezza su quel tick. Gate = % della sedicesima;
    vel 128-131 = RND1-4."""
    sec = style.sections[section]
    key = sec.phrases[track]
    old = style.phrase(key) if key and key[0] == 'U' else None
    events = phrase_events(old) if old is not None else []
    hit = [i for i, (t, ev) in enumerate(events) if t == tick and E.is_note(ev[0]) and E.decode_note(ev)[1] == note]
    if hit:
        del events[hit[0]]
    else:
        events.append((tick, _note_ev(note, velocity(vel), max(1, 120 * gate_pct // 100))))
    if old is None:
        key = ('U', _free_user(style))
        name = f"USER{key[1] + 1:03d}"
    else:
        name = old.name
    ph = build_phrase(events, sec.length, name, sec.measures, sec.timesig)
    _keep_voice(ph, old, voice, trns)
    style.phrases[key] = ph
    sec.phrases[track] = key
    return not hit


# ---- STEP RECORD (manuale p.80-83) ----
# STEP con la manopola: 1-59 clock, poi i valori di nota (32esimo .. intero); 1-9999 da tastierino
STEP_VALUES = list(range(1, 60)) + [60, 80, 120, 160, 240, 320, 480, 960, 1920]
# VALUE = KEYBOARD (sed_StepRecCtrlPad @ 8c0d6a20): valore dal tasto premuto, indice = tasto 0..25 da sinistra.
# Tabelle del firmware a 0x80388a82 (pitch bend, short) e 0x80388a68 (CC, byte), qui come formula equivalente.
KEYS = 26


def kb_bend(key, oct_=0):
    """Pitch bend dal tasto (0..25): 341 per semitono, tasto 12 = 0, -4096..+4096; con [OCT UP] tenuto il tasto
    di sinistra vale 0 e si sale fino a +8191, con [OCT DOWN] il tasto 24 vale 0 e si scende fino a -8192
    (manuale p.82-83)."""
    k = max(0, min(KEYS - 1, int(key)))
    v = 4096 if k >= 24 else round((k - 12) * 4096 / 12)
    v += 4096 * (1 if oct_ > 0 else -1 if oct_ < 0 else 0)
    return max(-8192, min(8191, v))


def kb_cc(key):
    """Valore di CC dal tasto (0..25): 0 a sinistra, +5 o +6 a tasto, 127 dal tasto 24."""
    k = max(0, min(KEYS - 1, int(key)))
    return 127 if k >= 24 else (k * 128 + 12) // 24 if k else 0


def _edit(style, section, track, fn, voice=None, trns=None):
    """Applica fn alla lista [(tick, evento)] della frase utente della traccia (nuova se manca) e la riscrive."""
    sec = style.sections[section]
    key = sec.phrases[track]
    old = style.phrase(key) if key and key[0] == 'U' else None
    events = phrase_events(old) if old is not None else []
    events = fn(events, sec.length)
    if old is None:
        key = ('U', _free_user(style))
        name = f"USER{key[1] + 1:03d}"
    else:
        name = old.name
    ph = build_phrase(events, sec.length, name, sec.measures, sec.timesig)
    _keep_voice(ph, old, voice, trns)
    style.phrases[key] = ph
    sec.phrases[track] = key
    return key


def _kind(ev):
    """'note', 'pb', ('cc', numero) o None."""
    if E.is_note(ev[0]):
        return 'note'
    if ev[0] == E.BEND:
        return 'pb'
    if ev[0] == E.CC:
        return ('cc', ev[1])
    return None


def step_notes(style, section, track, tick, notes, step, gate_pct, voice=None, trns=None):
    """STEP, EVENT TYPE NOTE: l'accordo [(nota, velocity 1-131)] va alla posizione con gate = step x GATE TIME %
    (1-200). Le note si inseriscono al rilascio dei tasti (lo decide l'interfaccia)."""
    gate = max(1, int(step) * max(1, min(200, int(gate_pct))) // 100)
    def fn(evs, length):
        if not 0 <= tick < length:
            raise ValueError("POINTER oltre la lunghezza")
        return evs + [(tick, _note_ev(n, velocity(v), gate)) for n, v in notes]
    return _edit(style, section, track, fn, voice, trns)


def step_tie(style, section, track, tick, end, gate_pct):
    """[F2] TIE: le note alla posizione tick (l'ultimo inserimento) durano fino a end, con GATE TIME %."""
    def fn(evs, length):
        out = []
        for t, ev in evs:
            if t == tick and E.is_note(ev[0]):
                g, n, v = E.decode_note(ev)
                ev = _note_ev(n, v, max(1, (int(end) - tick) * max(1, min(200, int(gate_pct))) // 100))
            out.append((t, ev))
        return out
    return _edit(style, section, track, fn)


def step_data(style, section, track, tick, kind, value, cc=0, voice=None, trns=None):
    """STEP, EVENT TYPE PITCH BEND (-8192..8191) o CC[cc] (0-127): un evento alla posizione; uno dello stesso
    tipo gia' presente li' viene sostituito."""
    if kind == 'pb':
        ev, k = E.encode_bend(max(-8192, min(8191, int(value))) + 8192), 'pb'
    else:
        ev, k = E.encode_cc(int(cc), max(0, min(127, int(value)))), ('cc', int(cc) & 0x7F)
    def fn(evs, length):
        if not 0 <= tick < length:
            raise ValueError("POINTER oltre la lunghezza")
        return [(t, e) for t, e in evs if not (t == tick and _kind(e) == k)] + [(tick, ev)]
    return _edit(style, section, track, fn, voice, trns)


def step_delete(style, section, track, tick, kind='note', cc=0):
    """[F3] DELETE / [F4] BACK DELETE: toglie gli eventi del tipo scelto (note, pb, CC[cc]) alla posizione."""
    k = ('cc', int(cc) & 0x7F) if kind == 'cc' else kind
    return _edit(style, section, track, lambda evs, length: [(t, e) for t, e in evs if not (t == tick and _kind(e) == k)])


def phrase_ctrl(ph):
    """[(tick, 'pb', valore) | (tick, numero CC, valore)] di una frase, per il grafico dello step record."""
    out = []
    for tick, ev in phrase_events(ph):
        if ev[0] == E.BEND:
            out.append((tick, 'pb', (ev[1] | ev[2] << 7) - 8192))
        elif ev[0] == E.CC:
            out.append((tick, ev[1], ev[2]))
    return out


# 39 codici di tempo di misura del firmware (tabella a 0x8038bf8c): 1/16..16/16, 1/8..16/8, 1/4..7/4
METERS = [((n - 1) << 3) | 1 for n in range(1, 17)] + [((n - 1) << 3) | 2 for n in range(1, 17)] + \
         [((n - 1) << 3) | 4 for n in range(1, 8)]


def set_meter(style, section, code):
    """METER della section (pagina PATTERN Play, [F1] + Knob 1). Le frasi tengono il proprio tempo di misura."""
    if code not in METERS:
        raise ValueError("tempo di misura non valido")
    style.sections[section].timesig = code


def set_patch(style, section, track, key=None, shift=None, assign=False):
    """PATTERN Patch (manuale p.75): PHRASE CAT./PHRASE NO. (key = None, ('U', n) o la frase preset gia' presente)
    e NOTE SHIFT (-127..127) della traccia nella section."""
    sec = style.sections[section]
    if assign:
        sec.phrases[track] = key
    if shift is not None:
        sec.patch2[track] = max(-127, min(127, int(shift)))


def set_length(style, section, measures):
    """LENGTH della section (1-256 misure). Le frasi non cambiano: girano alla propria lunghezza (SPEC 4.10)."""
    style.sections[section].measures = max(1, min(256, int(measures)))


def clear_track(style, section, track):
    style.sections[section].phrases[track] = None


# ---- salvataggio del prototipo (non e' il formato della macchina) ----
def style_to_json(st):
    import dataclasses
    return {
        "format": "rs7k-proto-style-1", "name": st.name, "number": st.number, "tempo": st.tempo,
        "transpose": st.transpose, "mutes": st.mutes, "arp": dataclasses.asdict(st.arp),
        "sections": [{"timesig": s.timesig, "measures": s.measures,
                      "phrases": [list(k) if k else None for k in s.phrases]} for s in st.sections],
        "phrases": [{"key": list(k), "name": p.name, "measures": p.measures, "timesig": p.timesig,
                     "bank": list(p.bank), "program": p.program, "trns": p.trns,
                     "data": p.data.hex()} for k, p in st.phrases.items()],
        "params": [dataclasses.asdict(p) for p in st.params],
    }


def style_from_json(d):
    from .arp import ArpParams
    from .song import TrackParams, GridSlot
    if d.get("format") != "rs7k-proto-style-1":
        raise ValueError("non e' un file di stile del prototipo")
    st = Style(name=d["name"], number=d.get("number", 0), tempo=d["tempo"], transpose=d.get("transpose", 0x40))
    st.mutes = list(d.get("mutes", st.mutes))
    st.arp = ArpParams(**d.get("arp", {}))
    for s, sd in zip(st.sections, d["sections"]):
        s.timesig, s.measures = sd["timesig"], sd["measures"]
        s.phrases = [tuple(k) if k else None for k in sd["phrases"]]
    for pd in d["phrases"]:
        st.phrases[tuple(pd["key"])] = Phrase(data=bytes.fromhex(pd["data"]), name=pd["name"],
                                             measures=pd["measures"], timesig=pd["timesig"],
                                             bank=tuple(pd.get("bank", (0, 0))), program=pd.get("program", 0),
                                             trns=pd.get("trns"))
    for t, pd in enumerate(d["params"][:16]):
        grid = [GridSlot(**g) for g in pd.pop("grid")]
        st.params[t] = TrackParams(**pd, grid=grid)
    return st
