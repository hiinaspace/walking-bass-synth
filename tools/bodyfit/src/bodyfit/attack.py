"""Attack transient of the reference vs our string through a fitted body.

    uv run --project tools/bodyfit python -m bodyfit.attack --body tools/bodyfit/out/body_modes.json

Two measures, both reading only one note's audio at a time:

1. Band envelopes (held probe, written 40..72 at velocities 40/80/120): octave bands 63 Hz-8 kHz
   (causal 4th-order Butterworth, same filter for both sources), RMS in windows 0-5, 5-15,
   15-40, 40-80 ms after the onset, in dB relative to the same band over 100-150 ms. This shows
   rise time and how fast the attack darkens without separating harmonic from noise, which is
   not possible for low notes within one period (24 ms at E1).
2. Stochastic part (repeat probe: written 45, 52, 57, six identical plucks each): each repeat is
   aligned to the first to a fraction of a sample and the across-repeat deviation from the mean
   is measured by window and band. What changes from pluck to pluck is noise-like (a finger
   noise or random excitation), what is identical every time is deterministic.

A harmonic-model subtraction (fit decaying partials on 80-350 ms, extrapolate back) was tried
first and rejected: the reference's partials are not exponentially decaying from t = 0 (they
build up over 20-40 ms), so the residual is the extrapolation error, not a transient.

Writes cache/bodyfit/tables/attack_bands.npz and cache/bodyfit/plots/attack_bands.png.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib
import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfilt

from . import attackmodel, bodyrs, harm

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

MIDI = Path("cache/bodyfit/midi")
T = Path("cache/bodyfit/tables")
P = Path("cache/bodyfit/plots")
BANDS = 62.5 * 2 ** np.arange(8)  # 63 Hz .. 8 kHz
WIN = [(0.0, 0.005), (0.005, 0.015), (0.015, 0.040), (0.040, 0.080)]
REF = (0.100, 0.150)
REGS = [("E1-D#2", 40, 51), ("E2-D#3", 52, 63), ("E3-C4", 64, 72)]


def read(path: Path, t0: float, dur: float) -> tuple[np.ndarray, int]:
    sr = sf.info(str(path)).samplerate
    x, _ = sf.read(str(path), start=int(t0 * sr), stop=int((t0 + dur) * sr), always_2d=True)
    return x.mean(1), sr  # mono, rate


def band_sos(sr):
    out = []
    for fc in BANDS:
        hi = min(fc * np.sqrt(2), 0.45 * sr)
        out.append(butter(2, [fc / np.sqrt(2), hi], btype="band", fs=sr, output="sos"))
    return out


def ms_db(y, sr, t_on, a, b):
    s, e = int((t_on + a) * sr), int((t_on + b) * sr)
    return 10 * np.log10(np.mean(y[s:e] ** 2) + 1e-30)


def band_env(x, sr, t_on, sos):
    """(bands, windows) dB re the band's 100-150 ms level; plus broadband row first."""
    rows = []
    for s in [None, *sos]:
        y = x if s is None else sosfilt(s, x)
        ref = ms_db(y, sr, t_on, *REF)
        rows.append([ms_db(y, sr, t_on, a, b) - ref for a, b in WIN] + [ref])
    return np.array(rows)


def held(wav: Path, body, attack, onset_from=None):
    notes = harm.probes(MIDI)["held"]
    out = []
    onsets = []
    for i, (start, _len, key, vel) in enumerate(notes):
        t0 = start / 1000 - 0.05
        x, sr = read(wav, t0, 0.45)
        x = attackmodel.apply(attack, body, sr, x, [(0.05, vel, key)])
        t_on = harm.find_onset(x, sr, 0.05) if onset_from is None else onset_from[i]
        onsets.append(t_on)
        out.append(band_env(x, sr, t_on, band_sos(sr)))
    keys = np.array([n[2] for n in notes])
    vels = np.array([n[3] for n in notes])
    return np.array(out), keys, vels, onsets


