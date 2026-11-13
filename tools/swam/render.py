# /// script
# requires-python = "==3.12.*"
# dependencies = ["dawdreamer", "mido", "numpy", "soundfile"]
# ///
"""Render a MIDI file through SWAM Double Bass 3 (Windows VST2 via yabridge), headless.

SWAM is the owner's reference for how this synth should sound and respond.
Output is commercial-instrument audio: write it under cache/ only, never commit it.

    WINEDEBUG=-all uv run tools/swam/render.py in.mid cache/refs/swam/out.wav

Facts measured with wine 10.0 and yabridge 5.1.0:
- The first render after loading is silent until SWAM has seen an expression CC (CC11).
  A short throwaway render with CC11 and one note is done first; later renders then work.
- SWAM sounds one octave below the MIDI note (note 40 = E1, 41.2 Hz). This synth's corpus
  and its default transpose (-12) use the same convention, so --shift defaults to 0. Use
  --shift 12 only for MIDI written at sounding pitch (note 28 = E1).
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path

import dawdreamer as daw
import mido
import numpy as np
import soundfile as sf

PLUGIN = Path.home() / ".vst/yabridge/SWAM/Strings/SWAM Double Bass 3.so"
LEAD_IN_S = 0.5  # time for the expression CC to land before the first note

# Parameter indices (SWAM Double Bass 3.0.1, VST2).
P_EXPRESSION = 0
P_PLAY_MODE = 7  # 0 bow, 0.5 pizzicato, 1.0 col legno
P_EARLY_REFLECTIONS = 41
P_REVERB_MIX = 42


def prepared_midi(src: Path, shift: int, expression: int) -> tuple[Path, float]:
    """Flatten to one track in absolute seconds, shift notes, add lead-in and CC11."""
    mid = mido.MidiFile(src)
    events: list[tuple[float, mido.Message]] = []
    t = 0.0
    for msg in mid:  # iterating a MidiFile yields delta times in seconds
        t += msg.time
        if msg.is_meta:
            continue
        if msg.type in ("note_on", "note_off"):
            note = msg.note + shift
            if not 0 <= note <= 127:
                continue
            msg = msg.copy(note=note)
        events.append((t + LEAD_IN_S, msg))
    length = t + LEAD_IN_S
    out = mido.MidiFile(ticks_per_beat=480)
    track = mido.MidiTrack()
    out.tracks.append(track)
    track.append(mido.MetaMessage("set_tempo", tempo=500000, time=0))  # 960 ticks/s
    track.append(mido.Message("control_change", control=11, value=expression, time=0))
    last = 0
    for at, msg in sorted(events, key=lambda e: e[0]):
        tick = round(at * 960)
        track.append(msg.copy(time=max(0, tick - last)))
        last = max(last, tick)
    tmp = Path(tempfile.mkstemp(suffix=".mid")[1])
    out.save(tmp)
    return tmp, length


def warm_up(engine: daw.RenderEngine, swam, expression: int) -> None:
    mid = mido.MidiFile(ticks_per_beat=480)
    track = mido.MidiTrack()
    mid.tracks.append(track)
    track.append(mido.MetaMessage("set_tempo", tempo=500000, time=0))
    track.append(mido.Message("control_change", control=11, value=expression, time=10))
    track.append(mido.Message("note_on", note=52, velocity=60, time=230))
    track.append(mido.Message("note_off", note=52, velocity=127, time=240))
    tmp = Path(tempfile.mkstemp(suffix=".mid")[1])
    mid.save(tmp)
    swam.load_midi(str(tmp), beats=False)
    engine.render(1.0)
    swam.clear_midi()
    engine.render(3.0)  # let it ring out
    tmp.unlink()


# Factory presets, as the parameter texts they show (from the preset XML under SWAM's
# Resources/Presets/Factory; only the differences from Init that matter for dry pizzicato).
PRESETS = {
    "walking-bass": {
        24: "TORINO V3",  # Instrument (irSelected 2)
        4: 0.14,  # Bow/Pizz Position
        35: 0.40,  # Open Strings
        36: "ON",  # EQ Enabled
        38: -3.6,  # EQ Mid Gain, dB (mid frequency stays 650.5 Hz)
    }
}


def _number(text: str) -> float:
    return float(text.split()[0])


def set_by_text(swam, index: int, want: str | float) -> str:
    """Set a parameter to the normalised value whose displayed text is `want`."""
    if isinstance(want, str):
        for i in range(101):
            swam.set_parameter(index, i / 100)
            if swam.get_parameter_text(index).strip().upper() == want.upper():
                return swam.get_parameter_text(index)
        raise ValueError(f"parameter {index} never shows {want!r}")
    lo, hi = 0.0, 1.0
    for _ in range(30):
        mid = (lo + hi) / 2
        swam.set_parameter(index, mid)
        if _number(swam.get_parameter_text(index)) < want:
            lo = mid
        else:
            hi = mid
    swam.set_parameter(index, hi)
    got = swam.get_parameter_text(index)
    if abs(_number(got) - want) > 0.051:
        raise ValueError(f"parameter {index} shows {got!r}, wanted {want}")
    return got


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("midi", type=Path)
    ap.add_argument("wav", type=Path)
    ap.add_argument(
        "--shift", type=int, default=0, help="semitones added to every note"
    )
    ap.add_argument(
        "--tail", type=float, default=3.0, help="seconds rendered after the last event"
    )
    ap.add_argument(
        "--expression",
        type=int,
        default=100,
        help="CC11 value sent before the first note",
    )
    ap.add_argument(
        "--wet", action="store_true", help="keep SWAM's early reflections and reverb"
    )
    ap.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="INDEX=VALUE",
        help="set a raw SWAM parameter (0..1), repeatable",
    )
    ap.add_argument(
        "--preset",
        choices=sorted(PRESETS),
        help="apply a factory preset's settings (still dry unless --wet)",
    )
    ap.add_argument("--list-params", action="store_true")
    ap.add_argument("--sr", type=int, default=48000)
    a = ap.parse_args()

    if not PLUGIN.exists():
        print(f"SWAM not found at {PLUGIN}; run `yabridgectl sync`", file=sys.stderr)
        return 2
    engine = daw.RenderEngine(a.sr, 256)
    swam = engine.make_plugin_processor("swam", str(PLUGIN))
    engine.load_graph([(swam, [])])
    time.sleep(3)  # the Wine host finishes initialising asynchronously
    if a.list_params:
        for i in range(swam.get_plugin_parameter_size()):
            print(i, swam.get_parameter_name(i), "=", swam.get_parameter_text(i))
        return 0

    swam.set_parameter(P_PLAY_MODE, 0.5)
    if not a.wet:
        swam.set_parameter(P_EARLY_REFLECTIONS, 0.0)
        swam.set_parameter(P_REVERB_MIX, 0.0)
    if a.preset:
        for index, want in PRESETS[a.preset].items():
            got = set_by_text(swam, index, want)
            print(f"preset {a.preset}: {swam.get_parameter_name(index)} = {got}")
    for kv in a.set:
        k, v = kv.split("=")
        swam.set_parameter(int(k), float(v))

    warm_up(engine, swam, a.expression)
    tmp, length = prepared_midi(a.midi, a.shift, a.expression)
    swam.clear_midi()
    swam.load_midi(str(tmp), beats=False)
    engine.render(length + a.tail)
    audio = engine.get_audio().T[int(LEAD_IN_S * a.sr) :]
    tmp.unlink()
    peak = float(np.abs(audio).max())
    if peak == 0.0:
        print("SWAM rendered silence", file=sys.stderr)
        return 1
    a.wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(a.wav, audio, a.sr, subtype="FLOAT")
    mode = swam.get_parameter_text(P_PLAY_MODE)
    print(f"{a.wav}  {len(audio) / a.sr:.2f}s  peak {peak:.3f}  mode {mode}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
