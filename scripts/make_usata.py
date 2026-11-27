#!/usr/bin/env python3
"""Genera la grafica della vista "Usata" del pannello MAME: una RS7000 vissuta.

Scrive in mame_driver/artwork/rs7000/ quattro PNG trasparenti, usati da make_layout.py:
  usata_sotto.png    sopra il disegno del pannello, sotto i comandi: vernice consumata dove si appoggiano le mani,
                     sporco ai bordi, ingiallimento della zona del sequencer, alone di caffe'
  usata_vetro.png    sopra lo schermo: vetro dell'LCD incrinato da un colpo, una macchia di cristallo liquido
  usata_sopra.png    sopra tutto: scritte e tasti sbiaditi nella zona delle mani, graffi, polvere, bruciatura
  usata_adesivi.png  adesivi punk / acid tekno in vinile fustellato, tinte piatte a pixel come la grafica di MAME,
                     consumati (disegni originali; l'adesivo tondo giallo porta il robottino di CircuitPusher,
                     GUI_references/circuitpusher-logo.png) e nastro adesivo

Coordinate in pixel dell'immagine del pannello a 4 pixel per punto (come GUI_references/pannello_emulatore.png,
1956 x 1611). Con --anteprima FILE compone tutto su pannello_emulatore.png per controllare il risultato.
Serve Pillow e numpy. Il risultato e' deterministico (seme fisso).
Uso: python3 scripts/make_usata.py [--anteprima FILE]
"""
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1956, 1611
PPT = 4.0                               # pixel per punto
OX, OY = 61.5, 181.0                    # angolo del pannello in punti (make_layout.py)
GLASS = (40, 260, 860, 645)             # riquadro dell'immagine del vetro (pixel)
WINDOW = (163, 362, 747, 543)           # finestra di vetro sopra lo schermo
SCREEN = (167, 377, 733, 528)           # schermo 240 x 64
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
OUT = os.path.join(ROOT, 'mame_driver', 'artwork', 'rs7000')
FONTS = '/System/Library/Fonts/Supplemental/'
rng = np.random.default_rng(7000)


def font(name, size):
    for n in (name, 'Arial Black.ttf', 'Impact.ttf'):
        try:
            return ImageFont.truetype(FONTS + n, size)
        except OSError:
            pass
    return ImageFont.load_default()


