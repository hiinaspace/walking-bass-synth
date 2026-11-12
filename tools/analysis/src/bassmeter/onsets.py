"""Onset detection that works for 41 Hz material (long, smooth envelopes)."""

from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy.ndimage import maximum_filter1d, uniform_filter1d
from scipy.signal import hilbert


def envelope(x: np.ndarray, sr: int, smooth_s: float = 0.006):
    """Hilbert envelope (linear) smoothed by a moving average; returns (t, env) at sr."""
    e = np.abs(hilbert(x))
    k = max(1, int(smooth_s * sr))
    e = uniform_filter1d(e, k)
    return np.arange(len(x)) / sr, e


def rms_envelope(x: np.ndarray, sr: int, win_s: float) -> np.ndarray:
    """Centred moving RMS. With win_s = one period of f0 the 41 Hz ripple is gone, at the price
    of not resolving rises faster than about that period."""
    k = max(3, int(win_s * sr))
    return np.sqrt(np.maximum(uniform_filter1d(x * x, k), 0.0))


def detect_onsets(
    x: np.ndarray,
    sr: int,
    rise_db: float = 6.0,
    min_gap_s: float = 0.06,
    floor_rel_db: float = -55.0,
) -> np.ndarray:
    """Onset times (s). An onset is a rise of >= rise_db in the smoothed envelope over the
    minimum of the preceding 40 ms, above floor_rel_db re the loudest part of the file.
    The reported time is where the envelope crosses 15% of the way (in dB) from that minimum
    to the local peak, which tracks the physical start of a plucked note."""
    pad = int(0.06 * sr)  # silence in front, so a file that starts mid-note still has an onset
    x = np.concatenate([np.zeros(pad), x])
    e = uniform_filter1d(np.abs(x), max(1, int(0.002 * sr)))  # |x|: Hilbert pre-rings
    # trailing max-hold over 25 ms (about one period of E1): a pulse-like 41 Hz waveform has a
    # Hilbert envelope that swings by more than the rise threshold within every period
    hold = int(0.025 * sr) | 1
    e = maximum_filter1d(e, hold, origin=(hold - 1) // 2)
    if len(e) == 0 or e.max() <= 0:
        return np.array([])
    db = 20 * np.log10(e / e.max() + 1e-9)
    hop = max(1, int(0.002 * sr))
    dbd = db[::hop]
    n_prev = int(0.04 / (hop / sr))
    padded = np.concatenate([np.full(n_prev, dbd[0]), dbd[:-1]])
    prev_min = sliding_window_view(padded, n_prev).min(axis=1)
    n_look = int(0.1 / (hop / sr))
    onsets = []
    i = n_prev
    last = -1e9
    while i < len(dbd) - 1:
        if (
            dbd[i] - prev_min[i] >= rise_db
            and dbd[i] > floor_rel_db
            and (i * hop / sr) - last >= min_gap_s
        ):
            # walk back to the local minimum before the rise
            j = i
            lo = max(0, i - n_prev)
            while j > lo and dbd[j - 1] <= dbd[j]:
                j -= 1
            seg_end = min(len(dbd), i + n_look)
            pk = j + int(np.argmax(dbd[j:seg_end]))
            level = dbd[j] + 0.15 * (dbd[pk] - dbd[j])
            k = j
            while k < pk and dbd[k] < level:
                k += 1
            t = (k * hop) * (1.0 / sr)
            onsets.append(t)
            last = t
            i = pk + 1
            continue
        i += 1
    return np.array(onsets) - pad * (1.0 / sr)
