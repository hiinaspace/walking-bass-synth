"""Comparison against a reference render: multi-resolution STFT, log-mel, per-register LTAS."""

from __future__ import annotations

import numpy as np
from scipy.signal import stft

from .fileanalysis import ltas
from .onsets import detect_onsets, envelope

REGISTERS = [
    ("sub_30_80", 30, 80),
    ("low_80_250", 80, 250),
    ("lowmid_250_800", 250, 800),
    ("mid_800_2500", 800, 2500),
    ("high_2500_8000", 2500, 8000),
]


def align_and_match(test: np.ndarray, ref: np.ndarray, sr: int):
    """Shift `ref` so its first onset lines up with the test's, trim both to the common length
    and scale ref to the test's RMS over active frames. Returns (test, ref, info)."""
    ot, orf = detect_onsets(test, sr), detect_onsets(ref, sr)
    lag = 0.0
    if len(ot) and len(orf):
        lag = float(orf[0] - ot[0])  # ref is later by lag
    shift = int(round(lag * sr))
    if shift > 0:
        ref2 = ref[shift:]
        test2 = test
    else:
        ref2 = np.concatenate([np.zeros(-shift), ref])
        test2 = test
    n = min(len(test2), len(ref2))
    test2, ref2 = test2[:n], ref2[:n]

    def active_rms(v):
        _, e = envelope(v, sr, 0.02)
        m = e > e.max() * 0.01
        return float(np.sqrt(np.mean(v[m] ** 2))) if m.any() else 1e-12

    g = active_rms(test2) / (active_rms(ref2) + 1e-30)
    return (
        test2,
        ref2 * g,
        dict(
            ref_lag_s=lag,
            ref_gain_db=float(20 * np.log10(g + 1e-30)),
            onsets_test=len(ot),
            onsets_ref=len(orf),
        ),
    )


def mr_stft_distance(
    a: np.ndarray, b: np.ndarray, sr: int, sizes=(512, 1024, 2048, 4096, 8192)
) -> dict:
    """Spectral convergence and mean log-magnitude L1 (dB) over several FFT sizes.
    Log magnitudes are floored 90 dB under the reference's peak so silence does not dominate."""
    out = {}
    sc, lm = [], []
    for n in sizes:
        if n > min(len(a), len(b)):
            continue
        _, _, A = stft(a, sr, nperseg=n, noverlap=n * 3 // 4, boundary=None, padded=False)
        _, _, Bm = stft(b, sr, nperseg=n, noverlap=n * 3 // 4, boundary=None, padded=False)
        A, Bm = np.abs(A), np.abs(Bm)
        floor = Bm.max() * 10 ** (-90 / 20) + 1e-12
        s = np.linalg.norm(A - Bm) / (np.linalg.norm(Bm) + 1e-30)
        m = np.mean(
            np.abs(20 * np.log10(np.maximum(A, floor)) - 20 * np.log10(np.maximum(Bm, floor)))
        )
        out[str(n)] = dict(spectral_convergence=float(s), log_mag_l1_db=float(m))
        sc.append(s)
        lm.append(m)
    out["mean"] = dict(spectral_convergence=float(np.mean(sc)), log_mag_l1_db=float(np.mean(lm)))
    return out


def mel_filterbank(sr: int, nfft: int, n_mels: int = 64, fmin: float = 30.0, fmax=None):
    fmax = fmax or sr / 2
    mel = lambda f: 2595 * np.log10(1 + f / 700)  # noqa: E731
    inv = lambda m: 700 * (10 ** (m / 2595) - 1)  # noqa: E731
    pts = inv(np.linspace(mel(fmin), mel(fmax), n_mels + 2))
    freqs = np.fft.rfftfreq(nfft, 1 / sr)
    fb = np.zeros((n_mels, len(freqs)))
    for i in range(n_mels):
        lo, c, r = pts[i], pts[i + 1], pts[i + 2]
        up = (freqs - lo) / (c - lo)
        dn = (r - freqs) / (r - c)
        fb[i] = np.clip(np.minimum(up, dn), 0, None)
    return fb


def logmel_distance(
    a: np.ndarray, b: np.ndarray, sr: int, nfft: int = 4096, hop: int = 512, n_mels: int = 64
) -> dict:
    nfft = min(nfft, 1 << int(np.log2(max(min(len(a), len(b)), 64))))
    hop = min(hop, nfft // 2)
    fb = mel_filterbank(sr, nfft, n_mels)
    mels = []
    for v in (a, b):
        _, _, Z = stft(v, sr, nperseg=nfft, noverlap=nfft - hop, boundary=None, padded=False)
        mels.append(fb @ (np.abs(Z) ** 2))
    top = mels[1].max()
    la = 10 * np.log10(np.maximum(mels[0], top * 1e-9))
    lb = 10 * np.log10(np.maximum(mels[1], top * 1e-9))
    d = la - lb
    return dict(
        l1_db=float(np.mean(np.abs(d))),
        rmse_db=float(np.sqrt(np.mean(d**2))),
        mean_signed_db=float(np.mean(d)),
        n_mels=n_mels,
        nfft=nfft,
    )


def register_ltas_diff(a: np.ndarray, b: np.ndarray, sr: int) -> dict:
    c, la = ltas(a, sr)
    _, lb = ltas(b, sr)
    out = {}
    for name, lo, hi in REGISTERS:
        m = (c >= lo) & (c < hi)
        if m.any():
            out[name] = float(np.mean(la[m] - lb[m]))
    return dict(per_register_db=out, centers_hz=c.tolist(), diff_db=(la - lb).tolist())


def compare_to_ref(test: np.ndarray, ref: np.ndarray, sr: int) -> dict:
    a, b, info = align_and_match(test, ref, sr)
    return dict(
        alignment=info,
        mr_stft=mr_stft_distance(a, b, sr),
        log_mel=logmel_distance(a, b, sr),
        ltas_diff=register_ltas_diff(a, b, sr),
    )
