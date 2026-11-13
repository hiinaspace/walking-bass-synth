# /// script
# dependencies = ["numpy", "scipy"]
# ///
"""Validate meas.yin + transition on synthetic linear slides and steps."""

import numpy as np

import meas

fs = 48000


def glide(p0, p1, D, ts=0.6, dur=2.0, t60=3.0, nh=12):
    t = np.arange(int(dur * fs)) / fs
    u = np.clip((t - ts) / D, 0, 1) if D > 0 else (t >= ts) * 1.0
    p = p0 + (p1 - p0) * u
    ph = 2 * np.pi * np.cumsum(meas.hz(p)) / fs
    y = sum(np.sin(k * ph) / k**0.8 for k in range(1, nh + 1)) * 10 ** (-3 * t / t60)
    return y * 0.2


rows = []
for p0 in (40, 47, 52, 60, 66):
    for iv in (-3, -1, 2, 4):
        for D in (0.0, 0.02, 0.04, 0.06, 0.1, 0.2, 0.5, 0.8):
            y = glide(p0, p0 + iv, D)
            t, p, lv, span = meas.yin(y, fs, [p0, p0 + iv])
            r = meas.transition(t, p, 0.6, 0.6 + D + 0.6, p0, p0 + iv)
            rows.append(
                (
                    p0,
                    iv,
                    D,
                    r.get("dur_raw", np.nan),
                    span,
                    r.get("c10", np.nan),
                    r["fin"],
                )
            )
rows = np.array(rows)
st = rows[rows[:, 2] == 0]
K = np.median(st[:, 3] / st[:, 4])
print(
    "step: raw dur / span median K =",
    round(K, 3),
    " range",
    np.round((st[:, 3] / st[:, 4]).min(), 3),
    np.round((st[:, 3] / st[:, 4]).max(), 3),
)
meas.K_SPAN = K
print(" p0  iv     D   raw   corr  err%   fin-target")
worst = 0
errs = {}
for p0, iv, D, raw, span, _c10, fin in rows:
    c = meas.span_correct(raw, span)
    e = 100 * (c - D) / D if D else np.nan
    errs.setdefault(D, []).append(c if D == 0 else e)
    if D in (0.0, 0.04, 0.1, 0.5) and iv in (-1, 4):
        print(f"{p0:3.0f} {iv:+3.0f} {D:5.2f} {raw:6.3f} {c:6.3f} {e:6.1f}  {fin - p0 - iv:+.3f}")
for D, v in errs.items():
    v = np.array(v)
    print(
        f"D={D:.2f}: "
        + (
            f"corrected dur of a step: median {np.median(v) * 1000:.1f} ms max {v.max() * 1000:.1f} ms"  # noqa: E501
            if D == 0
            else f"err% median {np.median(v):+.1f}  abs max {np.abs(v).max():.1f}"
        )
    )