def stochastic(wav: Path):
    """Across-repeat deviation, dB re the repeats' mean signal, per window and band."""
    notes = harm.probes(MIDI)["repeat"]
    res = {}
    for key in sorted({n[2] for n in notes}):
        segs = []
        for start, _len, k, _v in notes:
            if k != key:
                continue
            x, sr = read(wav, start / 1000 - 0.05, 0.4)
            segs.append(x)
        n_min = min(len(x) for x in segs)
        segs = [x[:n_min] for x in segs]
        ref = segs[0]
        # align each to the first (integer lag by xcorr on 0-100 ms, then fractional by phase)
        al = [ref]
        n0 = int(0.15 * sr)
        for x in segs[1:]:
            c = np.correlate(x[:n0], ref[:n0], "full")
            lag = int(np.argmax(c)) - (n0 - 1)
            X = np.fft.rfft(x)
            fr = np.fft.rfftfreq(len(x), 1 / sr)
            best, bd = None, 1e99
            for d in np.linspace(-1, 1, 41) + lag:
                y = np.fft.irfft(X * np.exp(2j * np.pi * fr * d / sr), len(x))
                e = np.sum((y[:n0] - ref[:n0]) ** 2)
                if e < bd:
                    best, bd = y, e
            al.append(best)
        A = np.array(al)
        t_on = harm.find_onset(A.mean(0), sr, 0.05)
        dev = A - A.mean(0)
        sos = band_sos(sr)
        rows = []
        for s in [None, *sos]:
            m = A.mean(0) if s is None else sosfilt(s, A.mean(0))
            d = dev if s is None else sosfilt(s, dev, axis=1)
            r = []
            for a, b in [*WIN, REF]:
                i0, i1 = int((t_on + a) * sr), int((t_on + b) * sr)
                # unbiased: deviation from a 6-sample mean has (5/6) of the variance
                dv = np.mean(d[:, i0:i1] ** 2) * 6 / 5
                r.append(10 * np.log10(dv / (np.mean(m[i0:i1] ** 2) + 1e-30) + 1e-30))
            rows.append(r)
        res[key] = np.array(rows)
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--body", type=Path, required=True)
    ap.add_argument("--attack", type=Path, default=None, help="attack model JSON to test")
    a = ap.parse_args()
    body = bodyrs.BodySpec.load(a.body)
    attack = attackmodel.AttackSpec.load(a.attack) if a.attack else None
    names = ["all", *[f"{int(b)}" for b in BANDS]]
    runs = {
        "swam": (Path("cache/bodyfit/swam/held.wav"), None, None),
        "synth_body": (Path("cache/bodyfit/synth0/held.wav"), body, None),
    }
    if attack:
        runs["synth_body_attack"] = (Path("cache/bodyfit/synth0/held.wav"), body, attack)
    res = {}
    for name, (wav, b, att) in runs.items():
        res[name] = held(wav, b, att)
    _, keys, vels, _ = res["swam"]
    hdr = "win(ms)  " + " ".join(f"{n:>6s}" for n in names)
    for name in runs:
        E = res[name][0]
        print(f"== {name}: band level in window re 100-150 ms, dB (median over notes)")
        for reg, lo, hi in REGS:
            for v in (40, 120):
                m = (keys >= lo) & (keys <= hi) & (vels == v)
                med = np.median(E[m], 0)
                print(f" {reg} v{v}  {hdr}")
                for j, (w0, w1) in enumerate(WIN):
                    print(
                        f"   {w0 * 1000:3.0f}-{w1 * 1000:<3.0f}     "
                        + " ".join(f"{med[i, j]:+6.1f}" for i in range(len(names)))
                    )
        # level-vs-velocity of the 0-5 ms burst relative to the steady part
        m0 = E[:, 0, 0]
        print(
            "  0-5 ms broadband re 100-150 ms by velocity: "
            + " ".join(f"v{v} {np.median(m0[vels == v]):+.1f}" for v in (40, 80, 120))
        )
    np.savez(
        T / "attack_bands.npz",
        keys=keys,
        vels=vels,
        bands=BANDS,
        **{k: v[0] for k, v in res.items()},
    )
    print("== stochastic part (SWAM repeat probe): across-repeat deviation re mean, dB")
    st = stochastic(Path("cache/bodyfit/swam/repeat.wav"))
    for key, r in st.items():
        print(f" key {key}  win " + " ".join(f"{n:>6s}" for n in names))
        for j, (w0, w1) in enumerate([*WIN, REF]):
            print(
                f"   {w0 * 1000:3.0f}-{w1 * 1000:<3.0f} "
                + " ".join(f"{r[i, j]:+6.1f}" for i in range(len(names)))
            )
    stc = stochastic(Path("cache/bodyfit/synth0/repeat.wav"))
    print(
        " synth control (deterministic): broadband 0-5 ms "
        + " ".join(f"key {k} {r[0, 0]:+.1f}" for k, r in stc.items())
    )

    P.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(len(REGS), 2, figsize=(14, 4 * len(REGS)))
    tw = [np.mean(w) * 1000 for w in WIN]
    for r, (reg, lo, hi) in enumerate(REGS):
        for c, v in enumerate((40, 120)):
            m = (keys >= lo) & (keys <= hi) & (vels == v)
            for name, ls in zip(runs, ["-", "--", ":"], strict=False):
                med = np.median(res[name][0][m], 0)
                for i, bn in enumerate(names):
                    if bn in ("all", "125", "500", "2000", "8000"):
                        ax[r, c].plot(
                            tw,
                            med[i, :4],
                            ls,
                            marker="o",
                            color=f"C{names.index(bn)}",
                            label=f"{name} {bn}",
                        )
            ax[r, c].set_title(f"{reg} v{v}: band level re 100-150 ms")
            ax[r, c].set_xscale("log")
            ax[r, c].grid(alpha=0.3)
    ax[0, 0].legend(fontsize=6, ncol=2)
    plt.tight_layout()
    plt.savefig(P / "attack_bands.png", dpi=70)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
