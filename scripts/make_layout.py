#!/usr/bin/env python3
"""Genera mame_driver/artwork/rs7000/default.lay: il pannello della RS7000 come la macchina vera.

Le posizioni vengono dal disegno vettoriale del pannello nell'Owner's Manual (p.12 parte alta, p.16 parte bassa),
letto dal PDF: coordinate in punti della pagina 12; la p.16 e' disegnata piu' piccola e viene riportata con
la funzione q16(). Il pannello fisso (riquadri, barre nere, tacche delle manopole, finestra dell'LCD) e' un unico
SVG; tasti, LED, indici delle manopole, display a 7 segmenti e schermo sono elementi separati.

Comandi (mouse):
- tasti: clic (SHIFT anche col tasto Maiusc sinistro della tastiera, per le combinazioni);
- manopole ed encoder: rotella / due dita sul trackpad, oppure trascinare in verticale;
- selettore MASTER EFFECT (8 posizioni): clic su un nome, rotella o trascinamento;
- MASTER VOLUME: volume d'uscita di MAME; REC VOLUME: si gira ma non ha effetto (ingresso analogico).
Lo script Lua del layout scrive sulla porta di servizio del driver (0x1C000010: (tipo << 24) | (indice << 16) |
valore; tipo 1 = passi encoder, 3 = passi manopola, 4 = posizione del selettore). La rotella richiede la patch
locale di MAME (set_wheel_moved_callback); il trascinamento funziona anche senza.
Uso: python3 scripts/make_layout.py
"""
import math
import os

S = 2.0                     # unita' del layout per punto
OX, OY = 61.5, 181.0        # angolo del pannello (p.12; fascia alta stretta come nella foto della macchina)
PW, PH = 489.0, 402.7       # dimensioni del pannello in punti


def q16(x, y):
    """punto della p.16 -> punto della p.12"""
    return 107.4 + (x - 127.3) * 1.112, 375.6 + (y - 146.9) * 1.112


def L(v):
    return round(v * S, 2)


def bx(x, y, w, h):
    return 'x="%g" y="%g" width="%g" height="%g"' % (L(x - OX), L(y - OY), L(w), L(h))


# ---------------------------------------------------------------- colori
PANEL_HI = '#cfd1d3'     # parte alta (inclinata)
PANEL_LO = '#c3c6c8'     # parte bassa
INK = '#141414'
WINDOW = '#2a2c2f'       # finestra dell'LCD

# ---------------------------------------------------------------- dati del pannello
# manopole: (cx, cy) in punti p.12, slot del multiplexer, etichette sotto
KN = 8.25                # raggio delle manopole
KNOBS = [
    ((113.85, 222.25), 6, None), ((154.65, 222.25), 14, None), ((195.35, 222.25), 22, None), ((236.05, 222.25), 7, None),
    ((297.45, 264.55), 0, ('BEAT STRETCH', 'GATE TIME')), ((327.25, 264.55), 8, ('CLOCK SHIFT', 'MIDI DELAY')),
    ((356.95, 264.55), 16, ('SWING', 'VELOCITY')),
    ((418.25, 264.55), 1, ('DRY <> VARI',)), ((447.95, 264.55), 9, ('DELAY/CHO',)), ((477.65, 264.55), 17, ('REVERB',)),
    ((507.35, 264.55), 2, ('TRACK VOLUME',)),
    ((297.45, 305.25), 10, ('SPEED',)), ((356.85, 305.25), 18, ('DEPTH',)),
    ((418.25, 305.25), 3, ('ATTACK',)), ((447.95, 305.25), 11, ('DECAY',)), ((477.65, 305.25), 19, ('SUSTAIN',)),
    ((507.35, 305.25), 4, ('RELEASE',)),
    ((297.45, 343.75), 12, ('PITCH BEND',)), ((327.25, 343.75), 20, ('PORTAMENTO TIME',)),
    ((418.25, 343.75), 5, ('CUTOFF',)), ((447.95, 343.75), 13, ('RESONANCE',)), ((477.65, 343.75), 21, ('ENV.DEPTH',)),
]
VOLS = [((433.75, 222.25), 'recvol', 'REC VOLUME'), ((507.35, 222.25), 'mastervol', 'MASTER VOLUME')]
ENCODERS = [(113.85 + i * 40.73, 351.65) for i in range(4)]
SEL_C = (297.4, 222.2)
# posizioni del selettore = bit della riga 9 della matrice (0x48-0x4F); punto stampato (x, y) e etichetta
SEL_POS = [((286.4, 225.2), 'ISOLATION'), ((286.4, 219.3), 'D-FILTER'), ((289.4, 214.1), 'CTRL DELAY'),
           ((294.5, 211.2), 'MULTI COMP'), ((300.4, 211.2), 'RING MOD'), ((305.6, 214.1), 'V-DIST'),
           ((308.5, 219.3), 'LO-FI'), ((308.5, 225.2), 'SLICE')]

# tasti: (codice matrice, x, y, w, h, stile) in punti p.12; codice = riga * 8 + colonna; 0x58 = EFFECT ON/OFF (PDDR)
KEYS = []
def key12(code, x, y, w=12.9, h=9.1, style='k'):
    KEYS.append((code, x, y, w, h, style))
def key16(code, x, y, w=11.6, h=8.2, style='k'):
    X, Y = q16(x, y)
    KEYS.append((code, X, Y, w * 1.112, h * 1.112, style))

key12(0x58, 84.7, 218.4)                       # EFFECT ON/OFF
key12(0x54, 334.6, 221.0); key12(0x55, 354.5, 221.0)   # LOOP REMIX, SAMPLE EDIT
key12(0x56, 376.6, 219.8, 17.3, 11.4)          # STANDBY
key12(0x53, 375.4, 259.8)                      # SELECT
key12(0x52, 381.1, 293.7)                      # AMP/FILTER/PITCH
key12(0x51, 313.1, 300.8)                      # WAVE
key12(0x50, 350.6, 339.4)                      # PORTAMENTO TYPE
key12(0x57, 497.5, 339.6)                      # FILTER TYPE
for i in range(4):
    key16(0x38 + i, 127.3 + i * 36.63, 146.9)  # F1-F4
for i, c in enumerate([0x3c, 0x3d, 0x3e, 0x3f]):
    key16(c, 364.4 + i * 17.83, 159.1)         # modi
SUBMODE = [[0x34, 0x35, 0x36, 0x37], [0x2c, 0x2d, 0x2e, 0x2f], [0x24, 0x25, 0x26, 0x27]]
for r, row in enumerate(SUBMODE):
    for i, c in enumerate(row):
        key16(c, 364.4 + i * 17.83, (176.4, 193.8, 211.1)[r])
key16(0x40, 113.7, 183.1)                      # SHIFT
for c, x, st in [(0x41, 144.0, 'rec'), (0x42, 174.8, 'top'), (0x43, 196.5, 'stop'), (0x44, 218.3, 'play')]:
    key16(c, x, 182.1, 15.5, 10.2, st)
key16(0x45, 244.5, 183.1, style='rew'); key16(0x46, 262.3, 183.1, style='ff')
for c, x in [(0x00, 113.7), (0x01, 131.6), (0x30, 155.8), (0x31, 173.7), (0x28, 217.2), (0x29, 235.1),
             (0x2a, 252.9), (0x2b, 270.7), (0x20, 288.6), (0x21, 306.4), (0x22, 324.2), (0x23, 342.0)]:
    key16(c, x, 211.1)
SECT = [(0x05, 160.5), (0x06, 179.3), (0x07, 198.0), (0x18, 236.0), (0x19, 254.8), (0x1a, 292.3), (0x1b, 311.1),
        (0x1c, 329.9), (0x1d, 367.6), (0x1e, 386.3), (0x1f, 414.6)]
for c, x in SECT:
    key16(c, x, 233.4, 15.0, 17.8, 'big')
key16(0x02, 113.7, 242.7)                      # TRANSPOSE / CAPS
for i in range(16):
    key16(0x08 + i, 132.3 + i * 18.81, 265.1, 15.0, 17.8, 'big')
