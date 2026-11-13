"""Body and attack checks of synth renders of the owner's takes against SWAM's.

    uv run --project tools/bodyfit python -m bodyfit.evalr4 NAME=DIR[:BAREDIR] ... [--json OUT]

Each NAME=DIR is a directory of renders named as cache/takes/swam/ (mono or stereo; stereo is
averaged). BAREDIR is a render of the same takes with `--set body=0` from the same build, used
only to find which note-ons are plucked (a pluck puts a broadband pulse on the bare output,
`audition.plucked`); without it the previous NAME's BAREDIR is used. Every directory is compared
with SWAM; nothing is loudness-matched except where a check says so.

Checks, per take and as the mean over the four takes:

* `lufs`: integrated loudness (BS.1770, pyloudnorm), and its difference from SWAM's mid channel.
* `peak`, `crest`: sample peak in dBFS, and peak over RMS of the whole excerpt in dB.
* `third`: long-term third-octave spectrum (25 Hz-10 kHz, each re its own total), synth minus
  SWAM; `third_rms` is the rms of that difference over the bands, `oct` the same in octaves.
* `early`, `late`: octave-band levels 63 Hz-8 kHz summed over plucked notes in 0-80 ms and
  400-800 ms after the onset, after loudness matching, synth minus SWAM (as bodyfit.audition).
* `rise`, `tpk`: median 10-90 % rise time and time to the first maximum of the 1 ms broadband
  RMS envelope (within 150 ms or the next onset), ms.
* `cent`: median spectral centroid (Hz, 40 Hz-12 kHz) in 0-10, 10-20, 20-40, 40-80, 80-160 ms;
  `cent_soft` the same for notes below velocity 60.
* `soft2080`: broadband and octave-band level in 20-80 ms of notes below velocity 60, summed
  and loudness-matched, synth minus SWAM.
* `burst`: 4-8 kHz level in 0-15 ms over the note's broadband level in 100-150 ms (dB, median
  over plucks), and the difference from SWAM's.
* `resid`: non-harmonic residual, 30-300 ms of plucked notes with at least 0.35 s to the next:
  energy 40 Hz-6 kHz outside +-12 % of f0 around every harmonic peak, over the total (dB,
  median). Harmonic peaks are searched within +-3 % of n f0, so a stiff string's partials count
  as harmonic.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy.signal import butter, sosfilt, welch

from . import audition

TAKES = audition.TAKES
THIRD = 1000 * 2 ** (np.arange(-16, 11) / 3)  # 25 Hz .. 10 kHz
OCT = audition.OCT
EB = audition.EB
CW = ((0.0, 0.01), (0.01, 0.02), (0.02, 0.04), (0.04, 0.08), (0.08, 0.16))


def mono(path: Path):
    x, sr = sf.read(str(path), always_2d=True)
    return (x.mean(1), sr)


def bands(x, sr, centres, width=2 ** (1 / 6)):
    f, p = welch(x, sr, nperseg=1 << 15)
    tot = p[(f >= 20) & (f < 11300)].sum()
    return np.array(
        [10 * np.log10(p[(f >= c / width) & (f < c * width)].sum() / tot + 1e-30) for c in centres]
    )


def env_times(x, sr, onsets, nxt):
    """Median rise (10-90 %) and time to first maximum of a 1 ms RMS envelope, ms."""
    h = int(0.001 * sr)
    rises, tpks = [], []
    for t, tn in zip(onsets, nxt, strict=True):
        s0 = int(t * sr)
        s1 = int(min(t + 0.15, tn) * sr)
        if s1 - s0 < 20 * h:
            continue
        seg = x[s0:s1]
        e = np.sqrt(np.convolve(seg**2, np.ones(h) / h, mode="valid"))[:: h // 4 or 1]
        dt = (h // 4 or 1) / float(sr)
        k = int(np.argmax(e))
        pk = e[k]
        if pk <= 0:
            continue
        a = int(np.argmax(e[: k + 1] >= 0.1 * pk))
        b = int(np.argmax(e[: k + 1] >= 0.9 * pk))
        rises.append((b - a) * dt * 1000)
        tpks.append(k * dt * 1000)
    return float(np.median(rises)), float(np.median(tpks))


def centroid(seg, sr):
    if len(seg) < 16:
        return np.nan
    n = 1 << 13
    X = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), n)) ** 2
    f = np.fft.rfftfreq(n, 1 / sr)
    m = (f >= 40) & (f <= 12000)
    return float(np.sum(f[m] * X[m]) / (np.sum(X[m]) + 1e-30))


def cents(x, sr, onsets, nxt, sel):
    out = np.full((len(onsets), len(CW)), np.nan)
    for i, (t, tn) in enumerate(zip(onsets, nxt, strict=True)):
        if not sel[i]:
            continue
        for j, (a, b) in enumerate(CW):
            if t + b > tn:
                break
            out[i, j] = centroid(x[int((t + a) * sr) : int((t + b) * sr)], sr)
    return np.nanmedian(out, 0)


def burst(x, sr, onsets, nxt):
    sos = butter(4, [4000, 8000], btype="band", fs=sr, output="sos")
    vals = []
    for t, tn in zip(onsets, nxt, strict=True):
        if tn - t < 0.15:
            continue
        lo = max(0, int((t - 0.05) * sr))
        seg = x[lo : int((t + 0.15) * sr)]
        y = sosfilt(sos, seg)
        o = int(t * sr) - lo
        e_b = np.mean(y[o : o + int(0.015 * sr)] ** 2)
        e_r = np.mean(seg[o + int(0.1 * sr) : o + int(0.15 * sr)] ** 2)
        vals.append(10 * np.log10(e_b / (e_r + 1e-30) + 1e-30))
    return float(np.median(vals))


def resid(x, sr, onsets, nxt, keys):
    vals = []
    for t, tn, k in zip(onsets, nxt, keys, strict=True):
        if tn - t < 0.35:
            continue
        seg = x[int((t + 0.03) * sr) : int((t + 0.3) * sr)]
        n = 1 << 16
        X = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), n)) ** 2
        f = np.fft.rfftfreq(n, 1 / sr)
        f0 = audition_key_hz(k)
        band = (f >= 40) & (f <= 6000)
        harm = np.zeros(len(f), bool)
        for h in range(1, int(6000 / f0) + 1):
            c = h * f0
            win = (f > c * 0.97) & (f < c * 1.03)
            if not win.any():
                continue
            pk = f[win][np.argmax(X[win])]
            harm |= np.abs(f - pk) < 0.12 * f0
        tot = X[band].sum()
        vals.append(10 * np.log10(X[band & ~harm].sum() / (tot + 1e-30) + 1e-30))
    return float(np.median(vals))


def audition_key_hz(key: int) -> float:
    return 440.0 * 2 ** ((max(key, 40) - 12 - 69) / 12)


def window_sel(x, sr, onsets, nxt, sel, a, b):
    """Octave and broadband energy in [a, b) after each selected onset, summed (dB)."""
    ons = [t for t, s in zip(onsets, sel, strict=True) if s]
    nx = [t for t, s in zip(nxt, sel, strict=True) if s]
    e, _ = audition.window_bands(x, sr, ons, a, b, nx)
    return e


def analyse(
    name, d, bare_d, cache, takes=TAKES, midi=Path("corpus/takes"), swam=Path("cache/takes/swam")
):
    lk, lv = audition.swam_latency()
    per = []
    for take in takes:
        y, sr = mono(d / f"{take}.wav")
        if take not in cache:
            sw, _ = mono(swam / f"{take}.wav")
            cache[take] = sw
        sw = cache[take]
        bare, _ = mono(bare_d / f"{take}.wav")
        meter = pyln.Meter(sr)
        l_sw = meter.integrated_loudness(sw)
        l_y = meter.integrated_loudness(y)
        ym = y * 10 ** ((l_sw - l_y) / 20)
        notes = audition.note_ons(midi / f"{take}.mid")
        pl = audition.plucked(bare, sr, notes)
        t_y = [p[0] for p in pl]
        t_s = [p[0] - audition.SYN_LAT + np.interp(p[2], lk, lv) for p in pl]
        vel = np.array([p[1] for p in pl])
        keys = [p[2] for p in pl]
        n_y = [*t_y[1:], len(y) / sr]
        n_s = [*t_s[1:], len(sw) / sr]
        r = {"take": take, "plucks": len(pl)}
        r["lufs"] = l_y
        r["lufs_diff"] = l_y - l_sw
        r["peak"] = 20 * np.log10(np.abs(y).max())
        r["peak_swam"] = 20 * np.log10(np.abs(sw).max())
        r["crest"] = r["peak"] - 10 * np.log10(np.mean(y**2))
        r["crest_swam"] = r["peak_swam"] - 10 * np.log10(np.mean(sw**2))
        # first-note peak, for the velocity-127 opening of excerpt b
        s0, s1 = int(t_y[0] * sr), int((t_y[0] + 0.3) * sr)
        r["first_peak"] = 20 * np.log10(np.abs(y[s0:s1]).max())
        s0, s1 = int(t_s[0] * sr), int((t_s[0] + 0.3) * sr)
        r["first_peak_swam"] = 20 * np.log10(np.abs(sw[s0:s1]).max())
        r["lufs_swam"] = l_sw
        r["third"] = (bands(y, sr, THIRD) - bands(sw, sr, THIRD)).tolist()
        r["oct"] = (bands(y, sr, OCT, np.sqrt(2)) - bands(sw, sr, OCT, np.sqrt(2))).tolist()
        allsel = np.ones(len(pl), bool)
        for key, (a, b) in (("early", (0.0, 0.08)), ("late", (0.4, 0.8))):
            r[key] = (
                window_sel(ym, sr, t_y, n_y, allsel, a, b)
                - window_sel(sw, sr, t_s, n_s, allsel, a, b)
            ).tolist()
        soft = vel < 60
        if soft.sum() >= 3:
            r["soft2080"] = (
                window_sel(ym, sr, t_y, n_y, soft, 0.02, 0.08)
                - window_sel(sw, sr, t_s, n_s, soft, 0.02, 0.08)
            ).tolist()
        r["n_soft"] = int(soft.sum())
        r["rise"], r["tpk"] = env_times(y, sr, t_y, n_y)
        r["rise_swam"], r["tpk_swam"] = env_times(sw, sr, t_s, n_s)
        r["cent"] = cents(y, sr, t_y, n_y, allsel).tolist()
        r["cent_swam"] = cents(sw, sr, t_s, n_s, allsel).tolist()
        if soft.sum() >= 3:
            r["cent_soft"] = cents(y, sr, t_y, n_y, soft).tolist()
            r["cent_soft_swam"] = cents(sw, sr, t_s, n_s, soft).tolist()
        r["burst"] = burst(y, sr, t_y, n_y)
        r["burst_swam"] = burst(sw, sr, t_s, n_s)
        r["resid"] = resid(y, sr, t_y, n_y, keys)
        r["resid_swam"] = resid(sw, sr, t_s, n_s, keys)
        per.append(r)
    return per


def summary(name, per):
    def m(k):
        return np.nanmean([np.array(p[k], float) for p in per if k in p], 0)

    th = m("third")
    print(f"== {name}")
    lufs = " ".join(f"{p['lufs_diff']:+.1f}" for p in per)
    peaks = " ".join(f"{p['peak']:.1f}" for p in per)
    peaks_sw = " ".join(f"{p['peak_swam']:.1f}" for p in per)
    print(f"  LUFS diff per take {lufs}   peaks {peaks} dBFS (SWAM {peaks_sw})")
    k1 = min(1, len(per) - 1)
    print(
        "  crest "
        + " ".join(f"{p['crest']:.1f}" for p in per)
        + "  SWAM "
        + " ".join(f"{p['crest_swam']:.1f}" for p in per)
        + f"   first-note peak [{k1}] {per[k1]['first_peak']:.1f}"
        + f" (SWAM {per[k1]['first_peak_swam']:.1f})"
    )
    print(
        f"  third-octave rms diff {np.sqrt(np.mean(th**2)):.1f} dB (per take "
        + " ".join(f"{np.sqrt(np.mean(np.array(p['third']) ** 2)):.1f}" for p in per)
        + ")"
    )
    print("  third   " + " ".join(f"{int(c):>5d}" for c in THIRD))
    print("          " + " ".join(f"{x:+5.1f}" for x in th))
    print("  oct     " + " ".join(f"{int(c):>5d}" for c in OCT))
    print("          " + " ".join(f"{x:+5.1f}" for x in m("oct")))
    print("  bands     all " + " ".join(f"{int(c):>5d}" for c in EB))
    for k in ("early", "late", "soft2080"):
        if any(k in p for p in per):
            print(f"  {k:8s}" + " ".join(f"{x:+5.1f}" for x in m(k)))
    print(
        f"  rise {m('rise'):.1f} ms (SWAM {m('rise_swam'):.1f})  time to peak {m('tpk'):.1f}"
        f" (SWAM {m('tpk_swam'):.1f})"
    )
    print(
        "  centroid 0-10,10-20,20-40,40-80,80-160 ms: "
        + " ".join(f"{x:.0f}" for x in m("cent"))
        + "  SWAM "
        + " ".join(f"{x:.0f}" for x in m("cent_swam"))
    )
    if any(p["n_soft"] >= 3 for p in per):
        print(
            "  centroid soft notes:                       "
            + " ".join(f"{x:.0f}" for x in m("cent_soft"))
            + "  SWAM "
            + " ".join(f"{x:.0f}" for x in m("cent_soft_swam"))
        )
    print(
        f"  burst 4-8k re 100-150 ms {m('burst'):+.1f} dB (SWAM {m('burst_swam'):+.1f})"
        f"  residual {m('resid'):+.1f} dB (SWAM {m('resid_swam'):+.1f})"
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--names", default=",".join(TAKES), help="comma-separated file stems")
    ap.add_argument("--midi", type=Path, default=Path("corpus/takes"))
    ap.add_argument("--swam", type=Path, default=Path("cache/takes/swam"))
    a = ap.parse_args()
    out, cache, bare = {}, {}, None
    for spec in a.dirs:
        name, rest = spec.split("=", 1)
        d, _, b = rest.partition(":")
        bare = Path(b) if b else bare
        if bare is None:
            raise SystemExit(f"{name}: no bare render directory given")
        per = analyse(name, Path(d), bare, cache, a.names.split(","), a.midi, a.swam)
        summary(name, per)
        out[name] = per
    if a.json:
        a.json.write_text(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
