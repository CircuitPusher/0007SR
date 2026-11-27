#!/usr/bin/env python3
"""Lettore dei file campioni RS7000 (.R3A/.R3P/.R3S, "A0532 SAMPLE"). Formato in SPEC.md 5c.

Uso:
  python3 -I scripts/r3a.py FILE                  # elenco kit e campioni
  python3 -I scripts/r3a.py FILE --wav DIR        # estrae un WAV per tasto (stereo se L+R)
  python3 -I scripts/r3a.py FILE --wav DIR --kit 0

Solo libreria standard.
"""
import argparse
import os
import struct
import sys
import wave

HDR = 0x50          # 0x10 (dimensione) + 0x40 (parametri)


def be32(d, o):
    return struct.unpack('>I', d[o:o + 4])[0]


def nib(b):
    v = 0
    for x in b:
        v = v << 4 | x
    return v


def rate_from_pitch(coarse, fine):
    """Pitch di riproduzione (semitoni, 1/128 di semitono) -> frequenza originale del campione."""
    semis = (coarse - 64) + (fine - 64) / 128
    f = 44100 * 2 ** (semis / 12)
    # il pitch e' quantizzato (32 kHz esce 31996): si aggancia alla frequenza standard piu' vicina entro 0,5%
    for std in (48000, 44100, 32000, 22050, 11025, 5512):
        if abs(f - std) / std < 0.005:
            return std
    return round(f)


def parse(d):
    # "A0532 SAMPLE" = RS7000; "A0636 SAMPLE" nei kit di terzi (004 Misc), stesso formato ma creati da un
    # convertitore: il campo "end" vale quasi sempre 0, quindi la lunghezza utile e' quella del record
    if d[:1] != b'A' or d[6:12] != b'SAMPLE' or d[0x30:0x34] != b'YSFC':
        raise ValueError('non e\' un file campioni RS7000')
    kits, o = [], 0x200
    while d[o:o + 4] != b'\xff' * 4:
        kits.append((be32(d, o), be32(d, o + 4)))
        o += 16
    out = []
    for k, (off, n) in enumerate(kits):
        p, recs = off, []
        for i in range(n):
            size = be32(d, p)
            h = d[p + 0x10:p + HDR]
            recs.append({
                'key': h[0x01], 'size': size, 'frames': size // 2,
                'p00': h[0x00],
                'end': nib(h[0x11:0x16]),                  # ultimo campione, 5 nibble
                'tail': h[0x39],                           # = frames - end (3 o 4)
                'wave_addr': nib(h[0x18:0x1e]),
                'key_lo': h[0x21], 'key_hi': h[0x23],
                'coarse': h[0x26], 'fine': h[0x27],
                'loop_start': nib(h[0x2c:0x31]), 'loop_end': nib(h[0x33:0x38]),
                'pan': h[0x3a], 'left': h[0x3b],
                'pcm': d[p + HDR:p + HDR + size],          # 16 bit con segno, big-endian, mono
                'off': p,
            })
            p += (size + HDR + 15) // 16 * 16
        out.append({'offset': off, 'records': recs, 'end': p})
    return out


def samples(kit):
    """Raggruppa i record per tasto: stereo = coppia (pan basso = L, pan 127 = R)."""
    by = {}
    for r in kit['records']:
        by.setdefault(r['key'], []).append(r)
    return by


def to_wav(recs, path):
    rate = rate_from_pitch(recs[0]['coarse'], recs[0]['fine'])
    if len(recs) == 2:
        # pan 0/127 nei file della macchina, 1/127 nei campioni registrati dal firmware (in MAME)
        L = min(recs, key=lambda r: r['pan'])
        R = max(recs, key=lambda r: r['pan'])
        n = min(len(L['pcm']), len(R['pcm'])) // 2
        lp, rp = L['pcm'][:2 * n], R['pcm'][:2 * n]
        frames = bytearray(4 * n)                       # L R interlacciati, little-endian
        frames[0::4], frames[1::4] = lp[1::2], lp[0::2]
        frames[2::4], frames[3::4] = rp[1::2], rp[0::2]
        ch = 2
    else:
        pcm = recs[0]['pcm']
        frames = bytearray(len(pcm))
        frames[0::2], frames[1::2] = pcm[1::2], pcm[0::2]     # big-endian -> little-endian
        ch = 1
    with wave.open(path, 'wb') as w:
        w.setnchannels(ch)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return rate, ch


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('file')
    ap.add_argument('--wav', help='cartella di uscita')
    ap.add_argument('--kit', type=int)
    a = ap.parse_args()
    d = open(a.file, 'rb').read()
    kits = parse(d)
    if not kits:
        print('%s: nessun campione (file vuoto, %d byte)' % (a.file, len(d)))
        return
    print('%s: %d kit, fine dati %#x, file %#x' % (a.file, len(kits), kits[-1]['end'], len(d)))
    for k, kit in enumerate(kits):
        if a.kit is not None and k != a.kit:
            continue
        by = samples(kit)
        keys = sorted(by)
        r0 = kit['records'][0]
        stereo = sum(1 for v in by.values() if len(v) == 2)
        print('kit %d @%#x: %d record, %d tasti %d-%d, %d stereo, %d Hz' % (
            k, kit['offset'], len(kit['records']), len(keys), keys[0], keys[-1], stereo,
            rate_from_pitch(r0['coarse'], r0['fine'])))
        if a.wav:
            os.makedirs(a.wav, exist_ok=True)
            for key in keys:
                path = os.path.join(a.wav, 'kit%d_key%03d.wav' % (k, key))
                to_wav(by[key], path)
        else:
            for key in keys[:4]:
                r = by[key][0]
                print('   tasto %3d: %6d campioni, end %d, loop %d-%d, p00=%d' % (
                    key, r['frames'], r['end'], r['loop_start'], r['loop_end'], r['p00']))
            if len(keys) > 4:
                print('   ...')


if __name__ == '__main__':
    sys.exit(main())
