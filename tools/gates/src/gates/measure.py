"""Per-note tracks and the numbers behind the gates. Real and synthetic notes go through the
same code; nothing here knows which is which.

Tracks: heterodyned partial amplitudes on a 5 ms grid. The recording's noise power (from a noise
segment, when one is given) is subtracted, and points under 6 dB over it are dropped.

- `late_bright_db` (gate 1). Brightness = power of the partials from 5 f0 up to 2.5 kHz over the
  power of partials 1-4, in dB, 25 ms smoothing. Value: its highest level in 100-500 ms less its
  highest in the first 70 ms. A plucked string only gets darker, so this should not be positive.
- `ripple_db` (gate 2). Rms deviation of each partial's dB envelope (90-900 ms) from its own best
  smooth decay: a two-exponential fit, not a sliding trend, so a knee is not ripple and a slow
  beat is. Median over partials 1-10, each up to where it
  falls to 10 dB over the noise (at least 0.5 s).
- `decay_lo`, `decay_hi` (gate 3). dB/s of the power sums of partials 1-3 and 4-12,
  80-900 ms.
"""

from __future__ import annotations

import numpy as np
from refgap.gap_measure import find_partials, onset_robust
from scipy.optimize import least_squares
from scipy.signal import fftconvolve, resample_poly

HOP = 0.005
DECIM_HZ = 8000  # partials stop at FMAX, so the demodulation runs at about this rate
NPART = 40
FMAX = 2500.0


def db(a):
    return 10 * np.log10(np.maximum(a, 1e-30))


