"""Score onset mechanisms on the FD string against the reference's grid notes.

    OMP_NUM_THREADS=1 uv run --project tools/attack python -m attack.experiments \
        ref-features            # cache/attack/tables/ref_feats.pkl from the reference render
    ... experiments run NAME '{json cfg}' [--half fit|score|all]
    ... experiments table       # all results so far

Notes: written 40, 43, ..., 70 at velocities 30, 60, 90, 120. The fit half is keys 40, 46, 52,
58, 64, 70; the score half is 43, 49, 55, 61, 67 (parameters are chosen on the fit half only).
"""

from __future__ import annotations

import json
import pickle
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from attack import analyse as A
from attack import score, synth

T = Path("cache/attack/tables")
FIT_KEYS = [40, 46, 52, 58, 64, 70]
SCORE_KEYS = [43, 49, 55, 61, 67]
VELS = [30, 60, 90, 120]


def _ref_one(a):
    st, key, vel = a
    x, fs = A.read_note("cache/attack/swam_grid.wav", st, 0.5)
    return (key, vel), score.features(x, fs, key)


def ref_features():
    notes = json.loads(Path("cache/attack/midi/probes.json").read_text())["grid"]
    with Pool(12) as p:
        r = dict(p.map(_ref_one, [(st / 1000, k, v) for st, _, k, v in notes]))
    (T / "ref_feats.pkl").write_bytes(pickle.dumps(r))


def _model_one(a):
    key, vel, cfg = a
    x = synth.render(key, vel, cfg, dur=0.5)
    return (key, vel), score.features(x, synth.FS, key)


def run(name: str, cfg: dict, half: str = "all", jobs: int = 12) -> dict:
    ref = pickle.loads((T / "ref_feats.pkl").read_bytes())
    keys = {"fit": FIT_KEYS, "score": SCORE_KEYS, "all": FIT_KEYS + SCORE_KEYS}[half]
    todo = [(k, v, cfg) for k in keys for v in VELS]
    with Pool(jobs) as p:
        feats = dict(p.map(_model_one, todo))
    errs = {kv: score.errors(ref[kv], f) for kv, f in feats.items()}
    res = dict(name=name, cfg=cfg, half=half, feats=feats, errs=errs, summary=summarise(errs))
    out = T / "exp"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}__{half}.pkl").write_bytes(pickle.dumps(res))
    return res


def summarise(errs: dict) -> dict:
    e = list(errs.values())
    return dict(
        penv=float(np.nanmean([x["penv"] for x in e])),
        benv=float(np.mean([x["benv"] for x in e])),
        t_peak_abs=float(np.median(np.abs([x["t_peak"] for x in e]))),
        t_rise=float(np.median([x["t_rise"] for x in e])),
        hi05=float(np.median([x["hi"][0] for x in e])),
        hi515=float(np.median([x["hi"][1] for x in e])),
        lead=float(np.median([x["lead"] for x in e])),
        bloom_rms=float(np.sqrt(np.mean([x["bloom"] ** 2 for x in e]))),
        front_rms=float(np.sqrt(np.mean([x["front"] ** 2 for x in e]))),
        spec_e=float(np.mean([x["spec"][0] for x in e])),
        spec_l=float(np.mean([x["spec"][1] for x in e])),
    )


def table():
    rows = []
    for p in sorted((T / "exp").glob("*.pkl")):
        r = pickle.loads(p.read_bytes())
        s = r["summary"]
        rows.append((r["name"], r["half"], s))
    print(f"{'name':30s} half   penv  benv bloom front |tpk|  hi0-5 hi5-15  lead  spE  spL")
    for n, h, s in rows:
        print(
            f"{n:30s} {h:5s} {s['penv']:5.2f} {s['benv']:5.2f} {s.get('bloom_rms', 0):5.2f} "
            f"{s.get('front_rms', 0):5.2f} {s['t_peak_abs']:5.1f} {s['hi05']:6.1f} "
            f"{s['hi515']:6.1f} {s['lead']:5.1f} {s.get('spec_e', 0):4.1f} "
            f"{s.get('spec_l', 0):4.1f}"
        )


def main() -> int:
    cmd = sys.argv[1]
    if cmd == "ref-features":
        ref_features()
    elif cmd == "run":
        half = "all"
        if "--half" in sys.argv:
            half = sys.argv[sys.argv.index("--half") + 1]
        r = run(sys.argv[2], json.loads(sys.argv[3]), half)
        print(r["name"], r["half"], {k: round(v, 2) for k, v in r["summary"].items()})
    elif cmd == "table":
        table()
    return 0


if __name__ == "__main__":
    sys.exit(main())
