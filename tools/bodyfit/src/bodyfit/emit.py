"""Write the fitted bank from tools/bodyfit/out/body_modes.json into crates/dsp/src/body.rs.

    uv run --project tools/bodyfit python -m bodyfit.emit [--json PATH] [--check]

Replaces the lines between `// BEGIN GENERATED MODES` and `// END GENERATED MODES` in body.rs
with the JSON's modes as a const table, and adds to the JSON a `check_48k` list of
(frequency Hz, normalised response dB) computed by bodyrs (the Python twin), which the Rust test
`body_matches_fitted_json` compares with the running filter. `--check` only reports whether
body.rs is up to date (exit 1 if not).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from . import bodyrs

RS = Path("crates/dsp/src/body.rs")
JS = Path("tools/bodyfit/out/body_modes.json")
BEGIN, END = "// BEGIN GENERATED MODES", "// END GENERATED MODES"
CHECK_F = [float(round(f, 2)) for f in 31.5 * 2 ** (np.arange(0, 45) / 6)]  # 31.5 Hz - 5 kHz


def table(modes) -> str:
    rows = [f"    ({m['freq_hz']!r}, {m['q']!r}, {m['gain']!r})," for m in modes]
    return "\n".join([BEGIN, f"const MODES: [(f64, f64, f64); {len(modes)}] = [", *rows, "];", END])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", type=Path, default=JS)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    d = json.loads(a.json.read_text())
    src = RS.read_text()
    i, j = src.index(BEGIN), src.index(END) + len(END)
    new = src[:i] + table(d["modes"]) + src[j:]
    if a.check:
        ok = new == src
        print("body.rs is", "up to date" if ok else "OUT OF DATE")
        return 0 if ok else 1
    # The bank as body.rs runs it: modes only (no direct path, no output low-pass).
    spec = bodyrs.BodySpec(modes=[(m["freq_hz"], m["q"], m["gain"]) for m in d["modes"]])
    h = bodyrs.response(spec, 48000.0, np.array(CHECK_F))
    d["direct_gain_used"] = 0.0
    d["check_48k"] = [
        [f, round(float(20 * np.log10(abs(x))), 3)] for f, x in zip(CHECK_F, h, strict=True)
    ]
    a.json.write_text(json.dumps(d, indent=1) + "\n")
    RS.write_text(new)
    print(f"wrote {len(d['modes'])} modes into {RS} and check_48k into {a.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
