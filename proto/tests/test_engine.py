"""Test del prototipo. Esecuzione: cd proto && python3 -m unittest -v"""
import os
import tempfile
import unittest

from rs7k import convert, events as E, smf as S
from rs7k.engine import Engine, grid_slot, MAX_VOICES
from rs7k.song import Song, TrackParams, GridSlot, gate_percent_factor, timesig_code, measure_length

FW = os.path.join(os.path.dirname(__file__), '..', '..', 'Firmware', '0532OS_.PGM')


def _rom(addr, n):
    with open(FW, 'rb') as f:
        data = f.read()
    o = 0x1E0680 + addr - 0x80200000
    return data[o:o + n]


def make_song(notes, params=None, track=0, end=None):
    """Song con una traccia da una lista di (tick, nota, vel, gate)."""
    out, last = bytearray(), 0
    for tick, n, v, g in sorted(notes):
        out += E.encode_wait(tick - last) + E.encode_note(g, n, v)
        last = tick
    if end is not None:
        out += E.encode_wait(end - last)
    out.append(E.END)
    s = Song()
    s.tracks[track] = bytes(out)
    s.params[track] = params or TrackParams(channel=track)
    return s


def note_pairs(out):
    """[(on, off, nota, vel)] dall'uscita del motore."""
    open_, res = {}, []
    for tick, _, d in out:
        if d[0] & 0xF0 != 0x90:
            continue
        key = (d[0], d[1])
        if d[2]:
            open_.setdefault(key, []).append((tick, d[2]))
        else:
            on, v = open_[key].pop(0)
            res.append((on, tick, d[1], v))
    return sorted(res)


class TestEventi(unittest.TestCase):
    def test_wait(self):
        for n in (0, 1, 31, 32, 127, 128, 4095, 4096, 10000):
            tot = sum(E.wait_value(ev) for ev in E.iter_events(E.encode_wait(n) + b'\xF2') if E.is_wait(ev[0]))
            self.assertEqual(tot, n)

    def test_note(self):
        for g in (0, 15, 16, 2047, 2048, 123456, E.MAX_GATE):
            ev = E.encode_note(g, 60, 100)
            self.assertEqual(len(ev), 1 + E.data_len(ev[0]))
            self.assertEqual(E.decode_note(ev), (g, 60, 100))

    def test_lettore_salta_dati_isolati(self):
        data = bytes((0x05, 0x83, 0x10, 0xC4, 60, 100, 0xF2))
        evs = list(E.iter_events(data))
        self.assertEqual([e[0] for e in evs], [0x83, 0xC4, 0xF2])

    def test_sysex(self):
        data = E.encode_wait(0) + E.encode_sysex(b'\x43\x10\x4C') + b'\xF2'
        evs = list(E.iter_events(data))
        self.assertEqual(evs[1], b'\xF6\x43\x10\x4C')


@unittest.skipUnless(os.path.exists(FW), "firmware non presente")
class TestTabelleFirmware(unittest.TestCase):
    def test_percentuale_gate(self):
        raw = _rom(0x8038B878, 402)
        rom = [int.from_bytes(raw[2 * i:2 * i + 2], 'big') for i in range(201)]
        self.assertEqual(rom, [gate_percent_factor(i) for i in range(201)])

    def test_slot_grid(self):
        rom = list(_rom(0x8038C3D4, 480))
        rom[465:] = [0] * 15          # nel firmware le ultime 15 voci tornano a 0
        self.assertEqual(rom[:465], [grid_slot(i * 4) for i in range(465)])

    def test_rapporti(self):
        from rs7k.song import RATIO_TABLE
        self.assertEqual(list(_rom(0x80389298, 11)), list(RATIO_TABLE))

    def test_lunghezze_misura(self):
        raw = _rom(0x8038C034, 2 * 0x80)
        codes = list(_rom(0x8038BF8C, 39))      # i 39 codici validi
        for code in codes:
            self.assertEqual(int.from_bytes(raw[2 * code:2 * code + 2], 'big'), measure_length(code))


