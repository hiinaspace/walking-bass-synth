"""Fit a body.rs-shaped resonator bank to the measured body target.

    uv run --project tools/bodyfit python -m bodyfit.fit [--modes 24] [--hf-db X]

Bank: parallel TPT SVF bandpasses (unity peak, signed gain) + a one-pole low-passed direct path,
then one optional one-pole output low-pass (bodyrs.BodySpec). Phase is free: the magnitude
target is given minimum phase, the real gains are solved linearly against that complex target
(which fixes their signs), then frequencies, Qs and gains are refined on log magnitude.

The target is cache/bodyfit/tables/target.npz (`H`: SWAM over our bare string, dB). It is
trusted from 42 Hz (lowest fundamental) to 2.5 kHz. Above 2.5 kHz it is not identified (string
and body terms are collinear there), so the fit holds the 2.5 kHz level flat out to 4 kHz with
low weight, offset by --hf-db, and the output low-pass sets the roll-off above; the offset and
roll-off are calibrated on the long-term spectra of the owner's takes (bodyfit.audition).

`--correct FILE` (JSON: `base`, the body JSON the renders used, and `bands`, a list of
[centre Hz, dB]) adds a correction measured on the takes (bodyfit.evalr4: SWAM's long-term
third-octave spectrum minus the synth's) where the probe target is weak: in 0.8-5.5 kHz it is
added to the target; below 45 Hz, where the probes have no data, the target becomes the base
bank's own response plus the correction, held flat below the lowest band to 12 Hz.

Writes tools/bodyfit/out/body_modes.json and cache/bodyfit/plots/fit.png, and prints the error
for each bank size in --sweep.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib
import numpy as np
from scipy.optimize import least_squares

from . import bodyrs

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

FS = 48000.0
TGT = Path("cache/bodyfit/tables/target.npz")
OUT = Path("tools/bodyfit/out/body_modes.json")
PLOT = Path("cache/bodyfit/plots")
F_LO, F_HI = 42.0, 2500.0


CORR_HI = (800.0, 5500.0)
MODES_ONLY_MAX_Q = 12.0
CORR_LO = 45.0
SUB_LO = 12.0


def target_curve(hf_db: float, correct: dict | None = None):
    d = np.load(TGT)
    fn, H, sd, sup = d["f"], d["H"], d["sd"], d["support"]
    f = 20 * 2 ** (np.arange(0, np.log2(8000 / 20) * 48 + 1) / 48)
    T = np.interp(np.log(f), np.log(fn), H)
    s = np.interp(np.log(f), np.log(fn), sd)
    su = np.interp(np.log(f), np.log(fn), sup)
    # Below the lowest fundamental: keep the measured 12 dB/oct-ish fall (not identified).
    lo = f < F_LO
    T[lo] = np.interp(np.log(F_LO), np.log(f), T) + 12 * np.log2(f[lo] / F_LO)
    hi = f > F_HI
    T_hi = np.interp(np.log(F_HI), np.log(f), T) + hf_db
    T[hi] = T_hi
    w = np.where((f >= F_LO) & (f <= F_HI), np.minimum(su, 10) / 10 / (1 + s**2) * 4, 0.0)
    w[lo] = 0.02
    w[hi & (f <= 4000)] = 0.05
    if correct is not None:
        cf = np.array([b[0] for b in correct["bands"]])
        cd = np.array([b[1] for b in correct["bands"]])
        c = np.interp(np.log(f), np.log(cf), cd)
        m_hi = (f >= CORR_HI[0]) & (f <= CORR_HI[1])
        T[m_hi] += c[m_hi]
        w[m_hi & (f > F_HI)] = 0.3
        base = bodyrs.BodySpec.load(correct["base"])
        hb = 20 * np.log10(np.abs(bodyrs.response(base, FS, f, normalised=False)) + 1e-12)
        ref = (f >= CORR_LO) & (f <= 60.0)
        hb += np.mean(T[ref] - hb[ref])
        m_lo = f < CORR_LO
        sub = hb + c
        sub[f < cf[0]] = np.interp(np.log(cf[0]), np.log(f), sub)
        # join smoothly into the probe target over 45-50 Hz
        T[m_lo] = sub[m_lo]
        w[m_lo] = np.where(f[m_lo] >= SUB_LO, 0.3, 0.0)
    T -= np.average(T, weights=np.maximum(w, 1e-6))
    return f, T, w


def min_phase(f, T_db):
    """Minimum-phase complex response with magnitude T_db, via the real cepstrum."""
    n = 1 << 17
    fl = np.fft.rfftfreq(n, 1 / FS)
    mag = np.interp(np.log(np.maximum(fl, 1.0)), np.log(f), T_db)
    # outside [f0, f-1]: extrapolate flat (DC end) / fall 12 dB/oct above 8 kHz
    mag = np.where(fl > f[-1], T_db[-1] - 12 * np.log2(np.maximum(fl, 1) / f[-1]), mag)
    logm = mag / 20 * np.log(10)
    c = np.fft.irfft(logm, n)
    fold = np.zeros(n)
    fold[0] = c[0]
    fold[1 : n // 2] = 2 * c[1 : n // 2]
    fold[n // 2] = c[n // 2]
    Hmp = np.exp(np.fft.rfft(fold))
    return np.interp(f, fl, Hmp.real) + 1j * np.interp(f, fl, Hmp.imag)


def bp(f, fm, q):
    return bodyrs._freqz(*bodyrs._bp_ba(FS, fm, q), 2 * np.pi * f / FS)


def op(f, fc):
    return bodyrs._freqz(*bodyrs._op_ba(FS, fc), 2 * np.pi * f / FS)


def unpack(p, n):
    fm = np.exp(p[:n])
    q = np.exp(p[n : 2 * n])
    g = p[2 * n : 3 * n]
    dg, dlp, olp = p[3 * n], np.exp(p[3 * n + 1]), np.exp(p[3 * n + 2])
    return fm, q, g, dg, dlp, olp


def resp(p, n, f):
    fm, q, g, dg, dlp, olp = unpack(p, n)
    h = sum(g[i] * bp(f, fm[i], q[i]) for i in range(n)) + dg * op(f, dlp)
    return h * op(f, olp)


def fit_bank(f, T, w, n, olp0=6000.0, reg=0.1, f_start=45.0, modes_only=False):
    Hc = min_phase(f, T)
    fm = f_start * (3000 / f_start) ** (np.arange(n) / max(n - 1, 1))
    s = np.log2(3000 / f_start) / max(n - 1, 1)
    q = np.full(n, 1 / (2 ** (s / 2) - 2 ** (-s / 2)))
    dlp = 1500.0
    # linear solve of real gains against the minimum-phase complex target
    B = np.stack([bp(f, fm[i], q[i]) for i in range(n)] + [op(f, dlp)], 1) * op(f, olp0)[:, None]
    sw = np.sqrt(w + 1e-4)[:, None]
    A = np.vstack([(B * sw).real, (B * sw).imag])
    y = np.concatenate([(Hc * sw[:, 0]).real, (Hc * sw[:, 0]).imag])
    g, *_ = np.linalg.lstsq(A, y, rcond=None)
    p0 = np.concatenate([np.log(fm), np.log(q), g[:n], [g[n], np.log(dlp), np.log(olp0)]])
    sww = np.sqrt(w + 1e-4)

    def res(p):
        h = resp(p, n, f)
        e = 20 * np.log10(np.abs(h) + 1e-9) - T
        fm_, q_, g_, *_ = unpack(p, n)
        return np.concatenate([sww * e, reg * g_])

    lb = np.concatenate(
        [
            np.full(n, np.log(10)),
            np.full(n, np.log(0.5)),
            np.full(n, -50),
            [-50, np.log(200), np.log(2000)],
        ]
    )
    ub = np.concatenate(
        [
            np.full(n, np.log(9000)),
            np.full(n, np.log(25)),
            np.full(n, 50),
            [50, np.log(20000), np.log(20000)],
        ]
    )
    if modes_only:
        # body.rs runs the modes alone: no direct path, no output low-pass.
        p0[3 * n] = 0.0
        p0[3 * n + 2] = np.log(20000.0) - 1e-7
        lb[3 * n], ub[3 * n] = -1e-9, 1e-9
        lb[3 * n + 2] = np.log(20000.0) - 1e-6
        # Q above about 10 is not observable in the target (docs/swam-body-fit.md); a cap
        # keeps the bank from ringing on a narrow mode the data cannot support.
        ub[n : 2 * n] = np.log(MODES_ONLY_MAX_Q)
    p0 = np.clip(p0, lb + 1e-10, ub - 1e-10)
    r = least_squares(res, p0, bounds=(lb, ub), max_nfev=4000, x_scale="jac")
    return r.x


def extend_bank(f, T, w, base: bodyrs.BodySpec, n_extra: int, reg=0.1):
    """Keep `base`'s modes exactly and fit `n_extra` more (and one overall gain) so the sum
    follows T: the probe-identified structure stays, the extra modes carry the correction."""
    hb = sum(g * bp(f, fm, q) for fm, q, g in base.modes)
    sww = np.sqrt(w + 1e-4)
    f0 = np.concatenate([[22.0, 32.0], np.geomspace(1100, 3500, max(n_extra - 2, 1))])[:n_extra]

    def unpack_x(p):
        return (
            p[0],
            np.exp(p[1 : 1 + n_extra]),
            np.exp(p[1 + n_extra : 1 + 2 * n_extra]),
            p[1 + 2 * n_extra :],
        )

    def h_of(p):
        a, fm, q, g = unpack_x(p)
        return a * hb + sum(g[i] * bp(f, fm[i], q[i]) for i in range(n_extra))

    def res(p):
        e = 20 * np.log10(np.abs(h_of(p)) + 1e-9) - T
        e -= np.average(e, weights=w + 1e-9)
        return np.concatenate([sww * e, reg * unpack_x(p)[3]])

    p0 = np.concatenate([[1.0], np.log(f0), np.log(np.full(n_extra, 1.0)), np.zeros(n_extra)])
    lb = np.concatenate(
        [[0.1], np.full(n_extra, np.log(10)), np.full(n_extra, np.log(0.5)), np.full(n_extra, -50)]
    )
    ub = np.concatenate(
        [
            [10.0],
            np.full(n_extra, np.log(9000)),
            np.full(n_extra, np.log(MODES_ONLY_MAX_Q)),
            np.full(n_extra, 50),
        ]
    )
    r = least_squares(
        res, np.clip(p0, lb + 1e-9, ub - 1e-9), bounds=(lb, ub), max_nfev=4000, x_scale="jac"
    )
    a, fm, q, g = unpack_x(r.x)
    modes = [(fm_, q_, g_ * a) for fm_, q_, g_ in base.modes] + [
        (float(fm[i]), float(q[i]), float(g[i])) for i in range(n_extra)
    ]
    modes.sort()
    spec = bodyrs.BodySpec(modes=modes)
    e = 20 * np.log10(np.abs(bodyrs.response(spec, FS, f, normalised=False)) + 1e-9) - T
    e -= np.average(e, weights=w + 1e-9)
    return spec, e


def err_db(p, n, f, T, w):
    e = 20 * np.log10(np.abs(resp(p, n, f)) + 1e-9) - T
    m = (f >= F_LO) & (f <= F_HI)
    e -= np.average(e[m], weights=w[m])
    return np.sqrt(np.average(e[m] ** 2, weights=w[m])), np.abs(e[m]).max()


def ir_t40(spec: bodyrs.BodySpec) -> float:
    """Time for the body impulse response's backward-integrated energy to fall 40 dB."""
    x = np.zeros(int(FS))
    x[0] = 1
    y = bodyrs.filter(spec, FS, x)
    edc = np.cumsum((y**2)[::-1])[::-1]
    edc_db = 10 * np.log10(edc / edc[0] + 1e-30)
    return float(np.argmax(edc_db < -40) / FS)


