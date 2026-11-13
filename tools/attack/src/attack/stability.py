"""Adversarial drive of the tension-modulated string: does it stay finite?

    OMP_NUM_THREADS=1 uv run --project tools/attack python -m attack.stability

Keys 40 and 70, EA 5e5 N, grid margin 1.1, default soft limit (0.9 of the margin). Drives, 8 N
pulses (load 0.4 ms, release 0.5 ms) for 20 s then 5 s of silence: alternating sign every 30 ms,
same sign every 75 ms, random sign every 75 ms; also the same with the limit switched off.
Prints max |bridge force|, max relative tension rise (g - 1) and whether the run stayed finite.
"""

from __future__ import annotations

import numpy as np

from attack import fdx, synth

FS = synth.FS


def drive(n: int, every: float, sign: str, rng) -> np.ndarray:
    one, _ = fdx.profile(int(0.002 * FS), FS, 8.0, "pulse", 0.0004, 0.0005)
    prof = np.zeros(n)
    s = 1.0
    for i in range(0, int(20 * FS), int(every * FS)):
        if sign == "alt":
            s = -s
        elif sign == "rand":
            s = rng.choice([-1.0, 1.0])
        prof[i : i + len(one)] += s * one
    return prof


def main() -> int:
    rng = np.random.default_rng(1)
    n = int(25 * FS)
    for key in (40, 70):
        f0 = 440.0 * 2 ** ((key - 12 - 69) / 12)
        p = fdx.make(f0, fdx.OPEN[synth.string_for(key)], FS, T60=(4.0, 0.3), margin=1.1)
        for every, sign in ((0.03, "alt"), (0.075, "same"), (0.075, "rand")):
            for gmax in (None, 0.0):
                r = fdx.run(p, n, drive(n, every, sign, rng), 0.22, 0.02, 0.0, EA=5e5, gmax=gmax)
                f = r["F"][:, 0]
                ok = bool(np.all(np.isfinite(f)))
                g1 = np.nanmax(r["dT"]) / fdx.TENS
                tail = np.sqrt(np.mean(f[-FS:] ** 2)) if ok else float("nan")
                lim = "limit" if gmax is None else "no limit"
                print(
                    f"key {key} {sign:4s} every {every * 1e3:.0f} ms, {lim:8s}: finite {ok}, "
                    f"max|F| {np.nanmax(np.abs(f)):.3g} N, max g-1 {g1:.3f}, "
                    f"last-second rms {tail:.2g} N"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
