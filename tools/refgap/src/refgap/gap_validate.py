"""Validate the estimators in gap_measure on synthetic notes with known answers.

    uv run --project tools/refgap python -m refgap.gap_validate > cache/refgap/validation.txt

Each block prints truth, estimate and the error, for four pitches (41, 69, 110, 196 Hz). The
numbers quoted as the "estimator floor" in docs/real-bass-gaps.md come from here.
"""

from __future__ import annotations

import numpy as np
from scipy.signal import butter, sosfilt

from refgap import gap_measure as M

FS = 44100
F0S = [41.2, 69.3, 110.0, 196.0]
RNG = np.random.default_rng(1)


def note(
    f0,
    dur=2.0,
    pre=0.05,
    n_part=150,
    rate=lambda k: min(30 + 8 * k, 200),  # dB/s
    late=None,  # (knee_s, late dB/s) -> after the knee the decay continues at this rate
    glide=(0.0, 0.05),  # (cents at t=0, tau s); positive = sharp
    rise=0.0,  # critically damped rise tau (s), 0 = instant
    noise=0.0,  # white noise rms
    beat=None,  # (df Hz, depth 0-1) on partial 1-3 (second tone at f + df)
    burst=0.0,  # 3-10 kHz noise burst rms, 3 ms long
    click=0.0,  # per-period click amplitude (buzz)
    B=2e-5,
    fs=FS,
):
    n = int((pre + dur) * fs)
    t = np.arange(n) / fs - pre
    x = np.zeros(n)
    on = t >= 0
    tc = np.where(on, t, 0)
    g = glide[0]
    cents = g * np.exp(-tc / glide[1])
    scale = 2 ** (cents / 1200)
    for k in range(1, n_part + 1):
        fk = k * f0 * np.sqrt(1 + B * k * k)
        if fk > 0.4 * fs:
            break
        r = rate(k)
        if late is None:
            env_db = -r * tc
        else:
            kn, rl = late
            env_db = -r * np.minimum(tc, kn) - rl * np.maximum(tc - kn, 0)
        a = 10 ** (env_db / 20) / k
        if rise > 0:
            u = tc / rise
            a = a * (1 - (1 + u) * np.exp(-u))
        # phase from integrated frequency, glide included
        inc = np.cumsum(fk * scale) / fs
        ph = 2 * np.pi * (inc - inc[np.argmax(on)])
        sig = a * np.cos(ph)
        if beat is not None and k <= 3:
            df, depth = beat
            sig = sig + depth * a * np.cos(ph + 2 * np.pi * df * tc)
        x += np.where(on, sig, 0)
    x *= 0.3
    nf = int(0.0015 * fs)
    i0 = int(pre * fs)
    x[i0 : i0 + nf] *= np.sin(0.5 * np.pi * np.arange(nf) / nf) ** 2
    if burst:
        nb = int(0.003 * fs)
        b = RNG.standard_normal(nb)
        b = sosfilt(butter(4, [3000, 10000], "bp", fs=fs, output="sos"), b)
        b *= burst / b.std()
        i0 = int(pre * fs)
        x[i0 : i0 + nb] += b * np.hanning(nb)
    if click:
        per = int(fs / f0)
        for i0 in range(int(pre * fs), int((pre + 0.35) * fs), per):
            nb = int(0.0004 * fs)
            c = RNG.standard_normal(nb) * np.hanning(nb) * click
            c = sosfilt(butter(4, [1500, 6000], "bp", fs=fs, output="sos"), c)
            x[i0 : i0 + nb] += c * np.exp(-(i0 / fs - pre) / 0.15)
    if noise:
        x += noise * RNG.standard_normal(n)
    return x


def noise_seg(noise, fs=FS, dur=0.6):
    return noise * RNG.standard_normal(int(dur * fs))


def line(label, *vals):
    print(f"{label:34s}" + "".join(f"{v:>12}" for v in vals))


def head(title):
    print(f"\n## {title}")
    line("", *[f"f0={f:.0f}" for f in F0S])


