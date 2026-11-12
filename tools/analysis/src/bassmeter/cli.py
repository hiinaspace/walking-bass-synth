"""bassmeter command line."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items() if not k.startswith("_")}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def _fmt(v) -> str:
    return "n/a" if v is None else f"{v:.1f}"


def cmd_measure(a) -> int:
    from .audio_io import load_midi, load_wav
    from .measure import measure
    from .ref import compare_to_ref
    from .report import make_report

    x, sr = load_wav(a.wav)
    midi = load_midi(a.midi, a.transpose) if a.midi else None
    ref = None
    if a.ref:
        ref, rsr = load_wav(a.ref)
        if rsr != sr:
            from math import gcd

            from scipy.signal import resample_poly

            g = gcd(sr, rsr)
            ref = resample_poly(ref, sr // g, rsr // g)
    m = measure(x, sr, midi)
    m["source"] = dict(
        wav=str(a.wav),
        midi=str(a.midi) if a.midi else None,
        transpose=a.transpose if a.midi else None,
        ref=str(a.ref) if a.ref else None,
        segmentation="MIDI" if midi else "detected onsets",
    )
    if ref is not None:
        m["ref_comparison"] = compare_to_ref(np.nan_to_num(x), np.nan_to_num(ref), sr)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    make_report(x, sr, m, ref, out / "report.png")
    (out / "metrics.json").write_text(json.dumps(_clean(m), indent=1))
    notes = m["notes"]
    print(
        f"{a.wav}: {m['duration_s']:.2f} s, {len(notes)} notes, "
        f"{m['clicks']['count']} clicks, finite={m['finite']['all_finite']}, "
        f"peak {m['level']['peak_dbfs']:.1f} dBFS, "
        f"true peak {_fmt(m['level']['true_peak_dbfs'])} dBTP, "
        f"{_fmt(m['level']['integrated_lufs'])} LUFS, DC {m['dc_offset']:.2e}"
    )
    for n in notes:
        if n.get("f0_hz"):
            p = [q["t60_s"] for q in n["partials"][:5] if q["t60_s"]]
            print(
                f"  {n['onset_s']:7.3f} s  f0 {n['f0_hz']:8.3f} Hz  {n['f0_cents_error']:+6.2f} c  "
                f"B {n['inharmonicity_B']:.2e}  attack {n['attack_10_90_ms']:.1f} ms  "
                f"T60(1..5) {', '.join(f'{v:.2f}' for v in p)} s"
            )
        else:
            print(f"  {n['onset_s']:7.3f} s  f0 not measurable")
    print(f"wrote {out / 'metrics.json'} and {out / 'report.png'}")
    return 0


def cmd_compare(a) -> int:
    from .compare import compare_files

    print(compare_files(a.a, a.b))
    return 0


def cmd_selftest(a) -> int:
    from .selftest import run

    return run(Path(a.out) if a.out else None)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="bassmeter", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure", help="measure a rendered WAV")
    m.add_argument("wav")
    m.add_argument("--midi")
    m.add_argument(
        "--transpose",
        type=int,
        default=-12,
        help="semitones from written MIDI note to sounding pitch (default -12: the synth's and "
        "SWAM's convention, 40 = E1; use 0 for MIDI written at sounding pitch)",
    )
    m.add_argument("--ref")
    m.add_argument("--out", required=True)
    m.set_defaults(fn=cmd_measure)
    c = sub.add_parser("compare", help="diff two metrics.json files")
    c.add_argument("a")
    c.add_argument("b")
    c.set_defaults(fn=cmd_compare)
    s = sub.add_parser("selftest", help="validate estimators on synthetic ground truth")
    s.add_argument("--out")
    s.set_defaults(fn=cmd_selftest)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
