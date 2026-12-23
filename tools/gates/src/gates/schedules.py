"""Write the MIDI schedules every synth is rendered through (tools/gates/midi/).

    uv run --project tools/gates python -m gates.schedules

`ring`: each open string and the three semitones above it, two velocities, held 4 s.
`sweep`: four keys at 16 velocities, held 2 s. Keys are written pitch (40 = open E1).
"""

from __future__ import annotations

import json
from pathlib import Path

import mido

MIDI = Path(__file__).resolve().parents[2] / "midi"
OPEN = [40, 45, 50, 55]


def write(tag: str, pairs: list[tuple[int, int]], hold: float, spacing: float) -> None:
    MIDI.mkdir(exist_ok=True)
    notes = [(k, v, 0.3 + i * spacing) for i, (k, v) in enumerate(pairs)]
    mid = mido.MidiFile(ticks_per_beat=480)
    tr = mido.MidiTrack()
    mid.tracks.append(tr)
    ev = []
    for k, v, t in notes:
        ev.append((t, 1, mido.Message("note_on", note=k, velocity=v)))
        ev.append((t + hold, 0, mido.Message("note_off", note=k, velocity=64)))
    last = 0
    for t, _, m in sorted(ev, key=lambda e: (e[0], e[1])):
        tick = round(t * 960)
        tr.append(m.copy(time=tick - last))
        last = tick
    mid.save(MIDI / f"{tag}.mid")
    (MIDI / f"{tag}.json").write_text(json.dumps({"hold": hold, "notes": notes}))


def main() -> None:
    write("ring", [(k + d, v) for v in (75, 110) for k in OPEN for d in range(4)], 4.0, 6.0)
    # Named strings, 0-12 semitones up each: `render --notes`. The interpreter plays MIDI 45, 50
    # and 55 stopped on the string below, so MIDI cannot ask for an open A, D or G.
    for v in (45, 80, 115):
        rows = [f"{0.3 + 2.0 * i:.3f} {i // 13} {i % 13} {v} 1.7" for i in range(4 * 13)]
        (MIDI / f"notes{v}.txt").write_text("\n".join(rows) + "\n")
    write("sweep", [(k, v) for k in (40, 43, 49, 57) for v in range(22, 128, 7)], 2.0, 3.0)


if __name__ == "__main__":
    main()
