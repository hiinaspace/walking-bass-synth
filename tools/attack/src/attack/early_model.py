"""`early` table for the FD model under a mechanism config (JSON string), on the held keys.

uv run --project tools/attack python -m attack.early_model OUT.npz '{"kind": "release"}'
"""

from __future__ import annotations

import json
import sys

import numpy as np

from attack import early, synth


def main() -> int:
    out = sys.argv[1]
    cfg = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    rows = []
    for vel in (40, 80, 120):
        for key in range(55, 73):
            x = synth.render(key, vel, cfg, dur=0.4)
            rows += early.rows_for(x, synth.FS, key, vel)
    np.savez(out, rows=np.array(rows))
    print(len(rows), "rows ->", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
