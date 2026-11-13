# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "scipy", "soundfile", "matplotlib", "pyloudnorm", "mido"]
# ///
"""Print the summary tables of the legato measurements from the features that
`legato.py analyze` wrote (one directory per instrument).

    uv run tools/swam/legato_summary.py cache/refs/swam/legato/feat [cache/refs/synth/legato/feat]

With two directories every table is printed for both (first = reference, second = our synth).
Class codes: S slide, J jump (fast slide, < 40 ms), P pluck (new attack, held note gone),
L layer (new note, held note keeps ringing), R replace (soft new note, held note damped),
. nothing audible.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from legato import classify

CODE = {
    "slide": "S",
    "jump": "J",
    "pluck": "P",
    "layer": "L",
    "replace": "R",
    "ignored": ".",
}


def load(d: Path, grid: str) -> list[dict]:
    f = d / f"{grid}.features.json"
    if not f.exists():
        return []
    rows = json.loads(f.read_text())
    for r in rows:
        if "notes" not in r:
            r["cls"] = classify(r, r)
    return rows


def code(r: dict) -> str:
    return CODE[r["cls"]]


def grid_table(rows, rk, ck, label=""):
    if not rows:
        print("(no data)")
        return
    cols = sorted({r[ck] for r in rows})
    print(f"{label}rows {rk}, columns {ck}")
    print("      " + " ".join(f"{c:>3}" for c in cols))
    for rv in sorted({r[rk] for r in rows}):
        cells = []
        for cv in cols:
            m = [r for r in rows if r[rk] == rv and r[ck] == cv]
            cells.append(code(m[0]) if m else " ")
        print(f"{rv:>5} " + " ".join(f"{c:>3}" for c in cells))


def dur_table(rows, ivs, vss):
    print(
        "slide time in ms (10-90 % span / 0.8), only where the class is slide or jump"
    )
    print("iv\\vs " + " ".join(f"{v:>5}" for v in vss))
    for iv in ivs:
        cells = []
        for v in vss:
            m = [
                r
                for r in rows
                if r["iv"] == iv and r["vs"] == v and r["cls"] in ("slide", "jump")
            ]
            cells.append(
                f"{m[0]['dur'] * 1000:5.0f}" if m and "dur" in m[0] else "    -"
            )
        print(f"{iv:+5d} " + " ".join(cells))


def threshold(rows):
    print(
        "lowest second velocity that is a new pluck (all slower ones slide), per held velocity"
    )
    for iv in sorted({r["iv"] for r in rows}):
        out = []
        for vh in sorted({r["vh"] for r in rows}):
            m = sorted(
                (r for r in rows if r["iv"] == iv and r["vh"] == vh),
                key=lambda r: r["vs"],
            )
            cls = [(r["vs"], r["cls"]) for r in m]
            last_slide = max(
                (v for v, c in cls if c in ("slide", "jump")), default=None
            )
            first_pluck = min(
                (
                    v
                    for v, c in cls
                    if c in ("pluck", "layer") and v > (last_slide or 0)
                ),
                default=None,
            )
            out.append(f"vh{vh}: last slide {last_slide}, first pluck {first_pluck}")
        print(f"  iv {iv:+d}: " + "; ".join(out))


def windows(rows):
    by = defaultdict(dict)
    for r in rows:
        by[r["ph"]][r["ps"]] = r["cls"]
    print("held -> contiguous slide window (lowest..highest target, then offsets)")
    for ph in sorted(by):
        m = by[ph]
        lo = hi = ph
        while m.get(lo - 1) in ("slide", "jump"):
            lo -= 1
        while m.get(hi + 1) in ("slide", "jump"):
            hi += 1
        print(f"  {ph}: {lo}..{hi}  ({lo - ph:+d}/{hi - ph:+d})")


def two_col(fn, ref, syn, *a):
    print("== reference")
    fn(ref, *a)
    if syn is not None:
        print("== this synth")
        fn(syn, *a)


def timing(rows):
    for iv in sorted({r["iv"] for r in rows}):
        for vs in sorted({r["vs"] for r in rows}):
            m = sorted(
                (r for r in rows if r["iv"] == iv and r["vs"] == vs),
                key=lambda r: r["dt"],
            )
            lab = f"{iv:+d}" if isinstance(iv, int) else iv
            print(
                f"  iv {lab} vs {vs:>2}: " + " ".join(f"{r['dt']}:{code(r)}" for r in m)
            )


def gap(rows):
    for iv in sorted({r["iv"] for r in rows}):
        for vs in sorted({r["vs"] for r in rows}):
            m = sorted(
                (r for r in rows if r["iv"] == iv and r["vs"] == vs),
                key=lambda r: r["h_off"] - r["dt"],
            )
            print(
                f"  iv {iv:+d} vs {vs:>3}: "
                + " ".join(
                    f"{r['h_off'] - r['dt']:+d}:{code(r)}{r.get('dur', 0) * 1000:.0f}"
                    for r in m
                )
            )


def release(rows):
    print("second key released while the first is held: pitch returns to the held key")
    print("id  class  pitch at release  return t50/t90 ms  return span ms")
    for r in rows:
        if "ret_dur" not in r or r["ret_dur"] != r["ret_dur"]:
            continue
        print(
            f"  {r['id']:22s} {code(r)} {r['p_off']:6.2f}  {r['ret_t50'] * 1000:5.0f} {r['ret_t90'] * 1000:5.0f}  {r['ret_dur'] * 1000:5.0f}"
        )


def chains(rows):
    for r in rows:
        ns = r["notes"]
        s = " | ".join(
            f"{n['pitch']}v{n['vel']} {'new' if n['pluck_db'] >= 12 else 'leg'} "
            f"{n['p_pre']:.1f}>{n['p_post']:.1f}"
            + (f" {n['dur'] * 1000:.0f}ms" if "dur" in n else "")
            for n in ns[1:6]
        )
        print(f"  {r['id']:28s} {s}")


def main() -> int:
    ref = Path(sys.argv[1])
    syn = Path(sys.argv[2]) if len(sys.argv) > 2 else None

    def both(grid):
        return load(ref, grid), (load(syn, grid) if syn else None)

    for g in (
        "grid_ls_vel_up",
        "grid_ls_vel_down",
        "grid_ls_vel_held",
        "grid_ls_reg_vel",
    ):
        print(f"\n### {g}")
        r, s = both(g)
        rk, ck = (
            ("vh", "vs")
            if g == "grid_ls_vel_held"
            else (("ph", "iv") if g == "grid_ls_reg_vel" else ("iv", "vs"))
        )
        if g in ("grid_ls_vel_held", "grid_ls_reg_vel"):
            for sub in sorted(
                {x["iv" if g == "grid_ls_vel_held" else "vs"] for x in r}
            ):
                key = "iv" if g == "grid_ls_vel_held" else "vs"
                two_col(
                    lambda rows, k=key, sv=sub, a=rk, b=ck: grid_table(
                        [x for x in rows if x[k] == sv], a, b, f"{k}={sv}: "
                    ),
                    r,
                    s,
                )
        else:
            two_col(grid_table, r, s, rk, ck)
    print("\n### slide time")
    r_up, s_up = both("grid_ls_vel_up")
    r_dn, s_dn = both("grid_ls_vel_down")
    vss = [1, 5, 10, 20, 30, 45]
    two_col(lambda rows: dur_table(rows, (1, 2, 3, 4), vss), r_up, s_up)
    two_col(lambda rows: dur_table(rows, (-1, -2, -3), vss), r_dn, s_dn)
    print("\n### threshold (grid_ls_thresh)")
    r, s = both("grid_ls_thresh")
    two_col(threshold, r, s)
    print("\n### windows (grid_ls_reg_dense)")
    r, s = both("grid_ls_reg_dense")
    two_col(windows, r, s)
    print("\n### held-note age (grid_ls_time, grid_ls_time_long)")
    for g in ("grid_ls_time", "grid_ls_time_long"):
        r, s = both(g)
        if g == "grid_ls_time_long":
            for x in (r, s):
                for row in x or []:
                    row["iv"] = f"vh{row['vh']}"
        two_col(timing, r, s)
    print(
        "\n### key-up gap (grid_ls_gap, grid_ls_gap_fine); +n = held key up n ms after the second went down"
    )
    for g in ("grid_ls_gap", "grid_ls_gap_fine"):
        r, s = both(g)
        two_col(gap, r, s)
    print("\n### release of the second key (grid_ls_rel, grid_ls_reloff)")
    for g in ("grid_ls_rel", "grid_ls_reloff"):
        r, s = both(g)
        two_col(release, r, s)
    print("\n### chains and trills (grid_ls_chain)")
    r, s = both("grid_ls_chain")
    two_col(chains, r, s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
