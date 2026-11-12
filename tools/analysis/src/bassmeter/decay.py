"""Per-partial amplitude envelopes and T60 fitting.

Envelope of a partial = |heterodyne at f_n, then Hann low-pass of length L|, with L about 5
periods of f0. Convolving an exponential with any kernel leaves it an exponential, so the log
slope is unbiased as long as the window sits wholly after the onset; fits therefore start at
t_on + L/2. The fit stops 40 dB below its start or 10 dB above the noise floor, whichever
comes first. A two-exponential model replaces the single one only if it is clearly better."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import least_squares
from scipy.signal import fftconvolve

LN1000 = float(np.log(1000.0))  # 60 dB in nepers: amplitude ratio 1000
DB_PER_NEPER = 20 / np.log(10)


@dataclass
class PartialDecay:
    n: int
    freq: float
    t60: float  # single-slope T60 (s); nan if not measurable
    t60_early: float = float("nan")  # two-stage only
    t60_late: float = float("nan")
    two_stage: bool = False
    range_db: float = 0.0  # dynamic range actually used for the fit
    start_db: float = float("nan")
    fit_rms_db: float = float("nan")
    note: str = ""


def partial_envelope(x: np.ndarray, sr: int, freq: float, win_s: float, hop_s: float = 0.005):
    """Amplitude envelope (linear, tone amplitude) at `freq`, sampled every hop_s.
    Returns (times_s, amp). Times are window centres."""
    n = len(x)
    L = max(int(win_s * sr) | 1, 31)
    w = np.hanning(L)
    w /= w.sum()
    ph = np.exp(-2j * np.pi * freq * np.arange(n) / sr)
    z = fftconvolve(x * ph, w, mode="same")
    hop = max(1, int(hop_s * sr))
    idx = np.arange(0, n, hop)
    return idx / sr, 2.0 * np.abs(z[idx])


def noise_floor_db(
    x: np.ndarray, sr: int, freqs: np.ndarray, win_s: float, t_a: float, t_b: float
) -> float:
    """Median projection level (dB) at inter-partial frequencies over [t_a, t_b]."""
    if len(freqs) < 2:
        return -120.0
    mids = 0.5 * (freqs[1:] + freqs[:-1])
    ia, ib = int(t_a * sr), int(t_b * sr)
    seg = x[ia:ib]
    vals = []
    for f in mids[:12]:
        _, a = partial_envelope(seg, sr, f, win_s, hop_s=0.01)
        L = int(win_s * sr)
        a = a[(L // 2) // int(0.01 * sr) + 1 : -((L // 2) // int(0.01 * sr)) - 1]
        if len(a):
            vals.append(np.median(a))
    if not vals:
        return -120.0
    return float(max(20 * np.log10(np.median(vals) + 1e-12), -140.0))


def _fit_line(t, y):
    A = np.vstack([np.ones_like(t), t]).T
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    r = y - A @ coef
    return coef, float(r @ r)


def _fit_piecewise(t, y, min_pts=6):
    best = None
    for k in range(min_pts, len(t) - min_pts):
        tb = t[k]
        A = np.vstack([np.ones_like(t), t, np.maximum(0, t - tb)]).T
        coef, *_ = np.linalg.lstsq(A, y, rcond=None)
        r = y - A @ coef
        rss = float(r @ r)
        if best is None or rss < best[0]:
            best = (rss, tb, coef)
    return best


def _two_exp(p, t):
    """log-amplitude (dB) of a1 e^{-al1 t} + a2 e^{-al2 t}; p = (db0, al1, ratio_db, al2)."""
    a1 = 10 ** (p[0] / 20)
    a2 = a1 * 10 ** (p[2] / 20)
    return 20 * np.log10(a1 * np.exp(-p[1] * t) + a2 * np.exp(-p[3] * t) + 1e-30)


def fit_decay(
    t: np.ndarray,
    db: np.ndarray,
    floor_db: float,
    max_range_db: float = 40.0,
    margin_db: float = 10.0,
    allow_two_stage: bool = True,
) -> dict:
    """Fit a decay curve (time s, level dB). Returns dict with t60 or t60_early/t60_late."""
    out = dict(
        t60=float("nan"),
        t60_early=float("nan"),
        t60_late=float("nan"),
        two_stage=False,
        range_db=0.0,
        start_db=float(db[0]) if len(db) else float("nan"),
        fit_rms_db=float("nan"),
        note="",
    )
    if len(t) < 8:
        out["note"] = "too few frames"
        return out
    # start at the peak of the first third of the curve (post-onset hump), then go down
    k0 = int(np.argmax(db[: max(3, len(db) // 3)]))
    lim = max(db[k0] - max_range_db, floor_db + margin_db)
    below = db[k0:] < lim
    k1 = len(db)
    for i in range(len(below) - 2):
        if below[i] and below[i + 1] and below[i + 2]:
            k1 = k0 + i
            break
    tt, yy = t[k0:k1], db[k0:k1]
    out["start_db"] = float(yy[0]) if len(yy) else out["start_db"]
    if len(tt) < 8 or yy[0] - yy[-1] < 6.0 and len(tt) < 12:
        out["note"] = "decay range < 6 dB"
        # still attempt a slope if there are enough points
        if len(tt) < 5:
            return out
    out["range_db"] = float(yy.max() - yy.min())
    coef, rss1 = _fit_line(tt - tt[0], yy)
    slope = coef[1]
    if slope < -1e-9:
        out["t60"] = float(-60.0 / slope)
    else:
        out["note"] = "non-decaying"
    out["fit_rms_db"] = float(np.sqrt(rss1 / len(tt)))
    if allow_two_stage and len(tt) >= 20 and out["range_db"] >= 20:
        best = _fit_piecewise(tt - tt[0], yy)
        if best is not None:
            rss2, tb, c = best
            s1, s2 = c[1], c[1] + c[2]
            seg1 = (tt - tt[0] <= tb).sum()
            seg2 = len(tt) - seg1
            if (
                rss1 > 4.0 * rss2
                and s1 < -1e-9
                and s2 < -1e-9
                and s1 / s2 > 1.5
                and seg1 >= 6
                and seg2 >= 6
                and rss2 / len(tt) < 4.0
            ):
                # refine with a sum-of-exponentials model
                a1_0 = -s1 / DB_PER_NEPER
                a2_0 = -s2 / DB_PER_NEPER
                p0 = [yy[0] + 0.5, a1_0, -25.0, a2_0]
                try:
                    r = least_squares(
                        lambda p: _two_exp(p, tt - tt[0]) - yy,
                        p0,
                        bounds=([-200, 1e-3, -80, 1e-3], [20, 500, 0, 500]),
                    )
                    al1, al2 = sorted([r.x[1], r.x[3]], reverse=True)
                    rss3 = float(np.sum(r.fun**2))
                    if rss3 < rss1 / 4.0 and al1 / al2 > 1.5:
                        out.update(
                            two_stage=True,
                            t60_early=float(LN1000 / al1),
                            t60_late=float(LN1000 / al2),
                            fit_rms_db=float(np.sqrt(rss3 / len(tt))),
                        )
                except Exception:  # pragma: no cover
                    pass
    return out


def measure_decays(
    x: np.ndarray,
    sr: int,
    t_on: float,
    t_end: float,
    f0: float,
    B: float,
    n_partials: int = 20,
    periods: float = 5.0,
) -> list[PartialDecay]:
    """Per-partial T60s for partials 1..n_partials of a note in x[t_on:t_end]."""
    win = periods / f0
    n = np.arange(1, n_partials + 1)
    freqs = n * f0 * np.sqrt(1 + B * n**2)
    ia = max(0, int((t_on - 2 * win) * sr))
    ib = min(len(x), int((t_end + 0.0) * sr))
    seg = x[ia:ib]
    off = (ia) * (1.0 / sr)
    t_fit0 = t_on + win / 2 + 0.005
    t_fit1 = t_end - win / 2
    span = t_fit1 - t_fit0
    floor = -140.0
    if span > 6 * win:
        floor = noise_floor_db(
            seg, sr, freqs[freqs < 0.45 * sr], win, t_fit1 - 0.25 * span - off, t_fit1 - off
        )
        # the floor measured from the tail can include real decay tails; guard against nonsense
    res: list[PartialDecay] = []
    for k, f in zip(n, freqs, strict=True):
        if f > 0.45 * sr:
            break
        t, a = partial_envelope(seg, sr, f, win)
        t = t + off
        m = (t >= t_fit0) & (t <= t_fit1)
        if m.sum() < 8:
            res.append(PartialDecay(int(k), float(f), float("nan"), note="segment too short"))
            continue
        db = 20 * np.log10(a[m] + 1e-12)
        r = fit_decay(t[m], db, floor)
        res.append(
            PartialDecay(
                int(k),
                float(f),
                r["t60"],
                r["t60_early"],
                r["t60_late"],
                r["two_stage"],
                r["range_db"],
                r["start_db"],
                r["fit_rms_db"],
                r["note"],
            )
        )
    return res
