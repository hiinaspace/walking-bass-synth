"""What linear structure the real notes have: each partial as one or two damped sinusoids.

    uv run --project tools/gates python -m gates.identify [real | <label> ...]

Per partial: heterodyne to DC, decimate to about 80 Hz, matrix pencil on the complex envelope
(60 ms to 1.6 s, cut 10 dB over the noise) with 1 and 2 poles, least-squares amplitudes. A second
pole counts when it lowers the residual by 6 dB and is within 26 dB of the first.
Writes cache/r6/gates/ident-<label>.json: one row per partial.
"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from refgap import gap_real as R
from scipy.signal import firwin

from gates.measure import db, decimate, tracks
from gates.run import OUT, room_noise, synth_jobs

FE = 80.0


def poles(z, m):
    n = len(z)
    ell = n // 3
    h = np.lib.stride_tricks.sliding_window_view(z, ell + 1)
    _, _, vh = np.linalg.svd(h, full_matrices=False)
    v = vh[:m].conj().T
    w = np.linalg.eigvals(np.linalg.pinv(v[:-1]) @ v[1:])
    w = w.conj()
    w = np.where(np.abs(w) >= 1, w / np.abs(w) * 0.99995, w)
    e = w[None, :] ** np.arange(n)[:, None]
    a, *_ = np.linalg.lstsq(e, z, rcond=None)
    r = z - e @ a
    return w, a, float(db(np.sum(np.abs(r) ** 2)) - db(np.sum(np.abs(z) ** 2)))


def ident(x, fs, f0, noise=None, kmax=12):
    tr = tracks(x, fs, f0, noise)
    on = int(tr["onset"] * fs)
    y, fd = decimate(x[on:], fs)
    q = int(fd // FE)
    fe = fd / q
    lp = firwin(6 * q + 1, min(12.0, tr["f0"] * 0.4), fs=fd)
    rows = []
    for k in range(min(kmax, len(tr["f"]))):
        p, nz = tr["p"][k], tr["noise"][k]
        i0 = int(0.06 / 0.005)
        seg = p[i0 : int(1.6 / 0.005)]
        bad = np.nonzero(seg < 10 * nz)[0]
        n = bad[0] if len(bad) else len(seg)
        if n * 0.005 < 0.6:
            continue
        z = y * np.exp(-2j * np.pi * tr["f"][k] * np.arange(len(y)) / fd)
        z = np.convolve(z, lp, mode="same")[::q]
        z = z[int(0.06 * fe) : int((0.06 + n * 0.005) * fe)]
        if len(z) < 40:
            continue
        w1, _, r1 = poles(z, 1)
        w2, a2, r2 = poles(z, 2)
        o = np.argsort(-np.abs(a2))
        w2, a2 = w2[o], a2[o]
        rel = float(20 * np.log10(np.abs(a2[1]) / np.abs(a2[0]) + 1e-12))
        rate = -20 * np.log10(np.abs(w2)) * fe
        df = float(np.angle(w2[1] / w2[0]) * fe / 2 / np.pi)
        rows.append(
            dict(
                k=k + 1,
                f=float(tr["f"][k]),
                one=float(-20 * np.log10(np.abs(w1[0])) * fe),
                r1=r1,
                r2=r2,
                two=bool(r1 - r2 > 6 and rel > -26),
                rel=rel,
                rate_a=float(rate[0]),
                rate_b=float(rate[1]),
                df=df,
            )
        )
    return rows


def real(job):
    e, f0, midi = job
    x, fs = R.mono(R.ROOT / e["path"])
    noise = room_noise(e) if e["source"] == "iowa" else x[-int(0.3 * fs) :]
    s = e.get("string")
    meta = dict(src=e["source"], string=s, layer=e.get("layer"), midi=int(midi), path=e["path"])
    if s in R.OPEN:
        meta["semis"] = int(midi) - R.OPEN[s]
    return [meta | r for r in ident(x, fs, f0, noise)]


def synth(job):
    lab, sched, k, v, seg, fs = job
    f0 = 440 * 2 ** ((k - 81) / 12)
    return [dict(src=lab, sched=sched, key=k, vel=v, midi=k - 12) | r for r in ident(seg, fs, f0)]


def main():
    with ProcessPoolExecutor(2) as ex:
        for lab in sys.argv[1:]:
            if lab == "real":
                jobs = [j for j in R.entries() if j[0]["source"] == "iowa"]
                jobs.sort(key=lambda t: t[0]["parent"])
                rows = [r for g in ex.map(real, jobs, chunksize=8) for r in g]
            else:
                rows = [r for g in ex.map(synth, synth_jobs(lab)) for r in g]
            (OUT / f"ident-{lab}.json").write_text(json.dumps(rows))
            t = [r for r in rows if r["two"]]
            print(lab, "partials", len(rows), "two-component", f"{len(t) / max(len(rows), 1):.0%}")
            for la in ("pp", "mf", "ff") if lab == "real" else ():
                q = [r for r in rows if r["layer"] == la]
                print("  ", la, len(q), f"{np.mean([r['two'] for r in q]):.0%}")
            if t:
                adf = np.abs([r["df"] for r in t])
                lo = np.array([min(r["rate_a"], r["rate_b"]) for r in t])
                hi = np.array([max(r["rate_a"], r["rate_b"]) for r in t])
                P = (10, 25, 50, 75, 90)
                print("   split Hz  ", np.percentile(adf, P).round(2))
                print("   slow dB/s ", np.percentile(lo, P).round(1))
                print("   fast dB/s ", np.percentile(hi, P).round(1))
                print("   2nd level ", np.percentile([r["rel"] for r in t], P).round(1))


if __name__ == "__main__":
    main()
