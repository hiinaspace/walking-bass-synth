"""Re-measurements added after an independent check of docs/swam-pizz-controls.md.

    uv run --project tools/refgap python -m refgap.recheck <part>

Parts: wobble (slow 0.5-4 Hz envelope motion of low partials), pitch (two estimators, per
partial), onset (0-5 ms difference), tilt (partial level against total level, velocity sweep),
open40 (open E v90, per-feature). Writes cache/swamprobe/tables/recheck_<part>.json.
Reads cached renders only; SWAM is not run.
"""

from __future__ import annotations

import json
import sys

import numpy as np
from attack import onsetm as O
from scipy.signal import butter, sosfiltfilt

from refgap import measure as M
from refgap.render import CACHE

FS = M.FS


def het(x: np.ndarray, f: float, lp: float = 15.0) -> np.ndarray:
    """Envelope of the partial near f (heterodyne, 4th-order low-pass at lp Hz)."""
    t = np.arange(len(x)) / FS
    z = x * np.exp(-2j * np.pi * f * t)
    sos = butter(4, lp, fs=FS, output="sos")
    return 2 * np.abs(sosfiltfilt(sos, z.real) + 1j * sosfiltfilt(sos, z.imag))


def onset_60(x: np.ndarray) -> int:
    """First sample above -60 dB re the peak (the second onset definition used in the check)."""
    a = np.abs(x)
    return int(np.argmax(a > a.max() * 1e-3))


def rms(v: np.ndarray) -> float:
    return float(np.sqrt(np.mean(v**2))) if len(v) else 0.0


def tag_notes(tag: str):
    x, notes = M.load(tag)
    return list(M.slices(x, notes))


def wobble() -> dict:
    """Slow (0.5-4 Hz) and fast (4-12 Hz) motion of partials 1-8, key 49, 0.1-1.6 s."""
    sets = {"default": "f_k49", "int0": "f_k49_i0", "res0+open0": "f_k49_res0"}
    out: dict = {}
    for lab, tag in sets.items():
        for key, vel, seg in tag_notes(tag):
            on = M.O.onset(seg, FS)
            tr = M.tracks(seg, key)
            fr = tr["fr"]
            row = {}
            for n in range(1, 9):
                e = M.db(het(seg[on:], fr[n - 1]))[int(0.1 * FS) : int(1.6 * FS)][::48]
                t = np.arange(len(e)) / 1000
                r = e - np.polyval(np.polyfit(t, e, 1), t)
                sp = np.fft.rfft(r)
                f = np.fft.rfftfreq(len(r), 1 / 1000)
                slow = np.fft.irfft(sp * ((f >= 0.5) & (f <= 4)), len(r))
                fast = np.fft.irfft(sp * ((f > 4) & (f <= 12)), len(r))
                lvl = float(M.db(het(seg[on:], fr[n - 1])[int(0.1 * FS) : int(0.2 * FS)].mean()))
                row[n] = dict(slow=rms(slow), fast=rms(fast), lvl_100_200=lvl)
            out[f"{lab}_{vel}"] = row
    return out


def pitch_inst(seg: np.ndarray, on: int, f0: float, ks=(1, 2, 3, 4)) -> dict:
    """Early pitch offset per partial from the heterodyne phase (cents, 20-100 ms mean against
    0.8-1.2 s mean). Second estimator, independent of the band-pass one in refgap.measure."""
    fr = O.partial_freqs(seg, FS, on, f0, 12)
    res = {}
    for k in ks:
        fk = fr[k - 1]
        t = np.arange(len(seg) - on) / FS
        z = seg[on:] * np.exp(-2j * np.pi * fk * t)
        sos = butter(4, 0.4 * f0, fs=FS, output="sos")
        z = sosfiltfilt(sos, z.real) + 1j * sosfiltfilt(sos, z.imag)
        ph = np.unwrap(np.angle(z))
        fi = np.gradient(ph) * FS / (2 * np.pi) + fk
        e = np.mean(fi[int(0.02 * FS) : int(0.1 * FS)])
        late = np.mean(fi[int(0.8 * FS) : int(1.2 * FS)])
        res[k] = float(1200 * np.log2(e / late))
    return res


