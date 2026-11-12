"""Ground-truth self-test: synthesise signals with known answers, run the estimators, tabulate
the errors, fail if any exceeds its threshold."""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import synth
from .audio_io import MidiNote, cents
from .decay import measure_decays
from .f0 import measure_f0_B
from .fileanalysis import detect_clicks
from .measure import measure
from .notes import analyze_note, loudness
from .onsets import detect_onsets
from .synth import SR  # sample rate
from .track import track_f0

NOTES = [
    ("E1", 41.2034446141, 3.5),
    ("A1", 55.0, 3.0),
    ("D2", 73.4161919794, 2.5),
    ("G2", 97.9988589954, 2.0),
    ("C3", 130.8127826503, 1.5),
]
BS = (0.0, 1e-4, 4e-4)

THR_F0_CENTS = 1.0
THR_T60_REL = 0.10
THR_B_REL = 0.20
THR_B_ABS_ZERO = 2e-5  # B = 0 has no relative error; 20% of the smallest nonzero B in the test
THR_GLIDE_CENTS = 3.0
GLIDE_MARGIN_S = 0.1  # the heterodyne low-pass has edge effects at file start/end
THR_ONSET_S = 0.010


@dataclass
class Row:
    estimator: str
    case: str
    true: str
    measured: str
    error: str
    threshold: str
    ok: bool
    graded: bool = True


def _sci(v):
    return f"{v:.3g}"


