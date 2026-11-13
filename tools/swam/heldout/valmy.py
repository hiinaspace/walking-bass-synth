# /// script
# dependencies = ["numpy", "scipy", "soundfile", "mido"]
# ///
"""Run the held-out feature extractor + observe() over a grid_ls_* render."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "corpus" / "src"))
from wbs_corpus import legato as g

import analyze
import score

grid, wav, out = sys.argv[1:4]
res = []
for c, t0 in g.layout(g.GRIDS[grid][0]()):
    m = c.meta
    o = t0 / 1000
    d = dict(
        id=c.id,
        ph=m["ph"],
        ps=m["ps"],
        iv=m["iv"],
        vh=m["vh"],
        vs=m["vs"],
        age=m["dt"] / 1000,
        t0=o,
        t1=o + m["dt"] / 1000,
        h_off=o + m["h_off"] / 1000,
        s_off=o + m["s_off"] / 1000,
        gap=(m["h_off"] - m["dt"]) / 1000,
        pedal=bool(c.ccs),
        overlap=True,
    )
    d["t_end"] = d["s_off"]
    d["feat"] = analyze.features(wav, d)
    d["obs"] = score.observe(d)
    res.append(d)
json.dump(res, open(out, "w"), default=float)
print(len(res))
