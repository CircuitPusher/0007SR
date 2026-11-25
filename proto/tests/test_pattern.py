"""Test del modo Pattern (SPEC 4.10). Esecuzione: cd proto && python3 -m unittest -v"""
import os
import unittest

from rs7k import events as E
from rs7k.pattern import (Phrase, Section, Style, PatternEngine, load_styles, phrase_key, QUANTIZE_TICKS)

DEMO = os.path.join(os.path.dirname(__file__), '..', '..', 'RS7000FGrp', 'AUTOLD_1.R2A')
BAR = 1920


def phrase(notes, measures, name='T'):
    """Frase come la salva la macchina: F0 00, eventi, attesa fino alla lunghezza piena, F2."""
    out, last = bytearray(b'\xF0\x00'), 0
    for tick, n in sorted(notes):
        out += E.encode_wait(tick - last) + E.encode_note(60, n, 100)
        last = tick
    out += E.encode_wait(measures * BAR - last) + b'\xF2'
    return Phrase(data=bytes(out), name=name, measures=measures)


def style(sections):
    """sections: lista di (misure, {traccia: frase})."""
    st = Style(name='prova')
    for s, (meas, tracks) in enumerate(sections):
        sec = Section(measures=meas)
        for t, ph in tracks.items():
            key = ('U', s * 16 + t)
            st.phrases[key] = ph
            sec.phrases[t] = key
        st.sections[s] = sec
    return st


def ons(eng, track=None):
    return [(t, d[1]) for t, tr, d in eng.out
            if d[0] & 0xF0 == 0x90 and d[2] > 0 and (track is None or tr == track)]


class TestFrasi(unittest.TestCase):
    def test_frase_corta_si_ripete(self):
        # frase da 1 misura in una section da 4: quattro giri, il primo evento di ogni giro 1 tick dopo
        e = PatternEngine(style([(4, {0: phrase([(0, 60), (960, 62)], 1)})]))
        e.run(max_ticks=4 * BAR)
        self.assertEqual(ons(e), [(0, 60), (960, 62), (BAR + 1, 60), (BAR + 960, 62),
                                  (2 * BAR + 1, 60), (2 * BAR + 960, 62), (3 * BAR + 1, 60), (3 * BAR + 960, 62)])

    def test_frase_lunga_non_troncata(self):
        # frase da 3 misure in una section da 2: alla fine della section la traccia NON riparte
        e = PatternEngine(style([(2, {0: phrase([(0, 60), (2 * BAR, 64)], 3)})]))
        e.run(max_ticks=4 * BAR)
        self.assertEqual(ons(e), [(0, 60), (2 * BAR, 64), (3 * BAR + 1, 60)])

    def test_poliritmo(self):
        # 3 misure contro 2: le due tracce si ritrovano insieme dopo 6 misure
        e = PatternEngine(style([(8, {0: phrase([(0, 60)], 3), 1: phrase([(0, 50)], 2)})]))
        e.run(max_ticks=7 * BAR)
        self.assertEqual([t for t, n in ons(e, 0)], [0, 3 * BAR + 1, 6 * BAR + 1])
        self.assertEqual([t for t, n in ons(e, 1)], [0, 2 * BAR + 1, 4 * BAR + 1, 6 * BAR + 1])

    def test_traccia_vuota_e_preset_mancante(self):
        st = style([(1, {0: phrase([(0, 60)], 1)})])
        st.sections[0].phrases[1] = phrase_key(0x00, 0x92)          # preset: ROM non disponibile
        e = PatternEngine(st)
        e.run(max_ticks=BAR)
        self.assertEqual(ons(e), [(0, 60)])
        self.assertEqual(e.missing, {('P', 0x00, 0x92)})
        self.assertIsNone(phrase_key(0xFE, 0))
        self.assertEqual(phrase_key(0xF8, 3), ('U', 3))

    def test_clock_shift_iniziale(self):
        st = style([(1, {0: phrase([(0, 60)], 1)})])
        st.params[0].clock_shift = 4                               # 4 x 5 tick
        e = PatternEngine(st)
        e.run(max_ticks=BAR)
        self.assertEqual(ons(e), [(20, 60)])


