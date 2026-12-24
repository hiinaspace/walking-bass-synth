"""How alike repeated plucks are: real basses beside the synth.

    uv run --project tools/gates python -m gates.sameness schedule
    uv run --project tools/gates python -m gates.sameness measure <label> [<label> ...]

`schedule` writes cache/r7/same/<case>.mid and .auto: twenty pitches, four plucks each. `measure`
reads cache/r7/same/<label>.wav and compares plucks of one pitch with each other, as it does the
four recorded repeats of each Sneakybass note (and the two of each VSCO note). Two numbers, both
over the first 50 ms above 500 Hz, level taken out:
  spread  rms difference in dB over 6 bands x 4 time windows (0 = the same pluck twice)
  corr    best waveform correlation of the first 15 ms (1 = the same pluck twice)
"""

from __future__ import annotations

import sys
from itertools import combinations
from pathlib import Path

import mido
import numpy as np
import soundfile as sf
from refgap import gap_real as R
from refgap.gap_measure import onset_robust
from scipy.signal import butter, resample_poly, sosfiltfilt

from gates.line import timed

OUT = Path("cache/r7/same")
FS = 48000
KEYS = range(40, 60)
REPS = 4
STEP = 1.3
EDGES = np.geomspace(500, 9000, 7)
WINS = ((0, 4), (4, 12), (12, 25), (25, 50))
POS = 0.22  # the plugin's default pluck position


def write(case, notes, pos=None):
    """notes: (start s, end s, key, velocity); pos: pluck position of each note."""
    OUT.mkdir(parents=True, exist_ok=True)
    mid = mido.MidiFile(ticks_per_beat=480)
    tr = mido.MidiTrack()
    mid.tracks.append(tr)
    ev = [(a, 1, "note_on", k, int(v)) for a, _, k, v in notes]
    ev += [(b, 0, "note_off", k, 64) for _, b, k, _ in notes]
    last = 0
    for t, _, kind, k, v in sorted(ev):
        tick = round(t * 960)
        tr.append(mido.Message(kind, note=k, velocity=v, time=tick - last))
        last = tick
    mid.save(OUT / f"{case}.mid")
    lines = [] if pos is None else [
        f"{max(a - 0.005, 0):.4f} pluck_pos {p:.4f}"
        for (a, *_), p in zip(notes, pos, strict=True)
    ]  # fmt: skip
    (OUT / f"{case}.auto").write_text("\n".join(lines))


def human_velocity(rng, base, spread=14.0):
    """`base` with a player's unevenness, inside the range that still plucks. The default is the
    spread over eight plucks in the owner's own take (14.6)."""
    return np.clip(np.round(base + rng.normal(0, spread, len(base))), 54, 124)


def human_pos(rng, n, spread=0.15):
    """The plucking hand drifts and scatters: relative sd `spread`, half of it slow."""
    slow = np.convolve(rng.normal(0, 1, n + 7), np.ones(8) / np.sqrt(8), "valid")
    return POS * np.exp(spread * (slow + rng.normal(0, 1, n)) / np.sqrt(2))


def schedule():
    rng = np.random.default_rng(7)
    t = [(0.3 + STEP * i, 0.3 + STEP * i + 1.0, k) for i, k in enumerate(np.repeat(KEYS, REPS))]
    flat = [(a, b, int(k), 92) for a, b, k in t]
    v = human_velocity(rng, np.full(len(t), 92.0))
    hum = [(a, b, k, x) for (a, b, k, _), x in zip(flat, v, strict=True)]
    pos = human_pos(rng, len(t))
    write("flat", flat)
    write("vel", hum)
    write("pos", flat, pos)
    write("human", hum, pos)
    # The round 6 line as it was, and with a player's unevenness on top.
    line = timed()
    v = human_velocity(rng, np.array([x[3] for x in line], float), 9.0)
    v = [x if n[3] < 52 else y for n, x, y in zip(line, [n[3] for n in line], v, strict=True)]
    write("line", line)
    write("line-human", [(*n[:3], x) for n, x in zip(line, v, strict=True)],
          human_pos(rng, len(line)))  # fmt: skip


def transient(x, fs):
    if fs != FS:
        x = resample_poly(x, FS, fs)
    on, _ = onset_robust(x, FS)
    x = np.pad(x, (480, 4800))
    y = sosfiltfilt(butter(4, 500, "hp", fs=FS, output="sos"), x)
    return y[on : on + 480 + int(0.056 * FS)]  # 10 ms before the onset to 56 ms after


def compare(a, b):
    n = int(0.015 * FS)
    p = a[480 : 480 + n]
    lag = range(480 - 144, 480 + 145)  # +-3 ms: the onset pick is not exact
    c = [
        np.dot(p, b[i : i + n]) / np.sqrt(np.dot(p, p) * np.dot(b[i : i + n], b[i : i + n]))
        for i in lag
    ]
    i = int(np.argmax(np.abs(c)))
    shift = lag[i] - 480
    return grid(a, 0) - grid(b, shift), abs(c[i])


def grid(y, shift):
    out = np.empty((len(WINS), len(EDGES) - 1))
    for i, (p, q) in enumerate(WINS):
        s = y[480 + shift + int(p * FS / 1000) : 480 + shift + int(q * FS / 1000)]
        f = np.abs(np.fft.rfft(s * np.hanning(len(s)), 4096)) ** 2
        fr = np.fft.rfftfreq(4096, 1 / FS)
        for j in range(len(EDGES) - 1):
            out[i, j] = f[(fr >= EDGES[j]) & (fr < EDGES[j + 1])].mean()
    g = 10 * np.log10(out + 1e-30)
    return np.maximum(g, g.max() - 50)


def real(source):
    by = {}
    for e, _, m in R.entries():
        if e["source"] == source and e["layer"] != "v1" and 28 <= int(m) <= 55:
            by.setdefault((int(m), e["layer"]), []).append(e)
    out = []
    for es in by.values():
        if len(es) > 1:
            out.append([transient(*R.mono(R.ROOT / e["path"])) for e in es])
    return out


def synth(label):
    x, fs = sf.read(OUT / f"{label}.wav")
    assert fs == FS
    s = [
        transient(x[int((0.26 + STEP * i) * FS) : int((0.26 + STEP * i + 1.0) * FS)], fs)
        for i in range(len(KEYS) * REPS)
    ]
    return [s[i : i + REPS] for i in range(0, len(s), REPS)]


def show(name, groups):
    d, c, cells = [], [], []
    for g in groups:
        r = [compare(a, b) for a, b in combinations(g, 2)]
        diffs = [q - np.median(q) for q, _ in r]
        d.append(np.mean([np.sqrt(np.mean(q**2)) for q in diffs]))
        c.append(np.mean([k for _, k in r]))
        cells.append(np.mean([q**2 for q in diffs], 0))
    d, c = np.array(d), np.array(c)
    w = np.sqrt(np.mean(cells, (0, 2)))
    b = np.sqrt(np.mean(cells, (0, 1)))
    print(
        f"{name:14s}n={len(d):3d}  spread {np.median(d):4.1f} dB ({np.percentile(d, 25):.1f}-"
        f"{np.percentile(d, 75):.1f})  corr {np.median(c):.2f}  by window {w.round(1)}"
        f"  by band {b.round(1)}"
    )


def main():
    if sys.argv[1] == "schedule":
        return schedule()
    print("bands from", EDGES[:-1].round(), "Hz; windows", WINS, "ms")
    show("sneakybass", real("sneakybass"))
    show("vsco", real("vsco"))
    for lab in sys.argv[2:]:
        show(lab, synth(lab))


if __name__ == "__main__":
    main()
