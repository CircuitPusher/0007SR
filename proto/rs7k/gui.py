"""Interfaccia grafica del prototipo: server HTTP locale (solo libreria standard) + pagina web.

  cd proto && python3 -m rs7k.gui            # apre http://localhost:8700 nel browser
  python3 -m rs7k.gui --port 9000 --no-browser
  python3 -m rs7k.gui ../RS7000FGrp/AUTOLD_1.R2A   # modo Pattern (stili di un file .R2A/.R2P), CHAIN per le catene

Il motore gira in Python (rs7k.engine, lo stesso dei test); il browser riceve l'uscita MIDI gia' calcolata,
la suona con un sintetizzatore WebAudio o la manda a una porta Web MIDI, e chiede un nuovo calcolo a ogni
modifica dei parametri. Mute/solo e BPM agiscono in riproduzione, senza ricalcolo; i mute e le scene programmati
nelle tracce scene (modo Chain) sono gia' nell'uscita del motore.
"""
import argparse
import dataclasses
import json
import os
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import convert, events as E, smf as S
from .cli import cmd_demo
from .engine import Engine, CLOCK_TRACK
from .pattern import load_styles, run_timeline, measure_grid, _PatternSong
from .chain import load_chains, ChainEngine, STYLE_OFF, STYLE_END
from .arp import ArpParams
from . import record as R
from .song import RATIO_TABLE, TRANSPOSE_CENTER, TrackParams, GridSlot, timesig_decode, measure_length

STATIC = os.path.join(os.path.dirname(__file__), "gui_static")
# virtual ROM dei kit (scripts/vrom.py): campioni di terzi, solo uso personale, non nel repository
VROM = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "vrom")
_lock = threading.Lock()

# limiti dei parametri (MANUALI.md, sezione 4)
LIMITS = {
    "note_shift": (-99, 99), "gate_pct": (0, 200), "vel_offset": (-127, 127), "ratio": (0, len(RATIO_TABLE) - 1),
    "clock_shift": (-96, 96), "swing": (-120, 120), "unison": (0, 7), "octave": (-10, 10),
    "interval1": (-99, 99), "interval2": (-99, 99), "channel": (0, 15),
    # MIDI delay (manuale p.91-92); FB NOTE oltre +24 vale RND (127)
    "delay_time": (30, 1920), "delay_level": (0, 127), "delay_repeat": (0, 64), "fb_velocity": (-127, 127),
    "fb_note": (-24, 127), "fb_gate": (-100, 100), "fb_clock": (-100, 100),
}
GRID_LIMITS = {"note": (-99, 99), "clock": (-120, 120), "gate": (-120, 120), "vel": (-127, 127)}


HORIZON = 32 * 1920          # modo Pattern: tick calcolati in avanti (il browser chiede di estendere)
CHAIN_LIMIT = 999 * 1920     # modo Chain: si calcola fino a END o fino a 999 misure


def _style_label(n):
    return {STYLE_OFF: "OFF", STYLE_END: "END"}.get(n, f"{(n & 0x7F) + 1:02d}" + ("*" if n & 0x80 else ""))


def _neutral(st):
    return dataclasses.replace(st, params=[TrackParams(channel=p.channel) for p in st.params],
                               transpose=TRANSPOSE_CENTER)


def _phrase_label(key, style):
    if key is None:
        return None
    if key[0] == 'U':
        ph = style.phrases.get(key)
        return f"U{key[1] + 1:03d}" + (f" {ph.name}" if ph else " ?")
    return f"P{key[1] >> 3}-{((key[1] & 7) << 8 | key[2]) + 1:03d}"


def _clamp(v, lim):
    return max(lim[0], min(lim[1], int(v)))


