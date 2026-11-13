"""Own measurement: guided YIN f0 tracker on a decimated segment, HF onset burst, held-note
persistence. Works on one short segment at a time."""

import numpy as np
from scipy.signal import butter, resample_poly, sosfiltfilt

E1 = 41.2034446141
DEC = 8  # 48 kHz -> 6 kHz for the tracker
HOP = 0.0025


def hz(p):
    return E1 * 2 ** ((np.asarray(p, float) - 40) / 12)


def st(f):
    return 40 + 12 * np.log2(np.asarray(f) / E1)


def yin(x, fs, pitches, hop=HOP, thr=0.15):
    """f0 (written semitones) every hop s; lag search limited to the pitches given +-25 %.
    Returns frame centre times, pitch, frame RMS dB, span (s) of one analysis frame."""
    y = resample_poly(x, 1, DEC)
    fsd = fs / DEC
    fl, fh = hz(min(pitches)) / 1.25, hz(max(pitches)) * 1.25
    tmin, tmax = int(fsd / fh), int(np.ceil(fsd / fl)) + 1
    W = tmax
    h = int(round(hop * fsd)) or 1
    starts = np.arange(0, len(y) - W - tmax - 1, h)
    if len(starts) == 0:
        return np.array([]), np.array([]), np.array([]), 0
    c2 = np.concatenate([[0], np.cumsum(y * y)])
    e0 = c2[starts + W] - c2[starts]
    d = np.zeros((tmax + 1, len(starts)))
    for tau in range(1, tmax + 1):
        pr = np.concatenate([[0], np.cumsum(y[:-tau] * y[tau:])])
        r = pr[starts + W] - pr[starts]
        et = c2[starts + tau + W] - c2[starts + tau]
        d[tau] = e0 + et - 2 * r
    cm = np.cumsum(d[1:], axis=0)
    nd = np.ones_like(d)
    nd[1:] = d[1:] * np.arange(1, tmax + 1)[:, None] / np.maximum(cm, 1e-30)
    f = np.full(len(starts), np.nan)
    for i in range(len(starts)):
        col = nd[tmin:tmax, i]
        below = np.where(col < thr)[0]
        if len(below):
            k = below[0]
            while k + 1 < len(col) and col[k + 1] < col[k]:
                k += 1
        else:
            k = int(np.argmin(col))
            if col[k] > 0.5:
                continue
        tau = k + tmin
        if 1 <= k < len(col) - 1:
            a, b, c = col[k - 1], col[k], col[k + 1]
            den = a - 2 * b + c
            off = 0.5 * (a - c) / den if den > 0 else 0.0
        else:
            off = 0.0
        f[i] = fsd / (tau + off)
    t = (starts + (W + tmax) / 2) / fsd
    lvl = 10 * np.log10(e0 / W + 1e-20)
    return t, st(f), lvl, (W + tmax) / fsd


def band_env(x, fs, lo=1000.0, hi=6000.0, frame=0.003):
    sos = butter(4, [lo, hi], btype="band", fs=fs, output="sos")
    y = sosfiltfilt(sos, x)
    n = int(frame * fs)
    m = len(y) // n
    r = np.sqrt((y[: m * n].reshape(m, n) ** 2).mean(1) + 1e-20)
    return (np.arange(m) + 0.5) * frame, 20 * np.log10(r)


def burst(th, e, t1):
    base = np.median(e[(th > t1 - 0.06) & (th < t1 - 0.008)])
    seg = e[(th > t1 - 0.003) & (th < t1 + 0.035)]
    return float(seg.max() - base) if len(seg) else np.nan


def comb_db(x, fs, a, b, p_keep, p_excl, nh=5):
    """Energy (dB) at harmonics of p_keep not within 3 % of a harmonic of p_excl, window [a,b] s."""
    i0, i1 = int(a * fs), int(b * fs)
    if i0 < 0 or i1 > len(x) or i1 - i0 < 64:
        return np.nan
    seg = x[i0:i1] * np.hanning(i1 - i0)
    nf = 1 << 18
    sp = np.abs(np.fft.rfft(seg, nf)) ** 2
    fr = np.fft.rfftfreq(nf, 1 / fs)
    fk, fe = hz(p_keep), hz(p_excl)
    tot = 0.0
    used = 0
    for k in range(1, nh + 1):
        f = k * fk
        if min(abs(f - j * fe) / f for j in range(1, 3 * nh)) < 0.03:
            continue
        sel = (fr > f * 0.985) & (fr < f * 1.015)
        tot += sp[sel].sum()
        used += 1
    return 10 * np.log10(tot + 1e-30) if used else np.nan


