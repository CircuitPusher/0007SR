"""Test del backend dell'interfaccia grafica (senza server HTTP)."""
import os
import unittest

from rs7k import gui

DEMO = os.path.join(os.path.dirname(__file__), '..', '..', 'RS7000FGrp', 'AUTOLD_1.R2A')


class TestGuiState(unittest.TestCase):
    def setUp(self):
        gui._load_demo()
        self.st = gui.STATE

    def test_render_demo(self):
        r = self.st.render()
        self.assertEqual(r["length"], 16 * 1920)
        self.assertEqual(r["dropped"], 0)
        self.assertTrue(r["events"])
        self.assertEqual(len(r["original"]), 448)

    def test_params_cambiano_uscita(self):
        before = self.st.render()["events"]
        self.st.set_params({"track": 9, "params": {"swing": 30, "gate_pct": 500, "unison": 1}})
        p = self.st.song.param(9)
        self.assertEqual((p.swing, p.gate_pct, p.unison), (30, 200, 1))     # gate limitato a 200
        after = self.st.render()
        self.assertGreater(len(after["events"]), len(before))
        self.assertEqual(len(after["original"]), 448)                       # l'originale non cambia

    def test_grid_e_reset(self):
        self.st.set_params({"track": 1, "params": {"grid": [{"clock": 999, "vel": -5}]}})
        g = self.st.song.param(1).grid
        self.assertEqual((len(g), g[0].clock, g[0].vel), (16, 120, -5))
        self.st.set_params({"track": 1, "reset": True})
        self.assertEqual(self.st.song.param(1).grid[0].clock, 0)
        self.assertEqual(self.st.song.param(1).channel, 1)

    def test_scena_piu_tracce(self):
        self.st.set_params({"tracks": {"1": {"swing": 12}, "9": {"gate_pct": 50}}, "transpose": -3})
        self.assertEqual(self.st.song.param(1).swing, 12)
        self.assertEqual(self.st.song.param(9).gate_pct, 50)
        self.assertEqual(self.st.song.transpose - 0x40, -3)

    def test_tempo_e_export(self):
        self.st.set_params({"tempo": 1400, "transpose": 50})
        self.assertEqual(self.st.render()["tempoChanges"], [])
        self.assertEqual(self.st.song.transpose - 0x40, 36)
        self.assertEqual(self.st.export()[:4], b"MThd")


@unittest.skipUnless(os.path.exists(DEMO), "file demo non presente")
class TestGuiPattern(unittest.TestCase):
    def setUp(self):
        self.st = gui.State()
        self.st.load_file(DEMO, "AUTOLD_1.R2A")

    def tearDown(self):
        gui._load_demo()                      # lo stato globale torna al modo Song per gli altri test

    def test_carica_stile(self):
        i = self.st.info()
        self.assertEqual(i["mode"], "pattern")
        self.assertEqual(i["pattern"]["styles"][0], "BRK TRANCE audio")
        self.assertEqual(i["pattern"]["sections"][7]["tracks"][1], "U010 BkTrnH02")
        self.assertEqual([t["track"] for t in i["tracks"]], [15])      # section A: solo la frase utente U001
        self.assertEqual(self.st.render()["length"], gui.HORIZON)

    def test_cambio_section_in_play(self):
        self.st.pattern_op({"section": 7})
        self.st.pattern_op({"request": {"section": 8, "tick": 1000}})
        i = self.st.info()
        self.assertEqual(i["pattern"]["timeline"][:2], [(0, 7), (1920, 8)])   # al confine di misura
        self.assertEqual(i["measureStarts"][:3], [0, 1920, 3840])
        self.st.pattern_op({"request": {"section": 0, "tick": 500}})          # una richiesta nuova sostituisce le successive
        self.assertEqual(self.st.info()["pattern"]["timeline"][:2], [(0, 7), (1920, 0)])

    def test_quantize_estensione_parametri(self):
        self.st.pattern_op({"section": 7, "quantize": 4, "request": {"section": 8, "tick": 130}})
        self.assertEqual(self.st.info()["pattern"]["timeline"][1], (240, 8))
        self.st.pattern_op({"extend": gui.HORIZON})
        self.assertEqual(self.st.render()["length"], 2 * gui.HORIZON)
        self.st.set_params({"track": 1, "params": {"note_shift": 12}})
        self.assertEqual(self.st.style.params[1].note_shift, 12)               # condiviso con il motore
        notes = [d[1] for t, trk, d in self.st.render()["events"] if trk == 1 and d[0] & 0xF0 == 0x90 and d[2]]
        self.assertEqual(notes[0], 64)                                         # 52 + 12
        self.assertEqual(self.st.export()[:4], b"MThd")

    def test_stile(self):
        self.st.pattern_op({"style": 1})
        self.assertEqual(self.st.info()["pattern"]["style"], 1)
        self.assertEqual(self.st.info()["tracks"], [])                         # solo frasi preset
        self.assertGreater(self.st.info()["pattern"]["missing"], 0)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(os.path.exists(DEMO), 'file demo non presente')