def pitch() -> dict:
    srcs = {
        "40_120": [
            ("0", "a_i000", 40, 120),
            ("def", "a_default", 40, 120),
            ("max", "a_i100", 40, 120),
        ],
        "46_120": [
            ("0", "a_i000", 46, 120),
            ("def", "a_default", 46, 120),
            ("max", "a_i100", 46, 120),
        ],
        "52_120": [
            ("0", "a_i000", 52, 120),
            ("def", "a_default", 52, 120),
            ("max", "a_i100", 52, 120),
        ],
        "49_120": [
            ("0", "e_i000", 49, 120),
            ("def", "e_i080", 49, 120),
            ("max", "e_i100", 49, 120),
        ],
        "40_90": [("0", "e_i000", 40, 90), ("def", "e_i080", 40, 90), ("max", "e_i100", 40, 90)],
        "46_120_fine": [(f"{i / 10}", f"e_i{i * 10:03d}", 46, 120) for i in range(11)],
    }
    out: dict = {}
    for name, lst in srcs.items():
        out[name] = {}
        for lab, tag, key, vel in lst:
            for k, v, seg in tag_notes(tag):
                if (k, v) != (key, vel):
                    continue
                f0 = O.f0_of(key)
                on = M.O.onset(seg, FS)
                tr = M.tracks(seg, key)
                t, c = M.pitch_cents(seg, on, f0, tr["fr"])
                bp = float(np.nanmean(c[(t >= 0.02) & (t <= 0.1)]))
                bpk = {}
                for kk in (2, 3, 4):
                    _, ck = M.pitch_cents(seg, on, f0, tr["fr"], ks=(kk,))
                    bpk[kk] = float(np.nanmean(ck[(t >= 0.02) & (t <= 0.1)]))
                hp = pitch_inst(seg, on, f0)
                out[name][lab] = dict(
                    bandpass_median=bp,
                    bandpass_p=bpk,
                    heterodyne_p=hp,
                    heterodyne_median_234=float(np.median([hp[2], hp[3], hp[4]])),
                )
    return out


def pitch_sweep() -> dict:
    """Early pitch offset per partial against velocity (heterodyne estimator), keys 52 and 40."""
    out: dict = {}
    for key in (52, 40):
        for lab, tag in (("default", f"b_k{key}"), ("int0", f"b_k{key}_i000")):
            rows = {}
            for k, vel, seg in tag_notes(tag):
                on = M.O.onset(seg, FS)
                rows[vel] = pitch_inst(seg, on, O.f0_of(k), ks=(2, 3, 4))
            out[f"{key}_{lab}"] = rows
    return out


def onset_diff() -> dict:
    """Level of (default - 0) re the signal at 0, windows after the onset, two onset rules."""
    pairs = [("a_default", "a_i000", "a"), ("a_i100", "a_i000", "a_max"), ("e_i080", "e_i000", "e")]
    out: dict = {}
    for ta, tb, lab in pairs:
        for (k, v, sa), (_, _, sb) in zip(tag_notes(ta), tag_notes(tb), strict=True):
            row = {}
            for oname, ofn in (("onset_main", lambda s: M.O.onset(s, FS)), ("onset_m60", onset_60)):
                on = ofn(sb)
                n = min(len(sa), len(sb))
                d = sa[:n] - sb[:n]
                w = [(0, 5), (5, 20), (20, 150)]
                row[oname] = {
                    f"{a}-{b}": float(
                        M.db(M.rms_win(d, on + int(a * FS / 1000), on + int(b * FS / 1000)))
                        - M.db(M.rms_win(sb, on + int(a * FS / 1000), on + int(b * FS / 1000)))
                    )
                    for a, b in w
                }
            out[f"{lab}_{k}_{v}"] = row
    return out


