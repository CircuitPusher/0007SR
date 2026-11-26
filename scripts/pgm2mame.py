#!/usr/bin/env python3
"""Ricostruisce le due flash di programma della RS7000 da un file OS .PGM, per il driver MAME (solo uso locale).

Il .PGM contiene due blocchi, ciascuno con destinazione nella flash (intestazione, voci a 0x80 e 0x90:
6 byte 00 ff.., checksum 16 bit = somma dei byte, indirizzo, lunghezza):
  blocco A: file 0x680,    0x1E0000 byte -> flash 0x020000 (il kernel lo copia in RAM a 0x8C010000)
  blocco B: file 0x1E0680, 0x1946C6 byte -> flash 0x200000 (eseguito sul posto a 0x80200000)
La flash e' fatta da due MBM29F160 da 2 MB (16 bit): IC037 "PROGRAM 1" = 0x000000-0x1FFFFF, IC079 "PROGRAM 2" =
0x200000-0x3FFFFF. Il kernel (0x000000-0x01FFFF) non e' in nessun .PGM: quell'area resta cancellata (0xFF).
Le parti non scritte restano a 0xFF come in una flash cancellata.

I file sono scritti come li leggerebbe un programmatore (parole a 16 bit little-endian), cosi' un dump vero dei chip
li puo' sostituire; il driver li carica con ROM_LOAD16_WORD_SWAP. Con --be si scrivono nell'ordine della CPU.

Uso: python3 -I scripts/pgm2mame.py Firmware/0532OS_.PGM MAME/roms/rs7000 [--be]
"""
import hashlib
import os
import struct
import sys
import zlib

CHIP = 0x200000                      # 2 MB per flash
CHIPS = [('ic037', 0x000000), ('ic079', 0x200000)]


def blocks(d):
    if d[:12] != b'RMSx OS File':
        sys.exit("non e' un file PGM RS7000")
    total = struct.unpack('>I', d[0x7C:0x80])[0]
    if total != len(d):
        sys.exit('lunghezza nel header %d diversa da quella del file %d' % (total, len(d)))
    off = 0x680
    out = []
    for e in (0x80, 0x90):
        ck, dst, ln = struct.unpack('>HII', d[e + 6:e + 16])
        blk = d[off:off + ln]
        if len(blk) != ln:
            sys.exit('blocco a 0x%x troncato' % off)
        if sum(blk) & 0xFFFF != ck:
            sys.exit('checksum del blocco a 0x%x errato' % off)
        out.append((dst, blk))
        off += ln
    if off != len(d):
        sys.exit('%d byte in piu\' dopo i blocchi' % (len(d) - off))
    return out


def main(argv):
    be = '--be' in argv
    argv = [a for a in argv if a != '--be']
    if len(argv) != 2:
        sys.exit(__doc__)
    src, outdir = argv
    flash = bytearray(b'\xFF' * (CHIP * len(CHIPS)))
    for dst, blk in blocks(open(src, 'rb').read()):
        flash[dst:dst + len(blk)] = blk
    os.makedirs(outdir, exist_ok=True)
    for name, base in CHIPS:
        img = bytes(flash[base:base + CHIP])
        if not be:
            img = b''.join(img[i + 1:i + 2] + img[i:i + 1] for i in range(0, len(img), 2))
        fn = 'rs7000_os122_%s.bin' % name
        open(os.path.join(outdir, fn), 'wb').write(img)
        print('%s  %d byte  CRC(%08x) SHA1(%s)' % (fn, len(img), zlib.crc32(img), hashlib.sha1(img).hexdigest()))


if __name__ == '__main__':
    main(sys.argv[1:])
