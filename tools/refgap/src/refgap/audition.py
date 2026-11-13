"""Audition clips of the fingerboard-interference control (SWAM, pizzicato, reverb off).

    uv run --project tools/refgap python -m refgap.audition
Writes cache/swamprobe/audition/{interference-0,interference-default,interference-max}/
note_kKK_vVV.wav, 2.5 s each. One gain per clip, shared by the three versions: the default
version is set to -20 LUFS, then all three are scaled down together if any peak passes -1 dBFS.
So loudness differences between settings are real (the listening page matches them again).
"""

from __future__ import annotations

import numpy as np
import pyloudnorm as pyln
import soundfile as sf

from refgap import measure as M
from refgap.render import CACHE
from refgap.run_renders import AUD

OUT = CACHE / "audition"
DUR = 2.5
NAMES = {
    "interference-0": "aud_0",
    "interference-default": "aud_default",
    "interference-max": "aud_max",
}


def cut(x: np.ndarray, notes: list, i: int) -> np.ndarray:
    t = notes[i][2]
    a = int((t - 0.02) * M.FS)
    seg = x[a : a + int(DUR * M.FS)].copy()
    n = int(0.03 * M.FS)
    seg[-n:] *= np.linspace(1, 0, n)
    return seg


def main() -> None:
    meter = pyln.Meter(M.FS)
    data = {}
    for folder, tag in NAMES.items():
        x, notes = M.load(tag)
        data[folder] = [cut(x, notes, i) for i in range(len(notes))]
    for i, (key, vel) in enumerate(AUD):
        ref = data["interference-default"][i]
        gain = 10 ** ((-20.0 - meter.integrated_loudness(ref)) / 20)
        peak = max(np.abs(data[f][i]).max() for f in NAMES) * gain
        if peak > 10 ** (-1 / 20):
            gain *= 10 ** (-1 / 20) / peak
        for folder in NAMES:
            d = OUT / folder
            d.mkdir(parents=True, exist_ok=True)
            sf.write(d / f"note_k{key}_v{vel}.wav", data[folder][i] * gain, M.FS, subtype="PCM_24")
        lu = [meter.integrated_loudness(data[f][i] * gain) for f in NAMES]
        pk = [20 * np.log10(np.abs(data[f][i] * gain).max()) for f in NAMES]
        print(
            f"k{key} v{vel}: LUFS {[round(float(v), 1) for v in lu]} "
            f"peak dBFS {[round(float(v), 1) for v in pk]}"
        )


if __name__ == "__main__":
    main()