def tilt() -> dict:
    """Key 52 and 40 velocity sweep: partial level against the total, two windows."""
    out: dict = {}
    for key in (52, 40):
        for lab, tag in (("default", f"b_k{key}"), ("int0", f"b_k{key}_i000")):
            rows = []
            for k, vel, seg in tag_notes(tag):
                tr = M.tracks(seg, k)
                tg, p = tr["tg"], tr["P"]
                rec = dict(vel=vel)
                for wname, (a, b) in (("20_40", (0.02, 0.04)), ("100_200", (0.1, 0.2))):
                    m = (tg >= a) & (tg < b)
                    lv = np.array([M.db(p[i][m].mean()) for i in range(12)])
                    tot = 10 * np.log10(np.sum(10 ** (lv / 10)))
                    hi = 10 * np.log10(np.sum(10 ** (lv[4:12] / 10)))
                    lo = 10 * np.log10(np.sum(10 ** (lv[0:4] / 10)))
                    rec[wname] = dict(lv=lv.tolist(), tot=float(tot), hi_re_lo=float(hi - lo))
                rows.append(rec)
            out[f"{key}_{lab}"] = rows
    return out


def tilt_fit(tl: dict) -> dict:
    """Slope and residual of partial dB against total dB over velocities (1 = linear scaling)."""
    out: dict = {}
    for name, rows in tl.items():
        for wname in ("20_40", "100_200"):
            tot = np.array([r[wname]["tot"] for r in rows])
            lv = np.array([r[wname]["lv"] for r in rows])
            res = {}
            for i in range(12):
                y = lv[:, i]
                ok = y > y.max() - 45
                if ok.sum() < 5:
                    continue
                c = np.polyfit(tot[ok], y[ok], 1)
                r = y[ok] - np.polyval(c, tot[ok])
                res[i + 1] = dict(
                    slope=float(c[0]), max_resid=float(np.abs(r).max()), n=int(ok.sum())
                )
            out[f"{name}_{wname}"] = res
    return out


def open40() -> dict:
    """Key 40 v90, default minus 0, per-feature (b_k40 sweep and the e sweep)."""
    out: dict = {}
    for lab, ta, tb in (("b", "b_k40", "b_k40_i000"), ("e", "e_i080", "e_i000")):
        for (k, v, sa), (_, _, sb) in zip(tag_notes(ta), tag_notes(tb), strict=True):
            if (k, v) != (40, 90):
                continue
            on = M.O.onset(sb, FS)
            n = min(len(sa), len(sb))
            d = sa[:n] - sb[:n]
            win = {}
            for a, b in ((20, 150), (150, 1500)):
                win[f"{a}-{b}"] = float(
                    M.db(M.rms_win(d, on + int(a * FS / 1000), on + int(b * FS / 1000)))
                    - M.db(M.rms_win(sb, on + int(a * FS / 1000), on + int(b * FS / 1000)))
                )
            fa = M.tracks(sa, 40)
            fb = M.tracks(sb, 40)
            pa, pb = fa["P"], fb["P"]
            tg = fa["tg"]
            m = (tg >= 0.5) & (tg < 0.7)
            dd = [float(M.db(pa[i][m].mean()) - M.db(pb[i][m].mean())) for i in range(12)]
            top = max(M.db(pb[i].max()) for i in range(12))
            ok = [i + 1 for i in range(12) if M.db(pb[i].max()) > top - 40]
            tm, ca = M.pitch_cents(sa, fa["on"], fa["f0"], fa["fr"])
            _, cb = M.pitch_cents(sb, fb["on"], fb["f0"], fb["fr"])
            sel = (tm >= 0.02) & (tm <= 0.1)
            out[lab] = dict(
                diff_re_signal=win,
                partial_change_05_07_db={i + 1: dd[i] for i in range(12)},
                partials_within_40db=ok,
                pitch_def=float(np.nanmean(ca[sel])),
                pitch_0=float(np.nanmean(cb[sel])),
            )
    return out


def main(part: str) -> None:
    fn = {
        "wobble": wobble,
        "pitch": pitch,
        "onset": onset_diff,
        "tilt": tilt,
        "open40": open40,
        "psweep": pitch_sweep,
    }
    res = fn[part]()
    if part == "tilt":
        res = {"raw": res, "fit": tilt_fit(res)}
    (CACHE / "tables").mkdir(exist_ok=True)
    (CACHE / "tables" / f"recheck_{part}.json").write_text(json.dumps(res))
    print(json.dumps(res, indent=1)[:200000])


if __name__ == "__main__":
    main(sys.argv[1])
