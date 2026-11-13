"""Per-note onset measures: partial envelopes, broadband envelope, noise burst, decay stages.

Every function works on one note (a mono array starting a little before the note), so no whole
file is ever held in memory.

Partial envelopes (`partial_fit`): the first `K` partials over 0-250 ms after the onset are fitted
as a sum of tones with a per-partial delayed critically-damped rise, exponential decay and a
common onset glide; amplitudes are solved linearly (variable projection) for each choice of the
nonlinear parameters. A heterodyne envelope cannot do this at low pitch: separating partials
f0 apart needs a window of about a period (24 ms at E1), as long as the rise itself.

    env_n(t) = |a_n| * g((t - d_n) / tau_n) * exp(-alpha_n t),   g(u) = 1 - (1 + u) e^-u (u > 0)
    phase_n(t) = 2 pi f_n (t + gamma tau_g (1 - exp(-t / tau_g)))

g's 10-90 % rise is 3.36 tau; it is the step response of two equal one-pole lags (a resonator
ring-up has the same shape at its own frequency).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import soundfile as sf
from scipy.optimize import least_squares
from scipy.signal import butter, sosfilt, sosfiltfilt

K_FIT = 16  # partials fitted (the first 12 are reported; the rest absorb leakage)
K_REP = 12
T_FIT = 0.25  # s after onset
PRE = 0.03  # s read before the nominal note time


def hz(written: int) -> float:
    """Written 40 sounds E1."""
    return 440.0 * 2 ** ((written - 12 - 69) / 12)


def read_note(path, t_nom: float, dur: float = 1.6, pre: float = PRE) -> tuple[np.ndarray, int]:
    fs = sf.info(str(path)).samplerate
    s0 = max(0, int((t_nom - pre) * fs))
    x, _ = sf.read(str(path), start=s0, stop=s0 + int((dur + pre) * fs), always_2d=True)
    return x.mean(1), fs


def onset(x: np.ndarray, fs: int, frac: float = 0.005) -> int:
    """First sample where |x| reaches frac of the peak over the first 0.4 s of sound."""
    a = np.abs(x)
    pk = a[: int(0.45 * fs)].max()
    return int(np.argmax(a > frac * pk))


def env_db(x: np.ndarray, fs: int, win_s: float = 0.002, hop_s: float = 0.0005):
    w = int(win_s * fs)
    h = int(hop_s * fs)
    c = np.concatenate([[0.0], np.cumsum(x * x)])
    idx = np.arange(0, len(x) - w, h)
    e = (c[idx + w] - c[idx]) / w
    return (idx + w / 2) / fs, 10 * np.log10(e + 1e-30)


def broadband(x: np.ndarray, fs: int, on: int) -> dict:
    """1 ms hop, 5 ms RMS envelope after onset: time of maximum in 0-150 ms, 10/90 % times
    (amplitude), first local maximum above half the 0-150 ms maximum."""
    y = x[on : on + int(0.3 * fs)]
    t, e = env_db(y, fs, 0.005, 0.001)
    m = t <= 0.15
    a = 10 ** (e / 20)
    amax = a[m].max()
    ipk = int(np.argmax(a[m]))
    t10 = t[np.argmax(a > 0.1 * amax)]
    t90 = t[np.argmax(a > 0.9 * amax)]
    first = ipk
    for i in range(1, ipk + 1):
        if a[i] > 0.5 * amax and a[i] >= a[i - 1] and a[i] >= a[i + 1]:
            first = i
            break
    return dict(t_peak=t[ipk], t_first=t[first], t10=t10, t90=t90, t=t, env=e)


def bands(x: np.ndarray, fs: int, on: int, f0: float) -> dict:
    """Pre-phase and noise: onset of the low band (< 4 f0) vs the 3-10 kHz band, both causal;
    levels in windows re the broadband 100-150 ms level."""
    lo = sosfilt(butter(4, min(4 * f0, 1000), "lp", fs=fs, output="sos"), x)
    hi = sosfilt(butter(4, [3000, 10000], "bp", fs=fs, output="sos"), x)
    s = slice(max(0, on - int(0.01 * fs)), on + int(0.3 * fs))
    lo_, hi_ = lo[s], hi[s]
    off = on - s.start

    def first(y, frac):
        a = np.abs(y)
        return (int(np.argmax(a > frac * a.max())) - off) / fs

    ref = np.mean(x[on + int(0.1 * fs) : on + int(0.15 * fs)] ** 2)

    def lev(y, a, b):
        return 10 * np.log10(np.mean(y[off + int(a * fs) : off + int(b * fs)] ** 2) / ref + 1e-30)

    return dict(
        t_lo10=first(lo_, 0.1),
        t_lo50=first(lo_, 0.5),
        t_hi10=first(hi_, 0.1),
        hi_0_5=lev(hi_, 0, 0.005),
        hi_5_15=lev(hi_, 0.005, 0.015),
        hi_15_40=lev(hi_, 0.015, 0.04),
        hi_100_150=lev(hi_, 0.1, 0.15),
        ref_db=10 * np.log10(ref + 1e-30),
    )


def partial_freqs(x: np.ndarray, fs: int, on: int, f0: float, k: int = K_FIT) -> np.ndarray:
    """Partial frequencies from 0.25-1.2 s after onset: zero-padded FFT peak + parabolic."""
    seg = x[on + int(0.25 * fs) : on + int(1.2 * fs)]
    m = len(seg)
    nf = 1 << int(math.ceil(math.log2(8 * m)))
    X = np.log(np.abs(np.fft.rfft(seg * np.hanning(m), nf)) + 1e-30)
    df = fs / nf
    out = []
    for n in range(1, k + 1):
        fe = n * f0 * math.sqrt(1 + 1e-4 * n * n)
        a, b = int((fe - 0.25 * f0) / df), int((fe + 0.25 * f0) / df)
        i = a + int(np.argmax(X[a:b]))
        d = 0.5 * (X[i - 1] - X[i + 1]) / (X[i - 1] - 2 * X[i] + X[i + 1])
        out.append((i + d) * df)
    return np.array(out)


def rise(u: np.ndarray) -> np.ndarray:
    v = np.clip(u, 0, None)
    return np.where(u > 0, 1 - (1 + v) * np.exp(-v), 0.0)


@dataclass
class Fit:
    f: np.ndarray  # partial freqs
    amp: np.ndarray  # complex amplitude (asymptote of the rise, at t = 0 of the decay)
    d: np.ndarray  # delay, s
    tau: np.ndarray  # rise time constant, s
    alpha: np.ndarray  # decay, 1/s
    gamma: float  # fractional pitch offset at onset
    tau_g: float  # glide time constant, s
    rel_resid_db: float

    def env(self, t: np.ndarray) -> np.ndarray:
        """(K, len(t)) envelope magnitudes."""
        return (
            np.abs(self.amp)[:, None]
            * rise((t[None, :] - self.d[:, None]) / self.tau[:, None])
            * np.exp(-self.alpha[:, None] * t[None, :])
        )


def _cols(t, f, d, tau, alpha, gamma, tau_g):
    ph = 2 * np.pi * f[:, None] * (t + gamma * tau_g * (1 - np.exp(-t / tau_g)))[None, :]
    e = rise((t[None, :] - d[:, None]) / tau[:, None]) * np.exp(-alpha[:, None] * t[None, :])
    return np.concatenate([e * np.cos(ph), e * np.sin(ph)]).T


def partial_fit(x: np.ndarray, fs: int, on: int, f0: float, k: int = K_FIT) -> Fit:
    f = partial_freqs(x, fs, on, f0, k)
    fc = (k + 0.6) * f0
    q = max(1, int(fs / (2.6 * fc)))
    s0 = on - int(0.005 * fs)
    a = max(0, s0 - int(0.05 * fs))
    seg = x[a : on + int((T_FIT + 0.05) * fs)]
    seg = sosfiltfilt(butter(10, fc, "lp", fs=fs, output="sos"), seg)[s0 - a :]
    seg = seg[: int((T_FIT + 0.005) * fs)][::q]
    fsd = fs / q
    t = np.arange(len(seg)) / fsd - 0.005
    y = seg / np.sqrt(np.mean(seg**2))

    def split(p):
        return (
            p[:k],
            p[k : 2 * k],
            p[2 * k : 3 * k],
            np.exp(p[3 * k : 4 * k]),
            p[4 * k : 5 * k],
            p[5 * k],
            np.exp(p[5 * k + 1]),
        )

    def parts(p):
        ca, cb, d, tau, al, g, tg = split(p)
        eg = np.exp(-t / tg)
        ph = 2 * np.pi * f[:, None] * (t + g * tg * (1 - eg))[None, :]
        u = (t[None, :] - d[:, None]) / tau[:, None]
        pos = u > 0
        uc = np.where(pos, u, 0.0)
        ex = np.exp(-uc)
        r = np.where(pos, 1 - (1 + uc) * ex, 0.0)
        dr = np.where(pos, uc * ex, 0.0)  # dg/du
        dec = np.exp(-al[:, None] * t[None, :])
        cs, sn = np.cos(ph), np.sin(ph)
        osc = ca[:, None] * cs + cb[:, None] * sn
        return ca, cb, d, tau, al, g, tg, eg, ph, u, r, dr, dec, cs, sn, osc

    def resid(p):
        *_, r, dr, dec, cs, sn, osc = parts(p)
        return (r * dec * osc).sum(0) - y

    def jac(p):
        ca, cb, d, tau, al, g, tg, eg, ph, u, r, dr, dec, cs, sn, osc = parts(p)
        e = r * dec
        J = np.empty((len(t), 5 * k + 2))
        J[:, :k] = (e * cs).T
        J[:, k : 2 * k] = (e * sn).T
        J[:, 2 * k : 3 * k] = (dr * (-1 / tau[:, None]) * dec * osc).T
        J[:, 3 * k : 4 * k] = (dr * (-u) * dec * osc).T
        J[:, 4 * k : 5 * k] = (-t[None, :] * e * osc).T
        dosc = e * (-ca[:, None] * sn + cb[:, None] * cs) * 2 * np.pi * f[:, None]
        J[:, 5 * k] = (dosc * (tg * (1 - eg))[None, :]).sum(0)
        dphi_dtg = g * (1 - eg - (t / tg) * eg) * tg  # d/d(ln tg) of g tg (1 - e^{-t/tg})
        J[:, 5 * k + 1] = (dosc * dphi_dtg[None, :]).sum(0)
        return J

    best = None
    for tau0 in (0.003, 0.012):
        nl = np.concatenate([np.zeros(k), np.full(k, tau0), np.full(k, 3.0)])
        A0 = _cols(t, f, nl[:k], nl[k : 2 * k], nl[2 * k :], 0.0, 0.03)
        c0, *_ = np.linalg.lstsq(A0, y, rcond=None)
        p0 = np.concatenate(
            [
                c0[:k],
                c0[k:],
                np.zeros(k),
                np.full(k, math.log(tau0)),
                np.full(k, 3.0),
                [0.0, math.log(0.03)],
            ]
        )
        big = np.full(2 * k, np.inf)
        lb = np.concatenate(
            [
                -big,
                np.full(k, -0.004),
                np.full(k, math.log(2e-4)),
                np.full(k, -10.0),
                [-0.03, math.log(0.003)],
            ]
        )
        ub = np.concatenate(
            [
                big,
                np.full(k, 0.04),
                np.full(k, math.log(0.1)),
                np.full(k, 80.0),
                [0.03, math.log(0.5)],
            ]
        )
        r = least_squares(resid, p0, jac=jac, bounds=(lb, ub), x_scale="jac", max_nfev=300)
        if best is None or r.cost < best.cost:
            best = r
    ca, cb, d, tau, al, g, tg = split(best.x)
    amp = (ca - 1j * cb) * np.sqrt(np.mean(seg**2))
    rr = 10 * np.log10(np.mean(best.fun**2) / np.mean(y**2))
    return Fit(f, amp, d, tau, al, float(g), float(tg), float(rr))


def heterodyne(
    x: np.ndarray,
    fs: int,
    on: int,
    f: float,
    f0: float,
    periods: float = 4,
    t_end: float = 1.4,
    hop: float = 0.01,
):
    """Level (dB) of one partial over time with a Hann window of `periods` periods (>= 25 ms)."""
    w = max(int(periods / f0 * fs), int(0.025 * fs))
    win = np.hanning(w)
    win /= win.sum()
    ts, lv = [], []
    for c in np.arange(on + w // 2, on + int(t_end * fs) - w // 2, int(hop * fs)):
        s = x[c - w // 2 : c - w // 2 + w]
        if len(s) < w:
            break
        z = np.sum(s * win * np.exp(-2j * np.pi * f * np.arange(w) / fs))
        ts.append((c - on) / fs)
        lv.append(20 * np.log10(2 * abs(z) + 1e-30))
    return np.array(ts), np.array(lv)


def decay_stages(x, fs, on, fit: Fit, f0: float, k: int = K_REP) -> np.ndarray:
    """Per partial: slope dB/s over 0.06-0.25 s and 0.4-1.3 s from a heterodyne track."""
    out = np.full((k, 2), np.nan)
    for n in range(k):
        t, lv = heterodyne(x, fs, on, fit.f[n], f0)
        for j, (a, b) in enumerate(((0.06, 0.25), (0.4, 1.3))):
            m = (t >= a) & (t <= b)
            if m.sum() > 4 and lv[m].max() > lv.max() - 45:
                out[n, j] = np.polyfit(t[m], lv[m], 1)[0]
    return out


def measures(fit: Fit, k: int = K_REP) -> dict:
    """Per partial: time of envelope maximum and 50 % time (re onset) on 0-200 ms; the
    10-90 % rise of the rise term alone (3.36 tau) plus its delay."""
    t = np.arange(0, 0.2, 2e-4)
    e = fit.env(t)[:k]
    tpk = t[np.argmax(e, 1)]
    t50 = np.array([t[np.argmax(row >= 0.5 * row.max())] for row in e])
    return dict(t_peak=tpk, t50=t50, rise1090=3.36 * fit.tau[:k], d=fit.d[:k])


def shape_db(fit: Fit, k: int = K_REP, t_ref=(0.12, 0.15), floor: float = -40.0):
    """Envelope in dB on 0-150 ms (1 ms grid), each partial re its own 120-150 ms mean."""
    t = np.arange(0, 0.1505, 0.001)
    e = fit.env(t)[:k]
    m = (t >= t_ref[0]) & (t <= t_ref[1])
    ref = e[:, m].mean(1, keepdims=True)
    return t, np.maximum(20 * np.log10(e / (ref + 1e-30) + 1e-30), floor)
