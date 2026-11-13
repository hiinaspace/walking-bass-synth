"""Check `analyse.partial_fit` on synthetic notes with known per-partial envelopes.

uv run --project tools/attack python -m attack.validate
"""

from __future__ import annotations

import sys

import numpy as np
from scipy.signal import butter, sosfilt

from attack import analyse as A

FS = 48000


def synth(f0, rng, glide=0.004, tau_g=0.04):
    t = np.arange(int(1.6 * FS)) / FS
    ton = 0.03
    tt = t - ton
    x = np.zeros_like(t)
    truth = []
    for n in range(1, 41):
        fn = n * f0 * np.sqrt(1 + 1e-4 * n * n)
        if fn > 0.4 * FS:
            break
        d = rng.uniform(0, 0.008)
        tau = np.exp(rng.uniform(np.log(4e-4), np.log(0.015)))
        al = rng.uniform(1, 15)
        amp = rng.uniform(0.3, 1) / n
        ph = 2 * np.pi * fn * (tt + glide * tau_g * (1 - np.exp(-np.clip(tt, 0, None) / tau_g)))
        x += amp * A.rise((tt - d) / tau) * np.exp(-al * np.clip(tt, 0, None)) * np.cos(ph)
        truth.append((d, tau, al, amp))
    burst = rng.standard_normal(len(t)) * np.exp(-np.clip(tt, 0, None) / 0.004) * (tt > -0.003)
    burst = sosfilt(butter(2, [4000, 10000], "bp", fs=FS, output="sos"), burst)
    x += 0.05 * np.abs(x).max() * burst / np.abs(burst).max()
    x += 1e-4 * np.abs(x).max() * rng.standard_normal(len(t))
    return x, np.array(truth)


def main() -> int:
    rng = np.random.default_rng(1)
    print("f0     | t50 err ms (median, 90%) | t_peak err ms | rise1090 err ms | glide est/true")
    for f0 in (41.2, 82.4, 164.8, 233.1):
        e50, epk, erise = [], [], []
        for _ in range(3):
            x, tr = synth(f0, rng)
            on = int(0.03 * FS)  # the fit is referenced to the true onset here
            fit = A.partial_fit(x, FS, on, f0)
            m = A.measures(fit)
            true = A.Fit(
                fit.f,
                tr[: A.K_FIT, 3].astype(complex),
                tr[: A.K_FIT, 0],
                tr[: A.K_FIT, 1],
                tr[: A.K_FIT, 2],
                0.004,
                0.04,
                0.0,
            )
            mt = A.measures(true)
            e50 += list((m["t50"] - mt["t50"]) * 1e3)
            epk += list((m["t_peak"] - mt["t_peak"]) * 1e3)
            erise += list((m["rise1090"] - mt["rise1090"]) * 1e3)
        q = lambda v: (np.median(np.abs(v)), np.percentile(np.abs(v), 90))  # noqa: E731
        print(
            f"{f0:6.1f} | {q(e50)[0]:5.2f} {q(e50)[1]:5.2f} | {q(epk)[0]:5.2f} {q(epk)[1]:5.2f}"
            f" | {q(erise)[0]:5.2f} {q(erise)[1]:5.2f} | {fit.gamma:.4f}/0.0040"
            f"  resid {fit.rel_resid_db:.1f} dB"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
