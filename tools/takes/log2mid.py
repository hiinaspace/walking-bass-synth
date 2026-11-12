# /// script
# requires-python = ">=3.11"
# dependencies = ["mido"]
# ///
"""Turn a plugin MIDI log (JSONL from ~/.local/state/walking-bass-synth/) into a MIDI file.

    uv run tools/takes/log2mid.py LOG.jsonl corpus/takes/NAME.mid [--start S] [--end S]

Times come from the logged sample position, at 1 ms resolution (tempo 125 bpm, 480 PPQ).
Repeated CC values are dropped. With --start/--end the excerpt is cut at those seconds;
notes sounding at the cut are closed, and the pedal state at the start is restored.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import mido


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("log", type=Path)
    ap.add_argument("mid", type=Path)
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--end", type=float, default=float("inf"))
    a = ap.parse_args()

    rate = 48000.0
    events: list[tuple[float, mido.Message]] = []
    cc_state: dict[int, int] = {}
    cc_at_start: dict[int, int] = {}
    first = None
    for line in a.log.read_text().splitlines():
        d = json.loads(line)
        kind = d.get("type")
        if kind == "session":
            rate = float(d["sample_rate"])
            continue
        if "sample" not in d:
            continue
        t = d["sample"] / rate
        if first is None:
            first = t
        if kind == "cc":
            value = max(0, min(127, round(d["value"] * 127)))  # logged 0..1
            if cc_state.get(d["cc"]) == value:
                continue
            cc_state[d["cc"]] = value
            if t < a.start:
                cc_at_start[d["cc"]] = value
                continue
            msg = mido.Message("control_change", control=d["cc"], value=value)
        elif kind in ("note_on", "note_off"):
            vel = max(
                1 if kind == "note_on" else 0, min(127, round(d["velocity"] * 127))
            )
            msg = mido.Message(kind, note=d["key"], velocity=vel)
        else:
            continue
        if a.start <= t < a.end:
            events.append((t, msg))

    origin = a.start if a.start > 0 else max(0.0, (first or 0.0) - 0.5)
    out = mido.MidiFile(ticks_per_beat=480)
    track = mido.MidiTrack()
    out.tracks.append(track)
    track.append(mido.MetaMessage("set_tempo", tempo=480000, time=0))
    for cc, value in sorted(cc_at_start.items()):
        track.append(mido.Message("control_change", control=cc, value=value, time=0))
    last = 0
    sounding: set[int] = set()
    for t, msg in events:
        tick = max(last, round((t - origin) * 1000))
        if msg.type == "note_on":
            sounding.add(msg.note)
        elif msg.type == "note_off":
            if msg.note not in sounding:
                continue  # its note-on was before the cut
            sounding.discard(msg.note)
        track.append(msg.copy(time=tick - last))
        last = tick
    for note in sorted(sounding):
        track.append(mido.Message("note_off", note=note, velocity=64, time=0))
    a.mid.parent.mkdir(parents=True, exist_ok=True)
    out.save(a.mid)
    print(
        f"{a.mid}: {sum(m.type == 'note_on' for m in track)} notes, {last / 1000:.1f} s"
    )


if __name__ == "__main__":
    main()
