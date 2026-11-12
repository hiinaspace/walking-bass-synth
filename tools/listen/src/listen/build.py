"""Build step: load, resample, pad, loudness-match, encode, spectrogram, page."""

from __future__ import annotations

import base64
import hashlib
import importlib.resources
import json
import math
import re
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from PIL import Image
from scipy import signal
from scipy.fft import rfft

SR = 48000
PEAK_CEILING_DB = -1.0
MIN_BS1770_S = 0.5  # shorter than this: RMS fallback (BS.1770 needs 400 ms gating blocks)
F_LO, F_HI = 30.0, 8000.0
SPEC_H = 280
SPEC_DYN_DB = 75.0
CACHEDIR_SIG = "Signature: 8a477f597d28d172789f06886806bc55"


class ManifestError(ValueError):
    pass


@dataclass
class Clip:
    label: str
    path: Path
    role: str


@dataclass
class ClipSet:
    id: str
    title: str
    note: str
    clips: list[Clip]


@dataclass
class Manifest:
    title: str
    target_lufs: float
    sets: list[ClipSet]


def load_manifest(path: Path) -> Manifest:
    path = Path(path)
    raw = json.loads(path.read_text())
    if not isinstance(raw, dict) or not raw.get("sets"):
        raise ManifestError("manifest needs a non-empty 'sets' list")
    sets = []
    seen = set()
    for i, s in enumerate(raw["sets"]):
        sid = str(s.get("id", f"set{i + 1}"))
        if sid in seen:
            raise ManifestError(f"duplicate set id {sid!r}")
        seen.add(sid)
        clips = []
        for j, c in enumerate(s.get("clips", [])):
            if "path" not in c:
                raise ManifestError(f"set {sid!r} clip {j}: missing 'path'")
            p = Path(c["path"])
            if not p.is_absolute():
                p = path.parent / p
            role = c.get("role", "candidate")
            if role not in ("ref", "candidate"):
                raise ManifestError(f"set {sid!r} clip {j}: role must be 'ref' or 'candidate'")
            clips.append(Clip(str(c.get("label", f"clip {j + 1}")), p, role))
        if len(clips) < 2:
            raise ManifestError(f"set {sid!r} needs at least 2 clips")
        sets.append(ClipSet(sid, str(s.get("title", sid)), str(s.get("note", "")), clips))
    return Manifest(str(raw.get("title", path.stem)), float(raw.get("target_lufs", -20.0)), sets)


AUDIO_EXTS = {".wav", ".flac", ".ogg", ".aif", ".aiff", ".mp3", ".opus"}
_REF_RE = re.compile(r"(?<![a-z])(ref|reference)(?![a-z])", re.I)


def _natkey(p: Path):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p.name)]


def _audio_files(d: Path) -> list[Path]:
    return sorted(
        (p for p in d.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTS), key=_natkey
    )


def _role(name: str) -> str:
    return "ref" if _REF_RE.search(name) else "candidate"


def _label(p: Path) -> str:
    return re.sub(r"[_]+", " ", p.stem).strip() or p.stem


def manifest_from_folder(folder: Path, target_lufs: float = -20.0) -> Manifest:
    """Infer a manifest from a folder of clips (no hand-written JSON needed).

    - audio files directly in the folder: one set; label = file name, role `ref` if the name has
      the word ref/reference, else `candidate`
    - sub-folders holding files with the SAME file name (ref/walk.wav, r1/walk.wav): one set per
      file name, one clip per sub-folder (label = sub-folder name)
    - otherwise each sub-folder is one set of its files
    Sets/clips sort naturally; every set needs at least 2 clips.
    """
    folder = Path(folder)
    sets: list[ClipSet] = []
    top = _audio_files(folder)
    subs = sorted((d for d in folder.iterdir() if d.is_dir()), key=_natkey)
    subfiles = {d: _audio_files(d) for d in subs}
    subfiles = {d: f for d, f in subfiles.items() if f}
    if top:
        clips = [Clip(_label(p), p, _role(p.stem)) for p in top]
        sets.append(ClipSet(_slug(folder.name), folder.name, "", clips))
    if subfiles:
        stems: dict[str, list[tuple[Path, Path]]] = {}
        for d, files in subfiles.items():
            for f in files:
                stems.setdefault(f.stem, []).append((d, f))
        if any(len(v) >= 2 for v in stems.values()):
            for stem, items in stems.items():
                if len(items) < 2:
                    continue
                clips = [Clip(_label(d), f, _role(d.name)) for d, f in items]
                sets.append(ClipSet(_slug(stem), _label(Path(stem)), "", clips))
        else:
            for d, files in subfiles.items():
                clips = [Clip(_label(f), f, _role(f.stem)) for f in files]
                sets.append(ClipSet(_slug(d.name), d.name, "", clips))
    sets = [s for s in sets if len(s.clips) >= 2]
    if not sets:
        raise ManifestError(
            f"no set with 2+ audio clips found in {folder} "
            f"(looked for {', '.join(sorted(AUDIO_EXTS))}; see README for folder layouts)"
        )
    return Manifest(folder.name, target_lufs, sets)


