#!/usr/bin/env python3
"""Lettore dei file dati RS7000 (.R2A/.R2P/.R2S, contenitore YSFC) e RM1x (.R1S, "YQ5").

Uso:
  python3 -I scripts/r2a.py FILE                 # chunk, stili, section, frasi utente
  python3 -I scripts/r2a.py FILE --style 0 --events 3   # eventi della frase utente 3 dello stile 0
  python3 -I scripts/r2a.py FILE --chain          # catene (traccia pattern, ipotesi)

Solo libreria standard. Formati descritti in SPEC.md 5c.
"""
import argparse
import struct
import sys

BLK = 0x80
WORK_PATT = 0xcd0
SEC_SIZE = 0x42


def be16(d, o):
    return struct.unpack('>H', d[o:o + 2])[0]


def be32(d, o):
    return struct.unpack('>I', d[o:o + 4])[0]


# ---------------------------------------------------------------- eventi (SPEC 3)
FIXED = {0xf0: 1, 0xf4: 1, 0xf3: 5, 0xf5: 2, 0xf9: 4, 0xfa: 2, 0xfb: 2, 0xfc: 4,
         0xfd: 1, 0xfe: 2, 0xf8: 0}


def events(buf):
    """Genera (tick, tipo, dati). Si ferma su F2."""
    i, t = 0, 0
    while i < len(buf):
        b = buf[i]
        if b < 0x80:
            i += 1
            continue
        if b < 0xa0:
            t += b & 0x1f
            i += 1
        elif b < 0xc0:
            t += (b & 0x1f) * 128 + buf[i + 1]
            i += 2
        elif b < 0xd0:
            yield t, 'note', (buf[i + 1], buf[i + 2], b & 15)
            i += 3
        elif b < 0xe0:
            yield t, 'note', (buf[i + 2], buf[i + 3], (b & 15) * 128 + buf[i + 1])
            i += 4
        elif b < 0xf0:
            g = (b & 15) << 21 | buf[i + 1] << 14 | buf[i + 2] << 7 | buf[i + 3]
            yield t, 'note', (buf[i + 4], buf[i + 5], g)
            i += 6
        elif b == 0xf2:
            yield t, 'end', ()
            return
        elif b == 0xf6:
            j = i + 1
            while j < len(buf) and buf[j] < 0x80:
                j += 1
            yield t, 'sysex', tuple(buf[i + 1:j])
            i = j
        else:
            n = FIXED.get(b, 0)
            yield t, '%02X' % b, tuple(buf[i + 1:i + 1 + n])
            i += 1 + n


# ---------------------------------------------------------------- YSFC
def ysfc_chunks(d):
    if d[0x30:0x34] != b'YSFC':
        return None
    out, o = {}, 0x80
    while o < 0x200 and d[o:o + 4].strip(b'\0'):
        tag, off = d[o:o + 4].decode('latin1'), be32(d, o + 4)
        out[tag] = (off, be32(d, off + 4))
        o += 8
    return out


def phrase_id(hi, lo):
    """Numero di frase di una traccia di section. None = vuota."""
    if hi == 0xfe:
        return None
    if hi == 0xf8:
        return 'U%03d' % (lo + 1)
    return 'P%d-%03d' % (hi >> 3, ((hi & 7) << 8 | lo) + 1)