key16(0x03, 113.7, 269.2)                      # MUTE / SOLO
key16(0x04, 113.7, 286.6)                      # TRACK SELECT

# LED: (codice, x, y, diametro) in punti p.12 (x, y = angolo in alto a sinistra)
LEDS = []
def led12(code, x, y, d=3.9):
    LEDS.append((code, x, y, d))
def led16(code, x, y, d=3.5):
    X, Y = q16(x, y)
    LEDS.append((code, X, Y, d * 1.112))
led12(0xa0, 82.0, 212.5); led12(0x68, 332.0, 215.1); led12(0x69, 351.8, 215.1); led12(0x78, 383.4, 210.5)
for i, c in enumerate([0x79, 0x88, 0x89]):
    led12(c, 463.1, 213.7 + i * 6.6)
led12(0x7b, 371.6, 275.8, 2.5); led12(0x7c, 371.6, 281.3, 2.5)
for i in range(6):
    led12(0x6a + i, 330.6, 291.6 + i * 5.0, 2.5)
for i in range(3):
    led12(0x8d + i, 379.1, 306.6 + i * 5.5, 2.5)
    led12(0x7d + i, 368.2, 336.1 + i * 6.6, 2.5)
for i in range(6):
    led12(0x9a + i, 515.0, 331.4 + i * 5.1, 2.5)
for i in range(4):
    led16(0x90 + i, 124.9 + i * 36.63, 141.6)
    led16(0x22 + i, 362.0 + i * 17.87, 153.8)
led16(0x94, 150.1, 173.6); led16(0x95, 224.4, 173.6)
led16(0x86, 232.9, 198.9); led16(0x85, 232.9, 205.8)   # MUTE / SCENE (memoria)
led16(0x83, 111.3, 205.8); led16(0x84, 129.2, 205.8)   # KEYBOARD, ARPEGGIO
for i, x in enumerate([166.3, 185.1, 204.0, 241.6, 260.4, 298.1, 316.9, 335.7, 373.3, 392.2]):
    led16([0x70, 0x71, 0x72, 0x73, 0x74, 0x75, 0x76, 0x77, 0x20, 0x21][i], x, 226.8)
for i in range(16):
    led16((0x00 + i) if i < 8 else (0x10 + i - 8), 138.1 + i * 18.82, 258.5)
led16(0x80, 111.3, 263.9)                      # MUTE (traccia)

# ---------------------------------------------------------------- SVG del pannello fisso
svg = []
A = svg.append
def rect(x, y, w, h, fill='none', stroke=None, sw=0.5, rx=0):
    A('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" rx="%.2f" fill="%s"%s/>' %
      (x, y, w, h, rx, fill, (' stroke="%s" stroke-width="%.2f"' % (stroke, sw)) if stroke else ''))
def rect16(x, y, w, h, **k):
    X, Y = q16(x, y)
    rect(X, Y, w * 1.112, h * 1.112, **k)
def line(x0, y0, x1, y1, c=INK, sw=0.5):
    A('<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" stroke-width="%.2f"/>' % (x0, y0, x1, y1, c, sw))
def poly(pts, fill='none', stroke=None, sw=0.5):
    A('<polygon points="%s" fill="%s"%s/>' % (' '.join('%.2f,%.2f' % p for p in pts), fill,
      (' stroke="%s" stroke-width="%.2f"' % (stroke, sw)) if stroke else ''))
def circ(cx, cy, r, fill='none', stroke=None, sw=0.5):
    A('<circle cx="%.2f" cy="%.2f" r="%.2f" fill="%s"%s/>' % (cx, cy, r, fill,
      (' stroke="%s" stroke-width="%.2f"' % (stroke, sw)) if stroke else ''))

# fondo: parte alta e parte bassa separate dalla piega del pannello (p.16: 167.1 a sinistra, 139.0 a destra)
x0, y0 = q16(91.3, 167.1); x1, _ = q16(287.7, 167.1); x2, y2 = q16(342.4, 140.0)
rect(OX, OY, PW, PH, fill=PANEL_LO, rx=4)
poly([(OX, OY + 4), (OX + 4, OY), (OX + PW - 4, OY), (OX + PW, OY + 4), (OX + PW, y2), (x2, y2), (x1, y0), (OX, y0)],
     fill=PANEL_HI)
A('<polyline points="%.2f,%.2f %.2f,%.2f %.2f,%.2f %.2f,%.2f" fill="none" stroke="#8d9093" stroke-width="0.8"/>' %
  (OX, y0, x1, y0, x2, y2, OX + PW, y2))
A('<polyline points="%.2f,%.2f %.2f,%.2f %.2f,%.2f %.2f,%.2f" fill="none" stroke="#eef0f1" stroke-width="0.5"/>' %
  (OX, y0 + 0.8, x1, y0 + 0.8, x2, y2 + 0.8, OX + PW, y2 + 0.8))
rect(OX + 0.3, OY + 0.3, PW - 0.6, PH - 0.6, stroke='#7b7e81', sw=0.6, rx=4)
# striscia superiore e divisione
line(122.1, 239.8, 546.4, 239.8, '#8d9093', 0.8)
# riquadri MASTER EFFECT / SAMPLING
pass   # (contorno MASTER EFFECT/SAMPLING tolto: la macchina ha solo le barre dei titoli)
rect(77.6, 199.5, 248.8, 6.4, fill=INK); rect(328.5, 199.5, 121.4, 6.4, fill=INK)
pass
# finestra dell'LCD con le scale sopra e sotto
rect(77.0, 250.0, 195.9, 88.0, fill=WINDOW, stroke='#55585c', sw=0.8, rx=1.5)
for cx in [113.85 + i * 40.73 for i in range(4)]:
    for k in range(21):
        y = 234.6 + 1.65 * k
        if 248.5 < y < 252.5:
            continue
        A('<rect x="%.2f" y="%.2f" width="7.7" height="0.66" fill="%s"/>' % (cx - 3.85, y, INK if y < 249 else '#8e9297'))
    A('<rect x="%.2f" y="269.3" width="7.7" height="2.64" fill="#b9bdc2"/>' % (cx - 3.85))
    A('<rect x="%.2f" y="315.7" width="7.7" height="2.64" fill="#b9bdc2"/>' % (cx - 3.85))
    for k in range(10):
        A('<rect x="%.2f" y="%.2f" width="7.7" height="0.66" fill="#8e9297"/>' % (cx - 3.85, 319.4 + 1.65 * k))
rect(101.9, 271.6, 146.2, 45.0, fill='#101010', rx=1)        # cornice del vetro
# riquadri della parte destra
for (x, y, w, h), (bx_, by, bw) in [((276.6, 243.3, 115.1, 41.6), (280.1, 245.1, 108.2)),
                                     ((399.3, 243.3, 138.6, 41.6), (402.3, 245.1, 133.2)),
                                     ((276.6, 284.9, 99.0, 38.6), (280.0, 286.3, 93.1)),
                                     ((399.3, 284.9, 138.6, 38.0), (402.3, 286.2, 133.2)),
                                     ((276.6, 323.5, 115.1, 38.1), (280.1, 324.3, 108.2)),
                                     ((399.3, 322.9, 138.6, 38.6), (402.2, 324.2, 133.2))]:
    pass   # contorno del gruppo tolto
    rect(bx_, by, bw, 4.8, fill=INK)
# SELECT: parentesi verso i due LED
A('<polyline points="374.4,277.0 380.5,277.0 380.5,282.5 374.4,282.5" fill="none" stroke="%s" stroke-width="0.5"/>' % INK)
line(380.5, 279.6, 380.5, 269.9 + 2.5, INK, 0.5)
# AMP/FILTER/PITCH: frecce verso LFO ed EG
line(376.5, 298.2, 381.1, 298.2, INK, 0.6); poly([(375.2, 298.2), (377.4, 297.0), (377.4, 299.4)], fill=INK)
line(394.0, 298.2, 398.5, 298.2, INK, 0.6)
# simboli delle onde dell'LFO accanto ai LED
for i, d in enumerate(['M334.8,292.9 q1.5,-2.5 3,0 t3,0', 'M334.8,299.1 l3,-3 l0,3 l3,-3', 'M334.8,301.4 l0,3 l3,-3 l0,3 l3,-3',
                       'M334.8,309.0 l0,-2.6 l3,0 l0,2.6 l3,0 l0,-2.6']):
    A('<path d="%s" fill="none" stroke="%s" stroke-width="0.6"/>' % (d, INK))
