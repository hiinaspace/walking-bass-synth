"""Aggregate the per-note results into the tables quoted in docs/real-bass-gaps.md.

uv run --project tools/refgap python -m refgap.gap_report > cache/refgap/results/tables.md
"""

from __future__ import annotations

import collections
import csv
from pathlib import Path

import numpy as np

from refgap import gap_table as T

SETS = [
    "iowa-pp",
    "iowa-mf",
    "iowa-ff",
    "vsco-v1",
    "vsco-v3",
    "karoryfer",
    "swam-v30",
    "swam-v75",
    "swam-v120",
    "ours-v30",
    "ours-v75",
    "ours-v120",
]
BANDS = ["low", "mid", "high"]


def nm(v):
    v = np.array([a for a in v if a is not None and np.isfinite(a)], float)
    return float(np.median(v)) if len(v) else float("nan")


def cnt(v):
    return int(sum(1 for a in v if a is not None and np.isfinite(a)))


def f(x, d=0):
    return "-" if x is None or not np.isfinite(x) else f"{x:.{d}f}"


def table(rows, key, d=0, by="set", cols=SETS, bands=BANDS, with_n=True):
    """Median of `key` per set, overall and per pitch band; n in brackets."""
    out = ["| set | all | low (E1-B1) | mid (C2-B2) | high (C3-G3) |", "|---|---|---|---|---|"]
    for s in cols:
        rs = [r for r in rows if r["set"] == s]
        cells = []
        for sel in [rs] + [[r for r in rs if r["band"] == b] for b in bands]:
            v = [r[key] for r in sel]
            cells.append(f"{f(nm(v), d)} ({cnt(v)})" if with_n else f(nm(v), d))
        out.append(f"| {s} | " + " | ".join(cells) + " |")
    return "\n".join(out)


