#!/usr/bin/env python3
"""Immagini della scheda SmartMedia da 32 MB dell'emulatore RS7000 (MAME, driver rs7000).

Il driver tiene la scheda come NVRAM: MAME/nvram/rs7000/smartmedia = pagine grezze, 512 byte di dati + 16 di area
spare, 65536 pagine (2048 blocchi da 32 pagine), ID EC 75. Formato fisico e logico secondo SSFDC (SmartMedia):

- blocco fisico 0: CIS (firma di 10 byte a 0 e a 256 della pagina 0, la stessa che il firmware confronta a
  0x803942dc), indirizzo di blocco 0;
- due zone da 1024 blocchi fisici, 1000 blocchi logici ciascuna; il numero logico (nella zona) sta nei byte 6-7 e
  11-12 dello spare come 0x1000 | n << 1 | parita' pari;
- ECC Toshiba per ogni meta' di pagina (tabella del firmware 0x803941dc, routine 8c12f954/8c12fb5e): prima meta' nei
  byte 14, 13, 15 dello spare, seconda nei byte 9, 8, 10;
- spazio logico 64000 settori (CHS 500/8/16, come 8c123060 per la scheda da 32 MB): MBR al settore 0, partizione
  FAT12 dal settore 35, 32 settori per cluster, FAT di 6 settori, 256 voci di root, dati dal settore 64 (allineati
  ai blocchi).

Uso:
  smartmedia.py crea SCHEDA [FILE...]        scheda formattata con i file nella root (nomi 8.3)
  smartmedia.py ls SCHEDA                    elenco dei file nella root
  smartmedia.py estrai SCHEDA DIR            copia i file della root in DIR
  smartmedia.py controlla SCHEDA             verifica ECC, indirizzi di blocco, mappa logica

SCHEDA di solito e' MAME/nvram/rs7000/smartmedia (MAME va chiuso: la riscrive all'uscita).
"""
import os
import struct
import sys

PAGE, SPARE = 512, 16
PPB = 32                       # pagine per blocco
BLOCKS = 2048
ZONE_PHYS, ZONE_LOG = 1024, 1000
ZONES = BLOCKS // ZONE_PHYS
LOG_BLOCKS = ZONES * ZONE_LOG  # 2000
SECTORS = LOG_BLOCKS * PPB     # 64000
CYL, HEADS, SPT = 500, 8, 16
HIDDEN = 35
SPC = 32                       # settori per cluster
FAT_SECTORS = 6
ROOT_ENTRIES = 256
CIS = bytes([0x01, 0x03, 0xD9, 0x01, 0xFF, 0x18, 0x02, 0xDF, 0x01, 0x20])
SIZE = BLOCKS * PPB * (PAGE + SPARE)


def _par(x):
    return bin(x).count('1') & 1


ECCTAB = bytes(_par(x & 0x55) | _par(x & 0xaa) << 1 | _par(x & 0x33) << 2 | _par(x & 0xcc) << 3 |
               _par(x & 0x0f) << 4 | _par(x & 0xf0) << 5 | _par(x) << 6 for x in range(256))


def ecc256(data):
    """ECC Toshiba di 256 byte: (ecc1, ecc2, ecc3) come 8c12f954."""
    reg1 = reg2 = reg3 = 0
    for i, b in enumerate(data):
        a = ECCTAB[b]
        reg1 ^= a & 0x3f
        if a & 0x40:
            reg3 ^= i
            reg2 ^= ~i & 0xff
    e1 = e2 = 0
    a = b = 0x80
    for _ in range(4):
        if reg3 & a: e1 |= b
        b >>= 1
        if reg2 & a: e1 |= b
        b >>= 1
        a >>= 1
    b = 0x80
    for _ in range(4):
        if reg3 & a: e2 |= b
        b >>= 1
        if reg2 & a: e2 |= b
        b >>= 1
        a >>= 1
    return (~e1 & 0xff, ~e2 & 0xff, ((~reg1 & 0x3f) << 2) | 3)


def block_addr(n):
    v = 0x1000 | (n << 1)
    return v | _par(v)


def spare(data, addr):
    s = bytearray(b'\xff' * SPARE)
    e1, e2, e3 = ecc256(data[:256])
    s[14], s[13], s[15] = e1, e2, e3
    e1, e2, e3 = ecc256(data[256:])
    s[9], s[8], s[10] = e1, e2, e3
    s[6:8] = s[11:13] = struct.pack('>H', addr)
    return bytes(s)


