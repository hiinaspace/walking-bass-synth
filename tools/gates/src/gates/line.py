"""A walking line for listening: MIDI, and the same line assembled from the recorded real bass.

    uv run --project tools/gates python -m gates.line

Writes tools/gates/midi/walk.mid and cache/r6/lines/walk-real.wav (local only: the recordings are
not ours to pass on). Each real note is the nearest recorded pitch on the string the synth would
use, at the dynamic nearest the velocity, stopped with a short fade as the next one starts.
"""

from __future__ import annotations

from pathlib import Path

import mido
import numpy as np
import soundfile as sf
from refgap import gap_real as R
from refgap.gap_measure import onset_robust
from scipy.signal import resample_poly

from gates.schedules import MIDI

BPM = 126
# Two choruses' worth of quarters over F7 Bb7 F7 C7 changes: (beats, written key 40 = E1, velocity).
LINE = [
    (1, 41, 104), (1, 45, 84), (1, 48, 96), (1, 47, 80),
    (1, 46, 106), (1, 50, 84), (1, 53, 98), (1, 52, 78),
    (1, 51, 102), (1, 48, 82), (1, 45, 94), (0.67, 43, 76), (0.33, 43, 40),
    (1, 41, 112), (1, 43, 84), (1, 44, 92), (1, 45, 86),
    (1, 46, 108), (1, 53, 88), (1, 50, 96), (0.67, 47, 80), (0.33, 47, 42),
    (1, 48, 104), (1, 52, 84), (1, 55, 100), (1, 54, 80),
    (1, 53, 118), (1, 48, 86), (1, 45, 94), (1, 42, 88),
    (3, 41, 110),
]  # fmt: skip


def timed():
    rng = np.random.default_rng(5)
    t, out = 0.3, []
    for b, k, v in LINE:
        d = b * 60 / BPM
        late = rng.normal(0.004, 0.006)
        out.append((t + late, t + late + d * rng.uniform(0.86, 0.96), k, v))
        t += d
    return out


def string_of(note):
    """The synth's own rule: the highest string with the note at least five semitones up."""
    for s, o in ((3, 43), (2, 38), (1, 33)):
        if note - o >= 5:
            return s, note - o
    return 0, note - 28


def main():
    notes = timed()
    mid = mido.MidiFile(ticks_per_beat=480)
    tr = mido.MidiTrack()
    mid.tracks.append(tr)
    ev = [(a, 1, "note_on", k, v) for a, _, k, v in notes]
    ev += [(b, 0, "note_off", k, 64) for _, b, k, _ in notes]
    last = 0
    for t, _, kind, k, v in sorted(ev):
        tick = round(t * 960)
        tr.append(mido.Message(kind, note=k, velocity=v, time=tick - last))
        last = tick
    mid.save(MIDI / "walk.mid")

    fs = 48000
    out = np.zeros(int((notes[-1][1] + 2) * fs))
    es = [j for j in R.entries() if j[0]["source"] == "iowa" and j[0].get("string") in R.OPEN]
    for a, b, k, v in notes:
        s, semis = string_of(k - 12)
        la = "pp" if v < 50 else "mf" if v < 100 else "ff"
        c = [j for j in es if "EADG".index(j[0]["string"]) == s and j[0]["layer"] == la]
        e, _, m = min(c, key=lambda j: abs(int(j[2]) - (k - 12)))
        x, f = R.mono(R.ROOT / e["path"])
        on, _ = onset_robust(x, f)
        shift = 2 ** ((k - 12 - int(m)) / 12)
        if shift != 1:
            print("transposed", k, la, "EADG"[s], semis, "from", int(m))
        x = x[max(on - int(0.004 * f), 0) :]
        x = resample_poly(x, fs, round(f * shift))
        # equal loudness by velocity, as a player means it: level from the first 300 ms
        lv = np.sqrt(np.mean(x[: int(0.3 * fs)] ** 2))
        x = x / lv * (v / 127) ** 1.7 * 0.1
        n = min(int((b - a + 0.25) * fs), len(x))
        env = np.ones(n)
        i = min(int((b - a) * fs), n)
        env[i:] = np.exp(-np.arange(n - i) / (0.03 * fs))
        p = int(a * fs)
        n = min(n, len(out) - p)
        out[p : p + n] += x[:n] * env[:n]
    Path("cache/r6/lines").mkdir(parents=True, exist_ok=True)
    sf.write("cache/r6/lines/walk-real.wav", out / np.abs(out).max() * 0.7, fs)


if __name__ == "__main__":
    main()
