"""Synthetic demo: three decaying plucked tones with different brightness and levels."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import soundfile as sf

from .build import SR, build

LINE = [41.2, 49.0, 55.0, 61.7, 65.4, 61.7, 55.0, 49.0]  # a little walking figure


def pluck(freq: float, dur: float, bright: float, decay: float) -> np.ndarray:
    t = np.arange(int(dur * SR)) * (1.0 / SR)
    y = np.zeros_like(t)
    for h in range(1, 40):
        if freq * h > 6000:
            break
        amp = (1.0 / h) * bright ** (h - 1)
        y += amp * np.sin(2 * np.pi * freq * h * t) * np.exp(-t * decay * (1 + 0.15 * h))
    y *= np.minimum(1.0, t / 0.003)
    return y


def line(bright: float, decay: float, step: float = 0.5, n_notes: int = 8) -> np.ndarray:
    out = np.zeros(int((step * n_notes + 1.0) * SR))
    for i, f in enumerate(LINE[:n_notes]):
        y = pluck(f, 1.4, bright, decay)
        a = int(i * step * SR)
        out[a : a + len(y)] += y[: len(out) - a]
    return out / np.max(np.abs(out))


def make_demo(out: Path) -> Path:
    src = out.parent / "demo_src"
    src.mkdir(parents=True, exist_ok=True)
    clips = {
        "ref": (line(0.80, 1.6) * 10 ** (-12 / 20)).astype(np.float32),
        "r1": (line(0.55, 2.4) * 10 ** (-24 / 20)).astype(np.float32),
        "r2": (line(0.92, 1.2) * 10 ** (-6 / 20)).astype(np.float32),
    }
    for k, v in clips.items():
        sf.write(str(src / f"{k}.wav"), v, SR, subtype="FLOAT")
    # second set: stereo, 44.1 kHz, mismatched lengths
    for k, (b, d, n) in {"ref": (0.8, 1.6, 8), "r1": (0.6, 2.0, 6)}.items():  # lengths differ
        mono = line(b, d, 0.4, n)
        st = np.stack([mono, np.roll(mono, 20)], axis=1)
        sf.write(str(src / f"b_{k}.wav"), (st * 0.2).astype(np.float32), SR, subtype="FLOAT")
    manifest = {
        "title": "Demo: synthetic plucks",
        "target_lufs": -20,
        "sets": [
            {
                "id": "line",
                "title": "Walking figure",
                "note": "Which one decays most naturally? (Synthetic tones, mismatched levels.)",
                "clips": [
                    {"label": "reference", "path": "ref.wav", "role": "ref"},
                    {"label": "synth r1", "path": "r1.wav", "role": "candidate"},
                    {"label": "synth r2", "path": "r2.wav", "role": "candidate"},
                ],
            },
            {
                "id": "short",
                "title": "Stereo, different lengths",
                "note": "Tests padding and stereo preservation.",
                "clips": [
                    {"label": "reference", "path": "b_ref.wav", "role": "ref"},
                    {"label": "synth r1", "path": "b_r1.wav", "role": "candidate"},
                ],
            },
        ],
    }
    mpath = src / "manifest.json"
    mpath.write_text(json.dumps(manifest, indent=2))
    build(mpath, out)
    return out