A('<polyline points="329.8,313.0 328.6,313.0 328.6,320.5 329.8,320.5" fill="none" stroke="%s" stroke-width="0.4"/>' % INK)
# tacche delle manopole
def ticks(cx, cy, r0, r1, n=11, sw=0.55):
    for k in range(n):
        a = math.radians(-150 + 300 * k / (n - 1))
        long_ = k in (0, n // 2, n - 1)
        rr = r1 + (0.8 if long_ else 0)
        line(cx + r0 * math.sin(a), cy - r0 * math.cos(a), cx + rr * math.sin(a), cy - rr * math.cos(a), INK, sw)
for (cx, cy), _, _ in KNOBS:
    ticks(cx, cy, KN + 1.0, KN + 2.6)
for (cx, cy), _, _ in VOLS:
    ticks(cx, cy, KN + 1.0, KN + 2.6, 21)
    # il cuneo che cresce verso destra (volume)
    for k in range(21):
        a = math.radians(-150 + 300 * k / 20)
        w = 0.4 + 1.4 * k / 20
        line(cx + (KN + 1.0) * math.sin(a), cy - (KN + 1.0) * math.cos(a), cx + (KN + 2.6 + w) * math.sin(a),
             cy - (KN + 2.6 + w) * math.cos(a), INK, 0.4 + 0.5 * k / 20)
for (px, py), _ in SEL_POS:
    circ(px, py, 1.1, fill=INK)
# F1-F4: barra NUM
rect(107.1, 386.4, 135.7, 4.4, fill='#f2f2f2', stroke=INK, sw=0.6)
# --- parte bassa (coordinate della p.16)
rect16(136.1, 174.8, 142.1, 20.9, fill=INK, rx=0.6)            # sequencer
rect16(133.5, 171.5, 147.3, 25.5, stroke=INK, sw=0.5)
rect16(256.3, 187.0, 6.0, 2.2, fill='#8b8e92')                 # ponte tra << e >>
rect16(290.0, 175.3, 51.5, 19.8, fill='#0c0c0c', stroke='#55585c', sw=0.6, rx=0.6)   # display 7 segmenti
rect16(357.5, 146.8, 77.5, 22.3, fill=INK)                     # MODE
rect16(357.5, 171.1, 77.5, 53.6, stroke=INK, sw=0.6)           # SUB MODE
rect16(433.9, 152.7, 22.4, 15.4, stroke=INK, sw=0.5)           # riquadro UTILITY
rect16(433.9, 152.7, 22.4, 4.4, fill=INK)
rect16(435.9, 171.1, 80.4, 53.6, stroke=INK, sw=0.5)           # legenda dei sottomodi
for r in range(3):
    y = (171.6, 188.9, 206.2)[r]
    for i in range(4):
        rect16(363.6 + i * 17.83, y, 13.2, 3.9, fill=INK)          # etichette sopra i tasti
        rect16(436.5 + i * 19.8, y, 19.0, 3.9, fill=INK)           # titoli della legenda
for i in range(4):                                             # le serie di punti accanto ai tasti
    for r, row in enumerate([[1, 3, 2, 4], [5, 4, 4, 2], [5, 4, 1, 2]]):
        n = row[i]
        X, Y = q16(362.3 + i * 17.83, (177.0, 194.4, 211.7)[r])
        for k in range(n):
            circ(X, Y + k * 1.75, 0.55, fill=INK)
for i, n in enumerate([3, 1, 1, 3]):
    X, Y = q16(362.3 + i * 17.83, 159.6)
    for k in range(n):
        circ(X, Y + k * 1.75, 0.55, fill='#f2f2f2')
A('<polyline points="%.2f,%.2f %.2f,%.2f %.2f,%.2f %.2f,%.2f" fill="none" stroke="%s" stroke-width="0.5"/>' %
  (*q16(356.0, 162.0), *q16(354.0, 162.0), *q16(354.0, 216.0), *q16(356.0, 216.0), INK))
rect16(153.0, 201.0, 35.6, 20.5, stroke=INK, sw=0.6)           # OCT
for x in (154.2, 173.5):
    rect16(x, 203.2, 13.4, 5.7, fill=INK)
X, Y = q16(154.2, 203.2); poly([(X, Y), (X - 2, Y + 3.17), (X, Y + 6.34)], fill=INK)
X, Y = q16(186.9, 203.2); poly([(X, Y), (X + 2, Y + 3.17), (X, Y + 6.34)], fill=INK)
rect16(214.2, 197.8, 124.8, 23.7, stroke=INK, sw=0.6)          # STORE / MEMORY
rect16(247.4, 200.3, 88.8, 7.4, fill=INK)
for x in (228.6, 246.5, 264.3, 282.1, 299.9, 317.7):
    rect16(x, 213.0, 6.8, 4.0, fill=INK)
A('<polyline points="%.2f,%.2f %.2f,%.2f %.2f,%.2f %.2f,%.2f" fill="none" stroke="%s" stroke-width="0.5"/>' %
  (*q16(245.0, 200.6), *q16(247.4, 200.6), *q16(247.4, 207.6), *q16(245.0, 207.6), INK))
rect16(340.5, 202.6, 14.6, 4.0, fill=INK)                      # EXIT
rect16(99.6, 225.8, 306.0, 5.6, fill=INK)                      # SECTION
rect16(411.5, 225.8, 20.8, 17.1, fill=INK)                     # TAP
rect16(113.0, 192.6, 13.1, 3.9, stroke=INK, sw=0.5)            # SHIFT
rect16(113.0, 279.1, 13.1, 3.9, stroke=INK, sw=0.5)            # SOLO
for x, w in [(99.3, 107.4), (207.6, 74.4), (282.9, 74.5), (358.2, 76.7)]:
    rect16(x, 257.3, w, 5.9, fill='#f2f2f2', stroke=INK, sw=0.5)   # TRACK e gruppi 1-4 ...
rect16(131.0, 255.4, 301.5, 33.4, stroke=INK, sw=0.6)
rect16(140.4, 296.5, 25.3, 3.9, fill=INK)                      # 3.3V CARD
rect16(132.9, 327.9, 40.6, 4.6, fill='#101010')                # fessura della scheda
a, b = q16(262.0, 291.0); c, _ = q16(311.0, 291.0)
line(a, b, c, b, INK, 0.5)
poly([(a - 1.0, b), (a + 2.0, b - 1.4), (a + 2.0, b + 1.4)], fill=INK)
poly([(c + 1.0, b), (c - 2.0, b - 1.4), (c - 2.0, b + 1.4)], fill=INK)
circ((a + c) / 2, b, 1.3, fill=INK)
# frecce di TRANSPOSE
circ(*q16(119.5, 236.6), 1.2, fill=INK)
X, Y = q16(112.0, 236.6); poly([(X, Y), (X + 2.5, Y - 1.4), (X + 2.5, Y + 1.4)], fill=INK)
X, Y = q16(127.0, 236.6); poly([(X, Y), (X - 2.5, Y - 1.4), (X - 2.5, Y + 1.4)], fill=INK)
line(*q16(114.0, 236.6), *q16(125.0, 236.6), INK, 0.5)
# logo YAMAHA (diapason stilizzato) e RS7000
pass   # emblema tolto
# modello "0007SR" come il logo RS7000: lettere larghe e squadrate tra la barra SAMPLING e il bordo destro;
# "0007" con contorno spesso, "SR" con doppio filo sottile (sulla macchina "RS" ha un carattere diverso da "7000")
def logo_glyph(ch, x, y, w, h):
    r, m = x + w, y + h / 2
    c = 2.6   # raggio degli angoli dello 0
    return {'0': ('M%.2f,%.2f H%.2f A%g,%g 0 0 1 %.2f,%.2f V%.2f A%g,%g 0 0 1 %.2f,%.2f H%.2f A%g,%g 0 0 1 %.2f,%.2f '
                  'V%.2f A%g,%g 0 0 1 %.2f,%.2f Z') % (x + c, y, r - c, c, c, r, y + c, y + h - c, c, c, r - c, y + h,
                                                     x + c, c, c, x, y + h - c, y + c, c, c, x + c, y),
            '7': 'M%.2f,%.2f H%.2f V%.2f' % (x, y, r, y + h),
            'S': 'M%.2f,%.2f H%.2f V%.2f H%.2f V%.2f H%.2f' % (r, y, x, m, r, y + h, x),
            'R': 'M%.2f,%.2f V%.2f H%.2f V%.2f H%.2f M%.2f,%.2f L%.2f,%.2f' % (x, y + h, y, r, m, x, x + w * 0.45, m, r, y + h)}[ch]
LG_X, LG_Y, LG_W, LG_H, LG_GAP = 451.0, 195.0, 11.6, 10.8, 2.6
for k, ch in enumerate(''):   # marchio e nome tolti (l'utente fara' la sua grafica)
    d = logo_glyph(ch, LG_X + k * (LG_W + LG_GAP), LG_Y, LG_W, LG_H)
    if ch in '07':
        A('<path d="%s" fill="none" stroke="%s" stroke-width="2.6" stroke-linejoin="round"/>' % (d, INK))
        A('<path d="%s" fill="none" stroke="%s" stroke-width="1.0" stroke-linejoin="round"/>' % (d, PANEL_HI))
    else:
        A('<path d="%s" fill="none" stroke="%s" stroke-width="1.5" stroke-linejoin="miter"/>' % (d, INK))
        A('<path d="%s" fill="none" stroke="%s" stroke-width="0.6" stroke-linejoin="miter"/>' % (d, PANEL_HI))
panel_svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%g" height="%g" viewBox="%g %g %g %g">' %
             (L(PW), L(PH), OX, OY, PW, PH)) + ''.join(svg) + '</svg>'