def span_correct(dur, span):
    """Remove the tracker's own smearing (calibrated on synthetic steps: w0 = K * span)."""
    w0 = K_SPAN * span
    return float(np.sqrt(max(dur * dur - w0 * w0, 0.0)))


K_SPAN = 0.0  # set from selftest


def transition(t, p, t1, t_end, p_from, p_to, pre_lo=None):
    """10/90 % crossing of p_from -> p_to after t1-0.02; returns (pre, fin, dur, c10)."""
    lo = t1 - 0.1 if pre_lo is None else max(t1 - 0.1, pre_lo)
    pre_sel = (t > lo) & (t < t1 - 0.005)
    pre = float(np.nanmedian(p[pre_sel])) if np.any(pre_sel & ~np.isnan(p)) else np.nan
    fs_ = (t > t_end - 0.15) & (t < t_end - 0.02)
    fin = float(np.nanmedian(p[fs_])) if np.any(fs_ & ~np.isnan(p)) else np.nan
    out = dict(pre=pre, fin=fin)
    a = pre if not np.isnan(pre) else p_from
    sel = (t > t1 - 0.005) & (t < t_end)
    if sel.any() and not np.isnan(a):
        pp = p[sel]
        good = ~np.isnan(pp)
        if good.sum() > 3:
            prog = (pp[good] - a) / (p_to - a) if p_to != a else pp[good] * 0
            out["prog_max"] = float(np.max(prog))
            out["prog_end"] = float(np.median(prog[-6:]))
            out["smooth_all"] = float(np.max(np.abs(np.diff(pp[good]))))
    if np.isnan(fin) or abs(fin - a) < 0.3:
        return out
    sel = (t > t1 - 0.02) & (t < t_end)
    tt, pp = t[sel], p[sel]
    prog = (pp - a) / (fin - a)
    i10 = np.where(prog >= 0.1)[0]
    i90 = np.where(prog >= 0.9)[0]
    if len(i10) and len(i90):
        c10, c90 = tt[i10[0]], tt[i90[0]]
        out |= dict(c10=float(c10 - t1), c90=float(c90 - t1), dur_raw=float((c90 - c10) / 0.8))
        g = pp[(tt >= c10 - 0.005) & (tt <= c90 + 0.005)]
        out["gaps"] = int(np.isnan(g).sum())
        out["maxstep"] = float(np.nanmax(np.abs(np.diff(g)))) if len(g) > 2 else 0.0
    return out


def flux(x, fs, t1, lo=700.0, hi=6000.0, n=1024, hop=128):
    """Positive log-spectral flux (dB summed over bins, 700-6000 Hz): onset peak in
    [t1-5, t1+30] ms over the median in [t1-80, t1-8] ms."""
    a = int((t1 - 0.12) * fs)
    b = int((t1 + 0.06) * fs)
    a = max(a, 0)
    seg = x[a:b]
    if len(seg) < n * 2:
        return np.nan
    w = np.hanning(n)
    idx = np.arange(0, len(seg) - n, hop)
    S = np.abs(np.fft.rfft(np.stack([seg[i : i + n] * w for i in idx]), axis=1))
    fr = np.fft.rfftfreq(n, 1 / fs)
    sel = (fr > lo) & (fr < hi)
    L = 20 * np.log10(S[:, sel] + 1e-9)
    L = np.maximum(L, L.max() - 80)
    fl = np.concatenate([[0], np.maximum(np.diff(L, axis=0), 0).mean(1)])
    tc = (a + idx + n / 2) / fs
    base = np.median(fl[(tc > t1 - 0.08) & (tc < t1 - 0.008)])
    pk = fl[(tc > t1 - 0.005) & (tc < t1 + 0.03)]
    return float(pk.max() - base) if len(pk) else np.nan
