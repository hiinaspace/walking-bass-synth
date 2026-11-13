"""Measure every note of a probe render, one note at a time, in parallel worker processes.

    OMP_NUM_THREADS=1 uv run --project tools/attack python -m attack.measure \
        WAV PROBES.json SET OUT.pkl [--jobs 12] [--noise-from 0]

Per note: onset (re the MIDI time), broadband envelope, low/high band onsets and noise
levels, partial fit (`analyse.partial_fit`), decay stages, and the residual's spectrum over
0-100 ms (what the harmonic fit leaves: noise, thump).
"""

from __future__ import annotations

import argparse
import json
import pickle
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from attack import analyse as A


def one(args):
    wav, t_nom, key, vel = args
    x, fs = A.read_note(wav, t_nom, dur=1.45, pre=0.03)
    r = one_x(x, fs, key, vel)
    r["t_nom"] = t_nom
    return r


def one_x(x: np.ndarray, fs: int, key: int, vel: int) -> dict:
    """x starts 30 ms before the nominal note time."""
    on = A.onset(x, fs)
    f0 = A.hz(key)
    fit = A.partial_fit(x, fs, on, f0)
    bb = A.broadband(x, fs, on)
    bd = A.bands(x, fs, on, f0)
    ms = A.measures(fit)
    st = A.decay_stages(x, fs, on, fit, f0)
    # residual of the harmonic model over 0-100 ms, spectrum (Hann, 10 Hz bins)
    t = np.arange(int(0.1 * fs)) / fs
    seg = x[on : on + len(t)]
    env = fit.env(t)
    model = np.zeros_like(t)
    for n in range(len(fit.f)):
        ph = 2 * np.pi * fit.f[n] * (t + fit.gamma * fit.tau_g * (1 - np.exp(-t / fit.tau_g)))
        model += env[n] * np.cos(ph + np.angle(fit.amp[n]))
    res = seg - model
    win = np.hanning(len(t))
    nf = 4800 * 2
    S = np.abs(np.fft.rfft(res * win, nf)) ** 2
    Sx = np.abs(np.fft.rfft(seg * win, nf)) ** 2
    return dict(
        key=key,
        vel=vel,
        onset_ms=(on / fs - 0.03) * 1e3,
        f0=f0,
        fit=fit,
        bb={k: v for k, v in bb.items() if k not in ("t", "env")},
        bb_env=(bb["t"], bb["env"]),
        bands=bd,
        meas=ms,
        stages=st,
        res_spec=S[:2000],
        sig_spec=Sx[:2000],
        spec_df=fs / nf,
        pre=x[on - int(0.002 * fs) : on + int(0.03 * fs)].astype(np.float32),
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("wav")
    ap.add_argument("probes")
    ap.add_argument("set")
    ap.add_argument("out")
    ap.add_argument("--jobs", type=int, default=12)
    a = ap.parse_args()
    notes = json.loads(Path(a.probes).read_text())[a.set]
    jobs = [(a.wav, st / 1000, k, v) for st, _, k, v in notes]
    with Pool(a.jobs) as p:
        res = p.map(one, jobs, chunksize=1)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    with open(a.out, "wb") as f:
        pickle.dump(res, f)
    print(f"{len(res)} notes -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
