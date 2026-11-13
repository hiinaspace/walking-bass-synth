"""Extract per-partial level/decay tables from rendered probe WAVs.

uv run --project tools/bodyfit python -m bodyfit.extract WAV PROBE_NAME OUT.npz [--chan mid|L|R]
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from . import harm


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("wav", type=Path)
    ap.add_argument("probe")
    ap.add_argument("out", type=Path)
    ap.add_argument("--midi-dir", type=Path, default=Path("cache/bodyfit/midi"))
    ap.add_argument("--chan", default="mid")
    ap.add_argument("--dur", type=float, default=2.8)
    ap.add_argument("--t-hi", type=float, default=1.5)
    a = ap.parse_args()
    x2, sr = harm.load(a.wav)
    if a.chan == "L" or x2.shape[1] == 1:
        x = x2[:, 0]
    elif a.chan == "R":
        x = x2[:, 1]
    else:
        x = x2.mean(1)
    notes = harm.probes(a.midi_dir)[a.probe]
    rows = []
    tracks = {}
    for i, (start, length, key, vel) in enumerate(notes):
        dur = min(a.dur, (length / 1000) + 0.9)
        t_on, p = harm.analyse_note(x, sr, start / 1000, key, dur=dur, t_hi=min(a.t_hi, dur - 0.1))
        for j in range(len(p.n)):
            rows.append(
                (
                    i,
                    key,
                    vel,
                    p.n[j],
                    p.freq[j],
                    p.level_db[j],
                    p.decay_dbs[j],
                    p.ok[j],
                    p.floor_db,
                    p.f0,
                    p.B,
                    t_on - start / 1000,
                )
            )
        tracks[f"amp{i}"] = p.amp.astype(np.complex64)
        tracks[f"n{i}"] = p.n
        tracks[f"t{i}"] = p.t
    arr = np.array(rows, float)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        a.out,
        rows=arr,
        cols=np.array("note key vel n f level decay ok floor f0 B latency".split()),
        **tracks,
    )
    print(a.out, len(notes), "notes", len(rows), "partials")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
