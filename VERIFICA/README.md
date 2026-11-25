# Verifica del prototipo sul manuale, parte per parte

Il manuale utente (Owner's Manual, `Manuals/RS7000_user_manual.pdf`, pagine stampate = pagine del PDF) diviso
nelle parti della parte Reference (indice p.10-11). Per ogni parte un file con: cosa dice il manuale, cosa fa il
firmware (SPEC), cosa fa il prototipo, differenze e cosa resta. Regola: CLAUDE.md, "il prototipo funziona come il
manuale"; se manuale e firmware divergono vale il firmware e la differenza si annota.

Stato: **verificata** = file scritto e differenze corrette o elencate; **da fare** = non ancora confrontata.

| Parte | Pagine | File | Stato |
|---|---|---|---|
| Cap. 1 Basic: System Overview, struttura, operazioni di base | 52-68 | | da fare (albero delle funzioni gia' in MANUALI.md 10) |
| Cap. 2.1 Pattern Playback | 72-74 | | da fare |
| Cap. 2.2 Patch | 75-76 | | da fare |
| **Cap. 2.3 Phrase Recording** | **77-84** | [P2-03_phrase_recording.md](P2-03_phrase_recording.md) | **verificata** (manca il count-in, parte Utility) |
| Cap. 2.4 Groove | 85-86 | | da fare |
| Cap. 2.5 Play Effects | 87-89 | | da fare |
| Cap. 2.6 MIDI Delay | 90-92 | | da fare |
| Cap. 2.7 Mixer | 93-96 | | da fare |
| Cap. 2.8 Voice Edit | 97-103 | | da fare (ND) |
| Cap. 2.9 Effect | 104-106 | | da fare (ND) |
| Cap. 2.10 Setup (Arpeggio, knob) | 107-110 | | da fare |
| Cap. 2.11 Master EQ / Effect | 111-113 | | da fare (ND) |
| Cap. 2.12-13 Save / Load | 114-132 | | da fare |
| Cap. 2.14 Pattern Jobs | 133-153 | | da fare (ND) |
| Cap. 2.15 Phrase Edit | 154-156 | | da fare |
| Cap. 3 Pattern Chain | 157-178 | | da fare |
| Cap. 4 Song | 179-226 | | da fare |
| Cap. 5 Sampling | 227-253 | | fuori dal motore sequencer |
| Cap. 6 Utility | 255-262 | | da fare |
| Cap. 7 MIDI, appendice MIDI Data Format | 263-270, 325-333 | | da fare |
