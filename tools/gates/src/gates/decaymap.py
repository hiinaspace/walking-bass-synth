"""Decay against absolute frequency per string, a synth label beside the Iowa bass.

    uv run --project tools/gates python -m gates.decaymap <label>

Medians of the one-component rates (dB/s) in third-octave bins, notes 0-3 semitones up each
string for the synth (`ring` schedule) and 0-5 for the bass, and the error in dB.
"""

import json
import sys

import numpy as np

from gates.run import OUT


def main():
    real = json.loads((OUT / "ident-real.json").read_text())
    syn = json.loads((OUT / f"ident-{sys.argv[1]}.json").read_text())
    e = 1000 * 2 ** (np.arange(-14, 5) / 3)
    err = []
    print("   Hz " + "".join(f"|  {s}: real synth " for s in "EADG"))
    for a, b in zip(e, e[1:], strict=False):
        line = f"{np.sqrt(a * b):5.0f} "
        for i in range(4):
            r = [
                x["one"]
                for x in real
                if x["string"] == "EADG"[i] and x["semis"] <= 5 and a <= x["f"] < b
            ]
            q = [
                x["one"]
                for x in syn
                if (x["midi"] - 28) // 5 == i and a <= x["f"] < b and x.get("sched") != "sweep"
            ]
            if len(r) > 2 and len(q) > 1:
                line += f"| {np.median(r):7.0f} {np.median(q):6.0f}   "
                err.append(20 * np.log10(max(np.median(q), 1) / np.median(r)))
            else:
                line += "|" + " " * 17
        print(line)
    print(f"median |error| {np.median(np.abs(err)):.1f} dB, bias {np.median(err):+.1f} dB")


if __name__ == "__main__":
    main()
