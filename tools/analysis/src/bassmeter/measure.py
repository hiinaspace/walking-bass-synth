"""Top-level measurement: one WAV (+ optional MIDI, reference) to a metrics dict."""

from __future__ import annotations

import numpy as np

from .audio_io import MidiNote, cents, hz_to_midi, midi_to_hz
from .fileanalysis import detect_clicks, level_stats, ltas
from .notes import analyze_note, loudness, release_time
from .onsets import detect_onsets
from .track import track_f0


def file_loudness(x: np.ndarray, sr: int) -> dict:
    """Whole-file integrated loudness (BS.1770 via pyloudnorm) and 4x-oversampled true peak."""
    d = loudness(x, sr, 0.0, len(x) / sr)
    return dict(integrated_lufs=d.get("integrated_lufs"), true_peak_dbfs=d.get("true_peak_dbfs"))


def segment_notes(x: np.ndarray, sr: int, midi: list[MidiNote] | None):
    """Return list of dicts {t_on, t_end, t_off, pitch, midi_t_on, vel_on, vel_off}.

    With MIDI: onsets are the MIDI times snapped to a detected audio onset within -30..+150 ms
    (audio is delayed by attack/latency); the key release is shifted by the same amount. Without
    MIDI: detected onsets, each note runs to the next onset (or the end of the file)."""
    dur = (len(x)) * (1.0 / sr)
    det = detect_onsets(x, sr)
    segs = []
    if midi:
        used: set[int] = set()
        for m in midi:
            j = [
                i
                for i, o in enumerate(det)
                if m.t_on - 0.03 <= o <= m.t_on + 0.15 and i not in used
            ]
            if j:
                k = min(j, key=lambda i: abs(det[i] - m.t_on))
                used.add(k)
                t_on, snapped = float(det[k]), True
            else:
                t_on, snapped = m.t_on, False
            shift = t_on - m.t_on
            segs.append(
                dict(
                    t_on=t_on,
                    t_off=None if m.t_off is None else m.t_off + shift,
                    pitch=m.pitch,
                    midi_t_on=m.t_on,
                    midi_t_off=m.t_off,
                    vel_on=m.vel_on,
                    vel_off=m.vel_off,
                    onset_snapped=snapped,
                )
            )
    else:
        for o in det:
            segs.append(dict(t_on=float(o), t_off=None, pitch=None))
    for i, s in enumerate(segs):
        nxt = segs[i + 1]["t_on"] if i + 1 < len(segs) else dur
        s["t_next"] = nxt
        s["t_end"] = max(s["t_on"] + 0.02, nxt - 0.005)
    return segs


def detect_slides(
    t: np.ndarray,
    f: np.ndarray,
    rate_cents_s: float = 300.0,
    min_dur: float = 0.03,
    min_cents: float = 30.0,
):
    """Intervals where |d f0/dt| stays above rate_cents_s for at least min_dur seconds."""
    ok = np.isfinite(f)
    c = np.where(ok, 1200 * np.log2(np.where(ok, f, 1.0)), np.nan)
    # 20 ms smoothed derivative
    k = 8
    dc = (c[k:] - c[:-k]) / (t[k:] - t[:-k])
    tm = 0.5 * (t[k:] + t[:-k])
    fast = np.isfinite(dc) & (np.abs(dc) > rate_cents_s)
    slides = []
    i = 0
    while i < len(fast):
        if fast[i]:
            j = i
            while j + 1 < len(fast) and fast[j + 1]:
                j += 1
            if tm[j] - tm[i] >= min_dur:
                a, b = np.searchsorted(t, tm[i]), np.searchsorted(t, tm[j])
                delta = c[min(b + k, len(c) - 1)] - c[max(a - k, 0)]
                if np.isfinite(delta) and abs(delta) >= min_cents:
                    slides.append(
                        dict(start_s=float(tm[i]), end_s=float(tm[j]), delta_cents=float(delta))
                    )
            i = j + 1
        else:
            i += 1
    return slides