class TestMotore(unittest.TestCase):
    def test_neutro_tempi_esatti(self):
        notes = [(0, 60, 100, 240), (480, 62, 90, 10), (500, 64, 80, 3000), (1920 * 3 + 7, 65, 70, 1)]
        out = Engine(make_song(notes)).run()
        self.assertEqual(note_pairs(out), [(t, t + g, n, v) for t, n, v, g in notes])

    def test_swing(self):
        notes = [(i * 120, 60, 100, 60) for i in range(8)]
        out = Engine(make_song(notes, TrackParams(swing=20))).run()
        got = note_pairs(out)
        for i, (on, off, _, _) in enumerate(got):
            self.assertEqual(on, i * 120 + (20 if i % 2 else 0))
            self.assertEqual(off - on, 60 + 20 if i % 2 == 0 else 60 - 20)

    def test_shift(self):
        notes = [(480, 60, 100, 100), (960, 62, 100, 100)]
        got = note_pairs(Engine(make_song(notes, TrackParams(clock_shift=3))).run())
        self.assertEqual([p[0] for p in got], [495, 975])
        self.assertEqual([p[1] - p[0] for p in got], [100, 100])

    def test_shift_negativo_in_ritardo(self):
        # la prima nota cadrebbe a -10: suona subito, ma il note-off resta al tempo assoluto (90)
        notes = [(0, 60, 100, 100), (480, 62, 100, 100)]
        got = note_pairs(Engine(make_song(notes, TrackParams(clock_shift=-2))).run())
        self.assertEqual(got[0][:2], (0, 90))
        self.assertEqual(got[1][:2], (470, 570))

    def test_gate_percento(self):
        got = note_pairs(Engine(make_song([(0, 60, 100, 200)], TrackParams(gate_pct=50))).run())
        self.assertEqual(got[0][1], (200 * gate_percent_factor(50)) >> 8)

    def test_rapporto_doppia_velocita(self):
        notes = [(i * 480, 60 + i, 100, 240) for i in range(4)]
        got = note_pairs(Engine(make_song(notes, TrackParams(ratio=2))).run())   # 6/12
        self.assertEqual([p[0] for p in got], [0, 240, 480, 720])
        self.assertEqual({p[1] - p[0] for p in got}, {120})

    def test_rapporto_resto(self):
        # x9/12: 100 tick -> 75; il resto viene portato avanti
        notes = [(i * 7, 60 + i, 100, 1) for i in range(5)]
        got = note_pairs(Engine(make_song(notes, TrackParams(ratio=4))).run())
        self.assertEqual([p[0] for p in got], [0, 5, 10, 15, 21])

    def test_grid_groove(self):
        p = TrackParams()
        p.grid[1] = GridSlot(note=12, clock=5, gate=10, vel=-20)
        got = note_pairs(Engine(make_song([(0, 60, 100, 50), (120, 60, 100, 50)], p)).run())
        self.assertEqual(got[0], (0, 50, 60, 100))
        self.assertEqual(got[1], (125, 185, 72, 80))

    def test_velocity_e_note_limiti(self):
        p = TrackParams(vel_offset=50, note_shift=20)
        got = note_pairs(Engine(make_song([(0, 120, 100, 10)], p)).run())
        self.assertEqual(got[0][3], 127)          # velocity limitata a 127
        self.assertEqual(got[0][2], 140 - 24)     # 140 -> 128 -> 116 (avvolgimento d'ottava)

    def test_trasposizione_globale(self):
        s = make_song([(0, 60, 100, 10)])
        s.transpose = 0x40 + 5
        self.assertEqual(note_pairs(Engine(s).run())[0][2], 65)

    def test_note_aggiuntive(self):
        p = TrackParams(interval1=4, interval2=7, octave=1)
        got = note_pairs(Engine(make_song([(0, 60, 100, 30)], p)).run())
        self.assertEqual(sorted(x[2] for x in got), [60, 64, 67, 72])
        # le note aggiuntive finiscono un tick dopo la principale (gate senza il residuo del contatore)
        self.assertEqual({x[2]: x[1] for x in got}, {60: 30, 64: 31, 67: 31, 72: 31})

    def test_loop(self):
        s = make_song([(0, 60, 100, 10)], TrackParams(play_loop=True), end=480)
        got = note_pairs(Engine(s).run(max_ticks=1500))
        # dopo F2 il lettore riparte al tick successivo: il primo evento di ogni giro esce 1 tick in ritardo,
        # ma il tempo resta assoluto (nessun accumulo) e il note-off resta al suo posto
        self.assertEqual([p[0] for p in got], [0, 481, 961, 1441])
        self.assertEqual([p[1] for p in got], [10, 490, 970, 1450])

    def test_lista_piena(self):
        notes = [(0, n % 128, 100, 1000) for n in range(MAX_VOICES + 6)]
        eng = Engine(make_song(notes))
        eng.run()
        self.assertEqual(eng.dropped_notes, 6)

    def test_clock(self):
        eng = Engine(make_song([(0, 60, 100, 479)]), send_clock=True)
        eng.run()
        self.assertEqual(sum(1 for _, _, d in eng.out if d == b'\xF8'), 24)

    def test_tempo_misure(self):
        s = make_song([(0, 60, 100, 10), (2 * 1440 + 100, 62, 100, 10)])
        s.timesigs = [timesig_code(3, 4)] * 2 + [timesig_code(4, 4)]
        got = note_pairs(Engine(s).run())
        self.assertEqual(got[1][0], 2980)


