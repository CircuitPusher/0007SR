#!/usr/bin/env python3
"""ROM d'onda virtuale per il driver MAME rs7000, ricavata da vrom/ (campioni di terzi: non redistribuire).

  python3 scripts/vrom_rs7k.py <0532OS_.PGM> [vrom/vrom.json] [MAME/roms/rs7000/vrom.bin]

Catena del firmware (OS 1.22), verificata sul codice:
  - voce di batteria banco 126 programma p (1-63) -> indice di kit T[p-1], tabella a 0x803882A6 (8c0c4c10,
    8c0cfbe0); banco 127 (StandKit GM) -> kit 0; banco 64 = kit utente (campioni, non toccati).
  - kit i = 0x80200088 + i*0xD26 (8c14ee68): intestazione 0x66 byte + 96 tasti da 0x22 byte, tasto = nota - 12
    (8c142f4e); byte 0 del tasto: bit 7 = attivo, bit 6-5 = tipo (0 = forma d'onda preset), +4 = numero (16 bit).
  - forma d'onda n (< 0x3F0) -> indice u16 a 0x803272E0 + 2n -> elementi da 0x24 byte da 0x803156F4 + 0x24*indice
    (8c143590): +0x04 lunghezza prima del punto di loop, +0x08 loop, +0x0C indirizzo (parole), +0x12/+0x13 campo di
    note (bit 7 di +0x13 = ultimo elemento), +0x14/+0x15 campo di velocity.
Per ogni forma d'onda il campione vrom e' quello indicato (a maggioranza) per le coppie kit/nota che la usano.

File prodotto (big-endian):
  "RS7KVROM", u32 numero di elementi, u32 parole di PCM
  elementi: u32 indirizzo ROM (25 bit), u32 parola d'inizio nel PCM, u32 campioni, u16 pitch SWP30 (0x3C00 = 1:1
            a 44,1 kHz), u16 0
  PCM: campioni s16, due per parola da 32 bit (prima la meta' bassa), ogni campione seguito da 64 campioni a zero.
"""
import collections, json, math, os, struct, sys

def wav_read(path):
    """-> (campioni mono float -1..1, frequenza). PCM 8/16/24/32 bit, float 32, anche WAVE_FORMAT_EXTENSIBLE."""
    b = open(path, 'rb').read()
    if b[:4] != b'RIFF' or b[8:12] != b'WAVE':
        raise ValueError('non WAV')
    p, fmt, data = 12, None, None
    while p + 8 <= len(b):
        cid, n = b[p:p+4], struct.unpack('<I', b[p+4:p+8])[0]
        if cid == b'fmt ': fmt = b[p+8:p+8+n]
        elif cid == b'data': data = b[p+8:p+8+n]
        p += 8 + n + (n & 1)
    tag, ch, rate, _, align, bits = struct.unpack('<HHIIHH', fmt[:16])
    if tag == 0xfffe:
        tag = struct.unpack('<H', fmt[24:26])[0]
    w = bits // 8
    n = len(data) // (w * ch)
    out = []
    for i in range(n):
        s = 0.0
        for c in range(ch):
            o = (i * ch + c) * w
            if tag == 3 and w == 4: v = struct.unpack('<f', data[o:o+4])[0]
            elif w == 1: v = (data[o] - 128) / 128
            else: v = int.from_bytes(data[o:o+w], 'little', signed=True) / (1 << (bits - 1))
            s += v
        out.append(s / ch)
    return out, rate

def main():
    pgm = sys.argv[1]
    vj = sys.argv[2] if len(sys.argv) > 2 else 'vrom/vrom.json'
    out = sys.argv[3] if len(sys.argv) > 3 else 'MAME/roms/rs7000/vrom.bin'
    d = open(pgm, 'rb').read()
    F = lambda a: a - 0x80200000 + 0x1e0680
    H = lambda o: struct.unpack('>H', d[o:o+2])[0]
    L = lambda o: struct.unpack('>I', d[o:o+4])[0]

    def kit(i):
        o = F(0x80200088) + i * 0xd26 + 0x66
        r = {}
        for k in range(96):
            p = o + k * 0x22
            if d[p] & 0x80 and (d[p] & 0x60) == 0:
                r[k + 12] = H(p + 4)
        return r

    T = d[F(0x803882a6):F(0x803882a6) + 63]
    v = json.load(open(vj))
    sdir = os.path.join(os.path.dirname(vj), 'samples')
    votes = collections.defaultdict(collections.Counter)
    pairs = [('127:1', 0)] + [('126:%d' % p, T[p - 1]) for p in range(1, 64)]
    for vk, ki in pairs:
        if vk not in v['kits']:
            continue
        kk = kit(ki)
        for n, e in v['kits'][vk]['notes'].items():
            if int(n) in kk:
                votes[kk[int(n)]][e['file']] += 1

    entries, pcm = [], []
    cache = {}
    for wave in sorted(votes):
        f = votes[wave].most_common(1)[0][0]
        if f not in cache:
            try:
                s, rate = wav_read(os.path.join(sdir, f))
            except Exception as ex:
                print('salto', f, ex); cache[f] = None; continue
            peak = max(1e-9, max(abs(x) for x in s))
            g = min(1.0, 0.98 / peak)
            q = [max(-32768, min(32767, int(round(x * g * 32767)))) for x in s]
            if len(q) & 1: q.append(0)
            start = len(pcm) // 2
            pcm += q + [0] * 64
            pitch = 0x3c00 + int(round(1024 * math.log2(rate / 44100)))
            cache[f] = (start, len(q), pitch)
        if cache[f] is None:
            continue
        start, n, pitch = cache[f]
        if wave >= 0x3f0: continue
        idx = H(F(0x803272e0) + 2 * wave)
        if idx == 0: continue
        o = F(0x803156f4) + 0x24 * idx
        while True:
            if L(o + 0x04) & 0xffffff:   # elements of length 0 are silence (loop only): left as they are
                entries.append((L(o + 0x0c) & 0x1ffffff, start, n, pitch))
            if d[o + 0x13] & 0x80: break
            o += 0x24
    words = [ (pcm[i] & 0xffff) | ((pcm[i+1] & 0xffff) << 16) for i in range(0, len(pcm), 2)]
    with open(out, 'wb') as fo:
        fo.write(b'RS7KVROM' + struct.pack('>II', len(entries), len(words)))
        for a, s, n, p in entries:
            fo.write(struct.pack('>IIIHH', a, s, n, p, 0))
        fo.write(struct.pack('>%dI' % len(words), *words))
    print('%d forme d\'onda, %d elementi, %d campioni distinti, %.1f MB -> %s' % (
        len(votes), len(entries), sum(1 for x in cache.values() if x), len(words) * 4 / 1e6, out))

if __name__ == '__main__':
    main()
