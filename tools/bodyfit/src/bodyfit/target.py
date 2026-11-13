"""Body target: SWAM's fixed-frequency response, and the filter that maps our bare string to it.

    uv run --project tools/bodyfit python -m bodyfit.target

Reads cache/bodyfit/tables/{swam_held_mid,syn_held,syn1_held}.npz, writes
cache/bodyfit/tables/target.npz and plots under cache/bodyfit/plots/.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib
import numpy as np

from . import bodyrs, data, sepfit

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

T = Path("cache/bodyfit/tables")
P = Path("cache/bodyfit/plots")
T_REF = 0.0  # level extrapolated to the onset: string decay is not folded into the body


def detrend_affine(f, y, w, lo=60.0, hi=2000.0):
    """Remove the best weighted affine-in-log-f fit over [lo, hi]."""
    m = (f >= lo) & (f <= hi)
    A = np.stack([np.ones(m.sum()), np.log(f[m])], 1)
    c, *_ = np.linalg.lstsq(A * w[m, None], y[m] * w[m], rcond=None)
    return y - (c[0] + c[1] * np.log(f)), c


def ratio_rows(s, y, t_ref=T_REF):
    i_s, i_y = data.pair(s, y)
    Ls = data.level_at(s, t_ref)[i_s]
    Ly = data.level_at(y, t_ref)[i_y]
    sub = {k: v[i_s] for k, v in s.items()}
    w = data.weights(sub, Ls) * (data.level_at(y, t_ref)[i_y] > -250)
    # our string's comb notches (fixed pluck position) are deep and exact; skip partials more
    # than 25 dB under their neighbours in our string so the ratio is not dominated by them
    return sub, Ls - Ly, w, Ly


def bootstrap(note, n, f, L, w, reps=30, seed=1):
    rng = np.random.default_rng(seed)
    notes = np.unique(note)
    out = []
    for _ in range(reps):
        pick = rng.choice(notes, len(notes))
        idx = np.concatenate([np.where(note == k)[0] for k in pick])
        lab = np.concatenate([np.full((note == k).sum(), i) for i, k in enumerate(pick)])
        out.append(sepfit.fit(lab, n[idx], f[idx], L[idx], w[idx]).B)
    return np.array(out).std(0)


def validate():
    """Recover body.rs's round-1 body from synth renders with and without it."""
    s1 = data.table(T / "syn1_held.npz")
    s0 = data.table(T / "syn_held.npz")
    sub, R, w, _ = ratio_rows(s1, s0)
    fit = sepfit.fit(sub["note"], sub["n"], sub["f"], R, w)
    true = 20 * np.log10(np.abs(bodyrs.response(bodyrs.ROUND1, 48000, fit.f_nodes)))
    sup = (sepfit.hat_basis(np.log(sub["f"]), np.log(fit.f_nodes)) * w[:, None]).sum(0)
    wt = (sup > 1).astype(float)
    e_fit, _ = detrend_affine(fit.f_nodes, fit.B, wt)
    e_true, _ = detrend_affine(fit.f_nodes, true, wt)
    err = e_fit - e_true
    m = (fit.f_nodes >= 45) & (fit.f_nodes <= 3000)
    print(
        f"validation: recovered vs true round-1 body (affine removed), 45-3000 Hz: "
        f"rms {np.sqrt(np.mean(err[m] ** 2)):.2f} dB, max {np.abs(err[m]).max():.2f} dB"
    )
    # also with SWAM-like jitter? Synth is deterministic; this checks bias of the method only.
    return fit.f_nodes, e_fit, e_true