# ---------------------------------------------------------------- testo
texts = []          # (stringa, x, y_base, size, allineamento, colore) in punti p.12
def T(s, x, y, size=3.7, align='l', col='k'):
    texts.append((s, x, y, size, align, col))
def T16(s, x, y, size=3.4, align='l', col='k'):
    X, Y = q16(x, y)
    texts.append((s, X, Y, size * 1.112, align, col))

T('MASTER EFFECT', 202.0, 204.6, 5.4, 'c', 'w'); T('SAMPLING', 389.2, 204.6, 5.4, 'c', 'w')
T('EFFECT', 87.1, 213.4); T('ON/OFF', 87.1, 216.7)
for (px, py), name in SEL_POS:
    if px < SEL_C[0]:
        T(name, px - 1.8, py + 1.3, 3.5, 'r')
    else:
        T(name, px + 1.8, py + 1.3, 3.5, 'l')
T('REAL TIME', 334.0, 211.8, 2.8); T('LOOP', 337.1, 215.9); T('REMIX', 337.1, 219.2)
T('SAMPLE', 357.0, 215.9); T('EDIT', 357.0, 219.2)
T('STANDBY', 385.25, 218.3, 3.7, 'c'); T('START/STOP', 385.25, 235.6, 3.7, 'c')
T('IN', 468.3, 217.0); T('OUT A', 468.3, 223.7); T('OUT B', 468.3, 230.2); T('MIDI', 466.0, 237.7, 3.7, 'c')
for (cx, cy), _, name in VOLS:
    T(name, cx, 237.7, 3.7, 'c')
T('SEQUENCE PLAY FX', 285.4, 249.1, 4.2, 'l', 'w'); T('EFFECT SEND / VOLUME', 406.2, 249.0, 4.2, 'l', 'w')
T('LFO', 285.4, 290.2, 4.2, 'l', 'w'); T('EG', 406.2, 290.1, 4.2, 'l', 'w')
T('PITCH', 285.4, 328.3, 4.2, 'l', 'w'); T('FILTER', 406.2, 328.2, 4.2, 'l', 'w')
for (cx, cy), _, lab in KNOBS:
    if lab:
        T(lab[0], cx, cy + 15.6, 3.7, 'c')
        if len(lab) > 1:
            T(lab[1], cx, cy + 19.4, 3.7, 'c')
T('SELECT', 381.85, 258.0, 3.7, 'c')
T('WAVE', 319.55, 298.2, 3.7, 'c'); T('USER', 314.4, 318.3)
T('S&H', 334.6, 314.6); T('PGM', 334.6, 319.6)
T('AMP', 383.3, 309.2); T('FILTER', 383.3, 314.6); T('PITCH', 383.3, 320.1)
T('PORTAMENTO', 357.05, 333.9, 3.7, 'c'); T('TYPE', 357.05, 337.2, 3.7, 'c')
T('FINGERED', 372.5, 338.7); T('FULL TIME', 372.5, 345.3); T('OFF', 372.5, 351.9)
T('-', 464.0, 332.7, 5.0, 'c'); T('+', 491.5, 332.7, 5.0, 'c')
T('TYPE', 503.95, 337.8, 3.7, 'c')
for i, n in enumerate(['LPF24', 'LPF18', 'LPF12', 'HPF', 'BPF', 'BEF']):
    T(n, 519.5, 333.9 + i * 5.1)
for i in range(4):
    T16('F%d' % (i + 1), 130.9 + i * 36.63, 144.6)
T16('NUM', 188.1, 159.6, 3.4, 'c')
T16('MODE', 396.25, 151.3, 4.0, 'c', 'w')
for i, n in enumerate(['PATTERN', None, 'SONG', 'UTILITY']):
    if n:
        T16(n, 366.0 + i * 17.87, 156.6, 3.0, 'l', 'w')
T16('PATT', 385.0, 155.4, 3.0, 'l', 'w'); T16('CHAIN', 385.0, 157.9, 3.0, 'l', 'w')
T16('UTILITY', 445.1, 156.0, 2.8, 'c', 'w')
for i, n in enumerate(['SYSTEM', 'MIDI SETUP', 'MIDI FILTER']):
    T16(n, 437.4, 159.7 + i * 2.45, 2.8)
SUBNAMES = [['GROOVE', 'PLAY FX', 'MIDI DELAY', 'MIXER'], ['VOICE EDIT', 'EFFECT', 'SETUP', 'MASTER'],
            ['SAVE', 'LOAD', 'JOB', 'EDIT']]
NUMS = [['7', '8', '9', '+/-'], ['4', '5', '6', '0'], ['1', '2', '3', 'ENTER']]
LEGEND = [[['GRID GROOVE'], ['HARMONIZE', 'NOTE', 'TIME'], ['MIDI DELAY', 'FEEDBACK'],
           ['VOICE SELECT', 'VOL/PAN/OUT', 'EQ', 'EFFECT SEND', 'LEVEL']],
          [['LFO', 'PORTAMENTO', 'PITCH', 'EG', 'FILTER'], ['EFFECT TYPE', 'VARIATION', 'DELAY', 'REVERB'],
           ['ARPEGGIO', 'A/D SETUP', 'KNOB ASSIGN', 'MIDI OUT CH'], ['MASTER EQ', 'MASTER', 'EFFECT']],
          [['SAVE', 'EXPORT', 'RENAME', 'DELETE', 'FORMAT'], ['LOAD', 'IMPORT', 'SCSI SETUP', 'SCSI COMM'],
           ['JOB LIST'], ['EDIT CHANGE', 'VIEW FILTER']]]
for r in range(3):
    yb = (175.1, 192.4, 209.7)[r]
    for i in range(4):
        T16(SUBNAMES[r][i], 370.2 + i * 17.83, yb, 2.7, 'c', 'w')
        T16(NUMS[r][i], 370.2 + i * 17.83, yb + 13.0, 3.5, 'c')
        T16(SUBNAMES[r][i], 446.0 + i * 19.8, yb, 2.7, 'c', 'w')
        for k, n in enumerate(LEGEND[r][i]):
            T16(n, 437.6 + i * 19.8, yb + 3.0 + k * 2.42, 2.5)
