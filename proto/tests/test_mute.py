"""Test di mute, solo e scene (SPEC 4.12). Esecuzione: cd proto && python3 -m unittest -v"""
import os
import unittest

from rs7k import events as E
from rs7k.engine import Engine
from rs7k.song import Song, Scene, TrackParams
from rs7k.pattern import load_styles
from rs7k.chain import load_chains, ChainEngine

DEMO = os.path.join(os.path.dirname(__file__), '..', '..', 'RS7000FGrp', 'AUTOLD_1.R2A')
DEMO2 = os.path.join(os.path.dirname(__file__), '..', '..', 'RS7000FGrp', 'RS7000 Original CD', 'AUTOLD_2.R2A')
BAR = 1920


def track(notes, gate=400, end=None):
    out, last = bytearray(), 0
    for tick, n in sorted(notes):
        out += E.encode_wait(tick - last) + E.encode_note(gate, n, 100)
        last = tick
    if end is not None:
        out += E.encode_wait(end - last)
    return bytes(out) + b'\xF2'


def song2(**kw):
    """Traccia 0: nota 60 ogni 480 tick per una misura; traccia 1: nota 70 ogni 480 tick."""
    s = Song(**kw)
    s.tracks[0] = track([(i * 480, 60) for i in range(4)])
    s.tracks[1] = track([(i * 480, 70) for i in range(4)])
    s.params = {0: TrackParams(channel=0), 1: TrackParams(channel=1)}
    return s


def scene_ev(kind, value):
    return bytes((E.SCENE, kind, (value >> 14) & 3, (value >> 7) & 0x7F, value & 0x7F))


def ons(eng, tr=None):
    return [(t, d[1]) for t, x, d in eng.out if d[0] & 0xF0 == 0x90 and d[2] and (tr is None or x == tr)]


def offs(eng):
    return [(t, d[1]) for t, _, d in eng.out if d[0] & 0xF0 == 0x90 and d[2] == 0]


class TestMute(unittest.TestCase):
    def test_bit_a_uno_e_muto(self):
        eng = Engine(song2(mute_state=0b10))
        eng.run()
        self.assertEqual(ons(eng, 1), [])
        self.assertEqual(len(ons(eng, 0)), 4)

    def test_mute_spegne_le_note_e_lo_smute_non_le_riaccende(self):
        eng = Engine(song2())
        eng.run(max_ticks=100)
        eng.set_mute(0b1)
        self.assertIn((100, 60), offs(eng))             # note-off subito, non a fine gate (400)
        eng.run(max_ticks=600)
        eng.set_mute(0)
        eng.run()
        self.assertEqual(ons(eng, 0), [(0, 60), (960, 60), (1440, 60)])
        self.assertNotIn((400, 60), offs(eng))           # la nota tolta non manda un secondo note-off

    def test_solo(self):
        eng = Engine(song2(mute_state=0b1))
        eng.set_solo(0)                                  # il solo vince sul mute
        eng.run(max_ticks=500)
        eng.set_solo(None)                               # torna il mute della memoria
        eng.run()
        self.assertEqual(ons(eng, 0), [(0, 60), (480, 60)])
        self.assertEqual(ons(eng, 1), [(960, 70), (1440, 70)])

    def test_memorie_e_maschere_fisse(self):
        eng = Engine(song2(mutes=[0b10, 0, 0, 0, 0]))
        eng.load_mute(0)
        self.assertEqual(eng.muted, {1})
        eng.load_mute(0x83)                              # FF00: tracce 9-16
        self.assertEqual(eng.muted, set(range(8, 16)))
        eng.load_mute(0x81)
        self.assertEqual(eng.muted, set(range(16)))
        eng.load_mute(0x84)
        self.assertEqual(eng.muted, set())


class TestScene(unittest.TestCase):
    def test_scena_carica_parametri_tempo_e_mute(self):
        p0 = TrackParams(vel_offset=-50)
        sc = Scene(tempo=900, transpose=0x40 + 2, mute=0b10, params=[p0] + [TrackParams() for _ in range(15)])
        s = song2(scenes=[sc, None, None, None, None])
        s.params[0].channel = 5
        eng = Engine(s)
        eng.load_scene(0)
        eng.run()
        self.assertEqual(eng.tempo, 900)
        self.assertEqual(ons(eng), [(0, 62), (480, 62), (960, 62), (1440, 62)])
        self.assertTrue(all(d[2] == 50 for _, _, d in eng.out if d[2]))
        self.assertTrue(all(d[0] & 0xF == 5 for _, _, d in eng.out))   # il canale resta
        eng.load_scene(1)                                # scena vuota: nulla
        self.assertEqual(eng.tempo, 900)

    def test_traccia_scene_della_song(self):
        st = b'\xF0\x00' + scene_ev(2, 0b1) + E.encode_wait(960) + scene_ev(1, 0) + b'\xF2'
        eng = Engine(song2(scene_track=st, mutes=[0b10, 0, 0, 0, 0]))
        eng.run()
        self.assertEqual(ons(eng, 0), [(960, 60), (1440, 60)])   # memoria 0 = 0b10: smuta 0, muta 1
        self.assertEqual(ons(eng, 1), [(0, 70), (480, 70)])
        self.assertEqual([(t, k, v) for t, k, v in eng.scene_log], [(0, 2, 1), (960, 1, 0)])

    def test_valore_su_tre_byte(self):
        eng = Engine(song2(scene_track=b'\xF0\x00' + scene_ev(2, 0xFFCF) + b'\xF2'))
        eng.run(max_ticks=1)
        self.assertEqual(eng.muted, set(range(16)) - {4, 5})


@unittest.skipUnless(os.path.exists(DEMO) and os.path.exists(DEMO2), 'file demo non presenti')
class TestSceneDemo(unittest.TestCase):
    def test_scene_dello_stile(self):
        st = load_styles(DEMO)[0]
        self.assertEqual(st.mutes, [0x0802, 0x0919, 0x8002, 0x3003, 0])
        self.assertEqual([s.mute for s in st.scenes], [0, 0x8002, 0, 0x3003, 0])
        self.assertTrue(all(s.tempo == 1400 and s.transpose == 0x40 for s in st.scenes))
        self.assertTrue(all(s is None for x in load_styles(DEMO)[1:] for s in x.scenes))

    def test_catena_con_mute_a_tempo(self):
        styles, ch = load_styles(DEMO2), load_chains(DEMO2)[0]
        eng = ChainEngine(styles, ch)
        eng.run(max_ticks=200 * BAR)
        self.assertEqual(eng.scene_log[:2], [(0, 1, 4), (0, 0, 4)])
        stutter = [(t, v) for t, k, v in eng.scene_log if k == 2][:4]
        self.assertEqual([v for _, v in stutter], [0xFFCF, 0, 0xFFCF, 0])
        self.assertEqual(stutter[1][0] - stutter[0][0], 240)
        # nessuna nota esce da una traccia mentre e' muta
        muted_at = dict()
        for t, m in eng.mute_log:
            muted_at[t] = m
        times = sorted(muted_at)
        import bisect
        for tick, tr, d in eng.out:
            if tr >= 0 and d[0] & 0xF0 == 0x90 and d[2]:
                cur = muted_at[times[bisect.bisect_right(times, tick) - 1]]
                self.assertNotIn(tr, cur, (tick, tr))


if __name__ == '__main__':
    unittest.main()
