"""One feature vector per rendered note, used by every probe table."""

from __future__ import annotations

import numpy as np
from attack import onsetm as O
from scipy.signal import savgol_filter

from refgap import measure as M

FS = M.FS


def wobble(tr: dict, ks=range(2, 11), floor_db=-45.0) -> float:
    """Median over partials of the rms ripple (dB) of the 0.08-0.9 s envelope about its own
    smooth trend (Savitzky-Golay, 0.25 s, order 3). Only partials within floor_db of the
    strongest partial's peak count. Smooth decay gives 0; beating and drop-outs give several dB."""
    tg, p = tr["tg"], tr["P"]
    top = M.db(p.max())
    m = (tg >= 0.08) & (tg <= 0.9)
    out = []
    for k in ks:
        y = M.db(p[k - 1])
        if y[m].max() < top + floor_db:
            continue
        ys = y[m]
        trend = savgol_filter(ys, 51, 3)
        out.append(float(np.sqrt(np.mean((ys - trend) ** 2))))
    return float(np.median(out)) if out else float("nan")


def inter_partial_fraction(seg: np.ndarray, on: int, fr: np.ndarray, t0=0.2, t1=0.7, fmax=3000):
    """Fraction of 0.2-0.7 s power below fmax lying more than 20 % of f0 from every partial."""
    s = seg[on + int(t0 * FS) : on + int(t1 * FS)]
    nfft = 1 << 17
    sp = np.abs(np.fft.rfft(s * np.hanning(len(s)), nfft)) ** 2
    fq = np.fft.rfftfreq(nfft, 1 / FS)
    f0 = fr[0]
    b = max(0.0, ((fr[-1] / (len(fr) * fr[0])) ** 2 - 1) / (len(fr) ** 2 - 1))
    near = np.zeros(len(fq), bool)
    for k in range(1, 80):
        fk = k * f0 * np.sqrt(1 + b * k * k)
        near |= np.abs(fq - fk) < 0.2 * f0
    lim = (fq < fmax) & (fq > 0.5 * f0)
    return float(sp[lim & ~near].sum() / (sp[lim].sum() + 1e-30))


def slow_beat(seg: np.ndarray, on: int, f: float, f0: float, k: int = 1):
    """AM of one partial over 0.3-1.9 s: (rms ripple dB about a quadratic trend, dominant
    modulation frequency Hz in 0.3-12 Hz)."""
    tg = np.arange(0.0, 1.95, 0.005)
    e = O.partial_env(seg, FS, on, f, f0, tg, nper=4.0)
    y = M.db(e)
    m = (tg >= 0.3) & (tg <= 1.9)
    c = np.polyfit(tg[m], y[m], 2)
    r = y[m] - np.polyval(c, tg[m])
    sp = np.abs(np.fft.rfft(r * np.hanning(len(r)), 1 << 14))
    fq = np.fft.rfftfreq(1 << 14, 0.005)
    band = (fq >= 0.3) & (fq <= 12)
    return float(np.sqrt(np.mean(r**2))), float(fq[band][np.argmax(sp[band])])


def note_features(seg: np.ndarray, key: int, vel: int) -> dict:
    tr = M.tracks(seg, key)
    on = tr["on"]
    tg, P = tr["tg"], tr["P"]
    t, c = M.pitch_cents(seg, on, tr["f0"], tr["fr"])
    sl = M.hi_slopes(tr)
    cent, ct = tr["cent"], tr["cent_t"]
    tb, eb = O.bb_env(seg, FS, on, tr["f0"])
    tpk, _, _, rise = O.rise_times(tb, eb)
    steady = np.sqrt(np.mean(seg[on + int(0.1 * FS) : on + int(0.2 * FS)] ** 2))
    f = dict(key=key, vel=vel, onset_ms=on / FS * 1000 - 50.0)
    f["lvl_100_200"] = M.db(steady)
    f["pl"] = [float(M.db(P[k - 1][(tg >= 0.1) & (tg < 0.2)].mean())) for k in range(1, 13)]
    f["pl_early"] = [float(M.db(P[k - 1][(tg >= 0.02) & (tg < 0.04)].mean())) for k in range(1, 13)]
    f["pl_late"] = [float(M.db(P[k - 1][(tg >= 0.5) & (tg < 0.7)].mean())) for k in range(1, 13)]
    f["cents_20_100"] = float(np.nanmean(c[(t >= 0.02) & (t <= 0.1)]))
    f["cent_hz"] = {
        str(a): float(cent[(ct >= a) & (ct < a + 0.02)].mean()) for a in (0.01, 0.05, 0.2, 0.4)
    }
    f.update(sl)
    f["hf_0_5"] = float(tr["hf_0_5"])
    f["hf_5_20"] = float(tr["hf_5_20"])
    f["hf_pre"] = float(tr["hf_pre"])
    f["hf_0_5_re_steady"] = float(tr["hf_0_5"] - M.db(steady))
    f["tpk_bb_ms"] = float(tpk * 1000)
    f["rise_bb_ms"] = float(rise * 1000)
    m1 = (tb >= 0.004) & (tb <= 0.012)
    m2 = (tb >= 0.03) & (tb <= 0.05)
    f["bloom_db"] = float(M.db(eb[m2].mean()) - M.db(eb[m1].mean()))
    f["wobble_db"] = wobble(tr)
    f["interp_frac"] = inter_partial_fraction(seg, on, tr["fr"])
    f["fr"] = [float(v) for v in tr["fr"]]
    return f


def diff_levels(a: np.ndarray, b: np.ndarray, on: int, edges_ms):
    """Level of (a - b) and of b in windows after the onset, dB, and the difference re b."""
    n = min(len(a), len(b))
    d = a[:n] - b[:n]
    rows = []
    for lo, hi in edges_ms:
        i0, i1 = on + int(lo * FS / 1000), on + int(hi * FS / 1000)
        ld, lb = M.db(M.rms_win(d, i0, i1)), M.db(M.rms_win(b, i0, i1))
        rows.append((lo, hi, float(ld), float(lb), float(ld - lb)))
    return rows


OPEN_HZ = [41.203, 55.0, 73.416, 97.999]  # sounding E1 A1 D2 G2 (written 40 45 50 55)


def sympathetic_db(seg: np.ndarray, on: int, fr: np.ndarray, t0=0.5, t1=1.9) -> float:
    """Level (dB re the whole 0.5-1.9 s power below 1 kHz) of spectral lines at harmonics of the
    open strings that are more than 4 Hz from any harmonic of the played note."""
    s = seg[on + int(t0 * FS) : on + int(t1 * FS)]
    nfft = 1 << 18
    sp = np.abs(np.fft.rfft(s * np.hanning(len(s)), nfft)) ** 2
    fq = np.fft.rfftfreq(nfft, 1 / FS)
    b = max(0.0, ((fr[-1] / (len(fr) * fr[0])) ** 2 - 1) / (len(fr) ** 2 - 1))
    note = np.array([k * fr[0] * np.sqrt(1 + b * k * k) for k in range(1, 30)])
    sel = np.zeros(len(fq), bool)
    for f_s in OPEN_HZ:
        for k in range(1, 12):
            fk = k * f_s
            if np.min(np.abs(note - fk)) < 4.0 or fk > 1000:
                continue
            sel |= np.abs(fq - fk) < 1.5
    lim = fq < 1000
    return float(10 * np.log10(sp[sel & lim].sum() / (sp[lim].sum() + 1e-30) + 1e-30))
