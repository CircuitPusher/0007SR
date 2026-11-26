#!/usr/bin/env python3
"""Mette nella virtual ROM i campioni del Samplepack (RM1x) che hanno lo stesso nome del suono RS7000
(Drum Voice List, manuale p.295-312; nomi dal CSV usato da vrom.py). Si applica sopra la vrom di vrom.py,
si puo' ripetere; chi non ha un nome uguale resta com'era. Campioni di terzi: solo uso personale.

  python3 -I scripts/vrom_pack.py [VROMDIR]      (dopo scripts/vrom.py VROMDIR)

Scrive VROMDIR/samples/rm1x_*.wav, aggiorna VROMDIR/vrom.json e scrive VROMDIR/pack_report.txt.
"""
import glob
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
# in ordine di precedenza
SOURCES = ['RM1xDrumKits/samples', 'Yamaha RM1X']
# nel pacchetto alcuni effetti durano minuti (fino a 9, pieni di audio diverso: esportazione sbagliata): esclusi
MAX_BYTES = 30 * 48000 * 6            # circa 30 s a 48 kHz, 24 bit, stereo

# abbreviazioni usate nei nomi dei file e nel manuale: valgono per entrambi i lati
WORDS = [(r'bassdrum', 'bd'), (r'hi-?hat', 'hh'), (r'\bclosed\b', 'cl'),
         (r'\banalog\b', 'ana'), (r'\bdistort(ion)?\b', 'dist'), (r'\bsynth\b', 'syn'), (r'\bcym\b', 'cymbal'),
         (r'\bgand clap\b', 'hand clap')]       # "Gand": refuso nel nome del file
# nomi LCD a 8 caratteri (o letti male dal PDF) il cui file ha il nome scritto diversamente
ALIAS = {'LasrShot': 'LaserShot', 'PanImpct': 'PanImpact', 'TapeRwnd': 'TapeRewind', 'Helicptr': 'Helicopter',
         'Brokndwn': 'BrokenDown', 'SystmDwn': 'SystemDwn', 'BrstNoiz': 'BurstNoiz', 'Telphon1': 'Telephone1',
         'Telphon2': 'Telephone2', 'Propelr1': 'Propeller', 'Propelr2': 'Propeller2', 'Sonr&CPU': 'SonarandCPU',
         'Turn Tabl': 'TurnTable', 'Door Squeak': 'DoorSqueek', 'MetalNz1': 'MetalNoiz', 'MetalNz2': 'MetalNoiz2'}


def key(name):
    s = name.lower().strip()
    for a, b in WORDS:
        s = re.sub(a, b, s)
    if s.startswith('hh '):
        s = re.sub(r'\bopen\b', 'op', s)
    return re.sub(r'[\s_-]+', '', s)


def library(pack):
    lib = {}
    for src in SOURCES:
        for f in sorted(glob.glob(os.path.join(glob.escape(os.path.join(pack, src)), '*.wav'))):
            if os.path.getsize(f) <= MAX_BYTES:
                lib.setdefault(key(os.path.basename(f)[:-4]), f)
    return lib


def find(lib, rom):
    """(file, da_rovesciare) oppure None. "Reverse X": il file con quel nome, altrimenti X rovesciato."""
    f = lib.get(key(ALIAS.get(rom, rom)))
    if f:
        return f, False
    if rom.startswith('Reverse '):
        f = lib.get(key(rom[8:]))
        if f:
            return f, True
    return None


def assigned(out):
    """VROMDIR/assegnazioni.json (scelte fatte a orecchio con ascolto.html): [{file, bank, prog, name}]."""
    path = os.path.join(out, 'assegnazioni.json')
    if not os.path.isfile(path):
        return []
    with open(path) as f:
        rows = json.load(f)
    for r in rows:
        r['out'] = 'ass_%s.wav' % re.sub(r'\W+', '_', r['file'][:-4])
        shutil.copyfile(os.path.join(out, 'Samplepack', r['file']), os.path.join(out, 'samples', r['out']))
    return rows


# reverse muti -> suono base gia' scelto (Freesound) o assegnato a orecchio
REVERSE_OF = {'RevAlarm': 'Alarm', 'RvGlasNz': 'GlasNoiz', 'Reverse Feet 1': 'Feet 1', 'Reverse Hi Blip': 'Hi Blip',
              'Reverse Vox Whoa!': 'Vox Whoa!', 'RvVxWhoa': 'VoxWhoa!', 'RvVox Yo!': 'Vox Yo!', 'RvVxHuh!': 'Vox Huh!',
              'RevZap1': 'Zap1', 'RevZap2': 'Zap2', 'RevZoom': 'Zoom'}
# scelte di scelte_freesound.json che sono gia' suoni rovesciati: il file va girato
REVERSED_CHOICES = ('RvCarCrs', 'Rv TapeRw', 'Reverse Scratch Stop 1', 'Reverse Scratch Stop 2')


# suoni lunghi: si tiene l'inizio (dal primo campione udibile), al massimo 1 s
TRIM = ('Tibet', 'Bikers', 'Police', 'Telephone FX', 'Cops')
TRIM_SECONDS = 1.0
TRIM_LOUDEST = ('Bikers',)             # qui il secondo piu' forte, non il primo (passaggio che arriva da lontano)


