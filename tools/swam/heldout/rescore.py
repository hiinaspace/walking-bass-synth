# /// script
# dependencies = ["numpy", "scipy", "soundfile", "mido"]
# ///
"""Score a feature file against the CURRENT rule.py (predictions recomputed from the case's inputs)."""  # noqa: E501

import json
import sys

import rule
import score

for path in sys.argv[1:]:
    d = json.load(open(path))
    for c in d:
        ov = c.get("overlap", True) and c["gap"] >= -rule.LEGATO_GRACE
        c["overlap"] = ov
        f, c3, T = rule.choose(c["ph"], c["vh"], c["ps"], c["vs"], ov, c["age"])
        c["pred"], c["pred3"], c["predT"] = f, c3, T
    json.dump(d, open(path + ".v2.json", "w"))
    score.run(path + ".v2.json", path)