def measure(
    x: np.ndarray,
    sr: int,
    midi: list[MidiNote] | None = None,
    ref: np.ndarray | None = None,
    track: bool = True,
) -> dict:
    finite = bool(np.all(np.isfinite(x)))
    nbad = int(np.sum(~np.isfinite(x)))
    xc = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)
    m: dict = dict(
        sample_rate=sr,
        duration_s=len(xc) / sr,
        finite=dict(all_finite=finite, non_finite_samples=nbad),
        dc_offset=float(np.mean(xc)) if len(xc) else 0.0,
        level=level_stats(xc, sr) | file_loudness(xc, sr),
    )
    clicks = detect_clicks(xc, sr)
    m["clicks"] = dict(count=len(clicks), events=clicks)
    c, lv = ltas(xc, sr)
    m["ltas"] = dict(centers_hz=c.tolist(), level_db=lv.tolist())

    segs = segment_notes(xc, sr, midi)
    notes = []
    for i, s in enumerate(segs):
        nom = midi_to_hz(s["pitch"]) if s["pitch"] is not None else None
        d = analyze_note(xc, sr, s["t_on"], s["t_end"], t_off=s["t_off"], nominal_hz=nom)
        d["index"] = i
        if s["pitch"] is not None:
            d.update(
                midi_pitch=s["pitch"],
                midi_onset_s=s["midi_t_on"],
                velocity_on=s["vel_on"],
                velocity_off=s["vel_off"],
                onset_snapped_to_audio=s["onset_snapped"],
                onset_delay_ms=(s["t_on"] - s["midi_t_on"]) * 1000,
            )
        if s["t_off"] is not None:
            d.update(release_time(xc, sr, s["t_off"], s["t_next"]))
        notes.append(d)
    m["notes"] = notes

    if track and len(xc) > int(0.3 * sr) and np.max(np.abs(xc)) > 1e-5:
        fmin = 35.0
        fmax = 400.0
        if midi:
            ps = [n.pitch for n in midi]
            fmin = max(25.0, midi_to_hz(min(ps) - 3))
            fmax = min(600.0, midi_to_hz(max(ps) + 3))
        tr = track_f0(xc, sr, fmin=fmin, fmax=fmax)
        # at a pluck the old tone is cut and a new one starts: the heterodyne phase is
        # meaningless for a moment, so blank the track around every onset
        for sg in segs:
            tr.f0[(tr.t > sg["t_on"] - 0.03) & (tr.t < sg["t_on"] + 0.08)] = np.nan
        step = 4  # store at 10 ms
        t, f = tr.t[::step], tr.f0[::step]
        if midi:
            nom = np.full(len(t), np.nan)
            for s, mn in zip(segs, midi, strict=False):
                nom[(t >= s["t_on"])] = midi_to_hz(mn.pitch)
        else:
            nom = midi_to_hz(np.round(hz_to_midi(np.where(np.isfinite(f), f, 41.2))))
        cs = np.where(np.isfinite(f), cents(np.where(np.isfinite(f), f, 1.0), nom), np.nan)
        m["f0_track"] = dict(
            hop_s=0.01,
            reference="MIDI note sounding" if midi else "nearest 12-TET note",
            t=[round(float(v), 4) for v in t],
            f0_hz=[None if not np.isfinite(v) else round(float(v), 4) for v in f],
            cents=[None if not np.isfinite(v) else round(float(v), 3) for v in cs],
        )
        m["slides"] = detect_slides(tr.t, tr.f0)
        for d in notes:
            w = d.get("f0_window_s")
            if not w:
                continue
            hit = [sl for sl in m["slides"] if sl["start_s"] < w[1] and sl["end_s"] > w[0]]
            d["steady_state_valid"] = not hit
            if hit:
                d.setdefault("warnings", []).append(
                    "slide inside the f0/B/T60 analysis window: steady-state values are not "
                    "trustworthy for this note; use f0_track"
                )
        m["_track_full"] = (tr.t, tr.f0)
    return m
