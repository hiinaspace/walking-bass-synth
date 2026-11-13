"""Print the markdown tables used in docs/swam-pizz-controls.md from the cached tables."""

from __future__ import annotations

import json

import numpy as np

from refgap.render import CACHE


def T(name):
    return json.loads((CACHE / "tables" / f"{name}.json").read_text())


def total(pl):
    return 10 * np.log10(np.sum(10 ** (np.array(pl) / 10)))


def t_grid():
    o = T("interf")["notes"]
    print(
        "| key | vel | diff 20-150 ms (dB) | diff 150-500 ms (dB) | pitch 0 / def / max (cents) |"
        " slope 5-12 0 / def / max (dB/s) | ripple 0 / def / max (dB) |"
    )
    print("|---|---|---|---|---|---|---|")
    for _nk, r in o.items():
        f = r["feat"]
        d = r["diff"]["default"]
        print(
            f"| {r['key']} | {r['vel']} | {d[3][4]:.0f} | {d[5][4]:.0f} | "
            + " / ".join(f"{f[s]['cents_20_100']:.0f}" for s in ("0", "default", "max"))
            + " | "
            + " / ".join(f"{f[s]['hi_early']:.0f}" for s in ("0", "default", "max"))
            + " | "
            + " / ".join(f"{f[s]['wobble_db']:.1f}" for s in ("0", "default", "max"))
            + " |"
        )


def t_sweep_ctrl():
    sw = T("interf")["sweep"]
    print("| note | value | 0 | 0.2 | 0.4 | 0.5 | 0.6 | 0.8 (default) | 1.0 |")
    print("|---|---|---|---|---|---|---|---|---|")
    vals = ["0.0", "0.2", "0.4", "0.5", "0.6", "0.8", "1.0"]
    for nk in ("52_90", "49_120", "46_120", "40_90"):
        for lab, key, fmt in (
            ("pitch (cents)", "cents_20_100", "{:.0f}"),
            ("slope 5-12 (dB/s)", "hi_early", "{:.0f}"),
            ("ripple (dB)", "wobble_db", "{:.1f}"),
        ):
            print(
                f"| {nk} | {lab} | " + " | ".join(fmt.format(sw[v][nk][key]) for v in vals) + " |"
            )


def t_thr():
    ex = T("extra")
    print("Open E (key 40), default minus interference 0, difference re signal at 150-500 ms:\n")
    print("| vel | " + " | ".join(str(r[1]) for r in ex["thr40"]) + " |")
    print("|---|" + "---|" * len(ex["thr40"]))
    print("| dB | " + " | ".join(f"{r[3]:.0f}" for r in ex["thr40"]) + " |")
    print()
    print("| key | vel 30 | 50 | 70 | 90 | 110 |")
    print("|---|---|---|---|---|---|")
    for key in (40, 42, 45, 47, 50, 55):
        rr = [r for r in ex["map"] if r[0] == key]
        print(f"| {key} | " + " | ".join(f"{r[3]:.0f}" for r in rr) + " |")


def t_rep():
    rep = T("interf")["rep"]
    print(
        "| setting | key | first 4 ms corr, mean (min) | 100-600 ms corr, mean (min) | "
        "ripple range (dB) | pitch range (cents) | partial 5 at 0.5-0.7 s range (dB) |"
    )
    print("|---|---|---|---|---|---|---|")
    for s in ("0", "default", "max"):
        for key in ("52", "40"):
            r = rep[s][key]
            print(
                f"| {s} | {key} | {r['corr_first4ms'][0]:.2f} ({r['corr_first4ms'][1]:.2f}) | "
                f"{r['corr_100_600ms'][0]:.2f} ({r['corr_100_600ms'][1]:.2f}) | "
                f"{min(r['wobble']):.2f}-{max(r['wobble']):.2f} | "
                f"{min(r['cents']):.1f}-{max(r['cents']):.1f} | "
                f"{min(r['p5_late']):.2f}-{max(r['p5_late']):.2f} |"
            )


def t_sweep():
    sw = T("sweep")
    for key in (40, 52):
        d, z = sw[f"{key}_default"], sw[f"{key}_i0"]
        print(f"\nKey {key}:\n")
        print(
            "| vel | level 100-200 ms (dBFS) | 3-10 kHz 0-5 ms (dBFS) | same re level (dB) | "
            "pitch def / int0 (cents) | slope 5-12 def / int0 (dB/s) | "
            "5-12 vs 1-4 at 20-40 ms (dB) |"
        )
        print("|---|---|---|---|---|---|---|")
        for a, b in zip(d, z, strict=True):
            br = total(a["pl_early"][4:]) - total(a["pl_early"][:4])
            print(
                f"| {a['vel']} | {a['lvl_100_200']:.1f} | {a['hf_0_5']:.1f} | "
                f"{a['hf_0_5_re_steady']:.1f} | "
                f"{a['cents_20_100']:.1f} / {b['cents_20_100']:.1f} | "
                f"{a['hi_early']:.0f} / {b['hi_early']:.0f} | {br:.1f} |"
            )