T16('BPM', 315.75, 173.5, 4.0, 'c')
T16('REC', 151.75, 180.6, 3.4, 'c', 'w'); T16('STOP', 204.25, 180.6, 3.4, 'c', 'w')
T16('PLAY', 226.05, 180.6, 3.4, 'c', 'w')
T16('<<', 250.3, 181.0, 3.6, 'c', 'w'); T16('>>', 268.1, 181.0, 3.6, 'c', 'w')
T16('SHIFT', 119.55, 195.8, 3.2, 'c')
T16('KEY-', 115.9, 206.6); T16('BOARD', 115.9, 209.5)
T16('ARPEGGIO', 133.5, 206.6); T16('ON', 133.5, 209.5)
T16('OCT', 160.9, 205.8, 3.0, 'c', 'w'); T16('DOWN', 160.9, 208.3, 3.0, 'c', 'w')
T16('OCT', 180.2, 205.8, 3.0, 'c', 'w'); T16('UP', 180.2, 208.3, 3.0, 'c', 'w')
T16('STORE', 223.0, 208.7, 3.4, 'c')
T16('MUTE', 237.1, 201.8); T16('SCENE', 237.1, 208.8)
T16('MEMORY', 292.0, 203.9, 3.4, 'c', 'w')
for i in range(5):
    T16(str(i + 1), 258.7 + i * 17.83, 207.1, 3.2, 'c', 'w')
T16('EXIT', 347.8, 205.7, 3.2, 'c', 'w')
T16('SECTION', 110.6, 230.1, 4.0, 'l', 'w')
for i, x in enumerate([166.3, 185.1, 204.0, 241.6, 260.4, 298.1, 316.9, 335.7, 373.3, 392.2]):
    T16('ABCDEFGHIJ'[i], x + 4.6, 230.1, 4.5, 'l', 'w')
T16('TAP', 422.0, 231.4, 3.6, 'c', 'w'); T16('PAD ASSIGN', 422.1, 254.9, 3.0, 'c')
for x, n in [(168.0, 'ALL'), (186.8, '1~8'), (205.5, '9~16'), (243.5, 'TR-'), (262.3, 'TR+')]:
    T16(n, x, 255.6, 3.0, 'c')
T16('TRANSPOSE', 119.5, 241.0, 3.2, 'c'); T16('CAPS', 119.5, 254.8, 3.2, 'c')
T16('TRACK', 119.5, 261.8, 4.0, 'c')
for i in range(16):
    T16(str(i + 1), 142.2 + i * 18.82, 261.6, 4.0)
T16('MUTE', 116.2, 267.0); T16('SOLO', 119.55, 282.2, 3.2, 'c')
T16('TRACK', 119.5, 299.9, 3.2, 'c'); T16('SELECT', 119.5, 302.8, 3.2, 'c')
CHARS = ['K !', 'L #', 'M $', 'N %', 'O &', "P '", 'Q (', 'R )', 'S -', 'T @', 'U ^', 'V _', 'W {', 'X }', 'Y ~', 'Z']
for i in range(16):
    T16(CHARS[i], 139.8 + i * 18.81, 286.6, 2.6, 'c')
T16('TRANSPOSE(-)', 260.0, 292.4, 3.2, 'r'); T16('TRANSPOSE(+)', 313.0, 292.4, 3.2, 'l')
T16('3.3V CARD', 153.0, 299.6, 3.0, 'c', 'w')
T16('PAD 1', 458.75, 237.7, 3.4, 'c'); T16('PAD 2', 491.45, 237.7, 3.4, 'c')
T16('SPACE', 458.75, 279.2, 2.8, 'c'); T16('DEL', 491.45, 279.2, 2.8, 'c')

# ---------------------------------------------------------------- elementi
out = []
w = out.append
w('<?xml version="1.0"?>')
w('<!-- Generato da scripts/make_layout.py: non modificare a mano. Disegno del pannello dall\'Owner\'s Manual (p.12, p.16) -->')
w('<mamelayout version="2">')

def cdata(s):
    return '<![CDATA[' + s + ']]>'

w('\t<element name="panel"><image><data>%s</data></image></element>' % cdata(panel_svg))

# tasti: SVG per proporzione, due stati (0 su, 1 premuto)
SYMS = {
    'rec': '<circle cx="50" cy="55" r="11" fill="#c8241c"/>',
    'top': '<rect x="38" y="42" width="4" height="26" fill="#1a1a1a"/><polygon points="62,42 62,68 43,55" fill="#1a1a1a"/>',
    'stop': '<rect x="40" y="44" width="20" height="21" fill="#1a1a1a"/>',
    'play': '<polygon points="41,41 41,69 64,55" fill="#1a1a1a"/>',
    'rew': '', 'ff': '',
}
# colori dei tasti dalla foto della macchina (GUI_references/): bianchi, grigi (tracce 1-4 e 9-12) e neri
WHITE_KEYS = {0x40, 0x30, 0x31, 0x28, 0x23, 0x3c, 0x3d, 0x3e, 0x3f, 0x41, 0x42, 0x43, 0x44, 0x45, 0x46, 0x56, 0x1f,
              0x0c, 0x0d, 0x0e, 0x0f, 0x14, 0x15, 0x16, 0x17}
GREY_KEYS = {0x08, 0x09, 0x0a, 0x0b, 0x10, 0x11, 0x12, 0x13}
KEYCOL = {  # colore: (riflesso in alto, faccia, faccia premuta)
    'w': ('#ffffff', '#e6e6e2', '#c4c4c0'),
    'g': ('#c9ccd0', '#9a9ea3', '#7c8085'),
    'b': ('#5a5c60', '#2c2d30', '#18191b'),
}
def key_color(code):
    return 'w' if code in WHITE_KEYS else 'g' if code in GREY_KEYS else 'b'
key_elems = {}
def key_elem(w_, h_, style, col='g'):
    nm = 'key_%s_%s_%d_%d' % (style, col, round(w_ * 10), round(h_ * 10))
    if nm in key_elems:
        return nm
    key_elems[nm] = True
    vw, vh = 100.0, 100.0 * h_ / w_
    sym = SYMS.get(style, '')
    if sym:
        sym = '<g transform="translate(0,%g)">%s</g>' % ((vh - 110) / 2 + 0, sym)
    hi, face0, face1 = KEYCOL[col]
    if style == 'pad':
        face0, face1 = '#8e9196', '#6f7277'
    def one(face, off):
        return ('<svg xmlns="http://www.w3.org/2000/svg" width="%g" height="%g" viewBox="0 0 %g %g">'
                '<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="%s"/>'
                '<stop offset="1" stop-color="%s"/></linearGradient></defs>'
                '<rect x="0" y="0" width="%g" height="%g" rx="7" fill="#1c1c1c"/>'
                '<rect x="5" y="%g" width="%g" height="%g" rx="5" fill="url(#g)"/>'
                '<rect x="5" y="%g" width="%g" height="%g" rx="5" fill="%s"/>'
                '%s</svg>') % (vw, vh, vw, vh, hi, face, vw, vh, 4 + off, vw - 10, vh - 10, 6 + off, vw - 10, vh - 13, face,
                               sym if off == 0 else sym.replace('translate(0,', 'translate(0,2+'))
    pad_rings = ''
    if style == 'pad':
        def padsvg(face):
            return ('<svg xmlns="http://www.w3.org/2000/svg" width="%g" height="%g" viewBox="0 0 %g %g">'
                    '<rect x="0" y="0" width="%g" height="%g" rx="6" fill="#1c1c1c"/>'
                    '<rect x="4" y="4" width="%g" height="%g" rx="5" fill="#45484c"/>'
                    '<rect x="8" y="8" width="%g" height="%g" rx="4" fill="%s"/></svg>') % (
                    vw, vh, vw, vh, vw, vh, vw - 8, vh - 8, vw - 16, vh - 16, face)
        s0, s1 = padsvg(face0), padsvg(face1)
    else:
        s0, s1 = one(face0, 0), one(face1, 3)
    w('\t<element name="%s"><image state="0"><data>%s</data></image><image state="1"><data>%s</data></image></element>'
      % (nm, cdata(s0), cdata(s1)))
    return nm

