"""Reading WAV and MIDI files."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import soundfile as sf


def load_wav(path) -> tuple[np.ndarray, int]:
    """Read a WAV as float64 mono (channels averaged). Non-finite samples are kept as-is."""
    x, sr = sf.read(str(path), dtype="float64", always_2d=True)
    return x.mean(axis=1), int(sr)


@dataclass
class MidiNote:
    pitch: int
    t_on: float
    t_off: float | None
    vel_on: int
    vel_off: int


def load_midi(path, transpose: int = 0) -> list[MidiNote]:
    """Note list (seconds, tempo-aware) from a MIDI file, sorted by onset. `pitch` is the
    sounding pitch: the written note plus `transpose` semitones."""
    import mido

    mid = mido.MidiFile(str(path))
    t = 0.0
    open_notes: dict[tuple[int, int], list[MidiNote]] = {}
    notes: list[MidiNote] = []
    for msg in mid:  # iterating a MidiFile yields merged messages with delta time in seconds
        t += msg.time
        if msg.type == "note_on" and msg.velocity > 0:
            n = MidiNote(msg.note + transpose, t, None, msg.velocity, 0)
            open_notes.setdefault((msg.channel, msg.note), []).append(n)
            notes.append(n)
        elif msg.type in ("note_off", "note_on"):
            lst = open_notes.get((msg.channel, msg.note))
            if lst:
                n = lst.pop(0)
                n.t_off = t
                n.vel_off = int(getattr(msg, "velocity", 0))
    notes.sort(key=lambda n: n.t_on)
    return notes


def midi_to_hz(p: float, a4: float = 440.0) -> float:
    return a4 * 2.0 ** ((p - 69.0) / 12.0)


def hz_to_midi(f: float, a4: float = 440.0) -> float:
    return 69.0 + 12.0 * np.log2(f / a4)


def cents(f, ref):
    return 1200.0 * np.log2(np.asarray(f, dtype=float) / np.asarray(ref, dtype=float))
