"""Onset metrics used by the independent check of this study, kept here so the search and the
check score the same way.

Per note (t re the onset: first 1 ms rms above 1 % of the max 1 ms rms in the first 0.6 s, on a
30 Hz causal high-passed copy; the independent check used the raw signal):
- partials 1-12: frequencies from a 0.25-0.85 s spectrum; heterodyne amplitude with a Hann window
  of max(2 periods, 16 ms) every 2.5 ms over 0-200 ms (`P`), and in dB re each partial's own
  120-200 ms mean (`Pdb_own`).
- per partial and broadband (window max(1 period, 4 ms), 0.5 ms steps): first local maximum within
  1 dB of the 0-200 ms maximum (`tpk_*`), 10-90 % rise from the first sample to it (`rise_*`).
- 4-8 kHz band (4th-order Butterworth, zero phase, 1 ms rms): level in 0-5 ms re steady broadband
  (`hf_0_5`), peak level and time.
- decay slopes (dB/s) of the power sum of partials 5-12 and of partial 1, over 60-250 ms (early)
  and 300-800 ms (late).
"""

from __future__ import annotations

import numpy as np
from scipy.signal import butter, sosfilt, sosfiltfilt

NP = 12
TMAX = 0.20


def f0_of(key: int) -> float:
    return 440.0 * 2 ** ((key - 12 - 69) / 12)


def onset(x: np.ndarray, fs: int) -> int:
    """On a 30 Hz high-passed copy, so a sub-audible swell (a slowly loaded pluck seen by the
    body before the release) cannot move the onset."""
    x = sosfilt(butter(2, 30, "hp", fs=fs, output="sos"), x)  # causal: nothing leaks backwards
    w = int(0.001 * fs)
    c = np.concatenate([[0], np.cumsum(x * x)])
    r = np.sqrt((c[w:] - c[:-w]) / w)
    seg = r[: int(0.6 * fs)]
    return int(np.argmax(seg > 0.01 * seg.max()))


def partial_freqs(x, fs, on, f0, n=NP):
    seg = x[on + int(0.25 * fs) : on + int(0.85 * fs)]
    if len(seg) < int(0.3 * fs):
        seg = x[on + int(0.1 * fs) : on + int(0.5 * fs)]
    nfft = 1 << 18
    sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft))
    fr = np.fft.rfftfreq(nfft, 1 / fs)
    out: list[float] = []
    b = 0.0
    for k in range(1, n + 1):
        fp = k * f0 * np.sqrt(1 + b * k * k)
        m = (fr > fp * 0.985) & (fr < fp * 1.015)
        out.append(float(fr[np.argmax(sp * m)]))
        if k >= 2:
            b = max(0.0, ((out[-1] / (k * out[0])) ** 2 - 1) / (k * k - 1))
    return np.array(out)


def partial_env(x, fs, on, f, f0, tgrid, nper=2.0):
    w = int(round(max(nper / f0, 0.016) * fs))
    w += w % 2
    win = np.hanning(w)
    win /= win.sum()
    out = np.zeros(len(tgrid))
    for i, t in enumerate(tgrid):
        a = on + int(round(t * fs)) - w // 2
        s = x[max(a, 0) : a + w]
        if a < 0:
            s = np.concatenate([np.zeros(-a), s])
        if len(s) < w:
            s = np.concatenate([s, np.zeros(w - len(s))])
        idx = (np.arange(w) + a) / fs
        out[i] = 2 * abs(np.sum(s * win * np.exp(-2j * np.pi * f * idx)))
    return out


