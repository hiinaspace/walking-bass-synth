"""How strongly the bass radiates each frequency, separated from where each note was plucked.

    uv run --project tools/gates python -m gates.radiation

Early level (40-90 ms) of partial k of note i, in dB, is modelled as
    gain_i + 20 log10(|sin(pi k p_i)| / k + floor) + h(f)
(the bridge force of a string let go at fraction p_i, through one smooth response h). Alternating
fit: p_i on a grid, gain_i a median, h a smoothed median on a log-frequency grid.
Also: how fast the sound between the partials dies in the first 150 ms, per band (the body's
own ring, which has no string partial to hide under). Writes cache/r6/gates/radiation.json.
"""

from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from refgap import gap_real as R

from gates.measure import db, tracks
from gates.run import OUT, room_noise

GRID = np.geomspace(38, 2600, 100)
BANDS = [(150, 300), (300, 600), (600, 1000), (1000, 1600), (1600, 2500), (2500, 4500)]


def one(job):
    e, f0, midi = job
    x, fs = R.mono(R.ROOT / e["path"])
    tr = tracks(x, fs, f0, room_noise(e))
    m = (tr["t"] >= 0.04) & (tr["t"] <= 0.09)
    lv = db(np.maximum(tr["p"][:, m].mean(1), tr["noise"]))
    ok = tr["p"][:, m].mean(1) > 10 * tr["noise"]
    # Between-partial ring: 46 ms Hann frames, bins farther than 0.3 f0 from every partial.
    on = int(tr["onset"] * fs)
    n = int(0.046 * fs)
    ring = []
    if tr["f0"] > 80 and len(x) > on + int(0.25 * fs) + n:
        fq = np.fft.rfftfreq(n * 4, 1 / fs)
        k = fq / tr["f0"]
        away = np.abs(k - np.round(k)) > 0.38
        fr = [
            np.abs(np.fft.rfft(np.hanning(n) * x[on + a : on + a + n], n * 4)) ** 2
            for a in range(0, int(0.2 * fs), int(0.01 * fs))
        ]
        s = np.array(fr)
        ring = [db(s[:, away & (fq > a) & (fq < b)].mean(1)).tolist() for a, b in BANDS]
        tot = db(s[0][(fq > 60) & (fq < 4500)].sum())
        ring = [[v - float(tot) for v in r] for r in ring]
    return dict(
        f=tr["f"].tolist(),
        lv=lv.tolist(),
        ok=ok.tolist(),
        string=e["string"],
        layer=e["layer"],
        midi=int(midi),
        ring=ring,
    )


def main():
    jobs = [j for j in R.entries() if j[0]["source"] == "iowa" and j[0]["layer"] != "pp"]
    jobs.sort(key=lambda t: t[0]["parent"])
    with ProcessPoolExecutor(2) as ex:
        notes = list(ex.map(one, jobs, chunksize=8))
    ps = np.linspace(0.04, 0.40, 73)
    h = np.zeros(len(GRID))
    prs = np.zeros(len(notes))
    for _ in range(25):
        ff, rr = [], []
        for i, n in enumerate(notes):
            f, lv, ok = (np.array(n[a]) for a in ("f", "lv", "ok"))
            k = np.arange(1, len(f) + 1)
            f, lv, k = f[ok], lv[ok], k[ok]
            c = 20 * np.log10(np.abs(np.sin(np.pi * k * ps[:, None])) / k + 0.05 / k)
            r = lv - c - np.interp(np.log(f), np.log(GRID), h)
            g = np.median(r, 1)
            j = int(np.argmin(np.abs(r - g[:, None]).mean(1)))
            prs[i] = ps[j]
            ff.append(f)
            rr.append(lv - c[j] - g[j])
        f, r = np.concatenate(ff), np.concatenate(rr)
        new = np.array([np.median(r[np.argsort(np.abs(np.log(f / g)))[:25]]) for g in GRID])
        h = 0.5 * h + 0.5 * (new - np.median(new))
    res = np.median(np.abs(r - np.interp(np.log(f), np.log(GRID), h)))
    print(
        f"{len(notes)} notes, median residual {res:.1f} dB; pluck position",
        np.percentile(prs, [10, 50, 90]).round(3),
    )
    print("h(f):", " ".join(f"{a:.0f}:{b:.0f}" for a, b in list(zip(GRID, h, strict=True))[::4]))
    rg = [n["ring"] for n in notes if n["ring"]]
    print(f"between-partial level re total, dB, {len(rg)} notes, 0 to 190 ms in 10 ms steps")
    ring = np.median(np.array(rg), 0)
    for b, v in zip(BANDS, ring, strict=True):
        print("  ", b, v.round(0).astype(int).tolist())
    (OUT / "radiation.json").write_text(
        json.dumps(dict(f=GRID.tolist(), h=h.tolist(), bands=BANDS, ring=ring.tolist()))
    )


if __name__ == "__main__":
    main()
