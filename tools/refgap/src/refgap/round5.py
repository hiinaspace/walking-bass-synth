"""Round-5 measurements: SWAM, the round-4 build and the current build on the same notes.

    uv run --project tools/refgap python -m refgap.round5 ours <label> <render-binary> [k=v ...]
    uv run --project tools/refgap python -m refgap.round5 swam
    uv run --project tools/refgap python -m refgap.round5 table <label> [<label> ...]
    uv run --project tools/refgap python -m refgap.round5 audition <r4-binary> <r5-binary> [<label>=<binary> ...]

`ours` renders the r5_notes and r5_gate40 schedules (already rendered through SWAM by
refgap.render) with the given binary on core 1, plus r5_gate40 with fbi=0 for the open-E gate,
into cache/round5/meas/<label>/, then measures each note on its own slice. Results go to
cache/round5/meas/<label>.json.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

from refgap import features as F
from refgap import gap_measure as G
from refgap import measure as M
from refgap.render import MIDI, ROOT, WAV

OUT = ROOT / "cache" / "round5" / "meas"
CAP = ["systemd-run", "--user", "--scope", "-q", "-p", "MemoryMax=5G", "-p", "MemorySwapMax=512M"]
GATE_WIN = (20, 150)


def load(wav: Path) -> np.ndarray:
    x, fs = sf.read(wav)
    assert fs == M.FS, fs
    return x.mean(axis=1) if x.ndim == 2 else x


def render(binary: str, tag: str, out: Path, sets: list[str]) -> Path:
    if out.exists():
        return out
    cmd = [*CAP, "--", binary, str(MIDI / f"{tag}.mid"), str(out), "--set", "core=1"]
    for s in sets:
        cmd += ["--set", s]
    subprocess.run(cmd, check=True, cwd=ROOT, stdout=subprocess.DEVNULL)
    return out


def centroid_peak(tr: dict) -> tuple[float, float]:
    """Time (s) and value (Hz) of the spectral-centroid maximum over the first 0.4 s."""
    t, c = tr["cent_t"], tr["cent"]
    m = t <= 0.4
    i = int(np.argmax(c[m]))
    return float(t[m][i]), float(c[m][i])


def note(seg: np.ndarray, key: int, vel: int) -> dict:
    f = F.note_features(seg, key, vel)
    tr = M.tracks(seg, key)
    hb = G.hf_block(seg, M.FS, tr["on"])
    tpk, cpk = centroid_peak(tr)
    return dict(
        key=key,
        vel=vel,
        ripple_db=f["wobble_db"],
        hi_early=f["hi_early"],
        hi_late=f["hi_late"],
        cents_20_100=f["cents_20_100"],
        burst_db=hb["prof"]["0-5ms"] - hb["prof"]["20-40ms"],
        hf_20_40=hb["prof"]["20-40ms"],
        hf_100_200=hb["prof"]["100-200ms"],
        cent=f["cent_hz"],
        cent_pk_t=tpk,
        cent_pk=cpk,
        lvl=f["lvl_100_200"],
    )


def notes_of(tag: str):
    return json.loads((MIDI / f"{tag}.json").read_text())


def gate(x_on: np.ndarray, x_off: np.ndarray, notes) -> list[dict]:
    """Level of (render - fbi 0 render) re the fbi-0 render, 20-150 ms, per velocity."""
    rows = []
    for (_k, v, sa), (_, _, sb) in zip(M.slices(x_on, notes), M.slices(x_off, notes), strict=True):
        on = M.O.onset(sb, M.FS)
        d = F.diff_levels(sa, sb, on, [GATE_WIN])[0]
        rows.append(dict(vel=v, diff_db=d[4]))
    return rows


def measure(x: np.ndarray, tag: str) -> list[dict]:
    return [note(s, k, v) for k, v, s in M.slices(x, notes_of(tag))]


def ours(label: str, binary: str, sets: list[str]) -> dict:
    d = OUT / label
    d.mkdir(parents=True, exist_ok=True)
    res = dict(label=label, sets=sets)
    w = render(binary, "r5_notes", d / "r5_notes.wav", sets)
    res["notes"] = measure(load(w), "r5_notes")
    try:
        g_on = render(binary, "r5_gate40", d / "r5_gate40.wav", sets)
        g_off = render(binary, "r5_gate40", d / "r5_gate40_fbi0.wav", [*sets, "fbi=0"])
        res["gate"] = gate(load(g_on), load(g_off), notes_of("r5_gate40"))
    except subprocess.CalledProcessError as e:  # a build without the fbi parameter
        res["gate"] = str(e)
    (OUT / f"{label}.json").write_text(json.dumps(res, indent=1))
    return res


def swam() -> dict:
    res = dict(label="swam", notes=measure(load(WAV / "r5_notes.wav"), "r5_notes"))
    on_, off_ = WAV / "b_k40.wav", WAV / "b_k40_i000.wav"
    if on_.exists() and off_.exists():
        res["gate"] = gate(load(on_), load(off_), json.loads((MIDI / "b_k40.json").read_text()))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "swam.json").write_text(json.dumps(res, indent=1))
    return res


def table(labels: list[str]) -> None:
    rs = [json.loads((OUT / f"{lab}.json").read_text()) for lab in labels]
    cols = [
        "ripple_db",
        "hi_early",
        "hi_late",
        "cents_20_100",
        "burst_db",
        "c10",
        "c50",
        "c200",
        "c400",
    ]
    for r in rs:
        for n in r["notes"]:
            for t in ("10", "50", "200", "400"):
                n["c" + t] = n["cent"][str(int(t) / 1000)]
    print("key vel  " + "  ".join(f"{c:>14s}" for c in cols))
    for i, n in enumerate(rs[0]["notes"]):
        row = []
        for c in cols:
            vals = [r["notes"][i][c] for r in rs]
            row.append("/".join(f"{v:.3g}" if v == v else "nan" for v in vals))
        print(f"{n['key']:3d} {n['vel']:3d}  " + "  ".join(f"{s:>14s}" for s in row))
    for r in rs:
        g = r.get("gate")
        if isinstance(g, list):
            print(r["label"], "gate", " ".join(f"v{x['vel']}:{x['diff_db']:.0f}" for x in g))
    # Summaries: stopped notes are keys other than 40.
    for r in rs:
        st = [n for n in r["notes"] if n["key"] != 40]
        op = [n for n in r["notes"] if n["key"] == 40]

        def med(ns, c):
            return float(np.nanmedian([n[c] for n in ns]))

        print(
            f"{r['label']}: stopped ripple {med(st, 'ripple_db'):.2f} dB, hi_early "
            f"{med(st, 'hi_early'):.0f} (open {med(op, 'hi_early'):.0f}) dB/s, hi_late "
            f"{med(st, 'hi_late'):.0f} dB/s, burst {med(r['notes'], 'burst_db'):.1f} dB, "
            f"centroid peak {1000 * med(r['notes'], 'cent_pk_t'):.0f} ms"
        )


AUD = ROOT / "cache" / "round5" / "audition"
AUD_LEN = 2.5
PHRASE_LEN = 20.0
LUFS = -20.0
PEAK_DB = -1.0


def load_multi(wav: Path) -> np.ndarray:
    x, fs = sf.read(wav, always_2d=True)
    assert fs == M.FS, fs
    return x


def match(clips: dict[str, np.ndarray]) -> tuple[dict[str, np.ndarray], float]:
    """Each clip to LUFS integrated loudness; if any then peaks above PEAK_DB, all of them
    come down together (so they stay matched). Returns the clips and the common target."""
    import pyloudnorm as pyln

    meter = pyln.Meter(M.FS)
    lufs = {k: meter.integrated_loudness(v) for k, v in clips.items()}
    out = {k: v * 10 ** ((LUFS - lufs[k]) / 20) for k, v in clips.items()}
    pk = max(20 * np.log10(np.abs(v).max()) for v in out.values())
    shift = min(0.0, PEAK_DB - pk)
    return {k: v * 10 ** (shift / 20) for k, v in out.items()}, LUFS + shift


def audition(r4_bin: str, r5_bin: str, extra: dict[str, str] | None = None) -> None:
    """2.5 s clips of every r5_notes note from SWAM, the round-4 core and this build, matched
    within a note, plus the first 20 s of take a as phrase.wav."""
    srcs = {
        "swam": WAV / "r5_notes.wav",
        "r4": OUT / "r4" / "r5_notes.wav",
        "r5": OUT / "r5" / "r5_notes.wav",
    }
    extra = extra or {}
    for lab in extra:  # variants already rendered by `ours <label> <binary>`
        srcs[lab] = OUT / lab / "r5_notes.wav"
    xs = {k: load_multi(v) for k, v in srcs.items()}
    for k in xs:
        (AUD / k).mkdir(parents=True, exist_ok=True)
    log = []
    for key, vel, t in notes_of("r5_notes"):
        a = max(0, int((t - 0.02) * M.FS))
        clips = {k: x[a : a + int(AUD_LEN * M.FS)] for k, x in xs.items()}
        clips, lu = match(clips)
        for k, v in clips.items():
            sf.write(AUD / k / f"k{key}_v{vel}.wav", v, M.FS, subtype="PCM_24")
        log.append(dict(note=f"k{key}_v{vel}", lufs=lu))
    take = ROOT / "corpus" / "takes" / "2026-11-12_s_take1_a.mid"
    ph = {"swam": ROOT / "cache" / "takes" / "swam" / "2026-11-12_s_take1_a.wav"}
    for lab, binary in (("r4", r4_bin), ("r5", r5_bin), *extra.items()):
        w = OUT / lab / "take_a.wav"
        if not w.exists():
            cmd = [*CAP, "--", binary, str(take), str(w), "--set", "core=1"]
            subprocess.run(cmd, check=True, cwd=ROOT, stdout=subprocess.DEVNULL)
        ph[lab] = w
    clips = {k: load_multi(v)[: int(PHRASE_LEN * M.FS)] for k, v in ph.items()}
    clips, lu = match(clips)
    for k, v in clips.items():
        sf.write(AUD / k / "phrase.wav", v, M.FS, subtype="PCM_24")
    log.append(dict(note="phrase", lufs=lu))
    (AUD / "levels.json").write_text(json.dumps(log, indent=1))
    print(json.dumps(log))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "ours":
        ours(a[1], a[2], a[3:])
        table([a[1]])
    elif a[0] == "audition":
        audition(a[1], a[2], dict(s.split("=", 1) for s in a[3:]))
    elif a[0] == "swam":
        swam()
        table(["swam"])
    else:
        table(a[1:])