# colori dei LED dalla foto: verdi (KEYBOARD, ARPEGGIO, PLAY, modi, EFFECT), arancio (F1-F4, tracce, MUTE, SCENE),
# gialli (LFO, AMP/FILTER/PITCH, portamento, filtri, SELECT), rossi gli altri
LEDCOL = {'r': ((0.30, 0.07, 0.06), (1.0, 0.16, 0.08), (1.0, 0.75, 0.65)),
          'g': ((0.07, 0.22, 0.08), (0.20, 1.0, 0.25), (0.80, 1.0, 0.80)),
          'o': ((0.30, 0.14, 0.04), (1.0, 0.50, 0.08), (1.0, 0.85, 0.60)),
          'y': ((0.28, 0.24, 0.05), (1.0, 0.88, 0.15), (1.0, 1.0, 0.75))}
def led_color(code):
    if code in (0x83, 0x84, 0x95, 0x22, 0x23, 0x24, 0x25, 0xa0):
        return 'g'
    if code in (0x90, 0x91, 0x92, 0x93, 0x80, 0x85) or code < 0x08 or 0x10 <= code < 0x18:
        return 'o'
    if 0x6a <= code <= 0x6f or 0x7b <= code <= 0x7f or 0x8d <= code <= 0x8f or 0x9a <= code <= 0x9f:
        return 'y'
    return 'r'
for k, (off, on, hl) in LEDCOL.items():
    w('\t<element name="led_%s"><disk state="0"><color red="%g" green="%g" blue="%g"/></disk>'
      '<disk state="1"><color red="%g" green="%g" blue="%g"/></disk>'
      '<disk state="1"><bounds x="0.22" y="0.18" width="0.36" height="0.36"/><color red="%g" green="%g" blue="%g"/></disk>'
      '</element>' % (k, *off, *on, *hl))
w('\t<element name="dig"><led7seg><color red="1.0" green="0.12" blue="0.06"/></led7seg></element>')
# corpo della manopola (punti p.12 -> SVG)
w('\t<element name="knob"><image><data>%s</data></image></element>' % cdata(
    '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100">'
    '<defs><radialGradient id="c" cx="0.4" cy="0.35" r="0.7"><stop offset="0" stop-color="#55585c"/>'
    '<stop offset="1" stop-color="#18191a"/></radialGradient></defs>'
    '<circle cx="50" cy="52" r="49" fill="#0b0b0b" opacity="0.35"/>'
    '<circle cx="50" cy="50" r="48" fill="#151515"/>'
    + ''.join('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#3a3c3f" stroke-width="2.2"/>' %
              (50 + 47 * math.sin(a), 50 - 47 * math.cos(a), 50 + 41 * math.sin(a), 50 - 41 * math.cos(a))
              for a in [math.radians(k * 12) for k in range(30)]) +
    '<circle cx="50" cy="50" r="38" fill="url(#c)"/><circle cx="50" cy="50" r="38" fill="none" stroke="#0a0a0a" stroke-width="1.5"/>'
    '</svg>'))
w('\t<element name="encoder"><image><data>%s</data></image></element>' % cdata(
    '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100">'
    '<defs><radialGradient id="r" cx="0.5" cy="0.5" r="0.5"><stop offset="0.6" stop-color="#3a3c3f"/>'
    '<stop offset="1" stop-color="#1c1d1f"/></radialGradient>'
    '<radialGradient id="c" cx="0.4" cy="0.35" r="0.7"><stop offset="0" stop-color="#5a5d61"/>'
    '<stop offset="1" stop-color="#151617"/></radialGradient></defs>'
    '<circle cx="50" cy="50" r="49.5" fill="url(#r)" stroke="#2a2a2a" stroke-width="1"/>'
    '<circle cx="50" cy="51.5" r="34.5" fill="#000" opacity="0.4"/>'
    '<circle cx="50" cy="50" r="33.7" fill="#141414"/>'
    + ''.join('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#3d3f42" stroke-width="2"/>' %
              (50 + 33 * math.sin(a), 50 - 33 * math.cos(a), 50 + 28 * math.sin(a), 50 - 28 * math.cos(a))
              for a in [math.radians(k * 10) for k in range(36)]) +
    '<circle cx="50" cy="50" r="27" fill="url(#c)"/></svg>'))
w('\t<element name="selector"><image><data>%s</data></image></element>' % cdata(
    '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100">'
    '<defs><radialGradient id="c" cx="0.4" cy="0.35" r="0.7"><stop offset="0" stop-color="#5a5d61"/>'
    '<stop offset="1" stop-color="#151617"/></radialGradient></defs>'
    '<circle cx="50" cy="50" r="49" fill="#141414"/>'
    + ''.join('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#3a3c3f" stroke-width="3"/>' %
              (50 + 48 * math.sin(a), 50 - 48 * math.cos(a), 50 + 40 * math.sin(a), 50 - 40 * math.cos(a))
              for a in [math.radians(k * 20) for k in range(18)]) +
    '<circle cx="50" cy="50" r="37" fill="url(#c)"/></svg>'))

def pointer_elem(name, states, r, d, col=(0.95, 0.95, 0.95)):
    """indice animato: un punto che gira attorno al centro; states = [(stato, angolo in gradi da ore 12)]"""
    s = ['\t<element name="%s"><rect><bounds x="0" y="0" width="1" height="1"/><color alpha="0"/></rect><disk>' % name]
    for st, ang in states:
        a = math.radians(ang)
        s.append('<bounds state="%d" x="%.4f" y="%.4f" width="%.4f" height="%.4f"/>' %
                 (st, 0.5 + r * math.sin(a) - d / 2, 0.5 - r * math.cos(a) - d / 2, d, d))
    s.append('<color red="%g" green="%g" blue="%g"/></disk></element>' % col)
    w(''.join(s))
# manopole: stato 0-255 -> -150..+150 gradi (fotogrammi ogni 8 stati, interpolati)
pointer_elem('kptr', [(s, -150 + 300 * s / 255) for s in list(range(0, 256, 8)) + [255]], 0.30, 0.13)
pointer_elem('eptr', [(s, s * 360 / 32) for s in range(33)], 0.25, 0.07, (0.7, 0.72, 0.75))
sel_angles = [math.degrees(math.atan2(px - SEL_C[0], -(py - SEL_C[1]))) for (px, py), _ in SEL_POS]
pointer_elem('sptr', list(enumerate(sel_angles)), 0.30, 0.14)

