#!/usr/bin/env python3
"""Virtual ROM dei kit di batteria: ogni suono dei kit della ROM RS7000 (bank 126, programmi 1-63, nomi dal CSV
`RS7000 DrumKits and Hits.csv`) viene sostituito dal campione piu' somigliante di una libreria .R3P di terzi
(categoria dal nome, "epoca" Analog 70/80/90 -> CR-78/808/909, RX5...; i suoni "Reverse" sono il campione rovesciato).
Piu' una mappa General MIDI (bank 127, StandKit) per le tracce di batteria senza kit.

  python3 -I scripts/vrom.py OUTDIR [--r3p FILE.R3P] [--lists DIR_EXCEL] [--csv FILE.csv]

Scrive OUTDIR/vrom.json e OUTDIR/samples/*.wav. I campioni sono di terzi: solo uso personale, non redistribuire.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
import wave
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.path.join(ROOT, 'Online_Yamaha RS7000', '004 Misc', '3rd Party Samples', 'Drum Machines', 'Drum Machines')

# Programmi del bank 126 (manuale, Voice List p.292) -> colonna del CSV. Le varianti "N" (note on/off) usano gli
# stessi suoni. RevrsKit (54) non e' nel CSV.
PROGRAMS = {
    1: 'AnlgKit1', 2: 'AnlgKit2', 3: 'RhBox Kit', 4: 'Synth Kit', 5: 'SE Kit', 6: 'Psych Kit', 7: 'Acid Kit',
    8: 'Techno Kit', 9: 'Ambnt Kit', 10: 'Hard Kit', 11: 'Hous Kit1', 12: 'Break Kit', 13: 'Jungl Kit',
    14: 'D&B Kit', 15: 'Big Kit', 16: 'HipHp Kit', 17: 'Aco Kit', 18: 'Jazz Kit', 19: 'Brush Kit', 20: 'Percs Kit',
    21: 'BD Kit', 22: 'HH&Cy Kit', 23: 'SD Kit', 24: 'Tom Kit', 25: 'SFX Kit1', 26: 'SFX Kit2',
    47: 'RX Kit', 48: 'Elect Kit', 49: 'Hous Kit2', 50: 'HipKit2', 51: 'R&B Kit', 52: 'Smoth Kit', 53: 'Human Kit',
    62: 'Perc2 Kit', 63: 'SFX Kit3',
}
for p, base in zip(range(27, 47), range(1, 21)):        # AnlgKt1N .. PercKt1N
    PROGRAMS[p] = PROGRAMS[base]
for p, base in zip(range(55, 62), range(47, 54)):        # RX Kit N .. HumanKtN
    PROGRAMS[p] = PROGRAMS[base]

# categorie della libreria (indice del kit nel .R3P = programma SmpCmn - 1) e parole chiave dei nomi ROM
CATS = [  # (categoria, kit della libreria, parole chiave nel nome ROM)
    ('hh', [2], ('hi-hat', 'hihat', 'hh ')),
    ('rim', [5], ('side stick', 'rim')),
    ('clap', [3], ('clap', 'finger snap')),
    ('snare', [4], ('snare', 'brush slap', 'brush tap', 'brush swirl')),
    ('bd', [0, 1], ('bd ', 'bd', 'kick', 'big drum', 'punch')),
    ('tom', [6], ('tom',)),
    ('ride', [7], ('ride',)),
    ('crash', [8], ('crash', 'cymbal', 'splash', 'china')),
    ('conga', [9], ('conga', 'bongo')),
    ('cowbell', [13], ('cowbell',)),
    ('tamb', [14], ('tamb',)),
    ('timbale', [15], ('timbale',)),
    ('cabasa', [11], ('cabasa', 'shaker', 'shekere', 'maraca')),
    ('clave', [12], ('clave', 'sticks', 'castanet', 'wood', 'log drum')),
    ('perc', [10], ('agogo', 'triangle', 'gong', 'whistle', 'guiro', 'cuica', 'djembe', 'tabla', 'udu', 'surdo',
                    'taiko', 'bell', 'timpani', 'vibraslap', 'quijada', 'tambourine')),
]
ERA = [  # (parole nel nome ROM, parole nel nome del campione)
    (('analog 8', ' 80', ' 81', ' 82', ' 83'), ('808', 'tr-808', 'tr808')),
    (('analog 9', ' 90', ' 91', ' 92', ' 93', ' 94', ' 95'), ('909', 'tr-909', 'tr909')),
    (('analog 7', ' 70'), ('cr78', 'cr-78', 'cr 78', '707', '727')),
    (('rx5', 'rx7', 'rx'), ('rx', 'dmx', 'linn')),
    (('electro', 'synth', 'fx', 'distortion', 'hammer', 'blip', 'rubber', 'gate', 'tek', 'industrial'),
     ('synth', 'ms20', 'sh', 'modular', 'dist', 'fx')),
    (('human', 'acoustic', 'room', 'dry', 'jazz', 'brush', 'piccolo', 'soft', 'light', 'heavy'),
     ('acoustic', 'linn', 'dmx', 'drumulator', 'real')),
]
GM = {  # StandKit: nota GM -> nome usato per scegliere il campione
    35: 'BD Analog 80', 36: 'BD Analog 90', 37: 'Side Stick Analog 80', 38: 'Snare Analog 90', 39: 'Hand Clap Analog 80',
    40: 'Snare Analog 80', 41: 'Tom Analog 80 L', 42: 'Hi-Hat Closed Analog 90', 43: 'Tom Analog 80 L',
    44: 'Hi-Hat Pedal Analog 80', 45: 'Tom Analog 80 M', 46: 'Hi-Hat Open Analog 90', 47: 'Tom Analog 80 M',
    48: 'Tom Analog 80 H', 49: 'Crash Cymbal 90', 50: 'Tom Analog 80 H', 51: 'Ride Cymbal 90', 52: 'Crash Cymbal 2',
    53: 'Ride Cymbal Bell', 54: 'Tambourine', 55: 'Crash Cymbal 3', 56: 'Cowbell Analog 80', 57: 'Crash Cymbal 4',
    58: 'Vibraslap', 59: 'Ride Cymbal 2', 60: 'Bongo H', 61: 'Bongo L', 62: 'Conga H Mute', 63: 'Conga H Open',
    64: 'Conga L', 65: 'Timbale H', 66: 'Timbale L', 67: 'Agogo H', 68: 'Agogo L', 69: 'Cabasa', 70: 'Maracas',
    75: 'Claves', 76: 'Wood Block H', 77: 'Wood Block L', 81: 'Triangle Open',
}


def load_r3a():
    spec = importlib.util.spec_from_file_location('r3a', os.path.join(HERE, 'r3a.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def read_lists(folder):
    """Excel 'Drum Lists': {kit (programma-1): {nota: nome del campione}}."""
    out = {}
    for f in os.listdir(folder):
        try:
            z = zipfile.ZipFile(os.path.join(folder, f))
        except (zipfile.BadZipFile, IsADirectoryError):
            continue
        ss = [''.join(re.findall(r'<t[^>]*>([^<]*)</t>', x))
              for x in re.findall(r'<si>(.*?)</si>', z.read('xl/sharedStrings.xml').decode('utf8'), re.S)]
        rows = {}
        for r in re.findall(r'<row r="(\d+)"[^>]*>(.*?)</row>', z.read('xl/worksheets/sheet1.xml').decode('utf8'), re.S):
            cells = {}
            for col, attrs, v in re.findall(r'<c r="([A-Z]+)\d+"([^>]*)>(?:<f>.*?</f>)?(?:<v>([^<]*)</v>)?', r[1]):
                cells[col] = ss[int(v)] if 't="s"' in attrs and v else v
            rows[int(r[0])] = cells
        prog = int(float(rows[3]['C']))
        notes = {}
        for cells in rows.values():
            a, c = cells.get('A', ''), cells.get('C', '')
            if a and c and re.fullmatch(r'\d+(\.0)?', a.strip()):
                notes[int(float(a))] = c.strip()
        out[prog - 1] = notes
    return out


def read_csv(path):
    import csv
    with open(path, newline='', encoding='latin1') as f:
        rows = list(csv.reader(f))
    head = rows[0]
    kits = {name: {} for name in head[1:]}
    for r in rows[1:]:
        note = int(r[0])
        for name, v in zip(head[1:], r[1:]):
            if v.strip():
                kits[name][note] = v.strip()
    return kits


def category(name):
    n = ' ' + name.lower() + ' '
    for cat, kits, words in CATS:
        if any(w in n for w in words):
            return cat, kits
    return None, None


def choose(rom_name, lib, used_rank):
    """Campione della libreria per un nome ROM: (kit, nota, nome campione, rovesciato) o None."""
    rev = rom_name.lower().startswith('reverse ')
    base = rom_name[8:] if rev else rom_name
    cat, kits = category(base)
    if cat is None:
        return None
    low = ' ' + base.lower() + ' '
    want_open = cat == 'hh' and 'open' in low
    want_pedal = cat == 'hh' and 'pedal' in low
    cands = []
    for k in kits:
        for note, sname in sorted(lib.get(k, {}).items()):
            s = sname.lower()
            score = 0
            for rom_words, smp_words in ERA:
                if any(w in low for w in rom_words) and any(w in s for w in smp_words):
                    score += 10
            if cat == 'hh':
                is_open = bool(re.search(r'\boh|ohh|ophh|open|\bop\b|\bop[\s._-]|op-hat|hat_o\b|_o\.|\bo\.wav', s))
                is_pedal = 'pedal' in s or 'ph' in s
                score += 8 if (want_open == is_open) else -8
                if want_pedal and is_pedal:
                    score += 4
            if cat == 'tom':
                for tag, ws in (('l', ('low', ' lo', 'lt', ' l.', ' l ')), ('h', ('high', ' hi', 'ht', ' h.', ' h ')),
                                ('m', ('mid', 'mt', ' m.', ' m '))):
                    if re.search(r'\b%s\b' % tag, low) and any(w in ' ' + s for w in ws):
                        score += 6
            if cat == 'bd' and k == 1 and any(w in low for w in ('electro', 'synth', 'distortion', 'blip', 'rubber', 'fx')):
                score += 5
            cands.append((score, k, note, sname))
    if not cands:
        return None
    best = max(c[0] for c in cands)
    top = [c for c in cands if c[0] == best]
    # stessa scelta a ogni costruzione, ma nomi ROM diversi prendono campioni diversi
    h = int(hashlib.md5(base.encode()).hexdigest(), 16)
    c = top[h % len(top)]
    return c[1], c[2], c[3], rev


def write_wav(rec, path, reverse):
    pcm = bytearray(rec['pcm'])
    frames = bytearray(len(pcm))
    frames[0::2], frames[1::2] = pcm[1::2], pcm[0::2]             # big-endian -> little-endian
    if reverse:
        a = memoryview(frames).cast('h').tolist()
        a.reverse()
        import array
        frames = bytearray(array.array('h', a).tobytes())
    with wave.open(path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(bytes(frames))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--r3p', default=os.path.join(LIB, 'DRUMCMN.R3P'))
    ap.add_argument('--lists', default=os.path.join(LIB, 'Drum Lists'))
    ap.add_argument('--csv', default=os.path.join(ROOT, 'RS7000FGrp', 'RS7000 DrumKits and Hits.csv'))
    a = ap.parse_args()
    r3a = load_r3a()
    with open(a.r3p, 'rb') as f:
        kits = r3a.parse(f.read())
    recs = {(k, r['key']): r for k, kit in enumerate(kits) for r in kit['records']}
    lib = read_lists(a.lists)
    lib = {k: {n: s for n, s in notes.items() if (k, n) in recs} for k, notes in lib.items()}
    rom = read_csv(a.csv)
    os.makedirs(os.path.join(a.out, 'samples'), exist_ok=True)
    files, used = {}, {}

    def sample_file(k, n, rev):
        key = (k, n, rev)
        if key not in files:
            fn = 'k%02d_n%03d%s.wav' % (k, n, '_r' if rev else '')
            write_wav(recs[(k, n)], os.path.join(a.out, 'samples', fn), rev)
            files[key] = fn
        return files[key]

    def build(names):
        notes, miss = {}, 0
        for note, name in sorted(names.items()):
            c = choose(name, lib, used)
            if c is None:
                miss += 1
                continue
            k, n, sname, rev = c
            notes[str(note)] = {'file': sample_file(k, n, rev), 'rom': name, 'sample': sname, 'reverse': rev}
        return notes, miss

    out = {'note': 'Virtual ROM del prototipo: campioni di terzi, solo uso personale.',
           'source': os.path.basename(a.r3p), 'kits': {}}
    report = []
    for prog, col in sorted(PROGRAMS.items()):
        notes, miss = build(rom[col])
        out['kits']['126:%d' % prog] = {'name': col, 'notes': notes}
        report.append((prog, col, len(notes), miss))
    notes, miss = build(GM)
    out['kits']['127:1'] = {'name': 'StandKit (GM)', 'notes': notes}
    report.append((1, 'GM 127', len(notes), miss))
    with open(os.path.join(a.out, 'vrom.json'), 'w') as f:
        json.dump(out, f, indent=1)
    for prog, col, n, miss in report:
        print('%3d %-11s %3d note con campione, %3d senza (voci, effetti)' % (prog, col, n, miss))
    print('%d file WAV in %s' % (len(files), os.path.join(a.out, 'samples')))


if __name__ == '__main__':
    sys.exit(main())
