"""Closed loop: render the coupled core, compare with the real bass, correct, repeat.

    uv run --project tools/gates python -m gates.tune <label> <rounds> [X:i=v ...] [body:name=v ...]

Corrects each string's own losses (from `level` in `gates.stats`) and the body's radiation by
frequency (from the partials' start levels). `X:` and `body:` pass fixed settings to the core and
to `gates.bodytable`. State: cache/r6/gates/<label>-tune.json.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

import numpy as np

from gates.run import OUT
from gates.stats import TILT, stats, synth

BANDS = ("<130", "130-350", "350+")


def main():
    lab, n = sys.argv[1], int(sys.argv[2])
    ex = dict(a[2:].split("=") for a in sys.argv[3:] if a.startswith("X:"))
    body = [a[5:] for a in sys.argv[3:] if a.startswith("body:")]
    real = dict(np.load(OUT / "shapes.npz"))
    q = np.array(json.loads((OUT / "shape-A.json").read_text())["q"])
    r = stats(real, q)
    f = [float(np.sqrt(a * b)) for a, b in zip(TILT, TILT[1:], strict=False)]
    st = OUT / f"{lab}-tune.json"
    s = (
        json.loads(st.read_text())
        if st.exists()
        else dict(db=[0.0] * len(f), a=[1.0] * 4, b=[1.0] * 4)
    )
    rows = {}
    for it in range(n):
        corr = OUT / f"{lab}-corr.json"
        corr.write_text(json.dumps(dict(f=f, db=s["db"])))
        tab = OUT / f"{lab}-body.txt"
        py = [sys.executable, "-W", "ignore", "-m", "gates.bodytable", f"out={tab}", f"corr={corr}"]
        subprocess.run([*py, *body], check=True, stdout=subprocess.DEVNULL)
        x = ex | {str(12 + i): v for i, v in enumerate(s["a"])}
        x |= {str(16 + i): v for i, v in enumerate(s["b"])}
        x |= {str(20 + i): v for i, v in enumerate(s.setdefault("c", [1.0] * 4))}
        env = os.environ | dict(WBS_X=",".join(f"{k}={v}" for k, v in x.items()), WBS_BODY=str(tab))
        cmd = ["target/release/render", "--notes", "tools/gates/midi/notes80.txt"]
        cmd += [str(OUT / f"{lab}-notes80.wav"), "--set", "core=2"]
        subprocess.run(cmd, env=env, check=True)
        rows = stats(synth(lab), q)
        s["env"] = {k: env[k] for k in ("WBS_X", "WBS_BODY")}
        st.write_text(json.dumps(s | {}))
        d = np.array(r["tilt"]) - np.array(rows["tilt"])
        lev = [
            [r["band"][b, t][0] - rows["band"].get((b, t), r["band"][b, t])[0] for b in BANDS]
            for t in "EADG"
        ]
        lev = np.nan_to_num(np.array(lev))
        print(
            f"{lab} {it} tone off {np.round(d, 0).astype(int).tolist()}",
            f"rate off {lev.round(1).tolist()}\n    wander {rows['own']:.2f}",
            f"knee {rows['knee']['mf']:.0%} open {np.round(rows['open'], 2).tolist()}",
            flush=True,
        )
        low = np.where(np.arange(4) == 3, lev[:, 1], lev[:, :2].mean(1))  # G has little below 130
        if it < n - 1:
            o = np.clip(np.array(rows["open"]) / np.array(r["open"]), 0.4, 2.5)
            o[3] = 1.0  # the G's ratio depends on one body line near its fundamental
            s["c"] = np.clip(np.array(s["c"]) * o, 0.1, 8).tolist()
            s["db"] = np.clip(np.array(s["db"]) + 0.7 * np.clip(d, -15, 15), -40, 40).tolist()
            s["a"] = np.clip(np.array(s["a"]) * 10 ** (0.6 * low / 20), 0.05, 5).tolist()
            s["b"] = np.clip(np.array(s["b"]) * 10 ** (0.6 * lev[:, 2] / 20), 0.05, 5).tolist()


if __name__ == "__main__":
    main()