def trim_wav(path, seconds, loudest=False):
    """WAV PCM 16 bit: toglie il silenzio iniziale (sotto -50 dB), taglia a `seconds` e sfuma gli ultimi 20 ms.
    Con `loudest` tiene invece la finestra con piu' energia (a passi di 10 ms), sfumata anche all'inizio."""
    fmt, data = read_wav(path)
    ch, rate = struct.unpack('<HI', fmt[2:8])
    assert struct.unpack('<H', fmt[14:16])[0] == 16
    a = list(struct.unpack('<%dh' % (len(data) // 2), data[:len(data) // 2 * 2]))
    first = next((i for i, x in enumerate(a) if abs(x) > 104), 0) // ch
    size = int(seconds * rate)
    if loudest:
        hop = rate // 100
        energy = [sum(x * x for x in a[i * ch:(i + hop) * ch]) for i in range(0, len(a) // ch, hop)]
        n = size // hop
        first = hop * max(range(max(1, len(energy) - n + 1)), key=lambda i: sum(energy[i:i + n]))
    a = a[first * ch:(first + size) * ch]
    frames, fade = len(a) // ch, int(0.02 * rate)
    for i in range(max(0, frames - fade), frames):
        for c in range(ch):
            a[i * ch + c] = int(a[i * ch + c] * (frames - 1 - i) / fade)
    if loudest:
        for i in range(min(fade, frames)):
            for c in range(ch):
                a[i * ch + c] = int(a[i * ch + c] * i / fade)
    write_wav(path, fmt, struct.pack('<%dh' % len(a), *a))


def freesound(out):
    """VROMDIR/scelte_freesound.json ({nome RS7000: id}, scelte con ascolto_freesound.html): converte le anteprime
    OGG in WAV con afconvert (macOS). Restituisce {nome: voce della vrom}."""
    path = os.path.join(out, 'scelte_freesound.json')
    if not os.path.isfile(path):
        return {}
    with open(path) as f:
        choices = json.load(f)
    res = {}
    for name, sid in choices.items():
        fn = 'fs_%d.wav' % int(sid)
        wav = os.path.join(out, 'samples', fn)
        subprocess.run(['afconvert', '-f', 'WAVE', '-d', 'LEI16',
                        os.path.join(out, 'freesound_preview', '%d.ogg' % int(sid)), wav], check=True)
        if name in TRIM:
            trim_wav(wav, TRIM_SECONDS, name in TRIM_LOUDEST)
        rev = name in REVERSED_CHOICES
        if rev:
            fn = fn[:-4] + '_r.wav'
            reverse_wav(wav, os.path.join(out, 'samples', fn))
        res[name] = {'file': fn, 'rom': name, 'sample': 'freesound %d' % int(sid), 'reverse': rev, 'pack': 'freesound'}
    return res


def local(out):
    """VROMDIR/scelte_locali.json ({nome RS7000: file relativo a VROMDIR}, scelte con ascolto_phatt.html)."""
    path = os.path.join(out, 'scelte_locali.json')
    if not os.path.isfile(path):
        return {}
    with open(path) as f:
        choices = json.load(f)
    res = {}
    for name, src in choices.items():
        fn = 'loc_%s.wav' % re.sub(r'\W+', '_', os.path.basename(src)[:-4])
        shutil.copyfile(os.path.join(out, src), os.path.join(out, 'samples', fn))
        res[name] = {'file': fn, 'rom': name, 'sample': src, 'reverse': False, 'pack': 'locale'}
    return res


def read_wav(path):
    """(chunk fmt, dati audio) di un WAV."""
    d = open(path, 'rb').read()
    pos, fmt, data = 12, None, None
    while pos + 8 <= len(d):
        cid, n = d[pos:pos + 4], struct.unpack('<I', d[pos + 4:pos + 8])[0]
        if cid == b'fmt ':
            fmt = d[pos + 8:pos + 8 + n]
        elif cid == b'data':
            data = d[pos + 8:pos + 8 + n]
        pos += 8 + n + (n & 1)
    return fmt, data


def write_wav(path, fmt, data):
    body = b''.join(c + struct.pack('<I', len(b)) + b + b'\0' * (len(b) & 1) for c, b in ((b'fmt ', fmt), (b'data', data)))
    with open(path, 'wb') as w:
        w.write(b'RIFF' + struct.pack('<I', 4 + len(body)) + b'WAVE' + body)


def reverse_wav(src, dst):
    """WAV PCM rovesciato frame per frame (qualsiasi numero di bit e canali)."""
    fmt, data = read_wav(src)
    step = struct.unpack('<H', fmt[12:14])[0]
    data = data[:len(data) - len(data) % step]
    write_wav(dst, fmt, b''.join(data[i:i + step] for i in range(len(data) - step, -1, -step)))


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'vrom')
    spec = importlib.util.spec_from_file_location('vrom', os.path.join(HERE, 'vrom.py'))
    v = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v)
    csv = v.read_csv(os.path.join(ROOT, 'RS7000FGrp', 'RS7000 DrumKits and Hits.csv'))
    lib = library(os.path.join(out, 'Samplepack'))
    if not lib:
        sys.exit('nessun campione in %s/Samplepack' % out)
    long_files = sorted(os.path.basename(f) for f in glob.glob(os.path.join(glob.escape(out), 'Samplepack', SOURCES[0], '*.wav'))
                        if os.path.getsize(f) > MAX_BYTES)
    path = os.path.join(out, 'vrom.json')
    with open(path) as f:
        rom = json.load(f)
    done, used, missing, total, hits = {}, {}, set(), 0, 0
    for kid, kit in rom['kits'].items():
        msb, prog = map(int, kid.split(':'))
        names = v.GM if msb == 127 else csv[v.PROGRAMS[prog]]
        for note, name in sorted(names.items()):
            total += 1
            m = find(lib, name)
            if not m:
                missing.add(name)
                continue
            src, rev = m
            if m not in done:
                stem = os.path.basename(src)[:-4]
                fn = 'rm1x_%s%s.wav' % (re.sub(r'\W+', '_', stem), '_r' if rev else '')
                if fn in done.values():
                    sys.exit('nome file ripetuto: ' + fn)
                (reverse_wav if rev else shutil.copyfile)(src, os.path.join(out, 'samples', fn))
                done[m] = fn
            hits += 1
            used[name] = (os.path.relpath(src, os.path.join(out, 'Samplepack')), rev)
            kit['notes'][str(note)] = {'file': done[m], 'rom': name, 'sample': os.path.basename(src),
                                       'reverse': rev, 'pack': 'rm1x'}
        kit['notes'] = dict(sorted(kit['notes'].items(), key=lambda x: int(x[0])))
    # voci assegnate a orecchio: normal voice (sezione "voices") e note dei kit con lo stesso nome; vincono sul pack
    rows = assigned(out)
    rom['voices'] = {'%s:%d' % (r['bank'].replace('/', ':'), r['prog']):
                     {'name': r['name'], 'file': r['out'], 'sample': r['file']} for r in rows}
    byname, in_kits = {key(r['name']): r for r in rows}, set()
    for kid, kit in rom['kits'].items():
        msb, prog = map(int, kid.split(':'))
        names = v.GM if msb == 127 else csv[v.PROGRAMS[prog]]
        for note, name in names.items():
            r = byname.get(key(name))
            if r:
                kit['notes'][str(note)] = {'file': r['out'], 'rom': name, 'sample': r['file'],
                                           'reverse': False, 'pack': 'assegnato'}
                missing.discard(name)
                in_kits.add(name)
        kit['notes'] = dict(sorted(kit['notes'].items(), key=lambda x: int(x[0])))
    print('assegnati a orecchio: %d voci; usati anche nei kit: %s' % (len(rows), ', '.join(sorted(in_kits)) or 'nessuno'))
    # Freesound (solo nomi identici) e reverse ricavati dai suoni base
    extra = freesound(out)
    for name, base in REVERSE_OF.items():
        r = next((r for r in rows if r['name'] == base), None)
        e = extra.get(base) or (r and {'file': r['out'], 'sample': r['file'], 'pack': 'assegnato'})
        if e:
            fn = e['file'][:-4] + '_r.wav'
            reverse_wav(os.path.join(out, 'samples', e['file']), os.path.join(out, 'samples', fn))
            extra[name] = {'file': fn, 'rom': name, 'sample': e['sample'], 'reverse': True, 'pack': e['pack']}
    extra.update(local(out))          # le scelte piu' recenti: vincono su Freesound
    placed = set()
    for kid, kit in rom['kits'].items():
        msb, prog = map(int, kid.split(':'))
        names = v.GM if msb == 127 else csv[v.PROGRAMS[prog]]
        for note, name in names.items():
            if name in extra:
                kit['notes'][str(note)] = dict(extra[name])
                placed.add(name)
                missing.discard(name)
        kit['notes'] = dict(sorted(kit['notes'].items(), key=lambda x: int(x[0])))
    with open(path, 'w') as f:
        json.dump(rom, f, indent=1)
    print('Freesound e reverse: %d nomi, non presenti nei kit: %s' % (len(placed), sorted(set(extra) - placed) or 'nessuno'))
    with open(os.path.join(out, 'pack_report.txt'), 'w') as f:
        f.write('# nome RS7000 -> file del Samplepack\n')
        f.writelines('%s -> %s%s\n' % (n, s, ' (rovesciato qui)' if r else '') for n, (s, r) in sorted(used.items()))
        f.write('\n# senza campione con lo stesso nome\n')
        f.writelines(n + '\n' for n in sorted(missing))
        f.write('\n# file del pacchetto esclusi perche\' troppo lunghi\n')
        f.writelines(n + '\n' for n in long_files)
    print('note: %d su %d dal Samplepack; nomi unici %d trovati, %d mancanti; %d file'
          % (hits, total, len(used), len(missing), len(done)))


if __name__ == '__main__':
    main()
