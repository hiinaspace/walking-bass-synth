"""Build the matched-note audition set and the spectrogram triptychs.

    uv run --project tools/refgap python -m refgap.gap_audition

Writes cache/refgap/audition/{real-iowa,real-vsco,real-karoryfer,swam,ours}/<name>.wav and
cache/refgap/plots/*.png. Every clip is 2.5 s, mono, 48 kHz, -20 LUFS, and the five clips of one
note are scaled together when any of them would peak above -1 dBFS. Reference audio stays under
cache/ and is never committed.
"""

from __future__ import annotations

import json
from math import gcd
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy.signal import resample_poly, spectrogram

from refgap import gap_measure as M
from refgap.pitchfix import comb_score

ROOT = Path(__file__).resolve().parents[4]
CACHE = ROOT / "cache" / "refgap"
OUT = 48000
DUR = 2.5
PRE = 0.05
TARGET = -20.0
PEAK = -1.0
NAMES = "C C# D D# E F F# G G# A A# B".split()
# (written key, SWAM/ours velocity, real dynamic: Iowa layer, VSCO layer)
PLAN = [
    (40, 30, "pp", "v1"),
    (45, 75, "mf", "v1"),
    (49, 120, "ff", "v3"),
    (50, 30, "pp", "v1"),
    (52, 120, "ff", "v3"),
    (55, 75, "mf", "v1"),
    (57, 120, "ff", "v3"),
    (60, 30, "pp", "v1"),
    (64, 75, "mf", "v1"),
    (67, 120, "ff", "v3"),
]
TRIPTYCH = {"low": 0, "mid": 4, "high": 8}  # indices into PLAN


def pitch_name(midi: int) -> str:
    return f"{NAMES[midi % 12]}{midi // 12 - 1}".replace("#", "s")


def clip_name(key: int, vel: int) -> str:
    return f"{pitch_name(key - 12)}_k{key}_v{vel}.wav"


