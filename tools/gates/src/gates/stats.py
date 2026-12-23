"""Per-partial decay statistics, a synth beside the real bass: does each note have its own grain?

    uv run --project tools/gates python -m gates.stats <label> [<label> ...]

Synths are read from cache/r6/gates/<label>-notes{45,80,115}.wav (`render --notes`): four strings,
0 to 12 semitones, the same 52 pitches as the recordings. Per partial: the slope of its track
(dB/s, 40 ms to 1.2 s, down to 10 dB over the noise; the recordings' room noise is
mixed into the synth at the recordings' level), the spread about that line, and
whether it curves upward (fast then slow). The slope is compared with one smooth loss curve per
string (structure A of `gates.shapes`, fitted to the recordings):

- `level`: median of the difference in dB, per string and band. 0 = decays as fast as the bass.
  (Its spread does not tell real from synthetic: a plain waveguide scatters as much.)
- `open/stop`: rate of partials 1-3 on the open string over notes 1-3 semitones up (gate 3).
"""

from __future__ import annotations

import itertools
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from gates.measure import measure
from gates.run import OUT
from gates.shapes import OPEN_HZ, TT, Model, partial_tracks

TILT = (38, 60, 90, 130, 200, 300, 450, 650, 900, 1300)
VELS = (45, 80, 115)