def test_tones(rows: list[Row]):
    for name, f0, t60_1 in NOTES:
        for B in BS:
            spec = synth.default_spec(f0, B, t60_1)
            x = synth.add_noise(synth.tone(spec, 4.5, t0=0.1), -60.0)
            case = f"{name} B={B:g} noise -60 dB"
            # f0 without any nominal-pitch hint, so the coarse stage is exercised too
            fr = measure_f0_B(x, SR, 0.1, 4.5)
            ce = float(cents(fr.f0, f0)) if fr.ok else float("nan")
            rows.append(
                Row(
                    "f0 (cents)",
                    case,
                    f"{f0:.4f} Hz",
                    f"{fr.f0:.4f} Hz",
                    f"{ce:+.4f} c",
                    f"|e| <= {THR_F0_CENTS} c",
                    abs(ce) <= THR_F0_CENTS,
                )
            )
            if B == 0:
                eb = fr.B
                rows.append(
                    Row(
                        "B",
                        case,
                        "0",
                        _sci(fr.B),
                        f"{eb:+.2e} abs",
                        f"|e| <= {THR_B_ABS_ZERO:g} abs",
                        abs(eb) <= THR_B_ABS_ZERO,
                    )
                )
            else:
                eb = fr.B / B - 1
                rows.append(
                    Row(
                        "B",
                        case,
                        f"{B:g}",
                        _sci(fr.B),
                        f"{eb * 100:+.2f} %",
                        f"|e| <= {THR_B_REL * 100:.0f} %",
                        abs(eb) <= THR_B_REL,
                    )
                )
            dec = measure_decays(x, SR, 0.1, 4.5, fr.f0, fr.B, 20)
            errs = np.array([p.t60 / spec.t60[p.n - 1] - 1 for p in dec])
            w = int(np.nanargmax(np.abs(errs)))
            rows.append(
                Row(
                    "T60 partials 1-20",
                    case,
                    f"{spec.t60[0]:.2f} s (n=1) .. {spec.t60[19]:.2f} s (n=20)",
                    f"{dec[0].t60:.2f} s .. {dec[19].t60:.2f} s",
                    f"max {errs[w] * 100:+.2f} % (n={w + 1})",
                    f"|e| <= {THR_T60_REL * 100:.0f} %",
                    bool(np.all(np.abs(errs) <= THR_T60_REL)),
                )
            )
    # harder variants on E1: no noise at all (renders are often noiseless), a fundamental 40 dB
    # under partial 2 (typical of a bass body), a 0.3 s note (about 7 periods)
    f0 = NOTES[0][1]
    for label, w1, dur, noise in [
        ("noiseless", 1.0, 4.5, None),
        ("fundamental -40 dB", 0.01, 4.5, -60.0),
        ("short note 0.3 s", 1.0, 0.4, -60.0),
    ]:
        spec = synth.default_spec(f0, 1e-4, 3.0)
        spec.amps[0] *= w1
        x = synth.tone(spec, dur, t0=0.1)
        if noise is not None:
            x = synth.add_noise(x, noise)
        fr = measure_f0_B(x, SR, 0.1, dur)
        ce = float(cents(fr.f0, f0)) if fr.ok else float("nan")
        eb = fr.B / 1e-4 - 1
        rows.append(
            Row(
                "f0 (cents) / B",
                f"E1 B=1e-4 {label}",
                f"{f0:.4f} Hz, 1e-4",
                f"{fr.f0:.4f} Hz, {fr.B:.3g}",
                f"{ce:+.4f} c, B {eb * 100:+.1f} %",
                f"|f0 e| <= {THR_F0_CENTS} c, |B e| <= {THR_B_REL * 100:.0f} %",
                abs(ce) <= THR_F0_CENTS and abs(eb) <= THR_B_REL,
            )
        )
    # two-stage partials
    f0 = NOTES[0][1]
    spec = synth.default_spec(f0, 1e-4, 3.0)
    ts = {n: (0.03, 3.5) for n in range(1, 6)}
    spec.two_stage = ts
    spec.t60[:5] = 0.8
    x = synth.add_noise(synth.tone(spec, 4.5, t0=0.1), -60.0)
    fr = measure_f0_B(x, SR, 0.1, 4.5)
    dec = measure_decays(x, SR, 0.1, 4.5, fr.f0, fr.B, 20)
    e_early, e_late, found = [], [], 0
    for p in dec[:5]:
        if p.two_stage:
            found += 1
            e_early.append(p.t60_early / 0.8 - 1)
            e_late.append(p.t60_late / 3.5 - 1)
    ok = found == 5 and max(abs(v) for v in e_early + e_late) <= THR_T60_REL
    me = max([abs(v) for v in e_early + e_late] or [float("nan")])
    rows.append(
        Row(
            "T60 two-stage (partials 1-5)",
            "E1 B=1e-4, early 0.8 s then -30 dB at 3.5 s",
            "0.80 s / 3.50 s",
            f"{found}/5 flagged two-stage",
            f"max {me * 100:.2f} %",
            f"|e| <= {THR_T60_REL * 100:.0f} %",
            ok,
        )
    )
    # the other partials must not be flagged two-stage
    falsely = sum(p.two_stage for p in dec[5:])
    errs = np.array([p.t60 / spec.t60[p.n - 1] - 1 for p in dec[5:]])
    rows.append(
        Row(
            "T60 single-stage partials in same note",
            "E1 B=1e-4 partials 6-20",
            "single",
            f"{falsely} falsely two-stage",
            f"max {np.max(np.abs(errs)) * 100:.2f} %",
            f"|e| <= {THR_T60_REL * 100:.0f} %",
            falsely == 0 and bool(np.all(np.abs(errs) <= THR_T60_REL)),
        )
    )


def _glide_case(rows, name, dur, cents_fn, f_ref=None, graded=True, max_nan=0.0, **tone_kw):
    t = (np.arange(int(dur * SR))) * (1.0 / SR)
    c = cents_fn(t)
    f = (synth.E1 if f_ref is None else f_ref) * 2 ** (c / 1200)
    x = synth.add_noise(synth.glide_tone(f, **tone_kw), -60.0)
    tr = track_f0(x, SR)
    ft = np.interp(tr.t, t, f)
    e = 1200 * np.log2(tr.f0 / ft)
    m = (tr.t > GLIDE_MARGIN_S) & (tr.t < dur - GLIDE_MARGIN_S)
    nan = int(np.sum(~np.isfinite(e[m])))
    emax = float(np.nanmax(np.abs(e[m])))
    erms = float(np.sqrt(np.nanmean(e[m] ** 2)))
    rows.append(
        Row(
            "glide f0 track (cents)",
            name,
            f"{c.min():.0f}..{c.max():.0f} c re E1",
            f"rms {erms:.2f} c",
            f"max {emax:.2f} c ({nan} NaN)",
            f"max <= {THR_GLIDE_CENTS} c",
            emax <= THR_GLIDE_CENTS and nan <= max_nan * int(np.sum(m)),
            graded,
        )
    )


