# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "scipy", "soundfile", "matplotlib", "pyloudnorm", "mido"]
# ///
"""Measure how a rendered instrument turns overlapping notes into slides, hammer-ons and plucks.

Works on WAVs rendered from the grid_ls_* files in corpus/midi/ (cases laid out by
tools/corpus/src/wbs_corpus/legato.py). Black-box: audio only.

    uv run tools/swam/legato.py selftest
    uv run tools/swam/legato.py analyze GRID WAV [--out DIR]     # features.json + printed table
    uv run tools/swam/legato.py plot GRID WAV --out DIR [--filter SUBSTR]

Per case it reports the pitch trajectory around the second note-on, a transient ("pluck")
score and level changes; `classify` turns those into slide / jump / pluck / ignored.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools" / "analysis" / "src"))
sys.path.insert(0, str(REPO / "tools" / "corpus" / "src"))

import soundfile as sf
from bassmeter.track import track_f0
from scipy.signal import butter, sosfiltfilt
from wbs_corpus import legato as grids

E1_HZ = 41.2034446141
HOP = 0.0025  # tracker hop, s
PRE = 0.1  # audio kept before each case start, s


def st_of(f):
    """Written-pitch semitones (40 = E1 = 41.2 Hz) from Hz."""
    return 40.0 + 12.0 * np.log2(np.asarray(f) / E1_HZ)


# ---------------------------------------------------------------- features


def hf_env_db(
    x: np.ndarray, sr: int, lo: float = 600.0, hi: float = 5000.0, frame=0.004
):
    """Band-limited RMS envelope in dB, 4 ms frames: the pluck click lives up here."""
    sos = butter(4, [lo, hi], btype="band", fs=sr, output="sos")
    y = sosfiltfilt(sos, x)
    n = int(frame * sr)
    m = len(y) // n
    r = np.sqrt((y[: m * n].reshape(m, n) ** 2).mean(axis=1) + 1e-20)
    return np.arange(m) * frame + frame / 2, 20 * np.log10(r)


def pluck_score(t, hf, ts: float, win=(-0.004, 0.05), base_win=(-0.08, -0.02)):
    """Rise (dB) of the HF envelope in [ts+win] over the median of the HF envelope in
    [ts+base_win] (default 60 ms before; chains and trills use the 10 ms before)."""
    base = np.median(hf[(t > ts + base_win[0]) & (t < ts + base_win[1])])
    seg = hf[(t > ts + win[0]) & (t < ts + win[1])]
    return float(seg.max() - base) if len(seg) else float("nan")


def step_score(t, hf, ts: float, win=(-0.004, 0.04), lag=2):
    """Largest rise (dB) of the HF envelope between frames `lag` apart (8 ms) inside the
    window: a pluck is an abrupt jump, a slide or a decay is not."""
    sel = (t > ts + win[0]) & (t < ts + win[1])
    h = hf[sel]
    return float((h[lag:] - h[:-lag]).max()) if len(h) > lag else float("nan")


def crossing_times(t, p, p0, p1, fracs=(0.1, 0.5, 0.9)):
    """First times at which the pitch has covered `frac` of the way from p0 to p1 (monotone
    first crossing; NaN when never reached)."""
    out = []
    prog = (p - p0) / (p1 - p0)
    for f in fracs:
        idx = np.where(prog >= f)[0]
        out.append(float(t[idx[0]]) if len(idx) else float("nan"))
    return out


def band_db(x: np.ndarray, sr: int, st: float, times: np.ndarray, win: float = 0.12):
    """Energy (dB) at the fundamental of written pitch `st`, Hann window `win` s centred on each
    time in `times` (s from the segment start). Resolves intervals of a fourth or more at
    E1-A2; closer pairs rely on the f0 tracker."""
    n = int(win * sr)
    w = np.hanning(n)
    f1 = E1_HZ * 2 ** ((st - 40) / 12)
    k = np.arange(n) / float(sr)
    ker = [w * np.exp(-2j * np.pi * f1 * k)]
    out = np.full(len(times), np.nan)
    for i, tc in enumerate(times):
        a = round(tc * sr) - n // 2
        if a < 0 or a + n > len(x):
            continue
        seg = x[a : a + n]
        e = sum(abs(seg @ kk) ** 2 for kk in ker)
        out[i] = 10 * np.log10(e + 1e-20)
    return out


def segment(x, sr, t0_ms, length_ms):
    a = int((t0_ms / 1000 - PRE) * sr)
    b = int((t0_ms + length_ms) / 1000 * sr)
    return x[a:b]


def analyse_pair(seg: np.ndarray, sr: int, meta: dict) -> dict:
    """Features for a two-note case. Times are seconds relative to the case start."""
    tr = track_f0(seg, sr, hop_s=HOP)
    t = tr.t - PRE
    p = st_of(np.where(np.isnan(tr.f0), 1.0, tr.f0))
    p = np.where(np.isnan(tr.f0), np.nan, p)
    ts = meta["dt"] / 1000
    hs = meta["s_off"] / 1000
    th, hp = hf_env_db(seg, sr)
    th = th - PRE
    pre = np.nanmedian(p[(t > ts - 0.12) & (t < ts - 0.02)])
    fin = np.nanmedian(p[(t > max(ts + 0.05, hs - 0.25)) & (t < hs - 0.03)])
    p_off = float(np.nanmedian(p[(t > hs - 0.02) & (t < hs)]))
    p_rel = {
        f"p_rel{int(d * 1000)}": float(
            np.nanmedian(p[(t > hs + d - 0.01) & (t < hs + d + 0.01)])
        )
        for d in (0.05, 0.1, 0.2, 0.4, 0.8)
        if hs + d + 0.01 < t[-1]
    }
    ps = meta["ps"]
    res = dict(
        p_pre=float(pre),
        p_fin=float(fin),
        pluck_db=pluck_score(th, hp, ts),
        step_db=step_score(th, hp, ts),
        reaches_target=bool(abs(fin - ps) < 0.5),
        p_off=p_off,
        **p_rel,
    )
    if abs(fin - pre) > 0.3:
        sel = (t > ts - 0.02) & (t < hs)
        c10, c50, c90 = crossing_times(t[sel], p[sel], pre, fin)
        res |= {"t10": c10 - ts, "t50": c50 - ts, "t90": c90 - ts}
        res["dur"] = (c90 - c10) / 0.8
        res["start"] = c10 - ts - 0.1 * res["dur"]
        g = p[(t > c10 - 0.01) & (t < c90 + 0.01)]
        smooth = len(g) > 2 and not np.isnan(g).any() and np.abs(np.diff(g)).max() < 0.5
        res["glide_ok"] = bool(smooth or (len(g) > 2 and res["dur"] < 0.04))
    ho = meta["h_off"] / 1000
    if ho > hs + 0.3 and abs(p_off - meta["ph"]) > 0.3:
        # S released while H is still held: how the pitch gets back to H
        sel = (t > hs - 0.01) & (t < hs + 0.4)
        c10, c50, c90 = crossing_times(t[sel], p[sel], p_off, meta["ph"])
        res["ret_pluck_db"] = pluck_score(th, hp, hs)
        res["ret_t10"], res["ret_t50"], res["ret_t90"] = c10 - hs, c50 - hs, c90 - hs
        res["ret_dur"] = (c90 - c10) / 0.8
    tb = np.arange(0.0, hs, 0.005) + PRE
    eh = band_db(seg, sr, meta["ph"], tb)
    es = band_db(seg, sr, meta["ps"], tb)
    tb = tb - PRE

    def at(e, tt):
        return float(e[np.argmin(abs(tb - tt))])

    res |= {
        "eh_pre": at(eh, ts - 0.06),
        "eh_post": at(eh, ts + 0.2),
        "es_pre": at(es, ts - 0.06),
        "es_post": at(es, ts + 0.2),
    }
    lv = tr.level_db
    res["lvl_pre"] = float(np.nanmedian(lv[(t > ts - 0.08) & (t < ts - 0.02)]))
    res["lvl_post"] = float(np.nanmedian(lv[(t > hs - 0.25) & (t < hs - 0.03)]))
    return res, (t, p, tr.level_db, th, hp)


PLUCK_STEP_DB = 12.0  # abrupt HF rise that marks a new pluck (slides stay below ~10 dB)
SLIDE_MIN_S = (
    0.06  # pitch transitions at least this long are slides (plucks glide in ~25 ms)
)
PLUCK_DB = 15.0  # or a rise over the previous HF level this large


def classify(f: dict, meta: dict) -> str:
    """slide: smooth pitch glide to the new note, no pluck; jump: the same in under 40 ms
    (hammer-on/pull-off); pluck: new attack with the held note gone; layer: new note while the
    held note keeps ringing (other string); replace: soft new note with the held note damped but
    no glide; ignored: nothing audible. The held note's fate (eh_*) is only measurable for
    intervals of 4 semitones or more."""
    wide = abs(meta["iv"]) >= 4
    damped = (not wide) or (f["eh_post"] - f["eh_pre"] < -10)
    glide = f["reaches_target"] and "dur" in f and f.get("glide_ok", False)
    loud = f["step_db"] >= PLUCK_STEP_DB or f["pluck_db"] >= PLUCK_DB
    if glide and f["dur"] >= SLIDE_MIN_S:
        return "slide"
    if loud:
        return "pluck" if damped else "layer"
    if glide:
        return "jump" if f["dur"] < 0.04 else "slide"
    if f["es_post"] - f["es_pre"] > 12:
        return "replace" if damped else "layer"
    return "ignored"


def load_mono(path: Path):
    x, sr = sf.read(str(path), dtype="float64", always_2d=True)
    return x.mean(axis=1), int(sr)


def analyse_seq(seg: np.ndarray, sr: int, case) -> tuple[dict, tuple]:
    """Per-note features for a chain or trill: for each note-on after the first, the pluck
    score, the pitch just before it, the pitch it settles on and the time the pitch takes to get
    there (10-90 %)."""
    tr = track_f0(seg, sr, hop_s=HOP)
    t = tr.t - PRE
    p = np.where(np.isnan(tr.f0), np.nan, st_of(np.where(np.isnan(tr.f0), 1.0, tr.f0)))
    th, hp = hf_env_db(seg, sr)
    th = th - PRE
    ons = sorted(n.on / 1000 for n in case.notes)
    rows = []
    for i, n in enumerate(sorted(case.notes, key=lambda n: n.on)):
        on = n.on / 1000
        nxt = ons[i + 1] if i + 1 < len(ons) else on + 0.5
        pre = (
            float(np.nanmedian(p[(t > on - 0.04) & (t < on - 0.005)]))
            if i
            else float("nan")
        )
        post = float(np.nanmedian(p[(t > nxt - 0.05) & (t < nxt - 0.005)]))
        row = {
            "i": i,
            "pitch": n.pitch,
            "vel": n.vel,
            "on": on,
            "pluck_db": pluck_score(th, hp, on, base_win=(-0.012, -0.004)),
            "p_pre": pre,
            "p_post": post,
            "reaches": bool(abs(post - n.pitch) < 0.5),
        }
        if i and abs(post - pre) > 0.3:
            sel = (t > on - 0.02) & (t < nxt)
            c10, _c50, c90 = crossing_times(t[sel], p[sel], pre, post)
            row["dur"] = (c90 - c10) / 0.8
            row["start"] = c10 - on
        rows.append(row)
    return {"notes": rows}, (t, p, tr.level_db, th, hp)


def analyze_grid(grid: str, wav: Path, filt: str = ""):
    fn, kind = grids.GRIDS[grid]
    cases = grids.layout(fn())
    x, sr = load_mono(wav)
    out = []
    for c, t0 in cases:
        if filt and filt not in c.id:
            continue
        seg = segment(x, sr, t0, c.length)
        if kind == "seq":
            feats, curves = analyse_seq(seg, sr, c)
        else:
            feats, curves = analyse_pair(seg, sr, c.meta)
            feats["cls"] = classify(feats, c.meta)
        out.append((c, feats, curves))
    return out


# ---------------------------------------------------------------- selftest


def synth_glide(sr, dur, p0, p1, d_s, t_start, shape="lin", n=10, t60=3.0):
    """Harmonic decaying tone whose pitch glides p0 -> p1 (semitones, written scale) over
    d_s seconds from t_start. shape lin = linear in semitones."""
    t = np.arange(int(dur * sr)) / float(sr)
    u = (
        np.clip((t - t_start) / max(d_s, 1e-6), 0, 1)
        if d_s > 0
        else (t >= t_start) * 1.0
    )
    p = p0 + (p1 - p0) * u
    f = E1_HZ * 2 ** ((p - 40) / 12)
    ph = 2 * np.pi * np.cumsum(f) / float(sr)
    env = 10 ** (-3 * t / t60)
    y = sum(env**1.0 * np.sin(k * ph) / k**0.8 for k in range(1, n + 1))
    return t, y / np.abs(y).max() * 0.3, p


def selftest() -> int:
    sr = 48000
    ok = True
    print(
        "synthetic glides, written 52 -> 54 (also -2, +7), linear in semitones, start 0.5 s"
    )
    print("true D    measured D  err%   start err ms   rms err cents (during glide)")
    for dd in (0.0, 0.02, 0.05, 0.1, 0.3, 0.8, 1.5):
        for p1 in (54.0, 50.0, 59.0):
            t, y, ptrue = synth_glide(sr, 3.5, 52.0, p1, dd, 0.5)
            tr = track_f0(y, sr, hop_s=HOP)
            p = st_of(tr.f0)
            sel = (tr.t > 0.3) & (tr.t < 0.5 + dd + 0.5)
            ptr = np.interp(tr.t, t, ptrue)
            err = np.nanmean(((p - ptr)[sel] * 100) ** 2) ** 0.5
            c10, _c50, c90 = crossing_times(tr.t[tr.t > 0.3], p[tr.t > 0.3], 52.0, p1)
            md = (c90 - c10) / 0.8
            st = c10 - 0.1 * md - 0.5
            if dd == 0.0:
                print(
                    f"step {p1 - 52:+.0f} st: measured 10-90 width {(c90 - c10) * 1000:.1f} ms"
                )
                continue
            e = 100 * (md - dd) / dd
            print(
                f"{dd:6.3f} {p1 - 52:+3.0f}st {md:8.3f} {e:6.1f}  {st * 1000:7.1f}  {err:7.1f}"
            )
            if dd >= 0.1 and abs(e) > 10:
                ok = False
    print("PASS" if ok else "FAIL: duration error above 10 % for D >= 100 ms")
    return 0 if ok else 1


# ---------------------------------------------------------------- plots


def plot_grid(
    grid: str, wav: Path, out: Path, filt: str, ncol: int = 5, per_page: int = 20
):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    res = analyze_grid(grid, wav, filt)
    out.mkdir(parents=True, exist_ok=True)
    for pg in range(0, len(res), per_page):
        chunk = res[pg : pg + per_page]
        nrow = (len(chunk) + ncol - 1) // ncol
        fig, axs = plt.subplots(
            nrow, ncol, figsize=(4.4 * ncol, 2.6 * nrow), squeeze=False
        )
        for ax, (c, f, (t, p, _lv, th, hp)) in zip(axs.flat, chunk, strict=False):
            ax.plot(t, p, ".", ms=1.5)
            for n in c.notes:
                ax.axvline(n.on / 1000, color="g", lw=0.5)
                ax.axvline(n.off / 1000, color="r", lw=0.4, ls=":")
            ax.set_xlim(0, c.length / 1000)
            ps = [n.pitch for n in c.notes]
            ax.set_ylim(min(ps) - 1.5, max(ps) + 1.5)
            ax.set_title(f"{c.id} {f.get('cls', '')}", fontsize=8)
            ax2 = ax.twinx()
            ax2.plot(th, hp, color="orange", lw=0.4)
            ax2.set_ylim(-130, -20)
            ax2.tick_params(labelsize=5)
            ax.tick_params(labelsize=6)
            ax.grid(alpha=0.3)
        fig.tight_layout()
        fig.savefig(out / f"{grid}_{pg // per_page:02d}.png", dpi=55)
        plt.close(fig)


def shape_report(grid: str, wav: Path, filt: str) -> None:
    """Slide-curve shape: progress in semitones and in string position (2**(-p/12)) against time
    normalised to the 5-95 % span; RMS departure from a straight line for both."""
    print(
        "case  dur5-95(ms)  rms_lin_semitone  rms_lin_position  progress_in_semitones at 10..90 % of time"
    )
    for c, f, (t, p, _lv, _th, _hp) in analyze_grid(grid, wav, filt):
        if "dur" not in f:
            continue
        p0, p1, ts = f["p_pre"], f["p_fin"], c.meta["dt"] / 1000
        sel = (t > ts - 0.02) & (t < c.meta["s_off"] / 1000) & ~np.isnan(p)
        tt, pp = t[sel], p[sel]
        gs = (pp - p0) / (p1 - p0)
        x = 2.0 ** (-pp / 12.0)
        gx = (x - 2.0 ** (-p0 / 12.0)) / (2.0 ** (-p1 / 12.0) - 2.0 ** (-p0 / 12.0))
        i5, i95 = np.argmax(gs >= 0.05), np.argmax(gs >= 0.95)
        if i95 <= i5 + 3:
            continue
        ta, tb = tt[i5], tt[i95]
        win = slice(i5, i95 + 1)
        u = (tt[win] - ta) / (tb - ta)
        out = []
        for g in (gs, gx):
            ref = np.interp(u, [0, 1], [g[i5], g[i95]])
            out.append(float(np.sqrt(np.mean((g[win] - ref) ** 2))))
        marks = " ".join(
            f"{np.interp(q, u, gs[win]):.2f}" for q in np.arange(0.1, 1.0, 0.2)
        )
        print(
            f"{c.id:22s} {1000 * (tb - ta):7.0f} {out[0]:8.3f} {out[1]:8.3f}   {marks}"
        )


def level_report(grid: str, wav: Path, solo_wav: Path, filt: str) -> None:
    """Level of slide cases minus the level of the held note played alone (held 52, velocity
    100), at fixed times after the second note-on: does a slide change the level."""
    solo = {c.id: curves for c, _f, curves in analyze_grid("grid_ls_solo", solo_wav)}
    t0, _p0, lv0, _th, _hp = solo["solo_52_v100"]
    ref = {
        d: float(np.nanmedian(lv0[(t0 > 0.4 + d - 0.02) & (t0 < 0.4 + d + 0.02)]))
        for d in (-0.05, 0.1, 0.3, 0.6, 1.0)
    }
    print(
        "case  level minus solo-held level (dB) at +-ms after note-on: -50 100 300 600 1000"
    )
    for c, f, (t, _p, lv, _th, _hp) in analyze_grid(grid, wav, filt):
        if c.meta["ph"] != 52 or c.meta["vh"] != 100 or c.meta["dt"] != 400:
            continue
        ts = c.meta["dt"] / 1000
        row = [
            float(np.nanmedian(lv[(t > ts + d - 0.02) & (t < ts + d + 0.02)])) - ref[d]
            for d in ref
            if ts + d < c.meta["s_off"] / 1000
        ]
        print(f"{c.id:22s} {f['cls']:7s} " + " ".join(f"{v:6.1f}" for v in row))


def table(grid: str, feats_json: Path, rows_key: str, cols_key: str) -> None:
    """Print class codes (S slide, J jump, P pluck, L layer, . ignored) as a rows x cols table."""
    d = json.loads(feats_json.read_text())
    for r in d:
        r["cls"] = classify(r, r)
    code = {
        "slide": "S",
        "jump": "J",
        "pluck": "P",
        "layer": "L",
        "replace": "R",
        "ignored": ".",
    }
    rows = sorted({r[rows_key] for r in d})
    cols = sorted({r[cols_key] for r in d})
    print(f"{grid}: rows {rows_key}, columns {cols_key}")
    print("      " + " ".join(f"{c:>4}" for c in cols))
    for rv in rows:
        cells = []
        for cv in cols:
            m = [r for r in d if r[rows_key] == rv and r[cols_key] == cv]
            cells.append(code.get(m[0]["cls"], "?") if m else " ")
        print(f"{rv:>5} " + " ".join(f"{c:>4}" for c in cells))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    sh = sub.add_parser("shape")
    sh.add_argument("grid")
    sh.add_argument("wav", type=Path)
    sh.add_argument("--filter", default="")
    lp = sub.add_parser("level")
    lp.add_argument("grid")
    lp.add_argument("wav", type=Path)
    lp.add_argument("solo_wav", type=Path)
    lp.add_argument("--filter", default="")
    tp = sub.add_parser("table")
    tp.add_argument("grid")
    tp.add_argument("--feats", type=Path)
    tp.add_argument("--rows", default="ph")
    tp.add_argument("--cols", default="iv")
    for name in ("analyze", "plot"):
        sp = sub.add_parser(name)
        sp.add_argument("grid")
        sp.add_argument("wav", type=Path)
        sp.add_argument("--out", type=Path, default=Path("/tmp"))
        sp.add_argument("--filter", default="")
    a = ap.parse_args()
    if a.cmd == "selftest":
        return selftest()
    if a.cmd == "level":
        level_report(a.grid, a.wav, a.solo_wav, a.filter)
        return 0
    if a.cmd == "shape":
        shape_report(a.grid, a.wav, a.filter)
        return 0
    if a.cmd == "table":
        table(a.grid, a.feats, a.rows, a.cols)
        return 0
    if a.cmd == "plot":
        plot_grid(a.grid, a.wav, a.out, a.filter)
        return 0
    res = analyze_grid(a.grid, a.wav, a.filter)
    rows = []
    for c, f, _ in res:
        rows.append(dict(id=c.id, **c.meta, **f))
        print(
            c.id,
            {k: (round(v, 3) if isinstance(v, float) else v) for k, v in f.items()},
        )
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / f"{a.grid}.features.json").write_text(json.dumps(rows, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
