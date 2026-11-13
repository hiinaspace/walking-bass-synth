"""Inventory of the real pizzicato sets: level, pre-onset floor, tail floor, length.

uv run --project tools/refgap python -m refgap.inventory > cache/refgap/inventory.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path("cache/refs")


def db(x: float) -> float:
    return float(20 * np.log10(x + 1e-12))


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x**2))) if len(x) else 0.0


def entries() -> list[dict]:
    idx = json.load(open("tools/refs/index.json"))["files"]
    return [e for e in idx if e["articulation"] in ("pizz", "pluck")]


def main() -> int:
    out = []
    for e in entries():
        x, fs = sf.read(ROOT / e["path"], always_2d=True)
        x = x.mean(1)
        a = np.abs(x)
        pk = a.max()
        on = int(np.argmax(a > 0.02 * pk))
        pre = x[max(0, on - int(0.02 * fs)) : on]
        tail = x[-int(0.15 * fs) :]
        w = int(0.01 * fs)
        # time the 10 ms rms envelope stays above -50 dB re peak
        n = len(x) // w
        env = np.sqrt((x[: n * w].reshape(n, w) ** 2).mean(1))
        above = np.where(db(1) + 20 * np.log10(env / pk + 1e-12) > -50)[0]
        out.append(
            dict(
                path=e["path"],
                src=e["source"],
                layer=e.get("layer"),
                string=e.get("string"),
                midi=e.get("f0_midi"),
                trusted=e["f0_trusted"],
                fs=fs,
                dur=len(x) / fs,
                onset_s=on / fs,
                peak_db=db(pk),
                pre_db=db(rms(pre)) if len(pre) else None,
                tail_db=db(rms(tail)),
                tail_re_peak=db(rms(tail)) - db(pk),
                above50_s=float(above[-1] * 0.01) if len(above) else 0.0,
            )
        )
    json.dump(out, sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
