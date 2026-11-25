"""Test della registrazione Pattern (rs7k/record.py)."""
import json
import unittest

from rs7k import record as R
from rs7k.gui import State


class TestRecord(unittest.TestCase):
    def test_quantize(self):
        self.assertEqual([R.quantize(t, 3) for t in (0, 50, 61, 170, 250)], [0, 0, 120, 120, 240])
        self.assertEqual([R.quantize(t, 3, 60) for t in (0, 120, 240, 360)], [0, 144, 240, 384])
        self.assertEqual([R.quantize(t, 2, 75) for t in (0, 80, 160)], [0, 80, 180])

    def test_replace_overdub_grid_e_json(self):
        st = R.new_style(0)
        k = R.record(st, 0, 9, [(0, 36, 100, 60), (475, 38, 110, 60)], 'replace', q=5)
        R.record(st, 0, 9, [(250, 42, 80, 30)], 'overdub', q=3)
        self.assertEqual(R.phrase_notes(st.phrase(k)), [(0, 36, 100, 60), (240, 42, 80, 30), (480, 38, 110, 60)])
        self.assertTrue(R.grid_toggle(st, 0, 2, 240, 60))
        self.assertFalse(R.grid_toggle(st, 0, 2, 240, 60))
        s2 = R.style_from_json(json.loads(json.dumps(R.style_to_json(st))))
        self.assertEqual(R.phrase_notes(s2.phrase(s2.sections[0].phrases[9])), R.phrase_notes(st.phrase(k)))

    def test_velocity_rnd(self):
        import random
        rng = random.Random(1)
        self.assertEqual(R.velocity(200), 127)
        self.assertEqual(R.velocity(0), 1)
        for v, (lo, hi) in R.RND_VEL.items():
            self.assertTrue(all(lo <= R.velocity(v, rng) <= hi for _ in range(50)))

    def test_cancella_con_shift(self):
        st = R.new_style(0)
        k = R.record(st, 0, 0, [(0, 60, 100, 60), (480, 60, 100, 60), (480, 62, 100, 60)])
        R.record(st, 0, 0, [(960, 60, 90, 60)], 'overdub', erase=[(60, 400, 1000)])
        self.assertEqual(R.phrase_notes(st.phrase(k)), [(0, 60, 100, 60), (480, 62, 100, 60)])
        L = st.sections[0].length                          # tratto a cavallo della fine della frase
        R.record(st, 0, 0, [], 'overdub', erase=[(60, L - 10, 10)])
        self.assertEqual(R.phrase_notes(st.phrase(k)), [(480, 62, 100, 60)])

    def test_voce_e_trns(self):
        from rs7k.pattern import PatternEngine
        st = R.new_style(0)
        k = R.record(st, 0, 3, [(0, 60, 100, 60)], voice=(63, 0, 5), trns=False)
        ph = st.phrase(k)
        self.assertEqual((ph.bank, ph.program, ph.trns), ((63, 0), 5, False))
        k2 = R.record(st, 0, 3, [(0, 62, 100, 60)])          # REPLACE senza Patch: tiene voce e TRNS
        self.assertEqual((st.phrase(k2).bank, st.phrase(k2).trns), ((63, 0), False))
        R.grid_toggle(st, 0, 3, 120, 64, vel=131)
        s2 = R.style_from_json(json.loads(json.dumps(R.style_to_json(st))))
        self.assertEqual(s2.phrase(k2).trns, False)
        st.params[3].transpose_enabled = True
        PatternEngine(st, 0)._start_track(3)
        self.assertFalse(st.params[3].transpose_enabled)

    def test_step_record(self):
        st = R.new_style(0)
        R.step_notes(st, 0, 1, 0, [(60, 100), (64, 90)], 480, 80)          # accordo, 1/4, gate 80%
        R.step_notes(st, 0, 1, 480, [(62, 100)], 240, 80)
        R.step_tie(st, 0, 1, 480, 960, 80)                                   # 1/8 + TIE 1/8 = 1/4
        k = st.sections[0].phrases[1]
        self.assertEqual(R.phrase_notes(st.phrase(k)), [(0, 60, 100, 384), (0, 64, 90, 384), (480, 62, 100, 384)])
        R.step_delete(st, 0, 1, 0)
        self.assertEqual([n[0] for n in R.phrase_notes(st.phrase(k))], [480])
        R.step_data(st, 0, 1, 120, 'pb', R.kb_bend(0, 1))
        R.step_data(st, 0, 1, 120, 'pb', -8192)                              # stesso punto: sostituito
        R.step_data(st, 0, 1, 120, 'cc', R.kb_cc(24), cc=7)
        self.assertEqual(R.phrase_ctrl(st.phrase(k)), [(120, 'pb', -8192), (120, 7, 127)])
        R.step_delete(st, 0, 1, 120, 'cc', 7)
        self.assertEqual(R.phrase_ctrl(st.phrase(k)), [(120, 'pb', -8192)])
        with self.assertRaises(ValueError):
            R.step_notes(st, 0, 1, st.sections[0].length, [(60, 100)], 120, 80)

    def test_tastiera_pb_cc(self):
        """Formule uguali alle tabelle del firmware (0x80388a82, 0x80388a68), confrontate se il .PGM c'e'."""
        import os, struct
        pgm = os.path.join(os.path.dirname(__file__), '..', '..', 'Firmware', '0532OS_.PGM')
        if not os.path.exists(pgm):
            self.skipTest("firmware assente")
        d = open(pgm, 'rb').read()
        o = lambda a: 0x1e0680 + (a - 0x80200000)
        self.assertEqual([R.kb_bend(k) for k in range(26)], list(struct.unpack('>26h', d[o(0x80388a82):o(0x80388a82) + 52])))
        self.assertEqual([R.kb_cc(k) for k in range(26)], list(d[o(0x80388a68):o(0x80388a68) + 26]))
        self.assertEqual((R.kb_bend(0, 1), R.kb_bend(24, 1), R.kb_bend(24, -1), R.kb_bend(0, -1)), (0, 8191, 0, -8192))

    def test_server(self):
        s = State()
        s.new_style()
        s.record_op({"record": {"section": 0, "track": 0, "notes": [[0, 60, 100, 100]]}})
        self.assertEqual(s.phrase_notes(0)["notes"], [(0, 60, 100, 100)])
        self.assertTrue(s.render()["events"])


if __name__ == '__main__':
    unittest.main()
