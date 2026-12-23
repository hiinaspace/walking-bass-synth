"""One bridge admittance for the whole instrument, from how fast real partials decay.

    uv run --project tools/gates python -m gates.admittance

A string ending on a bridge of admittance Y loses (T / L) Re Y(f) nepers per second at a partial
of frequency f (L = sounding length), on top of its own losses. Model of a partial's decay:

    rate = a_s + b_s (f / 1000)^2 + g_s (L0 / L) sum_m r_m / (1 + (Q_m (f/f_m - f_m/f))^2)

with string s's own losses a_s, b_s (stopped notes add c_s), its strength g_s, and modes m
shared by all strings. Robust fit in log rate. Tested by leaving out one string at a time: the
modes fitted on three strings must predict the fourth better than smooth losses alone.
"""

from __future__ import annotations

import json

import numpy as np
from scipy.optimize import least_squares

from gates.run import OUT

START = [50, 62, 101, 125, 165, 205, 245, 330, 400, 480, 600, 760]


def load():
    rows = json.loads((OUT / "ident-real.json").read_text())
    return [r for r in rows if 1.5 < r["one"] < 500 and r["semis"] >= 0 and r["f"] < 1000]


def unpack(q, nm):
    base = np.exp(q[:12]).reshape(4, 3)
    g = np.exp(np.concatenate([[0.0], q[12:15]]))
    f = np.exp(q[15 : 15 + nm])
    qq = np.exp(q[15 + nm : 15 + 2 * nm])
    r = np.exp(q[15 + 2 * nm :])
    return base, g, f, qq, r


def rate(q, nm, f, s, stopped, il):
    base, g, fm, qm, rm = unpack(q, nm)
    y = base[s, 0] + base[s, 1] * (f / 1000) ** 2 + stopped * base[s, 2]
    if nm:
        x = f[:, None] / fm - fm / f[:, None]
        y = y + g[s] * il * (rm / (1 + (qm * x) ** 2)).sum(1)
    return y


def fit(d, modes):
    f, s, st, il, y = d
    nm = len(modes)
    q0 = np.concatenate(
        [
            np.log(np.tile([4.0, 60.0, 10.0], 4)),
            np.zeros(3),
            np.log(modes),
            np.full(nm, np.log(12.0)),
            np.full(nm, np.log(15.0)),
        ]
    )
    lo = np.concatenate(
        [
            np.tile([0.7, 1.5, 0.0], 4),
            np.full(3, -2.5),
            np.log(modes) - 0.12,
            np.full(nm, np.log(3.0)),
            np.full(nm, -6.0),
        ]
    )
    hi = np.concatenate(
        [
            np.full(12, 7.0),
            np.full(3, 2.5),
            np.log(modes) + 0.12,
            np.full(nm, np.log(30.0)),
            np.full(nm, 6.5),
        ]
    )
    return least_squares(
        lambda q: np.log(rate(q, nm, f, s, st, il)) - np.log(y),
        q0,
        bounds=(lo, hi),
        loss="soft_l1",
        f_scale=0.4,
        max_nfev=200,
    ).x


def main():
    rows = load()
    f = np.array([r["f"] for r in rows])
    s = np.array(["EADG".index(r["string"]) for r in rows])
    sem = np.array([r["semis"] for r in rows])
    y = np.array([r["one"] for r in rows])
    d = (f, s, (sem > 0) * 1.0, 2.0 ** (sem / 12), y)
    m = np.array(START, float)

    def err(q, nm, sel):
        e = np.log(rate(q, nm, *(a[sel] for a in d[:4]))) - np.log(y[sel])
        return np.median(np.abs(e - np.median(e))) * 8.686

    print("held-out string: median |error| of the decay rate in dB (level offset removed)")
    low = f < 350
    for h in range(4):
        tr = s != h
        te = (s == h) & low
        q0 = fit(tuple(a[tr] for a in d), m[:0])
        q1 = fit(tuple(a[tr] for a in d), m)
        # the held-out string keeps the mean of the other strings' own losses
        for q in (q0, q1):
            b = q[:12].reshape(4, 3)
            b[h] = np.delete(b, h, 0).mean(0)
        print(
            f"  {'EADG'[h]}: smooth {err(q0, 0, te):.2f}"
            f"  with modes {err(q1, len(m), te):.2f}  n={te.sum()}"
        )
    q = fit(d, m)
    base, g, fm, qm, rm = unpack(q, len(m))
    al = np.ones(len(f), bool)
    print(
        f"all strings: smooth {err(fit(d, m[:0]), 0, al):.2f}  with modes {err(q, len(m), al):.2f}"
    )
    print("own loss a, b, c:", base.round(1).tolist(), " g:", g.round(2))
    for a in sorted(zip(fm, qm, rm, strict=True)):
        print("  mode {:6.1f} Hz  Q {:5.1f}  adds {:6.1f} dB/s".format(*a))
    (OUT / "admittance.json").write_text(
        json.dumps(
            dict(base=base.tolist(), g=g.tolist(), f=fm.tolist(), q=qm.tolist(), r=rm.tolist())
        )
    )


if __name__ == "__main__":
    main()
