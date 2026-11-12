"""Measurements on a sample file: duration, peak level, f0."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import soundfile as sf

from .f0 import estimate_f0, estimate_f0_yin, hz_to_midi, spectral_peak, to_mono


def _midi_fields(f: float) -> dict:
    m = hz_to_midi(f)
    nearest = round(m)
    return {
        "f0_hz": round(f, 3),
        "f0_midi": int(nearest),
        "f0_cents": round((m - nearest) * 100, 1),
    }


def measure(path: Path) -> dict:
    """Measure one file with two independent f0 estimators and a consensus.

    f0_status: "verified" (both agree within 50 cents), "disputed" (both answer, different
    notes; the YIN value is reported), "single" (only one answers) or "none" (neither does).
    """
    x, sr = sf.read(path, dtype="float64", always_2d=True)
    mono = to_mono(x)
    peak = float(np.abs(x).max()) if x.size else 0.0
    f_acf, conf = estimate_f0(mono, sr)
    f_yin, agree = estimate_f0_yin(mono, sr)
    sp = spectral_peak(mono, sr)
    out = {
        "sample_rate": sr,
        "channels": int(x.shape[1]),
        "duration_s": round(len(x) / sr, 4),
        "peak_dbfs": round(20 * math.log10(peak), 2) if peak > 0 else None,
        "spectral_peak_hz": None if math.isnan(sp) else round(sp, 1),
        "f0_acf_hz": None if math.isnan(f_acf) else round(f_acf, 3),
        "f0_yin_hz": None if math.isnan(f_yin) else round(f_yin, 3),
    }
    a_ok, y_ok = not math.isnan(f_acf), not math.isnan(f_yin)
    if a_ok and y_ok:
        cents = abs(1200 * math.log2(f_acf / f_yin))
        status, f = ("verified", math.sqrt(f_acf * f_yin)) if cents < 50 else ("disputed", f_yin)
    elif y_ok or a_ok:
        status, f = "single", (f_yin if y_ok else f_acf)
    else:
        status, f = "none", float("nan")
    out["f0_status"] = status
    out["f0_confidence"] = round(conf if a_ok else 0.0, 3)
    out["f0_yin_agreement"] = round(agree, 2)
    if math.isnan(f):
        out.update(f0_hz=None, f0_midi=None, f0_cents=None)
    else:
        out.update(_midi_fields(f))
    return out