def test_glides(rows):
    _glide_case(
        rows,
        "slide E1->A1 200 ms (cosine in cents)",
        1.3,
        lambda t: synth.cosine_slide_cents(t, 0.4, 0.2, 0, 500),
    )
    _glide_case(
        rows,
        "slide E1->A1 2 s (cosine in cents)",
        2.8,
        lambda t: synth.cosine_slide_cents(t, 0.3, 2.0, 0, 500),
    )
    _glide_case(
        rows,
        "vibrato +-20 c at 5 Hz on E1",
        2.0,
        lambda t: 20 * np.sin(2 * np.pi * 5 * t) * np.clip((t - 0.3) / 0.3, 0, 1),
    )
    # plucked-string spectra: upper partials decay faster than the fundamental, B > 0.
    # (The shared-envelope cases above cannot expose a tracker that locks onto the wrong
    # partial once the upper partials fade.)
    # decayed tails under the SNR gate are NaN by design; at most half of the frames may be
    pl = {"t60": 3.0, "t60_spread": 0.12, "B": 1.5e-4, "amp_exp": 0.7, "max_nan": 0.5}
    for nm, f_ref in (("E1", synth.E1), ("A1", 55.0), ("D2", 73.416)):
        _glide_case(
            rows, f"{nm} constant pitch, 3 s pluck decay", 3.0, lambda t: 0 * t, f_ref, **pl
        )
    _glide_case(
        rows,
        "A1 vibrato +-50 c at 6 Hz, pluck decay",
        2.5,
        lambda t: 50 * np.sin(2 * np.pi * 6 * t),
        55.0,
        **pl,
    )
    _glide_case(
        rows,
        "E1->A1 slide 150 ms (cosine in cents), pluck decay",
        2.0,
        lambda t: synth.cosine_slide_cents(t, 0.8, 0.15, 0, 500),
        **pl,
    )
    _glide_case(
        rows,
        "E1->A1 slide 300 ms (cosine in cents), pluck decay, B=4e-4",
        2.0,
        lambda t: synth.cosine_slide_cents(t, 0.6, 0.3, 0, 500),
        **{**pl, "B": 4e-4},
    )
    # trajectories with slope discontinuities are beyond the ~20 ms time resolution of a
    # tracker whose bandwidth is limited by the 41 Hz harmonic spacing: reported, not graded
    _glide_case(
        rows,
        "E1->F#1 linear-in-cents step 50 ms (slope kinks), pluck decay  [not graded]",
        2.0,
        lambda t: 200 * np.clip((t - 1.0) / 0.05, 0, 1),
        graded=False,
        **pl,
    )


def _sequence():
    # (pitch, t_on, t_off, vel, attack)
    notes = [
        (28, 0.30, 0.90, 0.9, 0.005),
        (33, 1.00, 1.60, 0.7, 0.010),
        (38, 1.90, 2.30, 0.8, 0.020),
        (43, 2.60, 3.30, 0.6, 0.005),
        (31, 3.50, 3.80, 1.0, 0.008),
        (36, 4.20, 5.00, 0.5, 0.015),
    ]
    x = synth.pluck_sequence(notes, 5.6, seed=3)
    return notes, x


