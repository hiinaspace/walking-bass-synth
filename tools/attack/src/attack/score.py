"""Onset features computed the same way for the reference and the model, and the errors between
them.

Features per note (t re the onset found by `analyse.onset`):
- `penv`: level of partials 1-12 (heterodyne, Hann window of the smallest even
  number of periods >= 20 ms, centres
  every 2.5 ms up to 150 ms), dB re the partial's own 120-150 ms level. Partials more than
  45 dB below the note's strongest are masked.
- `benv`: broadband RMS with a window of max(1 period, 5 ms), dB re 100-150 ms, 1 ms steps.
- `t_peak`: time of the maximum of `benv` in 0-150 ms; `t_rise`: first time `benv` is within 3 dB
  of that maximum.
- `bloom`: broadband level 30-50 ms minus 4-12 ms; `front`: 4-12 ms level re 100-150 ms.
- `spec`: partials 1-12, dB re partial 1, in 5-35 ms and 100-150 ms (Hann).
- `hi`: 3-10 kHz band level in 0-5, 5-15, 15-40 ms re broadband 100-150 ms; `lead`: low-band
  (< 4 f0) 10 % time minus 3-10 kHz 10 % time, ms.
"""

from __future__ import annotations

import numpy as np

from attack import analyse as A

T_END = 0.15
K = 12


def features(x: np.ndarray, fs: int, key: int) -> dict:
    on = A.onset(x, fs)
    f0 = A.hz(key)
    fr = A.partial_freqs(x, fs, on, f0, K)
    # an even number of periods, >= 20 ms: other harmonics fall on the Hann window's zeros
    w = int(round(2 * np.ceil(0.01 * f0) / f0 * fs))
    win = np.hanning(w)
    win /= win.sum()
    cs = np.arange(w // 2, int(T_END * fs) + 1, int(0.0025 * fs))
    seg = x[on : on + cs[-1] + w]
    idx = np.arange(w)
    pe = np.full((K, len(cs)), np.nan)
    ref = np.zeros(K)
    for n in range(K):
        ph = np.exp(-2j * np.pi * fr[n] * idx / fs) * win
        z = np.array([np.sum(seg[c - w // 2 : c - w // 2 + w] * ph) for c in cs])
        lv = 20 * np.log10(2 * np.abs(z) + 1e-30)
        m = (cs / fs >= 0.12) & (cs / fs <= 0.15)
        ref[n] = lv[m].mean()
        pe[n] = lv - ref[n]
    pe[ref < ref.max() - 45] = np.nan
    wb = max(int(fs / f0), int(0.005 * fs))
    y = x[on : on + int(0.2 * fs)]
    c = np.concatenate([[0.0], np.cumsum(y * y)])
    tb = np.arange(0, int(0.15 * fs), int(0.001 * fs))
    lo = np.maximum(tb - wb // 2, 0)
    hi_ = tb + wb // 2
    e = 10 * np.log10((c[hi_] - c[lo]) / (hi_ - lo) + 1e-30)
    e -= e[(tb >= int(0.1 * fs))].mean()
    ipk = int(np.argmax(e))
    bd = A.bands(x, fs, on, f0)
    a = 10 ** (e / 20)
    tt = tb / fs

    def lev(t0, t1):
        return 20 * np.log10(np.sqrt(np.mean(a[(tt >= t0) & (tt < t1)] ** 2)) + 1e-30)

    sp = []
    for t0, t1 in ((0.005, 0.035), (0.1, 0.15)):
        sg = x[on + int(t0 * fs) : on + int(t1 * fs)]
        wn = np.hanning(len(sg))
        ii = np.arange(len(sg))
        lv = np.array(
            [
                20
                * np.log10(
                    2 * abs(np.sum(sg * wn * np.exp(-2j * np.pi * f * ii / fs))) / wn.sum() + 1e-30
                )
                for f in fr
            ]
        )
        sp.append(lv - lv[0])
    return dict(
        spec=np.array(sp),
        bloom=lev(0.03, 0.05) - lev(0.004, 0.012),
        front=lev(0.004, 0.012),
        key=key,
        t=cs / fs,
        penv=pe,
        tb=tb / fs,
        benv=e,
        t_peak=tb[ipk] / fs,
        t_rise=tb[int(np.argmax(e > e[ipk] - 3))] / fs,
        hi=np.array([bd["hi_0_5"], bd["hi_5_15"], bd["hi_15_40"]]),
        lead=(bd["t_lo10"] - bd["t_hi10"]) * 1e3,
    )


def errors(a: dict, b: dict) -> dict:
    """b (model) against a (reference): per-partial envelope rms dB (0-150 ms, floor -40),
    broadband envelope rms dB, time-to-peak and rise-time errors (ms), noise errors (dB)."""
    pa, pb = np.maximum(a["penv"], -40), np.maximum(b["penv"], -40)
    m = np.isfinite(pa) & np.isfinite(pb)
    return dict(
        penv=float(np.sqrt(np.mean((pa[m] - pb[m]) ** 2))) if m.any() else np.nan,
        benv=float(
            np.sqrt(np.mean((np.maximum(a["benv"], -40) - np.maximum(b["benv"], -40)) ** 2))
        ),
        t_peak=(b["t_peak"] - a["t_peak"]) * 1e3,
        t_rise=(b["t_rise"] - a["t_rise"]) * 1e3,
        hi=b["hi"] - a["hi"],
        lead=b["lead"] - a["lead"],
        bloom=b["bloom"] - a["bloom"],
        front=b["front"] - a["front"],
        spec=_spec_err(a["spec"], b["spec"]),
    )


def _spec_err(a, b):
    """rms dB over partials 2-12 (re partial 1) where the reference is above -60 dB, model
    floored at -60; one value per window (5-35 ms, 100-150 ms)."""
    out = []
    for j in range(2):
        m = a[j, 1:] > -60
        out.append(float(np.sqrt(np.mean((a[j, 1:][m] - np.maximum(b[j, 1:][m], -60)) ** 2))))
    return np.array(out)
