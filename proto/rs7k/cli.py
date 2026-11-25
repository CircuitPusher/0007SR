"""Riga di comando del prototipo.

  python3 -m rs7k.cli play  in.mid out.mid [--swing N] [--shift N] [--gate PCT] [--ratio R]
                                            [--transpose N] [--loop T] [--max-ticks N] [--tracks 0,1]
  python3 -m rs7k.cli dump  in.mid [--track T]      # eventi interni RS7000 di ogni traccia
  python3 -m rs7k.cli pattern file.R2A               # elenco degli stili e delle section
  python3 -m rs7k.cli pattern file.R2A out.mid --style 0 --sections AABH [--quantize Q]
  python3 -m rs7k.cli chain   file.R2A               # elenco delle catene
  python3 -m rs7k.cli chain   file.R2A out.mid --chain 0 [--max-measures N]
"""
import argparse
import sys

from . import convert, events as E, smf as S
from .engine import Engine
from .song import RATIO_TABLE, timesig_decode


def _apply(song, args):
    tracks = [int(x) for x in args.tracks.split(',')] if args.tracks else list(song.tracks)
    for t in tracks:
        p = song.param(t)
        if args.swing is not None:
            p.swing = args.swing
        if args.shift is not None:
            p.clock_shift = args.shift
        if args.gate is not None:
            p.gate_pct = args.gate
        if args.ratio is not None:
            p.ratio = args.ratio
        if args.vel is not None:
            p.vel_offset = args.vel
        if args.note is not None:
            p.note_shift = args.note
    for t in args.loop or []:
        song.param(t).play_loop = True
    if args.transpose is not None:
        song.transpose = 0x40 + args.transpose


def cmd_play(args):
    song = convert.song_from_smf_file(args.input)
    _apply(song, args)
    eng = Engine(song, send_clock=args.clock)
    eng.run(max_ticks=args.max_ticks)
    out = convert.output_to_smf(eng.out, eng.tempo_changes, song.tempo)
    S.write(out, args.output)
    n_on = sum(1 for _, _, d in eng.out if d[0] & 0xF0 == 0x90 and d[2] > 0)
    print(f"tick: {eng.now}  durata: {eng.seconds_at(eng.now):.2f} s  note: {n_on}  "
          f"scartate (lista piena): {eng.dropped_notes}  -> {args.output}")


def cmd_demo(args):
    """Scrive un brano di prova: 16 battute a 125 BPM, batteria sul canale 10 (traccia 9) e basso sul canale 2."""
    tr0 = [S.SmfEvent(0, S.tempo_meta(1250), 0x51), S.SmfEvent(0, bytes((4, 2, 24, 8)), 0x58)]
    drums, bass = [], []
    for bar in range(16):
        for s in range(16):
            t = bar * 1920 + s * 120
            drums += [S.SmfEvent(t, bytes((0x99, 42, 90 if s % 2 else 110))), S.SmfEvent(t + 60, bytes((0x89, 42, 0)))]
            if s % 4 == 0:
                drums += [S.SmfEvent(t, bytes((0x99, 36, 120))), S.SmfEvent(t + 100, bytes((0x89, 36, 0)))]
        for b in range(8):
            t, n = bar * 1920 + b * 240, 36 + (0, 0, 7, 5, 0, 3, 7, 10)[b]
            bass += [S.SmfEvent(t, bytes((0x91, n, 100))), S.SmfEvent(t + 200, bytes((0x81, n, 0)))]
    S.write(S.Smf(480, 1, [tr0, drums, bass]), args.output)
    print(f"scritto {args.output}")