def test_sequence(rows):
    notes, x = _sequence()
    det = detect_onsets(x, SR)
    truth = np.array([n[1] for n in notes])
    if len(det) == len(truth):
        err = det - truth
        rows.append(
            Row(
                "onset detection",
                "6-note pluck sequence E1..G3",
                f"{len(truth)} onsets",
                f"{len(det)} onsets",
                f"max |e| {np.max(np.abs(err)) * 1000:.1f} ms (mean {np.mean(err) * 1000:+.1f})",
                f"count ok, |e| <= {THR_ONSET_S * 1000:.0f} ms",
                bool(np.max(np.abs(err)) <= THR_ONSET_S),
            )
        )
    else:
        rows.append(
            Row(
                "onset detection",
                "6-note pluck sequence E1..G3",
                f"{len(truth)} onsets",
                f"{len(det)} onsets",
                "count mismatch",
                "count ok",
                False,
            )
        )
    # attack time: a linear amplitude ramp of length a reads 10-90 % in 0.8 a
    cases = [
        ("E1", 41.2034, 0.080),
        ("A1", 55.0, 0.050),
        ("G2", 97.9989, 0.030),
        ("C3", 130.8128, 0.015),
    ]
    res, worst_ok = [], True
    for nm, f0, att in cases:
        spec = synth.default_spec(f0, 1.5e-4, 2.0)
        y = synth.add_noise(synth.tone(spec, 1.5, t0=0.2, attack=att), -60.0)
        a = analyze_note(y, SR, 0.2, 1.4, nominal_hz=f0)
        truth = 0.8 * att * 1000
        e = a["attack_10_90_ms"] - truth
        good = abs(e) <= max(2.0, 0.15 * truth) and a["attack_resolved"]
        worst_ok &= bool(good)
        res.append((nm, truth, a["attack_10_90_ms"], e))
    rows.append(
        Row(
            "attack time 10-90 %",
            "linear ramps 15..80 ms on E1/A1/G2/C3",
            ", ".join(f"{t:.0f}" for _, t, _, _ in res) + " ms",
            ", ".join(f"{m:.1f}" for _, _, m, _ in res) + " ms",
            "e " + ", ".join(f"{e:+.1f}" for *_, e in res) + " ms",
            "|e| <= max(2 ms, 15 %)",
            worst_ok,
        )
    )
    y = synth.add_noise(
        synth.tone(synth.default_spec(41.2034, 1.5e-4, 2.0), 1.5, t0=0.2, attack=0.005), -60.0
    )
    a = analyze_note(y, SR, 0.2, 1.4, nominal_hz=41.2034)
    rows.append(
        Row(
            "attack time flagging",
            "E1 with 5 ms ramp (shorter than one period)",
            "unresolved",
            "unresolved" if not a["attack_resolved"] else "resolved",
            f"reads {a['attack_10_90_ms']:.1f} ms",
            "must be flagged",
            not a["attack_resolved"],
        )
    )
    # end to end with MIDI
    midi = [MidiNote(p, t_on, t_off, int(v * 127), 64) for p, t_on, t_off, v, _ in notes]
    m = measure(x, SR, midi, track=False)
    ce = [n["f0_cents_error"] for n in m["notes"]]
    rows.append(
        Row(
            "measure() end-to-end f0 (cents)",
            "same sequence with MIDI",
            "0 c (nominal = MIDI pitch)",
            f"{len(ce)} notes",
            f"max |e| {max(abs(v) for v in ce):.3f} c",
            f"|e| <= {THR_F0_CENTS} c",
            len(ce) == len(notes) and max(abs(v) for v in ce) <= THR_F0_CENTS,
        )
    )
    rel = [n.get("release_20db_ms") for n in m["notes"]]
    # damping is exp(-t/30 ms): -20 dB at 69 ms (plus envelope smoothing)
    good = [r for r in rel if r is not None]
    rows.append(
        Row(
            "release time -20 dB",
            "30 ms exponential damp after note-off",
            "69 ms",
            ", ".join(f"{r:.0f}" for r in good) + " ms",
            f"mean {np.mean(good) - 69:+.0f} ms" if good else "none",
            "informational",
            True,
            graded=False,
        )
    )


