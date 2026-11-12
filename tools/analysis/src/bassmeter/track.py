"""f0 trajectory for glides, slides and vibrato at 40-400 Hz.

Two stages. (1) Coarse: harmonic-salience spectrogram (50 ms Hann) + Viterbi over a 5-cent
grid. (2) Refinement by harmonic heterodyne: demodulate harmonics 1..N with the current phase
estimate, low-pass each (cutoff ~0.4 f0), and read the residual instantaneous frequency from
the phase increments; combine harmonics weighted by n * |z|^2; add to the estimate; repeat.
The low-pass makes the update a smoothing of the error, so it converges geometrically for
trajectory content below the cutoff (about 16 Hz at 41 Hz), which covers slides of >= ~100 ms
and vibrato."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import butter, fftconvolve, firwin, sosfiltfilt, stft


@dataclass
class Track:
    t: np.ndarray  # seconds
    f0: np.ndarray  # Hz, NaN where unvoiced / too quiet
    level_db: np.ndarray  # harmonic-weighted level (dB re full scale, tone amplitude)


def coarse_track(
    x: np.ndarray,
    sr: int,
    fmin: float,
    fmax: float,
    hop_s: float = 0.005,
    win_s: float = 0.1,
    n_harm: int = 8,
    step_cents: float = 5.0,
    max_jump_cents: float = 60.0,
):
    """Viterbi harmonic-salience tracker. Returns times, f0 (Hz), frame level (dB)."""
    nper = int(win_s * sr)
    hop = int(hop_s * sr)
    nfft = 1 << int(np.ceil(np.log2(nper * 4)))
    f, t, Z = stft(
        x,
        sr,
        window="hann",
        nperseg=nper,
        noverlap=nper - hop,
        nfft=nfft,
        boundary="zeros",
        padded=False,
    )
    mag = np.sqrt(np.abs(Z))  # compress
    nfr = mag.shape[1]
    cands = fmin * 2.0 ** (np.arange(0, np.log2(fmax / fmin), step_cents / 1200.0))
    sal = np.zeros((nfr, len(cands)))
    df = f[1] - f[0]
    for n in range(1, n_harm + 1):
        fi = n * cands / df
        valid = n * cands < sr * 0.45
        i0 = np.floor(fi).astype(int)
        fr = fi - i0
        i0 = np.clip(i0, 0, len(f) - 2)
        v = mag[i0, :] * (1 - fr)[:, None] + mag[i0 + 1, :] * fr[:, None]  # (cands, frames)
        sal += (v.T * valid[None, :]) / n**0.5
    # normalise per frame: a quiet decaying tail must keep the same contrast as the loud attack,
    # otherwise its cost surface is flat and the Viterbi path wanders (to fmin, or an octave)
    sal /= sal.max(axis=1, keepdims=True) + 1e-30
    cost = -np.log(sal + 1e-3)
    K = len(cands)
    J = int(max_jump_cents / step_cents)
    pen = 0.02 * np.arange(-J, J + 1) ** 2 / J**2 * 8  # smooth penalty for jumps
    acc = cost[0].copy()
    back = np.zeros((nfr, K), dtype=np.int16)
    for i in range(1, nfr):
        best = np.full(K, np.inf)
        arg = np.zeros(K, dtype=np.int16)
        for j, p in zip(range(-J, J + 1), pen, strict=True):
            sh = np.full(K, np.inf)
            if j >= 0:
                sh[: K - j] = acc[j:] + p  # coming from index k + j
            else:
                sh[-j:] = acc[: K + j] + p
            m = sh < best
            best[m] = sh[m]
            arg[m] = j
        acc = best + cost[i]
        back[i] = arg
    path = np.zeros(nfr, dtype=int)
    path[-1] = int(np.argmin(acc))
    for i in range(nfr - 1, 0, -1):
        path[i - 1] = path[i] + back[i, path[i]]
    lvl = 20 * np.log10(np.abs(Z).max(axis=0) * 2 / (np.hanning(nper).sum()) + 1e-12)
    return t, cands[path], lvl


def _interp_to_samples(t, f, n, sr):
    ts = (np.arange(n)) * (1.0 / sr)
    return np.interp(ts, t, f)


def _noise_power_per_sample(x: np.ndarray, sr: int) -> float:
    """White-noise variance estimate from the band above 0.35 sr (bass has nothing there)."""
    sos = butter(6, 0.35 * sr / (sr / 2), btype="high", output="sos")
    hp = sosfiltfilt(sos, x)
    core = hp[len(hp) // 20 : len(hp) - len(hp) // 20] if len(hp) > 100 else hp
    return float(np.var(core)) / 0.3


_SMOOTH_SCALES = np.array([0.004, 0.006, 0.008, 0.012, 0.018, 0.027, 0.04, 0.06, 0.09, 0.14])


def refine_track(
    x: np.ndarray,
    sr: int,
    t: np.ndarray,
    f_init: np.ndarray,
    n_harm: int = 6,
    hop_s: float = 0.0025,
    iters: int = 14,
    fc_ratio: float = 0.4,
    target_cents: float = 0.5,
    fit_B: bool = True,
    B0: float = 0.0,
):
    """Heterodyne refinement of a coarse trajectory. Returns (t_out, f_hz, level_db, B, snr).

    Partial h is demodulated at h*sqrt(1+B h^2)*f0, with B fitted jointly (a plucked bass has
    B of 1e-4..1e-3, which would otherwise bias f0 by a few cents). The update is smoothed
    with a width chosen per frame from the estimated SNR so noisy tail frames are averaged
    over longer spans, while loud frames (attacks, fast slides) keep ~10 ms resolution."""
    tg = np.arange(0.0, len(x) / sr, hop_s)
    f = np.interp(tg, t, f_init)
    fmin = float(np.min(f_init))
    fc = max(4.0, fc_ratio * fmin)
    ntaps = int(min(0.5 * len(x), 3.2 * sr / fc)) | 1
    lp = firwin(ntaps, fc, fs=sr, window=("kaiser", 8.0))
    nz = _noise_power_per_sample(x, sr) * float(np.sum(lp**2)) + 1e-30
    hop = int(round(hop_s * sr))
    n = np.arange(len(x))
    lvl = np.zeros(len(tg))
    B = B0
    for it in range(iters):
        fs = np.interp(n / sr, tg, f)
        phi = (2 * np.pi * np.cumsum(fs)) * (1.0 / sr)
        num = np.zeros(len(tg))
        den = np.zeros(len(tg))
        lvl = np.zeros(len(tg))
        eps = []  # (h, eps_h(t), w_h(t)) for the B fit
        for h in range(1, n_harm + 1):
            if h * float(f.max()) > 0.45 * sr:
                break
            stretch = h * np.sqrt(1.0 + B * h * h)
            z = fftconvolve(x * np.exp(-1j * stretch * phi), lp, mode="same")[::hop]
            m = min(len(z), len(tg))
            z = z[:m]
            dphi = np.angle(z[1:] * np.conj(z[:-1]))  # rad per hop
            r = dphi / (2 * np.pi * hop_s)  # Hz = stretch * df
            r = np.concatenate([[r[0]], r, [r[-1]]])
            r = 0.5 * (r[:-1] + r[1:])  # increments sit between hops; centre them on the grid
            w = np.abs(z) ** 2
            num[:m] += stretch * w * r
            den[:m] += stretch * stretch * w
            lvl[:m] += w
            eps.append((h, r / (stretch * f[:m]), w))
        # per-frame SNR -> smoothing width (std of an unsmoothed estimate ~ K/snr cents,
        # falling as sigma^-1.5; K calibrated on white noise)
        snr = np.sqrt(lvl / nz)
        sig = 0.016 * (184.0 / (np.maximum(snr, 1e-3) * target_cents)) ** (2.0 / 3.0)
        sig = np.clip(sig, _SMOOTH_SCALES[0], _SMOOTH_SCALES[-1])
        nums = np.array([gaussian_filter1d(num, s / hop_s, mode="nearest") for s in _SMOOTH_SCALES])
        dens = np.array([gaussian_filter1d(den, s / hop_s, mode="nearest") for s in _SMOOTH_SCALES])
        k = np.interp(np.log(sig), np.log(_SMOOTH_SCALES), np.arange(len(_SMOOTH_SCALES)))
        k0 = np.clip(np.floor(k).astype(int), 0, len(_SMOOTH_SCALES) - 2)
        fr = k - k0
        idx = np.arange(len(tg))
        num_s = nums[k0, idx] * (1 - fr) + nums[k0 + 1, idx] * fr
        den_s = dens[k0, idx] * (1 - fr) + dens[k0 + 1, idx] * fr
        df = np.where(den_s > 0, num_s / np.maximum(den_s, 1e-30), 0.0)
        f = f + df
        if fit_B and it >= 2 and len(eps) >= 3:
            # a pluck (or any level jump) smears through the low-pass: its frames are not
            # usable for fitting B, for about one filter length either side
            ldb = 10 * np.log10(4 * lvl + 1e-24)
            lag = max(1, int(round(0.02 / hop_s)))
            rise = np.zeros(len(tg), bool)
            rise[lag:] = (ldb[lag:] - ldb[:-lag]) > 6.0
            rise[0] = True
            pad = int(round((ntaps / sr + 0.05) / hop_s))
            onset_zone = np.convolve(rise.astype(float), np.ones(2 * pad + 1), mode="same") > 0
            onset_zone[:pad] = True
            # eps_h = delta(t) + dB * h^2 / 2 : remove the per-frame common term, fit dB
            hs = np.array([e[0] for e in eps], float)
            E = np.array([e[1] for e in eps])
            W = np.array([e[2] for e in eps])
            good = (snr > 20.0) & ~onset_zone & (np.abs(df) < 0.002 * f)  # settled frames only
            if good.sum() > 5:
                U = (hs**2 / 2)[:, None] * np.ones_like(E)
                Ws = np.where(good[None, : E.shape[1]], W[:, : E.shape[1]], 0.0)
                sw = Ws.sum(0) + 1e-30
                Ub = (Ws * U).sum(0) / sw
                Eb = (Ws * E).sum(0) / sw
                dBn = (Ws * (U - Ub) * (E - Eb)).sum()
                dBd = (Ws * (U - Ub) ** 2).sum() + 1e-30
                B = float(np.clip(B + 0.7 * dBn / dBd, 0.0, 2e-3))
        if np.sqrt(np.mean(df**2)) < 1e-4:
            break
    level_db = 10 * np.log10(4 * lvl + 1e-24)
    return tg, f, level_db, B, np.sqrt(lvl / nz)


def track_f0(
    x: np.ndarray,
    sr: int,
    fmin: float = 35.0,
    fmax: float = 400.0,
    hop_s: float = 0.0025,
    floor_db: float | None = None,
    min_snr: float = 100.0,
) -> Track:
    """f0 trajectory (Hz) of a monophonic bass signal, hop_s resolution.

    Frames more than 45 dB under the loudest frame (or under floor_db) are NaN."""
    tc, fc, _ = coarse_track(x, sr, fmin, fmax)
    # the Viterbi grid is a staircase; its fast edges lie above the refinement low-pass and
    # would never be corrected, so smooth it (in cents) first
    fc = fmin * 2.0 ** (gaussian_filter1d(1200 * np.log2(fc / fmin), 4.0, mode="nearest") / 1200)
    t, f, lvl, _B, snr = refine_track(x, sr, tc, fc, hop_s=hop_s)
    top = np.max(lvl)
    thr = top - 45.0 if floor_db is None else floor_db
    # also drop frames too close to the noise floor for the widest smoothing to reach ~1 cent
    f = np.where((lvl > thr) & (snr > min_snr), f, np.nan)
    return Track(t, f, lvl)
