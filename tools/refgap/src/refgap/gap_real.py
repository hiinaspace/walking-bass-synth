"""Measure every usable isolated pizzicato note in the real sets (Iowa, VSCO-2 CE, Karoryfer
Sneakybass 'pluck') and write one JSON line per note.

    systemd-run --user --scope -q -p MemoryMax=5G -p MemorySwapMax=512M -- \
        uv run --project tools/refgap python -m refgap.gap_real

Output: cache/refgap/results/real.jsonl. Resumable: notes already in the file are skipped.
Pitch: trusted notes are checked by `refgap.pitchfix` first (run it before this). Notes whose
detected pitch lies outside the note range of their parent file are re-pitched to the file-order
label if that fits the harmonic comb, else dropped.
Onset: `gap_measure.onset_robust`, which ignores the previous note's ring at the start of an
Iowa split file.
Noise floor: Iowa, the quietest 0.5 s of the parent recording (digital silence counts as no
noise); VSCO and Sneakybass, the last 0.3 s of the file (a conservative floor: it may still hold
decay). Notes shorter than 1.3 s have no floor and no knee call.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from refgap import gap_measure as M

ROOT = Path("cache/refs")
OUT = Path("cache/refgap/results/real.jsonl")
IDX = json.load(open("tools/refs/index.json"))
OPEN = {"E": 28, "A": 33, "D": 38, "G": 43}  # Iowa sul strings, sounding MIDI
FIXFILE = Path("cache/refgap/pitchfix.json")
FIX: dict = json.load(FIXFILE.open()) if FIXFILE.exists() else {}
_floor_cache: dict[str, tuple[np.ndarray | None, bool]] = {}


def mono(path: Path) -> tuple[np.ndarray, int]:
    x, fs = sf.read(path, always_2d=True)
    return x.mean(1), fs


def parent_floor(parent: str) -> tuple[np.ndarray | None, bool]:
    """(quietest non-silent 0.5 s of the parent, gated). A parent with any all-zero 0.5 s window
    has been noise-gated: its floor is the quietest window that is not zero, which may be a
    gate fade rather than room noise, so it is a lower bound and the note is flagged `gated`."""
    if parent in _floor_cache:
        return _floor_cache[parent]
    x, fs = mono(ROOT / parent)
    n = int(0.5 * fs)
    best, seg, gated = None, None, False
    for a in range(0, len(x) - n, n // 2):
        r = float(np.sqrt(np.mean(x[a : a + n] ** 2)))
        if r < 1e-6:
            gated = True
            continue
        if best is None or r < best:
            best, seg = r, x[a : a + n].copy()
    if seg is None:
        seg = np.zeros(n)
    _floor_cache.clear()
    _floor_cache[parent] = (seg, gated)
    return seg, gated


def entries():
    off = {s: IDX["sources"][s]["label_offset_semitones"] for s in IDX["sources"]}
    for e in IDX["files"]:
        if e["articulation"] not in ("pizz", "pluck"):
            continue
        if e["f0_trusted"]:
            fx = FIX.get(e["path"])
            if fx and fx["action"] == "drop":
                continue
            f0 = fx["f0"] if fx and fx["action"] == "repitch" else e["f0_hz"]
            midi = fx["midi"] if fx else e["f0_midi"]
        elif e["f0_status"] in ("single", "disputed") and e["f0_hz"]:
            lm = e["label_midi"]
            midi = lm + off[e["source"]] if lm is not None else e["f0_midi"]
            f0 = 440 * 2 ** ((midi - 69) / 12)
            fx = FIX.get(e["path"])
            if fx and fx["action"] == "drop":
                continue
        else:
            continue
        yield e, f0, midi


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if OUT.exists():
        done = {json.loads(line)["path"] for line in OUT.open()}
    todo = sorted(
        (t for t in entries() if t[0]["path"] not in done), key=lambda t: t[0].get("parent") or ""
    )
    print(f"{len(todo)} notes to do, {len(done)} done", file=sys.stderr)
    t0 = time.time()
    with OUT.open("a") as fh:
        for i, (e, f0, midi) in enumerate(todo):
            x, fs = mono(ROOT / e["path"])
            floor_x = None
            gated = False
            if e["source"] == "iowa":
                floor_x, gated = parent_floor(e["parent"])
            elif len(x) >= 1.3 * fs:
                floor_x = x[-int(0.3 * fs) :]
                x = x[: -int(0.3 * fs)]
            meta = dict(
                path=e["path"],
                src=e["source"],
                layer=e.get("layer"),
                string=e.get("string"),
                midi=int(midi),
                f0_nom=f0,
                rr=e.get("rr"),
                fs=fs,
                dur=len(x) / fs,
                trusted=bool(e["f0_trusted"]),
                gated=gated,
                parent=e.get("parent"),
                note_idx=int(e["path"].split(".n")[-1][:2]) if ".n" in e["path"] else None,
                pitch_action=FIX.get(e["path"], {}).get("action"),
            )
            if e["source"] == "iowa" and e.get("string") in OPEN:
                meta["open"] = int(midi) == OPEN[e["string"]]
            try:
                r = M.analyse(x, fs, f0, floor_x)
                r["floor_known"] = floor_x is not None
            except Exception as ex:  # keep going, record the failure
                r = dict(error=repr(ex))
            fh.write(json.dumps({**meta, **r}) + "\n")
            fh.flush()
            if i % 25 == 0:
                print(f"{i}/{len(todo)} {time.time() - t0:.0f}s", file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
