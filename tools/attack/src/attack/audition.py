"""Audition WAVs: the reference, the current model and the recommended model, loudness-matched.

    uv run --project tools/attack python -m attack.audition phrase-midi
    (writes cache/attack/midi/phrase10.mid)
    (render that MIDI with tools/swam/render.py to cache/attack/swam_phrase10.wav)
    uv run --project tools/attack python -m attack.audition write

Writes cache/attack/audition/{swam,current,recommended}/ with matching names:
note_kKK_vVV.wav (8 notes x 2 velocities, cut from cache/attack/swam_grid.wav) and phrase10.wav
(first 10 s of corpus/takes/2026-11-12_s_take1_a.mid, all three cut to 11.5 s). Every file is set
to -20 LUFS, then the set of three is scaled down together if any peak would exceed -1 dBFS (so
a set can sit below -20 LUFS; the three in a set stay matched).

The Python string cannot do legato or bends: the model phrase is each note plucked separately and
damped (60 ms) at its note-off; pitch bend and pedal are ignored. The reference phrase plays the
full MIDI, bends included.
"""

from __future__ import annotations

import json
import sys
from multiprocessing import Pool
from pathlib import Path

import mido
import numpy as np
import pyloudnorm as pyln
import soundfile as sf

from attack import analyse as A
from attack import synth

OUT = Path("cache/attack/audition")
TAKE = Path("corpus/takes/2026-11-12_s_take1_a.mid")
PHRASE_MIDI = Path("cache/attack/midi/phrase10.mid")
PHRASE_REF = Path("cache/attack/swam_phrase10.wav")
KEYS = [40, 46, 49, 52, 55, 61, 64, 70]
VELS = [60, 120]
NOTE_S = 2.3
CUT_S = 10.0
RECOMMENDED = dict(kind="stick", load=0.1, rel=0.002, T60hf=0.3, bodyQ=2.0, EA=500000.0, burst=1.0)
FIRST_ROUND = dict(
    load_v=[0.002, 0.0004], rel=0.0005, T60hf=0.3, shelf=18.0, pos_m=0.3, EA=350000.0
)
CURRENT: dict = {}


def phrase_midi() -> None:
    src = mido.MidiFile(TAKE)
    out = mido.MidiFile(ticks_per_beat=src.ticks_per_beat)
    tr = mido.MidiTrack()
    out.tracks.append(tr)
    tempo = 500000
    t_s, held, pending = 0.0, set(), 0
    for msg in mido.merge_tracks(src.tracks):
        dt = mido.tick2second(msg.time, src.ticks_per_beat, tempo)
        if t_s + dt > CUT_S:
            break
        t_s += dt
        if msg.type == "set_tempo":
            tempo = msg.tempo
        if msg.type == "end_of_track":
            pending += msg.time
            continue
        tr.append(msg.copy(time=msg.time + pending))
        pending = 0
        if msg.type == "note_on" and msg.velocity > 0:
            held.add((msg.channel, msg.note))
        elif msg.type in ("note_on", "note_off"):
            held.discard((msg.channel, msg.note))
    gap = int(mido.second2tick(CUT_S - t_s, src.ticks_per_beat, tempo))
    for i, (ch, nt) in enumerate(sorted(held)):
        tr.append(
            mido.Message("note_off", channel=ch, note=nt, velocity=0, time=gap if i == 0 else 0)
        )
    tr.append(
        mido.MetaMessage("end_of_track", time=int(mido.second2tick(1.5, src.ticks_per_beat, tempo)))
    )
    PHRASE_MIDI.parent.mkdir(parents=True, exist_ok=True)
    out.save(PHRASE_MIDI)


def phrase_notes() -> list[tuple[float, float, int, int]]:
    notes, on = [], {}
    t = 0.0
    for msg in mido.MidiFile(PHRASE_MIDI):
        t += msg.time
        if msg.type == "note_on" and msg.velocity > 0:
            on[msg.note] = (t, msg.velocity)
        elif msg.type in ("note_on", "note_off") and msg.note in on:
            t0, v = on.pop(msg.note)
            notes.append((t0, t - t0, msg.note, v))
    return notes


def _note(a):
    t0, dur, key, vel, cfg = a
    x = synth.render(key, vel, cfg, dur=dur + 0.1)
    n_on = int(synth.PRE * synth.FS)
    i_off = n_on + int(dur * synth.FS)
    g = np.ones(len(x))
    nd = int(0.06 * synth.FS)
    g[i_off : i_off + nd] = np.exp(-np.arange(min(nd, len(x) - i_off)) / (0.012 * synth.FS))
    g[i_off + nd :] = 0
    return t0, x[n_on:] * g[n_on:]


def model_phrase(cfg: dict) -> np.ndarray:
    notes = phrase_notes()
    with Pool(12) as p:
        parts = p.map(_note, [(t0, d, k, v, cfg) for t0, d, k, v in notes])
    y = np.zeros(int((CUT_S + 1.5) * synth.FS))
    for t0, x in parts:
        i = int(t0 * synth.FS)
        n = min(len(x), len(y) - i)
        y[i : i + n] += x[:n]
    return y


def _model_note(a):
    key, vel, cfg = a
    x = synth.render(key, vel, cfg, dur=NOTE_S)
    return x[int((synth.PRE - 0.03) * synth.FS) :]


def write() -> None:
    meter = pyln.Meter(synth.FS)
    grid = json.loads(Path("cache/attack/midi/probes.json").read_text())["grid"]
    start = {(k, v): st / 1000 for st, _, k, v in grid}
    sets: dict[str, dict[str, np.ndarray]] = {"swam": {}, "current": {}, "recommended": {}}
    todo = [(k, v) for k in KEYS for v in VELS]
    for k, v in todo:
        x, fs = A.read_note("cache/attack/swam_grid.wav", start[(k, v)], NOTE_S)
        assert fs == synth.FS
        sets["swam"][f"note_k{k}_v{v}"] = x
    for name, cfg in (("current", CURRENT), ("recommended", RECOMMENDED)):
        with Pool(12) as p:
            xs = p.map(_model_note, [(k, v, cfg) for k, v in todo])
        for (k, v), x in zip(todo, xs, strict=True):
            sets[name][f"note_k{k}_v{v}"] = x
    if PHRASE_REF.exists():
        x, fs = sf.read(PHRASE_REF, always_2d=True)
        assert fs == synth.FS
        sets["swam"]["phrase10"] = x.mean(1)[: int((CUT_S + 1.5) * synth.FS)]
        sets["current"]["phrase10"] = model_phrase(CURRENT)
        sets["recommended"]["phrase10"] = model_phrase(RECOMMENDED)
    for clip in sets["swam"]:
        ys = {
            s: sets[s][clip] / 10 ** ((meter.integrated_loudness(sets[s][clip]) + 20) / 20)
            for s in sets
        }
        pk = max(np.abs(y).max() for y in ys.values())
        lim = 10 ** (-1 / 20)
        for s, y in ys.items():
            y = y * min(1.0, lim / pk)
            (OUT / s).mkdir(parents=True, exist_ok=True)
            sf.write(OUT / s / f"{clip}.wav", y.astype(np.float32), synth.FS, subtype="PCM_24")
        print(clip, f"peak {20 * np.log10(pk * min(1.0, lim / pk)):.1f} dBFS")


def main() -> int:
    {"phrase-midi": phrase_midi, "write": write}[sys.argv[1]]()
    return 0


if __name__ == "__main__":
    sys.exit(main())
