"""Prove sui file reali della raccolta `Online_Yamaha RS7000/` (se presente): 12 catene dei CD demo e stili di terzi.
Esecuzione: cd proto && python3 -m unittest -v"""
import bisect
import glob
import os
import unittest

from rs7k.chain import load_chains, ChainEngine, STYLE_END
from rs7k.pattern import load_styles, PatternEngine

ROOT = os.path.join(os.path.dirname(__file__), '..', '..', 'Online_Yamaha RS7000')
CDS = os.path.join(ROOT, '001 Factory CDs', 'Yamaha RS7000 BURN')
THIRD = os.path.join(ROOT, '004 Misc', '3rd Party Styles')
BAR = 1920

# file, misure fino a END, eventi F9 della traccia scene (verificati sul prototipo, 2026-11-24)
CHAINS = [
    ('01BIGBT4.R2A', 127, 46), ('02BREKTR.R2A', 91, 29), ('03MINML2.R2A', 76, 54), ('04EUROBT.R2A', 91, 14),
    ('05DREMDN.R2A', 89, 22), ('06AMBHUS.R2A', 108, 14), ('07IBIZA.R2A', 93, 38), ('08AMBPS2.R2A', 75, 6),
    ('09FLPHP3.R2A', 80, 13), ('10MADHOP.R2A', 79, 27), ('11INTLHP.R2A', 73, 24), ('12FUNKRB.R2A', 77, 27),
]


@unittest.skipUnless(os.path.isdir(CDS), 'raccolta Online_Yamaha RS7000 non presente')
class TestCateneDeiCD(unittest.TestCase):
    def test_dodici_catene(self):
        for name, measures, f9 in CHAINS:
            with self.subTest(file=name):
                path = os.path.join(CDS, name)
                styles, chains = load_styles(path), load_chains(path)
                self.assertEqual((len(styles), len(chains)), (1, 1))
                eng = ChainEngine(styles, chains[0])
                eng.run(max_ticks=999 * BAR)
                self.assertTrue(eng.stopped)
                self.assertEqual(eng.chain_log[-1][1], STYLE_END)
                self.assertEqual(eng.measure, measures)
                self.assertEqual(len(eng.scene_log), f9)
                self.assertEqual(eng.unknown, [])
                self.assertEqual(eng.missing_styles, set())
                # tutti i demo sono in 4/4: ogni cambio cade su un confine di misura
                self.assertTrue(all(t % BAR == 0 for t, _, _ in eng.chain_log))
                # nessuna nota esce da una traccia mentre la catena la tiene muta
                times = [t for t, _ in eng.mute_log]
                for tick, tr, d in eng.out:
                    if tr >= 0 and d[0] & 0xF0 == 0x90 and d[2]:
                        muted = eng.mute_log[bisect.bisect_right(times, tick) - 1][1]
                        self.assertNotIn(tr, muted)
                # lo stile ha le memorie di mute e almeno 3 scene
                self.assertGreaterEqual(sum(s is not None for s in styles[0].scenes), 3)


@unittest.skipUnless(os.path.isdir(THIRD), 'stili di terzi non presenti')
class TestStiliDiTerzi(unittest.TestCase):
    def test_solo_frasi_utente(self):
        files = sorted(glob.glob(os.path.join(THIRD, '*.R2P')))
        self.assertEqual(len(files), 3)
        for path in files:
            with self.subTest(file=os.path.basename(path)):
                st = load_styles(path)[0]
                used = [s for s, sec in enumerate(st.sections) if any(sec.phrases)]
                self.assertGreaterEqual(len(used), 8)
                for s in used:
                    eng = PatternEngine(st, section=s)
                    eng.run(max_ticks=st.sections[s].length)
                    # nessuna frase preset (ROM); in TRICORDF una section punta a U256, che nel file non c'e'
                    self.assertEqual({k for k in eng.missing if k[0] == 'P'}, set())
                    self.assertEqual(eng.dropped_notes, 0)


if __name__ == '__main__':
    unittest.main()
