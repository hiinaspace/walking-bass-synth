"""Print the gate numbers side by side: real notes against each synth label.

uv run --project tools/gates python -m gates.summary <label> [<label> ...]
"""

from __future__ import annotations

import json
import sys

import numpy as np

from gates.run import OUT


def pct(v, ps=(10, 50, 90)):
    v = np.array([x for x in v if x is not None and np.isfinite(x)])
    if not len(v):
        return "     -"
    return " ".join(f"{np.percentile(v, p):6.1f}" for p in ps) + f"  n={len(v)}"


def open_ratio(rows, group):
    """Per group (string, dynamic): decay of the open note over the median of the notes 1-3
    semitones above it on the same string. Below 1 = the open string rings longer."""
    out = {}
    for g in sorted({group(r) for r in rows}):
        rs = [r for r in rows if group(r) == g]
        o = [r["decay_lo"] for r in rs if r["semis"] == 0]
        s = [r["decay_lo"] for r in rs if 1 <= r["semis"] <= 3]
        if o and s:
            out[g] = float(np.mean(o) / np.median(s))
    return out


def main() -> None:
    real = json.loads((OUT / "real.json").read_text())
    iowa = [r for r in real if r["src"] == "iowa"]
    print("late brightening, dB (hard notes)   p10    p50    p90")
    print("  iowa ff      ", pct([r["late_bright_db"] for r in iowa if r["layer"] == "ff"]))
    labs = {a: json.loads((OUT / f"{a}.json").read_text()) for a in sys.argv[1:]}
    for a, rows in labs.items():
        print(f"  {a:13s}", pct([r["late_bright_db"] for r in rows if r["vel"] >= 90]))
    print("ripple, dB")
    for la in ("pp", "mf", "ff"):
        print(f"  iowa {la}      ", pct([r["ripple_db"] for r in iowa if r["layer"] == la]))
    for a, rows in labs.items():
        for lo, hi, n in ((0, 60, "soft"), (60, 95, "med"), (95, 128, "hard")):
            print(f"  {a:8s} {n}", pct([r["ripple_db"] for r in rows if lo <= r["vel"] < hi]))
    print("ripple against velocity (sweep)")
    for a, rows in labs.items():
        for k in sorted({r["key"] for r in rows if r["sched"] == "sweep"}):
            v = [r["ripple_db"] for r in rows if r["sched"] == "sweep" and r["key"] == k]
            print(f"  {a:8s} k{k}", " ".join(f"{x:4.1f}" for x in v))
    print("open over stopped decay (partials 1-3), below 1 = open rings longer")
    print(
        "  iowa  ",
        {
            k: round(v, 2)
            for k, v in open_ratio(
                [r for r in iowa if "semis" in r], lambda r: (r["string"], r["layer"])
            ).items()
        },
    )
    for a, rows in labs.items():
        ring = [r for r in rows if r["sched"] == "ring"]
        x = open_ratio(ring, lambda r: ("EADG"[(r["key"] - r["semis"] - 40) // 5], r["vel"]))
        print(f"  {a:6s}", {k: round(v, 2) for k, v in x.items()})


if __name__ == "__main__":
    main()