def phys_of_log(lb):
    """Blocco fisico usato da crea per il blocco logico lb (il blocco 0 della zona 0 e' il CIS)."""
    z, n = divmod(lb, ZONE_LOG)
    return z * ZONE_PHYS + n + (1 if z == 0 else 0)


def chs(lba):
    c, r = divmod(lba, HEADS * SPT)
    h, s = divmod(r, SPT)
    return bytes([h, (s + 1) | ((c >> 2) & 0xc0), c & 0xff])


def dos_name(path):
    base = os.path.basename(path).upper()
    name, _, ext = base.rpartition('.') if '.' in base else (base, '', '')
    if not name or len(name) > 8 or len(ext) > 3:
        sys.exit(f'nome non 8.3: {base}')
    return name.ljust(8).encode('ascii') + ext.ljust(3).encode('ascii')


def logical_image(files):
    img = bytearray(SECTORS * PAGE)
    part = SECTORS - HIDDEN
    # MBR
    mbr = bytearray(PAGE)
    mbr[0x1be:0x1ce] = (bytes([0x80]) + chs(HIDDEN) + bytes([0x01]) + chs(SECTORS - 1) +
                        struct.pack('<II', HIDDEN, part))
    mbr[0x1fe:] = b'\x55\xaa'
    img[0:PAGE] = mbr
    # settore di avvio della partizione
    pbr = bytearray(PAGE)
    pbr[0:3] = b'\xeb\x3c\x90'
    pbr[3:11] = b'RS7000EM'
    struct.pack_into('<HBHBHHBHHHII', pbr, 11, PAGE, SPC, 1, 2, ROOT_ENTRIES, part, 0xf8, FAT_SECTORS,
                     SPT, HEADS, HIDDEN, 0)
    pbr[36:62] = bytes([0x00, 0x00, 0x29]) + b'\x07\x70\x00\x00' + b'NO NAME    ' + b'FAT12   '
    pbr[0x1fe:] = b'\x55\xaa'
    p0 = HIDDEN * PAGE
    img[p0:p0 + PAGE] = pbr
    fat_start = HIDDEN + 1
    root_start = fat_start + 2 * FAT_SECTORS
    data_start = root_start + ROOT_ENTRIES * 32 // PAGE
    assert data_start % PPB == 0, data_start
    nclus = (part - (data_start - HIDDEN)) // SPC
    fat = [0] * (nclus + 2)
    fat[0], fat[1] = 0xff8, 0xfff
    root = bytearray(ROOT_ENTRIES * 32)
    clus = 2
    for i, f in enumerate(files):
        data = open(f, 'rb').read()
        n = max(1, -(-len(data) // (SPC * PAGE))) if data else 0
        if clus + n > nclus + 2:
            sys.exit('scheda piena')
        first = clus if n else 0
        for k in range(n):
            fat[clus + k] = clus + k + 1 if k < n - 1 else 0xfff
        off = (data_start + (clus - 2) * SPC) * PAGE
        img[off:off + len(data)] = data
        clus += n
        e = dos_name(f) + bytes([0x20]) + bytes(10) + struct.pack('<HHHI', 0x6000, 0x5b7a, first, len(data))
        root[i * 32:(i + 1) * 32] = e
    fb = bytearray(FAT_SECTORS * PAGE)
    for c in range(0, len(fat), 2):
        a = fat[c]
        b = fat[c + 1] if c + 1 < len(fat) else 0
        fb[c * 3 // 2:c * 3 // 2 + 3] = bytes([a & 0xff, (a >> 8) | ((b & 0xf) << 4), b >> 4])
    for k in range(2):
        o = (fat_start + k * FAT_SECTORS) * PAGE
        img[o:o + len(fb)] = fb
    img[root_start * PAGE:root_start * PAGE + len(root)] = root
    return img


def crea(out, files):
    log = logical_image(files)
    card = bytearray(b'\xff' * SIZE)
    pt = PAGE + SPARE
    # CIS
    page = bytearray(b'\x00' * PAGE)
    page[0:10] = CIS
    page[256:266] = CIS
    card[0:pt] = page + spare(page, 0)
    for lb in range(LOG_BLOCKS):
        pb = phys_of_log(lb)
        addr = block_addr(lb % ZONE_LOG)
        for p in range(PPB):
            d = log[(lb * PPB + p) * PAGE:(lb * PPB + p + 1) * PAGE]
            o = (pb * PPB + p) * pt
            card[o:o + pt] = d + spare(d, addr)
    with open(out, 'wb') as fh:
        fh.write(card)
    print(f'{out}: scheda 32 MB, {len(files)} file')


def read_logical(path, check=False):
    card = open(path, 'rb').read()
    if len(card) != SIZE:
        sys.exit(f'dimensione {len(card)}, attesa {SIZE}')
    pt = PAGE + SPARE
    lmap = {}
    errors = 0
    for pb in range(BLOCKS):
        s = card[pb * PPB * pt + PAGE:pb * PPB * pt + pt]
        if s[5] != 0xff:
            continue                                   # blocco difettoso
        a = struct.unpack('>H', s[6:8])[0]
        if a == 0xffff or a == 0:
            continue                                   # libero o CIS
        if (a & 0xf800) != 0x1000 or _par(a):
            if check:
                print(f'blocco {pb}: indirizzo {a:04x} non valido')
            errors += 1
            continue
        lb = (pb // ZONE_PHYS) * ZONE_LOG + ((a >> 1) & 0x3ff)
        if lb in lmap and check:
            print(f'blocco logico {lb} in due blocchi fisici: {lmap[lb]} e {pb}')
        lmap[lb] = pb
    log = bytearray(b'\xff' * SECTORS * PAGE)
    for lb, pb in lmap.items():
        for p in range(PPB):
            o = (pb * PPB + p) * pt
            d, s = card[o:o + PAGE], card[o + PAGE:o + pt]
            if check and s[13:16] != b'\xff\xff\xff' and spare(d, 0)[8:11] + spare(d, 0)[13:16] != s[8:11] + s[13:16]:
                print(f'ECC diverso: blocco fisico {pb} pagina {p}')
                errors += 1
            log[(lb * PPB + p) * PAGE:(lb * PPB + p + 1) * PAGE] = d
    if check:
        print(f'{len(lmap)} blocchi logici assegnati, {errors} errori')
    return log


def fat_dir(log):
    mbr = log[:PAGE]
    if mbr[0x1fe:] != b'\x55\xaa':
        sys.exit('MBR assente')
    start = struct.unpack_from('<I', mbr, 0x1c6)[0]
    pbr = log[start * PAGE:(start + 1) * PAGE]
    bps, spc, rsv, nfat, nroot, tot16, media, spf = struct.unpack_from('<HBHBHHBH', pbr, 11)
    fat0 = start + rsv
    root0 = fat0 + nfat * spf
    data0 = root0 + nroot * 32 // bps
    fat = log[fat0 * bps:(fat0 + spf) * bps]

    def nxt(c):
        v = struct.unpack_from('<H', fat, c * 3 // 2)[0]
        return v >> 4 if c & 1 else v & 0xfff

    out = []
    for i in range(nroot):
        e = log[root0 * bps + i * 32:root0 * bps + (i + 1) * 32]
        if e[0] == 0:
            break
        if e[0] == 0xe5 or e[11] & 0x08:
            continue
        name = e[0:8].decode('latin-1').rstrip() + ('.' + e[8:11].decode('latin-1').rstrip()
                                                    if e[8:11].strip() else '')
        first, size = struct.unpack_from('<HI', e, 26)
        data = bytearray()
        c = first
        while 2 <= c < 0xff8 and len(data) < size:
            o = (data0 + (c - 2) * spc) * bps
            data += log[o:o + spc * bps]
            c = nxt(c)
        out.append((name, e[11], size, bytes(data[:size])))
    return out


def main(argv):
    if len(argv) < 3:
        sys.exit(__doc__)
    cmd, card = argv[1], argv[2]
    if cmd == 'crea':
        crea(card, argv[3:])
    elif cmd == 'ls':
        for name, attr, size, _ in fat_dir(read_logical(card)):
            print(f'{name:12} {size:9d}' + ('  <DIR>' if attr & 0x10 else ''))
    elif cmd == 'estrai':
        os.makedirs(argv[3], exist_ok=True)
        for name, attr, size, data in fat_dir(read_logical(card)):
            if not attr & 0x10:
                open(os.path.join(argv[3], name), 'wb').write(data)
                print(name, size)
    elif cmd == 'controlla':
        read_logical(card, check=True)
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main(sys.argv)