def to_out_rate(x: np.ndarray, fs: int) -> np.ndarray:
    if fs == OUT:
        return x
    g = gcd(fs, OUT)
    return resample_poly(x, OUT // g, fs // g)


def cut(x: np.ndarray, fs: int, onset_s: float, mute_before: bool = False) -> np.ndarray:
    """Return DUR seconds with the onset PRE seconds in, padded with zeros. With `mute_before`,
    everything earlier than 1 ms before the onset is silenced (a 1 ms fade in), so the previous
    note's ring at the start of an Iowa split file is not heard."""
    x = to_out_rate(x, fs)
    on = int(round(onset_s * OUT))
    a = on - int(PRE * OUT)
    n = int(DUR * OUT)
    seg = x[max(a, 0) : max(a, 0) + n]
    if a < 0:
        seg = np.concatenate([np.zeros(-a), seg])
    seg = np.concatenate([seg, np.zeros(max(0, n - len(seg)))])[:n]
    if mute_before:
        m = int(PRE * OUT) - int(0.001 * OUT)
        seg[:m] = 0.0
        seg[m : m + int(0.001 * OUT)] *= np.linspace(0, 1, int(0.001 * OUT))
    fade = int(0.05 * OUT)
    seg[-fade:] *= np.linspace(1, 0, fade)
    return seg


def read_mono(path: Path):
    x, fs = sf.read(path, always_2d=True)
    return x.mean(1), fs


def real_pick(rows, src: str, midi: int, layer: str | None):
    c = [
        r
        for r in rows
        if r["src"] == src and r["midi"] == midi and (layer is None or r["layer"] == layer)
    ]
    c = [r for r in c if r["dur"] >= DUR + 0.35]
    c.sort(key=lambda r: r["path"])
    # The note must sit on the harmonic comb of its pitch (inventory pitches were wrong on some
    # Iowa files): keep candidates scoring at least 0.85 and take the middle one.
    good = []
    for r in c:
        x, fs = read_mono(ROOT / "cache" / "refs" / r["path"])
        on, _ = M.onset_robust(x, fs)
        seg = x[on + int(0.1 * fs) : on + int(1.1 * fs)]
        if comb_score(seg, fs, 440 * 2 ** ((midi - 69) / 12))[0] >= 0.85:
            good.append(r)
    return good[len(good) // 2] if good else None


def synth_clip(engine: str, notes, key: int, vel: int):
    wav = CACHE / "synth" / f"{engine}_main.wav"
    for k, v, t in notes:
        if (k, v) == (key, vel):
            fs = sf.info(wav).samplerate
            a = int((t - 0.2) * fs)
            x, _ = sf.read(wav, start=a, stop=int((t + DUR + 0.3) * fs), always_2d=True)
            x = x.mean(1)
            return cut(x, fs, 0.2)
    raise KeyError((key, vel))


def main() -> None:
    rows = [json.loads(line) for line in open(CACHE / "results" / "real.jsonl")]
    rows = [r for r in rows if "error" not in r]
    notes = json.loads((CACHE / "synth" / "main.json").read_text())
    meter = pyln.Meter(OUT)
    manifest = []
    for key, vel, iow, vsc in PLAN:
        midi = key - 12
        clips: dict[str, np.ndarray] = {}
        src_info: dict[str, str] = {}
        clips["swam"] = synth_clip("swam", notes, key, vel)
        clips["ours"] = synth_clip("ours", notes, key, vel)
        for setname, src, layer in (
            ("real-iowa", "iowa", iow),
            ("real-vsco", "vsco", vsc),
            ("real-karoryfer", "sneakybass", None),
        ):
            r = real_pick(rows, src, midi, layer)
            if r is None:
                continue
            x, fs = read_mono(ROOT / "cache" / "refs" / r["path"])
            clips[setname] = cut(x, fs, M.onset_robust(x, fs)[0] / fs, mute_before=True)
            src_info[setname] = r["path"]

        # level: each clip to TARGET LUFS, then the whole note down together if a peak is hot.
        # Integrated loudness is not scale-invariant for a decaying clip (the -70 LUFS absolute
        # gate drops different blocks at different gains), so the gain is iterated until the
        # measured value matches.
        def level(c, target):
            g = 0.0
            for _ in range(6):
                g += target - meter.integrated_loudness(c * 10 ** (g / 20))
            return c * 10 ** (g / 20)

        scaled = {n: level(c, TARGET) for n, c in clips.items()}
        peak = max(20 * np.log10(np.max(np.abs(c)) + 1e-12) for c in scaled.values())
        extra = min(0.0, PEAK - peak)
        scaled = {n: level(c, TARGET + extra) for n, c in clips.items()}
        for name, c in scaled.items():
            d = CACHE / "audition" / name
            d.mkdir(parents=True, exist_ok=True)
            sf.write(d / clip_name(key, vel), c, OUT, subtype="PCM_24")
        lufs = {n: round(float(meter.integrated_loudness(c)), 2) for n, c in scaled.items()}
        peaks = {n: round(float(20 * np.log10(np.max(np.abs(c)))), 2) for n, c in scaled.items()}
        assert max(peaks.values()) <= PEAK + 0.05, (clip_name(key, vel), peaks)
        spread = max(lufs.values()) - min(lufs.values())
        assert spread < 0.1, (clip_name(key, vel), lufs)
        manifest.append(
            dict(
                file=clip_name(key, vel),
                written_key=key,
                sounding_midi=midi,
                velocity=vel,
                real_dynamics=dict(iowa=iow, vsco=vsc),
                sets=sorted(clips),
                sources=src_info,
                extra_gain_db=round(extra, 2),
                lufs=lufs,
                peak_dbfs=peaks,
            )
        )
        print(clip_name(key, vel), sorted(clips), f"extra {extra:.1f} dB", flush=True)
    (CACHE / "audition" / "manifest.json").write_text(json.dumps(manifest, indent=1))
    plots(manifest)


def plots(manifest) -> None:
    (CACHE / "plots").mkdir(parents=True, exist_ok=True)
    for label, idx in TRIPTYCH.items():
        m = manifest[idx]
        real = "real-iowa" if "real-iowa" in m["sets"] else m["sets"][0]
        names = [real, "swam", "ours"]
        fig, axs = plt.subplots(1, 3, figsize=(15, 4.6), sharey=True)
        for ax, nm in zip(axs, names, strict=True):
            x, fs = sf.read(CACHE / "audition" / nm / m["file"])
            f, t, S = spectrogram(x, fs, nperseg=8192, noverlap=8192 - 1024, window="hann")
            db = 10 * np.log10(S + 1e-14)
            im = ax.pcolormesh(t, f, db, vmin=-110, vmax=-30, shading="auto", cmap="magma")
            ax.set_yscale("log")
            ax.set_ylim(30, 8000)
            ax.set_xlim(0, 2.5)
            ax.set_title(nm)
            ax.set_xlabel("time (s)")
        axs[0].set_ylabel("frequency (Hz)")
        fig.colorbar(im, ax=axs, label="dB (re full scale, per bin)")
        fig.suptitle(
            f"{m['file'][:-4]}: sounding MIDI {m['sounding_midi']}, velocity {m['velocity']}, "
            f"{label} note; all clips at -20 LUFS"
        )
        fig.savefig(CACHE / "plots" / f"triptych_{label}_{m['file'][:-4]}.png", dpi=110)
        plt.close(fig)


if __name__ == "__main__":
    main()
