#!/usr/bin/env python3
"""Genera mame_driver/artwork/rs7000/default.lay: schermo, encoder, manopole, tasti principali e LED.

Encoder e manopole si girano puntandoli e usando la rotella (o due dita sul trackpad): lo script Lua del layout
riceve la rotella (patch locale di MAME, set_wheel_moved_callback) e scrive sulla porta di servizio del driver
(0x1C000010: (tipo << 24) | (indice << 16) | valore; tipo 1 = passi encoder, 3 = passi manopola).
I tasti si premono cliccandoli (inputtag/inputmask); i LED vengono dalle uscite led_XX del driver.
Uso: python3 scripts/make_layout.py
"""
import os

# manopole: (slot del multiplexer, etichetta) per gruppo, nell'ordine del pannello
KNOBS = [
    ('CONTROL', [(6, 'KNOB 1'), (14, 'KNOB 2'), (22, 'KNOB 3'), (7, 'KNOB 4')]),
    ('SEQUENCE PLAY FX', [(0, 'BEAT STR'), (8, 'CLK SHIFT'), (16, 'SWING')]),
    ('EFFECT SEND / VOLUME', [(1, 'DRY/VARI'), (9, 'DLY/CHO'), (17, 'REVERB'), (2, 'TR VOL')]),
    ('LFO', [(10, 'SPEED'), (18, 'DEPTH')]),
    ('EG', [(3, 'ATTACK'), (11, 'DECAY'), (19, 'SUSTAIN'), (4, 'RELEASE')]),
    ('PITCH', [(12, 'P.BEND'), (20, 'PORTA')]),
    ('FILTER', [(5, 'CUTOFF'), (13, 'RESO'), (21, 'ENV DEP')]),
]
# tasti: (codice, etichetta, led) ; codice = riga * 8 + colonna
KEYS_MODE = [(0x3c, 'PATTERN', 0x22), (0x3d, 'PATT CH', 0x23), (0x3e, 'SONG', 0x24), (0x3f, 'UTILITY', 0x25)]
KEYS_F = [(0x38, 'F1', 0x90), (0x39, 'F2', 0x91), (0x3a, 'F3', 0x92), (0x3b, 'F4', 0x93)]
KEYS_TR = [(0x41, 'REC', 0x94), (0x43, 'STOP', None), (0x44, 'PLAY', 0x95), (0x42, '|<', None), (0x45, '<<', None), (0x46, '>>', None)]
KEYS_MISC = [(0x23, 'EXIT', None), (0x40, 'SHIFT', None), (0x27, 'EDIT', None), (0x26, 'JOB', None), (0x28, 'STORE', None),
             (0x24, 'SAVE', None), (0x25, 'LOAD', None), (0x37, 'MIXER', None), (0x2c, 'VOICE E', None), (0x2d, 'EFFECT', None),
             (0x2e, 'SETUP', None), (0x2f, 'MASTER', None), (0x34, 'GROOVE', None), (0x35, 'PLAY FX', None), (0x36, 'MIDI DL', None),
             (0x03, 'MUTE', 0x80), (0x04, 'TR SEL', None), (0x00, 'KEY-BRD', 0x83), (0x01, 'ARPEGG', 0x84), (0x30, 'OCT -', None),
             (0x31, 'OCT +', None), (0x1f, 'TAP', None)]
PADS = [(0x08 + i, str(i + 1), (0x00 + i) if i < 8 else (0x10 + i - 8)) for i in range(16)]
SECTIONS = [(c, n, l) for (c, n), l in zip([(0x05, 'A'), (0x06, 'B'), (0x07, 'C'), (0x18, 'D'), (0x19, 'E'), (0x1a, 'F'),
                                            (0x1b, 'G'), (0x1c, 'H'), (0x1d, 'I'), (0x1e, 'J')],
                                           [0x70, 0x71, 0x72, 0x73, 0x74, 0x75, 0x76, 0x77, 0x20, 0x21])]