def to_spec(p, n) -> bodyrs.BodySpec:
    fm, q, g, dg, dlp, olp = unpack(p, n)
    order = np.argsort(fm)
    return bodyrs.BodySpec(
        modes=[(float(fm[i]), float(q[i]), float(g[i])) for i in order],
        direct=float(dg),
        direct_lp_hz=float(dlp),
        out_lp_hz=[float(olp)],
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--modes", type=int, default=24)
    ap.add_argument("--sweep", default="8,12,16,24,32")
    ap.add_argument("--hf-db", type=float, default=0.0)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--correct", type=Path, default=None, help="takes-measured correction")
    ap.add_argument("--modes-only", action="store_true", help="no direct path or output LP")
    ap.add_argument(
        "--extend", type=int, default=0, help="keep the --correct base bank's modes, add this many"
    )
    ap.add_argument(
        "--gain-reg",
        type=float,
        default=0.1,
        help="penalty on mode gains; discourages cancelling pairs of modes",
    )
    a = ap.parse_args()
    correct = json.loads(a.correct.read_text()) if a.correct else None
    f, T, w = target_curve(a.hf_db, correct)
    if a.extend:
        return extend_main(a, f, T, w, correct)
    PLOT.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(2, 1, figsize=(13, 9))
    ax[0].plot(f, T, "k", lw=2, label="target (SWAM / bare string)")
    best = None
    for n in sorted({int(x) for x in a.sweep.split(",")} | {a.modes}):
        p = fit_bank(
            f,
            T,
            w,
            n,
            reg=a.gain_reg,
            f_start=25.0 if correct else 45.0,
            modes_only=a.modes_only,
        )
        rms, mx = err_db(p, n, f, T, w)
        if correct:
            e = 20 * np.log10(np.abs(resp(p, n, f)) + 1e-9) - T
            m = (f >= F_LO) & (f <= F_HI)
            e -= np.average(e[m], weights=w[m])
            for lo_, hi_ in ((20, 45), (800, 2500), (2500, 5500)):
                mm = (f >= lo_) & (f < hi_)
                print(
                    f"     {lo_}-{hi_} Hz: rms err {np.sqrt(np.mean(e[mm] ** 2)):.2f} dB, "
                    f"max {np.abs(e[mm]).max():.2f}"
                )
        spec = to_spec(p, n)
        t40 = ir_t40(spec)
        print(
            f"{n:3d} modes: weighted rms err {rms:.2f} dB, max {mx:.2f} dB "
            f"({F_LO:.0f}-{F_HI:.0f} Hz); body IR -40 dB in {t40 * 1000:.0f} ms"
        )
        h = 20 * np.log10(np.abs(resp(p, n, f)))
        m = (f >= F_LO) & (f <= F_HI)
        ax[0].plot(f, h - np.average(h[m] - T[m], weights=w[m]), lw=1, label=f"{n} modes")
        if n == a.modes:
            best = (p, spec, rms, mx, t40)
    p, spec, rms, mx, t40 = best
    ax[0].set_xscale("log")
    ax[0].set_ylim(-45, 30)
    ax[0].grid(True, which="both", alpha=0.3)
    ax[0].legend()
    x = np.zeros(int(0.3 * FS))
    x[0] = 1
    y = bodyrs.filter(spec, FS, x)
    ax[1].plot(np.arange(len(y)) / FS * 1000, y)
    ax[1].set_xlabel("ms")
    ax[1].set_title(f"{a.modes}-mode bank impulse response (normalised)")
    plt.tight_layout()
    plt.savefig(PLOT / "fit.png", dpi=80)
    doc = {
        "about": "Fitted body for crates/dsp/src/body.rs: parallel TPT SVF bandpasses (unity "
        "peak, k = 1/Q) with signed gains, plus direct path through a one-pole low-pass, then "
        "the output one-pole low-pass(es); normalise to unit mean power gain 40 Hz-2 kHz on a "
        "log grid as body.rs does. Replaces MODES, DIRECT, DIRECT_LP_HZ and TILT_HZ.",
        "sample_rate_designed": FS,
        "fit_band_hz": [F_LO, F_HI],
        "hf_db_above_2500": a.hf_db,
        "gain_reg": a.gain_reg,
        "modes_only": a.modes_only,
        "correction": correct,
        "weighted_rms_err_db": round(rms, 2),
        "max_err_db": round(mx, 2),
        "ir_minus40db_ms": round(t40 * 1000, 1),
        "direct_gain": round(spec.direct, 6),
        "direct_lp_hz": round(spec.direct_lp_hz, 2),
        "output_lp_hz": [round(x, 2) for x in spec.out_lp_hz],
        "modes": [
            {"freq_hz": round(fm, 3), "q": round(q, 4), "gain": round(g, 6)}
            for fm, q, g in spec.modes
        ],
    }
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(doc, indent=1) + "\n")
    print("wrote", a.out)
    for fm, q, g in spec.modes:
        print(f"  {fm:8.1f} Hz  Q {q:5.2f}  gain {g:+.4f}")
    print(f"  direct {spec.direct:+.4f} lp {spec.direct_lp_hz:.0f} Hz, out lp {spec.out_lp_hz}")
    return 0