def one(job):
    path, i, f0, snr, full = job
    fs = sf.info(path).samplerate
    x, _ = sf.read(path, start=int((0.27 + 2.0 * i) * fs), frames=int(1.7 * fs))
    # The recordings' own room noise, as far under the strongest partial as in the recordings.
    z = np.load(OUT / "room.npz")
    nz = resample_poly(z["x"], *Fraction(fs, int(z["fs"])).as_integer_ratio())
    _, st, sn, _, _ = partial_tracks(x, fs, f0, nz)
    g = 10 ** ((sn - snr) / 20)
    nz = nz * g
    long = np.concatenate([nz, nz[::-1]] * (len(x) // len(nz) + 1))
    long = np.roll(long, 997 * i)[: len(x)]
    y, _, _, f, b = partial_tracks(x + long, fs, f0, nz)
    g = measure(x + long, fs, f0, nz) if full else {}
    return y, f, b, st, g


def synth(lab, full=False):
    hz = [41.203, 55.0, 73.416, 97.999]
    pit = [(i, hz[i // 13] * 2 ** ((i % 13) / 12)) for i in range(52)]
    vels = [v for v in VELS if (OUT / f"{lab}-notes{v}.wav").exists()]
    real = np.load(OUT / "shapes.npz")
    lay = {45: "pp", 80: "mf", 115: "ff"}
    snr = {v: float(np.median(real["snr"][real["layer"] == lay[v]])) for v in vels}
    jobs = [(str(OUT / f"{lab}-notes{v}.wav"), i, f, snr[v], full) for v in vels for i, f in pit]
    with ProcessPoolExecutor(2) as ex:
        r = list(ex.map(one, jobs, chunksize=8))
    keys = np.array([(i // 13, i % 13) for i, _ in pit])
    return dict(
        keys=keys,
        idx=np.arange(len(r)) % 52,
        y=np.array([a[0] for a in r]),
        f0=np.array([a[1] for a in r[:52]]),
        b=np.array([a[2] for a in r[:52]]),
        layer=np.repeat([lay[v] for v in vels], 52),
        start=np.array([a[3] for a in r]),
        gates=[a[4] | dict(layer=lay[v]) for a, v in zip(r, np.repeat(vels, 52), strict=True)],
    )


def stats(d, q):
    m = Model("A", d)
    fk, st = m.fk[d["idx"]], d["keys"][d["idx"]][:, 0]
    ref = m(q)[d["idx"]]
    y = d["y"]
    n = y.shape[:2]
    rate, own, curv, want = (np.full(n, np.nan) for _ in range(4))
    for i, k in np.ndindex(n):
        g = np.isfinite(y[i, k])
        if g.sum() < 12:
            continue
        a = np.polyfit(TT[g], y[i, k, g], 1)
        rate[i, k], own[i, k] = -a[0], np.std(y[i, k, g] - np.polyval(a, TT[g]))
        curv[i, k] = np.polyfit(TT[g], y[i, k, g], 2)[0]
        want[i, k] = -np.polyfit(TT[g], ref[i, k, g], 1)[0]
    e = 20 * np.log10(np.maximum(rate, 1) / np.maximum(want, 1))
    out = {}
    for name, a, b in (("<130", 0, 130), ("130-350", 130, 350), ("350+", 350, 1300)):
        for s in range(4):
            v = e[(fk >= a) & (fk < b) & (st == s)[:, None]]
            v = v[np.isfinite(v)]
            if len(v) > 8:
                lo, md, hi = np.percentile(v, (16, 50, 84))
                out[name, "EADG"[s]] = (md, (hi - lo) / 2)
    ok = np.isfinite(own)
    kn = {
        la: float(np.mean(curv[(d["layer"] == la)[:, None] & ok] > 0)) for la in ("pp", "mf", "ff")
    }
    sem = d["keys"][d["idx"]][:, 1]
    r3 = np.nanmedian(rate[:, :3], 1)
    op = []
    for s in range(4):
        a, b = r3[(st == s) & (sem == 0)], r3[(st == s) & (sem > 0) & (sem < 4)]
        op.append(np.nanmedian(a) / np.nanmedian(b))
    # level of each partial at 40-90 ms under the note's strongest, by frequency
    cents = 1200 * np.log2(d["f0"] / (OPEN_HZ[d["keys"][:, 0]] * 2 ** (d["keys"][:, 1] / 12)))
    lv = d["start"]
    lv = lv - np.nanmax(lv, 1, keepdims=True)
    tilt = [float(np.nanmedian(lv[(fk >= a) & (fk < b)])) for a, b in itertools.pairwise(TILT)]
    return dict(
        cents=[float(np.median(cents)), float(np.abs(cents - np.median(cents)).max())],
        tilt=tilt,
        band=out,
        own=float(np.nanmedian(own)),
        knee=kn,
        open=op,
        n=int(ok.sum()),
    )


def gates(rows):
    """Gates 1 and 2 by dynamic: (10th, 50th, 90th percentile)."""
    out = {}
    for la in ("pp", "mf", "ff"):
        for k in ("late_bright_db", "late_hi_db", "late_lo_db", "ripple_db"):
            v = np.array([r[k] for r in rows if r.get("layer") == la], float)
            if np.isfinite(v).any():
                out[la, k] = np.nanpercentile(v, (10, 50, 90)).round(1).tolist()
    return out


def main():
    real = dict(np.load(OUT / "shapes.npz"))
    q = np.array(json.loads((OUT / "shape-A.json").read_text())["q"])
    ds = {a: synth(a, True) for a in sys.argv[1:]}
    rows = {"real": stats(real, q)} | {a: stats(d, q) for a, d in ds.items()}
    g = json.loads((OUT / "real.json").read_text())
    g = {"real": gates([r for r in g if r["src"] == "iowa" and 0 <= r.get("semis", -1) <= 12])}
    g |= {a: gates(d["gates"]) for a, d in ds.items()}
    print(
        "percentiles 10 50 90     late brightening    treble              bass               ripple"
    )
    for a, r in g.items():
        for la in ("pp", "mf", "ff"):
            if (la, "ripple_db") in r:
                ks = ("late_bright_db", "late_hi_db", "late_lo_db", "ripple_db")
                print(f"{a:10s}{la}   " + "   ".join(("%6.1f" * 3) % tuple(r[la, k]) for k in ks))
    for part, i in (("level", 0),):
        print(
            f"{part:6s}"
            + "".join(f"{b:>9s}:   E    A    D    G" for b in ("<130", "130-350", "350+"))
        )
        for a, r in rows.items():
            v = [
                r["band"].get((b, s), (np.nan, np.nan))[i]
                for b in ("<130", "130-350", "350+")
                for s in "EADG"
            ]
            print(
                f"{a:10s}",
                " ".join(("%5.1f" * 4) % tuple(v[j : j + 4]) + "    " for j in (0, 4, 8)),
            )
    print("start level under the strongest partial, dB, by band edge", TILT)
    for a, r in rows.items():
        print(f"{a:10s}", " ".join(f"{v:6.1f}" for v in r["tilt"]))
    for a, r in rows.items():
        kn = " ".join(f"{k} {v:.0%}" for k, v in r["knee"].items() if np.isfinite(v))
        print(
            f"{a:10s} off own line {r['own']:.2f} dB | knee {kn} | open/stop",
            np.round(r["open"], 2),
            r["n"],
            f"| cents {r['cents'][0]:.0f}, worst {r['cents'][1]:.0f}",
        )


if __name__ == "__main__":
    main()
