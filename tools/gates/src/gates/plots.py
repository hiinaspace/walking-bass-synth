"""Two figures: partial decay against absolute frequency, and one hard note as spectrograms.

uv run --project tools/gates python -m gates.plots
"""

import json

import matplotlib
import numpy as np
import soundfile as sf
from refgap import gap_real as R

from gates.run import OUT

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402


def main():
    fig, ax = plt.subplots(1, 3, figsize=(16, 4.8), sharey=True, layout="constrained")
    for a, lab in zip(ax, ("real", "r5", "swamwb"), strict=True):
        rows = json.loads((OUT / f"ident-{lab}.json").read_text())
        strings = "EADG" if lab == "real" else "-"
        for i, s in enumerate(strings):
            r = [q for q in rows if lab != "real" or q["string"] == s]
            a.scatter(
                [q["f"] for q in r],
                [q["one"] for q in r],
                s=7,
                alpha=0.5,
                color=f"C{i}",
                label=f"{s} string" if lab == "real" else None,
            )
        a.set(xscale="log", yscale="log", xlim=(38, 1100), ylim=(3, 500), xlabel="partial, Hz")
        a.set_title({"real": "Iowa bass", "r5": "round 5", "swamwb": "SWAM"}[lab])
        a.set_xticks([40, 60, 100, 200, 400, 1000], ["40", "60", "100", "200", "400", "1000"])
        a.grid(alpha=0.3, which="both")
    ax[0].legend()
    ax[0].set_ylabel("decay, dB/s")
    fig.savefig(OUT / "decay_vs_freq.png", dpi=90)

    x, fs = R.mono(R.ROOT / "iowa/split/Bass.pizz.ff.sulE.C2B2.n02.wav")
    clips = [("Iowa ff C#2", x, fs)]
    for lab in ("r4", "r5", "swamwb"):
        y, fy = sf.read(OUT / f"{lab}-sweep.wav", always_2d=True)
        d = json.loads((OUT.parents[2] / "tools/gates/midi/sweep.json").read_text())["notes"]
        t = next(q[2] for q in d if q[0] == 49 and q[1] == 120)
        clips.append((lab, y.mean(1)[int((t - 0.02) * fy) : int((t + 1.9) * fy)], fy))
    fig, ax = plt.subplots(1, 4, figsize=(16, 5), sharey=True, layout="constrained")
    for a, (n, y, fy) in zip(ax, clips, strict=True):
        y = y / np.abs(y).max()
        a.specgram(
            y,
            NFFT=int(0.06 * fy),
            noverlap=int(0.055 * fy),
            pad_to=8192,
            Fs=fy,
            vmin=-110,
            vmax=-30,
            cmap="magma",
        )
        a.set(ylim=(0, 2000), xlim=(0, 1.5), title=n, xlabel="s")
    ax[0].set_ylabel("Hz")
    fig.savefig(OUT / "hard_note.png", dpi=90)


if __name__ == "__main__":
    main()