out = []
w = out.append
w('<?xml version="1.0"?>')
w('<!-- Generato da scripts/make_layout.py: non modificare a mano -->')
w('<mamelayout version="2">')
w('\t<element name="bg"><rect><color red="0.16" green="0.17" blue="0.19"/></rect></element>')
w('\t<element name="enc"><disk><color red="0.08" green="0.08" blue="0.09"/></disk>'
  '<disk><bounds x="0.42" y="0.06" width="0.16" height="0.16"/><color red="0.8" green="0.8" blue="0.8"/></disk></element>')
w('\t<element name="knob"><disk><color red="0.10" green="0.10" blue="0.11"/></disk>'
  '<disk><bounds x="0.15" y="0.15" width="0.7" height="0.7"/><color red="0.22" green="0.22" blue="0.24"/></disk></element>')
w('\t<element name="knobval"><simplecounter maxstate="255" digits="3"><color red="0.6" green="0.9" blue="0.6"/></simplecounter></element>')
w('\t<element name="key"><rect state="0"><color red="0.75" green="0.75" blue="0.72"/></rect>'
  '<rect state="1"><color red="0.45" green="0.45" blue="0.42"/></rect></element>')
w('\t<element name="led"><disk state="0"><color red="0.25" green="0.05" blue="0.05"/></disk>'
  '<disk state="1"><color red="1.0" green="0.15" blue="0.1"/></disk></element>')
w('\t<element name="dig"><led7seg><color red="1.0" green="0.15" blue="0.1"/></led7seg></element>')
labels = set()
def label(t, size='s'):
    name = 'lbl_' + ''.join(c if c.isalnum() else '_%02x' % ord(c) for c in t)
    if name not in labels:
        labels.add(name)
        w('\t<element name="%s"><text string="%s"><color red="0.85" green="0.85" blue="0.85"/></text></element>' % (name, t.replace('&', '&amp;').replace('<', '&lt;')))
    return name
items = []
def key(code, text, ledcode, x, y, kw=40, kh=18):
    lab = label(text)
    items.append('\t\t<element ref="key" inputtag="ROW%d" inputmask="0x%02x"><bounds x="%g" y="%g" width="%g" height="%g"/></element>' % (code >> 3, 1 << (code & 7), x, y, kw, kh))
    items.append('\t\t<element ref="%s"><bounds x="%g" y="%g" width="%g" height="%g"/></element>' % (lab, x, y + kh + 1, kw, 8))
    if ledcode is not None:
        items.append('\t\t<element name="led_%02x" ref="led"><bounds x="%g" y="%g" width="5" height="5"/></element>' % (ledcode, x + kw / 2 - 2.5, y - 7))
for t in ['RS7000 (emulator)', 'mouse wheel / two fingers on a knob or encoder to turn it; click the keys']:
    label(t)
# sfondo e schermo
items.append('\t\t<element ref="bg"><bounds x="0" y="0" width="1000" height="560"/></element>')
items.append('\t\t<screen index="0"><bounds x="20" y="40" width="480" height="128"/></screen>')
items.append('\t\t<element ref="%s"><bounds x="20" y="8" width="300" height="14"/></element>' % label('RS7000 (emulator)'))
items.append('\t\t<element ref="%s"><bounds x="20" y="540" width="600" height="10"/></element>' % label('mouse wheel / two fingers on a knob or encoder to turn it; click the keys'))
# 7 segmenti
for d in range(4):
    items.append('\t\t<element name="digit%d" ref="dig"><bounds x="%g" y="8" width="18" height="26"/></element>' % (d, 420 + d * 20))
# encoder sotto lo schermo
for n in range(4):
    x = 50 + n * 120
    items.append('\t\t<element name="enc%d" ref="enc" id="enc%d"><bounds x="%g" y="180" width="44" height="44"/></element>' % (n, n, x, ))
    items.append('\t\t<element ref="%s"><bounds x="%g" y="226" width="44" height="9"/></element>' % (label('KNOB %d' % (n + 1)), x))