def smooth_noise(w, h, scale, octaves=3):
    """rumore morbido 0..1 (somma di rumori sfocati)"""
    acc = np.zeros((h, w))
    amp, tot = 1.0, 0.0
    for o in range(octaves):
        s = max(1, int(scale / (2 ** o)))
        small = rng.random((h // s + 2, w // s + 2))
        img = Image.fromarray((small * 255).astype(np.uint8)).resize((w, h), Image.BICUBIC)
        acc += amp * np.asarray(img, float) / 255
        tot += amp
        amp *= 0.5
    acc /= tot
    return (acc - acc.min()) / (acc.max() - acc.min())


def blob(shape, cx, cy, rx, ry):
    """macchia ellittica morbida 0..1"""
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
    d = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2
    return np.exp(-d * 1.6)


def rgba(color, alpha):
    """immagine RGBA di un colore con alpha 0..1 (array)"""
    a = np.clip(alpha, 0, 1)
    out = np.zeros(a.shape + (4,), np.uint8)
    out[..., :3] = color
    out[..., 3] = (a * 255).round()
    return Image.fromarray(out, 'RGBA')


def over(base, top):
    return Image.alpha_composite(base, top)


# ---------------------------------------------------------------- dove si appoggiano le mani
HANDS = np.zeros((H, W))
for cx, cy, rx, ry, k in [
        (540, 945, 360, 90, 1.0),       # trasporto
        (150, 960, 70, 60, 0.9),        # SHIFT
        (870, 1330, 720, 110, 1.0),     # tasti TRACK
        (860, 1200, 600, 70, 0.7),      # SECTION
        (900, 1520, 820, 110, 0.8),     # dove riposano i polsi
        (450, 690, 330, 80, 0.55),      # encoder 1-4
        (1380, 1000, 190, 140, 0.5),    # sottomodi
        (1730, 1270, 170, 110, 0.75),   # pad
        (680, 1060, 300, 60, 0.45),     # memorie scene/mute
        ]:
    HANDS = np.maximum(HANDS, k * blob(HANDS.shape, cx, cy, rx, ry))
HANDS[SCREEN[1] - 30:SCREEN[3] + 30, SCREEN[0] - 30:SCREEN[2] + 30] = 0   # lo schermo e' sotto il vetro
HANDS = np.asarray(Image.fromarray((HANDS * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(30)), float) / 255

# bordo del pannello: sporco che si accumula vicino ai bordi
yy, xx = np.mgrid[0:H, 0:W]
EDGE = np.exp(-np.minimum.reduce([xx, yy, W - 1 - xx, H - 1 - yy]) / 26.0)


def make_sotto():
    n1, n2 = smooth_noise(W, H, 90), smooth_noise(W, H, 24)
    img = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    # ingiallimento della vernice nella parte del sequencer (meta' bassa) e dove si toccano i comandi
    low = np.clip((yy - 760) / 260, 0, 1)
    img = over(img, rgba((214, 202, 160), (0.10 + 0.22 * HANDS) * low * (0.6 + 0.4 * n1)))
    # sporco generale e ai bordi
    img = over(img, rgba((74, 66, 52), 0.05 + 0.10 * n1 * n2 + 0.45 * EDGE * (0.5 + 0.5 * n2)))
    # vernice consumata: chiazze di plastica scura dove le mani strisciano, e lungo il bordo anteriore
    front = np.exp(-(H - 1 - yy) / 18.0) * (n2 > 0.45)
    worn = ((HANDS * (0.55 + 0.6 * n2)) > 0.78) | (front > 0.3)
    worn = np.asarray(Image.fromarray((worn * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.2)), float) / 255
    img = over(img, rgba((118, 120, 122), worn * 0.85))
    rim = np.asarray(Image.fromarray((worn * 255).astype(np.uint8)).filter(ImageFilter.FIND_EDGES), float) / 255
    img = over(img, rgba((232, 233, 233), rim * 0.5))
    # alone di caffe'
    d = ImageDraw.Draw(img)
    for r, a, wd in ((54, 150, 5), (51, 90, 2), (58, 60, 3)):
        d.ellipse((1395 - r, 1520 - r, 1395 + r, 1520 + r), outline=(104, 64, 28, a), width=wd)
    d.ellipse((1395 - 50, 1520 - 50, 1395 + 50, 1520 + 50), fill=(130, 90, 45, 30))
    return img


def crack_path(x, y, ang, length, step=9, jitter=0.35):
    pts = [(x, y)]
    for _ in range(int(length / step)):
        ang += rng.normal(0, jitter)
        x += math.cos(ang) * step
        y += math.sin(ang) * step
        pts.append((x, y))
    return pts


def make_vetro():
    gx0, gy0, gx1, gy1 = GLASS
    w, h = gx1 - gx0, gy1 - gy0
    s = 3                                               # disegno a risoluzione tripla, poi riduco (bordi lisci)
    img = Image.new('RGBA', (w * s, h * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    P = lambda pts: [((x - gx0) * s, (y - gy0) * s) for x, y in pts]
    ix, iy = 598, 462                                   # punto del colpo, sullo schermo verso destra
    # macchia del cristallo liquido rotto (angolo in alto a destra dello schermo)
    leak = Image.new('L', (w * s, h * s), 0)
    ld = ImageDraw.Draw(leak)
    for _ in range(9):
        cx, cy = rng.uniform(690, 735), rng.uniform(372, 405)
        r = rng.uniform(6, 20)
        ld.ellipse(P([(cx - r, cy - r * 0.8), (cx + r, cy + r * 0.8)]), fill=235)
    leak = leak.filter(ImageFilter.GaussianBlur(4 * s))
    img.paste(Image.new('RGBA', img.size, (18, 20, 34, 255)), (0, 0), leak)
    # crepe a raggiera, con ombra scura e filo chiaro
    rays = []
    for k in range(15):
        ang = 2 * math.pi * k / 15 + rng.normal(0, 0.18)
        rays.append(crack_path(ix, iy, ang, rng.uniform(140, 520)))
        if rng.random() < 0.6:                          # diramazioni
            j = int(rng.integers(3, max(4, len(rays[-1]) - 2)))
            bx, by = rays[-1][j]
            rays.append(crack_path(bx, by, ang + rng.choice([-1, 1]) * rng.uniform(0.4, 0.9), rng.uniform(40, 200)))
    rings = []
    for r in (22, 48, 85, 140):                         # anelli della ragnatela
        a0 = rng.uniform(0, 2 * math.pi)
        for k in range(int(rng.integers(4, 8))):
            a = a0 + k * rng.uniform(0.6, 1.1)
            seg = [(ix + (r + rng.normal(0, 3)) * math.cos(a + t * 0.12), iy + (r + rng.normal(0, 3)) * math.sin(a + t * 0.12))
                   for t in range(int(rng.integers(3, 7)))]
            rings.append(seg)
    for pts in rays + rings:
        d.line(P([(x + 1.2, y + 1.2) for x, y in pts]), fill=(0, 0, 0, 120), width=2 * s, joint='curve')
    for pts in rays + rings:
        d.line(P(pts), fill=(235, 240, 238, 205), width=max(1, int(1.2 * s)), joint='curve')
    # schegge vicino al colpo
    for _ in range(26):
        a, r = rng.uniform(0, 2 * math.pi), rng.uniform(4, 30)
        cx, cy = ix + r * math.cos(a), iy + r * math.sin(a)
        poly = [(cx + rng.uniform(-7, 7), cy + rng.uniform(-7, 7)) for _ in range(3)]
        d.polygon(P(poly), fill=(255, 255, 255, int(rng.integers(40, 120))) if rng.random() < 0.6 else (0, 0, 0, 70))
    d.ellipse(P([(ix - 4, iy - 4), (ix + 4, iy + 4)]), fill=(250, 250, 250, 200))
    img = img.resize((w, h), Image.LANCZOS)
    # solo dentro la finestra di vetro
    mask = Image.new('L', (w, h), 0)
    ImageDraw.Draw(mask).rectangle((WINDOW[0] - gx0, WINDOW[1] - gy0, WINDOW[2] - gx0, WINDOW[3] - gy0), fill=255)
    a = np.asarray(img).copy()
    a[..., 3] = (a[..., 3].astype(float) * np.asarray(mask, float) / 255).astype(np.uint8)
    # riflesso del vetro rotto: velo chiaro leggero
    veil = np.zeros((h, w))
    veil[WINDOW[1] - gy0:WINDOW[3] - gy0, WINDOW[0] - gx0:WINDOW[2] - gx0] = 0.05
    out = Image.alpha_composite(rgba((255, 255, 255), veil), Image.fromarray(a, 'RGBA'))
    return out


def make_sopra():
    n1, n2, n3 = smooth_noise(W, H, 60), smooth_noise(W, H, 14), smooth_noise(W, H, 6, 2)
    # scritte e tasti sbiaditi nella zona delle mani: velo chiaro a chiazze (consuma la stampa)
    fade = HANDS * np.clip(n1 * 1.3 - 0.15, 0, 1) * (0.55 + 0.45 * n2)
    img = rgba((226, 226, 220), np.clip(fade * 0.62, 0, 0.6))
    # puntini di stampa portati via del tutto
    img = over(img, rgba((205, 207, 205), ((n3 > 0.78) & (HANDS > 0.45)) * 0.35 * HANDS))
    d = ImageDraw.Draw(img)
    # graffi: chiari (vernice incisa) e scuri (sporco nel solco), soprattutto in basso
    for _ in range(150):
        x, y = rng.uniform(0, W), rng.uniform(250, H) if rng.random() < 0.8 else rng.uniform(0, H)
        if SCREEN[0] - 20 < x < SCREEN[2] + 20 and SCREEN[1] - 20 < y < SCREEN[3] + 20:
            continue
        ang, ln = rng.normal(0.15, 0.6), rng.uniform(15, 140)
        pts = crack_path(x, y, ang, ln, step=6, jitter=0.04)
        light = rng.random() < 0.65
        d.line(pts, fill=(245, 245, 242, int(rng.integers(60, 150))) if light else (40, 38, 34, int(rng.integers(40, 90))),
               width=1 if rng.random() < 0.85 else 2)
    # polvere
    for _ in range(1400):
        x, y, r = rng.uniform(0, W), rng.uniform(0, H), rng.uniform(0.4, 1.6)
        c = (250, 248, 240, int(rng.integers(40, 140))) if rng.random() < 0.6 else (60, 55, 45, int(rng.integers(40, 110)))
        d.ellipse((x - r, y - r, x + r, y + r), fill=c)
    # bruciatura di sigaretta sul bordo destro
    bx, by = 1912, 1468
    for r, c in ((16, (90, 70, 40, 70)), (10, (60, 40, 20, 150)), (6, (25, 18, 10, 220))):
        d.ellipse((bx - r * 1.5, by - r, bx + r * 1.5, by + r), fill=c)
    img = img.filter(ImageFilter.GaussianBlur(0.4))
    return img


# ---------------------------------------------------------------- adesivi
def wear(st, fade=0.25, scuff=0.12, seed_scale=18):
    """consuma un adesivo: colori sbiaditi, graffi che mostrano la carta bianca, sporco"""
    a = np.asarray(st, float)
    h, w = a.shape[:2]
    gray = a[..., :3].mean(2, keepdims=True)
    a[..., :3] = a[..., :3] * (1 - fade * 0.6) + gray * fade * 0.6           # meno saturo
    a[..., :3] = a[..., :3] * (1 - fade * 0.4) + 235 * fade * 0.4            # piu' chiaro
    n = smooth_noise(w, h, seed_scale, 2)
    nf = smooth_noise(w, h, 4, 1)
    sc = (n * 0.7 + nf * 0.3) > (1 - scuff)
    a[sc, :3] = a[sc, :3] * 0.25 + np.array([232, 230, 222]) * 0.75
    dirt = smooth_noise(w, h, 30, 2)
    a[..., :3] *= (0.86 + 0.14 * dirt)[..., None]
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), 'RGBA')


# colori della grafica del pannello (make_layout.py): gli adesivi usano solo questi, a tinte piatte
PALETTE = [(20, 20, 20), (242, 240, 232), (207, 209, 211), (150, 154, 160), (255, 41, 20), (255, 128, 20),
           (255, 224, 38), (51, 255, 64), (250, 214, 28), (200, 16, 22), (255, 118, 18), (110, 248, 60),
           (255, 120, 170), (40, 60, 190), (252, 206, 0)]
PIX = 3   # lato del "pixel" degli adesivi, in pixel dell'immagine (come le scritte e i LED disegnati da MAME)


def flat(st):
    """tinte piatte della palette e bordi a pixel: niente sfumature fotografiche"""
    a = np.asarray(st.convert('RGBA'), float)
    h, w = a.shape[:2]
    pal = np.array(PALETTE, float)
    d = ((a[..., None, :3] - pal[None, None]) ** 2).sum(-1)
    a[..., :3] = pal[d.argmin(-1)]
    im = Image.fromarray(a.astype(np.uint8), 'RGBA')
    small = im.resize((max(1, w // PIX), max(1, h // PIX)), Image.BOX)
    al = np.asarray(small.getchannel('A'))
    small.putalpha(Image.fromarray(np.where(al > 110, 255, 0).astype(np.uint8)))
    return small.resize((w, h), Image.NEAREST)


def die_cut(st, m=7):
    """bordo bianco del vinile fustellato attorno alla grafica"""
    w, h = st.size
    big = Image.new('RGBA', (w + 2 * m, h + 2 * m), (0, 0, 0, 0))
    a = st.getchannel('A')
    grow = Image.new('L', big.size, 0)
    grow.paste(a, (m, m))
    grow = grow.filter(ImageFilter.MaxFilter(2 * m + 1)).point(lambda v: 255 if v > 0 else 0)
    paper = Image.new('RGBA', big.size, (242, 240, 232, 255))
    paper.putalpha(grow)
    big.alpha_composite(paper)
    big.alpha_composite(st, (m, m))
    return big


def lived(st, fade=0.25, scuff=0.12):
    """usura credibile: bordi consumati e sporchi, inchiostro che se ne va dove si strofina, graffi che
    attraversano tutto l'adesivo, crepe del vinile, lucido residuo"""
    a = np.asarray(st, float)
    h, w = a.shape[:2]
    al = a[..., 3] / 255
    inside = np.asarray(Image.fromarray((al * 255).astype(np.uint8)).filter(ImageFilter.MinFilter(9)), float) / 255
    rim = np.clip(al - inside, 0, 1)                                       # fascia lungo il bordo
    rub = smooth_noise(w, h, 22, 3)
    # sbiadito (sole) e inchiostro consumato a chiazze, di piu' sul bordo
    a[..., :3] = a[..., :3] * (1 - fade * 0.5) + 238 * fade * 0.5
    gone = (rub * 0.8 + rim * 0.3) > (1.08 - scuff)
    a[gone, :3] = a[gone, :3] * 0.35 + np.array([236, 233, 224]) * 0.65
    # sporco: grigio caldo che si accumula sul bordo e a chiazze
    dirt = smooth_noise(w, h, 35, 2)
    k = np.clip(rim * 0.55 + (dirt - 0.6) * 0.5, 0, 0.45)[..., None]
    a[..., :3] = a[..., :3] * (1 - k) + np.array([92, 86, 74]) * k
    # bordo sbrecciato: qualche pixel del contorno mancante
    chip = (smooth_noise(w, h, 7, 1) > 0.9) & (rim > 0.5)
    a[chip, 3] = 0
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), 'RGBA')
    d = ImageDraw.Draw(im)
    for _ in range(int(3 + 10 * scuff)):                                  # graffi lunghi e sottili
        x0, y0 = rng.uniform(0, w), rng.uniform(0, h)
        ang = rng.uniform(-0.6, 0.6) + (0 if rng.random() < 0.6 else math.pi / 2)
        ln = rng.uniform(0.3, 0.9) * max(w, h)
        d.line([(x0, y0), (x0 + ln * math.cos(ang), y0 + ln * math.sin(ang))], fill=(240, 238, 230, 105), width=1)
    for _ in range(1):                                                    # una crepa del vinile, a zig-zag
        x, y = rng.uniform(0.2, 0.8) * w, rng.uniform(0.2, 0.8) * h
        pts = [(x, y)]
        for _ in range(6):
            x += rng.uniform(-9, 9); y += rng.uniform(-9, 9); pts.append((x, y))
        d.line(pts, fill=(70, 66, 58, 70), width=1)
    # lucido: una banda chiara diagonale appena visibile
    yy_, xx_ = np.mgrid[0:h, 0:w]
    band = np.exp(-(((xx_ + yy_ * 0.6) / max(w, h) - 0.35) / 0.07) ** 2) * 0.16
    g = np.asarray(im, float)
    g[..., :3] = g[..., :3] * (1 - band[..., None]) + 255 * band[..., None]
    g[..., 3] = np.asarray(im.getchannel('A'))
    return Image.fromarray(np.clip(g, 0, 255).astype(np.uint8), 'RGBA')


def vinyl(st, fade=0.25, scuff=0.12, border=True):
    """adesivo finito: tinte piatte a pixel, bordo bianco, usura"""
    st = flat(st)
    if border:
        st = die_cut(st)
    return lived(st, fade, scuff)


def peel(st, corner=1, size=0.22):
    """angolo che si stacca: l'angolo diventa il retro bianco della carta, con un'ombra"""
    w, h = st.size
    s = int(min(w, h) * size)
    x, y = [(0, 0), (w, 0), (w, h), (0, h)][corner]
    sx, sy = (1 if x == 0 else -1), (1 if y == 0 else -1)
    tri = [(x, y), (x + sx * s, y), (x, y + sy * s)]
    st = st.copy()
    m = Image.new('L', st.size, 0)
    ImageDraw.Draw(m).polygon(tri, fill=255)
    st.putalpha(Image.fromarray(np.minimum(np.asarray(st.getchannel('A')), 255 - np.asarray(m)).astype(np.uint8)))
    d = ImageDraw.Draw(st)
    flap = [(x + sx * s, y), (x, y + sy * s), (x + sx * s * 0.95, y + sy * s * 0.95)]
    d.polygon([(px + sx * 3, py + sy * 3) for px, py in flap], fill=(0, 0, 0, 60))
    d.polygon(flap, fill=(242, 240, 232, 255))
    return st


def place(canvas, st, cx, cy, ang):
    st = st.rotate(ang, Image.BICUBIC, expand=True)
    sh = Image.new('RGBA', st.size, (0, 0, 0, 0))
    sh.putalpha(st.getchannel('A').point(lambda v: v * 0.30).filter(ImageFilter.GaussianBlur(1)))
    x, y = int(cx - st.size[0] / 2), int(cy - st.size[1] / 2)
    canvas.alpha_composite(sh, (x + 2, y + 2))
    canvas.alpha_composite(st, (x, y))


def round_mask(w, h, r):
    m = Image.new('L', (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), r, fill=255)
    return m


def st_smiley(r=62):
    """adesivo tondo giallo con il robottino sorridente di CircuitPusher (GUI_references/circuitpusher-logo.png,
    reso da circuitpusher-logo.pdf dell'utente)"""
    s_ = 4
    R = r * s_
    im = Image.new('RGBA', (2 * R + 8, 2 * R + 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((4, 4, 2 * R + 4, 2 * R + 4), fill=(250, 214, 28, 255), outline=(20, 20, 20, 255), width=3 * s_)
    logo = Image.open(os.path.join(ROOT, 'GUI_references', 'circuitpusher-logo.png')).convert('RGBA')
    logo = logo.crop(logo.getbbox())
    k = 1.62 * R / max(logo.size)
    logo = logo.resize((int(logo.size[0] * k), int(logo.size[1] * k)), Image.LANCZOS)
    # le parti bianche del logo (faccia, finestrelle) diventano carta, il nero resta inchiostro
    la = np.asarray(logo, float)
    paper = np.zeros_like(la)
    paper[..., :3] = (242, 240, 232)
    paper[..., 3] = 255
    face = Image.fromarray(paper.astype(np.uint8), 'RGBA')
    fill_mask = logo.getchannel('A').filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.MinFilter(9))
    holder = Image.new('RGBA', logo.size, (0, 0, 0, 0))
    holder.paste(face, (0, 0), fill_mask)
    holder.alpha_composite(logo)
    im.alpha_composite(holder, ((im.size[0] - logo.size[0]) // 2, (im.size[1] - logo.size[1]) // 2 + 2 * s_))
    im = im.resize((im.size[0] // s_, im.size[1] // s_), Image.LANCZOS)
    return vinyl(im, 0.28, 0.16)


def st_hazard(w=300, h=84, text='FREE TEKNO'):
    im = Image.new('RGBA', (w, h), (252, 206, 0, 255))
    d = ImageDraw.Draw(im)
    for k in range(-h, w + h, 28):
        d.polygon([(k, 0), (k + 14, 0), (k + 14 - h, h), (k - h, h)], fill=(18, 18, 18, 255))
    d.rectangle((16, 13, w - 17, h - 14), fill=(18, 18, 18, 255))
    f = font('Impact.ttf', 44)
    tw = d.textlength(text, font=f)
    d.text(((w - tw) / 2, h / 2 - 27), text, font=f, fill=(252, 206, 0, 255))
    im.putalpha(round_mask(w, h, 6))
    return peel(vinyl(im, 0.32, 0.14), corner=1)


def st_acid(w=236, h=96):
    im = Image.new('RGBA', (w, h), (110, 248, 60, 255))
    d = ImageDraw.Draw(im)
    f = font('Arial Black.ttf', 64)
    d.text((14, 2), 'ACID', font=f, fill=(12, 12, 12, 255))
    f2 = font('Courier New Bold.ttf', 15)
    d.text((16, 73), 'SQUELCH ALL NITE', font=f2, fill=(12, 12, 12, 255))
    im.putalpha(round_mask(w, h, 10))
    return vinyl(im, 0.35, 0.2)


def st_anarchy(r=48):
    s = 4
    R = r * s
    im = Image.new('RGBA', (2 * R + 8, 2 * R + 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = R + 4
    d.ellipse((4, 4, 2 * R + 4, 2 * R + 4), fill=(238, 236, 228, 255))
    d.ellipse((c - 0.78 * R, c - 0.78 * R, c + 0.78 * R, c + 0.78 * R), outline=(200, 16, 22, 255), width=int(0.12 * R))
    red = (200, 16, 22, 255)
    lw = int(0.13 * R)
    d.line([(c - 0.62 * R, c + 0.86 * R), (c, c - 0.95 * R), (c + 0.62 * R, c + 0.86 * R)], fill=red, width=lw, joint='curve')
    d.line([(c - 0.98 * R, c + 0.22 * R), (c + 0.98 * R, c + 0.22 * R)], fill=red, width=int(0.11 * R))
    im = im.resize((im.size[0] // s, im.size[1] // s), Image.LANCZOS)
    return vinyl(im, 0.28, 0.18)


def st_diy():
    letters = ['D', '.', 'I', '.', 'Y', '.']
    styles = [((20, 20, 20), (240, 240, 235), 'Impact.ttf'), ((240, 240, 235), (200, 20, 30), 'Arial Black.ttf'),
              ((20, 20, 20), (250, 210, 0), 'Rockwell.ttc'), ((240, 240, 235), (20, 20, 20), 'Futura.ttc'),
              ((20, 20, 20), (255, 120, 170), 'Courier New Bold.ttf'), ((240, 240, 235), (40, 60, 190), 'Impact.ttf')]
    im = Image.new('RGBA', (196, 66), (236, 234, 226, 255))
    x = 8
    for ch, (fg, bg, fn) in zip(letters, styles):
        f = font(fn, 40 if ch != '.' else 34)
        tile = Image.new('RGBA', (34 if ch != '.' else 18, 46), bg + (255,))
        td = ImageDraw.Draw(tile)
        tw = td.textlength(ch, font=f)
        td.text(((tile.size[0] - tw) / 2, -2), ch, font=f, fill=fg + (255,))
        tile = tile.rotate(rng.uniform(-9, 9), Image.BICUBIC, expand=True)
        im.alpha_composite(tile, (x, int(rng.uniform(2, 14))))
        x += tile.size[0] - 4
    return peel(vinyl(im, 0.22, 0.12), corner=3, size=0.28)


def st_303(r=34):
    s = 4
    R = r * s
    im = Image.new('RGBA', (2 * R + 8, 2 * R + 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = R + 4
    d.ellipse((4, 4, 2 * R + 4, 2 * R + 4), fill=(255, 118, 18, 255))
    f = font('Impact.ttf', int(0.95 * R))
    tw = d.textlength('303', font=f)
    d.text((c - tw / 2, c - 0.62 * R), '303', font=f, fill=(16, 16, 16, 255))
    im = im.resize((im.size[0] // s, im.size[1] // s), Image.LANCZOS)
    return vinyl(im, 0.3, 0.12)


def st_residue(w=150, h=60):
    """resto di un vecchio adesivo strappato: carta bianca a brandelli"""
    n = smooth_noise(w, h, 10, 3)
    yy_, xx_ = np.mgrid[0:h, 0:w]
    edge = np.minimum.reduce([xx_, yy_, w - 1 - xx_, h - 1 - yy_]) / 14
    a = np.clip((n * 1.4 - 0.35) * np.clip(edge, 0, 1) * 1.8, 0, 0.9)
    im = rgba((236, 232, 220), a)
    d = ImageDraw.Draw(im)
    d.text((20, 18), 'S0UND', font=font('Impact.ttf', 24), fill=(30, 30, 30, 60))
    return im


def st_tape(w=170, h=40):
    im = Image.new('RGBA', (w, h), (148, 150, 146, 236))
    d = ImageDraw.Draw(im)
    for y in range(0, h, 3):
        d.line([(0, y), (w, y)], fill=(160, 162, 158, 90))
    a = np.asarray(im).copy()
    for x0 in (0, w - 1):                                       # bordi strappati a zig-zag
        for y in range(h):
            cut = int(abs(math.sin(y * 1.7)) * 5 + rng.uniform(0, 3))
            if x0 == 0:
                a[y, :cut, 3] = 0
            else:
                a[y, w - cut:, 3] = 0
    return wear(Image.fromarray(a, 'RGBA'), 0.1, 0.08)


def make_adesivi():
    img = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    place(img, st_residue(), 470, 1515, 3)
    place(img, st_hazard(), 760, 1518, -4)
    place(img, st_acid(), 1150, 1505, 7)
    place(img, st_smiley(), 1665, 1488, -12)
    place(img, st_anarchy(), 930, 808, -10)
    place(img, st_diy(), 925, 38, -3)
    place(img, st_303(), 797, 588, 14)
    place(img, st_tape(), 112, 318, -38)                      # nastro sull'angolo del vetro rotto
    return img


def main():
    os.makedirs(OUT, exist_ok=True)
    # nella vista Usata il robottino stampato in basso a destra (pannello_cp.png, pixel 1745-1854 x 1417-1570)
    # e' coperto col colore del pannello: c'e' gia' l'adesivo col robottino accanto
    patch = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(patch).rectangle((1738, 1410, 1862, 1577), fill=(194, 197, 199, 255))
    parts = {'usata_sotto.png': over(patch, make_sotto()), 'usata_vetro.png': make_vetro(),
             'usata_sopra.png': make_sopra(), 'usata_adesivi.png': make_adesivi()}
    for name, im in parts.items():
        im.save(os.path.join(OUT, name), optimize=True)
        print(name, im.size)
    if '--anteprima' in sys.argv:
        dst = sys.argv[sys.argv.index('--anteprima') + 1]
        base = Image.open(os.path.join(ROOT, 'GUI_references', 'pannello_emulatore.png')).convert('RGBA')
        base = base.resize((W, H))
        base = over(base, parts['usata_sotto.png'])
        base.alpha_composite(parts['usata_vetro.png'], (GLASS[0], GLASS[1]))
        base = over(base, parts['usata_sopra.png'])
        base = over(base, parts['usata_adesivi.png'])
        base.convert('RGB').save(dst)
        print('anteprima', dst)


# posizione delle immagini nel layout, in punti (per make_layout.py)
def bounds_pt():
    full = (OX, OY, W / PPT, H / PPT)
    glass = (OX + GLASS[0] / PPT, OY + GLASS[1] / PPT, (GLASS[2] - GLASS[0]) / PPT, (GLASS[3] - GLASS[1]) / PPT)
    return full, glass


if __name__ == '__main__':
    main()
