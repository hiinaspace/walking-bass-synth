"""Small fundamental-frequency estimator for labelling reference samples.

Autocorrelation (via FFT) over one long window starting just after the attack, with the
first strong peak chosen (octave-error guard) and parabolic refinement of the lag.
Good enough to label a plucked-string note; not a general pitch tracker.
"""

from __future__ import annotations

import numpy as np


def to_mono(x: np.ndarray) -> np.ndarray:
    return x if x.ndim == 1 else x.mean(axis=1)


def onset_index(x: np.ndarray, sr: int, frac: float = 0.1) -> int:
    """First index where a 5 ms RMS envelope exceeds `frac` of its maximum."""
    hop = max(1, int(0.005 * sr))
    n = len(x) // hop
    if n == 0:
        return 0
    env = np.sqrt((x[: n * hop].reshape(n, hop) ** 2).mean(axis=1))
    if env.max() <= 0:
        return 0
    idx = int(np.argmax(env > frac * env.max()))
    return idx * hop


def midi_to_hz(m: float) -> float:
    return 440.0 * 2.0 ** ((m - 69.0) / 12.0)


def hz_to_midi(f: float) -> float:
    return 69.0 + 12.0 * np.log2(f / 440.0)


def estimate_f0(
    x: np.ndarray,
    sr: int,
    fmin: float = 28.0,
    fmax: float = 1000.0,
    skip_s: float = 0.25,
    win_s: float = 1.5,
    peak_frac: float = 0.8,
) -> tuple[float, float]:
    """Return (f0_hz, confidence). Confidence is the normalised autocorrelation at the chosen
    lag (0..1). Returns (nan, 0.0) if the signal is too short or silent.

    One long window starting `skip_s` after the onset (the attack transient and the fast body
    ringing are mostly gone by then), unbiased FFT autocorrelation, shortest-lag local maximum
    within `peak_frac` of the tallest, parabolic refinement.

    Known weakness (measured on the Iowa set): for notes above roughly D3 on a bass the strong
    body resonances (60-130 Hz) make a lag of several string periods look as good as the true
    one, and the result lands 1-2 octaves low. Callers should compare against the filename
    label and flag disagreements instead of trusting the number blindly.
    """
    x = to_mono(np.asarray(x, dtype=np.float64))
    start = onset_index(x, sr) + int(skip_s * sr)
    seg = x[start : start + int(win_s * sr)]
    lag_max = int(sr / fmin) + 2
    if len(seg) < 3 * lag_max // 2 or not np.any(seg):
        return float("nan"), 0.0
    seg = seg - seg.mean()
    n = len(seg)
    nfft = 1 << int(np.ceil(np.log2(2 * n)))
    spec = np.fft.rfft(seg, nfft)
    ac = np.fft.irfft(spec * np.conj(spec))[:n]
    ac = ac / (n - np.arange(n))  # unbiased
    ac = ac / ac[0]
    lo = max(2, int(sr / fmax))
    hi = min(lag_max, n - 2)
    if hi <= lo:
        return float("nan"), 0.0
    r = ac[lo : hi + 1]
    pk = np.where((r[1:-1] > r[:-2]) & (r[1:-1] >= r[2:]))[0] + 1
    if len(pk) == 0:
        return float("nan"), 0.0
    best = r[pk].max()
    if best <= 0:
        return float("nan"), 0.0
    lag = int(pk[r[pk] >= peak_frac * best][0]) + lo
    a, b, c = ac[lag - 1], ac[lag], ac[lag + 1]
    denom = a - 2 * b + c
    delta = float(np.clip(0.5 * (a - c) / denom, -1, 1)) if denom != 0 else 0.0
    return sr / (lag + delta), float(min(1.0, max(0.0, b)))


def _yin_frame(
    x: np.ndarray, sr: int, fmin: float, fmax: float, thr: float
) -> tuple[float, float] | None:
    """One YIN frame (de Cheveigne and Kawahara 2002): cumulative-mean-normalised difference
    function via FFT, first dip under `thr`, parabolic refinement. Returns (f0, dip depth)."""
    w = len(x) // 2
    tmax = min(int(sr / fmin) + 1, w - 2)
    tmin = max(2, int(sr / fmax))
    if tmax <= tmin + 2:
        return None
    nfft = 1 << int(np.ceil(np.log2(2 * len(x))))
    cs = np.concatenate([[0.0], np.cumsum(x**2)])
    r = np.fft.irfft(np.conj(np.fft.rfft(x[:w], nfft)) * np.fft.rfft(x, nfft), nfft)[: tmax + 2]
    tau = np.arange(tmax + 2)
    d = cs[w] + (cs[w + tau] - cs[tau]) - 2 * r
    d[0] = 0.0
    dn = np.ones_like(d)
    dn[1:] = d[1:] * tau[1:] / np.maximum(np.cumsum(d[1:]), 1e-30)
    t = None
    for i in range(tmin, tmax):
        if dn[i] < thr:
            while i + 1 <= tmax and dn[i + 1] < dn[i]:
                i += 1
            t = i
            break
    if t is None:
        return None
    a, b, c = dn[t - 1], dn[t], dn[t + 1]
    den = a - 2 * b + c
    delta = float(np.clip(0.5 * (a - c) / den, -1, 1)) if den != 0 else 0.0
    return sr / (t + delta), float(b)


def estimate_f0_yin(
    x: np.ndarray, sr: int, fmin: float = 28.0, fmax: float = 700.0, thr: float = 0.2
) -> tuple[float, float]:
    """Second, independent estimator: YIN on five 250 ms frames spread over the first second
    after the onset. Returns (f0_hz, agreement) where agreement is the fraction of frames that
    fall within ~3% of the median; (nan, 0.0) unless at least two frames agree. Unlike the
    long-window autocorrelation it does not smear across the decay, and it refuses to answer
    on damped or body-resonance-dominated notes instead of returning a wrong octave."""
    x = to_mono(np.asarray(x, dtype=np.float64))
    st = onset_index(x, sr)
    found = []
    for s0 in (0.05, 0.15, 0.3, 0.5, 0.8):
        seg = x[st + int(s0 * sr) : st + int(s0 * sr) + int(0.25 * sr)]
        if len(seg) < int(0.2 * sr) or not np.any(seg):
            continue
        r = _yin_frame(seg - seg.mean(), sr, fmin, fmax, thr)
        if r:
            found.append(r[0])
    if len(found) < 2:
        return float("nan"), 0.0
    lg = np.log2(found)
    good = lg[np.abs(lg - np.median(lg)) < 0.04]
    if len(good) < 2:
        return float("nan"), 0.0
    return float(np.exp2(good.mean())), float(len(good) / 5)


def spectral_peak(x: np.ndarray, sr: int, lo: float = 25.0, hi: float = 400.0) -> float:
    """Frequency of the strongest spectral peak in `lo..hi` Hz over the first 0.5 s after the
    onset. For damped notes (no string pitch) this is a body resonance, not the note."""
    x = to_mono(np.asarray(x, dtype=np.float64))
    seg = x[onset_index(x, sr) : onset_index(x, sr) + int(0.5 * sr)]
    if len(seg) < int(0.1 * sr) or not np.any(seg):
        return float("nan")
    seg = (seg - seg.mean()) * np.hanning(len(seg))
    n = 1 << 17
    s = np.abs(np.fft.rfft(seg, n))
    fr = np.fft.rfftfreq(n, 1 / sr)
    m = (fr >= lo) & (fr <= hi)
    return float(fr[m][int(np.argmax(s[m]))])