def extend_main(a, f, T, w, correct) -> int:
    base = bodyrs.BodySpec.load(correct["base"])
    spec, e = extend_bank(f, T, w, base, a.extend, reg=a.gain_reg)
    for lo_, hi_ in ((20, 45), (42, 800), (800, 2500), (2500, 5500)):
        mm = (f >= lo_) & (f < hi_)
        print(
            f"  {lo_}-{hi_} Hz: rms err {np.sqrt(np.mean(e[mm] ** 2)):.2f} dB, "
            f"max {np.abs(e[mm]).max():.2f}"
        )
    t40 = ir_t40(spec)
    print(f"  {len(spec.modes)} modes; body IR -40 dB in {t40 * 1000:.0f} ms")
    m = (f >= F_LO) & (f <= F_HI)
    doc = {
        "about": "Fitted body for crates/dsp/src/body.rs: parallel TPT SVF bandpasses (unity "
        "peak, k = 1/Q) with signed gains, no direct path, no output filter; normalise to unit "
        "mean power gain 40 Hz-2 kHz on a log grid as body.rs does. The probe-fitted modes "
        f"({correct['base']}) are kept as they are (one common gain); {a.extend} modes are "
        "added for the correction measured on the takes (`correction`).",
        "sample_rate_designed": FS,
        "fit_band_hz": [F_LO, F_HI],
        "gain_reg": a.gain_reg,
        "extra_modes": a.extend,
        "weighted_rms_err_db": round(float(np.sqrt(np.average(e[m] ** 2, weights=w[m]))), 2),
        "max_err_db": round(float(np.abs(e[m]).max()), 2),
        "ir_minus40db_ms": round(t40 * 1000, 1),
        "direct_gain": 0.0,
        "output_lp_hz": [],
        "correction": correct,
        "modes": [
            {"freq_hz": round(fm, 3), "q": round(q, 4), "gain": round(g, 6)}
            for fm, q, g in spec.modes
        ],
    }
    a.out.write_text(json.dumps(doc, indent=1) + "\n")
    print("wrote", a.out)
    for fm, q, g in spec.modes:
        print(f"  {fm:8.1f} Hz  Q {q:5.2f}  gain {g:+.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
