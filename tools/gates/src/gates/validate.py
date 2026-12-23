"""Known-answer checks: what each number reads on notes built to have, or not have, the fault.

uv run --project tools/gates python -m gates.validate
"""

from __future__ import annotations

import numpy as np

from gates.measure import measure

FS = 44100


def note(f0, beat_db=0.0, beat_hz=2.0, rebright=False, knee=False, snr=None, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(int(2.5 * FS)) / FS
    x = np.zeros(len(t))
    for k in range(1, 26):
        f = k * f0 * np.sqrt(1 + 1e-4 * k * k)
        if f > 3000:
            break
        r = (6 + 2.5 * k) / 8.686
        a = np.exp(-r * t)
        if knee:
            a = 0.8 * np.exp(-3 * r * t) + 0.2 * np.exp(-0.5 * r * t)
        if beat_db:
            d = 10 ** (beat_db / 20) - 1
            d = d / (d + 2)
            a = a * (1 + d * np.cos(2 * np.pi * beat_hz * t + rng.uniform(0, 6.3))) / (1 + d)
        if rebright and k > 4:
            a = a * (0.3 + 1.2 * (1 - np.exp(-t / 0.08)))
        x += a / k * np.sin(2 * np.pi * f * t + rng.uniform(0, 6.3))
    x *= 1 - np.exp(-t / 0.002)
    x = np.concatenate([np.zeros(int(0.03 * FS)), x])
    nz = None
    if snr is not None:
        s = np.sqrt(np.mean(x[: FS // 2] ** 2)) * 10 ** (-snr / 20)
        x = x + s * rng.standard_normal(len(x))
        nz = s * rng.standard_normal(FS // 2)
    return x, nz


def main() -> None:
    cases = {
        "clean": {},
        "noise 40 dB": dict(snr=40),
        "noise 30 dB": dict(snr=30),
        "noise 20 dB": dict(snr=20),
        "knee": dict(knee=True),
        "knee, noise 30": dict(knee=True, snr=30),
        "beat 6 dB 2 Hz": dict(beat_db=6),
        "beat 6 dB 5 Hz": dict(beat_db=6, beat_hz=5),
        "beat 6 dB 1 Hz": dict(beat_db=6, beat_hz=1),
        "rebright": dict(rebright=True),
        "rebright, noise 30": dict(rebright=True, snr=30),
    }
    print(f"{'case':20s} {'f0':>5s} late_br ripple  dec_lo  dec_hi")
    for name, kw in cases.items():
        for f0 in (41.2, 69.3, 110.0):
            x, nz = note(f0, **kw)
            r = measure(x, FS, f0, nz)
            print(
                f"{name:20s} {f0:5.0f} {r['late_bright_db']:7.1f} {r['ripple_db']:6.2f} "
                f"{r['decay_lo']:7.1f} {r['decay_hi']:7.1f}"
            )


if __name__ == "__main__":
    main()
