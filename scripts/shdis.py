#!/usr/bin/env python3
"""Mini disassemblatore SuperH (SH-3, big-endian) per il firmware RS7000.

Uso: python3 shdis.py <firmware.PGM> <indirizzo_inizio> <indirizzo_fine>
Copre le istruzioni intere comuni; le altre escono come '.word'.
Per i load PC-relativi mostra il valore letto dal literal pool.
"""
import sys

BASE1 = 0x8C00F980

def off(a):
    if 0x8C000000 <= a < 0x8D000000:
        return a - BASE1
    if 0x80200000 <= a < 0x80600000:
        return 0x1E0680 + (a - 0x80200000)
    raise ValueError(hex(a))

def s8(x): return x - 256 if x & 0x80 else x
def s12(x): return x - 4096 if x & 0x800 else x

def dis(fw, pc):
    o = off(pc)
    w = int.from_bytes(fw[o:o + 2], 'big')
    n = (w >> 8) & 15; m = (w >> 4) & 15; d4 = w & 15; i8 = w & 255
    t = w >> 12
    rn, rm = f"r{n}", f"r{m}"
    def lit(size):
        if size == 2:
            a = pc + 4 + i8 * 2
            v = int.from_bytes(fw[off(a):off(a) + 2], 'big')
            return f"@(0x{a:08x}) ; =0x{v:04x} ({v - 65536 if v & 0x8000 else v})"
        a = ((pc + 4) & ~3) + i8 * 4
        v = int.from_bytes(fw[off(a):off(a) + 4], 'big')
        return f"@(0x{a:08x}) ; =0x{v:08x}"
    fixed = {0x0009: "nop", 0x000B: "rts", 0x0008: "clrt", 0x0018: "sett", 0x0028: "clrmac", 0x0019: "div0u"}
    if w in fixed: return fixed[w]
    if t == 0:
        lo = w & 15
        if lo in (4, 5, 6): return f"mov.{'bwl'[lo-4]} {rm},@(r0,{rn})"
        if lo in (0xC, 0xD, 0xE): return f"mov.{'bwl'[lo-0xC]} @(r0,{rm}),{rn}"
        if lo == 7: return f"mul.l {rm},{rn}"
        sub = w & 0xFF
        if sub == 0x29: return f"movt {rn}"
        if sub == 0x1A: return f"sts macl,{rn}"
        if sub == 0x0A: return f"sts mach,{rn}"
        if sub == 0x2A: return f"sts pr,{rn}"
        if sub == 0x23: return f"braf {rn}"
        if sub == 0x03: return f"bsrf {rn}"
        if sub == 0x02: return f"stc sr,{rn}"
    if t == 1: return f"mov.l {rm},@({d4*4},{rn})"
    if t == 2:
        ops = {0: "mov.b {m},@{n}", 1: "mov.w {m},@{n}", 2: "mov.l {m},@{n}", 4: "mov.b {m},@-{n}",
               5: "mov.w {m},@-{n}", 6: "mov.l {m},@-{n}", 7: "div0s {m},{n}", 8: "tst {m},{n}",
               9: "and {m},{n}", 10: "xor {m},{n}", 11: "or {m},{n}", 13: "xtrct {m},{n}",
               14: "mulu.w {m},{n}", 15: "muls.w {m},{n}"}
        if d4 in ops: return ops[d4].format(m=rm, n=rn)
    if t == 3:
        ops = {0: "cmp/eq", 2: "cmp/hs", 3: "cmp/ge", 4: "div1", 5: "dmulu.l", 6: "cmp/hi", 7: "cmp/gt",
               8: "sub", 10: "subc", 11: "subv", 12: "add", 13: "dmuls.l", 14: "addc", 15: "addv"}
        if d4 in ops: return f"{ops[d4]} {rm},{rn}"
    if t == 4:
        sub = w & 0xFF
        ops = {0x00: "shll", 0x01: "shlr", 0x20: "shal", 0x21: "shar", 0x08: "shll2", 0x09: "shlr2",
               0x18: "shll8", 0x19: "shlr8", 0x28: "shll16", 0x29: "shlr16", 0x10: "dt", 0x11: "cmp/pz",
               0x15: "cmp/pl", 0x04: "rotl", 0x05: "rotr", 0x24: "rotcl", 0x25: "rotcr"}
        if sub in ops: return f"{ops[sub]} {rn}"
        if sub == 0x0B: return f"jsr @{rn}"
        if sub == 0x2B: return f"jmp @{rn}"
        if sub == 0x22: return f"sts.l pr,@-{rn}"
        if sub == 0x12: return f"sts.l macl,@-{rn}"
        if sub == 0x02: return f"sts.l mach,@-{rn}"
        if sub == 0x16: return f"lds.l @{rn}+,macl"
        if sub == 0x06: return f"lds.l @{rn}+,mach"
        if sub == 0x26: return f"lds.l @{rn}+,pr"
        if sub == 0x2A: return f"lds {rn},pr"
        if sub == 0x1B: return f"tas.b @{rn}"
        if d4 == 0xC: return f"shad {rm},{rn}"
        if d4 == 0xD: return f"shld {rm},{rn}"
        if d4 == 0xF: return f"mac.w @{rm}+,@{rn}+"
    if t == 5: return f"mov.l @({d4*4},{rm}),{rn}"
    if t == 6:
        ops = {0: "mov.b @{m},{n}", 1: "mov.w @{m},{n}", 2: "mov.l @{m},{n}", 3: "mov {m},{n}",
               4: "mov.b @{m}+,{n}", 5: "mov.w @{m}+,{n}", 6: "mov.l @{m}+,{n}", 7: "not {m},{n}",
               8: "swap.b {m},{n}", 9: "swap.w {m},{n}", 10: "negc {m},{n}", 11: "neg {m},{n}",
               12: "extu.b {m},{n}", 13: "extu.w {m},{n}", 14: "exts.b {m},{n}", 15: "exts.w {m},{n}"}
        return ops[d4].format(m=rm, n=rn)
    if t == 7: return f"add #{s8(i8)},{rn}"
    if t == 8:
        k = (w >> 8) & 15
        if k == 0: return f"mov.b r0,@({d4},{rm})"
        if k == 1: return f"mov.w r0,@({d4*2},{rm})"
        if k == 4: return f"mov.b @({d4},{rm}),r0"
        if k == 5: return f"mov.w @({d4*2},{rm}),r0"
        if k == 8: return f"cmp/eq #{s8(i8)},r0"
        br = {9: "bt", 11: "bf", 13: "bt/s", 15: "bf/s"}
        if k in br: return f"{br[k]} 0x{pc + 4 + s8(i8) * 2:08x}"
    if t == 9: return f"mov.w {lit(2)},{rn}"
    if t == 0xA: return f"bra 0x{pc + 4 + s12(w & 0xFFF) * 2:08x}"
    if t == 0xB: return f"bsr 0x{pc + 4 + s12(w & 0xFFF) * 2:08x}"
    if t == 0xC:
        k = (w >> 8) & 15
        ops = {8: "tst", 9: "and", 10: "xor", 11: "or"}
        if k in ops: return f"{ops[k]} #0x{i8:02x},r0"
        if k == 7: return f"mova @(0x{((pc + 4) & ~3) + i8 * 4:08x}),r0"
        if k == 3: return f"trapa #{i8}"
        if k == 4: return f"mov.b @({i8},gbr),r0"
    if t == 0xD: return f"mov.l {lit(4)},{rn}"
    if t == 0xE: return f"mov #{s8(i8)},{rn}"
    return f".word 0x{w:04x}"

if __name__ == "__main__":
    fw = open(sys.argv[1], 'rb').read()
    a, b = int(sys.argv[2], 16), int(sys.argv[3], 16)
    for pc in range(a, b, 2):
        print(f"{pc:08x}  {dis(fw, pc)}")