# tasti F accanto agli encoder
for i, (c, t, l) in enumerate(KEYS_F):
    key(c, t, l, 52 + i * 120, 248)
# modi e trasporto
for i, (c, t, l) in enumerate(KEYS_MODE):
    key(c, t, l, 20 + i * 50, 300)
for i, (c, t, l) in enumerate(KEYS_TR):
    key(c, t, l, 230 + i * 45, 300)
# pad e sezioni
for i, (c, t, l) in enumerate(PADS):
    key(c, t, l, 20 + i * 30, 360, 26, 22)
for i, (c, t, l) in enumerate(SECTIONS):
    key(c, t, l, 20 + i * 48, 415, 40, 18)
# altri tasti
for i, (c, t, l) in enumerate(KEYS_MISC):
    key(c, t, l, 20 + (i % 11) * 46, 465 + (i // 11) * 36, 40, 16)
# manopole a destra
y = 40
for title, ks in KNOBS:
    items.append('\t\t<element ref="%s"><bounds x="530" y="%g" width="300" height="10"/></element>' % (label(title), y))
    for i, (slot, t) in enumerate(ks):
        x = 530 + i * 66
        items.append('\t\t<element name="knob%d_ui" ref="knob" id="knob%d"><bounds x="%g" y="%g" width="36" height="36"/></element>' % (slot, slot, x, y + 12))
        items.append('\t\t<element name="knob%d" ref="knobval"><bounds x="%g" y="%g" width="24" height="12"/></element>' % (slot, x + 6, y + 24))
        items.append('\t\t<element ref="%s"><bounds x="%g" y="%g" width="56" height="9"/></element>' % (label(t), x - 10, y + 50))
    y += 70
w('\t<view name="Panel">')
out.extend(items)
w('\t</view>')
w('''\t<script><![CDATA[
\t\t-- the mouse wheel turns the encoder or knob under the pointer (needs the local MAME patch set_wheel_moved_callback)
\t\tlocal acc = {}
\t\tfile:set_resolve_tags_callback(function()
\t\t\tlocal view = file.views["Panel"]
\t\t\tlocal space = file.device:subdevice("maincpu").spaces["program"]
\t\t\tlocal targets = {}
\t\t\tfor n = 0, 3 do targets[#targets + 1] = { item = view.items["enc" .. n], kind = 1, index = n, unit = 120 } end
\t\t\tfor s = 0, 31 do
\t\t\t\tlocal it = view.items["knob" .. s]
\t\t\t\tif it then targets[#targets + 1] = { item = it, kind = 3, index = s, unit = 120 } end
\t\t\tend
\t\t\tview:set_wheel_moved_callback(function(x, y, delta)
\t\t\t\tfor _, t in ipairs(targets) do
\t\t\t\t\tlocal b = t.item.bounds
\t\t\t\t\tif x >= b.x0 and x <= b.x1 and y >= b.y0 and y <= b.y1 then
\t\t\t\t\t\tlocal k = t.kind * 256 + t.index
\t\t\t\t\t\tacc[k] = (acc[k] or 0) + delta
\t\t\t\t\t\tlocal steps = acc[k] // t.unit
\t\t\t\t\t\tif acc[k] < 0 then steps = -((-acc[k]) // t.unit) end
\t\t\t\t\t\tif steps ~= 0 then
\t\t\t\t\t\t\tacc[k] = acc[k] - steps * t.unit
\t\t\t\t\t\t\tspace:write_u32(0x1c000010, (t.kind << 24) | (t.index << 16) | ((-steps) & 0xffff))   -- wheel towards you = up
\t\t\t\t\t\tend
\t\t\t\t\t\treturn
\t\t\t\t\tend
\t\t\t\tend
\t\t\tend)
\t\tend)
\t]]></script>''')
w('</mamelayout>')
dst = os.path.join(os.path.dirname(__file__), '..', 'mame_driver', 'artwork', 'rs7000', 'default.lay')
open(dst, 'w').write('\n'.join(out) + '\n')
print(dst, len(out), 'righe')