def main() -> None:
    rows = T.all_rows()
    raw = {
        "real": T.load("real.jsonl"),
        "swam": T.load("swam_main.jsonl"),
        "ours": T.load("ours_main.jsonl"),
    }
    Path("cache/refgap/results").mkdir(parents=True, exist_ok=True)
    with open("cache/refgap/results/rows.csv", "w", newline="") as fh:
        keys = [k for k in rows[0] if k != "grp_two"]
        w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    print("## Notes per set\n")
    print("| set | notes | pitches (sounding MIDI) | fs |")
    print("|---|---|---|---|")
    for s in SETS:
        rs = [r for r in rows if r["set"] == s]
        m = [r["midi"] for r in rs]
        print(f"| {s} | {len(rs)} | {min(m)}-{max(m)} ({len(set(m))} distinct) | {rs[0]['fs']} |")

    print("\n## Gap 1: upper partials 5-12, power sum, early 60-250 ms slope (dB/s)\n")
    print(table(rows, "grp_early"))
    print("\n### late 300-800 ms slope of the same sum (dB/s)\n")
    print(table(rows, "grp_late"))
    print("\n### median early slope of single partials 5-12 (dB/s), straight-line fits only\n")
    good = collections.defaultdict(list)
    for _src, recs in raw.items():
        for r in recs:
            d = T.row(r)
            d["set"] = T.setname(d)
            vals = [
                p["early"]
                for p in r["decay"][4:]
                if p and np.isfinite(p["early"]) and p["early_res"] < 4 and p["early_span"] >= 0.12
            ]
            d["pp_early"] = nm(vals)
            d["pp_early_n"] = len(vals)
            d["band"] = "low" if d["midi"] <= 35 else ("mid" if d["midi"] <= 47 else "high")
            good[d["set"]].append(d)
    flat = [d for s in SETS for d in good[s]]
    print(table(flat, "pp_early"))
    print("\n### partials 5-12 whose early line fits within 4 dB rms (mean count of 8)\n")
    print("| set | mean count |")
    print("|---|---|")
    for s in SETS:
        print(f"| {s} | {np.mean([d['pp_early_n'] for d in good[s]]):.1f} |")

    print("\n## Two-slope fits of the 5-12 power sum (notes with a knee)\n")
    print("| set | notes with fit | with knee | s1 dB/s | s2 dB/s | knee time s |")
    print("|---|---|---|---|---|---|")
    for s in SETS:
        rs = [r for r in rows if r["set"] == s and r["g_knee"] is not None]
        kn = [r for r in rs if r["g_knee"]]
        print(
            f"| {s} | {len(rs)} | {len(kn)} | {f(nm([r['g_s1'] for r in kn]))} |"
            f" {f(nm([r['g_s2'] for r in kn]))} | {f(nm([r['g_tk'] for r in kn]), 2)} |"
        )
    print("\n### steeper-late (negative knee) count, notes\n")
    for s in SETS:
        n = sum(1 for r in rows if r["set"] == s and r["grp_two"] and r["grp_two"]["steeper"])
        print(f"- {s}: {n}")

    print("\n### Two-slope fit per partial (pooled over a source's dynamics; notes with a knee)\n")
    print("| source | partial | fits | knee | s1 | s2 | tk s |")
    print("|---|---|---|---|---|---|---|")
    pools = {
        "iowa": ("real", lambda r: r["src"] == "iowa"),
        "vsco": ("real", lambda r: r["src"] == "vsco"),
        "karoryfer": ("real", lambda r: r["src"] == "sneakybass"),
        "swam": ("swam", lambda r: True),
        "ours": ("ours", lambda r: True),
    }
    for name, (grp, sel) in pools.items():
        for k in (0, 1, 2, 4, 6, 8, 11):
            tw = [
                p["decay"][k]["two"]
                for p in raw[grp]
                if sel(p) and p["decay"][k] and p["decay"][k]["two"]
            ]
            kn = [t for t in tw if t["knee"]]
            print(
                f"| {name} | {k + 1} | {len(tw)} | {len(kn)} | {f(nm([t['s1'] for t in kn]))} |"
                f" {f(nm([t['s2'] for t in kn]))} | {f(nm([t['tk'] for t in kn]), 2)} |"
            )

    print("\n## Gap 2: bloom\n")
    for key, title in (
        ("tpk_bb", "broadband time of first peak (ms)"),
        ("rise_bb", "broadband 10-90 % rise (ms)"),
        ("tpk_p", "median over partials 1-8 of time of first peak (ms)"),
        ("rise_p", "median over partials 1-8 of 10-90 % rise (ms)"),
    ):
        print(f"\n### {title}\n")
        print(table(rows, key))
    print("\n### spread of tpk_bb across notes (inter-quartile range, ms)\n")
    print("| set | IQR | min-max |")
    print("|---|---|---|")
    for s in SETS:
        v = np.array([r["tpk_bb"] for r in rows if r["set"] == s])
        print(
            f"| {s} | {np.percentile(v, 75) - np.percentile(v, 25):.0f} |"
            f" {v.min():.0f}-{v.max():.0f} |"
        )

    print("\n## Gap 3: 3-10 kHz in the first 5 ms\n")
    print("\n### level re broadband 120-200 ms (dB)\n")
    print(table(rows, "hf_0_5"))
    print("\n### burst: 0-5 ms minus 20-40 ms (dB)\n")
    print(table(rows, "hf_burst"))
    print("\n### time of the 1 ms peak within 0-30 ms (ms)\n")
    print(table(rows, "hf_tpk"))
    print("\n### margin of the 0-5 ms level over the recording's noise in the same band (dB)\n")
    print("| set | median margin | notes with margin > 6 dB |")
    print("|---|---|---|")
    for _src, recs in raw.items():
        by = collections.defaultdict(list)
        for r in recs:
            d = T.row(r)
            s = T.setname(d)
            nz = r["hf"].get("noise_db")
            if nz is not None:
                by[s].append(r["hf"]["hf_0_5"] - nz)
        for s in SETS:
            if s in by:
                v = np.array(by[s])
                print(f"| {s} | {np.median(v):.0f} | {np.mean(v > 6) * 100:.0f} % |")

    print("\n## Gap 4: initial sharpness (cents, 5-85 ms frame vs 0.4-0.6 s) and brightness\n")
    print("\n### sharp45\n")
    print(table(rows, "sharp45", 1))
    print("\n### sharp120\n")
    print(table(rows, "sharp120", 1))
    print("\n### late_jit (what the estimator reads where nothing changes)\n")
    print(table(rows, "sharp_jit", 1))

    def pairs(lo_set, hi_set, key_fn):
        lo = {key_fn(r): r for r in rows if r["set"] == lo_set}
        hi = {key_fn(r): r for r in rows if r["set"] == hi_set}
        return [(lo[k], hi[k]) for k in lo if k in hi]

    print("\n### Brightening with dynamics: tilt = 1-6 kHz over 0-1 kHz power, 20-300 ms (dB)\n")
    print(
        "| pair | pairs | level change dB | tilt change dB | tilt change per 10 dB level | "
        "sharp45 change |"
    )
    print("|---|---|---|---|---|---|")
    specs = [
        ("iowa pp -> ff", "iowa-pp", "iowa-ff", lambda r: (r["string"], r["midi"])),
        ("iowa pp -> mf", "iowa-pp", "iowa-mf", lambda r: (r["string"], r["midi"])),
        ("iowa mf -> ff", "iowa-mf", "iowa-ff", lambda r: (r["string"], r["midi"])),
        ("vsco v1 -> v3", "vsco-v1", "vsco-v3", lambda r: (r["midi"], r["rr"])),
        ("swam 30 -> 120", "swam-v30", "swam-v120", lambda r: r["key"]),
        ("swam 30 -> 75", "swam-v30", "swam-v75", lambda r: r["key"]),
        ("swam 75 -> 120", "swam-v75", "swam-v120", lambda r: r["key"]),
        ("ours 30 -> 120", "ours-v30", "ours-v120", lambda r: r["key"]),
        ("ours 30 -> 75", "ours-v30", "ours-v75", lambda r: r["key"]),
        ("ours 75 -> 120", "ours-v75", "ours-v120", lambda r: r["key"]),
    ]
    for name, a, b, kf in specs:
        ps = pairs(a, b, kf)
        dl = [h["peak_db"] - lo["peak_db"] for lo, h in ps]
        dt = [h["tilt"] - lo["tilt"] for lo, h in ps]
        ratio = [10 * t / dd for t, dd in zip(dt, dl, strict=True) if abs(dd) > 3]
        ds = [h["sharp45"] - lo["sharp45"] for lo, h in ps]
        print(
            f"| {name} | {len(ps)} | {f(nm(dl), 1)} | {f(nm(dt), 1)} | {f(nm(ratio), 1)} |"
            f" {f(nm(ds), 1)} |"
        )

    print("\n## Gap 5: buzz (valley fill) and beating\n")
    print(
        "\n### valley_db: 10th over 90th percentile bin power, 1-6 kHz, 20-300 ms "
        "(0 = no valleys, more negative = clean comb)\n"
    )
    print(table(rows, "valley", 1))
    print("\n### valley change with dynamics (loud minus soft, same note, dB)\n")
    for name, a, b, kf in specs:
        if (
            "->" in name
            and name.split()[-1] in ("ff", "120", "v3", "75")
            and "30" in name
            or name in ("iowa pp -> ff", "vsco v1 -> v3")
        ):
            ps = pairs(a, b, kf)
            print(
                f"- {name}: {f(nm([h['valley'] - lo['valley'] for lo, h in ps]), 1)} "
                f"({len(ps)} pairs)"
            )
    print(
        "\n### note-level noise check of the valley: share of notes whose valley is more than"
        " 6 dB above the recording noise\n"
    )
    for _src, recs in raw.items():
        by = collections.defaultdict(list)
        for r in recs:
            d = T.row(r)
            if np.isfinite(d["noise_valley"]):
                by[T.setname(d)].append(d["noise_valley"] < d["valley"] - 6)
        for s in SETS:
            if s in by:
                print(f"- {s}: {np.mean(by[s]) * 100:.0f} % ({len(by[s])} notes)")

    print(
        "\n### beating: 2-15 Hz amplitude modulation of partials 1-4 (rms dB of the detrended"
        " envelope; yes = rms > 1.0 dB and prominence > 10 on at least one partial)\n"
    )
    print("| set | notes | share with beating | median rms of the strongest | its frequency Hz |")
    print("|---|---|---|---|---|")
    for s in SETS:
        rs = [r for r in rows if r["set"] == s and r["beat_yes"] is not None]
        yes = [r for r in rs if r["beat_yes"]]
        print(
            f"| {s} | {len(rs)} | {len(yes) / max(len(rs), 1) * 100:.0f} % |"
            f" {f(nm([r['beat_rms'] for r in rs]), 2)} |"
            f" {f(nm([r['beat_f'] for r in yes]), 1)} |"
        )

    print("\n### open versus stopped\n")
    print("| set | group | n | grp_early | grp_late | tpk_bb | sharp45 | valley | beat share |")
    print("|---|---|---|---|---|---|---|---|---|")
    for s in SETS:
        for lab, flag in (("open", True), ("stopped", False)):
            rs = [r for r in rows if r["set"] == s and r["open"] is flag]
            if len(rs) < 2:
                continue
            by = [r for r in rs if r["beat_yes"] is not None]
            print(
                f"| {s} | {lab} | {len(rs)} | {f(nm([r['grp_early'] for r in rs]))} |"
                f" {f(nm([r['grp_late'] for r in rs]))} | {f(nm([r['tpk_bb'] for r in rs]))} |"
                f" {f(nm([r['sharp45'] for r in rs]), 1)} |"
                f" {f(nm([r['valley'] for r in rs]), 1)} |"
                f" {sum(r['beat_yes'] for r in by) / max(len(by), 1) * 100:.0f} % |"
            )

    print("\n### Iowa, same pitch and dynamic, open string vs stopped on another string\n")
    print(
        "| pitch (MIDI) | dyn | open string | stopped on | grp_early open / stopped |"
        " grp_late open / stopped | tpk_bb open / stopped |"
    )
    print("|---|---|---|---|---|---|---|")
    io = [r for r in rows if r["src"] == "iowa"]
    for m in (33, 38, 43):
        for dyn in ("pp", "mf", "ff"):
            op = [r for r in io if r["midi"] == m and r["layer"] == dyn and r["open"]]
            st = [r for r in io if r["midi"] == m and r["layer"] == dyn and not r["open"]]
            if op and st:
                print(
                    f"| {m} | {dyn} | {op[0]['string']} | {','.join(r['string'] for r in st)} |"
                    f" {f(op[0]['grp_early'])} / {f(nm([r['grp_early'] for r in st]))} |"
                    f" {f(op[0]['grp_late'])} / {f(nm([r['grp_late'] for r in st]))} |"
                    f" {f(op[0]['tpk_bb'])} / {f(nm([r['tpk_bb'] for r in st]))} |"
                )

    print("\n### written key 49 (69 Hz, sounding MIDI 37) and neighbours: beating\n")
    print("| set | pitch | n | beating yes | rms dB | f Hz |")
    print("|---|---|---|---|---|---|")
    for s in SETS:
        for m in (36, 37, 38):
            rs = [r for r in rows if r["set"] == s and r["midi"] == m and r["beat_yes"] is not None]
            if rs:
                print(
                    f"| {s} | {m} | {len(rs)} | {sum(r['beat_yes'] for r in rs)} |"
                    f" {f(nm([r['beat_rms'] for r in rs]), 2)} |"
                    f" {f(nm([r['beat_f'] for r in rs]), 1)} |"
                )

    extra(rows, raw)


