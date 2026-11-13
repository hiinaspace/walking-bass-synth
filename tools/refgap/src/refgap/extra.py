"""Threshold map, fine velocity sweeps and the key-49 beating check.

    uv run --project tools/refgap python -m refgap.extra
Writes cache/swamprobe/tables/extra.json.
"""

from __future__ import annotations

import json

import numpy as np

from refgap import features as F
from refgap import measure as M
from refgap.render import CACHE


def paired(tag_a: str, tag_b: str):
    xa, na = M.load(tag_a)
    xb, _ = M.load(tag_b)
    rows = []
    for (k, v, sa), (_, _, sb) in zip(M.slices(xa, na), M.slices(xb, na), strict=True):
        on = M.O.onset(sb, M.FS)
        d = F.diff_levels(sa, sb, on, [(20, 150), (150, 500)])
        rows.append((k, v, d[0][4], d[1][4]))
    return rows


def doublet(seg, on, fr, k=6):
    """Level (dB re the main line) of the strongest line 3-12 Hz above or below partial k,
    in the 0.3-1.9 s spectrum."""
    s = seg[on + int(0.3 * M.FS) : on + int(1.9 * M.FS)]
    nfft = 1 << 19
    sp = np.abs(np.fft.rfft(s * np.hanning(len(s)), nfft))
    fq = np.fft.rfftfreq(nfft, 1 / M.FS)
    fk = fr[k - 1]
    main = sp[np.abs(fq - fk) < 2].max()
    side = (np.abs(fq - fk) > 3) & (np.abs(fq - fk) < 12)
    i = np.argmax(sp * side)
    return float(M.db(sp[i] / main)), float(fq[i] - fk)


def run():
    out = {}
    out["map"] = paired("f_map", "f_map_i0")
    out["thr40"] = paired("f_thr40", "f_thr40_i0")
    x, notes = M.load("f_hf52")
    out["hf52"] = []
    for k, v, s in M.slices(x, notes):
        f = F.note_features(s, k, v)
        out["hf52"].append((v, f["hf_0_5"], f["hf_5_20"], f["lvl_100_200"], f["hf_0_5_re_steady"]))
    for tag in ("f_k49", "f_k49_res0", "f_k49_i0"):
        x, notes = M.load(tag)
        rows = []
        for k, v, s in M.slices(x, notes):
            on = M.O.onset(s, M.FS)
            f = F.note_features(s, k, v)
            fr = np.array(f["fr"])
            f0 = M.O.f0_of(k)
            rip = [F.slow_beat(s, on, fr[j], f0) for j in range(8)]
            rows.append(
                dict(
                    vel=v,
                    rip=rip,
                    doublet6=doublet(s, on, fr, 6),
                    doublet4=doublet(s, on, fr, 4),
                    doublet8=doublet(s, on, fr, 8),
                    lvl=f["lvl_100_200"],
                    cents=f["cents_20_100"],
                )
            )
        out[tag] = rows
    (CACHE / "tables").mkdir(exist_ok=True)
    (CACHE / "tables" / "extra.json").write_text(json.dumps(out))
    return out


if __name__ == "__main__":
    o = run()
    print("map: key vel diff20-150 diff150-500")
    for r in o["map"]:
        print(r[0], r[1], round(r[2]), round(r[3]))
    print("thr40")
    for r in o["thr40"]:
        print(r[1], round(r[2]), round(r[3]))
    print("hf52 vel hf05 hf5_20 lvl hf_re_steady")
    for r in o["hf52"]:
        print(*[round(a, 1) for a in r])
    for t in ("f_k49", "f_k49_res0", "f_k49_i0"):
        print(t)
        for r in o[t]:
            print(
                r["vel"],
                "ripple dB p1-8",
                [round(a[0], 1) for a in r["rip"]],
                "mod Hz",
                [round(a[1], 1) for a in r["rip"]][:8],
                "doublet6",
                [round(a, 1) for a in r["doublet6"]],
                "d4",
                [round(a, 1) for a in r["doublet4"]],
                "d8",
                [round(a, 1) for a in r["doublet8"]],
                "cents",
                round(r["cents"], 1),
            )
