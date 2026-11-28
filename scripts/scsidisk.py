#!/usr/bin/env python3
"""Immagini del disco SCSI dell'emulatore RS7000 (MAME, driver rs7000: -hard IMMAGINE, disco sull'ID 5).

Immagine grezza (settori da 512 byte, nessuna intestazione), come la formatta la RS7000 stessa (FORMAT LOGICAL,
provato nell'emulatore su dischi da 30, 100 e 500 MB): MBR con una partizione FAT16 (tipo 06) dal settore 63,
512 voci di root, cluster da 32 settori (16 KB), da 64 settori oltre i 16384 cluster. Il firmware non monta una
FAT16 con cluster piccoli (provato: 4 settori, FAT di 200 settori, il disco resta "********"). Anche un disco
formattato dalla macchina si legge con `ls` ed `estrai`.

Uso:
  scsidisk.py crea IMMAGINE [-m MB] [-c SPC] [FILE...]   disco nuovo (default 100 MB, minimo 16) con i file nella
                                                         root (nomi 8.3); -c = settori per cluster (prove)
  scsidisk.py ls IMMAGINE                       elenco della root (e delle cartelle, un livello)
  scsidisk.py estrai IMMAGINE DIR               copia i file della root in DIR

A MAME chiuso: MAME scrive direttamente nell'immagine.
"""
import os
import struct
import sys

SEC = 512
HIDDEN = 63
ROOT_ENTRIES = 512


def dos_name(path):
    base = os.path.basename(path).upper()
    name, _, ext = base.rpartition('.') if '.' in base else (base, '', '')
    if not name or len(name) > 8 or len(ext) > 3:
        sys.exit(f'nome non 8.3: {base}')
    return name.ljust(8).encode('ascii') + ext.ljust(3).encode('ascii')


def chs(lba, heads=16, spt=63):
    c, r = divmod(lba, heads * spt)
    h, s = divmod(r, spt)
    c = min(c, 1023)
    return bytes([h, (s + 1) | ((c >> 2) & 0xc0), c & 0xff])