def t_dev():
    sw = T("sweep")
    for key in (40, 52):
        rows = sw[f"{key}_default"]
        ref = rows[-1]["pl_early"]
        print(
            f"\nKey {key}, partial level at 20-40 ms re velocity 127, minus the change of the "
            "total (dB; blank = under -75 dB):\n"
        )
        print("| vel | " + " | ".join(str(k) for k in range(1, 13)) + " |")
        print("|---|" + "---|" * 12)
        for r in rows:
            if r["vel"] not in (10, 30, 60, 90, 100, 115):
                continue
            c = total(r["pl_early"]) - total(ref)
            cells = []
            for k in range(12):
                if r["pl_early"][k] < -75 or ref[k] < -75:
                    cells.append("")
                else:
                    cells.append(f"{r['pl_early'][k] - ref[k] - c:.0f}")
            print(f"| {r['vel']} | " + " | ".join(cells) + " |")


def t_hf():
    ex = T("extra")
    print("| vel | " + " | ".join(str(int(r[0])) for r in ex["hf52"]) + " |")
    print("|---|" + "---|" * len(ex["hf52"]))
    print("| 3-10 kHz 0-5 ms (dBFS) | " + " | ".join(f"{r[1]:.1f}" for r in ex["hf52"]) + " |")
    print("| level 100-200 ms (dBFS) | " + " | ".join(f"{r[3]:.1f}" for r in ex["hf52"]) + " |")


def t_k49():
    ex = T("extra")
    print(
        "| setting | vel | ripple p4 / p5 / p6 / p7 / p8 (dB) | "
        "line near p6: offset (Hz), level re p6 (dB) |"
    )
    print("|---|---|---|---|")
    for tag, lab in (
        ("f_k49", "default"),
        ("f_k49_res0", "string res 0, open 0"),
        ("f_k49_i0", "interference 0"),
    ):
        for r in ex[tag]:
            rip = " / ".join(f"{r['rip'][k][0]:.1f}" for k in (3, 4, 5, 6, 7))
            d = r["doublet6"]
            print(f"| {lab} | {r['vel']} | {rip} | {d[1]:+.1f}, {d[0]:.0f} |")


def t_ctrl():
    c = T("ctrl")
    keys = ["49_120", "52_120", "40_90", "61_90", "55_60"]
    d = c["default"]
    print(
        "| control (raw index) | value | level 100-200 ms | decay 0.1-0.6 s | 5-12 vs 1-4 | "
        "3-10 kHz first 5 ms | pitch (cents) | bloom (dB) |"
    )
    print("|---|---|---|---|---|---|---|---|")
    names = {
        "pos": "Bow/Pizz Position (4)",
        "pizz_tone": "Pizz/C.Legno Tone (28)",
        "string_res": "String Resonance (34)",
        "instrument": "Instrument (24)",
        "attack_control": "Attack Control (82)",
        "strings_model": "Strings Model (94)",
        "random_finger": "Random Finger (100)",
        "open_strings": "Open Strings (35)",
    }
    for n, lab in names.items():
        for v in (0, 1):
            r = c[f"{n}_{v}"]
            cells = []
            for fn in (
                lambda a, b: a["lvl_100_200"] - b["lvl_100_200"],
                lambda a, b: (
                    -((a["lvl_100_200"] - a["lvl_500_700"]) - (b["lvl_100_200"] - b["lvl_500_700"]))
                ),
                lambda a, b: a["early_hi_lo_db"] - b["early_hi_lo_db"],
                lambda a, b: a["hf_0_5"] - b["hf_0_5"],
                lambda a, b: a["cents_20_100"] - b["cents_20_100"],
                lambda a, b: a["bloom_db"] - b["bloom_db"],
            ):
                vals = [fn(r[k], d[k]) for k in keys]
                cells.append(f"{np.median(vals):+.1f} ({min(vals):+.1f} to {max(vals):+.1f})")
            print(f"| {lab} | {v} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    for f in (t_grid, t_sweep_ctrl, t_thr, t_rep, t_sweep, t_dev, t_hf, t_k49, t_ctrl):
        print(f"\n### {f.__name__}\n")
        f()
