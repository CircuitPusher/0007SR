"""Lettura e scrittura minima di Standard MIDI File (formato 0 e 1), senza dipendenze."""
import struct
from dataclasses import dataclass, field


@dataclass
class SmfEvent:
    tick: int
    data: bytes          # messaggio MIDI completo (con stato), oppure SysEx F0..F7
    meta: int = -1       # tipo meta (0x51 tempo, 0x58 tempo di misura, ...) o -1


@dataclass
class Smf:
    ppq: int = 480
    fmt: int = 1
    tracks: list = field(default_factory=list)    # liste di SmfEvent in tempo assoluto


def _read_vlq(buf, i):
    v = 0
    while True:
        b = buf[i]
        i += 1
        v = (v << 7) | (b & 0x7F)
        if b < 0x80:
            return v, i


def _vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


_DATA_BYTES = {0x80: 2, 0x90: 2, 0xA0: 2, 0xB0: 2, 0xC0: 1, 0xD0: 1, 0xE0: 2}


def read(path):
    with open(path, 'rb') as f:
        buf = f.read()
    if buf[:4] != b'MThd':
        raise ValueError("non e' un file SMF")
    hlen, fmt, ntrk, div = struct.unpack('>IHHH', buf[4:14])
    if div & 0x8000:
        raise ValueError("divisione SMPTE non supportata")
    smf = Smf(ppq=div, fmt=fmt)
    i = 8 + hlen
    for _ in range(ntrk):
        while buf[i:i + 4] != b'MTrk':          # salta chunk sconosciuti
            i += 8 + struct.unpack('>I', buf[i + 4:i + 8])[0]
        tlen = struct.unpack('>I', buf[i + 4:i + 8])[0]
        j, end = i + 8, i + 8 + tlen
        tick, running, evs = 0, 0, []
        while j < end:
            dt, j = _read_vlq(buf, j)
            tick += dt
            b = buf[j]
            if b == 0xFF:
                mtype = buf[j + 1]
                ln, j = _read_vlq(buf, j + 2)
                evs.append(SmfEvent(tick, bytes(buf[j:j + ln]), mtype))
                j += ln
            elif b in (0xF0, 0xF7):
                ln, j2 = _read_vlq(buf, j + 1)
                body = bytes(buf[j2:j2 + ln])
                evs.append(SmfEvent(tick, (bytes((0xF0,)) + body) if b == 0xF0 else body))
                j = j2 + ln
            else:
                if b & 0x80:
                    running = b
                    j += 1
                n = _DATA_BYTES[running & 0xF0]
                evs.append(SmfEvent(tick, bytes((running,)) + bytes(buf[j:j + n])))
                j += n
        smf.tracks.append(evs)
        i = end
    return smf


def write(smf, path):
    out = bytearray(b'MThd' + struct.pack('>IHHH', 6, smf.fmt, len(smf.tracks), smf.ppq))
    for evs in smf.tracks:
        body = bytearray()
        last = 0
        for ev in sorted(evs, key=lambda e: e.tick):      # ordinamento stabile
            body += _vlq(ev.tick - last)
            last = ev.tick
            if ev.meta >= 0:
                body += bytes((0xFF, ev.meta)) + _vlq(len(ev.data)) + ev.data
            elif ev.data[0] == 0xF0:
                body += b'\xF0' + _vlq(len(ev.data) - 1) + ev.data[1:]
            else:
                body += ev.data
        body += b'\x00\xFF\x2F\x00'
        out += b'MTrk' + struct.pack('>I', len(body)) + body
    with open(path, 'wb') as f:
        f.write(out)


def tempo_meta(tempo_x10):
    """Meta 0x51 da un tempo in 0,1 BPM."""
    usec = round(600_000_000 / tempo_x10)
    return usec.to_bytes(3, 'big')


def tempo_from_meta(data):
    usec = int.from_bytes(data[:3], 'big')
    return round(600_000_000 / usec)
