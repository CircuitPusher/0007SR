"""Test del MIDI delay (SPEC 4.13). Esecuzione: cd proto && python3 -m unittest -v"""
import os
import unittest

from rs7k import events as E
from rs7k.engine import Engine, delay_level_factor, MAX_DELAYS
from rs7k.song import Song, TrackParams

FW = os.path.join(os.path.dirname(__file__), '..', '..', 'Firmware', '0532OS_.PGM')
IBIZA = os.path.join(os.path.dirname(__file__), '..', '..', 'Online_Yamaha RS7000', '001 Factory CDs',
                     'Yamaha RS7000 BURN', '07IBIZA.R2A')


def run(notes, end=4000, **params):
    """notes: [(tick, nota, velocity, gate)] sulla traccia 0; restituisce [(on, off, nota, velocity)]."""
    out, last = bytearray(), 0
    for tick, n, v, g in notes:
        out += E.encode_wait(tick - last) + E.encode_note(g, n, v)
        last = tick
    s = Song()
    s.tracks[0] = bytes(out + E.encode_wait(end - last)) + b'\xF2'
    s.params[0] = TrackParams(**params)
    eng = Engine(s)
    eng.run()
    res, open_ = [], {}
    for t, _, d in eng.out:
        if d[2]:
            open_.setdefault(d[1], []).append((t, d[2]))
        else:
            t0, v = open_[d[1]].pop(0)
            res.append((t0, t, d[1], v))
    return sorted(res), eng


class TestDelay(unittest.TestCase):
    def test_esempio_del_manuale(self):
        # manuale p.91-92: velocity 100, livello 60% -> 60, poi +10; FB NOTE +1; FB GATE -50%
        res, _ = run([(0, 60, 100, 240)], delay_time=240, delay_level=60, delay_repeat=3,
                     fb_velocity=10, fb_note=1, fb_gate=-50)
        self.assertEqual(res, [(0, 240, 60, 100), (240, 360, 61, 60), (480, 540, 62, 70), (720, 750, 63, 80)])

    def test_fb_clock_dalla_seconda_ripetizione(self):
        res, _ = run([(0, 60, 100, 30)], delay_time=240, delay_level=100, delay_repeat=3, fb_clock=-50)
        self.assertEqual([r[0] for r in res], [0, 240, 360, 420])

    def test_spento_con_livello_o_ripetizioni_a_zero(self):
        for kw in ({'delay_level': 0, 'delay_repeat': 3}, {'delay_level': 80, 'delay_repeat': 0}):
            res, _ = run([(0, 60, 100, 30)], **kw)
            self.assertEqual(len(res), 1, kw)

    def test_fine_per_velocity_o_nota(self):
        res, _ = run([(0, 60, 100, 30)], delay_level=50, delay_repeat=10, fb_velocity=-30)
        self.assertEqual([r[3] for r in res], [100, 50, 20])          # 20 - 30 <= 0: finisce
        res, _ = run([(0, 125, 100, 30)], delay_level=50, delay_repeat=10, fb_note=2)
        self.assertEqual([r[2] for r in res], [125, 127])             # 129 fuori limite: finisce

    def test_fb_note_rnd(self):
        res, _ = run([(i * 480, 60, 100, 30) for i in range(8)], end=8000,
                     delay_time=60, delay_level=100, delay_repeat=4, fb_note=127)
        rnd = [r[2] for r in res if r[3] != 100 or r[2] != 60]
        self.assertTrue(rnd and all(16 <= n <= 79 for n in rnd))

    def test_beat_stretch_scala_il_tempo(self):
        res, _ = run([(0, 60, 100, 30)], delay_time=240, delay_level=100, delay_repeat=1, ratio=8)   # 200%
        self.assertEqual([r[0] for r in res], [0, 480])

    def test_al_massimo_16_delay(self):
        res, eng = run([(i, 40 + i, 100, 10) for i in range(20)], delay_time=1000, delay_level=100, delay_repeat=1)
        self.assertEqual(len(res), 20 + MAX_DELAYS)

    def test_traccia_muta(self):
        out = bytearray(E.encode_note(30, 60, 100) + E.encode_wait(2000)) + b'\xF2'
        s = Song()
        s.tracks[0] = bytes(out)
        s.params[0] = TrackParams(delay_level=100, delay_repeat=2)
        eng = Engine(s)
        eng.run(max_ticks=10)
        eng.set_mute(1)
        eng.run()
        self.assertEqual([t for t, _, d in eng.out if d[2]], [0])

    @unittest.skipUnless(os.path.exists(FW), 'firmware non presente')
    def test_tabella_livello(self):
        with open(FW, 'rb') as f:
            d = f.read()
        o = 0x1E0680 + 0x8038B878 - 0x80200000
        self.assertEqual([int.from_bytes(d[o + 2 * i:o + 2 * i + 2], 'big') for i in range(128)],
                         [delay_level_factor(i) for i in range(128)])


@unittest.skipUnless(os.path.exists(IBIZA), 'demo IBIZA non presente')
class TestDelayDemo(unittest.TestCase):
    def test_scena_di_ibiza(self):
        from rs7k.pattern import load_styles
        from rs7k.chain import load_chains, ChainEngine
        st = load_styles(IBIZA)
        p = st[0].scenes[0].params[15]
        self.assertEqual((p.delay_time, p.delay_level, p.delay_repeat), (960, 68, 1))
        self.assertEqual(st[0].params[15].delay_level, 0)              # nello stile base e' spento
        eng = ChainEngine(st, load_chains(IBIZA)[0])
        vels = []
        orig = eng._delay_start
        eng._delay_start = lambda *a: (vels.append(a[3]), orig(*a))
        eng.run(max_ticks=999 * 1920)
        self.assertTrue(vels)                                          # la scena 1 accende il delay


if __name__ == '__main__':
    unittest.main()
