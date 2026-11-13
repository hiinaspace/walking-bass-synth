"""Flatten the JSON-lines results into one row per note with the scalars the doc quotes."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

RES = Path("cache/refgap/results")
NAN = float("nan")


def load(name: str) -> list[dict]:
    return [json.loads(line) for line in (RES / name).open()]


def med(v):
    v = [a for a in v if a is not None and np.isfinite(a)]
    return float(np.median(v)) if v else NAN


def row(r: dict) -> dict:
    d = {
        k: r.get(k)
        for k in (
            "path",
            "src",
            "layer",
            "string",
            "midi",
            "open",
            "rr",
            "engine",
            "key",
            "vel",
            "f0",
            "fs",
            "dur",
            "floor_known",
            "gated",
            "parent",
            "note_idx",
            "pitch_action",
        )
    }
    d["onset_ms"] = r["onset_s"] * 1e3
    d["onset_old_ms"] = r["onset_old_s"] * 1e3 if "onset_old_s" in r else NAN
    d["tail_seen"] = r.get("tail_seen")
    p = r.get("parent")
    d["prange"] = p.split(".")[-2] if p else None  # e.g. A1B1
    dec = r["decay"]
    hi = [dec[k] for k in range(4, 12) if dec[k]]
    d["early_hi"] = med([h["early"] for h in hi])
    d["late_hi"] = med([h["late"] for h in hi])
    d["n_hi_early"] = sum(np.isfinite(h["early"]) for h in hi)
    d["early_p1"] = dec[0]["early"] if dec[0] else NAN
    d["late_p1"] = dec[0]["late"] if dec[0] else NAN
    g = r["decay_hi"]
    d["grp_early"] = g["early"] if g else NAN
    d["grp_late"] = g["late"] if g else NAN
    two = g["two"] if g else None
    d["grp_two"] = two
    if two:
        d.update(
            g_s1=two["s1"],
            g_s2=two["s2"],
            g_tk=two["tk"],
            g_knee=two["knee"],
            g_dbic=two["dbic"],
            g_thi=two["t_hi"],
        )
    else:
        d.update(g_s1=NAN, g_s2=NAN, g_tk=NAN, g_knee=None, g_dbic=NAN, g_thi=NAN)
    # per-partial knee tally
    tw = [x["two"] for x in dec if x and x["two"]]
    d["n_two"] = len(tw)
    d["n_knee"] = sum(t["knee"] for t in tw)
    d["pk_s1"] = med([t["s1"] for t in tw if t["knee"]])
    d["pk_s2"] = med([t["s2"] for t in tw if t["knee"]])
    sh = r["sharp"]
    ok = sh["n_part"] >= 3 and sh["iqr45"] < 20 and sh["reliable"]
    d["sharp45"] = sh["sharp45"] if ok else NAN
    d["sharp120"] = sh["sharp120"] if ok else NAN
    d["sharp_jit"] = sh["late_jit"]
    si = r.get("sharp_if", {})
    d["sif_win"] = si.get("win", NAN)
    d["sif_early"] = si.get("early", NAN)
    d["sif_null"] = si.get("null", NAN)
    d["sif_n"] = si.get("n_part", 0)
    ri = r["rise"]
    d["tpk_bb"] = ri["tpk_bb"] * 1e3
    d["rise_bb"] = ri["rise_bb"] * 1e3
    d["tpk_bb_max"] = ri.get("tpk_bb_max", NAN) * 1e3
    d["tpk_p"] = med(ri["tpk_p"]) * 1e3
    d["rise_p"] = med(ri["rise_p"]) * 1e3
    pr = r["hf"]["prof"]
    d["hf_0_5"] = pr["0-5ms"]
    d["hf_5_10"] = pr["5-10ms"]
    d["hf_20_40"] = pr["20-40ms"]
    d["hf_100_200"] = pr["100-200ms"]
    d["hf_burst"] = pr["0-5ms"] - pr["20-40ms"]
    d["hf_tpk"] = r["hf"]["hf_tpk"] * 1e3
    b = r["buzz"]
    d["valley"] = b.get("valley_db", NAN)
    d["noise_valley"] = b.get("noise_valley_db", NAN)
    d["tilt"] = b.get("tilt_db", NAN)
    bt = r["beat"]
    if bt:
        k = max(bt, key=lambda q: bt[q]["rms_db"])
        d["beat_rms"], d["beat_f"], d["beat_prom"] = (bt[k]["rms_db"], bt[k]["f_hz"], bt[k]["prom"])
        d["beat_k"] = int(k)
        d["beat_yes"] = any(v["rms_db"] > 1.0 and v["prom"] > 10 for v in bt.values())
        d["beat_n"] = len(bt)
    else:
        d.update(beat_rms=NAN, beat_f=NAN, beat_prom=NAN, beat_k=0, beat_yes=None, beat_n=0)
    d["peak_db"] = r["peak_db"]
    return d


def setname(d: dict) -> str:
    if d["src"] == "iowa":
        return f"iowa-{d['layer']}"
    if d["src"] == "vsco":
        return f"vsco-{d['layer']}"
    if d["src"] == "sneakybass":
        return "karoryfer"
    return f"{d['engine']}-v{d['vel']}"


def all_rows() -> list[dict]:
    rows = []
    for r in load("real.jsonl"):
        rows.append(row(r))
    for e in ("swam", "ours"):
        for r in load(f"{e}_main.jsonl"):
            rows.append(row(r))
    for d in rows:
        d["set"] = setname(d)
        m = d["midi"]
        d["band"] = "low" if m <= 35 else ("mid" if m <= 47 else "high")
    return rows
