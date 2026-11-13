"""Amplitude sweep at fixed pitch (keys 40 and 52, velocity 10..127, default settings).

    uv run --project tools/refgap python -m refgap.sweep
Writes cache/swamprobe/tables/sweep.json.
"""

from __future__ import annotations

import json

import numpy as np

from refgap import features as F
from refgap import measure as M
from refgap.render import CACHE


def run():
    out = {}
    for key in (40, 52):
        for lab, tag in (("default", f"b_k{key}"), ("i0", f"b_k{key}_i000")):
            x, notes = M.load(tag)
            out[f"{key}_{lab}"] = [F.note_features(s, k, v) for k, v, s in M.slices(x, notes)]
    (CACHE / "tables").mkdir(exist_ok=True)
    (CACHE / "tables" / "sweep.json").write_text(json.dumps(out))
    return out


def total(pl):
    return 10 * np.log10(np.sum(10 ** (np.array(pl) / 10)))


def deviations(rows, window="pl", floor=-75.0):
    """Per-partial level change from velocity 127 minus the change of the total partial power.
    A linear model (all partials scale together) gives 0. NaN where a partial is under floor
    dB at either velocity."""
    ref = rows[-1]
    out = []
    for r in rows:
        common = total(r[window]) - total(ref[window])
        dev = []
        for k in range(12):
            if r[window][k] < floor or ref[window][k] < floor:
                dev.append(float("nan"))
            else:
                dev.append(r[window][k] - ref[window][k] - common)
        out.append((r["vel"], common, dev))
    return out


def show(out):
    for name, rows in out.items():
        print(name)
        print("vel lvl100-200 cents hiE p1E hf05 hf05reSteady hfpre cent50 cent250 tpk")
        for r in rows:
            print(
                r["vel"],
                "{:.1f} {:.1f} {:.1f} {:.1f} {:.1f} {:.1f} {:.1f} {:.0f} {:.0f} {:.1f}".format(
                    r["lvl_100_200"],
                    r["cents_20_100"],
                    r["hi_early"],
                    r["p1_early"],
                    r["hf_0_5"],
                    r["hf_0_5_re_steady"],
                    r["hf_pre"],
                    r["cent_hz"]["0.05"],
                    r["cent_hz"]["0.2"],
                    r["tpk_bb_ms"],
                ),
            )
        for w in ("pl_early", "pl"):
            print("dev", w)
            for v, c, d in deviations(rows, w):
                print(v, f"{c:.1f}", [None if np.isnan(a) else round(a, 1) for a in d])


if __name__ == "__main__":
    show(run())
