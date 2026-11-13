"""Render matched notes through SWAM and this synth, then measure them with gap_measure.

    uv run --project tools/refgap python -m refgap.gap_synth render   # SWAM (flock) + ours
    uv run --project tools/refgap python -m refgap.gap_synth measure

Notes are in the project's written convention (written key 40 sounds E1, both engines). Three
velocities (30, 75, 120). The main grid is isolated notes 3.5 s apart; the repeat grid plays the
same note five times to see whether the first-millisecond noise differs from note to note.
SWAM goes only through tools/swam/render.py under flock; ours through target/release/render.
Audio stays under cache/refgap/ (never committed).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import mido
import numpy as np
import soundfile as sf

from refgap import gap_measure as M

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "cache" / "refgap"
KEYS = [40, 42, 45, 47, 49, 50, 52, 55, 57, 60, 64, 67]
VELS = [30, 75, 120]
SPACING = 3.5
HOLD = 2.0
T0 = 0.5
REPEATS = [(45, 75), (57, 75), (40, 120)]
N_REP = 5
OPEN_WRITTEN = {40: "E", 45: "A", 50: "D", 55: "G"}


def schedule() -> dict[str, list[tuple[int, int, float]]]:
    main = [(k, v) for k in KEYS for v in VELS]
    rep = [(k, v) for k, v in REPEATS for _ in range(N_REP)]
    return {
        name: [(k, v, T0 + i * SPACING) for i, (k, v) in enumerate(pairs)]
        for name, pairs in (("main", main), ("rep", rep))
    }


def write_midi(path: Path, notes) -> None:
    mid = mido.MidiFile(ticks_per_beat=480)
    tr = mido.MidiTrack()
    mid.tracks.append(tr)
    tr.append(mido.MetaMessage("set_tempo", tempo=500000, time=0))
    ev = []
    for k, v, t in notes:
        ev.append((t, 1, mido.Message("note_on", note=k, velocity=v)))
        ev.append((t + HOLD, 0, mido.Message("note_off", note=k, velocity=64)))
    last = 0
    for t, _, msg in sorted(ev, key=lambda e: (e[0], e[1])):
        tick = round(t * 960)
        tr.append(msg.copy(time=max(0, tick - last)))
        last = max(last, tick)
    mid.save(path)


def render() -> None:
    (OUT / "synth").mkdir(parents=True, exist_ok=True)
    for name, notes in schedule().items():
        mid = OUT / "synth" / f"{name}.mid"
        write_midi(mid, notes)
        (OUT / "synth" / f"{name}.json").write_text(json.dumps(notes))
        ours = OUT / "synth" / f"ours_{name}.wav"
        if not ours.exists():
            subprocess.run(
                [
                    "systemd-run",
                    "--user",
                    "--scope",
                    "-q",
                    "-p",
                    "MemoryMax=5G",
                    "-p",
                    "MemorySwapMax=512M",
                    "--",
                    str(ROOT / "target/release/render"),
                    str(mid),
                    str(ours),
                    "--set",
                    "core=1",
                ],
                check=True,
                cwd=ROOT,
            )
        swam = OUT / "synth" / f"swam_{name}.wav"
        if not swam.exists():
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
                "uv",
                "run",
                "tools/swam/render.py",
                str(mid),
                str(swam),
                "--tail",
                "3.0",
            ]
            subprocess.run(cmd, check=True, cwd=ROOT)


def load_slices(wav: Path, notes):
    info = sf.info(wav)
    fs = info.samplerate
    for i, (k, v, t) in enumerate(notes):
        end = notes[i + 1][2] - 0.02 if i + 1 < len(notes) else t + 3.0
        a = max(0, int((t - 0.05) * fs))
        x, _ = sf.read(wav, start=a, stop=int(min(end, t + 2.4) * fs), always_2d=True)
        yield k, v, t, x.mean(1), fs


def noise_head(wav: Path) -> np.ndarray:
    x, _ = sf.read(wav, stop=int(0.3 * sf.info(wav).samplerate), always_2d=True)
    return x.mean(1)


def f0_of_written(key: int) -> float:
    return 440.0 * 2 ** ((key - 12 - 69) / 12)


def measure() -> None:
    for engine in ("swam", "ours"):
        for name in ("main", "rep"):
            notes = json.loads((OUT / "synth" / f"{name}.json").read_text())
            wav = OUT / "synth" / f"{engine}_{name}.wav"
            floor_x = noise_head(wav)
            out = OUT / "results" / f"{engine}_{name}.jsonl"
            out.parent.mkdir(parents=True, exist_ok=True)
            waves = []
            with out.open("w") as fh:
                for k, v, t, x, fs in load_slices(wav, notes):
                    r = M.analyse(x, fs, f0_of_written(k), floor_x)
                    r.update(
                        engine=engine,
                        grid=name,
                        key=k,
                        vel=v,
                        t=t,
                        fs=fs,
                        midi=k - 12,
                        open=k in OPEN_WRITTEN,
                        floor_known=True,
                    )
                    fh.write(json.dumps(r) + "\n")
                    h = M.hf_block(x, fs, M.onset_robust(x, fs)[0])
                    waves.append((k, v, h["wave_0_5"]))
            if name == "rep":
                np.save(
                    OUT / "results" / f"{engine}_rep_hfwave.npy",
                    np.array([w[2][:200] for w in waves]),
                )
            print(engine, name, "done", file=sys.stderr, flush=True)


if __name__ == "__main__":
    {"render": render, "measure": measure}[sys.argv[1]]()
