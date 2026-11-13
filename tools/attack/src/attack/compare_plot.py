"""Plot reference vs model onset features for some experiments.

uv run --project tools/attack python -m attack.compare_plot OUT.png VEL EXP [EXP ...]
"""

from __future__ import annotations

import pickle
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

T = Path("cache/attack/tables")
KEYS = [40, 46, 52, 58, 64, 70]


def main() -> int:
    out, vel, *names = sys.argv[1:]
    vel = int(vel)
    ref = pickle.loads((T / "ref_feats.pkl").read_bytes())
    exps = [
        pickle.loads(
            next(
                p for h in ("all", "fit") if (p := T / "exp" / f"{n}__{h}.pkl").exists()
            ).read_bytes()
        )
        for n in names
    ]
    fig, ax = plt.subplots(4, len(KEYS), figsize=(4 * len(KEYS), 13), sharey="row")
    for j, k in enumerate(KEYS):
        rows = [("broadband", None), ("partial 1", 0), ("partial 2", 1), ("partial 5", 4)]
        for i, (lab, n) in enumerate(rows):
            a = ax[i, j]
            for src, f, st in [
                ("reference", ref[(k, vel)], "k-"),
                *[(e["name"], e["feats"][(k, vel)], "-") for e in exps],
            ]:
                if n is None:
                    a.plot(
                        f["tb"] * 1e3, f["benv"], st, label=src, lw=1.4 if src == "reference" else 1
                    )
                else:
                    a.plot(
                        f["t"] * 1e3,
                        f["penv"][n],
                        st,
                        label=src,
                        lw=1.4 if src == "reference" else 1,
                    )
            a.set_title(f"key {k} vel {vel}: {lab}")
            a.grid(alpha=0.3)
            a.set_ylim(-30, 12)
            a.set_xlim(0, 150)
    ax[0, 0].legend(fontsize=7)
    for a in ax[-1]:
        a.set_xlabel("ms after onset")
    fig.tight_layout()
    fig.savefig(out, dpi=60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