def cmd_dump(args):
    song = convert.song_from_smf_file(args.input)
    print(f"tempo {song.tempo / 10:.1f} BPM, misure {len(song.timesigs)}, "
          f"tempo di misura iniziale {'%d/%d' % timesig_decode(song.timesig_at(0))}")
    sel = [args.track] if args.track is not None else sorted(song.tracks)
    for t in sel:
        data = song.tracks[t]
        print(f"\n== traccia {t} ({len(data)} byte)")
        tick = 0
        for ev in E.iter_events(data):
            if E.is_wait(ev[0]):
                tick += E.wait_value(ev)
                continue
            print(f"{tick:8d}  {E.describe(ev):30s} {ev.hex(' ')}")
    if song.tempo_track:
        print("\n== traccia tempo (0x22)")
        tick = 0
        for ev in E.iter_events(song.tempo_track):
            if E.is_wait(ev[0]):
                tick += E.wait_value(ev)
            else:
                print(f"{tick:8d}  {E.describe(ev)}")


def cmd_pattern(args):
    from .pattern import load_styles, PatternEngine
    from .song import measure_length
    styles = load_styles(args.input)
    if args.output is None:
        for i, st in enumerate(styles):
            secs = ' '.join(f"{chr(65 + s)}{sec.measures}" for s, sec in enumerate(st.sections)
                            if any(sec.phrases))
            print(f"{i:2d} {st.name:16s} {st.tempo / 10:5.1f} BPM  frasi utente {len(st.phrases):3d}  section: {secs}")
        return
    st = styles[args.style]
    order = [ord(c) - 65 for c in args.sections.upper()]
    if not order or any(not 0 <= s < 16 for s in order):
        raise ValueError("--sections: lettere da A a P")
    eng = PatternEngine(st, section=order[0], quantize=args.quantize)
    for nxt in order[1:] + [None]:
        end = eng.section_start + eng.cur.length
        if nxt is not None:
            # richiesta durante l'ultima misura: con quantize 0 il cambio cade esattamente a fine section
            eng.run(max_ticks=end - measure_length(eng.cur.timesig) + 1)
            eng.request_section(nxt)
            eng.run(max_ticks=end + 1)        # il cambio avviene nel tick "end"
            if eng.section_log[-1] != (end, nxt):
                raise ValueError(f"cambio di section non avvenuto a {end}")
        else:
            eng.run(max_ticks=end)
    for v in eng.voices:                      # stop: spegne le note ancora attive
        eng._emit(v.track, (0x90 | v.channel, v.note, 0))
    out = convert.output_to_smf(eng.out, eng.tempo_changes, st.tempo)
    S.write(out, args.output)
    n_on = sum(1 for _, _, d in eng.out if d[0] & 0xF0 == 0x90 and d[2] > 0)
    print(f"{st.name}: section {args.sections.upper()}, {eng.now} tick, {eng.seconds_at(eng.now):.1f} s, "
          f"note {n_on}, frasi preset non disponibili {len(eng.missing)} -> {args.output}")