def v_decay():
    head("decay: single exponential, truth -> early/late estimate (dB/s), partial 6")
    for truth in (60, 120, 200):
        e, la = [], []
        for f0 in F0S:
            x = note(f0, rate=lambda k, tr=truth: tr, noise=3e-5)
            r = M.analyse(x, FS, f0, noise_seg(3e-5))
            d = r["decay"][5]
            e.append(f"{-d['early']:.0f}" if d and np.isfinite(d["early"]) else "-")
            la.append(f"{-d['late']:.0f}" if d and np.isfinite(d["late"]) else "-")
        line(f"truth {truth} early", *e)
        line(f"truth {truth} late", *la)
    head("two-slope: truth early 150 / late 40 dB/s, knee 0.25 s; estimate s1, s2, tk, knee flag")
    rows = {"s1": [], "s2": [], "tk": [], "flag": []}
    for f0 in F0S:
        x = note(f0, rate=lambda k: 150, late=(0.25, 40), noise=3e-6)
        r = M.analyse(x, FS, f0, noise_seg(3e-6))
        d = r["decay"][4]
        two = d["two"] if d else None
        if two:
            rows["s1"].append(f"{-two['s1']:.0f}")
            rows["s2"].append(f"{-two['s2']:.0f}")
            rows["tk"].append(f"{two['tk']:.2f}")
            rows["flag"].append(str(two["knee"]))
        else:
            for k in rows:
                rows[k].append("-")
    for k, v in rows.items():
        line(k, *v)
    head("false knee rate on single exponentials (60 / 120 dB/s, partials 1-12 present), of 24")
    fa = []
    for f0 in F0S:
        c = tot = 0
        for rate in (60, 120):
            x = note(f0, rate=lambda k, rt=rate: rt, noise=1e-5)
            r = M.analyse(x, FS, f0, noise_seg(1e-5))
            for d in r["decay"]:
                if d and d["two"]:
                    tot += 1
                    c += d["two"]["knee"]
        fa.append(f"{c}/{tot}")
    line("false knees", *fa)
    head("knee from the noise floor (no floor segment given): single 60 dB/s, noise -60 dB")
    fa = []
    for f0 in F0S:
        x = note(f0, rate=lambda k: 60, noise=1e-3, dur=2.0)
        r = M.analyse(x, FS, f0, None)
        c = tot = 0
        for d in r["decay"]:
            if d and d["two"]:
                tot += 1
                c += d["two"]["knee"]
        fa.append(f"{c}/{tot}")
    line("knees with floor unknown", *fa)
    fa = []
    for f0 in F0S:
        x = note(f0, rate=lambda k: 60, noise=1e-3, dur=2.0)
        r = M.analyse(x, FS, f0, noise_seg(1e-3))
        c = tot = 0
        for d in r["decay"]:
            if d and d["two"]:
                tot += 1
                c += d["two"]["knee"]
        fa.append(f"{c}/{tot}")
    line("knees with floor segment", *fa)


def v_glide():
    head("initial sharpness: +25 cents tau 30 / 60 ms -> sharp45 / sharp120 (cents), late_jit")
    w = np.hanning(int(0.08 * FS) | 1)
    for tau in (0.03, 0.06):
        d1, d2, jt = [], [], []
        for f0 in F0S:
            x = note(f0, glide=(25.0, tau), noise=1e-5)
            r = M.analyse(x, FS, f0, noise_seg(1e-5))["sharp"]
            d1.append(f"{r['sharp45']:.1f}")
            d2.append(f"{r['sharp120']:.1f}")
            jt.append(f"{r['late_jit']:.2f}")

        def hw(tc, tau=tau, w=w):
            t = np.arange(len(w)) / FS - len(w) / 2 / FS + tc
            m = t >= 0
            return float(np.sum(w[m] * 25 * np.exp(-t[m] / tau)) / w.sum())

        line(f"tau {tau * 1e3:.0f} ms sharp45 (window-mean {hw(0.045):.1f})", *d1)
        line(f"tau {tau * 1e3:.0f} ms sharp120 (window-mean {hw(0.12):.1f})", *d2)
        line(f"tau {tau * 1e3:.0f} ms late_jit", *jt)
    d = []
    for f0 in F0S:
        x = note(f0, glide=(0.0, 0.05), noise=1e-5)
        r = M.analyse(x, FS, f0, noise_seg(1e-5))["sharp"]
        d.append(f"{r['sharp45']:.2f}")
    line("no glide: sharp45 (true 0)", *d)
    head("sharp_if (instantaneous frequency): +25 cents glide -> win / early / null (cents)")
    for tau in (0.0, 0.03, 0.06):
        for key in ("win", "early", "null"):
            d = []
            for f0 in F0S:
                g = (25.0, tau) if tau else (0.0, 0.05)
                x = note(f0, glide=g, noise=1e-5)
                v = M.analyse(x, FS, f0, noise_seg(1e-5))["sharp_if"][key]
                d.append(f"{v:.1f}")
            line(f"glide 25 c tau {tau * 1e3:.0f} ms: {key}", *d)
    # truth for the window readings: power-weighted mean of 25 exp(-t/tau) over the same windows
    for tau in (0.03, 0.06):
        t = np.arange(0.01, 0.085, 1e-4)
        # power weight of a partial decaying at 54 dB/s (rate(k=3))
        a2 = 10 ** (-2 * 54 * t / 20)
        tr = float(np.sum(25 * np.exp(-t / tau) * a2) / np.sum(a2))
        print(f"   power-weighted truth, 10-85 ms, tau {tau * 1e3:.0f} ms: {tr:.1f} cents")


