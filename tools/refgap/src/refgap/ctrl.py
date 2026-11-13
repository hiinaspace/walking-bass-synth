"""One-at-a-time control probe: SWAM parameter at min (0) and max (1) against the default.

    uv run --project tools/refgap python -m refgap.ctrl
Writes cache/swamprobe/tables/ctrl.json.
"""

from __future__ import annotations

import json

import numpy as np

from refgap import features as F
from refgap import measure as M
from refgap.render import CACHE
from refgap.run_renders import CTRL, NOTES_C


def level(seg, on: int, a: float, b: float) -> float:
    return M.db(M.rms_win(seg, on + int(a * M.FS), on + int(b * M.FS)))


def per_note(tag: str) -> dict:
    x, notes = M.load(tag)
    out = {}
    for key, vel, seg in M.slices(x, notes):
        f = F.note_features(seg, key, vel)
        on = M.O.onset(seg, M.FS)
        fr = np.array(f["fr"])
        f["sympathetic_db"] = F.sympathetic_db(seg, on, fr)
        rip, fm = F.slow_beat(seg, on, fr[0], M.O.f0_of(key))
        f["beat_p1"] = [rip, fm]
        rip2, fm2 = F.slow_beat(seg, on, fr[1], M.O.f0_of(key))
        f["beat_p2"] = [rip2, fm2]
        f["lvl_500_700"] = level(seg, on, 0.5, 0.7)
        f["lvl_1500_1800"] = level(seg, on, 1.5, 1.8)
        f["early_hi_lo_db"] = float(
            10 * np.log10(np.sum(10 ** (np.array(f["pl_early"][4:]) / 10)))
            - 10 * np.log10(np.sum(10 ** (np.array(f["pl_early"][:4]) / 10)))
        )
        out[f"{key}_{vel}"] = f
    return out


def run():
    res = {"default": per_note("c_default")}
    for _idx, name in CTRL.items():
        for val in (0, 1):
            res[f"{name}_{val}"] = per_note(f"c_{name}_{val}")
    for tag in ("res_both0", "res_both1", "res_both0_i0"):
        res[tag] = per_note(f"c_{tag}")
    (CACHE / "tables").mkdir(exist_ok=True)
    (CACHE / "tables" / "ctrl.json").write_text(json.dumps(res))
    return res


def show(res):
    keys = [f"{k}_{v}" for k, v in NOTES_C]
    d = res["default"]
    print(
        "default",
        {
            k: (
                round(d[k]["lvl_100_200"], 1),
                round(d[k]["cents_20_100"], 1),
                round(d[k]["early_hi_lo_db"], 1),
                round(d[k]["tpk_bb_ms"], 1),
                round(d[k]["sympathetic_db"], 1),
                [round(v, 2) for v in d[k]["beat_p1"]],
            )
            for k in keys
        },
    )
    for name, r in res.items():
        if name == "default":
            continue
        row = []
        for k in keys:
            a, b = r[k], d[k]
            row.append(
                (
                    "L{:+.1f} dec{:+.0f} hl{:+.1f} c{:+.1f} hf{:+.1f} tpk{:+.0f} sy{:+.1f} "
                    "bt{:.2f}/{:.1f}"
                ).format(
                    a["lvl_100_200"] - b["lvl_100_200"],
                    (a["lvl_100_200"] - a["lvl_500_700"]) - (b["lvl_100_200"] - b["lvl_500_700"]),
                    a["early_hi_lo_db"] - b["early_hi_lo_db"],
                    a["cents_20_100"] - b["cents_20_100"],
                    a["hf_0_5"] - b["hf_0_5"],
                    a["tpk_bb_ms"] - b["tpk_bb_ms"],
                    a["sympathetic_db"] - b["sympathetic_db"],
                    *a["beat_p1"],
                )
            )
        print(name)
        for k, s in zip(keys, row, strict=True):
            print("   ", k, s)


if __name__ == "__main__":
    show(run())
