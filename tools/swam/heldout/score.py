import json
import sys
from collections import Counter

import numpy as np


def observe(c):
    f = c["feat"]
    if min(c["ph"], c["ps"]) < 40:
        return "OOR"
    if f["burst"] >= 15 and f["bright"] >= -40:
        return "P"
    smooth = f.get("maxstep", 9) <= 1.0 and f.get("gaps", 1) == 0
    if f["reaches"] and "dur" in f:
        if smooth:
            return "S" if f["dur"] >= 0.040 else "J"
        if f.get("flux", 0) >= 6.5:
            return "P"
        hd = f.get("h_drop", -99)
        return "L" if hd > -15 else "JR"
    if f.get("flux", 0) >= 6.5:
        return "P"
    pm = f.get("prog_max", 0)
    sa = f.get("smooth_all", 9)
    if pm >= 0.3 and f.get("prog_end", 0) < 0.9 and sa <= 1.0 and not f["reaches"]:
        return "St"  # truncated slide
    if f["stays_h"]:
        return "Lh"  # H stays the dominant pitch: S under it (layer) or not audible
    if f["reaches"]:
        return "Pq"  # reached without measurable transition (pre unknown)
    return "?"


OBS3 = {
    "P": "NEW",
    "L": "NEW",
    "Lh": "NEW",
    "S": "SLIDE",
    "St": "SLIDE",
    "J": "JUMP",
    "JR": "JR",
    "Pq": "NEW?",
    "?": "?",
    "OOR": "OOR",
}


def match(c, o3, lenient):
    p3 = c["pred3"]
    if o3 == "JR":
        if p3 == "JUMP" or c["pred"] in ("REPLACE", "NEW_SOFT"):
            return True
        if not lenient:
            return False
        if p3 == "NEW":
            return True
        d = c["feat"].get("dur", np.nan)
        T = c["predT"]  # abrupt-switch gate failed but the timing is the predicted slide's
        return bool(p3 == "SLIDE" and T and d == d and abs(d - T) <= 0.4 * T)
    if o3 == "NEW?":
        return p3 == "NEW"
    if lenient and {p3, o3} == {"SLIDE", "JUMP"}:
        d = c["feat"].get("dur", np.nan)
        T = c["predT"]
        return 0.030 <= d <= 0.050
    return p3 == o3


def run(path, label, overlap_only=True):
    d = json.load(open(path))
    for c in d:
        o = observe(c)
        c["obs"] = o
        c["obs3"] = OBS3[o]
    cs = [c for c in d if c["obs"] != "OOR" and (c.get("overlap", True) or not overlap_only)]
    ex = [c for c in d if c["obs"] == "OOR"]
    n = len(cs)
    ms = sum(match(c, c["obs3"], False) for c in cs)
    ml = sum(match(c, c["obs3"], True) for c in cs)
    print(
        f"== {label}: {n} scored pairs ({len(ex)} out of range excluded){' overlapping only' if overlap_only else ' all'}"  # noqa: E501
    )
    print("  confusion pred3 -> obs:", dict(Counter((c["pred3"], c["obs"]) for c in cs)))
    print(f"  decisions right: strict {ms}/{n} = {ms / n:.1%}   lenient {ml}/{n} = {ml / n:.1%}")
    q = [c for c in cs if c["obs"] != "?"]
    mq = sum(match(c, c["obs3"], True) for c in q)
    print(
        f"  without the {n - len(q)} unclassifiable ('?'): lenient {mq}/{len(q)} = {mq / len(q):.1%}; counting them all right: {(ml + n - len(q) - sum(match(c, c['obs3'], True) for c in cs if c['obs'] == '?')) / n:.1%}"  # noqa: E501
    )
    meas = [
        c
        for c in cs
        if c["feat"].get("prog_max") is not None
        and c["obs"] != "?"
        and (c["s_off"] - c["t1"] >= 0.08)
        and c["age"] >= 0.03
    ]
    mm = sum(match(c, c["obs3"], True) for c in meas)
    print(
        f"  measurable subset (S held >= 80 ms, H >= 30 ms old, classifiable): lenient {mm}/{len(meas)} = {mm / max(1, len(meas)):.1%}"  # noqa: E501
    )
    errs = []
    for c in cs:
        if (
            c["pred3"] in ("SLIDE", "JUMP")
            and c["obs"] in ("S", "J")
            and c["feat"].get("dur", 0) > 0
        ):
            errs.append((c["predT"] - c["feat"]["dur"]) / c["feat"]["dur"])
    if errs:
        e = np.array(errs) * 100
        ae = np.abs(e)
        print(
            f"  slide time error (pred-obs)/obs, n={len(e)}: median |err| {np.median(ae):.1f} %, median signed {np.median(e):+.1f} %, "  # noqa: E501
            f"p75 |err| {np.percentile(ae, 75):.1f} %, p90 {np.percentile(ae, 90):.1f} %, max {ae.max():.1f} %; within 25 %: {np.mean(ae < 25):.0%}"  # noqa: E501
        )
    bad = [c for c in cs if not match(c, c["obs3"], True)]
    print(f"  wrong (lenient), {len(bad)}:")
    print(
        "    id       ph ps  iv  vh  vs  age   gap    ped pred       predT  obs  obsdur burst bright"  # noqa: E501
    )
    for c in sorted(bad, key=lambda c: (c["pred"], c["obs"])):
        f = c["feat"]
        print(
            f"    {c['id']:8s} {c['ph']:2d} {c['ps']:2d} {c['iv']:+3d} {c['vh']:3d} {c['vs']:3d} {c['age']:5.2f} {c['gap']:+.3f} {int(c['pedal'])}  {c['pred']:9s} {(c['predT'] or 0) * 1000:4.0f}  {c['obs']:3s} {f.get('dur', float('nan')) * 1000:6.0f} {f['burst']:5.1f} {f['bright']:6.1f}"  # noqa: E501
        )
    return d


if __name__ == "__main__":
    for p, label in zip(sys.argv[1::2], sys.argv[2::2], strict=False):
        run(p, label)
        if label == "heldout":
            run(p, label + " (incl. non-overlap)", overlap_only=False)
