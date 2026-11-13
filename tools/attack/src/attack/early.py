"""Early level of each partial re its 120-150 ms level, with one fixed 20 ms Hann window, for
notes whose partials that window resolves (f0 >= 97 Hz).

    uv run --project tools/attack python -m attack.early WAV PROBES.json SET OUT.npz

Rows: key, vel, n, f, level (dB re 120-150 ms) at window centres 15, 25, 40, 60, 90 ms.
If the slow start of a partial is a property of a fixed linear body, these levels are a
function of the partial's frequency alone and do not change with velocity.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from attack import analyse as A

CENTRES = (0.015, 0.025, 0.04, 0.06, 0.09)


def levels(x, fs, on, f, centres=CENTRES, win_s=0.02):
    w = int(win_s * fs)
    win = np.hanning(w)
    out = []
    for c in (*centres, 0.125, 0.135, 0.145):
        s0 = on + int(c * fs) - w // 2
        seg = x[s0 : s0 + w]
        z = np.sum(seg * win * np.exp(-2j * np.pi * f * np.arange(s0, s0 + w) / fs))
        out.append(20 * np.log10(abs(z) + 1e-30))
    out = np.array(out)
    return out[: len(centres)] - np.mean(out[len(centres) :])


def rows_for(x, fs, key, vel, kmax=12):
    on = A.onset(x, fs)
    f0 = A.hz(key)
    fr = A.partial_freqs(x, fs, on, f0, kmax)
    rows = []
    for n in range(kmax):
        if fr[n] > 2500:
            break
        rows.append([key, vel, n + 1, fr[n], *levels(x, fs, on, fr[n])])
    return rows


def main() -> int:
    wav, probes, sset, out = sys.argv[1:5]
    notes = json.loads(Path(probes).read_text())[sset]
    rows = []
    for st, _, key, vel in notes:
        if A.hz(key) < 97:
            continue
        x, fs = A.read_note(wav, st / 1000, dur=1.3)
        rows += rows_for(x, fs, key, vel)
    np.savez(out, rows=np.array(rows))
    print(len(rows), "rows ->", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
