"""Per-note measurements."""

from __future__ import annotations

import numpy as np
import pyloudnorm as pyln
from scipy.signal import resample_poly

from .audio_io import cents, hz_to_midi, midi_to_hz
from .decay import measure_decays
from .f0 import measure_f0_B
from .onsets import rms_envelope


def attack_time(x: np.ndarray, sr: int, t_on: float, t_end: float, f0: float | None = None) -> dict:
    """10-90 % rise time of the RMS envelope (window = one period of f0, 2-30 ms).

    A pulse-like 41 Hz waveform has no meaningful envelope below one period, so rise times
    near `attack_resolution_ms` (0.8 x window: what an instantaneous attack would read) are
    over-estimated and flagged attack_resolved = false."""
    win = float(np.clip(1.0 / f0, 0.002, 0.03)) if f0 else 0.01
    ia = max(0, int((t_on - 0.03) * sr))
    ib = min(len(x), int(min(t_end, t_on + 0.4) * sr))
    if ib - ia < int(0.01 * sr):
        return dict(attack_10_90_ms=float("nan"), attack_resolution_ms=win * 1000)
    e = rms_envelope(x[ia:ib], sr, win)
    pk = int(np.argmax(e))
    peak = e[pk]
    base = e[: pk + 1]

    def cross(level):  # last time before the peak the envelope was below the level
        below = np.where(base < level * peak)[0]
        return (below[-1] + 1) if len(below) else 0

    i10, i90 = cross(0.1), cross(0.9)
    att = float((i90 - i10) / sr * 1000)
    # a perfect step reads 0.8 * win through this envelope: anything near that is unresolved
    return dict(
        attack_10_90_ms=att,
        attack_resolution_ms=0.8 * win * 1000,
        attack_resolved=bool(att > 1.3 * 0.8 * win * 1000),
        peak_time_ms=float((pk + ia) / sr * 1000 - t_on * 1000),
    )


def centroid(x: np.ndarray, sr: int, t0: float, t1: float, fmin: float = 20.0):
    ia, ib = int(max(0, t0) * sr), int(min(len(x), t1 * sr))
    seg = x[ia:ib]
    if len(seg) < int(0.01 * sr):
        return float("nan")
    w = np.hanning(len(seg))
    nfft = 1 << int(np.ceil(np.log2(len(seg) * 4)))
    P = np.abs(np.fft.rfft(seg * w, nfft)) ** 2
    f = np.fft.rfftfreq(nfft, 1 / sr)
    m = f >= fmin
    s = P[m].sum()
    return float((f[m] * P[m]).sum() / s) if s > 0 else float("nan")


def loudness(x: np.ndarray, sr: int, t0: float, t1: float) -> dict:
    seg = x[int(max(0, t0) * sr) : int(min(len(x), t1) * sr)]
    if len(seg) == 0:
        return {}
    peak = float(np.max(np.abs(seg)))
    up = resample_poly(seg, 4, 1)
    tp = float(np.max(np.abs(up)))
    out = dict(
        sample_peak_dbfs=float(20 * np.log10(peak + 1e-12)),
        true_peak_dbfs=float(20 * np.log10(tp + 1e-12)),
    )
    padded = seg
    min_len = int(0.5 * sr)
    if len(padded) < min_len:
        padded = np.concatenate([padded, np.zeros(min_len - len(padded))])
        out["lufs_note"] = "zero-padded to 0.5 s (note shorter than one gating block)"
    try:
        meter = pyln.Meter(sr)
        with np.errstate(all="ignore"):
            out["integrated_lufs"] = float(meter.integrated_loudness(padded))
    except Exception as exc:  # pragma: no cover
        out["integrated_lufs"] = float("nan")
        out["lufs_note"] = f"pyloudnorm failed: {exc}"
    if not np.isfinite(out.get("integrated_lufs", np.nan)):
        out["integrated_lufs"] = None
    return out


def release_time(x: np.ndarray, sr: int, t_off: float, t_limit: float) -> dict:
    """Time after note-off for the smoothed envelope to fall 20 and 40 dB."""
    ia = max(0, int((t_off - 0.05) * sr))
    ib = min(len(x), int(t_limit * sr))
    if ib - ia < int(0.06 * sr):
        return dict(release_20db_ms=None, release_40db_ms=None, release_note="too short")
    e = rms_envelope(x[ia:ib], sr, 0.025)
    db = 20 * np.log10(e + 1e-12)
    i_off = int((t_off - ia / sr) * sr)
    ref = float(np.max(db[max(0, i_off - int(0.01 * sr)) : i_off + 1]))
    out = {}
    note = ""
    for lvl in (20, 40):
        idx = np.where(db[i_off:] <= ref - lvl)[0]
        if len(idx):
            out[f"release_{lvl}db_ms"] = float(idx[0] / sr * 1000)
        else:
            out[f"release_{lvl}db_ms"] = None
            note = "did not fall far enough before next note / end of file"
    out["release_note"] = note
    return out


def analyze_note(
    x: np.ndarray,
    sr: int,
    t_on: float,
    t_end: float,
    *,
    t_off: float | None = None,
    nominal_hz: float | None = None,
    n_partials: int = 20,
) -> dict:
    """All per-note metrics for the note sounding in x[t_on:t_end] (t_off = key release)."""
    t_ring = min(t_end, t_off) if t_off is not None else t_end
    fr = measure_f0_B(x, sr, t_on, t_ring, nominal_hz)
    d: dict = dict(onset_s=float(t_on), end_s=float(t_end))
    if t_off is not None:
        d["note_off_s"] = float(t_off)
    if fr.ok:
        if nominal_hz is None:
            nominal_hz = midi_to_hz(round(hz_to_midi(fr.f0)))
            d["nominal_source"] = "nearest 12-TET note to measured f0"
        else:
            d["nominal_source"] = "MIDI"
        d.update(
            f0_hz=fr.f0,
            nominal_hz=float(nominal_hz),
            f0_cents_error=float(cents(fr.f0, nominal_hz)),
            f0_sigma_cents=fr.f0_sigma_cents,
            inharmonicity_B=fr.B,
            n_partials_fit=int(len(fr.n)),
            f0_window_s=[fr.window[0], fr.window[1]],
        )
        dec = measure_decays(x, sr, t_on, t_ring, fr.f0, fr.B, n_partials)
        d["partials"] = [
            dict(
                n=p.n,
                freq_hz=p.freq,
                t60_s=_f(p.t60),
                two_stage=p.two_stage,
                t60_early_s=_f(p.t60_early),
                t60_late_s=_f(p.t60_late),
                range_db=p.range_db,
                start_db=_f(p.start_db),
                note=p.note,
            )
            for p in dec
        ]
    else:
        d.update(f0_hz=None, f0_cents_error=None, inharmonicity_B=None, partials=[])
    if fr.notes:
        d["warnings"] = list(fr.notes)
    d.update(attack_time(x, sr, t_on, t_end, fr.f0 if fr.ok else nominal_hz))
    d["centroid_0_50ms_hz"] = _f(centroid(x, sr, t_on, min(t_end, t_on + 0.05)))
    d["centroid_50_500ms_hz"] = _f(centroid(x, sr, t_on + 0.05, min(t_end, t_on + 0.5)))
    d.update(loudness(x, sr, t_on, t_end))
    return d


def _f(v):
    return None if v is None or not np.isfinite(v) else float(v)