class TestGuiChain(unittest.TestCase):
    def setUp(self):
        self.st = gui.State()
        self.st.load_file(DEMO, "AUTOLD_1.R2A")

    def test_modo_chain(self):
        self.assertEqual(self.st.info()["pattern"]["chains"], ["BRK TRANCE audio"])
        self.st.pattern_op({"mode": "chain"})
        info, r = self.st.info(), self.st.render()
        c = info["chain"]
        self.assertEqual(info["mode"], "chain")
        self.assertEqual(info["measures"], 91)
        self.assertEqual(info["measureStarts"][:3], [0, 1920, 3840])
        self.assertEqual(c["steps"][:2], [["01:A", 4], [":H", 2]])
        self.assertEqual(c["timeline"][:2], [[0, "01", 0], [4 * 1920, "01", 7]])
        self.assertEqual(c["timeline"][-1][1], "END")
        self.assertTrue(c["ended"])
        self.assertTrue(c["muteLog"] and c["sceneLog"])
        self.assertEqual(r["length"], info["measureStarts"][-1])
        self.assertTrue(r["events"] and r["original"])
        self.assertTrue(self.st.export().startswith(b"MThd"))
        self.st.pattern_op({"mode": "pattern"})
        self.assertEqual(self.st.info()["mode"], "pattern")

    def test_scene_dal_file(self):
        info = self.st.info()
        self.assertEqual(info["memories"]["mutes"], [0x0802, 0x0919, 0x8002, 0x3003, 0])
        self.assertEqual(info["memories"]["scenes"], [0, 0x8002, 0, 0x3003, 0])
        ch = self.st.style.params[0].channel
        self.st.style.tempo = 900
        self.st.pattern_op({"loadScene": 1})
        self.assertEqual(self.st.style.tempo, 1400)
        self.assertEqual(self.st.style.params[0].channel, ch)

    def test_catena_assente(self):
        st = gui.State()                      # nessun file .R2A caricato
        with self.assertRaises(ValueError):
            st.pattern_op({"mode": "chain"})


class TestPaginaJs(unittest.TestCase):
    """Uno script con un errore di sintassi lascia la macchina senza schermata: controllo con node, se c'e'."""
    def test_sintassi(self):
        import shutil, subprocess, tempfile
        node = shutil.which("node")
        if not node:
            self.skipTest("node non installato")
        with open(os.path.join(os.path.dirname(gui.__file__), "gui_static", "index.html"), encoding="utf8") as f:
            s = f.read()
        js = s[s.rfind("<script>") + 8:s.rfind("</script>")]
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write(js)
        r = subprocess.run([node, "--check", f.name], capture_output=True, text=True)
        os.unlink(f.name)
        self.assertEqual(r.returncode, 0, r.stderr)
