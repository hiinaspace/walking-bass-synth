"""Check the pitch of every trusted real note against the harmonic comb, and re-pitch or drop.

    systemd-run --user --scope -q -p MemoryMax=5G -p MemorySwapMax=512M -- \
        uv run --project tools/refgap python -m refgap.pitchfix

The inventory pitch (`f0_midi`) comes from a time-domain detector that picks a sub-octave or a
wrong partial on some notes: 16 trusted Iowa notes were labelled outside their file's note range
(a C#4 read as MIDI 37, an open E1 read as 40, ...). Each note gets a comb score: the share of
30-1500 Hz spectral energy (0.1-1.1 s after the onset) within a narrow band of the harmonics of a
candidate f0 (tuned within +-40 cents).

- Inventory pitch outside the note range of the parent file (range from the file name): the
  label pitch is the only candidate, and it must score at least 0.85 or the note is dropped.
  (A sub-octave comb contains the true comb, so scores cannot arbitrate between those two.)
- Inventory and label pitch differ but are both in range: the higher score wins, and must reach
  0.85, or the note is dropped.
- They agree: kept. Notes that are not "trusted" but are used at their label pitch must score
  at least 0.6 there, or are dropped.

A clean genuine note scores 0.9 or more; a reverberant or inharmonic one 0.6 to 0.8; a wrong
pitch 0.1 to 0.5. Output cache/refgap/pitchfix.json: path -> {midi, f0, score, action}.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import soundfile as sf

from refgap import gap_measure as M

ROOT = Path("cache/refs")
OUT = Path("cache/refgap/pitchfix.json")
MIN_SCORE = 0.6  # a note used at its label pitch with no competing pitch
MIN_CONTESTED = 0.85  # inventory and label disagree: the winner must be a clear fit


def comb_score(x: np.ndarray, fs: int, f0: float) -> tuple[float, float]:
    """(share of 30-1500 Hz energy on harmonics, tuned f0). Half-width 1.5 Hz + 0.1 % of f."""
    nfft = 1 << 18
    pw = np.abs(np.fft.rfft(x * np.hanning(len(x)), nfft)) ** 2
    fq = np.fft.rfftfreq(nfft, 1 / fs)
    band = (fq >= 30) & (fq <= 1500)
    tot = pw[band].sum() + 1e-30
    best = (0.0, f0)
    for cents in range(-40, 41, 4):
        g = f0 * 2 ** (cents / 1200)
        k = np.arange(1, int(1500 / g) + 1)
        on = np.zeros(len(fq), bool)
        for kk in k:
            fc = kk * g
            on |= np.abs(fq - fc) <= 1.5 + 0.001 * fc
        sc = float(pw[band & on].sum() / tot)
        if sc > best[0]:
            best = (sc, g)
    return best


PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def label_midi(name: str) -> int:
    """'C#3' -> 49 (C-1 = 0)."""
    pc = PC[name[0]] + (1 if "#" in name else 0)
    return 12 * (int(name[-1]) + 1) + pc


def file_range(e: dict) -> tuple[int, int] | None:
    r = e.get("parent_range_label")
    if not r:
        return None
    a, b = r.split("-")
    return label_midi(a), label_midi(b)


def main() -> None:
    idx = json.load(open("tools/refs/index.json"))
    off = {s: idx["sources"][s]["label_offset_semitones"] for s in idx["sources"]}
    out = {}
    for e in idx["files"]:
        if e["articulation"] not in ("pizz", "pluck"):
            continue
        if not e["f0_trusted"]:
            # Untrusted notes that gap_real still uses at their label pitch: the label must fit.
            if e["f0_status"] not in ("single", "disputed") or not e["f0_hz"]:
                continue
            lm = e["label_midi"]
            midi = lm + off[e["source"]] if lm is not None else e["f0_midi"]
            x, fs = sf.read(ROOT / e["path"], always_2d=True)
            x = x.mean(1)
            on, _ = M.onset_robust(x, fs)
            seg = x[on + int(0.1 * fs) : on + int(1.1 * fs)]
            if len(seg) < int(0.3 * fs):
                seg = x[on + int(0.03 * fs) :]
            sc, g = comb_score(seg, fs, 440 * 2 ** ((midi - 69) / 12))
            out[e["path"]] = dict(
                midi=int(midi),
                score=sc,
                f0=g,
                action="keep" if sc >= MIN_SCORE else "drop",
                untrusted=True,
            )
            continue
        x, fs = sf.read(ROOT / e["path"], always_2d=True)
        x = x.mean(1)
        on, _ = M.onset_robust(x, fs)
        seg = x[on + int(0.1 * fs) : on + int(1.1 * fs)]
        if len(seg) < int(0.3 * fs):
            seg = x[on + int(0.03 * fs) :]
        cands = {int(e["f0_midi"])}
        if e.get("label_midi") is not None and e["source"] == "iowa":
            cands.add(int(e["label_midi"]))
        sc = {}
        for m in cands:
            sc[m] = comb_score(seg, fs, 440 * 2 ** ((m - 69) / 12))
        best = max(sc, key=lambda m: sc[m][0])
        inv = int(e["f0_midi"])
        rng = file_range(e) if e["source"] == "iowa" else None
        if rng and not rng[0] <= inv <= rng[1]:
            # The detector fired outside the file's own note range (a sub-octave or a wrong
            # partial): a sub-octave comb contains the true comb, so scores cannot arbitrate.
            lab = int(e["label_midi"])
            best = lab
            act = "repitch" if sc.get(lab, (0, 0))[0] >= MIN_CONTESTED else "drop"
        elif len(cands) == 1:
            act, best = "keep", inv  # inventory and label agree (or no label): nothing to decide
        elif sc[best][0] < MIN_CONTESTED:
            act = "drop"
        elif best == inv:
            act = "keep"
        else:
            act = "repitch"
        out[e["path"]] = dict(
            midi=best,
            inv_midi=inv,
            label_midi=e.get("label_midi"),
            score=sc[best][0],
            inv_score=sc[inv][0],
            f0=sc[best][1],
            scores={str(m): v[0] for m, v in sc.items()},
            action=act,
        )
    OUT.write_text(json.dumps(out, indent=0))
    acts = {}
    for v in out.values():
        acts[v["action"]] = acts.get(v["action"], 0) + 1
    print(acts)
    for p, v in out.items():
        if v["action"] != "keep":
            print(p.split("/")[-1], v)


if __name__ == "__main__":
    main()
