"""Fingerboard-interference probe: features and differences per note and setting.

    uv run --project tools/refgap python -m refgap.interf
Writes cache/swamprobe/tables/interf.json and prints summary tables.
"""

from __future__ import annotations

import json

import numpy as np

from refgap import features as F
from refgap import measure as M
from refgap.render import CACHE

EDGES = [(-20, 0), (0, 5), (5, 20), (20, 60), (60, 150), (150, 500), (500, 1500)]
LEVELS = {"0": "a_i000", "0.3": "a_i030", "0.6": "a_i060", "default": "a_default", "max": "a_i100"}


def run():
    out: dict = {"notes": {}, "rep": {}, "sweep": {}, "vel": {}}
    segs = {}
    for name, tag in LEVELS.items():
        x, notes = M.load(tag)
        segs[name] = list(M.slices(x, notes))
    for i, (key, vel, _) in enumerate(segs["0"]):
        rec = {"key": key, "vel": vel, "feat": {}, "diff": {}}
        base = segs["0"][i][2]
        on0 = M.O.onset(base, M.FS)
        for name in LEVELS:
            seg = segs[name][i][2]
            rec["feat"][name] = F.note_features(seg, key, vel)
            if name != "0":
                rec["diff"][name] = F.diff_levels(seg, base, on0, EDGES)
        out["notes"][f"{key}_{vel}"] = rec
    # within-render repeats
    for name, tag in {"default": "a_rep_default", "0": "a_rep_i000", "max": "a_rep_i100"}.items():
        x, notes = M.load(tag)
        ss = list(M.slices(x, notes))
        res = {}
        for key in (52, 40):
            grp = [s for k, _, s in ss if k == key]
            ons = [M.O.onset(s, M.FS) for s in grp]
            w = int(0.004 * M.FS)
            first = [s[o : o + w] for s, o in zip(grp, ons, strict=True)]
            late = [
                s[o + int(0.1 * M.FS) : o + int(0.6 * M.FS)] for s, o in zip(grp, ons, strict=True)
            ]
            hf = [M.band_rms(s, o, [(0, 5)])[0] for s, o in zip(grp, ons, strict=True)]
            feats = [F.note_features(s, key, 120) for s in grp]

            def mean_corr(v):
                c = [np.corrcoef(v[i], v[j])[0, 1] for i in range(len(v)) for j in range(i)]
                return float(np.mean(c)), float(np.min(c))

            res[str(key)] = dict(
                corr_first4ms=mean_corr(first),
                corr_100_600ms=mean_corr(late),
                hf_0_5_range=[float(min(hf)), float(max(hf))],
                wobble=[f["wobble_db"] for f in feats],
                cents=[f["cents_20_100"] for f in feats],
                p5_late=[f["pl_late"][4] for f in feats],
            )
        out["rep"][name] = res
    # fine sweep of the control
    for i in range(11):
        tag = f"e_i{i * 10:03d}"
        if not (CACHE / "wav" / f"{tag}.wav").exists():
            continue
        x, notes = M.load(tag)
        out["sweep"][str(i / 10)] = {
            f"{k}_{v}": F.note_features(s, k, v) for k, v, s in M.slices(x, notes)
        }
    # amplitude threshold: difference re interference-0 against velocity
    for key in (40, 52):
        for lab, tag in (("default", f"b_k{key}"), ("max", f"b_k{key}_i100")):
            ref = f"b_k{key}_i000"
            if (
                not (CACHE / "wav" / f"{tag}.wav").exists()
                or not (CACHE / "wav" / f"{ref}.wav").exists()
            ):
                continue
            xa, na = M.load(tag)
            xb, _ = M.load(ref)
            rows = []
            for (k, v, sa), (_, _, sb) in zip(M.slices(xa, na), M.slices(xb, na), strict=True):
                on = M.O.onset(sb, M.FS)
                d = F.diff_levels(sa, sb, on, [(0, 20), (20, 150), (150, 500), (500, 1500)])
                fa = F.note_features(sa, k, v)
                fb = F.note_features(sb, k, v)
                rows.append(
                    dict(
                        vel=v,
                        diff=d,
                        wob_on=fa["wobble_db"],
                        wob_off=fb["wobble_db"],
                        ip_on=fa["interp_frac"],
                        ip_off=fb["interp_frac"],
                    )
                )
            out["vel"][f"{key}_{lab}"] = rows
    (CACHE / "tables").mkdir(exist_ok=True)
    (CACHE / "tables" / "interf.json").write_text(json.dumps(out))
    return out


def show(out):
    print("per note: diff(setting - 0) re signal-at-0, dB, windows", [f"{a}-{b}" for a, b in EDGES])
    for key, rec in out["notes"].items():
        for name in ("0.3", "0.6", "default", "max"):
            print(key, name, [round(r[4]) for r in rec["diff"][name]])
    print("wobble (dB rms) / inter-partial fraction at 0, 0.3, 0.6, default, max")
    for key, rec in out["notes"].items():
        print(
            key,
            [
                f"{rec['feat'][n]['wobble_db']:.1f}/{rec['feat'][n]['interp_frac']:.3f}"
                for n in LEVELS
            ],
        )


if __name__ == "__main__":
    show(run())