def sign_p(k, n):
    """Two-sided exact sign-test p for k of n positive."""
    from math import comb

    if n == 0:
        return float("nan")
    tail = sum(comb(n, i) for i in range(0, min(k, n - k) + 1)) / 2**n
    return min(1.0, 2 * tail)


def paired(rows, lo, hi, key, keyfn, label=None):
    a = {keyfn(r): r for r in rows if r["set"] == lo}
    b = {keyfn(r): r for r in rows if r["set"] == hi}
    d = [
        b[k][key] - a[k][key]
        for k in a
        if k in b and np.isfinite(a[k][key]) and np.isfinite(b[k][key])
    ]
    if not d:
        return f"| {label or key} | {lo} -> {hi} | 0 | - | - | - |"
    d = np.array(d)
    k = int((d > 0).sum())
    return (
        f"| {label or key} | {lo} -> {hi} | {len(d)} | {np.median(d):+.1f} | {k} of {len(d)} |"
        f" {sign_p(k, len(d)):.3f} |"
    )


def extra(rows, raw):
    """Sections added after the onset fix: onset shift, paired dynamics, alternative estimators."""
    print("\n## Onset: corrected against the plain -40 dB detector\n")
    print("| set | notes | tail seen | onset moved by more than 5 ms | median shift ms |")
    print("|---|---|---|---|---|")
    for s in SETS[:6]:
        rs = [r for r in rows if r["set"] == s]
        sh = np.array([r["onset_ms"] - r["onset_old_ms"] for r in rs])
        tl = sum(1 for r in rs if r["tail_seen"])
        print(
            f"| {s} | {len(rs)} | {tl} | {int((np.abs(sh) > 5).sum())} |"
            f" {np.median(sh[np.abs(sh) > 5]) if (np.abs(sh) > 5).any() else 0:.1f} |"
        )

    print("\n## Pitch check\n")
    kept = collections.Counter(r.get("pitch_action") for r in rows if r["src"] != "swam")
    print(dict(kept))

    print("\n## Gap 2 again: argmax peak of the broadband envelope (ms) and IQR\n")
    print(table(rows, "tpk_bb_max"))
    print("\n| set | IQR first-peak | IQR argmax |")
    print("|---|---|---|")
    for s in SETS:
        v = np.array([r["tpk_bb"] for r in rows if r["set"] == s])
        w = np.array([r["tpk_bb_max"] for r in rows if r["set"] == s])
        iq = lambda a: np.percentile(a, 75) - np.percentile(a, 25)  # noqa: E731
        print(f"| {s} | {iq(v):.0f} | {iq(w):.0f} |")

    print("\n## Gap 4 again: instantaneous-frequency pitch offset (cents)\n")
    print("\n### sif_win, 5-85 ms power-weighted\n")
    print(table(rows, "sif_win", 1))
    print("\n### sif_early, first 20 ms of that\n")
    print(table(rows, "sif_early", 1))
    print("\n### sif_null, 200-280 ms (what the estimator reads where pitch should be steady)\n")
    print(table(rows, "sif_null", 1))
    print("\n### share of notes with sif_win above +5 cents, and |null| median\n")
    print("| set | notes | share > +5 c | IQR of sif_win | median abs null |")
    print("|---|---|---|---|---|")
    for s in SETS:
        v = np.array([r["sif_win"] for r in rows if r["set"] == s], float)
        v = v[np.isfinite(v)]
        nl = np.array([r["sif_null"] for r in rows if r["set"] == s], float)
        nl = nl[np.isfinite(nl)]
        if len(v):
            print(
                f"| {s} | {len(v)} | {np.mean(v > 5) * 100:.0f} % |"
                f" {np.percentile(v, 25):+.1f} to {np.percentile(v, 75):+.1f} |"
                f" {np.median(np.abs(nl)) if len(nl) else float('nan'):.1f} |"
            )

    print("\n## Dynamic effects as paired comparisons (same note, loud minus soft)\n")
    print("Iowa pairs share string, file range and note number. SWAM and ours pair by key.")
    print("Positive = larger in the loud note. Sign test is two-sided and exact.\n")
    print("| metric | pair | pairs | median change | loud larger | p |")
    print("|---|---|---|---|---|---|")
    ik = lambda r: (r["string"], r["prange"], r["note_idx"])  # noqa: E731
    kk = lambda r: r["key"]  # noqa: E731
    metrics = [
        ("grp_early", "early slope 5-12 dB/s (more negative = darkens faster)"),
        ("grp_late", "late slope 5-12 dB/s"),
        ("tpk_bb", "bb first peak ms"),
        ("tpk_bb_max", "bb argmax peak ms"),
        ("hf_burst", "HF burst dB"),
        ("sif_win", "sharpness cents (instant. freq.)"),
        ("sharp45", "sharpness cents (Hann frame)"),
        ("tilt", "tilt dB"),
        ("peak_db", "level dB"),
        ("valley", "valley fill dB"),
        ("beat_rms", "beat rms dB"),
    ]
    for key, lab in metrics:
        for lo, hi in (("iowa-pp", "iowa-ff"), ("iowa-pp", "iowa-mf"), ("iowa-mf", "iowa-ff")):
            print(paired(rows, lo, hi, key, ik, lab))
        for lo, hi in (("swam-v30", "swam-v120"), ("ours-v30", "ours-v120")):
            print(paired(rows, lo, hi, key, kk, lab))
        print(paired(rows, "vsco-v1", "vsco-v3", key, lambda r: (r["midi"], r["rr"]), lab))

    print("\n## Gap 1 by floor kind (Iowa: gated parents have a lower-bound floor)\n")
    print("| set | kind | notes | early | late | knee share |")
    print("|---|---|---|---|---|---|")
    for s in ("iowa-pp", "iowa-mf", "iowa-ff"):
        for lab, flag in (("noise floor", False), ("gated", True)):
            rs = [r for r in rows if r["set"] == s and bool(r["gated"]) is flag]
            kn = [r for r in rs if r["g_knee"] is not None]
            print(
                f"| {s} | {lab} | {len(rs)} | {f(nm([r['grp_early'] for r in rs]))} |"
                f" {f(nm([r['grp_late'] for r in rs]))} |"
                f" {sum(bool(r['g_knee']) for r in kn)} of {len(kn)} |"
            )

    print("\n## Gap 5: beat frequency pile-up at the 2 Hz band edge\n")
    print("| set | beating notes | strongest line below 2.3 Hz | share |")
    print("|---|---|---|---|")
    for s in SETS:
        yes = [r for r in rows if r["set"] == s and r["beat_yes"]]
        if yes:
            ed = sum(1 for r in yes if r["beat_f"] < 2.3)
            print(f"| {s} | {len(yes)} | {ed} | {ed / len(yes) * 100:.0f} % |")
    print("\n| set | notes | beating, strongest line above 2.5 Hz | share of notes |")
    print("|---|---|---|---|")
    for s in SETS:
        rs = [r for r in rows if r["set"] == s and r["beat_yes"] is not None]
        ok = [r for r in rs if r["beat_yes"] and r["beat_f"] > 2.5]
        if rs:
            print(f"| {s} | {len(rs)} | {len(ok)} | {len(ok) / len(rs) * 100:.0f} % |")


if __name__ == "__main__":
    main()
