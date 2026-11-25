"""Conversione SMF -> Song (formato interno) e uscita del motore -> SMF."""
from . import events as E
from . import smf as S
from .song import PPQN, Song, timesig_code, NUM_TRACKS


def _scale(tick, ppq):
    return (tick * PPQN + ppq // 2) // ppq


def _timesig_list(changes, end_tick):
    """Lista di codici per misura dalle meta 0x58 (tick gia' a 480 PPQN)."""
    from .song import measure_length
    changes = sorted(changes)
    codes, t, m_code = [], 0, timesig_code(4, 4)
    ci = 0
    while t <= end_tick or not codes:
        while ci < len(changes) and changes[ci][0] <= t:
            m_code = changes[ci][1]
            ci += 1
        codes.append(m_code)
        t += measure_length(m_code)
    return codes


def smf_to_song(smf):
    """Una traccia RS7000 per canale MIDI (traccia t = canale t). Tempo -> traccia 0x22.

    Note: on/off accoppiati per (canale, nota) in ordine FIFO; gate = off - on.
    """
    per_ch = {c: [] for c in range(NUM_TRACKS)}   # (tick, ordine, bytes evento)
    tempos, sigs = [], []
    end_tick = 0
    order = 0
    for trk in smf.tracks:
        pending = {}
        for ev in trk:
            tick = _scale(ev.tick, smf.ppq)
            end_tick = max(end_tick, tick)
            order += 1
            if ev.meta == 0x51:
                tempos.append((tick, S.tempo_from_meta(ev.data)))
                continue
            if ev.meta == 0x58:
                num, den = ev.data[0], 2 ** ev.data[1]
                try:
                    sigs.append((tick, timesig_code(num, den)))
                except KeyError:
                    pass                                   # denominatore non supportato
                continue
            if ev.meta >= 0 or not ev.data:
                continue
            st = ev.data[0]
            if st == 0xF0:
                body = ev.data[1:-1] if ev.data.endswith(b'\xF7') else ev.data[1:]
                per_ch[0].append((tick, order, E.encode_sysex(body)))
                continue
            kind, ch = st & 0xF0, st & 0x0F
            if kind == 0x90 and ev.data[2] > 0:
                key = (ch, ev.data[1])
                slot = [tick, ev.data[2], None, ev.data[1]]     # tick, velocity, gate, nota
                per_ch[ch].append((tick, order, slot))
                pending.setdefault(key, []).append(slot)
            elif kind == 0x80 or (kind == 0x90 and ev.data[2] == 0):
                q = pending.get((ch, ev.data[1]))
                if q:
                    slot = q.pop(0)
                    slot[2] = tick - slot[0]
            elif kind == 0xB0:
                per_ch[ch].append((tick, order, E.encode_cc(ev.data[1], ev.data[2])))
            elif kind == 0xC0:
                per_ch[ch].append((tick, order, E.encode_program(ev.data[1])))
            elif kind == 0xE0:
                per_ch[ch].append((tick, order, E.encode_bend(ev.data[1] | (ev.data[2] << 7))))
            elif kind == 0xD0:
                per_ch[ch].append((tick, order, E.encode_chan_at(ev.data[1])))
            elif kind == 0xA0:
                per_ch[ch].append((tick, order, E.encode_poly_at(ev.data[1], ev.data[2])))
        # note senza note-off: gate fino alla fine
        for q in pending.values():
            for slot in q:
                slot[2] = max(1, end_tick - slot[0])

    song = Song()
    for ch, lst in per_ch.items():
        if not lst:
            continue
        lst.sort(key=lambda x: (x[0], x[1]))
        song.tracks[ch] = _build_track(lst, ch)
        song.param(ch)
    tempos.sort()
    if tempos and tempos[0][0] == 0:
        song.tempo = tempos[0][1]
    song.tempo_track = _build_track([(t, i, E.encode_tempo(v)) for i, (t, v) in enumerate(tempos)], None)
    song.timesigs = _timesig_list(sigs, end_tick)
    return song


def _build_track(lst, _ch):
    out = bytearray()
    last = 0
    for tick, _, ev in lst:
        if isinstance(ev, list):                  # nota: [tick, velocity, gate, nota]
            ev = E.encode_note(min(ev[2], E.MAX_GATE), ev[3], ev[1])
        out += E.encode_wait(tick - last) + ev
        last = tick
    return bytes(out) + bytes((E.END,))


def song_from_smf_file(path):
    smf = S.read(path)
    return smf_to_song(smf)


def output_to_smf(out_events, tempo_events, initial_tempo, timesigs=None):
    """Uscita del motore -> SMF formato 1: traccia 0 tempo, poi una traccia per traccia RS7000.

    out_events: lista di (tick, traccia, bytes MIDI). tempo_events: lista di (tick, tempo 0,1 BPM).
    """
    smf = S.Smf(ppq=PPQN, fmt=1)
    t0 = [S.SmfEvent(0, S.tempo_meta(initial_tempo), 0x51)]
    t0 += [S.SmfEvent(t, S.tempo_meta(v), 0x51) for t, v in tempo_events]
    smf.tracks.append(t0)
    by_track = {}
    for tick, trk, data in out_events:
        if data[0] == 0xF8:
            continue
        by_track.setdefault(trk, []).append(S.SmfEvent(tick, bytes(data)))
    for trk in sorted(by_track):
        smf.tracks.append(by_track[trk])
    return smf