class TestSmf(unittest.TestCase):
    def _smf(self):
        tr0 = [S.SmfEvent(0, S.tempo_meta(1200), 0x51), S.SmfEvent(0, bytes((4, 2, 24, 8)), 0x58),
               S.SmfEvent(1920, S.tempo_meta(1400), 0x51)]
        tr1 = []
        for i in range(16):
            t = i * 96 + (i % 3) * 7
            tr1 += [S.SmfEvent(t, bytes((0x90, 48 + i, 64 + i))), S.SmfEvent(t + 40 + i * 5, bytes((0x80, 48 + i, 0)))]
        tr1 += [S.SmfEvent(100, bytes((0xB0, 7, 99))), S.SmfEvent(300, bytes((0xE0, 0, 80)))]
        tr2 = [S.SmfEvent(0, bytes((0x99, 36, 127))), S.SmfEvent(1, bytes((0x89, 36, 0))),
               S.SmfEvent(960, bytes((0x99, 38, 100))), S.SmfEvent(965, bytes((0x99, 38, 0)))]
        return S.Smf(ppq=96, fmt=1, tracks=[tr0, tr1, tr2])

    def test_andata_e_ritorno(self):
        with tempfile.TemporaryDirectory() as d:
            src, dst = os.path.join(d, 'in.mid'), os.path.join(d, 'out.mid')
            S.write(self._smf(), src)
            song = convert.song_from_smf_file(src)
            self.assertEqual(song.tempo, 1200)
            self.assertEqual(sorted(song.tracks), [0, 9])
            eng = Engine(song)
            eng.run()
            S.write(convert.output_to_smf(eng.out, eng.tempo_changes, song.tempo), dst)
            back = S.read(dst)
        # note attese (scalate 96 -> 480 PPQN)
        exp = []
        for i in range(16):
            t = (i * 96 + (i % 3) * 7) * 5
            exp.append((t, t + (40 + i * 5) * 5, 48 + i, 64 + i))
        exp += [(0, 5, 36, 127), (4800, 4825, 38, 100)]
        got = []
        for trk in back.tracks[1:]:
            got += note_pairs([(e.tick, 0, e.data) for e in trk if e.meta < 0])
        self.assertEqual(sorted(got), sorted(exp))
        self.assertIn((9600, 1400), eng.tempo_changes)
        cc = [(e.tick, e.data) for trk in back.tracks for e in trk if e.data[:1] == b'\xB0']
        self.assertEqual(cc, [(500, bytes((0xB0, 7, 99)))])


if __name__ == '__main__':
    unittest.main()
