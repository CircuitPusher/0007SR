#!/usr/bin/env python3
"""Cerca su Freesound (API, solo CC0) candidati per le drum voice mute. Solo metadati: non scarica audio.
La chiave sta in ~/.config/rs7k/freesound.key (fuori dal repository) e va nell'intestazione, mai nell'URL.
Termini API: uso non commerciale, 60 richieste/minuto, 2000/giorno.

  python3 -I scripts/freesound_search.py [OUT.json]
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# (ricerca, durata minima, massima in secondi: stime, nomi RS7000 coperti). I "reverse" si ricavano dal suono base.
Q = []
def q(text, lo, hi, *names):
    Q.append((text, lo, hi, list(names)))

q('alarm', .3, 4, 'Alarm', 'AlarmDwn', 'RevAlarm')
q('bubble', .05, 2, 'AnBubble', 'Synth Bubble H', 'Synth Bubble L')
q('motorcycle pass', 1, 8, 'Bikers')
q('car passing', .5, 6, 'CarElgn', 'RvCarElg')
q('tire squeal', .3, 5, 'CarTSqel')
q('car crash', .5, 6, 'RvCarCrs')
q('synth stab', .1, 2, 'Cold Stab H', 'Cold Stab L', 'Stab Hard H', 'Stab Hard L', 'Stab Giant H', 'Stab Giant L')
q('organ stab', .1, 2, 'Stab Organ H', 'Stab Organ L')
q('police siren', .5, 8, 'Cops', 'Police')
q('siren', .5, 8, 'Siren')
q('dentist drill', .3, 6, 'Dentist')
q('didgeridoo short', .1, 4, 'Digeridoo 2')
q('digging shovel', .2, 5, 'Digger')
q('door squeak', .3, 5, 'DoorSgek')
q('door slam', .2, 3, 'RvDoorSI')
q('footsteps single', .05, 2, 'Feet 1', 'Feet 2', 'Reverse Feet 1', 'Reverse Feet 2')
q('game over 8bit', .3, 5, 'GameOver')
q('glass noise', .1, 3, 'GlasNoiz', 'Glass Noise', 'Glass Noise H', 'Glass Noise L', 'RvGlasNz')
q('computer beeps', .2, 4, 'FunnyCPU', 'Sonr&CPU')
q('sonar ping', .2, 5, 'Sonar H', 'Sonar L')
q('metal hit synth', .05, 2, 'FX Metal', 'Metal Analog', 'Metal Analog H', 'Metal Analog L', 'SynMetal',
  'Reverse FX Metal', 'RvSyMetl')
q('metallic noise', .05, 2, 'Metal Noise 1', 'Metal Noise 1 H', 'Metal Noise 1 L', 'Metal Noise 2', 'Metal Noise 2 H',
  'Metal Noise 2 L', 'MetalNz1', 'MetalNz2', 'Reverse Metal Noise 2', 'RvMtINz1', 'RvMtINz2')
q('synth blip', .02, 1, 'Hi Blip', 'Synth Click', 'Reverse Hi Blip')
q('orchestra hit', .1, 3, 'Hit Orchestra')
q('brass hit', .1, 3, 'Hit Brass 1', 'Hit Brass 2', 'Hit Brass 3')
q('electric piano chord', .1, 3, 'Hit EP H', 'Hit EP L')
q('guitar hit', .1, 3, 'Hit Guitar')
q('hammer hit', .05, 2, 'Hammer', 'Hit Hammer')
q('hitchhiker', .3, 6, 'Hitchhik')
q('handrail hit', .1, 4, 'Hndrail1', 'Hndrail2')
q('noise fx synth', .1, 4, 'Noise FX', 'EleNoiz', 'FEG Noiz', 'FIngNoiz')
q('impact pan', .2, 5, 'PanImpct')
q('ping pong ball', .05, 3, 'Pingpong')
q('propeller', .5, 8, 'Propelr1', 'Propelr2')
q('ricochet rebound', .1, 3, 'Rebound', 'RvRebond')
q('shooting star', .3, 6, 'ShotStar')
q('sword', .1, 3, 'Sword')
q('water stream', 1, 8, 'Stream')
q('tape rewind', .3, 5, 'Tape Rewind', 'TapeRwnd', 'Rv TapeRw')
q('telephone ring', .3, 6, 'Telephone FX')
q('tibetan bowl', .5, 10, 'Tibet')
q('turntable', .2, 6, 'Turn Tabl')
q('bird tweet', .1, 3, 'Tweet 1')
q('wind chime', .5, 10, 'Wind Chime FX')
q('whirlpool', .5, 8, 'Whirlpol')
q('laser zap', .05, 2, 'Zap Gun', 'RevZap1', 'RevZap2')
q('zoom synth', .1, 3, 'Zoom H', 'Zoom L', 'RevZoom')
q('synth tom', .05, 1.5, 'RevSyTm1', 'RevSyTm2', 'RvindsTm')
q('hi-q percussion', .02, 1, 'RevHiQ1', 'RevHiQ2')
q('explosion bomb', .3, 6, 'RevBomb')
q('bells tree', .5, 8, 'RvBelTre')
q('noise burst', .05, 2, 'RvBrstNz')
q('gunshot', .1, 3, 'RvGunsht')
q('sci-fi gun', .05, 2, 'RvSFXGn1', 'RvSFXGn2')
q('thunder', 1, 10, 'RvThundr')
q('cloth rip', .1, 3, 'RvRipper')
q('vibraslap', .2, 3, 'RvSyVibr')
q('vinyl scratch', .05, 2, 'Scratch 1', 'Scratch1', 'Scratch 3 B', 'Scratch 3 F', 'Scratch 4 B', 'Scratch Spin',
  'ScrchDrA', 'ScrchDrB', 'ScrchDrC', 'ScrchDrD', 'ScrchDrE', 'ScrchDrF', 'ScrchDwn', 'Scrtch2A', 'Scrtch2B',
  'Scrtch2C', 'Scrtch2D', 'Scrtch2E', 'Scrtch2F', 'RvScrDwn')
q('scratch drum snare', .05, 2, 'Scratch SD B')
q('vinyl stop', .2, 4, 'Scratch Stop 1', 'Scratch Stop 2', 'Reverse Scratch Stop 1', 'Reverse Scratch Stop 2')
q('vocal scratch', .05, 2, 'Scratch Vox 1 B', 'Scratch Vox 1 F', 'Scratch Vox 2 B', 'Scratch Vox 2 F',
  'ScrchVxA', 'ScrchVxB', 'ScrchVxC', 'ScrchVxD')
q('go shout', .1, 2, 'Vox Go!', 'Reverse Vox Go!', 'RvVoxGo!')
q('vocal woah', .1, 2, 'Vox Whoa!', 'VoxWhoa!', 'Reverse Vox Whoa!', 'RvVxWhoa')
q('vocal yo', .1, 2, 'Vox Yo!', 'RvVox Yo!')
q('vocal ah', .1, 3, 'Vox Ahhh!', 'VoxAhhh!')
q('vocal huh', .05, 1.5, 'Vox Huh!', 'RvVxHuh!')
q('vocal buh', .05, 1.5, 'Vox Buh!', 'Vox Buh! 1', 'Vox Buh! 2', 'Vox Buh! 3', 'Reverse Vox Buh!', 'RvVxBuh!')
q('vocal muh', .05, 1.5, 'Vox Muh!', 'Reverse Vox Muh!', 'RvVxMuh!')
q('vocal tah', .05, 1.5, 'Vox Tah!', 'RvVxTah!')
q('vocal hit', .05, 2, 'Vox Hit', 'Reverse Vox Hit', 'RvVoxHit')
q('beatbox drum', .05, 2, 'Vox Drum 1', 'Vox Drum 1 H', 'Vox Drum 1 L', 'Vox Drum 2', 'VoxDrum1', 'VoxDrum2',
  'RvVxDrm2')
q('choir stab', .3, 5, 'Vox Pad H', 'Vox Pad L')


def search(token, text, lo, hi):
    p = urllib.parse.urlencode({'query': text, 'page_size': 5,
                                'filter': 'license:"Creative Commons 0" duration:[%s TO %s]' % (lo, hi),
                                'fields': 'id,name,username,license,duration,type,url,previews'})
    r = urllib.request.Request('https://freesound.org/apiv2/search/?' + p,
                               headers={'Authorization': 'Token ' + token, 'User-Agent': 'sample-search/1.0'})
    with urllib.request.urlopen(r, timeout=30) as f:
        return json.load(f)


def main():
    with open(os.path.expanduser('~/.config/rs7k/freesound.key')) as f:
        keys = [l.strip() for l in f if re.fullmatch(r'[A-Za-z0-9]{40}', l.strip())]
    if len(keys) != 1:
        sys.exit('nel file della chiave serve una sola riga di 40 caratteri')
    muted = open(os.path.join(ROOT, 'vrom', 'drum_muti.md')).read()
    muted = {l[2:].strip() for l in muted.split('\n') if l.startswith('- ')}
    covered = [n for x in Q for n in x[3]]
    unknown = set(covered) - muted
    if unknown or len(covered) != len(set(covered)):
        sys.exit('nomi non in lista o ripetuti: %s' % sorted(unknown))
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'vrom', 'freesound_candidati.json')
    res = []
    for text, lo, hi, names in Q:
        try:
            d = search(keys[0], text, lo, hi)
        except urllib.error.HTTPError as e:
            sys.exit('errore HTTP %d su "%s": %s' % (e.code, text, e.read()[:200]))
        res.append({'query': text, 'duration': [lo, hi], 'names': names, 'count': d['count'], 'results': d['results']})
        time.sleep(1.2)
    json.dump({'searches': res, 'skipped': sorted(muted - set(covered))}, open(out, 'w'), indent=1)
    print('ricerche %d, nomi coperti %d, non cercati %d' % (len(res), len(covered), len(muted - set(covered))))
    for r in res:
        print('%-22s %5d | %s' % (r['query'], r['count'], ' ; '.join('%s (%.1fs)' % (x['name'][:32], x['duration']) for x in r['results'][:3])))
    print('NON CERCATI:', ', '.join(sorted(muted - set(covered))))


main()
