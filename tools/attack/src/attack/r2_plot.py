"""Plot partial envelopes (onsetm heterodyne, dB re 120-200 ms) of the reference, the current
model and the round-2 recommended model, from the `search` tables.

    uv run --project tools/attack python -m attack.r2_plot
"""

from __future__ import annotations

import pickle

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

T = "cache/attack/tables/search/"
OUT = "cache/attack/plots/r2_partials_v60.png"
NOTES = [("fit", 40), ("fit", 46), ("score", 49), ("fit", 58), ("fit", 64), ("fit", 70)]
PARTIALS = [0, 1, 3, 5]


def main() -> int:
    fig, ax = plt.subplots(len(PARTIALS), len(NOTES), figsize=(20, 11), sharey=True)
    for j, (half, key) in enumerate(NOTES):
        ref = pickle.loads(open(T + f"ref_{half}.pkl", "rb").read())[(key, 60)]
        mods = {
            n: pickle.loads(open(T + f"{n}__{half}.pkl", "rb").read())["feats"][(key, 60)]
            for n in ("current", "q2_ea")
        }
        for i, p in enumerate(PARTIALS):
            a = ax[i, j]
            for lab, f, c in (
                ("reference", ref, "k"),
                ("current", mods["current"], "tab:orange"),
                ("recommended", mods["q2_ea"], "tab:blue"),
            ):
                a.plot(f["tg"] * 1e3, np.maximum(f["Pdb_own"][p], -30), c, lw=1.2, label=lab)
            a.set_title(f"key {key} v60 partial {p + 1}", fontsize=9)
            a.set_ylim(-30, 12)
            a.grid(alpha=0.3)
    ax[0, 0].legend(fontsize=8)
    for a in ax[-1]:
        a.set_xlabel("ms after onset")
    fig.tight_layout()
    fig.savefig(OUT, dpi=70)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