def bb_env(x, fs, on, f0, step=0.0005, t1=0.3, wmin=0.004):
    w = int(max(1 / f0, wmin) * fs)
    c = np.concatenate([[0], np.cumsum(x * x)])
    t = np.arange(0, t1, step)
    cen = on + (t * fs).astype(int)
    lo = np.clip(cen - w // 2, 0, len(x))
    hi = np.clip(cen + w // 2, 0, len(x))
    return t, np.sqrt((c[hi] - c[lo]) / np.maximum(hi - lo, 1))


def rise_times(t, e, lo=0.1, hi=0.9, tmax=TMAX):
    m = t <= tmax
    tt, ee = t[m], e[m]
    ok = np.where(ee >= ee.max() * 10 ** (-1 / 20))[0]
    ipk = int(np.argmax(ee))
    for i in ok:
        if ee[i] >= ee[max(i - 1, 0) : min(i + 2, len(ee))].max():
            ipk = int(i)
            break
    pk, base = ee[ipk], ee[0]

    def cross(frac):
        lvl = base + frac * (pk - base)
        j = np.where(ee[: ipk + 1] >= lvl)[0]
        if len(j) == 0:
            return tt[ipk]
        j = j[0]
        if j == 0:
            return tt[0]
        return tt[j - 1] + (tt[j] - tt[j - 1]) * (lvl - ee[j - 1]) / (ee[j] - ee[j - 1] + 1e-30)

    t10, t90 = cross(lo), cross(hi)
    return tt[ipk], t10, t90, t90 - t10


def bandenv(x, fs, lo, hi, on, step=0.0005, w=0.001, t1=0.1):
    y = sosfiltfilt(butter(4, [lo, hi], "bp", fs=fs, output="sos"), x)
    wn = int(w * fs)
    c = np.concatenate([[0], np.cumsum(y * y)])
    t = np.arange(-0.01, t1, step)
    cen = on + (t * fs).astype(int)
    lo_ = np.clip(cen - wn // 2, 0, len(y))
    hi_ = np.clip(cen + wn // 2, 0, len(y))
    return t, np.sqrt((c[hi_] - c[lo_]) / np.maximum(hi_ - lo_, 1))


def features(x: np.ndarray, fs: int, key: int, slopes: bool = True) -> dict:
    f0 = f0_of(key)
    on = onset(x, fs)
    fr = partial_freqs(x, fs, on, f0)
    tg = np.arange(0, TMAX + 1e-9, 0.0025)
    p = np.array([partial_env(x, fs, on, f, f0, tg) for f in fr])
    tb, eb = bb_env(x, fs, on, f0)
    steady = eb[(tb >= 0.12) & (tb <= 0.2)].mean()
    ref = p[:, (tg >= 0.12) & (tg <= 0.2)].mean(1)
    d = dict(on=on / fs, fr=fr, tg=tg, P=p, Pdb_own=20 * np.log10(p / ref[:, None] + 1e-12))
    d["tpk_bb"], _, _, d["rise_bb"] = rise_times(tb, eb)
    pr = [rise_times(tg, p[n]) for n in range(NP)]
    d["tpk_p"] = np.array([r[0] for r in pr])
    d["rise_p"] = np.array([r[3] for r in pr])
    d["P_db_abs"] = 20 * np.log10(p.max(1) + 1e-12)
    th, eh = bandenv(x, fs, 4000, 8000, on)
    m5 = (th >= 0) & (th < 0.005)
    d["hf_0_5"] = 20 * np.log10(np.sqrt(np.mean(eh[m5] ** 2)) / steady + 1e-12)
    d["hf_pk_t"] = th[np.argmax(eh)]
    if slopes:
        tg2 = np.arange(0, 1.0, 0.01)
        q = np.array([partial_env(x, fs, on, fr[n], f0, tg2) for n in range(4, NP)])
        pw = 10 * np.log10((q**2).sum(0) + 1e-30)
        p1 = 20 * np.log10(partial_env(x, fs, on, fr[0], f0, tg2) + 1e-30)

        def sl(y, a, b):
            m = (tg2 >= a) & (tg2 <= b)
            return float(np.polyfit(tg2[m], y[m], 1)[0])

        d["slope_hi_early"], d["slope_hi_late"] = sl(pw, 0.06, 0.25), sl(pw, 0.3, 0.8)
        d["slope_p1_early"], d["slope_p1_late"] = sl(p1, 0.06, 0.25), sl(p1, 0.3, 0.8)
    return d


def errors(sw: dict, m: dict) -> dict:
    """Model m against reference sw. Times in ms; partials compared where both are within 40 dB
    of their note's strongest partial; per-partial timing over partials 1-8."""
    mk = (sw["P_db_abs"] > sw["P_db_abs"].max() - 40) & (m["P_db_abs"] > m["P_db_abs"].max() - 40)
    m8 = mk.copy()
    m8[8:] = False
    tm = sw["tg"] <= 0.15
    a = np.maximum(sw["Pdb_own"][mk][:, tm], -40)
    b = np.maximum(m["Pdb_own"][mk][:, tm], -40)
    e = dict(
        tpk_bb=(m["tpk_bb"] - sw["tpk_bb"]) * 1e3,
        rise_bb=(m["rise_bb"] - sw["rise_bb"]) * 1e3,
        tpk_p=float(np.median(np.abs(m["tpk_p"][m8] - sw["tpk_p"][m8]))) * 1e3,
        rise_p=float(np.median(np.abs(m["rise_p"][m8] - sw["rise_p"][m8]))) * 1e3,
        tpk_p_signed=float(np.mean(m["tpk_p"][m8] - sw["tpk_p"][m8])) * 1e3,
        penv=float(np.sqrt(np.mean((a - b) ** 2))),
        hf_0_5=m["hf_0_5"] - sw["hf_0_5"],
        hf_t=(m["hf_pk_t"] - sw["hf_pk_t"]) * 1e3,
    )
    if "slope_hi_early" in m and "slope_hi_early" in sw:
        e["sl_hi_e"] = m["slope_hi_early"] - sw["slope_hi_early"]
        e["sl_hi_l"] = m["slope_hi_late"] - sw["slope_hi_late"]
        e["sl_p1_e"] = m["slope_p1_early"] - sw["slope_p1_early"]
    return e


def summary(errs: list[dict]) -> dict:
    out = {}
    for k in errs[0]:
        v = np.array([e[k] for e in errs], float)
        out[k] = float(np.median(np.abs(v)))
    return out


def paired_ci(cur: np.ndarray, rec: np.ndarray, n: int = 5000, seed: int = 0):
    """Mean of |rec| - |cur| over notes and its bootstrap 95 % interval (negative = rec closer)."""
    d = np.abs(rec) - np.abs(cur)
    rng = np.random.default_rng(seed)
    bs = [rng.choice(d, len(d)).mean() for _ in range(n)]
    return float(d.mean()), float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))
