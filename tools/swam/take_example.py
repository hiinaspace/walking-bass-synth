# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "scipy", "soundfile", "matplotlib", "pyloudnorm", "mido"]
# ///
"""Plot what a rendered instrument's pitch does around one overlapping pair in a take.

    uv run tools/swam/take_example.py TAKE.mid RENDER.wav T0 T1 OUT.png

Prints the note events in [T0, T1] and draws f0 (semitones, written scale) over the notes.
"""

from __future__ import annotations

import sys
from pathlib import Path

import mido
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import legato as L


def note_spans(mid: Path, t0: float, t1: float):
    m = mido.MidiFile(mid)
    t, tempo, on = 0.0, 500000, {}
    spans = []
    for msg in mido.merge_tracks(m.tracks):
        t += mido.tick2second(msg.time, m.ticks_per_beat, tempo)
        if msg.type == "set_tempo":
            tempo = msg.tempo
        elif msg.type == "note_on" and msg.velocity:
            on[msg.note] = (t, msg.velocity)
        elif msg.type in ("note_off", "note_on") and msg.note in on:
            a, v = on.pop(msg.note)
            if a < t1 and t > t0:
                spans.append(
                    (msg.note, a, t, v, msg.velocity if msg.type == "note_off" else 0)
                )
    return spans


def main() -> int:
    mid, wav, t0, t1, out = (
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        *map(float, sys.argv[3:5]),
        sys.argv[5],
    )
    spans = note_spans(mid, t0, t1)
    for n, a, b, v, rv in sorted(spans, key=lambda s: s[1]):
        print(
            f"note {n:3d}  on {a:8.3f}  off {b:8.3f}  vel {v:3d}  release vel {rv:3d}"
        )
    x, sr = L.load_mono(wav)
    seg = x[int(t0 * sr) : int(t1 * sr)]
    tr = L.track_f0(seg, sr, hop_s=0.005)
    t = tr.t + t0
    p = np.where(
        np.isnan(tr.f0), np.nan, L.st_of(np.where(np.isnan(tr.f0), 1.0, tr.f0))
    )
    for tt, pp, lv in zip(t[::4], p[::4], tr.level_db[::4], strict=False):
        print(f"{tt:7.3f} pitch {pp:6.2f} level {lv:6.1f} dB")
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(11, 4))
    ax.plot(t, p, ".", ms=3, label="f0 of the render (written semitones)")
    for n, a, b, v, _rv in spans:
        ax.hlines(n, a, b, color="C1", lw=4, alpha=0.5)
        ax.text(max(a, t0 + 0.01), n + 0.15, f"{n} v{v}", fontsize=8)
    ax.set_xlim(t0, t1)
    ax.set_ylim(min(s[0] for s in spans) - 2, max(s[0] for s in spans) + 2)
    ax.grid(alpha=0.3)
    ax.legend(loc="upper right")
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    return 0


if __name__ == "__main__":
    sys.exit(main())
