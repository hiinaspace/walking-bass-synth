"""Per-note measures for the five gaps, one set of estimators for every recording.

Every function works on ONE note (a mono array with the onset a little after the start, or at
sample 0 for the Iowa splits), so no long file is ever held for analysis.

Conventions: t is seconds after the onset (`onsetm.onset`); levels are dB re full scale; slopes
are dB/s; pitch offset is in cents re the same partial's frequency at 0.4-0.6 s.

Estimators and their validated floors are in `gap_validate.py` and docs/real-bass-gaps.md.
"""

from __future__ import annotations

import numpy as np
from attack import onsetm
from scipy.signal import butter, fftconvolve, hilbert, sosfilt, sosfiltfilt

NP = 12
HOP = 0.005
FLOOR_MARGIN_DB = 15.0  # a partial level counts only this far above the noise floor


def onset_robust(x: np.ndarray, fs: int) -> tuple[int, bool]:
    """Onset that ignores a steady tail at the start of the file. Returns (sample, tail_seen).

    The Iowa split files often begin inside the previous note's ring, which sits flat at -20 to
    -40 dB re the new note's peak for 14 to 20 ms before the pluck. A plain -40 dB detector fires
    at sample 0 there. Here the 1 ms rms envelope of the 30 Hz high-passed signal is compared with
    its own level over the first 2 ms (`base`). The onset is the first sample where the envelope
    exceeds max(4 x base, 1 % of the peak in the first 0.6 s), i.e. a 12 dB rise over the tail;
    then it walks back to the last sample at or below max(1.25 x base, 1 % of the peak), which is
    where the rise began. With a silent start (base near 0) this is the 1 % (-40 dB) crossing,
    the same rule as `onsetm.onset`, so SWAM, ours and clean real files are unchanged.
    """
    y = sosfilt(butter(2, 30, "hp", fs=fs, output="sos"), x)
    w = int(0.001 * fs)
    c = np.concatenate([[0], np.cumsum(y * y)])
    r = np.sqrt((c[w:] - c[:-w]) / w)
    seg = r[: int(0.6 * fs)]
    pk = seg.max()
    base = float(np.median(seg[: int(0.002 * fs)]))
    lo_t = 0.01 * pk
    i = int(np.argmax(seg > max(4 * base, lo_t)))
    tail = base > lo_t
    if tail:
        below = np.where(seg[:i] <= max(1.25 * base, lo_t))[0]
        i = int(below[-1]) if len(below) else 0
    return i, bool(tail)


def hann_unit(n: int) -> np.ndarray:
    w = np.hanning(n + 2)[1:-1]
    return w / w.sum()


def demod(x: np.ndarray, fs: int, f: float, win_s: float, start: int, stop: int) -> np.ndarray:
    """Complex envelope (2 x the Hann-windowed mean of x e^-j2pi f t) for samples start..stop."""
    n = int(round(win_s * fs)) | 1
    pad = n // 2
    a, b = start - pad, stop + pad
    seg = np.zeros(b - a)
    lo, hi = max(a, 0), min(b, len(x))
    if hi > lo:
        seg[lo - a : hi - a] = x[lo:hi]
    t = np.arange(a, b) / fs
    z = fftconvolve(seg * np.exp(-2j * np.pi * f * t), hann_unit(n), mode="same")
    return 2 * z[pad : pad + (stop - start)]


def db(a):
    return 20 * np.log10(np.maximum(a, 1e-12))


def win_for(f0: float, nper: float = 2.5, wmin: float = 0.02) -> float:
    """Window long enough to separate partials f0 apart."""
    return max(nper / f0, wmin)