class State:
    def __init__(self):
        self.song = None
        self.name = ""
        self.original = None        # note dell'ingresso (parametri neutri), per il confronto nel piano roll
        self.mode = "song"
        # modo Pattern
        self.styles, self.style_idx, self.start, self.requests, self.quantize = [], 0, 0, [], 0
        self.horizon, self.version, self._cache, self._orig_key = HORIZON, 0, None, None
        # modo Chain (stesso file .R2A)
        self.chains, self.chain_idx = [], 0
        self.song_arp = ArpParams()   # arpeggio del modo Song (Song +0x64e; qui non letto da file)

    @property
    def style(self):
        return self.styles[self.style_idx]

    def load_file(self, path, name):
        with open(path, "rb") as f:
            head = f.read(16)
        if head.startswith(b"A0532"):
            return self.load_pattern(path, name)
        if head.lstrip().startswith(b"{"):                  # stile salvato dal prototipo
            with open(path, "rb") as f:
                st = R.style_from_json(json.loads(f.read()))
            self.styles, self.chains, self.name, self.mode = [st], [], name, "pattern"
            return self.select_style(0)
        song = convert.song_from_smf_file(path)
        if not song.tracks:
            raise ValueError("nessuna traccia con eventi nel file")
        self.song, self.name = song, name
        self.original = None
        self.mode = "song"

    # ---- modo Pattern ----
    def load_pattern(self, path, name):
        styles = load_styles(path)
        if not styles:
            raise ValueError("nessuno stile nel file")
        self.styles, self.name, self.mode = styles, name, "pattern"
        self.chains, self.chain_idx = load_chains(path), 0
        self.select_style(0)

    def select_style(self, i):
        self.style_idx = max(0, min(len(self.styles) - 1, int(i)))
        st = self.style
        self.start = next((k for k, sec in enumerate(st.sections) if any(sec.phrases)), 0)
        self.requests, self.horizon = [], HORIZON
        self._view()

    def _view(self):
        """Song di comodo per le pagine comuni: tracce = frasi della section di partenza, parametri condivisi."""
        st = self.style
        v = _PatternSong(st)
        v.tracks = {}
        for t, key in enumerate(st.sections[self.start].phrases):
            ph = st.phrase(key)
            if ph is not None:
                v.tracks[t] = ph.data
        v.timesigs = [st.sections[self.start].timesig]
        self.song = v
        self.version += 1

    def _sync_style(self):
        st, v = self.style, self.song
        for t in range(16):
            st.params[t] = v.param(t)
        st.tempo, st.transpose = v.tempo, v.transpose

    def pattern_op(self, body):
        if "mode" in body:
            if body["mode"] == "chain" and not self.chains:
                raise ValueError("nessuna catena nel file")
            self.mode = "chain" if body["mode"] == "chain" else "pattern"
        if "chain" in body:
            self.chain_idx = _clamp(body["chain"], (0, max(0, len(self.chains) - 1)))
        if "loadScene" in body:
            self.load_scene(_clamp(body["loadScene"], (0, 4)))
        if "style" in body:
            self.select_style(body["style"])
        if "section" in body:
            self.start = _clamp(body["section"], (0, 15))
            self.requests, self.horizon = [], HORIZON
            self._view()
        if "quantize" in body:
            self.quantize = _clamp(body["quantize"], (0, 4))
        if "request" in body:
            tick, sec = int(body["request"]["tick"]), _clamp(body["request"]["section"], (0, 15))
            self.requests = [r for r in self.requests if r[0] < tick] + [(tick, sec)]
            self.horizon = max(self.horizon, tick + HORIZON)
        if "extend" in body:
            self.horizon = min(max(self.horizon, int(body["extend"]) + HORIZON), 2000 * 1920)
        if body.get("reset"):
            self.requests = []
        self.version += 1

    # ---- registrazione (rs7k/record.py) ----
    def new_style(self):
        """Stile vuoto: in un .R2A gia' caricato si aggiunge in fondo, altrimenti si passa al modo Pattern."""
        if self.mode in ("pattern", "chain") and self.styles:
            n = max(s.number for s in self.styles) + 1
            self.styles.append(R.new_style(n))
            self.mode = "pattern"
        else:
            self.styles, self.chains, self.name, self.mode = [R.new_style(0)], [], "NUOVO", "pattern"
        self.select_style(len(self.styles) - 1)

    def record_op(self, body):
        st = self.style
        if "patch" in body:
            p = body["patch"]
            key = p.get("key")
            R.set_patch(st, _clamp(p["section"], (0, 15)), _clamp(p["track"], (0, 15)),
                        tuple(key) if key else None, p.get("shift"), "key" in p)
        if "meter" in body:
            R.set_meter(st, _clamp(body["meter"]["section"], (0, 15)), int(body["meter"]["code"]))
        if "length" in body:
            R.set_length(st, _clamp(body["length"]["section"], (0, 15)), body["length"]["measures"])
        if "record" in body:
            r = body["record"]
            R.record(st, _clamp(r["section"], (0, 15)), _clamp(r["track"], (0, 15)),
                     [tuple(n) for n in r.get("notes", [])], "overdub" if r.get("type") == "overdub" else "replace",
                     _clamp(r.get("quantize", 0), (0, 7)), r.get("swing"),
                     [tuple(e) for e in r.get("erase", [])], r.get("voice"), r.get("trns"))
        if "grid" in body:
            g = body["grid"]
            R.grid_toggle(st, _clamp(g["section"], (0, 15)), _clamp(g["track"], (0, 15)), int(g["tick"]),
                          _clamp(g["note"], (0, 127)), _clamp(g.get("vel", 100), (1, 131)),
                          _clamp(g.get("gate", 80), (1, 999)), g.get("voice"), g.get("trns"))
        if "step" in body:                                    # STEP RECORD (manuale p.80-83)
            g = body["step"]
            sec, tr, tick = _clamp(g["section"], (0, 15)), _clamp(g["track"], (0, 15)), int(g["tick"])
            op = g.get("op")
            if op == "notes":
                R.step_notes(st, sec, tr, tick, [(_clamp(n, (0, 127)), _clamp(v, (1, 131))) for n, v in g["notes"]],
                             _clamp(g["step"], (1, 9999)), _clamp(g.get("gate", 80), (1, 200)), g.get("voice"), g.get("trns"))
            elif op == "tie":
                R.step_tie(st, sec, tr, tick, int(g["end"]), _clamp(g.get("gate", 80), (1, 200)))
            elif op == "data":
                R.step_data(st, sec, tr, tick, "pb" if g.get("kind") == "pb" else "cc", int(g["value"]),
                            _clamp(g.get("cc", 0), (0, 119)), g.get("voice"), g.get("trns"))
            elif op == "delete":
                R.step_delete(st, sec, tr, tick, g.get("kind", "note"), _clamp(g.get("cc", 0), (0, 119)))
            else:
                raise ValueError("operazione di step record sconosciuta")
        if "clear" in body:
            R.clear_track(st, _clamp(body["clear"]["section"], (0, 15)), _clamp(body["clear"]["track"], (0, 15)))
        self._view()

    def phrase_notes(self, t):
        """Note della frase della traccia t nella section di partenza (per la pagina GRID)."""
        sec = self.style.sections[self.start]
        ph = self.style.phrase(sec.phrases[t])
        return {"notes": R.phrase_notes(ph) if ph else [], "ctrl": R.phrase_ctrl(ph) if ph else [],
                "length": sec.length, "measures": sec.measures,
                "measureLen": measure_length(sec.timesig), "phrase": _phrase_label(sec.phrases[t], self.style)}

    def style_json(self):
        return json.dumps(R.style_to_json(self.style), indent=1).encode()

    def load_scene(self, n):
        """Scena n dello stile corrente letta dal file: tempo, trasposizione e parametri delle 16 tracce (come
        seq_LoadScene; canale, Track Play Loop e TRNS restano). Il mute lo applica il browser."""
        st = self.style
        sc = st.scenes[n]
        if sc is None:
            raise ValueError(f"scena {n + 1} vuota nel file")
        for t, p in enumerate(sc.params[:16]):
            old, new = st.params[t], dataclasses.replace(p, grid=[dataclasses.replace(g) for g in p.grid])
            new.channel, new.play_loop, new.transpose_enabled = old.channel, old.play_loop, old.transpose_enabled
            st.params[t] = new
        st.tempo, st.transpose = sc.tempo, sc.transpose
        self._view()

    def _chain_run(self, neutral=False):
        styles = [_neutral(s) for s in self.styles] if neutral else self.styles
        eng = ChainEngine(styles, self.chains[self.chain_idx])
        eng.run(max_ticks=CHAIN_LIMIT)
        return eng

    def _pattern_run(self, neutral=False):
        st = self.style
        if neutral:
            st = _neutral(st)
        return run_timeline(st, self.start, self.requests, self.horizon, self.quantize)

    def _eng(self):
        key = (self.version, self.style_idx, self.mode, self.chain_idx)
        if not self._cache or self._cache[0] != key:
            self._cache = (key, self._chain_run() if self.mode == "chain" else self._pattern_run())
        return self._cache[1]

    def length(self):
        if self.mode == "pattern":
            return self.horizon
        if self.mode == "chain":
            return self._eng().now
        s = self.song
        return s.measure_start(len(s.timesigs)) if s.timesigs else 1920

    def _run(self, song):
        eng = Engine(song)
        eng.run(max_ticks=self.length())
        return eng

    def render(self):
        if self.mode == "chain":
            eng = self._eng()
            okey = ("chain", self.chain_idx, self.version)
            if self._orig_key != okey:
                self.original, self._orig_key = _notes(self._chain_run(neutral=True).out), okey
            return {
                "events": [[t, trk, list(d)] for t, trk, d in eng.out if trk != CLOCK_TRACK],
                "tempo": eng.chain.tempo, "tempoChanges": eng.tempo_changes, "length": eng.now,
                "dropped": eng.dropped_notes, "original": self.original,
            }
        if self.mode == "pattern":
            eng = self._eng()
            okey = (self.style_idx, self.start, tuple(self.requests), self.horizon, self.quantize)
            if self._orig_key != okey:
                self.original, self._orig_key = _notes(self._pattern_run(neutral=True).out), okey
            return {
                "events": [[t, trk, list(d)] for t, trk, d in eng.out if trk != CLOCK_TRACK],
                "tempo": self.style.tempo, "tempoChanges": eng.tempo_changes, "length": self.horizon,
                "dropped": eng.dropped_notes, "original": self.original,
            }
        eng = self._run(self.song)
        if self.original is None:
            neutral = dataclasses.replace(self.song, params={t: TrackParams(channel=self.song.param(t).channel)
                                                             for t in self.song.tracks})
            self.original = _notes(self._run(neutral).out)
        return {
            "events": [[t, trk, list(d)] for t, trk, d in eng.out if trk != CLOCK_TRACK],
            "tempo": self.song.tempo,
            "tempoChanges": eng.tempo_changes,
            "length": self.length(),
            "dropped": eng.dropped_notes,
            "original": self.original,
        }

    def _voice(self, t):
        """Voce ricordata dalla frase della section di partenza (header +0x0e/+0x0f/+0x10): [MSB, LSB, programma 1-128]."""
        if self.mode not in ("pattern", "chain"):
            return None
        ph = self.style.phrase(self.style.sections[self.start].phrases[t])
        return [ph.bank[0], ph.bank[1], ph.program + 1] if ph else None

    def arp(self):
        """Parametri dell'arpeggio correnti: dello stile in Pattern/Chain, della Song altrimenti."""
        return self.style.arp if self.mode in ("pattern", "chain") else self.song_arp

    def info(self):
        s = self.song
        tracks = []
        for t in sorted(s.tracks):
            data = s.tracks[t]
            keys = [E.decode_note(ev)[1] for ev in E.iter_events(data) if E.is_note(ev[0])]
            p = dataclasses.asdict(s.param(t))
            tracks.append({"track": t, "bytes": len(data), "notes": len(keys), "params": p,
                           "avgNote": sum(keys) / len(keys) if keys else 60, "voice": self._voice(t)})
        info = {
            "name": self.name, "tempo": s.tempo, "transpose": s.transpose - TRANSPOSE_CENTER,
            "measures": len(s.timesigs), "timesigs": ["%d/%d" % timesig_decode(c) for c in s.timesigs],
            "measureStarts": [s.measure_start(m) for m in range(len(s.timesigs) + 1)],
            "tracks": tracks, "hasTempoTrack": len(s.tempo_track) > 1,
            "ratioLabels": [f"{r * 100 // 12}%" for r in RATIO_TABLE], "mode": self.mode,
            "arp": dataclasses.asdict(self.arp()),
        }
        if self.mode in ("pattern", "chain"):
            st = self.style
            info["memories"] = {"mutes": list(st.mutes),
                                "scenes": [None if sc is None else sc.mute for sc in st.scenes]}
        if self.mode == "chain":
            eng = self._eng()
            info.update(measures=len(eng.measure_marks), timesigs=["%d/%d" % timesig_decode(c) for _, c in eng.measure_marks],
                        measureStarts=[t for t, _ in eng.measure_marks] + [eng.now], hasTempoTrack=bool(eng.chain.bpm))
            steps, pend = [], None
            for op, v in eng.chain.commands():
                if op in ("style", "style80"):
                    pend = _style_label(v | (0x80 if op == "style80" else 0))
                elif op == "section":
                    pend = (pend or "") + ":" + "ABCDEFGHIJKLMNOP"[v & 0xF]
                elif op == "wait":
                    steps.append([pend or "=", v])
                    pend = None
            info["chain"] = {
                "chains": [c.name for c in self.chains], "chain": self.chain_idx, "steps": steps,
                "timeline": [[t, _style_label(s), c & 0xF] for t, s, c in eng.chain_log],     # (tick, stile, section)
                "styleNames": {_style_label(n): x.name for n, x in eng.styles.items()},
                "ended": eng.stopped, "missing": len(eng.missing), "missingStyles": sorted(eng.missing_styles),
                "muteLog": [[t, sorted(m)] for t, m in eng.mute_log],
                "sceneLog": [list(x) for x in eng.scene_log],
            }
        if self.mode == "pattern":
            st, eng = self.style, self._eng()
            starts, codes = measure_grid(st, eng.section_log, self.horizon)
            info.update(measures=len(starts), timesigs=["%d/%d" % timesig_decode(c) for c in codes],
                        measureStarts=starts + [self.horizon], hasTempoTrack=False)
            info["pattern"] = {
                "styles": [x.name for x in self.styles], "style": self.style_idx, "start": self.start,
                "chains": [c.name for c in self.chains], "meters": R.METERS,
                "quantize": self.quantize, "requests": self.requests, "timeline": eng.section_log,
                "missing": len(eng.missing),
                "sections": [{"measures": sec.measures, "timesig": "%d/%d" % timesig_decode(sec.timesig),
                              "tracks": [_phrase_label(k, st) for k in sec.phrases],
                              "keys": [list(k) if k else None for k in sec.phrases], "shift": list(sec.patch2)}
                             for sec in st.sections],
                "phraseInfo": {str(k[1]): {"name": p.name, "measures": p.measures, "timesig": "%d/%d" % timesig_decode(p.timesig)}
                               for k, p in st.phrases.items() if k[0] == "U"},
            }
        return info

    def _set_params(self, body):
        s = self.song
        if "arp" in body:                         # pagina SETUP > Arpeggio
            a, v = self.arp(), body["arp"]
            if "type" in v:
                a.type = _clamp(v["type"], (0, 5))
            for k in ("sort", "hold"):
                if k in v:
                    setattr(a, k, bool(v[k]))
            if "octaves" in v:
                a.octaves = _clamp(v["octaves"], (1, 4))
        if "transpose" in body:
            s.transpose = TRANSPOSE_CENTER + _clamp(body["transpose"], (-36, 36))
        if "tempo" in body:                       # BPM fisso: sostituisce la traccia tempo
            s.tempo = _clamp(body["tempo"], (10, 3000))
            s.tempo_track = bytes((E.END,))
        for tr, params in body.get("tracks", {}).items():     # scena: parametri di piu' tracce insieme
            self._set_params({"track": int(tr), "params": params})
        t = body.get("track")
        if t is None or t not in s.tracks:
            return
        p = s.param(t)
        for k, v in body.get("params", {}).items():
            if k in LIMITS:
                v = _clamp(v, LIMITS[k])
                if k == "fb_note" and v > 24:
                    v = 127
                setattr(p, k, v)
            elif k in ("play_loop", "transpose_enabled"):
                setattr(p, k, bool(v))
            elif k == "grid":
                p.grid = [GridSlot(**{f: _clamp(g.get(f, 0), GRID_LIMITS[f]) for f in GRID_LIMITS}) for g in v[:16]]
                p.grid += [GridSlot() for _ in range(16 - len(p.grid))]
        if body.get("reset"):
            s.params[t] = TrackParams(channel=p.channel)

    def set_params(self, body):
        self._set_params(body)
        if self.mode in ("pattern", "chain"):
            self._sync_style()
            self.version += 1

    def dump(self, t):
        data = self.song.tracks[t]
        rows, tick = [], 0
        for ev in E.iter_events(data):
            if E.is_wait(ev[0]):
                tick += E.wait_value(ev)
                continue
            rows.append([tick, E.describe(ev), ev.hex(" ")])
        return rows

    def export(self):
        eng = self._eng() if self.mode in ("pattern", "chain") else self._run(self.song)
        tempo = eng.chain.tempo if self.mode == "chain" else self.song.tempo
        smf = convert.output_to_smf(eng.out, eng.tempo_changes, tempo)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "out.mid")
            S.write(smf, path)
            with open(path, "rb") as f:
                return f.read()


