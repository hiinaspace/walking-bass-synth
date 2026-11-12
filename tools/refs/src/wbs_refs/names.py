"""Note-name parsing. Octave convention: C4 = MIDI 60 (scientific pitch)."""

from __future__ import annotations

import re

PC = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def parse_note(s: str) -> int:
    m = re.fullmatch(r"([a-gA-G])([#b]?)(-?\d+)", s)
    if not m:
        raise ValueError(f"bad note name {s!r}")
    pc = PC[m.group(1).lower()] + {"#": 1, "b": -1, "": 0}[m.group(2)]
    return 12 * (int(m.group(3)) + 1) + pc


def note_name(midi: int) -> str:
    return f"{NAMES[midi % 12]}{midi // 12 - 1}"
