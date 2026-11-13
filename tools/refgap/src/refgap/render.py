"""Make probe MIDI files and render them through tools/swam/render.py.

A render is a list of notes (key, velocity, onset s) in one MIDI file, plus raw SWAM parameter
settings. Renders are cached by tag under cache/swamprobe/wav/. SWAM is only ever run through
tools/swam/render.py, under flock, inside a memory cap.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import mido

ROOT = Path(__file__).resolve().parents[4]
CACHE = ROOT / "cache" / "swamprobe"
WAV = CACHE / "wav"
MIDI = CACHE / "midi"
HOLD_S = 2.0
SPACING_S = 3.5

# SWAM Double Bass 3 parameter indices (names from --list-params).
P_POS = 4
P_BOW_NOISE = 27
P_PIZZ_TONE = 28
P_STRING_RES = 34
P_OPEN_STR = 35
P_RANDOM_FINGER = 100
P_FB_INTERF = 104


def write_midi(tag: str, notes: list[tuple[int, int, float]], hold: float = HOLD_S) -> Path:
    MIDI.mkdir(parents=True, exist_ok=True)
    mid = mido.MidiFile(ticks_per_beat=480)
    tr = mido.MidiTrack()
    mid.tracks.append(tr)
    tr.append(mido.MetaMessage("set_tempo", tempo=500000, time=0))
    ev: list[tuple[float, int, mido.Message]] = []
    for key, vel, t in notes:
        ev.append((t, 1, mido.Message("note_on", note=key, velocity=vel)))
        ev.append((t + hold, 0, mido.Message("note_off", note=key, velocity=64)))
    last = 0
    for t, _, msg in sorted(ev, key=lambda e: (e[0], e[1])):
        tick = round(t * 960)
        tr.append(msg.copy(time=max(0, tick - last)))
        last = max(last, tick)
    path = MIDI / f"{tag}.mid"
    mid.save(path)
    path.with_suffix(".json").write_text(json.dumps(notes))
    return path


def schedule(pairs: list[tuple[int, int]], spacing: float = SPACING_S, t0: float = 0.3):
    return [(k, v, t0 + i * spacing) for i, (k, v) in enumerate(pairs)]


def render(
    tag: str,
    notes,
    settings: dict[int, float] | None = None,
    tail: float = 2.5,
    force: bool = False,
) -> Path:
    """Render notes with SWAM parameter settings; skip if the wav exists."""
    out = WAV / f"{tag}.wav"
    if out.exists() and not force:
        return out
    WAV.mkdir(parents=True, exist_ok=True)
    mid = write_midi(tag, notes)
    args = ["uv", "run", "tools/swam/render.py", str(mid), str(out), "--tail", str(tail)]
    for k, v in (settings or {}).items():
        args += ["--set", f"{k}={v}"]
    cmd = [
        "flock",
        "/tmp/swam-render.lock",
        "systemd-run",
        "--user",
        "--scope",
        "-q",
        "-p",
        "MemoryMax=5G",
        "-p",
        "MemorySwapMax=512M",
        "--",
        "env",
        "WINEDEBUG=-all",
        *args,
    ]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError(f"render {tag} failed: {r.stderr[-400:]}")
    return out
