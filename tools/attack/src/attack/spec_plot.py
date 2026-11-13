"""Partial spectra (dB re partial 1) in 5-35 ms and 100-150 ms: reference vs experiments.

uv run --project tools/attack python -m attack.spec_plot OUT.png EXP [EXP ...]
"""

from __future__ import annotations

import pickle
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

T = Path("cache/attack/tables")
NOTES = [(46, 30), (46, 120), (58, 30), (58, 120), (64, 30), (64, 120)]


def main() -> int:
    out, *names = sys.argv[1:]
    ref = pickle.loads((T / "ref_feats.pkl").read_bytes())
    exps = [pickle.loads((T / "exp" / f"{n}__fit.pkl").read_bytes()) for n in names]
    fig, ax = plt.subplots(2, len(NOTES), figsize=(3 * len(NOTES), 6), sharey=True)
    n = np.arange(1, 13)
    for j, kv in enumerate(NOTES):
        for i, win in enumerate(("5-35 ms", "100-150 ms")):
            a = ax[i, j]
            a.plot(n, ref[kv]["spec"][i], "k-o", ms=3, label="reference")
            for e in exps:
                a.plot(n, np.maximum(e["feats"][kv]["spec"][i], -80), "-o", ms=3, label=e["name"])
            a.set_title(f"key {kv[0]} vel {kv[1]}, {win}", fontsize=9)
            a.set_ylim(-80, 25)
            a.grid(alpha=0.3)
            if i == 1:
                a.set_xlabel("partial")
    ax[0, 0].set_ylabel("dB re partial 1")
    ax[1, 0].set_ylabel("dB re partial 1")
    ax[0, 0].legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    return 0


if __name__ == "__main__":
    sys.exit(main())