def load_audio(path: Path) -> np.ndarray:
    """Load as float64 [n, ch] at SR (ch is 1 or 2)."""
    data, sr = sf.read(str(path), dtype="float64", always_2d=True)
    if data.shape[1] > 2:
        data = data[:, :2]
    if sr != SR:
        g = math.gcd(SR, sr)
        data = signal.resample_poly(data, SR // g, sr // g, axis=0)
    return np.ascontiguousarray(data)


def measure_loudness(data: np.ndarray) -> tuple[float | None, str]:
    """Return (LUFS-ish, method). None means silent."""
    if not np.any(np.abs(data) > 1e-9):
        return None, "silent"
    if data.shape[0] / SR >= MIN_BS1770_S:
        try:
            lufs = float(pyln.Meter(SR).integrated_loudness(data))
            if math.isfinite(lufs):
                return lufs, "bs1770"
        except ValueError:
            pass
    # Short clip: K-weighted mean-square without gating (BS.1770 needs 400 ms blocks), so it
    # stays comparable to the gated measurements of its set-mates.
    try:
        meter = pyln.Meter(SR)
        k = data.T  # lfilter runs along the last axis: time
        for f in meter._filters.values():
            k = f.apply_filter(k)
        k = k.T
        method = "k-rms"
    except Exception:  # pragma: no cover - pyloudnorm internals changed
        k, method = data, "rms"
    ms = float(np.sum(np.mean(k**2, axis=0)))
    return 10.0 * math.log10(max(ms, 1e-20)) - 0.691, method


def true_peak_db(data: np.ndarray) -> float:
    if not np.any(data):
        return -math.inf
    up = signal.resample_poly(data, 4, 1, axis=0)
    return 20.0 * math.log10(max(float(np.max(np.abs(up))), 1e-12))


def pad_to(data: np.ndarray, n: int) -> np.ndarray:
    if data.shape[0] >= n:
        return data[:n]
    return np.concatenate([data, np.zeros((n - data.shape[0], data.shape[1]))], axis=0)


def solve_gain(data: np.ndarray, target: float, m0: float, method: str) -> tuple[float, float]:
    """Gain (dB) so that measure(data * gain) == target, and the loudness actually reached.

    BS.1770 gating makes loudness non-linear in gain (a +26 dB boost lifts blocks that were
    below the -70 LUFS absolute gate), so the analytic gain is only a start: measure the
    gained audio again and correct until it lands (bisection fallback).
    """
    gain = target - m0

    def reached(g: float) -> float:
        m, _ = measure_loudness(data * 10 ** (g / 20))
        return m if m is not None else target

    m = reached(gain)
    for _ in range(12):
        if abs(m - target) < 0.005:
            return gain, m
        gain += target - m
        m = reached(gain)
    if abs(m - target) < 0.005:
        return gain, m
    lo, hi = gain - 30.0, gain + 30.0  # loudness is monotone in gain
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        if reached(mid) < target:
            lo = mid
        else:
            hi = mid
    gain = 0.5 * (lo + hi)
    return gain, reached(gain)


def match_set(
    clips: list[np.ndarray], target_lufs: float
) -> tuple[list[np.ndarray], list[dict], dict]:
    """Pad to equal length and loudness-match. Returns (audio, per-clip info, set info).

    Gains are solved against the loudness measured on the gained audio. If a true peak would
    exceed the ceiling, the common effective target is lowered and every clip re-solved, so
    clips stay matched to each other (within 0.01 LU) at the lower level.
    """
    n = max(c.shape[0] for c in clips)
    meas = [measure_loudness(c) for c in clips]  # on unpadded audio
    padded = [pad_to(c, n) for c in clips]
    peaks = [true_peak_db(c) for c in padded]
    eff = target_lufs
    gains = [0.0] * len(clips)
    reached: list[float | None] = [None] * len(clips)
    for _ in range(8):
        for i, (c, m) in enumerate(zip(clips, meas, strict=True)):
            if m[0] is None:
                gains[i], reached[i] = 0.0, None
            else:
                gains[i], reached[i] = solve_gain(c, eff, m[0], m[1])
        excess = max(p + g for p, g in zip(peaks, gains, strict=True)) - PEAK_CEILING_DB
        if not math.isfinite(excess) or excess <= 0.0005:
            break
        eff -= excess + 0.001
    reduction = target_lufs - eff
    out, info = [], []
    for c, g, m, p, r in zip(padded, gains, meas, peaks, reached, strict=True):
        out.append(c * 10 ** (g / 20))
        info.append(
            {
                "measured_lufs": None if m[0] is None else round(m[0], 3),
                "method": m[1],
                "gain_db": round(g, 4),
                "achieved_lufs": None if r is None else round(r, 3),
                "peak_before_dbtp": None if not math.isfinite(p) else round(p, 3),
                "peak_after_dbtp": None if not math.isfinite(p) else round(p + g, 3),
            }
        )
    set_info = {
        "samples": n,
        "duration_s": round(n / SR, 4),
        "peak_limited": reduction > 0.0005,
        "common_reduction_db": round(max(reduction, 0.0), 4),
        "effective_lufs": round(eff, 3),
    }
    return out, info, set_info


# --------------------------------------------------------------------------- spectrogram

_ANCHORS = np.array(
    [
        [0.00, 0, 0, 4],
        [0.18, 30, 12, 80],
        [0.40, 110, 22, 110],
        [0.62, 190, 55, 80],
        [0.82, 240, 140, 30],
        [1.00, 252, 250, 190],
    ]
)
_LUT = np.stack(
    [np.interp(np.linspace(0, 1, 256), _ANCHORS[:, 0], _ANCHORS[:, k]) for k in (1, 2, 3)],
    axis=1,
).astype(np.uint8)


def spectrogram_db(data: np.ndarray) -> np.ndarray:
    """Log-frequency spectrogram in dBFS, shape [SPEC_H, W], low frequency at row 0."""
    mono = data.mean(axis=1)
    n = len(mono)
    win_n, nfft = 4096, 16384
    cols = int(np.clip(n / SR * 120, 400, 1600))
    win = np.hanning(win_n)
    norm = win.sum() / 2
    padded = np.concatenate([np.zeros(win_n // 2), mono, np.zeros(win_n)])
    centers = np.linspace(0, max(n - 1, 0), cols).astype(int)
    freqs = np.fft.rfftfreq(nfft, 1 / SR)
    rows = np.geomspace(F_LO, F_HI, SPEC_H)
    out = np.empty((SPEC_H, cols))
    for a in range(0, cols, 100):
        idx = centers[a : a + 100, None] + np.arange(win_n)[None, :]
        mag = np.abs(rfft(padded[idx] * win, n=nfft, axis=1)) / norm
        db = 20 * np.log10(np.maximum(mag, 1e-10))
        for k in range(db.shape[0]):
            out[:, a + k] = np.interp(rows, freqs, db[k])
    return out


def write_spectrogram(db: np.ndarray, vmax: float, path: Path) -> None:
    x = np.clip((db - (vmax - SPEC_DYN_DB)) / SPEC_DYN_DB, 0, 1)
    rgb = _LUT[(x * 255).astype(np.uint8)][::-1]  # high frequencies on top
    Image.fromarray(rgb, "RGB").save(path, optimize=True)


# --------------------------------------------------------------------------- build


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", s).strip("_") or "x"


def ensure_cachedir_tag(out: Path) -> None:
    """Tag the nearest `cache` ancestor, or `out` itself if there is none."""
    out = out.resolve()
    target = next((p for p in [out, *out.parents] if p.name == "cache"), out)
    tag = target / "CACHEDIR.TAG"
    if not tag.exists():
        target.mkdir(parents=True, exist_ok=True)
        tag.write_text(
            CACHEDIR_SIG + "\n# This file is a cache directory tag.\n"
            "# For information about cache directory tags see https://bford.info/cachedir/\n"
        )


def build(
    manifest_path: Path,
    out: Path,
    target_lufs: float | None = None,
    fmt: str = "flac",
    embed: bool = True,
    log=print,
) -> dict:
    manifest_path = Path(manifest_path)
    if manifest_path.is_dir():
        man = manifest_from_folder(manifest_path)
    else:
        man = load_manifest(manifest_path)
    if target_lufs is not None:
        man.target_lufs = target_lufs
    out = Path(out)
    ensure_cachedir_tag(out)
    for sub in ("audio", "spec", "data"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    ext = "flac" if fmt == "flac" else "wav"

    sets_json, sets_info, key_sets, page_sets = [], [], [], []
    for si, s in enumerate(man.sets):
        log(f"[{s.id}] loading {len(s.clips)} clips")
        audio = [load_audio(c.path) for c in s.clips]
        src_ch = [sf.info(str(c.path)).channels for c in s.clips]
        matched, cinfo, sinfo = match_set(audio, man.target_lufs)
        dbs = [spectrogram_db(a) for a in matched]
        vmax = max(float(d.max()) for d in dbs)
        clips_json, key_clips, page_clips = [], [], []
        for ci, (c, a, d, info) in enumerate(zip(s.clips, matched, dbs, cinfo, strict=True)):
            apath = f"audio/s{si}_c{ci}.{ext}"
            sf.write(
                str(out / apath),
                a.astype(np.float32),
                SR,
                format="FLAC" if fmt == "flac" else "WAV",
                subtype="PCM_24",
            )
            spath = f"spec/s{si}_c{ci}.png"
            write_spectrogram(d, vmax, out / spath)
            if src_ch[ci] > 2:
                info["note"] = f"source has {src_ch[ci]} channels; first 2 used"
                log(f"  warning: {c.path.name} has {src_ch[ci]} channels, using the first 2")
            full = {
                "id": f"s{si}_c{ci}",
                "label": c.label,
                "role": c.role,
                "audio": apath,
                "spec": spath,
                "channels": int(a.shape[1]),
                "source_channels": src_ch[ci],
                "source": str(c.path),
                **info,
            }
            # the page only gets neutral fields; identity lives in key.js, loaded on demand
            entry = {k: full[k] for k in ("id", "audio", "spec", "channels")}
            key_clips.append({k: v for k, v in full.items() if k not in entry or k == "id"})
            if embed:
                b64 = base64.b64encode((out / apath).read_bytes()).decode()
                js = f'(window.__A=window.__A||{{}})["{apath}"]="{b64}";\n'
                (out / "data" / f"s{si}_c{ci}.js").write_text(js)
                entry["embed"] = f"data/s{si}_c{ci}.js"
                full["embed"] = entry["embed"]
            clips_json.append(full)
            page_clips.append(entry)
            log(
                f"  {c.label:<14} {info['method']:<6} measured "
                f"{info['measured_lufs']} LUFS, gain {info['gain_db']:+.2f} dB, "
                f"peak {info['peak_after_dbtp']} dBTP"
            )
        key_sets.append({"id": s.id, "clips": key_clips})
        page_sets.append(
            {
                "id": s.id,
                "title": s.title,
                "note": s.note,
                "duration": sinfo["duration_s"],
                "clips": page_clips,
            }
        )
        sets_json.append(
            {
                "id": s.id,
                "title": s.title,
                "note": s.note,
                "duration": sinfo["duration_s"],
                "spec_vmax_db": round(vmax, 2),
                "clips": clips_json,
            }
        )
        sets_info.append({"id": s.id, **sinfo})

    ident = hashlib.sha256(
        json.dumps([man.title, man.target_lufs, sets_json], sort_keys=True).encode()
    ).hexdigest()[:12]
    meta = {
        "build_id": ident,
        "title": man.title,
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "target_lufs": man.target_lufs,
        "sample_rate": SR,
        "peak_ceiling_dbtp": PEAK_CEILING_DB,
        "format": ext,
        "manifest": str(Path(manifest_path).resolve()),
        "spec": {"f_lo": F_LO, "f_hi": F_HI, "dynamic_range_db": SPEC_DYN_DB},
        "set_info": sets_info,
        "sets": sets_json,
    }
    (out / "build.json").write_text(json.dumps(meta, indent=2) + "\n")
    page = importlib.resources.files("listen").joinpath("page.html").read_text()
    key = {"manifest": meta["manifest"], "sets": key_sets}
    (out / "key.js").write_text("window.__KEY=" + json.dumps(key) + ";\n")
    neutral = {
        k: meta[k] for k in ("build_id", "title", "built_at", "target_lufs", "sample_rate", "spec")
    }
    neutral["sets"] = [
        {**ps, "spec_vmax_db": sj["spec_vmax_db"]}
        for ps, sj in zip(page_sets, sets_json, strict=True)
    ]
    blob = json.dumps(neutral).replace("</", "<\\/")
    (out / "index.html").write_text(page.replace("__BUILD_JSON__", blob))
    log(f"built {out / 'index.html'}")
    return meta
