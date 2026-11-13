"""Second round: mechanism search scored with `onsetm` (the independent check's metrics).

    OMP_NUM_THREADS=1 uv run --project tools/attack python -m attack.search ref
    ... search run NAME '{json cfg}' [--half fit|score]
    ... search cmp BASE NAME [--half fit|score]     # paired errors, bootstrap 95 % CI

Fit half: written keys 40, 46, 52, 58, 64, 70 x velocities 30/60/90/120 (swam_grid.wav).
Score half: keys 43, 49, 55, 61, 67 x the same velocities, plus six notes the independent check
rendered and never used for fitting (cache/attack/heldout_swam.wav: 42/45, 47/100, 51/75, 57/50,
63/110, 68/85). Parameters are chosen on the fit half only.
"""

from __future__ import annotations

import json
import pickle
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from attack import analyse as A
from attack import onsetm, synth

T = Path("cache/attack/tables/search")
FIT_KEYS = [40, 46, 52, 58, 64, 70]
SCORE_KEYS = [43, 49, 55, 61, 67]
VELS = [30, 60, 90, 120]
HELD = [(500, 42, 45), (3000, 47, 100), (5500, 51, 75), (8000, 57, 50), (10500, 63, 110)]
HELD += [(13000, 68, 85)]
DUR = 1.0


def notes(half: str) -> list[tuple[str, float, int, int]]:
    grid = json.loads(Path("cache/attack/midi/probes.json").read_text())["grid"]
    keys = FIT_KEYS if half == "fit" else SCORE_KEYS
    out = [("cache/attack/swam_grid.wav", st / 1000, k, v) for st, _, k, v in grid if k in keys]
    if half == "score":
        out += [("cache/attack/heldout_swam.wav", st / 1000, k, v) for st, k, v in HELD]
    return out


def _ref_one(a):
    path, st, k, v = a
    x, fs = A.read_note(path, st, DUR + 0.1)
    return (k, v), onsetm.features(x, fs, k)


def ref() -> None:
    T.mkdir(parents=True, exist_ok=True)
    for half in ("fit", "score"):
        with Pool(8) as p:
            r = dict(p.map(_ref_one, notes(half)))
        (T / f"ref_{half}.pkl").write_bytes(pickle.dumps(r))


def _model_one(a):
    k, v, cfg = a
    x = synth.render(k, v, cfg, dur=DUR + 0.1)
    return (k, v), onsetm.features(x, synth.FS, k)


def run(name: str, cfg: dict, half: str) -> dict:
    refs = pickle.loads((T / f"ref_{half}.pkl").read_bytes())
    with Pool(8) as p:
        feats = dict(p.map(_model_one, [(k, v, cfg) for k, v in refs]))
    errs = {kv: onsetm.errors(refs[kv], feats[kv]) for kv in refs}
    res = dict(name=name, cfg=cfg, half=half, errs=errs, feats=feats)
    (T / f"{name}__{half}.pkl").write_bytes(pickle.dumps(res))
    return res


def show(res: dict) -> None:
    s = onsetm.summary(list(res["errs"].values()))
    print(res["name"], res["half"], " ".join(f"{k}={v:.1f}" for k, v in s.items()))


def cmp(base: str, name: str, half: str) -> None:
    a = pickle.loads((T / f"{base}__{half}.pkl").read_bytes())["errs"]
    b = pickle.loads((T / f"{name}__{half}.pkl").read_bytes())["errs"]
    kv = sorted(a)
    print(f"{name} vs {base}, {half} half, n={len(kv)} (median |err| base -> name; mean diff, CI)")
    for m in a[kv[0]]:
        x = np.array([a[i][m] for i in kv], float)
        y = np.array([b[i][m] for i in kv], float)
        d, lo, hi = onsetm.paired_ci(x, y)
        closer = int((np.abs(y) < np.abs(x)).sum())
        print(
            f"  {m:13s} {np.median(np.abs(x)):7.1f} -> {np.median(np.abs(y)):7.1f}   "
            f"diff {d:+6.1f} [{lo:+6.1f}, {hi:+6.1f}]  closer {closer}/{len(kv)}"
        )


def main() -> int:
    cmd = sys.argv[1]
    half = sys.argv[sys.argv.index("--half") + 1] if "--half" in sys.argv else "fit"
    if cmd == "ref":
        ref()
    elif cmd == "run":
        show(run(sys.argv[2], json.loads(sys.argv[3]), half))
    elif cmd == "cmp":
        cmp(sys.argv[2], sys.argv[3], half)
    return 0


if __name__ == "__main__":
    sys.exit(main())
