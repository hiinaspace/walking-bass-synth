"""Measure notes and write cache/r6/gates/<label>.json.

    uv run --project tools/gates python -m gates.run real
    uv run --project tools/gates python -m gates.run synth <label> [<label> ...]

`synth` reads cache/r6/gates/<label>-ring.wav and -sweep.wav, each through its schedule.
"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf
from refgap import gap_real as R

from gates.measure import measure
from gates.schedules import MIDI, OPEN

OUT = Path("cache/r6/gates")


def one_real(job):
    e, f0, midi = job
    x, fs = R.mono(R.ROOT / e["path"])
    noise = None
    if e["source"] == "iowa":
        noise, gated = R.parent_floor(e["parent"])
    elif len(x) >= 1.3 * fs:
        noise, x = x[-int(0.3 * fs) :], x[: -int(0.3 * fs)]
    s = e.get("string")
    meta = dict(path=e["path"], src=e["source"], string=s, layer=e.get("layer"), midi=int(midi))
    if e["source"] == "iowa" and s in R.OPEN:
        meta["semis"] = int(midi) - R.OPEN[s]
    try:
        return meta | measure(x, fs, f0, noise)
    except Exception as ex:
        return meta | {"error": repr(ex)}


def one_synth(job):
    lab, sched, k, v, seg, fs = job
    meta = dict(label=lab, sched=sched, key=k, vel=v)
    if sched == "ring":
        meta["semis"] = min(k - o for o in OPEN if k >= o)
    return meta | measure(seg, fs, 440 * 2 ** ((k - 12 - 69) / 12))


def synth_jobs(lab):
    for sched in ("ring", "sweep"):
        d = json.loads((MIDI / f"{sched}.json").read_text())
        x, fs = sf.read(OUT / f"{lab}-{sched}.wav", always_2d=True)
        x = x.mean(1)
        for k, v, t in d["notes"]:
            a = int((t - 0.03) * fs)
            yield lab, sched, k, v, x[a : a + int(d["hold"] * fs)].copy(), fs


def main() -> None:
    kind, labs = sys.argv[1], sys.argv[2:]
    with ProcessPoolExecutor(2) as ex:
        if kind == "real":
            jobs = sorted(R.entries(), key=lambda t: t[0].get("parent") or "")
            rows = list(ex.map(one_real, jobs, chunksize=16))
            (OUT / "real.json").write_text(json.dumps(rows))
            print(len(rows), sum("error" in r for r in rows))
        for lab in labs:
            rows = list(ex.map(one_synth, synth_jobs(lab)))
            (OUT / f"{lab}.json").write_text(json.dumps(rows))
            r = np.array([q["ripple_db"] for q in rows])
            print(lab, len(rows), np.nanmedian(r))


if __name__ == "__main__":
    main()
