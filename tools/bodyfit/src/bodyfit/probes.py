"""Write the probe MIDI files used to measure the reference's body and attack.

Written pitch convention as the corpus: written 40 sounds E1. Tempo 125 bpm, 480 PPQ, so one
tick is one millisecond.

    uv run --project tools/bodyfit bodyfit-probes OUTDIR
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import mido

LOW, HIGH = 40, 72


def _write(path: Path, notes: list[tuple[int, int, int, int]]) -> None:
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


def held(vels=(40, 80, 120), on_ms=3000, gap_ms=1000):
    notes, t = [], 500
    for v in vels:
        for k in range(LOW, HIGH + 1):
            notes.append((t, on_ms, k, v))
            t += on_ms + gap_ms
    return notes


def short(vels=(30, 70, 110, 127), on_ms=150, gap_ms=1350):
    notes, t = [], 500
    for k in range(LOW, HIGH + 1):
        for v in vels:
            notes.append((t, on_ms, k, v))
            t += on_ms + gap_ms
    return notes


def repeat(keys=(45, 52, 57), n=6, on_ms=2500, gap_ms=1000):
    notes, t = [], 500
    for k in keys:
        for _ in range(n):
            notes.append((t, on_ms, k, 80))
            t += on_ms + gap_ms
    return notes


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "cache/bodyfit/midi")
    out.mkdir(parents=True, exist_ok=True)
    meta = {}
    for name, notes in [("held", held()), ("short", short()), ("repeat", repeat())]:
        _write(out / f"{name}.mid", notes)
        meta[name] = notes
        print(out / f"{name}.mid", len(notes), "notes", notes[-1][0] / 1000 + 4, "s")
    (out / "probes.json").write_text(json.dumps(meta))
    return 0


if __name__ == "__main__":
    sys.exit(main())
