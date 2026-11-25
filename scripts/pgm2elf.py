#!/usr/bin/env python3
"""Incapsula i due blocchi di 0532OS_.PGM in un ELF SuperH big-endian (solo uso locale, non redistribuire).

Serve a strumenti che accettano solo ELF/PE/Mach-O (es. REA con Ghidra): Ghidra lo importa come SuperH4:BE:32.
  blocco A: file 0x680,    0x1E0000 byte -> 0x8C010000 (RWX, esteso a 0x8C800000 per la RAM/BSS)
  blocco B: file 0x1E0680, 0x1946C6 byte -> 0x80200000 (RX, flash letta sul posto)

Uso: python3 -I scripts/pgm2elf.py Firmware/0532OS_.PGM Firmware/rs7000_os122.elf
"""
import struct
import sys


def main(src, dst):
    d = open(src, 'rb').read()
    if d[:12] != b'RMSx OS File':
        sys.exit('non e\' un file PGM RS7000')
    a = d[0x680:0x680 + 0x1E0000]
    b = d[0x1E0680:0x1E0680 + 0x1946C6]
    if len(a) != 0x1E0000 or len(b) != 0x1946C6:
        sys.exit('dimensioni dei blocchi inattese')
    segs = [(0x8C010000, a, 0x8C800000 - 0x8C010000, 7),
            (0x80200000, b, len(b), 5)]
    ehsz, phsz = 52, 32
    off = (ehsz + phsz * len(segs) + 0xfff) & ~0xfff
    ph, data, cur = b'', b'', off
    for va, buf, memsz, flags in segs:
        ph += struct.pack('>IIIIIIII', 1, cur, va, va, len(buf), memsz, flags, 0x1000)
        pad = (-len(buf)) % 0x1000
        data += buf + b'\0' * pad
        cur += len(buf) + pad
    # ELF32, big-endian, ET_EXEC, EM_SH (42), entry = inizio del blocco A
    eh = b'\x7fELF' + bytes([1, 2, 1, 0]) + b'\0' * 8 + struct.pack(
        '>HHIIIIIHHHHHH', 2, 42, 1, 0x8C010000, ehsz, 0, 0, ehsz, phsz, len(segs), 40, 0, 0)
    out = eh + ph
    out += b'\0' * (off - len(out)) + data
    open(dst, 'wb').write(out)
    print('%s: %d byte' % (dst, len(out)))


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
