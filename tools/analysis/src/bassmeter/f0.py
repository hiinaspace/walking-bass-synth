"""Steady-note f0 and inharmonicity: spectral peak picking + joint (f0, B) fit.

Model: f_n = n * f0 * sqrt(1 + B n^2). Peaks come from a Hann-windowed, heavily zero-padded
FFT over a window long enough to resolve 41 Hz partials; each peak is refined by a parabola
through the log magnitude. For a decaying sinusoid under a symmetric window the magnitude peak
stays at the true frequency, so decay does not bias the estimate."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import least_squares


@dataclass
class F0Result:
    f0: float
    B: float
    n: np.ndarray  # partial numbers used in the fit
    freqs: np.ndarray  # measured partial frequencies (Hz)
    amps_db: np.ndarray  # measured partial levels (dB re full scale, tone amplitude)
    f0_sigma_cents: float = float("nan")
    window: tuple[float, float] = (0.0, 0.0)
    ok: bool = True
    notes: list[str] = field(default_factory=list)


def _spectrum(seg: np.ndarray, sr: int, pad: int = 16):
    n = len(seg)
    w = np.hanning(n)
    nfft = int(2 ** np.ceil(np.log2(n * pad)))
    spec = np.fft.rfft(seg * w, nfft)
    mag = np.abs(spec) * 2.0 / w.sum()  # tone amplitude
    freqs = np.fft.rfftfreq(nfft, 1.0 / sr)
    return freqs, mag


def _refine_peak(freqs: np.ndarray, mag: np.ndarray, i: int) -> tuple[float, float]:
    if i <= 0 or i >= len(mag) - 1:
        return float(freqs[i]), float(mag[i])
    a, b, c = np.log(mag[i - 1] + 1e-30), np.log(mag[i] + 1e-30), np.log(mag[i + 1] + 1e-30)
    den = a - 2 * b + c
    d = 0.0 if den == 0 else 0.5 * (a - c) / den
    d = float(np.clip(d, -1, 1))
    df = freqs[1] - freqs[0]
    return float(freqs[i] + d * df), float(np.exp(b - 0.25 * (a - c) * d))


def _floor_db(db: np.ndarray, freqs: np.ndarray, sr: int) -> float:
    """Spectral floor: median level, but never more than 90 dB under the loudest peak (a
    noiseless render has a median at the window's sidelobe floor, which is meaningless)."""
    med = float(np.median(db[(freqs > 20) & (freqs < min(4000, 0.45 * sr))]))
    return max(med, float(db.max()) - 90.0)


def coarse_f0(
    x: np.ndarray, sr: int, fmin: float = 35.0, fmax: float = 400.0, n_harm: int = 12
) -> float:
    """Harmonic-comb f0 guess for a steady note segment (no prior needed).

    Score(f) = mean over n of S(n f) minus the mean of S at the half-way points (n +- 1/2) f,
    on the spectrum S compressed to 0..1 between the noise floor and the loudest peak. The
    negative teeth matter when the window is so short that partial main lobes overlap (4
    periods or fewer): a lump-matching comb at a wrong sub-multiple of f0 then scores almost as
    well as the right one."""
    freqs, mag = _spectrum(x, sr, pad=4)
    db = 20 * np.log10(mag + 1e-12)
    floor = _floor_db(db, freqs, sr)
    # compressed spectrum, linear in dB between the floor and the loudest peak: every partial
    # counts, however weak (so a weak fundamental or quiet upper partials do not let a
    # sub-octave comb win)
    mag = np.clip((db - floor) / max(db.max() - floor, 1.0), 0.0, 1.0)
    cands = fmin * 2.0 ** (np.arange(0, np.log2(fmax / fmin), 1 / 240))

    def at(f):
        return np.interp(f, freqs, mag)

    score = np.zeros(len(cands))
    for n in range(1, n_harm + 1):
        valid = (n + 0.5) * cands < sr * 0.45
        pos = at(n * cands)
        neg = 0.5 * (at((n - 0.5) * cands) + at((n + 0.5) * cands))
        score += np.where(valid, pos - neg, 0.0)
    score /= n_harm
    best = score.max()
    ok = np.where(score >= 0.85 * best)[0]
    j = ok[0]  # prefer the lowest candidate that is nearly as good (octave-up ambiguity)
    while j + 1 < len(score) and score[j + 1] >= score[j]:
        j += 1
    return float(cands[j])


def fit_f0_B(freqs: np.ndarray, n: np.ndarray, f0_init: float, with_B: bool = True):
    """Least-squares (f0, B) from partial frequencies. Returns f0, B."""
    if len(n) < 3 or not with_B:
        f0 = float(np.median(freqs / n)) if len(n) else f0_init
        return f0, 0.0

    def res(p):
        f0, B = p[0], p[1] * 1e-4
        return n * f0 * np.sqrt(1.0 + B * n**2) - freqs

    r = least_squares(res, [f0_init, 0.0], x_scale=[f0_init * 1e-3, 1.0])
    return float(r.x[0]), float(r.x[1] * 1e-4)


def measure_f0_B(
    x: np.ndarray,
    sr: int,
    t_on: float,
    t_end: float,
    nominal_hz: float | None = None,
    max_partials: int = 24,
    delay: float = 0.04,
    max_len: float = 0.6,
) -> F0Result:
    """f0 and B of the note sounding in x between t_on and t_end (seconds).

    The analysis window starts `delay` after the onset (to skip the transient) and is up to
    `max_len` long, but never shorter than ~6 periods unless the note ends sooner."""
    guess = nominal_hz
    t0 = t_on + delay
    avail = t_end - t0
    if guess is not None:
        need = 6.0 / guess
    else:
        need = 0.15
    length = min(max_len, avail)
    notes: list[str] = []
    if length < need:
        notes.append(f"short window ({length * 1000:.0f} ms < {need * 1000:.0f} ms wanted)")
    if length < 0.03:
        return F0Result(
            float("nan"),
            float("nan"),
            np.array([]),
            np.array([]),
            np.array([]),
            window=(t0, t0 + length),
            ok=False,
            notes=notes + ["no data"],
        )
    i0 = int(t0 * sr)
    seg = x[i0 : i0 + int(length * sr)]
    freqs, mag = _spectrum(seg, sr)
    db = 20 * np.log10(mag + 1e-12)
    df = freqs[1] - freqs[0]
    if guess is None:
        guess = coarse_f0(seg, sr)
    f0, B = guess, 0.0
    ns, fs, As = [], [], []
    floor_db = _floor_db(db, freqs, sr)
    for n in range(1, max_partials + 1):
        pred = n * f0 * np.sqrt(1 + B * n * n)
        if pred > 0.45 * sr:
            break
        half = 0.3 * f0
        lo, hi = int((pred - half) / df), int((pred + half) / df) + 1
        lo = max(lo, 1)
        if hi - lo < 3:
            continue
        # strongest local maximum nearest the prediction among prominent ones
        sub = mag[lo:hi]
        pk = np.where((sub[1:-1] >= sub[:-2]) & (sub[1:-1] >= sub[2:]))[0] + 1
        if len(pk) == 0:
            continue
        cand = lo + pk
        lev = db[cand]
        good = lev > floor_db + 15
        if not good.any():
            continue
        cand = cand[good]
        lev = lev[good]
        # nearest to prediction weighted toward strong peaks
        j = int(np.argmin(np.abs(freqs[cand] - pred)))
        # but if a much stronger peak exists within 1/3 of the window, take it
        strongest = np.argmax(lev)
        if lev[strongest] > lev[j] + 20 and abs(freqs[cand[strongest]] - pred) < 0.2 * f0:
            j = strongest
        fpk, apk = _refine_peak(freqs, mag, int(cand[j]))
        ns.append(n)
        fs.append(fpk)
        As.append(apk)
        if len(ns) >= 3:
            f0, B = fit_f0_B(np.array(fs), np.array(ns), f0)
            B = max(B, 0.0)
    n_arr, f_arr, a_arr = np.array(ns), np.array(fs), np.array(As)
    if len(n_arr) < 2:
        return F0Result(
            float("nan"),
            float("nan"),
            n_arr,
            f_arr,
            20 * np.log10(a_arr + 1e-12),
            window=(t0, t0 + length),
            ok=False,
            notes=notes + ["fewer than 2 partials found"],
        )
    # final robust refit: drop gross outliers once
    f0, B = fit_f0_B(f_arr, n_arr, f0)
    pred = n_arr * f0 * np.sqrt(1 + B * n_arr**2)
    resid = f_arr - pred
    if len(n_arr) >= 5:
        mad = 1.4826 * np.median(np.abs(resid - np.median(resid))) + 1e-9
        keep = np.abs(resid) < max(5 * mad, 0.02 * df * 16)
        if keep.sum() >= 4 and not keep.all():
            n_arr, f_arr, a_arr = n_arr[keep], f_arr[keep], a_arr[keep]
            f0, B = fit_f0_B(f_arr, n_arr, f0)
            pred = n_arr * f0 * np.sqrt(1 + B * n_arr**2)
            resid = f_arr - pred
    sigma = float(np.std(resid)) if len(resid) > 3 else float("nan")
    sig_c = (
        1200 * np.log2(1 + sigma / f0 / np.sqrt(max(len(n_arr), 1))) if sigma == sigma else sigma
    )
    if nominal_hz is not None and abs(1200 * np.log2(f0 / nominal_hz)) > 150:
        notes.append("f0 more than 150 cents from nominal: check octave / pitch assignment")
    return F0Result(
        f0, B, n_arr, f_arr, 20 * np.log10(a_arr + 1e-12), sig_c, (t0, t0 + length), True, notes
    )