def test_clicks(rows):
    notes, x = _sequence()
    clean = detect_clicks(x, SR)
    y = x.copy()
    inj = [
        ("1-sample impulse", 0.70),
        ("step discontinuity", 1.45),
        ("0.4 ms noise burst", 3.05),
        ("1-sample impulse in silence-ish tail", 5.30),
    ]
    y[int(0.70 * SR)] += 0.25
    y[int(1.45 * SR) :] += 0.0
    y[int(1.45 * SR) : int(1.45 * SR) + 3000] += 0.08  # level jump, then back
    y[int(1.45 * SR) + 3000 :] += 0.0
    rng = np.random.default_rng(5)
    i0 = int(3.05 * SR)
    y[i0 : i0 + int(0.0004 * SR)] += 0.2 * rng.standard_normal(int(0.0004 * SR))
    y[int(5.30 * SR)] += 0.05
    found = detect_clicks(y, SR)
    times = np.array([c["time_s"] for c in found])
    hits = 0
    detail = []
    for nm, tt in inj:
        d = np.min(np.abs(times - tt)) if len(times) else 9.0
        detail.append(f"{nm}: {'hit' if d < 0.003 else 'MISS'}")
        hits += d < 0.003
    # the 3000-sample level jump also ends at 1.45+3000/SR (a second, real discontinuity)
    extra = [
        t
        for t in times
        if all(abs(t - tt) >= 0.003 for _, tt in inj) and abs(t - (1.45 + 3000 / SR)) >= 0.003
    ]
    rows.append(
        Row(
            "click detector",
            "clean pluck sequence",
            "0 clicks",
            f"{len(clean)} clicks",
            f"{len(clean)} false positives",
            "0",
            len(clean) == 0,
        )
    )
    rows.append(
        Row(
            "click detector",
            "4 injected clicks (impulse, level step, burst, quiet impulse)",
            "4 found",
            f"{hits} found",
            f"{len(extra)} false positives; " + "; ".join(detail),
            "all found, 0 false",
            hits == len(inj) and len(extra) == 0,
        )
    )


def test_loudness(rows):
    t = (np.arange(SR * 2)) * (1.0 / SR)
    x = 0.1 * np.sin(2 * np.pi * 997 * t)
    L = loudness(x, SR, 0, 2)["integrated_lufs"]
    true = -3.01 - 20.0  # a full-scale 997 Hz sine reads -3.01 LUFS (EBU R128 calibration)
    rows.append(
        Row(
            "loudness (pyloudnorm)",
            "997 Hz sine at -20 dBFS peak",
            f"{true:.2f} LUFS",
            f"{L:.2f} LUFS",
            f"{L - true:+.3f} LU",
            "|e| <= 0.1 LU",
            abs(L - true) <= 0.1,
        )
    )


def run(out_dir: Path | None = None, write_md: bool = True) -> int:
    t0 = time.time()
    rows: list[Row] = []
    for fn in (test_tones, test_glides, test_sequence, test_clicks, test_loudness):
        fn(rows)
    dt = time.time() - t0
    hdr = ["estimator", "case", "true", "measured", "error", "threshold", "result"]
    table = [
        [
            r.estimator,
            r.case,
            r.true,
            r.measured,
            r.error,
            r.threshold,
            ("PASS" if r.ok else "FAIL") if r.graded else "info",
        ]
        for r in rows
    ]
    widths = [max(len(h), *(len(row[i]) for row in table)) for i, h in enumerate(hdr)]

    def fmt(row):
        return "  ".join(c.ljust(w) for c, w in zip(row, widths, strict=True))

    lines = [fmt(hdr), fmt(["-" * w for w in widths]), *(fmt(r) for r in table)]
    n_fail = sum(1 for r in rows if r.graded and not r.ok)
    print("\n".join(lines))
    print(f"\n{len(rows)} rows, {n_fail} failing, {dt:.1f} s")
    md = [
        "# bassmeter self-test",
        "",
        "Generated by `uv run --project tools/analysis bassmeter selftest`. Every row compares an "
        "estimator against a synthetic signal with known ground truth (48 kHz, white noise at "
        "-60 dB re signal RMS in every tone case).",
        "",
        "Property-line thresholds: f0 1 cent, per-partial T60 10 %, B 20 % (B = 0: absolute "
        f"{THR_B_ABS_ZERO:g}), glide tracking 3 cents (max |error| over the file excluding "
        f"{GLIDE_MARGIN_S * 1000:.0f} ms at each end, where the low-pass has edge effects).",
        "",
        "| " + " | ".join(hdr) + " |",
        "|" + "|".join("---" for _ in hdr) + "|",
        *("| " + " | ".join(c.replace("|", "\\|") for c in r) + " |" for r in table),
        "",
        f"{len(rows)} rows, {n_fail} failing, {dt:.1f} s.",
        "",
    ]
    if write_md:
        (Path(__file__).resolve().parents[2] / "SELFTEST.md").write_text("\n".join(md))
    if out_dir is not None:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "selftest.md").write_text("\n".join(md))
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(run())