def find_partials(x, fs, on, f0, n=NP, search=0.025):
    """Partial frequencies from a Hann spectrum of 0.15-0.9 s after the onset (shorter if the
    note is short). Two passes: nominal f0, then f0 from partials 2-6. Returns (f, snr_db, f0, B).
    snr_db is the peak over the median spectrum within +-f0/2."""
    a = on + int(0.15 * fs)
    b = min(len(x), on + int(0.9 * fs))
    if b - a < int(0.3 * fs):
        a = on + int(0.05 * fs)
        b = min(len(x), on + int(0.5 * fs))
    seg = x[a:b]
    nfft = 1 << 19
    sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft))
    fr = np.fft.rfftfreq(nfft, 1 / fs)
    df = fr[1]

    def pick(f0_try, bcoef, srch):
        out, snr = [], []
        for k in range(1, n + 1):
            fe = k * f0_try * np.sqrt(1 + bcoef * k * k)
            lo, hi = int(fe * (1 - srch) / df), int(fe * (1 + srch) / df) + 1
            j = lo + int(np.argmax(sp[lo:hi]))
            y0, y1, y2 = np.log(sp[j - 1 : j + 2] + 1e-30)
            d = 0.5 * (y0 - y2) / (y0 - 2 * y1 + y2 + 1e-30)
            fk = (j + float(np.clip(d, -1, 1))) * df
            m0, m1 = int((fk - f0_try / 2) / df), int((fk + f0_try / 2) / df)
            med = np.median(sp[max(m0, 1) : m1])
            snr.append(float(20 * np.log10(sp[j] / (med + 1e-30))))
            out.append(fk)
        return np.array(out), np.array(snr)

    def regress(f, snr):
        """(f_k/k)^2 = f0^2 (1 + B k^2) over strong partials 2-10; returns f0, B or None."""
        ks = np.array([k for k in range(2, 11) if snr[k - 1] > 15])
        if len(ks) < 4:
            return None
        y = (f[ks - 1] / ks) ** 2
        slope, icpt = np.polyfit(ks.astype(float) ** 2, y, 1)
        if icpt <= 0:
            return None
        return float(np.sqrt(icpt)), float(np.clip(slope / icpt, 0.0, 5e-4))

    f, snr = pick(f0, 0.0, search)
    fit = regress(f, snr)
    bcoef = 0.0
    if fit is not None:
        f0, bcoef = fit
        f, snr = pick(f0, bcoef, 0.012)
        fit = regress(f, snr)
        if fit is not None:
            f0, bcoef = fit
    return f, snr, f0, bcoef


