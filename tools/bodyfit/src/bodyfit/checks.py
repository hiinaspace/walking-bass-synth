"""Is there a fixed linear body, and how well are body and string told apart?

    uv run --project tools/bodyfit python -m bodyfit.checks

Reads the partial tables under cache/bodyfit/tables/ and prints:

1. split-half: the fixed-frequency term fitted on even keys vs odd keys (same velocities),
2. velocity: fitted on each velocity alone (linearity in level),
3. stereo: SWAM's left vs right channel,
4. how much of the level variance the fixed-frequency term explains beyond a string term,
5. a synthetic guard: a known body *and* a known excitation change imposed on our bare string's
   table, with SWAM-sized scatter, and how much of each the fit recovers or swaps.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from . import data, sepfit
from .target import T_REF, ratio_rows

T = Path("cache/bodyfit/tables")
LO, HI = 45.0, 2500.0


def detrend(f, y, m):
    A = np.stack([np.ones(m.sum()), np.log(f[m])], 1)
    c, *_ = np.linalg.lstsq(A, y[m], rcond=None)
    return y - (c[0] + c[1] * np.log(f))


def support(sub, w, nodes):
    return (sepfit.hat_basis(np.log(sub["f"]), np.log(nodes)) * w[:, None]).sum(0)


def compare(name, fa, fb, mask_extra=None):
    f = fa.f_nodes
    m = (f >= LO) & (f <= HI)
    if mask_extra is not None:
        m &= mask_extra
    da, db = detrend(f, fa.B, m), detrend(f, fb.B, m)
    d = (da - db)[m]
    spread = np.std(da[m])
    print(
        f"{name}: rms diff {np.sqrt(np.mean(d**2)):.2f} dB, max {np.abs(d).max():.2f} dB "
        f"(body contrast rms {spread:.1f} dB, {LO:.0f}-{HI:.0f} Hz, affine removed)"
    )
    return d


def fit_rows(sub, R, w, sel):
    return sepfit.fit(sub["note"][sel], sub["n"][sel], sub["f"][sel], R[sel], w[sel])


def main() -> int:
    S = data.table(T / "swam_held_mid.npz")
    Y = data.table(T / "syn_held.npz")
    sub, R, w, _ = ratio_rows(S, Y, T_REF)
    full = sepfit.fit(sub["note"], sub["n"], sub["f"], R, w)
    sup = support(sub, w, full.f_nodes)
    well = sup > 3

    print("== 1. split half (even vs odd keys)")
    ev = sub["key"] % 2 == 0
    compare("even/odd keys", fit_rows(sub, R, w, ev), fit_rows(sub, R, w, ~ev), well)

    print("== 2. velocity")
    fv = {v: fit_rows(sub, R, w, sub["vel"] == v) for v in (40, 80, 120)}
    d = compare("vel 40 vs 120", fv[40], fv[120], well)
    fm = full.f_nodes[(full.f_nodes >= LO) & (full.f_nodes <= HI) & well]
    print(
        "  40-120 by freq:",
        " ".join(f"{a:.0f}:{b:+.1f}" for a, b in zip(fm[::3], d[::3], strict=True)),
    )
    compare("vel 80 vs 120", fv[80], fv[120], well)

    print("== 3. stereo (SWAM alone, L vs R)")
    fits = {}
    for ch in ("L", "R"):
        C = data.table(T / f"swam_held_{ch}.npz")
        L = data.level_at(C, T_REF)
        fits[ch] = sepfit.fit(C["note"], C["n"], C["f"], L, data.weights(C, L))
    compare("L vs R", fits["L"], fits["R"], well)

    print("== 4. variance explained (weighted rms residual of R, dB)")
    note, n, f = sub["note"], sub["n"], sub["f"]
    for label, lam_B, lam_b in [
        ("note + string(n)", 1e6, 3.0),
        ("note + body(f)", 3.0, 1e6),
        ("note + string(n) + body(f)", 3.0, 3.0),
    ]:
        s = sepfit.fit(note, n, f, R, w, lam_B=lam_B, lam_b=lam_b)
        print(
            f"  {label:28s} rms {np.sqrt(np.average(s.resid**2, weights=w)):.2f}, "
            f"median|r| {np.median(np.abs(s.resid[w > 0])):.2f}"
        )

    print("== 5. synthetic guard: known body + known pluck-position change on our table")
    rng = np.random.default_rng(3)
    Hdb = sepfit.eval_B(full, f)  # a realistic-contrast body: the fitted one

    # excitation change: pluck at 0.15 instead of 0.22 of the string (comb ratio, floored)
    def comb(p):
        return 20 * np.log10(np.maximum(np.abs(np.sin(np.pi * n * p)), 0.05))

    bdb = comb(0.15) - comb(0.22)
    resid_sd = 3.8
    Ly = data.level_at(Y, T_REF)
    i_s, i_y = data.pair(S, Y)
    base = Ly[i_y]
    test = base + Hdb + bdb + rng.normal(0, resid_sd, len(base))
    ratio = test - base
    s = sepfit.fit(note, n, f, ratio, w)
    Bt = full.B
    m = (s.f_nodes >= LO) & (s.f_nodes <= HI) & well
    e = detrend(s.f_nodes, s.B, m) - detrend(s.f_nodes, Bt, m)
    print(
        f"  body recovered: rms err {np.sqrt(np.mean(e[m] ** 2)):.2f} dB, "
        f"max {np.abs(e[m]).max():.2f} dB (true body contrast rms "
        f"{np.std(detrend(s.f_nodes, Bt, m)[m]):.1f} dB)"
    )
    # how much of the excitation change leaked into the body: fit without the comb term
    s2 = sepfit.fit(note, n, f, base + Hdb + rng.normal(0, resid_sd, len(base)) - base, w)
    leak = detrend(s.f_nodes, s.B, m) - detrend(s.f_nodes, s2.B, m)
    print(
        f"  excitation change leaking into body: rms {np.sqrt(np.mean(leak[m] ** 2)):.2f} dB "
        f"(the comb change itself is rms {np.std(bdb[w > 0]):.1f} dB over partials)"
    )
    bn = sepfit.eval_b(s, n) - sepfit.eval_b(s2, n)
    ok = (w > 0) & (n <= 40)
    cb = np.corrcoef(bn[ok], bdb[ok])[0, 1]
    print(f"  string term picks up the comb change: corr {cb:.2f} (n <= 40)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