class TestCambioSection(unittest.TestCase):
    def _two(self):
        return style([(4, {0: phrase([(0, 60), (480, 61), (960, 62), (1440, 63)], 1)}),
                      (4, {0: phrase([(0, 70)], 1)})])

    def test_quantize_una_misura(self):
        e = PatternEngine(self._two(), quantize=0)
        e.run(max_ticks=100)
        e.request_section(1)
        e.run(max_ticks=BAR + 10)
        self.assertEqual(e.section_log, [(0, 0), (BAR, 1)])
        self.assertIn((BAR, 70), ons(e))
        self.assertNotIn((BAR + 1, 60), ons(e))

    def test_quantize_sedicesimi(self):
        self.assertEqual(QUANTIZE_TICKS, (None, 960, 480, 240, 120))
        e = PatternEngine(self._two(), quantize=4)
        e.run(max_ticks=500)
        e.request_section(1)
        e.run(max_ticks=700)
        self.assertEqual(e.section_log, [(0, 0), (600, 1)])        # confini ogni 120 tick dall'inizio

    def test_note_spente_al_cambio(self):
        st = style([(1, {0: phrase([(0, 60)], 1)}), (1, {0: phrase([(0, 70)], 1)})])
        st.phrases[('U', 0)] = Phrase(data=b'\xF0\x00' + E.encode_note(5000, 60, 100) +
                                      E.encode_wait(BAR) + b'\xF2', measures=1)
        e = PatternEngine(st, quantize=4)
        e.run(max_ticks=10)
        e.request_section(1)
        e.run(max_ticks=130)
        offs = [t for t, tr, d in e.out if d[0] & 0xF0 == 0x90 and d[1] == 60 and d[2] == 0]
        self.assertEqual(offs, [120])                               # gate lungo, spento dal cambio


class TestPatch(unittest.TestCase):
    def test_cambio_frase_in_play(self):
        st = style([(2, {0: phrase([(0, 60)], 1)})])
        st.phrases[('U', 99)] = phrase([(0, 72)], 1)
        e = PatternEngine(st)
        e.run(max_ticks=500)
        e.set_phrase(0, ('U', 99))
        e.run(max_ticks=4 * BAR)
        # la frase nuova parte alla fine di quella in corso; a fine section tutte le tracce ripartono
        self.assertEqual(ons(e), [(0, 60), (BAR + 1, 72), (2 * BAR, 72), (3 * BAR + 1, 72)])
        self.assertEqual(e.section_log, [(0, 0), (2 * BAR, 0)])


@unittest.skipUnless(os.path.exists(DEMO), "file demo non presente")
class TestFileDemo(unittest.TestCase):
    def test_stili(self):
        sts = load_styles(DEMO)
        self.assertEqual(len(sts), 39)
        brk = sts[0]
        self.assertEqual((brk.name, brk.tempo), ('BRK TRANCE audio', 1400))
        self.assertEqual([s.measures for s in brk.sections[:10]], [8, 8, 8, 8, 8, 8, 8, 2, 1, 1])
        self.assertEqual(sorted(k[1] for k in brk.phrases), [0, 1, 2, 3, 4, 6, 7, 9, 10])
        self.assertEqual(brk.phrases[('U', 9)].measures, 1)

    def test_section_h(self):
        # BRK TRANCE, section H (2 misure): sulla traccia 2 la frase U010 da 1 misura gira due volte
        e = PatternEngine(load_styles(DEMO)[0], section=7)
        e.run(max_ticks=2 * BAR)
        t2 = ons(e, 1)
        self.assertEqual(len(t2), 16)
        self.assertEqual(t2[:2], [(0, 52), (253, 53)])
        self.assertEqual(t2[8], (BAR + 1, 52))

    def test_cli_ordine_section(self):
        import io, tempfile, contextlib
        from rs7k import cli, smf
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, 'o.mid')
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                cli.main(['pattern', DEMO, out, '--style', '0', '--sections', 'HHIB'])
            self.assertIn('24960 tick', buf.getvalue())          # 2 + 2 + 1 + 8 misure
            self.assertTrue(smf.read(out).tracks)


if __name__ == '__main__':
    unittest.main()