def v_rise():
    head("rise: critically damped tau; broadband / partial-3 tpk and rise (ms), 10-90 = 3.36 tau")
    for tau in (0.0, 0.005, 0.01, 0.02):
        a, b, c, m = [], [], [], []
        for f0 in F0S:
            x = note(f0, rise=tau, rate=lambda k: 40)
            r = M.analyse(x, FS, f0)["rise"]
            a.append(f"{r['tpk_bb'] * 1e3:.0f}")
            m.append(f"{r['tpk_bb_max'] * 1e3:.0f}")
            b.append(f"{r['tpk_p'][2] * 1e3:.0f}")
            c.append(f"{r['rise_p'][2] * 1e3:.0f}")
        line(f"tau {tau * 1e3:.0f}: bb tpk (true {tau * 1e3:.0f}.. )", *a)
        line(f"tau {tau * 1e3:.0f}: bb argmax tpk", *m)
        line(f"tau {tau * 1e3:.0f}: p3 tpk (true {tau * 1e3:.0f}.. )", *b)
        line(f"tau {tau * 1e3:.0f}: p3 rise (true {3.36 * tau * 1e3:.0f})", *c)


def v_hf():
    head("3-10 kHz burst: truth burst rms -> hf_0_5 (dB re broadband 120-200 ms)")
    for burst in (0.0, 0.003, 0.01, 0.03):
        h = []
        for f0 in F0S:
            x = note(f0, burst=burst, rate=lambda k: 40)
            h.append(f"{M.analyse(x, FS, f0)['hf']['hf_0_5']:.1f}")
        line(f"burst rms {burst}", *h)


def v_buzz():
    head("buzz: per-period click amplitude -> valley_db / am_f0")
    for click in (0.0, 0.003, 0.01, 0.03):
        a, b = [], []
        for f0 in F0S:
            x = note(f0, click=click, rate=lambda k: min(40 + 4 * k, 200))
            z = M.analyse(x, FS, f0)["buzz"]
            a.append(f"{z['valley_db']:.1f}")
            b.append(f"{z.get('am_f0', float('nan')):.2f}")
        line(f"click {click} valley_db", *a)
        line(f"click {click} am_f0", *b)


def v_beat():
    head("beating null: two-slope decay 80 -> 20 dB/s at 0.4 s, no beat, noise -100 dB")
    a = []
    for f0 in F0S:
        x = note(f0, late=(0.4, 20), rate=lambda k: 80, dur=2.2, noise=1e-5)
        r = M.analyse(x, FS, f0, noise_seg(1e-5))["beat"]
        a.append(f"{max(v['rms_db'] for v in r.values()):.2f}" if r else "-")
    line("max rms dB over partials 1-4", *a)
    head("beating: partial 1-3 two-tone, df Hz depth 0.3 -> max rms_db / f_hz / prom (partial 2)")
    for df in (0.0, 2.0, 5.0, 10.0):
        a, b, c = [], [], []
        for f0 in F0S:
            beat = None if df == 0 else (df, 0.3)
            x = note(f0, beat=beat, rate=lambda k: 25, dur=2.2, noise=1e-5)
            r = M.analyse(x, FS, f0, noise_seg(1e-5))["beat"]
            p = r.get(2)
            a.append(f"{p['rms_db']:.2f}" if p else "-")
            b.append(f"{p['f_hz']:.1f}" if p else "-")
            c.append(f"{p['prom']:.1f}" if p else "-")
        line(f"df {df} rms dB", *a)
        line(f"df {df} peak Hz", *b)
        line(f"df {df} prominence", *c)


def v_onset():
    head("onset with a steady tone (previous-note tail) from t=0: true onset 50 ms")
    for tail_db in (-40, -25, -15):
        a, b = [], []
        for f0 in F0S:
            x = note(f0, rate=lambda k: 40, pre=0.05)
            tt = np.arange(len(x)) / FS
            tail = 10 ** (tail_db / 20) * 0.3 * np.sin(2 * np.pi * f0 * 1.059 * tt)
            tail *= np.minimum(tt / 0.002, 1)
            on, seen = M.onset_robust(x + tail, FS)
            old = M.onsetm.onset(x + tail, FS)
            a.append(f"{on / FS * 1e3:.1f}{'*' if seen else ''}")
            b.append(f"{old / FS * 1e3:.1f}")
        line(f"tail {tail_db} dB: robust onset ms (true 50)", *a)
        line(f"tail {tail_db} dB: plain -40 dB onset", *b)


if __name__ == "__main__":
    for fn in (v_decay, v_glide, v_rise, v_hf, v_buzz, v_beat, v_onset):
        fn()