text_elems = {}
def text_elem(s, align, col):
    key = (s, align, col)
    if key in text_elems:
        return text_elems[key]
    nm = 't%d' % len(text_elems)
    text_elems[key] = nm
    c = 'red="0.07" green="0.07" blue="0.07"' if col == 'k' else 'red="0.96" green="0.96" blue="0.96"'
    al = {'l': ' align="1"', 'r': ' align="2"', 'c': ''}[align]
    w('\t<element name="%s"><text string="%s"%s><color %s/></text></element>' %
      (nm, s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;'), al, c))
    return nm

items = []
I = items.append
I('\t\t<element ref="panel"><bounds x="0" y="0" width="%g" height="%g"/></element>' % (L(PW), L(PH)))
# LCD: vetro 142.6 x 41.4 punti, schermo 240 x 64
I('\t\t<screen index="0"><bounds %s/></screen>' % bx(103.3, 275.2, 141.4, 141.4 * 64 / 240))
# display a 7 segmenti
X, Y = q16(292.5, 177.6)
for d in range(4):
    I('\t\t<element name="digit%d" ref="dig"><bounds %s/></element>' % (d, bx(X + d * 12.4, Y, 10.4, 17.4)))
# tasti
for code, x, y, kw, kh, style in KEYS:
    nm = key_elem(kw, kh, style, key_color(code))
    if code == 0x58:
        tag, mask = 'PANEL', 0x01
    else:
        tag, mask = 'ROW%d' % (code >> 3), 1 << (code & 7)
    I('\t\t<element ref="%s" inputtag="%s" inputmask="0x%02x"><bounds %s/></element>' % (nm, tag, mask, bx(x, y, kw, kh)))
# pad 1 e 2 (non collegati: il loro ingresso non e' ancora emulato)
for x in (444.9, 477.6):
    X, Y = q16(x, 239.4)
    nm = key_elem(27.7 * 1.112, 35.7 * 1.112, 'pad')
    I('\t\t<element ref="%s"><bounds %s/></element>' % (nm, bx(X, Y, 27.7 * 1.112, 35.7 * 1.112)))
# LED
for code, x, y, d in LEDS:
    I('\t\t<element name="led_%02x" ref="led_%s"><bounds %s/></element>' % (code, led_color(code), bx(x, y, d, d)))
# manopole
for (cx, cy), slot, _ in KNOBS:
    I('\t\t<element ref="knob" id="kb%d"><bounds %s/></element>' % (slot, bx(cx - KN, cy - KN, 2 * KN, 2 * KN)))
    I('\t\t<element name="knob%d" ref="kptr"><bounds %s/></element>' % (slot, bx(cx - KN, cy - KN, 2 * KN, 2 * KN)))
for (cx, cy), nm, _ in VOLS:
    I('\t\t<element ref="knob" id="%s"><bounds %s/></element>' % (nm, bx(cx - KN, cy - KN, 2 * KN, 2 * KN)))
    I('\t\t<element ref="kptr" id="%s_ptr"><bounds %s/></element>' % (nm, bx(cx - KN, cy - KN, 2 * KN, 2 * KN)))
for n, (cx, cy) in enumerate(ENCODERS):
    I('\t\t<element ref="encoder" id="enc%d"><bounds %s/></element>' % (n, bx(cx - 12.25, cy - 12.25, 24.5, 24.5)))
    I('\t\t<element ref="eptr" id="enc%d_ptr"><bounds %s/></element>' % (n, bx(cx - 12.25, cy - 12.25, 24.5, 24.5)))
I('\t\t<element ref="selector" id="effsel"><bounds %s/></element>' % bx(SEL_C[0] - 7.0, SEL_C[1] - 7.0, 14.0, 14.0))
I('\t\t<element name="effsel" ref="sptr"><bounds %s/></element>' % bx(SEL_C[0] - 7.0, SEL_C[1] - 7.0, 14.0, 14.0))
# zone cliccabili dei nomi del selettore (rettangoli trasparenti, usati dallo script)
w('\t<element name="hit"><rect><color alpha="0"/></rect></element>')
for i, ((px, py), name) in enumerate(SEL_POS):
    wd = len(name) * 2.1 + 3
    x = px - wd if px < SEL_C[0] else px
    I('\t\t<element ref="hit" id="sel%d"><bounds %s/></element>' % (i, bx(x, py - 2.6, wd, 4.4)))
# testo
TEXT_PLUS = 2.0   # scritte 2 punti piu' grandi, meno dove si sovrapporrebbero ad altre scritte
CHAR_W = 0.64     # larghezza media di un carattere / altezza
def text_box(i, size):
    s, x, y, _, align, _ = texts[i]
    wd = max(len(s) * size * CHAR_W, size)
    x0 = {'l': x, 'r': x - wd, 'c': x - wd / 2}[align]
    x0, x1 = max(x0, OX), min(x0 + wd, OX + PW)   # dentro il pannello (la vista non si allarga)
    return x0, y - size * 0.78, x1, y + size * 0.12
# scritte bianche sulle barrette nere e scritte vicine a riquadri o LED: crescono meno
NEAR_ART = {'MUTE', 'SCENE', 'FINGERED', 'FULL TIME', 'OFF', 'PATTERN', 'PATT', 'CHAIN', 'SONG', 'UTILITY',
            'KEY-', 'BOARD', 'ARPEGGIO', 'ON', 'STORE', 'S&H', 'PGM', 'USER', 'AMP', 'FILTER', 'PITCH'}
def plus_of(t):
    if t[5] == 'w' and t[3] < 4.0:
        return 0.8
    if t[0] in NEAR_ART and t[3] < 4.0:
        return 1.0
    return TEXT_PLUS
sizes = [t[3] + plus_of(t) for t in texts]
for _ in range(60):   # riduce a passi le scritte che si toccano, mai sotto la misura originale
    boxes = [text_box(i, sz) for i, sz in enumerate(sizes)]
    hit = set()
    for i in range(len(texts)):
        a = boxes[i]
        for j in range(i + 1, len(texts)):
            b = boxes[j]
            if a[0] < b[2] - 0.2 and b[0] < a[2] - 0.2 and a[1] < b[3] - 0.1 and b[1] < a[3] - 0.1:
                hit.update((i, j))
    hit = [i for i in hit if sizes[i] > texts[i][3]]
    if not hit:
        break
    for i in hit:
        sizes[i] = max(texts[i][3], sizes[i] - 0.25)
# stessa misura per le scritte della stessa riga (stessa misura originale, stessa linea di base)
rows = {}
for i, t in enumerate(texts):
    rows.setdefault((round(t[2], 1), t[3], t[5]), []).append(i)
for i, t in enumerate(texts):   # e delle colonne di nomi allineati a sinistra (LED dei filtri, MIDI...)
    if t[4] == 'l':
        rows.setdefault(('col', round(t[1], 1), t[3], t[5]), []).append(i)
for _ in range(2):
  for idx in rows.values():
      m = min(sizes[i] for i in idx)
      for i in idx:
          sizes[i] = m
for i, (s, x, y, _, align, col) in enumerate(texts):
    x0, y0, x1, _ = text_box(i, sizes[i])
    nm = text_elem(s, align, col)
    I('\t\t<element ref="%s"><bounds %s/></element>' % (nm, bx(x0, y0, x1 - x0, sizes[i] * 1.0)))
print('scritte ridotte per non sovrapporsi:', sum(1 for i, t in enumerate(texts) if sizes[i] < t[3] + TEXT_PLUS), 'su', len(texts))

# marca e modello: nello spazio libero sopra i riquadri, staccati dai comandi, in grassetto (copie spostate)
LOGOS = []   # il modello 0007SR e' disegnato nel pannello (SVG)
for s_, x, y, size, align in LOGOS:
    nm = text_elem(s_, align, 'k')
    wd = len(s_) * size * 0.66
    x0 = x if align == 'l' else x - wd
    for dx in (0, 0.35, 0.7):
        for dy in (0, 0.3):
            I('\t\t<element ref="%s"><bounds %s/></element>' % (nm, bx(x0 + dx, y - size * 0.78 + dy, wd, size)))

# logo "MUSIC PRODUCTION STUDIO / 0007SR" dell'utente (GUI_references/LOGO.png): artwork/rs7000/logo.png, inchiostro
# INK con trasparenza, posizione e proporzioni di GUI_references/pannello_emulatore.png (inchiostro x 1571-1915, y 38-98)
LOGO_PNG = (454.04, 190.28, 86.67, 15.70)   # x, y, larghezza, altezza in punti p.12
w('\t<element name="logo"><image file="logo.png"/></element>')
I('\t\t<element ref="logo"><bounds %s/></element>' % bx(*LOGO_PNG))

# vista principale "Panel": la grafica dell'utente (GUI_references/pannello_emulatoreCP.png, copiata in
# artwork/rs7000/pannello_cp.png; stesse misure dell'istantanea, 4 pixel per punto) come sfondo, con sopra solo le
# parti vive: schermo, display, tasti, LED, manopole, encoder, selettore. Il pannello disegnato dal codice resta
# nella vista "Disegno".
w('\t<element name="pannello_cp"><image file="pannello_cp.png"/></element>')
w('\t<element name="nero"><rect><color red="0.05" green="0.05" blue="0.05"/></rect></element>')
X7, Y7 = q16(290.0, 175.3)
live = [it for it in items[1:] if 'ref="t' not in it and 'ref="logo"' not in it]
w('\t<view name="Panel">')
out.append('\t\t<element ref="pannello_cp"><bounds x="0" y="0" width="%g" height="%g"/></element>' % (L(PW), L(PH)))
out.append('\t\t<element ref="nero"><bounds %s/></element>' % bx(X7 + 0.8, Y7 + 0.8, 51.5 * 1.112 - 1.6, 19.8 * 1.112 - 1.6))
out.extend(live)
w('\t</view>')
w('\t<view name="Disegno">')
out.extend(items)
w('\t</view>')

# vista "Usata": la stessa macchina vissuta (grafica di scripts/make_usata.py): usura sotto i comandi, vetro dell'LCD
# rotto sopra lo schermo, stampa sbiadita e graffi sopra tutto, adesivi. Si sceglie con -view Usata (rs7k.sh usata).
U_FULL = (OX, OY, 1956 / 4.0, 1611 / 4.0)                 # immagini a 4 pixel per punto, come pannello_emulatore.png
U_GLASS = (OX + 40 / 4.0, OY + 260 / 4.0, 820 / 4.0, 385 / 4.0)
for nm in ('sotto', 'vetro', 'sopra', 'adesivi'):
    w('\t<element name="usata_%s"><image file="usata_%s.png"/></element>' % (nm, nm))
used = lambda nm, b_: '\t\t<element ref="usata_%s"><bounds %s/></element>' % (nm, bx(*b_))
assert items[1].lstrip().startswith('<screen')
w('\t<view name="Usata">')
# base: la stessa grafica CircuitPusher della vista Panel (pannello_cp.png) con sopra le sole parti vive
bg_cp = '\t\t<element ref="pannello_cp"><bounds x="0" y="0" width="%g" height="%g"/></element>' % (L(PW), L(PH))
nero7 = '\t\t<element ref="nero"><bounds %s/></element>' % bx(X7 + 0.8, Y7 + 0.8, 51.5 * 1.112 - 1.6, 19.8 * 1.112 - 1.6)
assert live[0].lstrip().startswith('<screen')
out.extend([bg_cp, used('sotto', U_FULL), nero7, live[0], used('vetro', U_GLASS)] + live[1:] +
           [used('sopra', U_FULL), used('adesivi', U_FULL)])
w('\t</view>')
w('''\t<script><![CDATA[
\t\t-- encoder, manopole, selettore e volumi: rotella (patch locale di MAME) o trascinamento verticale
\t\tlocal SVC = 0x1c000010
\t\tfile:set_resolve_tags_callback(function()
\t\t\tlocal space = file.device:subdevice("maincpu").spaces["program"]
\t\t\tlocal encpos = { 0, 0, 0, 0 }
\t\t\tlocal vol = { recvol = 128, mastervol = 255 }
\t\t\tlocal sel = 0
\t\t\tlocal function send(kind, index, value) space:write_u32(SVC, (kind << 24) | (index << 16) | (value & 0xffff)) end
\t\t\tlocal function set_sel(p)
\t\t\t\tp = math.max(0, math.min(7, p))
\t\t\t\tif p ~= sel then sel = p; send(4, 0, p) end
\t\t\tend
\t\t\tlocal function bind(view)
\t\t\tlocal targets = {}
\t\t\tfor n = 0, 3 do
\t\t\t\tlocal ptr = view.items["enc" .. n .. "_ptr"]
\t\t\t\ttargets[#targets + 1] = { item = view.items["enc" .. n], wheel = 120, drag = 4, step = function(s)
\t\t\t\t\tsend(1, n, s)
\t\t\t\t\tencpos[n + 1] = (encpos[n + 1] + s) % 32
\t\t\t\t\tptr:set_state(encpos[n + 1])
\t\t\t\tend }
\t\t\tend
\t\t\tfor s = 0, 31 do
\t\t\t\tlocal it = view.items["kb" .. s]
\t\t\t\tif it then targets[#targets + 1] = { item = it, wheel = 120, drag = 1.0, step = function(st) send(3, s, st * 4) end } end
\t\t\tend
\t\t\tfor name, _ in pairs(vol) do
\t\t\t\tlocal ptr = view.items[name .. "_ptr"]
\t\t\t\tptr:set_state(vol[name])
\t\t\t\ttargets[#targets + 1] = { item = view.items[name], wheel = 120, drag = 1.0, step = function(st)
\t\t\t\t\tvol[name] = math.max(0, math.min(255, vol[name] + st * 4))
\t\t\t\t\tptr:set_state(vol[name])
\t\t\t\t\tif name == "mastervol" then
\t\t\t\t\t\tmanager.machine.sound.volume = (vol[name] == 0) and -96 or 40 * math.log(vol[name] / 255, 10)
\t\t\t\t\tend
\t\t\t\tend }
\t\t\tend
\t\t\ttargets[#targets + 1] = { item = view.items["effsel"], wheel = 120, drag = 10, step = function(st) set_sel(sel + st) end }
\t\t\tlocal function hit(it, x, y)
\t\t\t\tlocal b = it.bounds
\t\t\t\treturn x >= b.x0 and x <= b.x1 and y >= b.y0 and y <= b.y1
\t\t\tend
\t\t\tlocal function find(x, y)
\t\t\t\tfor _, t in ipairs(targets) do if hit(t.item, x, y) then return t end end
\t\t\tend
\t\t\tlocal wacc = {}
\t\t\tview:set_wheel_moved_callback(function(x, y, delta)
\t\t\t\tlocal t = find(x, y)
\t\t\t\tif not t then return end
\t\t\t\twacc[t] = (wacc[t] or 0) + delta
\t\t\t\tlocal steps = wacc[t] // t.wheel
\t\t\t\tif wacc[t] < 0 then steps = -((-wacc[t]) // t.wheel) end
\t\t\t\tif steps ~= 0 then
\t\t\t\t\twacc[t] = wacc[t] - steps * t.wheel
\t\t\t\t\tt.step(-steps)   -- rotella verso di se' = su
\t\t\t\tend
\t\t\tend)
\t\t\tlocal drags = {}
\t\t\tview:set_pointer_updated_callback(function(type, ptr, dev, x, y, btn, pressed, released, clicks)
\t\t\t\tif (pressed & 1) ~= 0 then
\t\t\t\t\tfor i = 0, 7 do
\t\t\t\t\t\tif hit(view.items["sel" .. i], x, y) then set_sel(i); return end
\t\t\t\t\tend
\t\t\t\t\tlocal t = find(x, y)
\t\t\t\t\tif t then drags[ptr] = { t = t, y = y, acc = 0 } end
\t\t\t\telseif (btn & 1) ~= 0 and drags[ptr] then
\t\t\t\t\tlocal d = drags[ptr]
\t\t\t\t\td.acc = d.acc + (d.y - y)
\t\t\t\t\td.y = y
\t\t\t\t\tlocal steps = math.floor(math.abs(d.acc) / d.t.drag)
\t\t\t\t\tif steps > 0 then
\t\t\t\t\t\tif d.acc < 0 then steps = -steps end
\t\t\t\t\t\td.acc = d.acc - steps * d.t.drag
\t\t\t\t\t\td.t.step(steps)
\t\t\t\t\tend
\t\t\t\tend
\t\t\t\tif (released & 1) ~= 0 then drags[ptr] = nil end
\t\t\tend)
\t\t\tview:set_pointer_left_callback(function(type, ptr) drags[ptr] = nil end)
\t\t\tview:set_pointer_aborted_callback(function(type, ptr) drags[ptr] = nil end)
\t\t\tview:set_forget_pointers_callback(function() drags = {} end)
\t\t\tend
\t\t\tfor _, name in ipairs({ "Panel", "Disegno", "Usata" }) do
\t\t\t\tif file.views[name] then bind(file.views[name]) end
\t\t\tend
\t\tend)
\t]]></script>''')
w('</mamelayout>')
dst = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'mame_driver', 'artwork', 'rs7000', 'default.lay')
open(dst, 'w').write('\n'.join(out) + '\n')
print(os.path.normpath(dst), len(out), 'righe')
