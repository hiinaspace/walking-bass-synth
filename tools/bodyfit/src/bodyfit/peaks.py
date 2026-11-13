"""Main resonances of the measured body target: peaks, their -3 dB width (Q) and level.

    uv run --project tools/bodyfit python -m bodyfit.peaks

The target is sampled at 12 points per octave and smoothed, so a Q above about 10 cannot be
seen: Q values here are lower bounds for narrow peaks.
"""

from __future__ import annotations

import numpy as np
from scipy.signal import find_peaks

from .fit import TGT


def main() -> int:
    d = np.load(TGT)
    fn, H, sd = d["f"], d["H"], d["sd"]
    f = 30 * 2 ** (np.arange(0, np.log2(3000 / 30) * 96 + 1) / 96)
    h = np.interp(np.log(f), np.log(fn), H)
    s = np.interp(np.log(f), np.log(fn), sd)
    h -= np.interp(np.log(200.0), np.log(f), h)
    pk, pr = find_peaks(h, prominence=1.5)
    print("peak Hz   level dB (re 200 Hz)  +-sd  prominence  Q(-3 dB, lower bound)")
    for i, p in enumerate(pk):
        lo = p
        while lo > 0 and h[lo] > h[p] - 3:
            lo -= 1
        hi = p
        while hi < len(h) - 1 and h[hi] > h[p] - 3:
            hi += 1
        q = f[p] / (f[hi] - f[lo]) if h[lo] <= h[p] - 3 and h[hi] <= h[p] - 3 else float("nan")
        print(
            f"{f[p]:7.1f}   {h[p]:+6.1f}              {s[p]:4.1f}  "
            f"{pr['prominences'][i]:5.1f}       {q:4.1f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
