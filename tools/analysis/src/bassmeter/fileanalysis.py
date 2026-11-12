"""Whole-file measurements: LTAS, DC, finite check, clicks, level statistics."""

from __future__ import annotations

import numpy as np
from scipy.ndimage import median_filter
from scipy.signal import butter, sosfiltfilt


def sixth_octave_grid(fmin: float = 30.0, fmax: float = 8000.0):
    k0 = int(np.floor(6 * np.log2(fmin / 1000.0)))
    k1 = int(np.ceil(6 * np.log2(fmax / 1000.0)))
    centers = 1000.0 * 2.0 ** (np.arange(k0, k1 + 1) / 6.0)
    centers = centers[(centers >= fmin * 0.99) & (centers <= fmax * 1.01)]
    return centers


def ltas(x: np.ndarray, sr: int, nfft: int = 32768, active_db: float = 50.0):
    """Long-term average spectrum on a 1/6-octave grid. Power averaged over frames whose
    RMS is within `active_db` of the loudest frame (silence is excluded), summed inside each
    band. Returns (centers_hz, level_dB) where level is band power in dB re full scale
    (a full-scale sine alone in a band reads -3 dB)."""
    hop = nfft // 4
    if len(x) < nfft:
        x = np.concatenate([x, np.zeros(nfft - len(x))])
    w = np.hanning(nfft)
    idx = np.arange(0, len(x) - nfft + 1, hop)
    frames = np.stack([x[i : i + nfft] for i in idx])
    rms = np.sqrt(np.mean(frames**2, axis=1))
    keep = rms > rms.max() * 10 ** (-active_db / 20) if rms.max() > 0 else rms > -1
    if not keep.any():
        keep[:] = True
    P = np.abs(np.fft.rfft(frames[keep] * w, axis=1)) ** 2
    psd = P.mean(axis=0) / (w**2).sum() / 1.0  # power per bin (sum over bins = mean square)
    psd[1:-1] *= 2
    freqs = np.fft.rfftfreq(nfft, 1 / sr)
    centers = sixth_octave_grid()
    lo = centers * 2 ** (-1 / 12)
    hi = centers * 2 ** (1 / 12)
    out = np.zeros(len(centers))
    cum = np.concatenate([[0.0], np.cumsum(psd)])
    df = freqs[1] - freqs[0]
    for i, (a, b) in enumerate(zip(lo, hi, strict=True)):
        # fractional-bin edges via linear interpolation of the cumulative sum
        ca = np.interp(a / df, np.arange(len(cum)) - 0.5, cum)
        cb = np.interp(b / df, np.arange(len(cum)) - 0.5, cum)
        out[i] = cb - ca
    return centers, 10 * np.log10(out + 1e-20)


def level_stats(x: np.ndarray, sr: int) -> dict:
    x = np.nan_to_num(x)
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    rms = float(np.sqrt(np.mean(x**2))) if len(x) else 0.0
    hop = int(0.05 * sr)
    n = len(x) // hop
    if n > 0:
        fr = np.sqrt(np.mean(x[: n * hop].reshape(n, hop) ** 2, axis=1))
        fr_db = 20 * np.log10(fr + 1e-12)
        act = fr_db[fr_db > fr_db.max() - 60]
        pct = {f"p{p}": float(np.percentile(act, p)) for p in (10, 50, 90)}
    else:
        pct = {}
    db = lambda v: float(20 * np.log10(v + 1e-12))  # noqa: E731
    return dict(
        peak_dbfs=db(peak),
        rms_dbfs=db(rms),
        crest_db=db(peak) - db(rms),
        clipped_samples=int(np.sum(np.abs(x) >= 0.999)),
        short_term_rms_dbfs_50ms=pct,
        duration_s=len(x) / sr,
    )


def detect_clicks(
    x: np.ndarray,
    sr: int,
    hp_hz: float = 1500.0,
    ratio: float = 25.0,
    abs_floor: float = 2e-4,
    merge_s: float = 0.003,
):
    """Isolated broadband spikes and sample discontinuities.

    The signal is high-passed (4th order, zero phase, 1.5 kHz) so that bass notes vanish and a
    click, which has a flat or 1/f spectrum, remains. A candidate is a local peak of |hp| that is
    `ratio` times the larger of the median |hp| in the 20 ms before and after it (excluding 2 ms
    around it). Using the larger neighbour rejects note onsets, whose high-frequency content
    keeps going after the peak, and accepts clicks, whose surroundings stay quiet.
    Returns list of dicts {time_s, amplitude, ratio}."""
    x = np.nan_to_num(x)
    if len(x) < int(0.05 * sr):
        return []
    sos = butter(4, hp_hz, "highpass", fs=sr, output="sos")
    h = np.abs(sosfiltfilt(sos, x))
    w = int(0.02 * sr)
    # medians of |h| in 20 ms blocks (cheap, block-based) then looked up before/after
    blk = max(1, int(0.002 * sr))
    nb = len(h) // blk
    bm = np.median(h[: nb * blk].reshape(nb, blk), axis=1)
    bm = median_filter(bm, size=3, mode="nearest")
    cand = np.where(h > abs_floor)[0]
    clicks = []
    last = -(10**9)
    # restrict to local peaks above a global-ish threshold for speed
    if len(cand) == 0:
        return clicks
    pk = cand[
        (h[cand] >= h[np.maximum(cand - 1, 0)]) & (h[cand] >= h[np.minimum(cand + 1, len(h) - 1)])
    ]
    nbw = max(1, w // blk)
    for i in pk:
        # make sure it is the maximum in +-1 ms
        a, b = max(0, i - blk // 2), min(len(h), i + blk // 2 + 1)
        if h[i] < h[a:b].max():
            continue
        bi = i // blk
        pre = bm[max(0, bi - nbw - 1) : max(0, bi - 1)]
        post = bm[bi + 2 : bi + 2 + nbw]
        sides = [v.mean() for v in (pre, post) if len(v)]
        if not sides:
            continue
        ctx = max(sides)
        r = h[i] / (ctx + 1e-9)
        if r >= ratio:
            if i - last < int(merge_s * sr):
                if h[i] > clicks[-1]["amplitude"]:
                    clicks[-1].update(time_s=float(i / sr), amplitude=float(h[i]), ratio=float(r))
                continue
            clicks.append(dict(time_s=float(i / sr), amplitude=float(h[i]), ratio=float(r)))
            last = i
    return clicks