def crea(out, mb, files, spc=None):
    total = mb * 2048
    part = total - HIDDEN
    if mb < 16 or mb > 2047:
        sys.exit('dimensione fra 16 e 2047 MB')
    fat16 = True
    if spc is None:
        spc = 32 if part // 32 <= 16384 else 64   # come la formattazione della RS7000
    nclus = part // spc
    ent = 2 if fat16 else 1.5
    spf = -(-int((nclus + 2) * ent) // SEC)
    root_secs = ROOT_ENTRIES * 32 // SEC
    data0 = 1 + 2 * spf + root_secs
    nclus = (part - data0) // spc
    img = bytearray(total * SEC)

    mbr = bytearray(SEC)
    ptype = (0x06 if part >= 65536 else 0x04) if fat16 else 0x01
    mbr[0x1be:0x1ce] = (bytes([0x00]) + chs(HIDDEN) + bytes([ptype]) + chs(total - 1) +
                        struct.pack('<II', HIDDEN, part))
    mbr[0x1fe:] = b'\x55\xaa'
    img[0:SEC] = mbr

    pbr = bytearray(SEC)
    pbr[0:3] = b'\xeb\x3c\x90'
    pbr[3:11] = b'RS7000EM'
    struct.pack_into('<HBHBHHBHHHII', pbr, 11, SEC, spc, 1, 2, ROOT_ENTRIES, part if part < 65536 else 0, 0xf8,
                     spf, 63, 16, HIDDEN, part if part >= 65536 else 0)
    pbr[36:62] = (bytes([0x80, 0x00, 0x29]) + b'\x07\x70\x00\x00' + b'RS7000     ' +
                  (b'FAT16   ' if fat16 else b'FAT12   '))
    pbr[0x1fe:] = b'\x55\xaa'
    p0 = HIDDEN * SEC
    img[p0:p0 + SEC] = pbr

    fat = [0] * (nclus + 2)
    fat[0], fat[1] = (0xfff8, 0xffff) if fat16 else (0xff8, 0xfff)
    eoc = 0xffff if fat16 else 0xfff
    root = bytearray(ROOT_ENTRIES * 32)
    root[0:32] = b'RS7000     ' + bytes([0x08]) + bytes(20)   # etichetta di volume
    clus = 2
    abs_data = HIDDEN + data0
    for i, f in enumerate(files, 1):
        if i >= ROOT_ENTRIES:
            sys.exit('troppi file per la root')
        data = open(f, 'rb').read()
        n = -(-len(data) // (spc * SEC))
        if clus + n > nclus + 2:
            sys.exit('disco pieno')
        first = clus if n else 0
        for k in range(n):
            fat[clus + k] = clus + k + 1 if k < n - 1 else eoc
        off = (abs_data + (clus - 2) * spc) * SEC
        img[off:off + len(data)] = data
        clus += n
        root[i * 32:(i + 1) * 32] = (dos_name(f) + bytes([0x20]) + bytes(10) +
                                     struct.pack('<HHHI', 0x6000, 0x5b7a, first, len(data)))
    if fat16:
        fb = struct.pack(f'<{len(fat)}H', *fat)
    else:
        fb = bytearray()
        for c in range(0, len(fat), 2):
            a = fat[c]
            b = fat[c + 1] if c + 1 < len(fat) else 0
            fb += bytes([a & 0xff, (a >> 8) | ((b & 0xf) << 4), b >> 4])
    for k in range(2):
        o = (HIDDEN + 1 + k * spf) * SEC
        img[o:o + len(fb)] = fb
    r0 = (HIDDEN + 1 + 2 * spf) * SEC
    img[r0:r0 + len(root)] = root
    with open(out, 'wb') as fh:
        fh.write(img)
    print(f'{out}: {mb} MB, FAT{16 if fat16 else 12}, {spc * SEC} byte per cluster, {len(files)} file')


class Fat:
    def __init__(self, path):
        self.img = open(path, 'rb').read()
        mbr = self.img[:SEC]
        start = 0
        if mbr[0x1fe:] == b'\x55\xaa' and mbr[0x1c2] not in (0,) and mbr[0:3] not in (b'\xeb\x3c\x90',):
            start = struct.unpack_from('<I', mbr, 0x1c6)[0]
        pbr = self.img[start * SEC:(start + 1) * SEC]
        bps, spc, rsv, nfat, nroot, tot16, media, spf = struct.unpack_from('<HBHBHHBH', pbr, 11)
        tot = tot16 or struct.unpack_from('<I', pbr, 32)[0]
        if bps != SEC or not spc:
            sys.exit('partizione FAT non trovata')
        self.bps, self.spc, self.nroot = bps, spc, nroot
        self.fat0 = start + rsv
        self.root0 = self.fat0 + nfat * spf
        self.data0 = self.root0 + nroot * 32 // bps
        self.fat = self.img[self.fat0 * bps:(self.fat0 + spf) * bps]
        self.fat16 = (tot - (self.data0 - start)) // spc >= 4085

    def nxt(self, c):
        if self.fat16:
            return struct.unpack_from('<H', self.fat, c * 2)[0]
        v = struct.unpack_from('<H', self.fat, c * 3 // 2)[0]
        v = v >> 4 if c & 1 else v & 0xfff
        return v | 0xf000 if v >= 0xff7 else v

    def chain(self, first, size=None):
        data = bytearray()
        c = first
        while 2 <= c < 0xfff7 and (size is None or len(data) < size):
            o = (self.data0 + (c - 2) * self.spc) * self.bps
            data += self.img[o:o + self.spc * self.bps]
            c = self.nxt(c)
        return bytes(data if size is None else data[:size])

    def entries(self, raw):
        out = []
        for i in range(len(raw) // 32):
            e = raw[i * 32:(i + 1) * 32]
            if e[0] == 0:
                break
            if e[0] == 0xe5 or e[11] & 0x08 or e[11] == 0x0f or e[0:1] == b'.':
                continue
            name = e[0:8].decode('latin-1').rstrip()
            if e[8:11].strip():
                name += '.' + e[8:11].decode('latin-1').rstrip()
            first, size = struct.unpack_from('<HI', e, 26)
            out.append((name, e[11], first, size))
        return out

    def root(self):
        return self.entries(self.img[self.root0 * self.bps:self.root0 * self.bps + self.nroot * 32])


def main(argv):
    if len(argv) < 3:
        sys.exit(__doc__)
    cmd, path = argv[1], argv[2]
    if cmd == 'crea':
        args = argv[3:]
        mb, spc = 100, None
        while args[:1] in (['-m'], ['-c']):
            if args[0] == '-m':
                mb = int(args[1])
            else:
                spc = int(args[1])
            args = args[2:]
        crea(path, mb, args, spc)
    elif cmd == 'ls':
        f = Fat(path)
        for name, attr, first, size in f.root():
            if attr & 0x10:
                print(f'{name:12}     <DIR>')
                for n2, a2, f2, s2 in f.entries(f.chain(first)):
                    print(f'  {n2:12} ' + ('    <DIR>' if a2 & 0x10 else f'{s2:9d}'))
            else:
                print(f'{name:12} {size:9d}')
    elif cmd == 'estrai':
        f = Fat(path)
        os.makedirs(argv[3], exist_ok=True)
        for name, attr, first, size in f.root():
            if not attr & 0x10:
                open(os.path.join(argv[3], name), 'wb').write(f.chain(first, size))
                print(name, size)
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main(sys.argv)
