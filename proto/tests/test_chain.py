"""Test del modo Chain (SPEC 4.11). Esecuzione: cd proto && python3 -m unittest -v"""
import os
import unittest

from rs7k import events as E
from rs7k.chain import Chain, ChainEngine, load_chains, STYLE_OFF, STYLE_END
from rs7k.pattern import load_styles
from tests.test_pattern import phrase, style, ons, BAR

DEMO = os.path.join(os.path.dirname(__file__), '..', '..', 'RS7000FGrp', 'AUTOLD_1.R2A')


def chain(*cmds, bpm=b''):
    """cmds: coppie di byte, es. (0xF4, 0), (0xF3, 1), (0xC0, 4)."""
    return Chain(name='prova', tempo=1200, pattern=b'\xF0\x00' + bytes(b for c in cmds for b in c) + b'\xF2\x00',
                 bpm=bpm)


def wait(n):
    return (0xC0 | (n >> 7), n & 0x7F)


def two_styles():
    """Stile 0: A = 2 misure (nota 60 a ogni misura), B = 1 misura (nota 62). Stile 1: A = 1 misura (nota 70)."""
    s0 = style([(2, {0: phrase([(0, 60)], 1)}), (1, {0: phrase([(0, 62)], 1)})])
    s1 = style([(1, {0: phrase([(0, 70)], 1)})])
    s1.number = 1
    return [s0, s1]


class TestCatena(unittest.TestCase):
    def test_attesa_in_misure(self):
        eng = ChainEngine(two_styles(), chain((0xF4, 0), (0xF3, 0), wait(3), (0xF3, 1), wait(2), (0xF4, 0x7F)))
        eng.run(max_ticks=20 * BAR)
        self.assertEqual([(t, s, c) for t, s, c in eng.chain_log], [(0, 0, 0), (3 * BAR, 0, 1), (5 * BAR, STYLE_END, 1)])
        # la frase che riparte da sola esce 1 tick dopo (SPEC 4.10); il cambio della catena cade sul confine
        self.assertEqual(ons(eng), [(0, 60), (BAR + 1, 60), (2 * BAR + 1, 60), (3 * BAR, 62), (4 * BAR + 1, 62)])
        self.assertTrue(eng.finished())

    def test_cambio_di_stile_con_section(self):
        eng = ChainEngine(two_styles(), chain((0xF4, 0), (0xF3, 1), wait(1), (0xF4, 1), (0xF3, 0), wait(2),
                                              (0xF4, 0x7F)))
        eng.run(max_ticks=10 * BAR)
        self.assertEqual(ons(eng), [(0, 62), (BAR, 70), (2 * BAR + 1, 70)])

    def test_stile_senza_section_tiene_la_corrente(self):
        eng = ChainEngine(two_styles(), chain((0xF4, 0), (0xF3, 1), wait(1), (0xF4, 1), wait(1), (0xF4, 0x7F)))
        eng.run(max_ticks=10 * BAR)
        self.assertEqual(eng.chain_log[1][1:], (1, 1))      # stile 1, section B (vuota nello stile 1)
        self.assertEqual(ons(eng), [(0, 62)])

    def test_stessa_section_riavvia_le_tracce(self):
        # frase da 2 misure con note a 0 e a 1 misura e mezza; la catena ripete A ogni misura: la seconda nota
        # non arriva mai perche' le tracce ripartono
        st = style([(2, {0: phrase([(0, 60), (BAR + BAR // 2, 64)], 2)})])
        eng = ChainEngine([st], chain((0xF3, 0), wait(1), (0xF3, 0), wait(1), (0xF3, 0), wait(1), (0xF4, 0x7F)))
        eng.run(max_ticks=10 * BAR)
        self.assertEqual(ons(eng), [(0, 60), (BAR, 60), (2 * BAR, 60)])

    def test_off_silenzio_poi_riprende(self):
        eng = ChainEngine(two_styles(), chain((0xF3, 1), wait(1), (0xF4, STYLE_OFF), wait(2), (0xF4, 0), (0xF3, 1),
                                              wait(1), (0xF4, 0x7F)))
        eng.run(max_ticks=10 * BAR)
        self.assertEqual(ons(eng), [(0, 62), (3 * BAR, 62)])
        self.assertEqual(eng.missing_styles, set())

    def test_end_spegne_le_note(self):
        st = style([(1, {0: phrase([(0, 60)], 1)})])
        st.phrases[('U', 0)] = phrase([], 1)
        st.phrases[('U', 0)].data = b'\xF0\x00' + E.encode_note(4000, 60, 100) + E.encode_wait(BAR) + b'\xF2'
        eng = ChainEngine([st], chain((0xF3, 0), wait(1), (0xF4, 0x7F)))
        eng.run(max_ticks=5 * BAR)
        offs = [(t, d[1]) for t, _, d in eng.out if d[0] & 0xF0 == 0x90 and d[2] == 0]
        self.assertEqual(offs, [(BAR, 60)])

    def test_fine_catena_continua_a_suonare(self):
        eng = ChainEngine(two_styles(), chain((0xF3, 1), wait(1)))
        eng.run(max_ticks=4 * BAR)
        self.assertFalse(eng.finished())
        self.assertEqual(ons(eng), [(0, 62), (BAR + 1, 62), (2 * BAR + 1, 62), (3 * BAR + 1, 62)])

    def test_stile_mancante(self):
        eng = ChainEngine(two_styles(), chain((0xF4, 9), (0xF3, 0), wait(1), (0xF4, 0x7F)))
        eng.run(max_ticks=3 * BAR)
        self.assertEqual(eng.missing_styles, {9})
        self.assertEqual(ons(eng), [])

    def test_traccia_bpm(self):
        bpm = b'\xF0\x00' + E.encode_tempo(1400) + E.encode_wait(BAR) + E.encode_tempo(900) + b'\xF2'
        eng = ChainEngine(two_styles(), chain((0xF3, 1), wait(2), (0xF4, 0x7F), bpm=bpm))
        eng.run(max_ticks=5 * BAR)
        self.assertEqual(eng.tempo_changes, [(0, 1400), (BAR, 900)])


@unittest.skipUnless(os.path.exists(DEMO), 'file demo non presente')
class TestCatenaDemo(unittest.TestCase):
    def test_brk_trance(self):
        styles, ch = load_styles(DEMO), load_chains(DEMO)[0]
        self.assertEqual(ch.name, 'BRK TRANCE audio')
        self.assertEqual(ch.tempo, 1400)
        eng = ChainEngine(styles, ch)
        eng.run(max_ticks=200 * BAR)
        self.assertTrue(eng.finished())
        log = [(t // BAR, s, c) for t, s, c in eng.chain_log]
        self.assertEqual(log[:4], [(0, 0, 0), (4, 0, 7), (6, 0, 1), (13, 0, 7)])
        self.assertEqual(log[-2:], [(86, STYLE_OFF, 6), (91, STYLE_END, 6)])
        self.assertTrue(all(t % BAR == 0 for t, _, _ in eng.chain_log))
        # le attese di 8 misure corrispondono alle section da 8 misure dello stile
        secs = styles[0].sections
        self.assertEqual([secs[c].measures for _, _, c in log[9:13]], [8, 8, 8, 8])


if __name__ == '__main__':
    unittest.main()