def noise_levels(floor_x, fs, freqs, f0) -> np.ndarray | None:
    """rms level (dB) of the same demodulator on a noise-only segment, per frequency."""
    if floor_x is None:
        return None
    w = win_for(f0)
    n = int(round(w * fs)) | 1
    if len(floor_x) < 3 * n:
        return None
    out = []
    for f in freqs:
        z = demod(floor_x, fs, f, w, 0, len(floor_x))
        z = z[n // 2 : -(n // 2)]
        out.append(float(db(np.sqrt(np.mean(np.abs(z) ** 2)))))
    return np.array(out)


def lin_slope(t, y, a, b, mask, min_frac=0.4):
    """Least-squares slope of y over t in [a, b] using the contiguous valid run from a. The run
    must cover at least min_frac of the window and 4 points, so a steep decay that reaches the
    noise floor part-way is fitted on the part above it. Returns (slope, rms residual, span s)."""
    idx = np.where((t >= a) & (t <= b))[0]
    run = []
    for i in idx:
        if not mask[i]:
            break
        run.append(i)
    if len(run) < 4 or (t[run[-1]] - t[run[0]]) < min_frac * (b - a):
        return float("nan"), float("nan"), 0.0
    tt, yy = t[run], y[run]
    p = np.polyfit(tt, yy, 1)
    return (
        float(p[0]),
        float(np.sqrt(np.mean((np.polyval(p, tt) - yy) ** 2))),
        float(tt[-1] - tt[0]),
    )


def two_slope(t, y, mask, t0=0.06, t_cap=1.5, min_len=0.5):
    """Continuous piecewise-linear fit y(t) over t0..t_hi, t_hi = end of the contiguous run of
    valid points (<= t_cap). Returns dict or None. Knee is called when BIC improves by > 50 and
    the late slope is shallower by > 15 dB/s."""
    sel = (t >= t0) & (t <= t_cap)
    idx = np.where(sel)[0]
    run = 0
    for i in idx:
        if mask[i]:
            run += 1
        else:
            break
    if run == 0:
        return None
    ii = idx[:run]
    tt, yy = t[ii], y[ii]
    if tt[-1] - tt[0] < min_len:
        return None
    n = len(tt)
    a1 = np.stack([np.ones(n), tt - tt[0]], 1)
    c1, *_ = np.linalg.lstsq(a1, yy, rcond=None)
    rss1 = float(np.sum((a1 @ c1 - yy) ** 2)) + 1e-9
    best = None
    for tk in np.arange(tt[0] + 0.12, tt[-1] - 0.15, 0.005):
        a2 = np.stack([np.ones(n), tt - tt[0], np.maximum(tt - tk, 0)], 1)
        c2, *_ = np.linalg.lstsq(a2, yy, rcond=None)
        rss = float(np.sum((a2 @ c2 - yy) ** 2)) + 1e-9
        if best is None or rss < best[0]:
            best = (rss, tk, c2)
    if best is None:
        return None
    rss2, tk, c2 = best
    bic1 = n * np.log(rss1 / n) + 2 * np.log(n)
    bic2 = n * np.log(rss2 / n) + 5 * np.log(n)
    s1, s2 = float(c2[1]), float(c2[1] + c2[2])
    return dict(
        s_single=float(c1[1]),
        s1=s1,
        s2=s2,
        tk=float(tk),
        dbic=float(bic1 - bic2),
        t_hi=float(tt[-1]),
        knee=bool(bic1 - bic2 > 50 and s2 - s1 > 15),
        steeper=bool(bic1 - bic2 > 50 and s2 - s1 < -15),
    )


def decay_block(t, lv_db, floor_db, tmax_ok):
    """Early (60-250 ms) and late (300-800 ms) slope plus two-slope fit of one level series.
    *_res is the rms residual of the line (dB): large means the envelope is not a straight line
    in dB (beating, bloom, buzz), and the slope should not be quoted for that partial."""
    mask = t <= tmax_ok
    if floor_db is not None:
        mask = mask & (lv_db > floor_db + FLOOR_MARGIN_DB)
    e = lin_slope(t, lv_db, 0.06, 0.25, mask)
    la = lin_slope(t, lv_db, 0.30, 0.80, mask, min_frac=0.3)
    return dict(
        early=e[0],
        early_res=e[1],
        early_span=e[2],
        late=la[0],
        late_res=la[1],
        late_span=la[2],
        two=two_slope(t, lv_db, mask),
    )


def _peak(frame, win, nfft, fq, f_ref, span):
    sp = np.abs(np.fft.rfft(frame * win, nfft))
    m = np.where((fq > f_ref * (1 - span)) & (fq < f_ref * (1 + span)))[0]
    j = m[int(np.argmax(sp[m]))]
    if j <= m[0] + 1 or j >= m[-1] - 1:
        return None  # peak on the edge of the search range: another component wins
    y0, y1, y2 = np.log(sp[j - 1 : j + 2] + 1e-30)
    d = 0.5 * (y0 - y2) / (y0 - 2 * y1 + y2 + 1e-30)
    return (j + float(np.clip(d, -1, 1))) * fq[1]


def sharp_block(x, fs, on, f0, fr, snr, floor_k, dur_ok):
    """Initial pitch offset, from windowed spectral peaks (no glide model, no phase derivative).

    For partials 2-8, the peak frequency in an 80 ms Hann frame centred 45 ms after the onset
    (5-85 ms) and in one centred at 120 ms (80-160 ms), each against the mean of 80 ms frames
    centred 0.4, 0.5 and 0.6 s (those available). Cents; amplitude-weighted median over partials,
    with the inter-quartile range. `late_jit` is the median |difference| between the late frames'
    own peaks: what the estimator reads where nothing should change. Needs f0 above about 55 Hz
    to separate partials with an 80 ms window; below that the numbers are marked unreliable.
    """
    lw = 0.08
    n = int(round(lw * fs)) | 1
    win = np.hanning(n)
    nfft = 1 << 18
    fq = np.fft.rfftfreq(nfft, 1 / fs)

    def frame(tc):
        a = on + int(tc * fs) - n // 2
        seg = np.zeros(n)
        lo, hi = max(a, 0), min(a + n, len(x))
        if hi > lo:
            seg[lo - a : hi - a] = x[lo:hi]
        return seg

    late_t = [t for t in (0.4, 0.5, 0.6) if t + lw / 2 <= dur_ok]
    out = dict(
        reliable=bool(f0 >= 55),
        n_part=0,
        sharp45=np.nan,
        sharp120=np.nan,
        iqr45=np.nan,
        late_jit=np.nan,
    )
    if len(late_t) < 2:
        return out
    rows = []
    jits = []
    for k in range(1, 8):
        if snr[k] < 15:
            continue
        if floor_k is not None:
            a1, a2 = on + int(0.12 * fs), on + int(0.121 * fs)
            lvl = db(np.abs(demod(x, fs, fr[k], win_for(f0), a1, a2)))[0]
            if lvl < floor_k[k] + FLOOR_MARGIN_DB:
                continue
        lates = [_peak(frame(t), win, nfft, fq, fr[k], 0.018) for t in late_t]
        if any(v is None for v in lates):
            continue
        ref = float(np.mean(lates))
        e1 = _peak(frame(0.045), win, nfft, fq, fr[k], 0.018)
        e2 = _peak(frame(0.12), win, nfft, fq, fr[k], 0.018)
        if e1 is None or e2 is None:
            continue
        ph = np.exp(-2j * np.pi * fr[k] * np.arange(n) / fs)
        w = float(np.abs(np.sum(frame(0.12) * win * ph)))
        rows.append((1200 * np.log2(e1 / ref), 1200 * np.log2(e2 / ref), w))
        jits.append(abs(1200 * np.log2(lates[0] / lates[-1])))
    if not rows:
        return out
    r = np.array(rows)
    o = np.argsort(r[:, 0])
    cw = np.cumsum(r[o, 2]) / r[:, 2].sum()
    at = lambda q: float(r[o, 0][min(np.searchsorted(cw, q), len(r) - 1)])  # noqa: E731
    o2 = np.argsort(r[:, 1])
    cw2 = np.cumsum(r[o2, 2]) / r[:, 2].sum()
    out.update(
        n_part=len(rows),
        sharp45=at(0.5),
        iqr45=at(0.75) - at(0.25),
        sharp120=float(r[o2, 1][min(np.searchsorted(cw2, 0.5), len(r) - 1)]),
        late_jit=float(np.median(jits)),
    )
    return out


def sharp_if_block(x, fs, on, f0, fr, snr, floor_k, dur_ok):
    """Initial pitch offset from the instantaneous frequency (phase slope) of partials 2-7.

    Each partial is demodulated with a Hann window of max(2/f0, 20 ms). Its instantaneous
    frequency is averaged with power weights over three windows: `win` = max(5 ms, L/2) to 85 ms,
    `early` = the first 20 ms of that, `null` = 200-280 ms. Each is expressed in cents against the
    same partial's power-weighted mean at 0.4-0.6 s. Across partials: the median of those within
    10 cents of the median, and only if three or more agree; otherwise NaN. `null` is what the
    estimator reads at a time when the real pitch should be steady, so it is the jitter floor.
    A power-weighted mean favours the loud first milliseconds, so it reads a short glide larger
    than the Hann-frame `sharp_block`. Needs f0 >= 55 Hz and a note of at least 0.7 s.
    """
    out = dict(reliable=bool(f0 >= 55), n_part=0, win=np.nan, early=np.nan, null=np.nan)
    if f0 < 55 or dur_ok < 0.7:
        return out
    L = max(2.0 / f0, 0.02)
    n1 = min(len(x), on + int(0.8 * fs))
    t = np.arange(n1 - on) / fs
    rows = []
    for k in range(1, 7):
        if snr[k] < 15:
            continue
        z = demod(x, fs, fr[k], L, on, n1)
        inst = np.gradient(np.unwrap(np.angle(z))) * fs / (2 * np.pi)
        a2 = np.abs(z) ** 2
        if floor_k is not None and db(np.sqrt(a2[int(0.12 * fs)])) < floor_k[k] + FLOOR_MARGIN_DB:
            continue

        def wm(t0, t1, inst=inst, a2=a2):
            m = (t >= t0) & (t <= t1)
            return float(np.sum(inst[m] * a2[m]) / (np.sum(a2[m]) + 1e-30))

        late = wm(0.4, 0.6)
        t0 = max(0.005, L / 2)

        def cents(v, k=k, late=late):
            return 1200 * np.log2((fr[k] + v) / (fr[k] + late))

        rows.append((cents(wm(t0, 0.085)), cents(wm(t0, t0 + 0.02)), cents(wm(0.2, 0.28))))
    if not rows:
        return out
    r = np.array(rows)

    def robust(v):
        md = np.median(v)
        ag = v[np.abs(v - md) <= 10]
        return float(np.median(ag)) if len(ag) >= 3 else np.nan

    out.update(n_part=len(rows), win=robust(r[:, 0]), early=robust(r[:, 1]), null=robust(r[:, 2]))
    return out


def rise_block(x, fs, on, f0, fr):
    tg = np.arange(0, onsetm.TMAX + 1e-9, 0.0025)
    p = np.array([onsetm.partial_env(x, fs, on, f, f0, tg) for f in fr[:8]])
    tb, eb = onsetm.bb_env(x, fs, on, f0)
    tpk_bb, _, _, rise_bb = onsetm.rise_times(tb, eb)
    m = tb <= onsetm.TMAX
    tpk_max = float(tb[m][int(np.argmax(eb[m]))])
    rows = [onsetm.rise_times(tg, p[n]) for n in range(len(p))]
    return dict(
        tpk_bb=float(tpk_bb),
        rise_bb=float(rise_bb),
        tpk_bb_max=tpk_max,
        tpk_p=[float(r[0]) for r in rows],
        rise_p=[float(r[3]) for r in rows],
    )


def hf_block(x, fs, on, lo=3000.0, hi=10000.0):
    """3-10 kHz level profile re the broadband rms at 120-200 ms, and burst peak time."""
    hi = min(hi, 0.45 * fs)
    a = max(0, on - int(0.02 * fs))
    b = min(len(x), on + int(0.35 * fs))
    y = sosfiltfilt(butter(4, [lo, hi], "bp", fs=fs, output="sos"), x[a:b])
    o = on - a

    def rms(t0, t1):
        i0, i1 = o + int(t0 * fs), o + int(t1 * fs)
        seg = y[max(i0, 0) : i1]
        return float(np.sqrt(np.mean(seg**2))) if len(seg) else float("nan")

    bb0, bb1 = on + int(0.12 * fs), on + int(0.2 * fs)
    steady = float(np.sqrt(np.mean(x[bb0:bb1] ** 2))) if bb1 <= len(x) else float("nan")
    edges = [(0, 0.005), (0.005, 0.01), (0.01, 0.02), (0.02, 0.04), (0.04, 0.08), (0.1, 0.2)]
    prof = {f"{round(p * 1e3)}-{round(q * 1e3)}ms": float(db(rms(p, q) / steady)) for p, q in edges}
    w = int(0.001 * fs)
    c = np.concatenate([[0], np.cumsum(y**2)])
    ii = np.arange(o, min(o + int(0.03 * fs), len(y) - w))
    e = np.sqrt((c[ii + w] - c[ii]) / w)
    tpk = float(np.argmax(e) / fs) if len(e) else float("nan")
    return dict(
        hf_0_5=prof["0-5ms"],
        prof=prof,
        hf_tpk=tpk,
        wave_0_5=y[o : o + int(0.005 * fs)],
        steady=steady,
    )


def buzz_block(x, fs, on, f0, B, floor_x=None, band=(1000.0, 6000.0)):
    """Buzz measures over 20-300 ms.

    valley_db: 10 log10 of the 10th over the 90th percentile of the bin power in 1-6 kHz of a Hann
      spectrum. A clean harmonic comb has deep valleys (very negative); anything that fills the
      valleys (buzz, inharmonic rattle, room noise) moves it toward 0. It needs no partial
      positions, so it does not depend on the inharmonicity estimate.
    noise_valley_db: median bin power of the noise segment over the note's 90th percentile (same
      window); if it is within ~6 dB of valley_db the valley is noise-limited, not buzz.
    am_f0: depth 2|A(f0)|/A(0) of the 1.5-6 kHz Hilbert envelope (log-detrended), 30-300 ms.
    tilt_db: 1-6 kHz power over 0-1 kHz power (20-300 ms).
    """
    a, b = on + int(0.02 * fs), on + int(0.30 * fs)
    seg = x[a:b]
    if len(seg) < int(0.2 * fs):
        return {}
    nfft = 1 << 17
    pw = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft)) ** 2
    fq = np.fft.rfftfreq(nfft, 1 / fs)
    inb = (fq >= band[0]) & (fq <= min(band[1], 0.45 * fs))
    p10, p50, p90 = np.percentile(pw[inb], [10, 50, 90])
    out = dict(
        valley_db=float(10 * np.log10(p10 / (p90 + 1e-30) + 1e-30)),
        tilt_db=float(10 * np.log10(pw[inb].sum() / (pw[fq < 1000].sum() + 1e-30) + 1e-30)),
    )
    if floor_x is not None and len(floor_x) >= len(seg):
        fx = floor_x[: len(seg)]
        pn = np.abs(np.fft.rfft(fx * np.hanning(len(fx)), nfft)) ** 2
        out["noise_valley_db"] = float(10 * np.log10(np.median(pn[inb]) / (p90 + 1e-30) + 1e-30))
    a2, b2 = max(0, on - int(0.02 * fs)), min(len(x), on + int(0.32 * fs))
    y = sosfiltfilt(butter(4, [1500, min(6000, 0.45 * fs)], "bp", fs=fs, output="sos"), x[a2:b2])
    env = np.abs(hilbert(y))[(on - a2) + int(0.03 * fs) : (on - a2) + int(0.30 * fs)]
    tt = np.arange(len(env)) / fs
    if len(env) > int(0.15 * fs) and env.min() > 0:
        p = np.polyfit(tt, np.log(env + 1e-12), 1)
        r = env / np.exp(np.polyval(p, tt))
        r = r / r.mean() - 1
        w = np.hanning(len(r))
        ds = [
            abs(np.sum(r * w * np.exp(-2j * np.pi * fm * tt))) * 2 / w.sum()
            for fm in (f0 * 0.97, f0, f0 * 1.03)
        ]
        out["am_f0"] = float(max(ds))
    return out


