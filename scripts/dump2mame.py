#!/usr/bin/env python3
"""Converte i dump fatti su una RS7000 vera col dumper della console seriale
(github.com/sneak-thief/Motif-RS7000_ROM_dumper, licenza MIT) nei file che vuole il driver MAME.

I dump sono di Yamaha: restano in MAME/roms/rs7000 (ignorato da git), mai nel repository.

File d'ingresso (quelli del dumper, ne bastano alcuni):
  cs0_flash_00000000.bin   comando `mem`: /CS0 dall'indirizzo 0, byte nell'ordine della CPU (big-endian),
                           6 MB = IC037 + IC079 + IC093
  ic93_style.bin           da `carve`: solo la ROM stili (2 MB, ordine della CPU)
  wave_words_lo_hi.bin     comando `wave`: parole SWP30 da 32 bit big-endian, 0x400000 parole (16 MB)

File scritti in OUTDIR:
  rs7000_ic093.bin         ROM stili, parole 16 bit little-endian (come rs7000_os122_ic0xx.bin di pgm2mame.py)
  rs7000_ic065.bin         ROM d'onda, bit 15-0 di ogni parola SWP30, 16 bit little-endian (8 MB)
  rs7000_ic068.bin         ROM d'onda, bit 31-16 (8 MB)
  rs7000_kernel.bin        kernel (flash 0x000000-0x01FFFF, ordine della CPU), solo per studio: il driver usa il
                           proprio kernel e continua a caricare rs7000_os122_ic037.bin

Controlli: il resto della flash deve coincidere con l'OS dal .PGM (se dato con --pgm); la ROM stili non deve essere
cancellata. Il dumper stesso dice che l'ordine delle meta' della parola d'onda e' un'ipotesi: --swap-halves le scambia.

Uso: python3 -I scripts/dump2mame.py DUMPDIR [OUTDIR] [--pgm Firmware/0532OS_.PGM] [--swap-halves]
     (OUTDIR predefinita: MAME/roms/rs7000)
"""
import os
import sys
import zlib

CHIP = 0x200000
WAVE_WORDS = 0x400000


def swap16(b):
    out = bytearray(len(b))
    out[0::2] = b[1::2]
    out[1::2] = b[0::2]
    return bytes(out)


def write(outdir, name, data):
    path = os.path.join(outdir, name)
    with open(path, 'wb') as f:
        f.write(data)
    print('  %-20s %8d byte  CRC %08x' % (name, len(data), zlib.crc32(data)))


def pgm_flash(path):
    """Flash 0x000000-0x3FFFFF ricostruita dal .PGM (come pgm2mame.py); None dove il .PGM non scrive."""
    d = open(path, 'rb').read()
    if d[:12] != b'RMSx OS File':
        sys.exit("%s non e' un file PGM RS7000" % path)
    segs, off = [], 0x680
    for e in (0x80, 0x90):
        dst = int.from_bytes(d[e + 8:e + 12], 'big')
        ln = int.from_bytes(d[e + 12:e + 16], 'big')
        segs.append((dst, d[off:off + ln]))
        off += ln
    return segs


def main(argv):
    swap = '--swap-halves' in argv
    argv = [a for a in argv if a != '--swap-halves']
    pgm = None
    if '--pgm' in argv:
        i = argv.index('--pgm')
        pgm = argv[i + 1]
        del argv[i:i + 2]
    if len(argv) not in (1, 2):
        sys.exit(__doc__)
    src = argv[0]
    outdir = argv[1] if len(argv) == 2 else os.path.join(os.path.dirname(__file__), '..', 'MAME', 'roms', 'rs7000')
    os.makedirs(outdir, exist_ok=True)
    have = lambda n: os.path.isfile(os.path.join(src, n))
    read = lambda n: open(os.path.join(src, n), 'rb').read()
    done = False

    style = None
    if have('cs0_flash_00000000.bin'):
        cs0 = read('cs0_flash_00000000.bin')
        print('cs0_flash_00000000.bin: %d byte' % len(cs0))
        if len(cs0) >= 0x20000:
            k = cs0[:0x20000]
            if k == b'\xff' * len(k):
                print('  attenzione: area del kernel cancellata (0xFF)')
            write(outdir, 'rs7000_kernel.bin', k)
            done = True
        if pgm:
            for dst, blk in pgm_flash(pgm):
                part = cs0[dst:dst + len(blk)]
                if len(part) < len(blk):
                    print('  flash 0x%06x: non completa nel dump' % dst)
                    continue
                diff = sum(1 for i in range(0, len(blk), 0x1000) if part[i:i + 0x1000] != blk[i:i + 0x1000])
                print('  flash 0x%06x-0x%06x contro il .PGM: %s' % (dst, dst + len(blk) - 1,
                      'identica' if not diff else '%d blocchi da 4 KB diversi' % diff))
        if len(cs0) >= 0x400000 + CHIP:
            style = cs0[0x400000:0x400000 + CHIP]
    if style is None and have('ic93_style.bin'):
        style = read('ic93_style.bin')
    if style is not None:
        if len(style) != CHIP:
            sys.exit('ROM stili di %d byte invece di %d' % (len(style), CHIP))
        if style == b'\xff' * CHIP or style == bytes(CHIP):
            sys.exit('ROM stili vuota: dump non valido')
        print('ROM stili IC093:')
        write(outdir, 'rs7000_ic093.bin', swap16(style))
        done = True

    if have('wave_words_lo_hi.bin'):
        w = read('wave_words_lo_hi.bin')
        if len(w) != WAVE_WORDS * 4:
            print('attenzione: ROM d\'onda di %d byte invece di %d (il resto resta a zero)' % (len(w), WAVE_WORDS * 4))
            w = w[:WAVE_WORDS * 4].ljust(WAVE_WORDS * 4, b'\0')
        hi, lo = bytearray(WAVE_WORDS * 2), bytearray(WAVE_WORDS * 2)
        # parola big-endian b0 b1 b2 b3: bit 31-16 = b0 b1, bit 15-0 = b2 b3; nei file little-endian
        hi[0::2], hi[1::2] = w[1::4], w[0::4]
        lo[0::2], lo[1::2] = w[3::4], w[2::4]
        if swap:
            hi, lo = lo, hi
        if not any(w[i] for i in range(0, len(w), 4097)):
            print('attenzione: la ROM d\'onda sembra vuota')
        print('ROM d\'onda IC065/IC068%s:' % (' (meta\' scambiate)' if swap else ''))
        write(outdir, 'rs7000_ic065.bin', bytes(lo))
        write(outdir, 'rs7000_ic068.bin', bytes(hi))
        done = True

    if not done:
        sys.exit('nessun file del dumper in %s (cs0_flash_00000000.bin, ic93_style.bin, wave_words_lo_hi.bin)' % src)


if __name__ == '__main__':
    main(sys.argv[1:])
