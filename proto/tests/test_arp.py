"""Test dell'arpeggio (SPEC 4.7). Esecuzione: cd proto && python3 -m unittest -v"""
import os
import unittest

from rs7k import events as E
from rs7k.arp import Arpeggiator, ArpParams, UP, DOWN, ALTER1, ALTER2, RANDOM
from rs7k.engine import Engine
from rs7k.pattern import load_styles
from rs7k.song import Song, TrackParams

DEMO = os.path.join(os.path.dirname(__file__), '..', '..', 'RS7000FGrp', 'AUTOLD_1.R2A')


def seq(t, notes=(64, 60, 67), sort=True, octaves=2, n=12):
    a = Arpeggiator(ArpParams(type=t, sort=sort, hold=False, octaves=octaves))
    for x in notes:
        a.press(x)
    return [a.next_note() for _ in range(n)]


class TestNote(unittest.TestCase):
    def test_up(self):
        self.assertEqual(seq(UP), [60, 64, 67, 72, 76, 79] * 2)

    def test_down_parte_dalla_prima_nota_all_ottava_alta(self):
        # dopo il reset: lista[0] all'ottava OCT RANGE - 1 (seq_ArpGetNote), poi scende
        self.assertEqual(seq(DOWN), [72, 67, 64, 60, 79, 76, 72, 67, 64, 60, 79, 76])
        self.assertEqual(seq(DOWN, octaves=1, n=5), [60, 67, 64, 60, 67])

    def test_alter1_e_alter2(self):
        self.assertEqual(seq(ALTER1), [60, 64, 67, 72, 76, 79, 76, 72, 67, 64, 60, 64])
        self.assertEqual(seq(ALTER2), [60, 64, 67, 72, 76, 79, 79, 76, 72, 67, 64, 60])
        self.assertEqual(seq(ALTER1, notes=(60,), octaves=1, n=4), [60] * 4)   # una nota: si ripete

    def test_sort_off_ordine_di_pressione(self):
        self.assertEqual(seq(UP, sort=False, octaves=1, n=6), [64, 60, 67, 64, 60, 67])

    def test_random_nei_limiti(self):
        out = seq(RANDOM, n=200)
        self.assertTrue(set(out) <= {60, 64, 67, 72, 76, 79})
        self.assertGreater(len(set(out)), 3)

    def test_massimo_127_e_16_note(self):
        a = Arpeggiator(ArpParams(type=UP, octaves=4, hold=False))
        a.press(120)
        self.assertEqual([a.next_note() for _ in range(4)], [120, 127, 127, 127])
        for n in range(20):
            a.press(30 + n)
        self.assertEqual(a.count, 16)


class TestHold(unittest.TestCase):
    def test_senza_hold_si_ferma(self):
        a = Arpeggiator(ArpParams(type=UP, hold=False))
        a.press(60); a.press(64)
        a.release(60)
        self.assertEqual([a.next_note() for _ in range(2)], [64, 64])
        a.release(64)
        self.assertFalse(a.running)

    def test_hold_tiene_e_accordo_nuovo_sostituisce(self):
        a = Arpeggiator(ArpParams(type=UP, sort=True, hold=True))
        a.press(60); a.press(64); a.release(60); a.release(64)
        self.assertTrue(a.running)
        self.assertEqual([a.next_note() for _ in range(3)], [60, 64, 60])
        a.press(67)                                     # le note lasciate escono
        self.assertEqual(a.sorted, [67])
        a.press(70)                                     # 67 e' ancora premuto: resta
        self.assertEqual(a.sorted, [67, 70])
        a.release(67); a.release(70)
        a.set_hold(False)                               # spegnere HOLD toglie le note lasciate
        self.assertFalse(a.running)


def song():
    s = Song()
    s.tracks[0] = E.encode_wait(4000) + b'\xF2'     # traccia muta che tiene vivo il trasporto
    s.params[0] = TrackParams(channel=0)
    return s


def ons(eng):
    return [(t, d[1], d[2]) for t, _, d in eng.out if d[0] & 0xF0 == 0x90 and d[2]]


class TestMotore(unittest.TestCase):
    def play(self, eng, presses, until):
        for tick, kind, note in sorted(presses):
            eng.run(max_ticks=tick)
            (eng.key_down if kind == 'on' else eng.key_up)(note)
        eng.run(max_ticks=until)

    def test_passo_120_dal_primo_tasto_e_gate(self):
        eng = Engine(song())
        eng.arp_on(ArpParams(type=UP, sort=True, hold=False), track=0)
        self.play(eng, [(100, 'on', 60), (100, 'on', 64), (500, 'off', 60), (500, 'off', 64)], 800)
        self.assertEqual([(t, n) for t, n, _ in ons(eng)], [(100, 60), (220, 64), (340, 60), (460, 64)])
        offs = [t for t, _, d in eng.out if d[0] & 0xF0 == 0x90 and d[2] == 0]
        self.assertEqual(offs[0] - 100, 80)              # gate 80 tick

    def test_swing_e_groove_sul_suo_orologio(self):
        s = song()
        s.params[0].swing = 30
        eng = Engine(s)
        eng.arp_on(ArpParams(type=UP, hold=True), track=0)
        self.play(eng, [(7, 'on', 60)], 7 + 500)
        self.assertEqual([t for t, _, _ in ons(eng)], [7, 7 + 150, 7 + 240, 7 + 390, 7 + 480])

    def test_velocity_e_play_fx(self):
        s = song()
        s.params[0].vel_offset = -20
        s.params[0].octave = 1                           # OCTAVER: nota aggiunta un'ottava sopra
        eng = Engine(s)
        eng.arp_velocity = 90
        eng.arp_on(ArpParams(type=UP, hold=True), track=0)
        self.play(eng, [(0, 'on', 60)], 1)
        self.assertEqual(ons(eng), [(0, 60, 70), (0, 72, 70)])

    def test_velocity_casuale(self):
        eng = Engine(song())
        for v, lo, hi in ((128, 112, 127), (129, 96, 127), (130, 64, 127), (131, 1, 127)):
            eng.arp_velocity = v
            vals = {eng._kbd_velocity() for _ in range(300)}
            self.assertTrue(lo <= min(vals) and max(vals) <= hi, v)

    def test_traccia_muta_e_off(self):
        eng = Engine(song())
        eng.arp_on(ArpParams(type=UP, hold=True), track=0)
        eng.set_mute(1)
        self.play(eng, [(0, 'on', 60)], 300)
        self.assertEqual(ons(eng), [])
        eng.set_mute(0)
        eng.run(max_ticks=400)
        eng.arp_off()
        eng.run(max_ticks=1000)
        self.assertEqual([t for t, _, _ in ons(eng)], [360])


@unittest.skipUnless(os.path.exists(DEMO), 'file demo non presente')
class TestParametriDelloStile(unittest.TestCase):
    def test_demo(self):
        p = load_styles(DEMO)[0].arp
        self.assertEqual((p.type, p.sort, p.hold, p.octaves), (UP, False, True, 1))


if __name__ == '__main__':
    unittest.main()