def _notes(out):
    """Coppie note-on/off dell'uscita: [inizio, fine, traccia, nota, velocity]."""
    open_, res = {}, []
    for tick, trk, d in out:
        if len(d) == 3 and d[0] & 0xF0 == 0x90:
            key = (trk, d[0] & 0xF, d[1])
            if d[2]:
                open_.setdefault(key, []).append((tick, d[2]))
            elif open_.get(key):
                t0, v = open_[key].pop(0)
                res.append([t0, tick, trk, d[1], v])
    return res


STATE = State()


def _load_demo():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "demo.mid")
        with open(os.devnull, "w") as null, _redirect(null):
            cmd_demo(argparse.Namespace(output=path))
        STATE.load_file(path, "DEMO")


class _redirect:
    def __init__(self, f):
        self.f = f

    def __enter__(self):
        import sys
        self.old, sys.stdout = sys.stdout, self.f

    def __exit__(self, *a):
        import sys
        sys.stdout = self.old


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json", extra=None):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            with _lock:
                if path in ("/", "/index.html"):
                    with open(os.path.join(STATIC, "index.html"), "rb") as f:
                        return self._send(200, f.read(), "text/html; charset=utf-8")
                if path == "/api/song":
                    return self._send(200, STATE.info())
                if path == "/api/render":
                    return self._send(200, STATE.render())
                if path.startswith("/vrom/"):
                    rel = path[len("/vrom/"):]
                    import re
                    if re.fullmatch(r"(samples/)?[\w.-]+\.(json|wav)", rel) and os.path.isfile(os.path.join(VROM, rel)):
                        with open(os.path.join(VROM, rel), "rb") as f:
                            return self._send(200, f.read(), "application/json" if rel.endswith(".json") else "audio/wav",
                                              {"Cache-Control": "max-age=3600"})
                    return self._send(404, {"error": "virtual ROM non trovata (python3 -I scripts/vrom.py vrom)"})
                if path.startswith("/api/phrase/"):
                    return self._send(200, STATE.phrase_notes(int(path.rsplit("/", 1)[1])))
                if path == "/api/style.json":
                    name = (STATE.style.name.strip() or "stile").replace(" ", "_") + ".rs7k.json"
                    return self._send(200, STATE.style_json(), "application/json",
                                      {"Content-Disposition": f'attachment; filename="{name}"'})
                if path.startswith("/api/dump/"):
                    return self._send(200, STATE.dump(int(path.rsplit("/", 1)[1])))
                if path == "/api/export.mid":
                    name = (os.path.splitext(STATE.name)[0] or "uscita") + "_rs7k.mid"
                    return self._send(200, STATE.export(), "audio/midi",
                                      {"Content-Disposition": f'attachment; filename="{name}"'})
            self._send(404, {"error": "non trovato"})
        except Exception as e:                       # errore mostrato nella pagina
            self._send(500, {"error": f"{type(e).__name__}: {e}"})

    def do_POST(self):
        path = self.path.split("?")[0]
        try:
            with _lock:
                if path == "/api/load":
                    raw = self._body()
                    name = self.headers.get("X-Filename", "brano.mid")
                    with tempfile.TemporaryDirectory() as d:
                        p = os.path.join(d, "in.bin")
                        with open(p, "wb") as f:
                            f.write(raw)
                        STATE.load_file(p, os.path.basename(name))
                    return self._send(200, STATE.info())
                if path == "/api/newstyle":
                    STATE.new_style()
                    return self._send(200, STATE.info())
                if path == "/api/record":
                    if STATE.mode != "pattern":
                        raise ValueError("la registrazione funziona nel modo Pattern")
                    STATE.record_op(json.loads(self._body() or b"{}"))
                    return self._send(200, STATE.info())
                if path == "/api/demo":
                    _load_demo()
                    return self._send(200, STATE.info())
                if path == "/api/params":
                    STATE.set_params(json.loads(self._body() or b"{}"))
                    return self._send(200, STATE.info())
                if path == "/api/pattern":
                    if STATE.mode not in ("pattern", "chain"):
                        raise ValueError("nessuno stile caricato (LOAD di un file .R2A)")
                    STATE.pattern_op(json.loads(self._body() or b"{}"))
                    return self._send(200, STATE.info())
            self._send(404, {"error": "non trovato"})
        except Exception as e:
            self._send(400, {"error": f"{type(e).__name__}: {e}"})


def main(argv=None):
    ap = argparse.ArgumentParser(prog="rs7k.gui")
    ap.add_argument("file", nargs="?", help="SMF o file .R2A/.R2P da caricare all'avvio (default: brano demo)")
    ap.add_argument("--port", type=int, default=8700)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args(argv)
    if args.file:
        STATE.load_file(args.file, os.path.basename(args.file))
    else:
        _load_demo()
    srv = None
    for port in range(args.port, args.port + 20):       # porta occupata (es. un'altra copia aperta): prova la successiva
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            print(f"porta {port} occupata, provo {port + 1}")
    if srv is None:
        raise SystemExit(f"nessuna porta libera tra {args.port} e {args.port + 19}")
    url = f"http://localhost:{port}/"
    print(f"RS7000 prototipo: {url}  (Ctrl+C per uscire)")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
