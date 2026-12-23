"""Which string-and-bridge structure explains how real partials decay, shape and all.

    uv run --project tools/gates python -m gates.shapes data
    uv run --project tools/gates python -m gates.shapes fit <A..G> [holdout]

Linear model in the frequency domain: a lossy stiff string, stopped at one end, plucked, ending
on a bridge of admittance Y (2x2, a sum of body modes). A and C: rigid bridge, one and two
polarisations. B and D: moving bridge, one and two.
E and F: C and D with separate losses for the second polarisation; G: E with those per string.
The whole track of each partial (40-1200 ms)
is compared with the recording after removing one level per partial, so early and late decay,
knees and beats all count and no decay rate has to be assumed. `holdout` fits without every
fourth pitch and scores those.
"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from refgap import gap_real as R
from scipy.optimize import least_squares

from gates.measure import tracks
from gates.run import OUT, room_noise

L0, T, K = 1.06, 290.0, 12
OPEN_HZ = np.array([41.203, 55.0, 73.416, 97.999])
TT = np.arange(0.04, 1.2, 0.025)
START = np.array([50, 62, 101, 125, 165, 205, 245, 330, 480], float)
DF = 0.75
OFF = np.arange(-107, 107) * DF
EPS = 6.0


def partial_tracks(x, fs, f0, noise):
    """(dB tracks at TT down to 10 dB over the noise, start levels at 40-90 ms or the noise if
    that is higher, strongest start level over its noise, f0, B)."""
    tr = tracks(x, fs, f0, noise)
    n = min(K, len(tr["f"]))
    y, st, sn = np.full((K, len(TT)), np.nan), np.full(K, np.nan), np.full(K, np.nan)
    for k in range(n):
        p, nz = tr["p"][k], tr["noise"][k]
        i = np.round(TT / 0.005).astype(int)
        i = i[i < len(p)]
        a = max(p[8:18].mean(), nz)
        st[k], sn[k] = 10 * np.log10(a), 10 * np.log10(a / nz)
        bad = np.nonzero(p[8:] < 10 * nz)[0]
        end = bad[0] * 0.005 + 0.04 if len(bad) else 9.0
        m = TT[: len(i)] < end
        if m.sum() >= 8:
            y[k, : len(i)] = np.where(m, 10 * np.log10(np.maximum(p[i], 1e-30)), np.nan)
    return y, st, float(sn[np.nanargmax(st)]), tr["f0"], tr["b"]


def one(job):
    e, f0, midi = job
    x, fs = R.mono(R.ROOT / e["path"])
    y, st, sn, f, b = partial_tracks(x, fs, f0, room_noise(e))
    s = "EADG".index(e["string"])
    return s, int(midi) - R.OPEN[e["string"]], e["layer"], f, b, y, st, sn


def data():
    jobs = [j for j in R.entries() if j[0]["source"] == "iowa" and j[0].get("string") in R.OPEN]
    jobs = [j for j in jobs if 0 <= int(j[2]) - R.OPEN[j[0]["string"]] <= 12]
    jobs.sort(key=lambda t: t[0]["parent"])
    with ProcessPoolExecutor(2) as ex:
        r = list(ex.map(one, jobs, chunksize=8))
    e = next(j[0] for j in jobs if not R.parent_floor(j[0]["parent"])[1])
    np.savez(OUT / "room.npz", x=room_noise(e), fs=R.mono(R.ROOT / e["parent"])[1])
    keys = sorted({(a[0], a[1]) for a in r})
    idx = [keys.index((a[0], a[1])) for a in r]
    f0 = [np.median([a[3] for a in r if (a[0], a[1]) == k]) for k in keys]
    b = [np.median([a[4] for a in r if (a[0], a[1]) == k]) for k in keys]
    np.savez(
        OUT / "shapes.npz",
        keys=np.array(keys),
        idx=idx,
        f0=f0,
        b=b,
        y=np.array([a[5] for a in r]),
        layer=np.array([a[2] for a in r]),
        start=np.array([a[6] for a in r]),
        snr=np.array([a[7] for a in r]),
    )
    print(len(r), "takes", len(keys), "pitches")


class Model:
    def __init__(self, kind, d):
        self.two, self.moving = kind in "CDEFG", kind in "BDF"
        self.split = kind in "EFG"  # the second polarisation has its own losses
        self.per = kind == "G"  # ... and its own level and loss ratio on each string
        self.nm = len(START) if self.moving else 0
        self.s, self.sem = d["keys"].T
        self.f0, self.b = d["f0"], d["b"]
        k = np.arange(1, K + 1)
        self.fk = self.f0[:, None] * k * np.sqrt(1 + self.b[:, None] * k**2)
        self.w = 2 * np.pi * (self.fk[..., None] + OFF)  # note, partial, offset
        n = (np.maximum(2.5 / self.f0, 0.03))[:, None, None]
        u = OFF * n  # transform of the measurement's Hann window
        self.hann = np.sinc(u) + 0.5 * np.sinc(u - 1) + 0.5 * np.sinc(u + 1)
        tw = np.exp(2j * np.pi * np.outer(OFF, TT)) * np.exp(EPS * TT)
        self.tw = tw
        self.L = L0 * OPEN_HZ[self.s] / self.f0

    def x0(self):
        nm = self.nm
        q = [np.log(np.tile([3.0, 60.0, 5.0], 4)), [np.log(0.12)]]
        lo = [np.log(np.tile([0.3, 1.0, 0.1], 4)), [np.log(0.05)]]
        hi = [np.log(np.tile([40.0, 900.0, 60.0], 4)), [np.log(0.3)]]
        if self.two:
            q += [[np.log(1.003), 0.8]]
            lo += [[-0.02, 0.1]]
            hi += [[0.02, 1.47]]
        if self.split:
            n = 4 if self.per else 1
            q += [np.full(2 * n, -1.2), np.full(n, -1.0)]
            lo += [np.full(2 * n, -4.0), np.full(n, -5.0)]
            hi += [np.full(2 * n, 0.0), np.full(n, 2.0)]
        if self.moving:
            q += [np.log(START), np.full(nm, np.log(20.0)), np.full(nm, np.log(1.0))]
            lo += [np.log(START) - 0.12, np.full(nm, np.log(5.0)), np.full(nm, np.log(0.05))]
            hi += [np.log(START) + 0.12, np.full(nm, np.log(60.0)), np.full(nm, np.log(100.0))]
            if self.two:
                q += [np.tile([0.4, -0.4], nm)[:nm]]
                lo += [np.full(nm, -1.6)]
                hi += [np.full(nm, 1.6)]
        return [np.concatenate(v).astype(float) for v in (q, lo, hi)]

    def __call__(self, q):
        """dB tracks: pitch, partial, time."""
        a, b, c = np.exp(q[:12]).reshape(4, 3)[self.s].T
        xp = np.exp(q[12]) * self.L
        w = self.w - 1j * EPS
        f = self.w / 2 / np.pi
        rate = a[:, None, None] + b[:, None, None] * (f / 1000) ** 2
        rate = rate + ((self.sem > 0) * c)[:, None, None]
        # phase over the length: pi k at partial k, with loss as an imaginary part of w
        bb = np.maximum(self.b[:, None, None], 1e-7)

        def phase(rate):
            x = (w - 1j * rate / 8.686) / (2 * np.pi * self.f0[:, None, None])
            return np.pi * np.sqrt((-1 + np.sqrt(1 + 4 * bb * x**2)) / (2 * bb))

        kl = phase(rate)
        c0 = 2 * L0 * OPEN_HZ[self.s][:, None, None]
        zc = T / c0
        r = (1 - xp / self.L)[:, None, None]
        i = 13
        det, th = 1.0, 0.0
        if self.two:
            det, th = np.exp(q[i]), q[i + 1]
            i += 2
        kl2, lev = kl, 0.5
        if self.split:
            n = 4 if self.per else 1
            o = self.s if self.per else 0 * self.s
            ra, rb = np.exp(q[i : i + n])[o], np.exp(q[i + n : i + 2 * n])[o]
            lev = np.exp(q[i + 2 * n : i + 3 * n])[o][:, None, None]
            i += 3 * n
            rate2 = (a * ra)[:, None, None] + (b * rb)[:, None, None] * (f / 1000) ** 2
            kl2 = phase(rate2 + ((self.sem > 0) * c * ra)[:, None, None])

        def ends(kl):
            sn = np.sin(kl)
            return np.sin(kl * r) / sn, zc * np.cos(kl) / (1j * sn)

        f1, z1 = ends(kl)
        f1 = f1 * np.cos(th)
        if self.two:
            f2, z2 = ends(kl2 / det)
            f2 = f2 * np.sin(th)
        if not self.moving:
            out = f1 + (lev * f2 if self.two else 0)
        else:
            nm = self.nm
            wm = 2 * np.pi * np.exp(q[i : i + nm])
            qm, m = np.exp(q[i + nm : i + 2 * nm]), np.exp(q[i + 2 * nm : i + 3 * nm])
            h = 1j * w[..., None] / (wm**2 - w[..., None] ** 2 + 1j * w[..., None] * wm / qm) / m
            if self.two:
                t = q[i + 3 * nm :]
                cs, sn = np.cos(t), np.sin(t)
                y11, y12, y22 = h @ (cs * cs), h @ (cs * sn), h @ (sn * sn)
                # F = (I + Z Y)^-1 F_blocked
                m11, m12, m21, m22 = 1 + z1 * y11, z1 * y12, z2 * y12, 1 + z2 * y22
                dt = m11 * m22 - m12 * m21
                g1, g2 = (m22 * f1 - m12 * f2) / dt, (m11 * f2 - m21 * f1) / dt
                out = (h @ cs) * g1 + (h @ sn) * g2
            else:
                y = h.sum(-1)
                out = y * f1 / (1 + z1 * y)
        return 20 * np.log10(np.abs((out * self.hann) @ self.tw) + 1e-30)


def resid(model, q, d, sel):
    e = d["y"][sel] - model(q)[d["idx"][sel]]
    return e - np.nanmean(e, -1, keepdims=True)


def fit(kind, hold):
    d = dict(np.load(OUT / "shapes.npz"))
    m = Model(kind, d)
    pit = d["keys"][:, 1] + d["keys"][:, 0]
    te = (pit % 4 == 2)[d["idx"]]
    tr = ~te if hold else np.ones(len(te), bool)
    q, lo, hi = m.x0()

    def fun(q):
        e = resid(m, q, d, tr)
        return np.concatenate([np.nan_to_num(e).ravel() / 3, 0.02 * (q - m.x0()[0]) * 10])

    s = least_squares(
        fun, q, bounds=(lo, hi), loss="soft_l1", x_scale=np.maximum(hi - lo, 0.02) / 4,
        max_nfev=25, diff_step=1e-4,
    )  # fmt: skip
    q = s.x

    def score(sel):
        e = resid(m, q, d, sel)
        r = np.sqrt(np.nanmean(e**2, -1))
        lowf = m.fk[d["idx"][sel]] < 350
        return [round(float(np.nanmedian(x)), 2) for x in (r, r[lowf], r[~lowf])]

    out = dict(kind=kind, hold=hold, q=q.tolist(), nfev=s.nfev, train=score(tr))
    if hold:
        out["test"] = score(te)
    (OUT / f"shape-{kind}{'-hold' if hold else ''}.json").write_text(json.dumps(out))
    print(kind, "rms dB (all, <350 Hz, >350 Hz): train", out["train"], "test", out.get("test"))
    print("  loss a,b,c:", np.exp(q[:12]).reshape(4, 3).round(1).tolist())
    print("  pluck", np.exp(q[12]).round(3), "two:", q[13:15].round(4) if m.two else "-")
    if m.split:
        n = 4 if m.per else 1
        v = np.exp(q[15 : 15 + 3 * n]).reshape(3, n).round(3)
        print("  slow polarisation: loss ratio a, b", v[:2].tolist(), "level", v[2].tolist())
    if m.moving:
        i, n = 13 + 2 * m.two + 3 * m.split, m.nm
        for j in range(n):
            th = q[i + 3 * n + j] if m.two else 0
            v = np.exp(q[[i + j, i + n + j, i + 2 * n + j]])
            print(f"  mode {v[0]:6.1f} Hz Q {v[1]:5.1f} mass {v[2]:6.2f} kg angle {th:5.2f}")


if __name__ == "__main__":
    data() if sys.argv[1] == "data" else fit(sys.argv[2], "holdout" in sys.argv[3:])