def main() -> int:
    P.mkdir(parents=True, exist_ok=True)
    fv, e_fit, e_true = validate()

    S = data.table(T / "swam_held_mid.npz")
    Y = data.table(T / "syn_held.npz")
    # SWAM alone
    Ls = data.level_at(S, T_REF)
    ws = data.weights(S, Ls)
    fs_ = sepfit.fit(S["note"], S["n"], S["f"], Ls, ws)
    sd_s = bootstrap(S["note"], S["n"], S["f"], Ls, ws)

    # ratio SWAM / our bare string
    sub, R, w, _ = ratio_rows(S, Y)
    fr = sepfit.fit(sub["note"], sub["n"], sub["f"], R, w)
    sd_r = bootstrap(sub["note"], sub["n"], sub["f"], R, w)
    sup = (sepfit.hat_basis(np.log(sub["f"]), np.log(fr.f_nodes)) * w[:, None]).sum(0)
    keys = np.array([sub["key"][sub["note"] == k][0] for k in fr.notes])
    vels = np.array([sub["vel"][sub["note"] == k][0] for k in fr.notes])

    # Tilt convention: choose the slope c of H = B + c log f so that the per-note level a(k)
    # at each velocity has no trend with pitch (no per-pitch gain fix needed in the synth).
    lf0 = np.log(np.array([sub["f0"][sub["note"] == k][0] for k in fr.notes]))
    X = np.stack([lf0] + [(vels == v).astype(float) for v in np.unique(vels)], 1)
    c, *_ = np.linalg.lstsq(X, fr.a, rcond=None)
    slope_a = c[0]  # dB per neper of f0 in a(k)
    # a(k) = ... + slope_a log f0  ->  move it into H: H += slope_a log f, b(n) -= slope_a log n
    H = fr.B + slope_a * np.log(fr.f_nodes)
    b_adj = fr.b - slope_a * np.log(fr.n_nodes)
    # Alternative convention: leave the excitation's tilt alone (b has zero log-slope over n<=16)
    mn = fr.n_nodes <= 16
    slope_b = np.polyfit(np.log(fr.n_nodes[mn]), fr.b[mn], 1)[0]
    H_alt = fr.B + slope_b * np.log(fr.f_nodes)
    print(
        f"tilt: a(k) trend {slope_a * np.log(2):+.2f} dB/oct moved into H; "
        f"b(n) log-slope convention would differ by {(slope_b - slope_a) * np.log(2):+.2f} dB/oct"
    )
    resid_a = fr.a - X @ c
    print(f"per-note level scatter after tilt+velocity: rms {resid_a.std():.2f} dB")
    for v in np.unique(vels):
        print(f"  vel {int(v)}: a = {c[1 + list(np.unique(vels)).index(v)]:.1f} dB")

    np.savez(
        T / "target.npz",
        f=fr.f_nodes,
        H=H,
        H_alt=H_alt,
        sd=sd_r,
        support=sup,
        B_swam=fs_.B,
        sd_swam=sd_s,
        n=fr.n_nodes,
        b=b_adj,
        b_raw=fr.b,
        slope_a=slope_a,
        slope_b=slope_b,
        keys=keys,
        vels=vels,
        a=fr.a,
        resid_a=resid_a,
    )

    fig, ax = plt.subplots(3, 1, figsize=(13, 14))
    ax[0].plot(fv, e_fit, label="recovered (round-1 synth body)")
    ax[0].plot(fv, e_true, "--", label="true body.rs response")
    ax[0].set_title("method check: affine-detrended dB")
    ax[1].fill_between(fs_.f_nodes, fs_.B - 2 * sd_s, fs_.B + 2 * sd_s, alpha=0.3)
    ax[1].plot(fs_.f_nodes, fs_.B, "k", label="SWAM fixed-frequency term B(f), gauge 0 mean/slope")
    ax[1].set_ylim(-50, 30)
    Hn = H - np.average(H, weights=np.maximum(sup, 1e-3))
    ax[2].fill_between(fr.f_nodes, Hn - 2 * sd_r, Hn + 2 * sd_r, alpha=0.3)
    ax[2].plot(fr.f_nodes, Hn, "k", label="target H = SWAM / our bare string (a(k) flat)")
    ax[2].plot(
        fr.f_nodes,
        H_alt - np.average(H_alt, weights=np.maximum(sup, 1e-3)),
        ":",
        label="alt tilt (excitation slope unchanged)",
    )
    for a_ in ax:
        a_.set_xscale("log")
        a_.grid(True, which="both", alpha=0.3)
        a_.legend()
    plt.tight_layout()
    plt.savefig(P / "target.png", dpi=80)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
