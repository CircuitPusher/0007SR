#!/usr/bin/env python3
"""Annota gli export Ghidra risolvendo PTR_DAT_/PTR_FUN_/DAT_ dal firmware.

Uso: python3 resolve_ptrs.py <firmware.PGM> <dir_export> <dir_output>
Ogni PTR_xxx_ADDR diventa PTR_xxx_ADDR/*=VAL32*/, ogni DAT_ADDR diventa DAT_ADDR/*=w:VAL16 l:VAL32*/.
"""
import re, sys, os, struct

BASE1 = 0x8C00F980          # RAM = BASE1 + offset file (blocco 1)
SEG2 = (0x80200000, 0x1E0680)  # flash seg2: offset = 0x1e0680 + (addr - 0x80200000)

def off(addr, size):
    if 0x8C000000 <= addr < 0x8D000000:
        o = addr - BASE1
    elif 0x80200000 <= addr < 0x80600000:
        o = SEG2[1] + (addr - SEG2[0])
    else:
        return None
    return o if 0 <= o and o + size <= len(FW) else None

def rd(addr, size):
    o = off(addr, size)
    if o is None:
        return None
    return int.from_bytes(FW[o:o + size], 'big')

def sub_ptr(m):
    a = int(m.group(2), 16)
    v = rd(a, 4)
    return m.group(0) if v is None else f"{m.group(0)}/*={v:08x}*/"

def sub_dat(m):
    a = int(m.group(1), 16)
    w = rd(a, 2); l = rd(a, 4) if a % 4 == 0 else None
    if w is None:
        return m.group(0)
    s = f"w:{w:04x}" + (f" l:{l:08x}" if l is not None else "")
    return f"{m.group(0)}/*={s}*/"

if __name__ == "__main__":
    fw, src, dst = sys.argv[1:4]
    FW = open(fw, 'rb').read()
    os.makedirs(dst, exist_ok=True)
    rp = re.compile(r"\bPTR_(DAT|FUN|LAB|PTR_DAT|s_\w*?)_([0-9a-f]{8})\b")
    rdat = re.compile(r"(?<![A-Z_])DAT_([0-9a-f]{8})\b")
    for fn in sorted(os.listdir(src)):
        t = open(os.path.join(src, fn), encoding='utf-8', errors='replace').read()
        t = rp.sub(sub_ptr, t)
        t = rdat.sub(sub_dat, t)
        open(os.path.join(dst, fn), 'w').write(t)
