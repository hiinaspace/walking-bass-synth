"""Write the onset probe MIDI (written 40 = E1; 125 bpm at 480 PPQ, so one tick is 1 ms).

    uv run --project tools/attack python -m attack.probes cache/attack/midi

grid:   written 40, 43, ..., 70 at velocities 30, 60, 90, 120, held 1.5 s, 1 s apart.
repeat: written 40, 52, 64 at velocity 90 and 52 at velocity 30, six identical plucks each.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import mido

KEYS = list(range(40, 71, 3))
VELS = [30, 60, 90, 120]


def write(path: Path, notes: list[tuple[int, int, int, int]]) -> None:
    """notes: (start_ms, length_ms, key, velocity)."""
    ev: list[tuple[int, int, mido.Message]] = []
    for start, length, key, vel in notes:
        ev.append((start, 1, mido.Message("note_on", note=key, velocity=vel)))
        ev.append((start + length, 0, mido.Message("note_off", note=key, velocity=64)))
    ev.sort(key=lambda e: (e[0], e[1]))
    mid = mido.MidiFile(ticks_per_beat=480)
    tr = mido.MidiTrack()
    mid.tracks.append(tr)
    tr.append(mido.MetaMessage("set_tempo", tempo=480000, time=0))
    last = 0
    for t, _, msg in ev:
        tr.append(msg.copy(time=t - last))
        last = t
    tr.append(mido.MetaMessage("end_of_track", time=1000))
    mid.save(path)


def grid(on_ms=1500, gap_ms=1000):
    notes, t = [], 500
    for v in VELS:
        for k in KEYS:
            notes.append((t, on_ms, k, v))
            t += on_ms + gap_ms
    return notes


def repeat(on_ms=1500, gap_ms=1000):
    notes, t = [], 500
    for k, v in ((40, 90), (52, 90), (64, 90), (52, 30)):
        for _ in range(6):
            notes.append((t, on_ms, k, v))
            t += on_ms + gap_ms
    return notes


def main() -> int:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    sets = {"grid": grid(), "repeat": repeat()}
    for name, notes in sets.items():
        write(out / f"{name}.mid", notes)
    (out / "probes.json").write_text(json.dumps(sets))
    return 0


if __name__ == "__main__":
    sys.exit(main())
