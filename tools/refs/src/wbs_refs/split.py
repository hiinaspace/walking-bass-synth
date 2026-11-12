"""Split the Iowa multi-note recordings into one file per note, by onset."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

HOP_S = 0.005


def find_onsets(
    x: np.ndarray,
    sr: int,
    rise_db: float = 4.0,
    refractory_s: float = 1.2,
    above_floor_db: float = 12.0,
) -> list[int]:
    """Sample indices of plucks: a 5 ms RMS frame that is `rise_db` above the loudest frame
    in the preceding 100 ms and `above_floor_db` above the file's noise floor (10th percentile
    of the non-silent frames)."""
    hop = max(1, int(HOP_S * sr))
    n = len(x) // hop
    env = np.sqrt((x[: n * hop].reshape(n, hop) ** 2).mean(axis=1))
    db = 20 * np.log10(env + 1e-7)
    back = int(0.1 / HOP_S)
    live = db[db > -100]
    floor = float(np.percentile(live, 10)) if live.size else 0.0
    onsets: list[int] = []
    last = -(10**9)
    for i in range(back, n):
        if db[i] < floor + above_floor_db:
            continue
        prev = db[i - back : i].max()
        if db[i] - prev >= rise_db and i * hop - last >= refractory_s * sr:
            # walk to the local peak within 30 ms, then back to where the rise began
            j = i
            while j > 0 and db[j - 1] > db[j] - 3 and db[j - 1] < db[j]:
                j -= 1
            onsets.append(j * hop)
            last = i * hop
    return onsets


def split_file(src: Path, out_dir: Path, stem: str, pre_s: float = 0.02, max_s: float = 8.0):
    """Write one WAV per detected note. Returns [(path, start_sample, n_samples)]."""
    x, sr = sf.read(src, dtype="float64", always_2d=True)
    mono = x.mean(axis=1)
    ons = find_onsets(mono, sr)
    out_dir.mkdir(parents=True, exist_ok=True)
    res = []
    for k, o in enumerate(ons):
        a = max(0, o - int(pre_s * sr))
        b = ons[k + 1] - int(pre_s * sr) if k + 1 < len(ons) else len(x)
        b = min(b, a + int(max_s * sr))
        path = out_dir / f"{stem}.n{k + 1:02d}.wav"
        sf.write(path, x[a:b], sr, subtype="PCM_24")
        res.append((path, a, b - a))
    return res
