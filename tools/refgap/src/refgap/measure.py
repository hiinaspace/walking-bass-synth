"""Per-note measurements on SWAM probe renders (mono mix, one note per slice)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import soundfile as sf
from attack import onsetm as O
from scipy.signal import butter, hilbert, sosfiltfilt

from refgap.render import CACHE, WAV

FS = 48000
PRE = 0.05


def load(tag: str) -> tuple[np.ndarray, list]:
    x, fs = sf.read(WAV / f"{tag}.wav")
    assert fs == FS
    notes = json.loads((CACHE / "midi" / f"{tag}.json").read_text())
    return x.mean(axis=1), notes


def slices(x: np.ndarray, notes: list, dur: float | None = None):
    """Yield (key, vel, segment) for each note: PRE s before the nominal onset up to the next
    nominal onset (or `dur` seconds)."""
    for i, (key, vel, t) in enumerate(notes):
        end = notes[i + 1][2] - 0.02 if i + 1 < len(notes) else t + 3.0
        if dur:
            end = min(end, t + dur)
        a = max(0, int((t - PRE) * FS))
        yield key, vel, x[a : int(end * FS)]


def db(v, floor=1e-12):
    return 20 * np.log10(np.maximum(v, floor))


def rms_win(x: np.ndarray, a: int, b: int) -> float:
    return float(np.sqrt(np.mean(x[a:b] ** 2) + 1e-30))


def tracks(seg: np.ndarray, key: int, kmax: int = 12) -> dict:
    """Features used across the probes. t re the detected onset."""
    f0 = O.f0_of(key)
    on = O.onset(seg, FS)
    fr = O.partial_freqs(seg, FS, on, f0, kmax)
    tg = np.arange(0, 1.0, 0.005)
    p = np.array([O.partial_env(seg, FS, on, f, f0, tg) for f in fr])
    out = dict(on=on, f0=f0, fr=fr, tg=tg, P=p)
    # steady f0 estimate from partial 1
    out["f1"] = fr[0]
    # spectral centroid over time (20 ms Hann windows, 5 ms hop), 0-0.6 s
    ct, cv = [], []
    w = int(0.02 * FS)
    win = np.hanning(w)
    fq = np.fft.rfftfreq(w * 4, 1 / FS)
    for t in np.arange(0.0, 0.6, 0.005):
        a = on + int(t * FS)
        s = seg[a : a + w]
        if len(s) < w:
            break
        m = np.abs(np.fft.rfft(s * win, w * 4)) ** 2
        ct.append(t)
        cv.append(float((fq * m).sum() / (m.sum() + 1e-30)))
    out["cent_t"], out["cent"] = np.array(ct), np.array(cv)
    # 3-10 kHz band: level 0-5 ms and 5-20 ms (absolute dBFS rms)
    y = sosfiltfilt(butter(4, [3000, 10000], "bp", fs=FS, output="sos"), seg)
    out["hf_0_5"] = db(rms_win(y, on, on + int(0.005 * FS)))
    out["hf_5_20"] = db(rms_win(y, on + int(0.005 * FS), on + int(0.02 * FS)))
    out["hf_pre"] = db(rms_win(y, max(on - int(0.02 * FS), 0), max(on - 5, 1)))
    out["rms_100_200"] = db(rms_win(seg, on + int(0.1 * FS), on + int(0.2 * FS)))
    return out


def pitch_cents(seg: np.ndarray, on: int, f0: float, fr: np.ndarray, ks=(2, 3, 4)):
    """Instantaneous frequency of partials ks (divided by k), cents re the 0.8-1.2 s median."""
    t = np.arange(0.0, 1.3, 0.005)
    rows = []
    for k in ks:
        fk = fr[k - 1]
        bw = 0.3 * f0
        if fk + bw >= FS / 2 or len(seg) < on + int(1.3 * FS):
            continue
        sos = butter(3, [fk - bw, fk + bw], "bp", fs=FS, output="sos")
        z = hilbert(sosfiltfilt(sos, seg))
        ph = np.unwrap(np.angle(z))
        inst = np.gradient(ph) * FS / (2 * np.pi) / k
        # smooth over 20 ms
        sm = np.convolve(inst, np.ones(int(0.02 * FS)) / int(0.02 * FS), mode="same")
        v = sm[on + (t * FS).astype(int)]
        late = np.median(v[(t >= 0.8) & (t <= 1.2)])
        rows.append(1200 * np.log2(np.maximum(v, 1e-3) / late))
    if not rows:
        return t, np.full_like(t, np.nan)
    return t, np.median(np.array(rows), axis=0)


def slope(y, tg, a, b):
    m = (tg >= a) & (tg <= b)
    return float(np.polyfit(tg[m], y[m], 1)[0])


def hi_slopes(tr: dict):
    p, tg = tr["P"], tr["tg"]
    pw = 10 * np.log10((p[4:12] ** 2).sum(0) + 1e-30)
    p1 = db(p[0])
    return dict(
        hi_early=slope(pw, tg, 0.06, 0.25),
        hi_late=slope(pw, tg, 0.3, 0.8),
        p1_early=slope(p1, tg, 0.06, 0.25),
        p1_late=slope(p1, tg, 0.3, 0.8),
    )


def band_rms(d: np.ndarray, on: int, edges_ms) -> list[float]:
    return [db(rms_win(d, on + int(a * FS / 1000), on + int(b * FS / 1000))) for a, b in edges_ms]


def harmonic_fraction(d: np.ndarray, on: int, f0: float, fr: np.ndarray, t0=0.05, t1=0.5):
    """Fraction of the energy of d (t0..t1 s after onset) within +-4 % of a partial of the note
    (partials 1-24 from the measured fr and inharmonic extrapolation)."""
    s = d[on + int(t0 * FS) : on + int(t1 * FS)]
    nfft = 1 << 16
    sp = np.abs(np.fft.rfft(s * np.hanning(len(s)), nfft)) ** 2
    fq = np.fft.rfftfreq(nfft, 1 / FS)
    m = np.zeros(len(fq), bool)
    b = max(0.0, ((fr[-1] / (len(fr) * fr[0])) ** 2 - 1) / (len(fr) ** 2 - 1))
    for k in range(1, 40):
        fk = k * fr[0] * np.sqrt(1 + b * k * k)
        m |= (fq > fk * 0.96) & (fq < fk * 1.04)
    lim = fq < 8000
    return float(sp[m & lim].sum() / (sp[lim].sum() + 1e-30))


__all__ = [n for n in dir() if not n.startswith("_")]
_ = Path
