"""Is the 3-10 kHz burst of the first 4 ms the same from note to note, or new each time?

For repeats of the same note (SWAM and ours: five renders of one MIDI note; VSCO and Sneakybass:
the round-robin takes of one pitch and layer) compare the 3-10 kHz waveform of the first 4 ms.
Metric: the largest |normalised cross-correlation| over lags within +-0.5 ms, averaged over
pairs. Identical bursts give 1.0. Independent noise gives the null value printed at the end
(the band-limited 4 ms is short, so the null is not zero).

    uv run --project tools/refgap python -m refgap.gap_noise > cache/refgap/results/noise.json
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfiltfilt

from refgap import gap_measure as M
from refgap import gap_real

OUT = Path("cache/refgap")


def wave(x, fs, n=0.004):
    on, _ = M.onset_robust(x, fs)
    a = max(0, on - int(0.02 * fs))
    y = sosfiltfilt(
        butter(4, [3000, min(10000, 0.45 * fs)], "bp", fs=fs, output="sos"),
        x[a : on + int(0.1 * fs)],
    )
    o = on - a
    return y[o : o + int(n * fs)], fs


def xc(a, b, lag_s=0.0005, fs=48000):
    m = int(lag_s * fs)
    n = min(len(a), len(b)) - 2 * m
    best = 0.0
    for lag in range(-m, m + 1):
        u = a[m : m + n]
        v = b[m + lag : m + lag + n]
        best = max(best, abs(float(np.dot(u, v) / (np.linalg.norm(u) * np.linalg.norm(v) + 1e-30))))
    return best


def pair_mean(waves, fs):
    v = [xc(a, b, fs=fs) for a, b in itertools.combinations(waves, 2)]
    return (float(np.mean(v)), len(v)) if v else (float("nan"), 0)


def main() -> None:
    res = {}
    # real round robins
    groups: dict[tuple, list] = {}
    for e, _, _ in gap_real.entries():
        if e["source"] in ("vsco", "sneakybass"):
            groups.setdefault((e["source"], e["label"], e.get("layer")), []).append(e["path"])
    for src in ("vsco", "sneakybass"):
        vals = []
        for (s, _, _), paths in groups.items():
            if s != src or len(paths) < 2:
                continue
            ws = []
            for p in paths:
                x, fs = gap_real.mono(gap_real.ROOT / p)
                w, fs = wave(x, fs)
                ws.append(w)
            vals.append(pair_mean(ws, fs)[0])
        res[src] = dict(mean=float(np.nanmean(vals)), n_groups=len(vals))
    # synth repeats
    for eng in ("swam", "ours"):
        arr = np.load(OUT / "results" / f"{eng}_rep_hfwave.npy")
        vals = []
        for g in range(3):
            ws = list(arr[g * 5 : g * 5 + 5][:, :192])
            vals.append(pair_mean(ws, 48000)[0])
        res[eng] = dict(mean=float(np.mean(vals)), per_group=vals)
    # null: independent band-limited noise of the same length
    rng = np.random.default_rng(0)
    sos = butter(4, [3000, 10000], "bp", fs=48000, output="sos")
    nulls = []
    for _ in range(40):
        ws = [sosfiltfilt(sos, rng.standard_normal(4000))[1000:1192] for _ in range(2)]
        nulls.append(xc(ws[0], ws[1]))
    res["null_noise"] = dict(mean=float(np.mean(nulls)), p95=float(np.percentile(nulls, 95)))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