def parse_pattern(d, p):
    """Blocco 'RS7000  PATT  SQ' a offset p."""
    st = {'name': d[p + 0x20:p + 0x30].decode('latin1').rstrip(),
          'scene_sizes': [be16(d, p + 0x42 + 2 * k) for k in range(5)],
          'pieces': be16(d, p + 0x1e)}
    counts = [be16(d, p + 0x80 + 2 * k) for k in range(256)]
    off, phr = p + 0x280, {}
    for k, c in enumerate(counts):
        if c:
            phr[k] = d[off:off + c * BLK]
            off += c * BLK
    W = off
    if d[W:W + 5] != b'A0532':
        raise ValueError('blocco di lavoro non trovato a %x' % W)
    st['work_off'] = W
    st['tempo'] = be16(d, W + 0x30) / 10
    st['w32'] = be16(d, W + 0x32)
    st['handles'] = [be16(d, W + 0x34 + 2 * k) for k in range(256)]
    st['mutes'] = [be16(d, W + 0x234 + 2 * k) for k in range(5)]
    st['scenes'] = [be16(d, W + 0x23e + 2 * k) for k in range(5)]
    secs = []
    for s in range(16):
        S = W + 0x258 + s * SEC_SIZE
        secs.append({'ts': d[S], 'measures': d[S + 1] + 1,
                     'tracks': [phrase_id(d[S + 2 + t], d[S + 0x12 + t]) for t in range(16)],
                     'a22': d[S + 0x22:S + 0x32], 'a32': d[S + 0x32:S + 0x42]})
    st['sections'] = secs
    st['track_params'] = [d[W + 0x678 + t * 0x5c:W + 0x678 + (t + 1) * 0x5c] for t in range(16)]
    st['out'] = [tuple(d[W + 0xc38 + 3 * t:W + 0xc3b + 3 * t]) for t in range(16)]
    st['arp'] = d[W + 0xc68:W + 0xc70]
    phrases = {}
    for k, buf in phr.items():
        h = buf[:0x1a]
        phrases[k] = {'name': h[:12].decode('latin1').rstrip(), 'measures': h[0xc] + 1, 'ts': h[0xd],
                      'bank': (h[0xe], h[0xf]), 'pgm': h[0x10], 'tempo': be16(h, 0x18) / 10,
                      'hdr': h, 'data': buf[0x1a:]}
    st['phrases'] = phrases
    # blocco di lavoro e scene occupano pezzi interi da 128 byte (0xd00 e 0xa00)
    st['end'] = W + -(-WORK_PATT // BLK) * BLK + sum(-(-x // BLK) * BLK for x in st['scene_sizes'])
    return st


def find_all(d, tag):
    res, i = [], 0
    while True:
        i = d.find(tag, i)
        if i < 0:
            return res
        res.append(i)
        i += 1


def show_pattern(st, idx):
    print('== stile %d %r  tempo %.1f  pezzi %d  mute %s  scene %s' % (
        idx, st['name'], st['tempo'], st['pieces'], ['%04x' % m for m in st['mutes']],
        ['%04x' % s for s in st['scenes']]))
    for s, sec in enumerate(st['sections']):
        if any(sec['tracks']):
            print('  %s ts=%02x %2d mis  %s' % (chr(65 + s), sec['ts'], sec['measures'],
                                               ' '.join('%-8s' % (x or '--') for x in sec['tracks'])))
    for k, ph in st['phrases'].items():
        last = list(events(ph['data']))
        ticks = last[-1][0] if last else 0
        print('  U%03d %-12r %d mis ts=%02x bank=%02x/%02x pgm=%d tempo=%.1f  ticks=%d eventi=%d' % (
            k + 1, ph['name'], ph['measures'], ph['ts'], ph['bank'][0], ph['bank'][1], ph['pgm'],
            ph['tempo'], ticks, len(last)))


def show_chain(d, p):
    print('== catena %r' % d[p + 0x20:p + 0x30].decode('latin1').rstrip())
    i = p + 0x80
    toks = []
    while i < len(d) - 1:
        a, b = d[i], d[i + 1]
        toks.append('%02X %02X' % (a, b))
        i += 2
        if a == 0xf2:
            break
    print('  traccia pattern:', ' | '.join(toks))


# ---------------------------------------------------------------- RM1x
def show_rm1x(d):
    print('RM1x', d[:16])
    counts = [be16(d, 0x20 + 2 * k) for k in range(48)]
    off = 0x80
    for k, n in enumerate(counts):
        if not n:
            continue
        ev = list(events(d[off:off + n * BLK]))
        notes = sum(1 for e in ev if e[1] == 'note')
        print('  traccia %2d: %3d blocchi, %5d note, fine a %d tick' % (k, n, notes, ev[-1][0] if ev else 0))
        off += n * BLK


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('file')
    ap.add_argument('--style', type=int)
    ap.add_argument('--events', type=int, help='numero (0-based) della frase utente da elencare')
    ap.add_argument('--chain', action='store_true')
    a = ap.parse_args()
    d = open(a.file, 'rb').read()
    if d[:3] == b'YQ5':
        show_rm1x(d)
        return
    ch = ysfc_chunks(d)
    if ch is None:
        sys.exit('non e\' un file YSFC')
    print(d[:0x20].decode('latin1'))
    for t, (o, n) in ch.items():
        print('  %s @%06x  %06x' % (t, o, n))
    if a.chain:
        for p in find_all(d, b'RS7000  CHAIN SQ'):
            show_chain(d, p)
        return
    pats = [parse_pattern(d, p) for p in find_all(d, b'RS7000  PATT  SQ')]
    for i, st in enumerate(pats):
        if a.style is not None and i != a.style:
            continue
        show_pattern(st, i)
        if a.events is not None and a.events in st['phrases']:
            for e in events(st['phrases'][a.events]['data']):
                print('    %6d %s %s' % e)


if __name__ == '__main__':
    main()
