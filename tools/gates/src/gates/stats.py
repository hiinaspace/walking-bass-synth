"""Per-partial decay statistics, a synth beside the real bass: does each note have its own grain?

    uv run --project tools/gates python -m gates.stats <label> [<label> ...]

Synths are read from cache/r6/gates/<label>-notes{45,80,115}.wav (`render --notes`): four strings,
0 to 12 semitones, the same 52 pitches as the recordings. Per partial: the slope of its track
(dB/s, 40 ms to 1.2 s, down to 10 dB over the recordings' noise), the spread about that line, and
whether it curves upward (fast then slow). The slope is compared with one smooth loss curve per
string (structure A of `gates.shapes`, fitted to the recordings):

- `level`: median of the difference in dB, per string and band. 0 = decays as fast as the bass.
- `grain`: half the 16-84 % range of that difference. Real partials scatter; a string with only
  smooth losses does not.
- `open/stop`: rate of partials 1-3 on the open string over notes 1-3 semitones up (gate 3).
"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import soundfile as sf

from gates.measure import tracks
from gates.run import OUT
from gates.shapes import TT, K, Model

VELS = (45, 80, 115)
SNR = 52.0  # strongest partial over the noise in a middling recording


def one(job):
    path, i, f0 = job
    fs = sf.info(path).samplerate
    x, _ = sf.read(path, start=int((0.27 + 2.0 * i) * fs), frames=int(1.7 * fs))
    tr = tracks(x, fs, f0)
    y = np.full((K, len(TT)), np.nan)
    p = 10 * np.log10(np.maximum(tr["p"][:K], 1e-30))
    j = np.round(TT / 0.005).astype(int)
    floor = p.max() - SNR + 10
    for k in range(len(p)):
        low = np.nonzero(p[k, 8:] < floor)[0]
        end = TT < (low[0] * 0.005 + 0.04 if len(low) else 9)
        end &= j < p.shape[1]
        if end.sum() >= 8:
            y[k, end] = p[k, j[end]]
    return y, tr["f0"], tr["b"]


def synth(lab):
    hz = [41.203, 55.0, 73.416, 97.999]
    pit = [(i, hz[i // 13] * 2 ** ((i % 13) / 12)) for i in range(52)]
    jobs = [(str(OUT / f"{lab}-notes{v}.wav"), i, f) for v in VELS for i, f in pit]
    with ProcessPoolExecutor(2) as ex:
        r = list(ex.map(one, jobs, chunksize=8))
    keys = np.array([(i // 13, i % 13) for i, _ in pit])
    return dict(
        keys=keys,
        idx=np.arange(len(r)) % 52,
        y=np.array([a[0] for a in r]),
        f0=np.array([a[1] for a in r[:52]]),
        b=np.array([a[2] for a in r[:52]]),
        layer=np.repeat(["pp", "mf", "ff"], 52),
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
    return dict(band=out, own=float(np.nanmedian(own)), knee=kn, open=op, n=int(ok.sum()))


def main():
    real = dict(np.load(OUT / "shapes.npz"))
    q = np.array(json.loads((OUT / "shape-A.json").read_text())["q"])
    rows = {"real": stats(real, q)} | {a: stats(synth(a), q) for a in sys.argv[1:]}
    for part, i in (("level", 0), ("grain", 1)):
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
    for a, r in rows.items():
        kn = " ".join(f"{k} {v:.0%}" for k, v in r["knee"].items())
        print(
            f"{a:10s} off own line {r['own']:.2f} dB | knee {kn} | open/stop",
            np.round(r["open"], 2),
            r["n"],
        )


if __name__ == "__main__":
    main()