def decimate(x: np.ndarray, fs: int) -> tuple[np.ndarray, float]:
    q = max(int(fs // DECIM_HZ), 1)
    return (resample_poly(x, 1, q), fs / q) if q > 1 else (x, fs)


def demod(x: np.ndarray, fs: int, f: float, win_s: float) -> np.ndarray:
    """|amplitude|^2 of the component at f, Hann window win_s, every HOP."""
    n = int(win_s * fs) | 1
    w = np.hanning(n)
    w /= w.sum()
    z = x * np.exp(-2j * np.pi * f * np.arange(len(x)) / fs)
    y = fftconvolve(z, w, mode="same")
    return np.abs(2 * y[np.round(np.arange(0, len(y) / fs - HOP, HOP) * fs).astype(int)]) ** 2


def tracks(x: np.ndarray, fs: int, f0_nom: float, noise: np.ndarray | None = None) -> dict:
    on, tail = onset_robust(x, fs)
    res = find_partials(x, fs, on, f0_nom)
    fr = np.asarray(res[0] if isinstance(res, tuple) else res["fr"], float)[:12]
    ks = np.arange(1, 13)
    # f0 and inharmonicity from the partials found, then predict every partial up to FMAX.
    ok = np.abs(fr / (ks * fr[0]) - 1) < 0.03
    a = np.polyfit(ks[ok] ** 2, (fr[ok] / ks[ok]) ** 2, 1) if ok.sum() >= 4 else (0.0, fr[0] ** 2)
    b = min(max(a[0] / a[1], 0.0), 6e-4)
    f0 = float(np.sqrt(a[1]))
    n = min(NPART, int(FMAX / f0))
    f = f0 * np.arange(1, n + 1) * np.sqrt(1 + b * np.arange(1, n + 1) ** 2)
    m = min(n, len(fr))
    f[:m] = np.where(ok[:m], fr[:m], f[:m])
    pre = int(0.1 * fs)
    seg = x[max(on - pre, 0) :].copy()
    lead = min(on, pre)
    seg[: max(lead - int(0.002 * fs), 0)] = 0.0  # previous note's ring
    win = max(2.5 / f0, 0.03)
    seg, fs_d = decimate(seg, fs)
    if noise is not None:
        noise = decimate(noise, fs)[0]
    fs_n, fs = fs, fs_d
    p = np.array([demod(seg, fs, fk, win) for fk in f])
    nz = np.zeros(n)
    if noise is not None and len(noise) > win * fs * 1.5:
        nz = np.array([np.median(demod(noise, fs, fk, win)) / np.log(2) for fk in f])
    fs = fs_n
    i0 = int(round(lead / fs / HOP))
    p = p[:, i0:]
    t = np.arange(p.shape[1]) * HOP
    sub = np.maximum(p - nz[:, None], 0.0)
    good = p > 4 * nz[:, None]
    return dict(t=t, p=sub, good=good, f=f, f0=f0, b=b, noise=nz, onset=on / fs, tail=tail)


def smooth(y, n):
    k = np.ones(n) / n
    pad = n // 2
    return np.convolve(np.pad(y, (pad, pad), mode="edge"), k, mode="valid")[: len(y)]


def late_bright(tr: dict) -> tuple[float, float]:
    """(late minus early brightness maximum in dB, time of the late maximum)."""
    t, p = tr["t"], np.where(tr["good"], tr["p"], 0.0)
    hi, lo = p[4:].sum(0), p[:4].sum(0)
    ok = (t < 0.5) & (lo > 0)
    b = smooth(db(hi / np.maximum(lo, 1e-30)), 5)
    e = ok & (t <= 0.07)
    la = ok & (t >= 0.1) & (hi > 0)
    if not e.any() or not la.any():
        return float("nan"), float("nan")
    return float(b[la].max() - b[e].max()), float(t[la][np.argmax(b[la])])


def late_parts(tr: dict) -> tuple[float, float]:
    """The same comparison for the upper and the lower partials' own power, dB: tells treble
    coming back (upper > 0) from bass falling away (lower far below 0)."""
    t, p = tr["t"], np.where(tr["good"], tr["p"], 0.0)
    e, la = t <= 0.07, (t >= 0.1) & (t < 0.5)
    if not e.any() or not la.any():
        return float("nan"), float("nan")
    v = [smooth(db(q.sum(0)), 5) for q in (p[4:], p[:4])]
    return float(v[0][la].max() - v[0][e].max()), float(v[1][la].max() - v[1][e].max())


def smooth_decay(t, y):
    """Best two-exponential decay (amplitudes and rates free and positive) through dB values y."""

    def model(q):
        a1, r1, d, r2 = q
        e1 = a1 - r1 * t
        e2 = a1 - abs(d) - r2 * t
        return 10 * np.log10(10 ** (e1 / 10) + 10 ** (e2 / 10))

    best = None
    s = max((y[0] - y[-1]) / (t[-1] - t[0]), 1.0)
    for d0, r in ((20.0, 3.0), (8.0, 1.5), (3.0, 1.0)):
        q = least_squares(
            lambda q: model(q) - y,
            [y[0] + s * t[0], s * r, d0, 0.5 * s],
            bounds=([-300, 0, 0, 0], [100, 2000, 60, 400]),
            max_nfev=60,
        )
        if best is None or q.cost < best.cost:
            best = q
    return model(best.x), best.x


def ripple(tr: dict, t0=0.09, t1=0.9) -> dict:
    t = tr["t"]
    m = (t >= t0) & (t <= t1)
    vals = []
    top = db(tr["p"][:, m]).max() if m.any() else 0
    for k in range(min(10, len(tr["f"]))):
        p, nz = tr["p"][k][m], tr["noise"][k]
        # Up to the last point 10 dB over the noise: beyond it the fit would follow the noise.
        loud = np.nonzero(p > 10 * nz)[0]
        n = loud[-1] + 1 if len(loud) else 0
        if n < 100 or np.mean(p[:n] > 10 * nz) < 0.9:
            continue
        y = db(np.maximum(p[:n], nz))
        if y.max() < top - 40:
            continue
        fit, _ = smooth_decay(t[m][:n], y)
        vals.append(float(np.sqrt(np.mean((y - fit) ** 2))))
    return dict(
        ripple_db=float(np.median(vals)) if len(vals) >= 3 else float("nan"),
        ripple_n=len(vals),
        ripple_max=float(np.max(vals)) if vals else float("nan"),
    )


def slope(t, p, good, a, b):
    m = (t >= a) & (t <= b) & good & (p > 0)
    if m.sum() < 40 or t[m][-1] - t[m][0] < 0.3:
        return float("nan")
    return float(np.polyfit(t[m], db(p[m]), 1)[0])


def measure(x: np.ndarray, fs: int, f0: float, noise: np.ndarray | None = None) -> dict:
    tr = tracks(x, fs, f0, noise)
    t, p, g = tr["t"], tr["p"], tr["good"]
    out = dict(f0=tr["f0"], B=tr["b"], onset=tr["onset"], dur=float(t[-1]) if len(t) else 0.0)
    out["late_bright_db"], out["late_t"] = late_bright(tr)
    out["late_hi_db"], out["late_lo_db"] = late_parts(tr)
    out |= ripple(tr)
    nlo, nhi = tr["noise"][:3].sum(), tr["noise"][3:12].sum()
    lo, hi = p[:3].sum(0), p[3:12].sum(0)
    out["decay_lo"] = slope(t, lo, (lo > 4 * nlo) & g[:3].any(0), 0.08, 0.9)
    out["decay_hi"] = slope(t, hi, (hi > 4 * nhi) & g[3:12].any(0), 0.08, 0.9)
    return out
