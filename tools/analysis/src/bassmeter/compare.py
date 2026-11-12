"""Round-over-round diff of two metrics.json files."""

from __future__ import annotations

import json

import numpy as np


def _med(v):
    v = [q for q in v if q is not None]
    return float(np.median(v)) if v else None


def summarize(m: dict) -> dict[str, float | None]:
    """Flatten a metrics dict into a few comparable scalars."""
    notes = m.get("notes", [])
    ok = [n for n in notes if n.get("f0_hz")]

    def t60(n, lo, hi):
        return _med([p["t60_s"] for p in n["partials"] if lo <= p["n"] <= hi])

    out: dict[str, float | None] = {
        "notes": float(len(notes)),
        "duration_s": m.get("duration_s"),
        "peak_dbfs": m["level"]["peak_dbfs"],
        "rms_dbfs": m["level"]["rms_dbfs"],
        "dc_offset": m.get("dc_offset"),
        "clicks": float(m["clicks"]["count"]),
        "non_finite_samples": float(m["finite"]["non_finite_samples"]),
        "f0 |cents err| mean": float(np.mean([abs(n["f0_cents_error"]) for n in ok]))
        if ok
        else None,
        "f0 |cents err| max": float(np.max([abs(n["f0_cents_error"]) for n in ok])) if ok else None,
        "B median": _med([n["inharmonicity_B"] for n in ok]),
        "T60 partials 1-3 median (s)": _med([t60(n, 1, 3) for n in ok]),
        "T60 partials 4-10 median (s)": _med([t60(n, 4, 10) for n in ok]),
        "T60 partials 11-20 median (s)": _med([t60(n, 11, 20) for n in ok]),
        "attack 10-90 median (ms)": _med([n.get("attack_10_90_ms") for n in ok]),
        "centroid 0-50 ms median (Hz)": _med([n.get("centroid_0_50ms_hz") for n in ok]),
        "centroid 50-500 ms median (Hz)": _med([n.get("centroid_50_500ms_hz") for n in ok]),
        "note LUFS median": _med([n.get("integrated_lufs") for n in notes]),
        "release -20 dB median (ms)": _med([n.get("release_20db_ms") for n in notes]),
    }
    c, lv = m["ltas"]["centers_hz"], np.array(m["ltas"]["level_db"])
    c = np.array(c)
    for name, lo, hi in [
        ("LTAS 30-80 Hz (dB)", 30, 80),
        ("LTAS 80-250 Hz (dB)", 80, 250),
        ("LTAS 250-800 Hz (dB)", 250, 800),
        ("LTAS 0.8-2.5 kHz (dB)", 800, 2500),
        ("LTAS 2.5-8 kHz (dB)", 2500, 8000),
    ]:
        sel = (c >= lo) & (c < hi)
        out[name] = float(10 * np.log10(np.mean(10 ** (lv[sel] / 10)))) if sel.any() else None
    r = m.get("ref_comparison")
    if r:
        out["ref MR-STFT spectral conv"] = r["mr_stft"]["mean"]["spectral_convergence"]
        out["ref MR-STFT logmag L1 (dB)"] = r["mr_stft"]["mean"]["log_mag_l1_db"]
        out["ref log-mel L1 (dB)"] = r["log_mel"]["l1_db"]
        for k, v in r["ltas_diff"]["per_register_db"].items():
            out[f"ref LTAS diff {k} (dB)"] = v
    return out


def compare_files(pa: str, pb: str) -> str:
    A = summarize(json.load(open(pa)))
    B = summarize(json.load(open(pb)))
    keys = list(dict.fromkeys([*A, *B]))
    rows = [("metric", "A", "B", "B-A", "%")]
    for k in keys:
        a, b = A.get(k), B.get(k)
        if a is None and b is None:
            continue
        if a is None or b is None:
            rows.append((k, _f(a), _f(b), "", ""))
            continue
        d = b - a
        pct = f"{100 * d / abs(a):+.1f}" if abs(a) > 1e-12 else ""
        rows.append((k, _f(a), _f(b), f"{d:+.4g}", pct))
    w = [max(len(r[i]) for r in rows) for i in range(5)]
    lines = [
        "  ".join(c.ljust(w[i]) if i == 0 else c.rjust(w[i]) for i, c in enumerate(r)) for r in rows
    ]
    lines.insert(1, "  ".join("-" * x for x in w))
    nA, nB = A.get("notes"), B.get("notes")
    if nA != nB:
        lines.append(
            f"\nnote: different note counts ({nA:.0f} vs {nB:.0f}); per-note stats are medians"
        )
    return "\n".join(lines)


def _f(v):
    return "" if v is None else f"{v:.4g}"
