"""Harmonic analysis of isolated plucked notes: per-partial frequency, level and decay."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import fftconvolve

A4 = 440.0
TRANSPOSE = -12  # written 40 sounds E1


def key_hz(key: int) -> float:
    return A4 * 2 ** ((key + TRANSPOSE - 69) / 12)


def load(path: Path) -> tuple[np.ndarray, int]:
    """Returns (samples, channels) as float64 2-D, and the sample rate."""
    x, sr = sf.read(str(path), always_2d=True)
    return x.astype(np.float64), sr  # samples, rate


def probes(midi_dir: Path) -> dict[str, list[tuple[int, int, int, int]]]:
    return {
        k: [tuple(n) for n in v]
        for k, v in json.loads((midi_dir / "probes.json").read_text()).items()
    }


def find_onset(x: np.ndarray, sr: int, t_nom: float, window: float = 0.08) -> float:
    """First sample after t_nom where |x| reaches 5 % of the local peak, backed off to 0.5 %."""
    s0 = int(t_nom * sr)
    seg = np.abs(x[s0 : s0 + int(0.4 * sr)])
    if seg.size == 0 or seg.max() <= 0:
        return t_nom
    pk = seg.max()
    k = int(np.argmax(seg[: int(window * sr)] > 0.05 * pk))
    j = k
    while j > 0 and seg[j] > 0.005 * pk:
        j -= 1
    return (s0 + j) * (1.0 / sr)


@dataclass
class Partials:
    f0: float
    B: float
    n: np.ndarray  # harmonic numbers
    freq: np.ndarray  # measured partial frequencies, Hz
    t: np.ndarray  # frame times after onset, s
    amp: np.ndarray  # (len(n), len(t)) complex amplitude (peak, not rms)
    level_db: np.ndarray = field(default_factory=lambda: np.array([]))  # fitted level at t_ref
    decay_dbs: np.ndarray = field(default_factory=lambda: np.array([]))  # fitted slope dB/s
    ok: np.ndarray = field(default_factory=lambda: np.array([]))  # fit usable
    floor_db: float = -200.0


def _peak(freqs, mag, lo, hi):
    i0, i1 = np.searchsorted(freqs, [lo, hi])
    if i1 - i0 < 3:
        return None
    i = i0 + int(np.argmax(mag[i0:i1]))
    if i <= 0 or i >= len(mag) - 1:
        return None
    a, b, c = np.log(mag[i - 1 : i + 2] + 1e-30)
    d = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
    return freqs[i] + d * (freqs[1] - freqs[0]), float(np.exp(b - 0.25 * (a - c) * d))


def find_partials(
    x: np.ndarray,
    sr: int,
    t_on: float,
    nominal: float,
    fmax: float = 6000.0,
    win: tuple[float, float] = (0.06, 0.9),
) -> tuple[float, float, np.ndarray, np.ndarray]:
    """Measure partial frequencies by walking up the spectrum from the nominal f0."""
    s = int((t_on + win[0]) * sr)
    e = int((t_on + win[1]) * sr)
    seg = x[s:e] * np.hanning(e - s)
    nfft = 1 << int(np.ceil(np.log2(len(seg) * 8)))
    spec = np.abs(np.fft.rfft(seg, nfft))
    freqs = np.fft.rfftfreq(nfft, 1 / sr)
    floor = np.median(spec[(freqs > 7000) & (freqs < 12000)]) if sr > 24000 else 0.0
    ns, fs = [], []
    f0 = nominal
    B = 0.0
    nmax = int(fmax / nominal)
    for n in range(1, nmax + 1):
        pred = n * f0 * np.sqrt(1 + B * n * n)
        r = _peak(freqs, spec, pred - 0.25 * nominal, pred + 0.25 * nominal)
        if r is None:
            continue
        f, m = r
        if m < 4 * floor:
            continue
        ns.append(n)
        fs.append(f)
        if len(ns) >= 3:
            nn = np.array(ns, float)
            ff = np.array(fs)
            # f_n^2 = f0^2 n^2 + f0^2 B n^4
            A = np.stack([nn**2, nn**4], 1)
            c, *_ = np.linalg.lstsq(A, ff**2, rcond=None)
            if c[0] > 0:
                f0 = float(np.sqrt(c[0]))
                B = float(max(c[1] / c[0], 0.0))
    return f0, B, np.array(ns, int), np.array(fs)


def track(
    x: np.ndarray,
    sr: int,
    t_on: float,
    f0: float,
    n: np.ndarray,
    freq: np.ndarray,
    dur: float,
    hop: float = 0.005,
    periods: float = 5.0,
    pre: float = 0.0,
) -> Partials:
    """Complex amplitude of each partial vs time (heterodyne + Hann low-pass)."""
    s0 = int((t_on - pre) * sr)
    L = int(dur * sr)
    seg = x[s0 : s0 + L]
    tt = np.arange(len(seg)) * (1.0 / sr)
    w = np.hanning(max(int(periods / f0 * sr), 9))
    w /= w.sum()
    step = int(hop * sr)
    half = len(w) // 2
    idx = np.arange(half, len(seg) - half, step)
    amp = np.empty((len(n), len(idx)), complex)
    for i, f in enumerate(freq):
        y = seg * np.exp(-2j * np.pi * f * tt)
        z = fftconvolve(y, w, mode="same")
        amp[i] = 2 * z[idx]
    return Partials(f0=f0, B=0.0, n=n, freq=freq, t=idx / sr - pre, amp=amp)


def fit_decay(
    p: Partials, t_ref: float = 0.1, t_lo: float = 0.08, t_hi: float = 1.5, floor_db: float = -200.0
) -> Partials:
    db = 20 * np.log10(np.abs(p.amp) + 1e-30)
    lev, slope, ok = [], [], []
    for row in db:
        m = (p.t >= t_lo) & (p.t <= t_hi)
        tt, yy = p.t[m], row[m]
        # Stop where the partial falls to 12 dB above the floor or 45 dB below its start.
        if yy.size < 4:
            lev.append(np.nan)
            slope.append(np.nan)
            ok.append(False)
            continue
        keep = (yy > floor_db + 12) & (yy > yy[0] - 45)
        if keep.sum() < 8:
            lev.append(float(yy[0]))
            slope.append(np.nan)
            ok.append(False)
            continue
        last = int(np.argmin(keep)) if not keep.all() else len(keep)
        last = max(last, 8)
        c = np.polyfit(tt[:last], yy[:last], 1)
        lev.append(float(np.polyval(c, t_ref)))
        slope.append(float(c[0]))
        ok.append(True)
    p.level_db = np.array(lev)
    p.decay_dbs = np.array(slope)
    p.ok = np.array(ok)
    p.floor_db = floor_db
    return p


def noise_floor_db(x: np.ndarray, sr: int, t: float, f0: float) -> float:
    """Level of a 'partial' at a half-integer harmonic, late in a gap: heterodyne noise floor."""
    s = int(t * sr)
    seg = x[s : s + int(0.3 * sr)]
    if seg.size < 100:
        return -200.0
    return float(20 * np.log10(np.sqrt(2) * seg.std() / np.sqrt(len(seg) / (5 * sr / f0)) + 1e-30))


def analyse_note(
    x: np.ndarray,
    sr: int,
    t_nom: float,
    key: int,
    dur: float = 2.8,
    fmax: float = 6000.0,
    t_hi: float = 1.5,
) -> tuple[float, Partials]:
    t_on = find_onset(x, sr, t_nom)
    f0, B, n, fr = find_partials(x, sr, t_on, key_hz(key), fmax=fmax)
    p = track(x, sr, t_on, f0, n, fr, dur)
    p.B = B
    # Floor estimate: heterodyne at half-integer harmonics in the same note late segment.
    alt = (n[: min(len(n), 40)] + 0.5) * f0
    q = track(x, sr, t_on, f0, n[: len(alt)], alt, dur)
    fl = (
        20 * np.log10(np.median(np.abs(q.amp[:, q.t > 1.0])) + 1e-30) if np.any(q.t > 1.0) else -200
    )
    p = fit_decay(p, floor_db=float(fl), t_hi=t_hi)
    return t_on, p