def cmd_chain(args):
    from .pattern import load_styles
    from .chain import load_chains, ChainEngine, STYLE_OFF, STYLE_END
    chains = load_chains(args.input)
    if not chains:
        raise ValueError("nessuna catena nel file")
    names = {STYLE_OFF: "OFF", STYLE_END: "END"}
    if args.output is None:
        for i, ch in enumerate(chains):
            steps, pend = [], None
            for op, v in ch.commands():
                if op in ("style", "style80"):
                    pend = names.get(v, f"{v + 1:02d}") + ("*" if op == "style80" else "")
                elif op == "section":
                    pend = (pend or "") + chr(65 + v)
                elif op == "wait":
                    steps.append(f"{pend or '='}x{v}")
                    pend = None
            print(f"{i:2d} {ch.name:16s} {ch.tempo / 10:5.1f} BPM  {' '.join(steps)}")
        return
    styles = load_styles(args.input)
    eng = ChainEngine(styles, chains[args.chain])
    eng.run(max_ticks=args.max_measures * 1920)
    for v in eng.voices:                      # limite raggiunto: spegne le note ancora attive
        eng._emit(v.track, (0x90 | v.channel, v.note, 0))
    out = convert.output_to_smf(eng.out, eng.tempo_changes, eng.chain.tempo)
    S.write(out, args.output)
    n_on = sum(1 for _, _, d in eng.out if d[0] & 0xF0 == 0x90 and d[2] > 0)
    fine = "END" if eng.stopped else f"limite di {args.max_measures} misure"
    extra = f", stili mancanti {sorted(eng.missing_styles)}" if eng.missing_styles else ""
    print(f"{eng.chain.name}: {eng.measure} misure fino a {fine}, {eng.seconds_at(eng.now):.1f} s, note {n_on}, "
          f"frasi preset non disponibili {len(eng.missing)}{extra} -> {args.output}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="rs7k")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("play", help="converte un SMF, lo suona col motore e scrive l'uscita MIDI come SMF")
    p.add_argument("input")
    p.add_argument("output")
    p.add_argument("--tracks", help="tracce a cui applicare i parametri (default tutte), es. 0,9")
    p.add_argument("--swing", type=int, help="swing in tick (param [6])")
    p.add_argument("--shift", type=int, help="clock shift in passi da 5 tick (param [5])")
    p.add_argument("--gate", type=int, help="percentuale gate 0..200 (param [2])")
    p.add_argument("--ratio", type=int, choices=range(len(RATIO_TABLE)), help="rapporto di tempo (5 = x1)")
    p.add_argument("--vel", type=int, help="offset di velocity (param [3])")
    p.add_argument("--note", type=int, help="trasposizione della traccia (param [1])")
    p.add_argument("--transpose", type=int, help="trasposizione globale della Song in semitoni")
    p.add_argument("--loop", type=int, action="append", help="attiva Track Play Loop sulla traccia (ripetibile)")
    p.add_argument("--max-ticks", type=int, help="limite di tick (necessario con --loop)")
    p.add_argument("--clock", action="store_true", help="genera anche F8 ogni 20 tick")
    p.set_defaults(func=cmd_play)
    d = sub.add_parser("dump", help="mostra gli eventi interni dopo la conversione")
    d.add_argument("input")
    d.add_argument("--track", type=int)
    d.set_defaults(func=cmd_dump)
    q = sub.add_parser("pattern", help="modo Pattern da un file .R2A/.R2P: elenco stili o uscita MIDI")
    q.add_argument("input")
    q.add_argument("output", nargs="?")
    q.add_argument("--style", type=int, default=0, help="numero dello stile (da 0)")
    q.add_argument("--sections", default="A", help="ordine delle section, es. AABH")
    q.add_argument("--quantize", type=int, default=0, choices=range(5),
                   help="PATTERN QUANTIZE: 0 misura, 1..4 = 1/2, 1/4, 1/8, 1/16")
    q.set_defaults(func=cmd_pattern)
    c = sub.add_parser("chain", help="modo Chain da un file .R2A: elenco delle catene o uscita MIDI")
    c.add_argument("input")
    c.add_argument("output", nargs="?")
    c.add_argument("--chain", type=int, default=0, help="numero della catena (da 0)")
    c.add_argument("--max-measures", type=int, default=999, help="limite se la catena non finisce con END")
    c.set_defaults(func=cmd_chain)
    m = sub.add_parser("demo", help="scrive un brano MIDI di prova (batteria + basso)")
    m.add_argument("output", nargs="?", default="demo.mid")
    m.set_defaults(func=cmd_demo)
    args = ap.parse_args(argv)
    if args.cmd == "play" and args.loop and args.max_ticks is None:
        ap.error("--loop richiede --max-ticks")
    try:
        args.func(args)
    except FileNotFoundError as e:
        ap.exit(1, f"rs7k: file non trovato: {e.filename}\n"
                   f"Per un brano di prova: python3 -m rs7k.cli demo demo.mid\n")
    except ValueError as e:
        ap.exit(1, f"rs7k: {e}\n")


if __name__ == "__main__":
    sys.exit(main())