def beat_block(x, fs, on, f0, fr, snr, floor_k, dur_ok):
    """Slow amplitude modulation (2-15 Hz; slower cannot be told from the decay shape on notes under
    2 s) of partials 1-4: detrended dB residual rms, and the
    strongest modulation frequency with its prominence over the 1-15 Hz median."""
    w = max(2.0 / f0, 0.02)
    res = {}
    for k in range(4):
        if snr[k] < 10:
            continue
        n1 = min(len(x), on + int(2.2 * fs))
        z = demod(x, fs, fr[k], w, on, n1)
        lv = db(np.abs(z))
        t = np.arange(len(lv)) / fs
        ok = (t >= 0.15) & (t <= min(dur_ok, 2.0))
        if floor_k is not None:
            ok &= lv > floor_k[k] + FLOOR_MARGIN_DB
        idx = np.where(ok)[0]
        if len(idx) == 0:
            continue
        brk = np.where(np.diff(idx) > 1)[0]
        if len(brk):
            idx = idx[: brk[0] + 1]
        if t[idx[-1]] - t[idx[0]] < 0.6:
            continue
        step = int(HOP * fs)
        tt, yy = t[idx][::step], lv[idx][::step]
        order = 3 if tt[-1] - tt[0] < 1.2 else 4
        r = yy - np.polyval(np.polyfit(tt, yy, order), tt)
        m = max(3, int(0.4 / HOP) | 1)
        padr = np.pad(r, m // 2, mode="reflect")
        r = r - np.convolve(padr, np.ones(m) / m, mode="valid")
        nfft = 4096
        sp = np.abs(np.fft.rfft(r * np.hanning(len(r)), nfft))
        fq = np.fft.rfftfreq(nfft, HOP)
        m = (fq >= 2) & (fq <= 15)
        j = int(np.argmax(sp[m]))
        res[k + 1] = dict(
            rms_db=float(np.std(r)),
            f_hz=float(fq[m][j]),
            prom=float(sp[m][j] / (np.median(sp[m]) + 1e-12)),
            span_s=float(tt[-1] - tt[0]),
        )
    return res


def analyse(x: np.ndarray, fs: int, f0_nom: float, floor_x: np.ndarray | None = None) -> dict:
    """All measures for one note."""
    x = np.asarray(x, float)
    on, tail_seen = onset_robust(x, fs)
    fr, snr, f0, bcoef = find_partials(x, fs, on, f0_nom)
    dur_after = (len(x) - on) / fs
    w = win_for(f0)
    dur_ok = dur_after - w / 2
    floor_k = noise_levels(floor_x, fs, fr, f0)
    n1 = min(len(x), on + int(1.6 * fs))
    step = int(HOP * fs)
    lv = np.array([db(np.abs(demod(x, fs, fr[k], w, on, n1)))[::step] for k in range(NP)])
    t = np.arange(lv.shape[1]) * step / fs
    out = dict(
        f0=float(f0),
        B=float(bcoef),
        fr=fr.tolist(),
        snr=snr.tolist(),
        onset_s=on / fs,
        onset_old_s=onsetm.onset(x, fs) / fs,
        tail_seen=tail_seen,
        dur_after=dur_after,
        win_s=w,
        floor_db=None if floor_k is None else floor_k.tolist(),
        peak_db=float(lv.max()),
        lv_pk=lv.max(1).tolist(),
    )
    per = []
    for k in range(NP):
        present = snr[k] >= 10 and lv[k].max() > lv.max() - 60
        fl = None if floor_k is None else floor_k[k]
        per.append(decay_block(t, lv[k], fl, dur_ok) if present else None)
    out["decay"] = per
    present = [k for k in range(4, NP) if snr[k] >= 10 and lv[k].max() > lv.max() - 60]
    if present:
        pw = 10 * np.log10(sum(10 ** (lv[k] / 10) for k in present))
        fl = None
        if floor_k is not None:
            fl = float(10 * np.log10(sum(10 ** (floor_k[k] / 10) for k in present)))
        out["decay_hi"] = decay_block(t, pw, fl, dur_ok)
    else:
        out["decay_hi"] = None
    out["n_hi"] = len(present)
    out["sharp"] = sharp_block(x, fs, on, f0, fr, snr, floor_k, dur_ok)
    out["sharp_if"] = sharp_if_block(x, fs, on, f0, fr, snr, floor_k, dur_ok)
    out["rise"] = rise_block(x, fs, on, f0, fr)
    h = hf_block(x, fs, on)
    out["hf"] = {k: v for k, v in h.items() if k not in ("wave_0_5", "steady")}
    if floor_x is not None and len(floor_x) > int(0.1 * fs):
        yn = sosfiltfilt(
            butter(4, [3000, min(10000, 0.45 * fs)], "bp", fs=fs, output="sos"), floor_x
        )
        out["hf"]["noise_db"] = float(db(np.sqrt(np.mean(yn**2)) / h["steady"]))
    out["buzz"] = buzz_block(x, fs, on, f0, bcoef, floor_x)
    out["beat"] = beat_block(x, fs, on, f0, fr, snr, floor_k, dur_ok)
    return out
