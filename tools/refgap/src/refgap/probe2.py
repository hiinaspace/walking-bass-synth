"""Second SWAM pizzicato probe: instrument bodies, timbral correction, fingering, panning.

Renders go through tools/swam/render.py under flock and a memory cap, into cache/swamprobe2/.
Subcommands: render <group...>, bodies, tc, fing, pan, plots, audition. SWAM is a black box here.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import mido
import numpy as np
import soundfile as sf
from attack import onsetm

ROOT = Path(__file__).resolve().parents[4]
CACHE = ROOT / "cache" / "swamprobe2"
WAV = CACHE / "wav"
MIDI = CACHE / "midi"
TABLES = CACHE / "tables"
PLOTS = CACHE / "plots"
FS = 48000
HOLD_S = 2.0
SPACING_S = 3.5

# raw SWAM parameter indices (from --list-params)
P_FINGER = 12
P_INSTR = 24
P_SORDINO = 25
P_TC = 29
P_HA_GAIN = 30
P_HA_SEL = 31
P_HB_GAIN = 32
P_HB_SEL = 33
P_STRMODEL = 94
P_PANPOT = 102

BODIES = [  # name, raw value that selects it (checked with get_parameter_text)
    ("MILANO_V3", 0.0),
    ("MILANO", 0.17),
    ("TORINO_V3", 0.33),
    ("TORINO", 0.5),
    ("NAPOLI_V3", 0.67),
    ("NAPOLI", 0.83),
    ("ELECTRIC", 1.0),
]
KEYS11 = [40, 43, 46, 49, 52, 55, 58, 61, 64, 67, 70]
BODY_NOTES = [(k, 75) for k in KEYS11] + [(k, v) for v in (30, 120) for k in (40, 52, 64)]
TC_NOTES = [(k, 75) for k in (40, 46, 52, 58, 64, 70)] + [(52, 30), (52, 120), (64, 120)]
FING_NOTES = [(k, v) for v in (75, 120) for k in (49, 52, 55, 58, 61)]
PAN_NOTES = [(49, 120), (49, 75), (49, 30), (52, 100), (40, 100), (64, 100), (58, 100), (49, 120)]

GROUPS: dict[str, tuple[list[tuple[int, int]], dict[int, float]]] = {}
for _n, _v in BODIES:
    GROUPS[f"body_{_n}"] = (BODY_NOTES, {P_INSTR: _v})
P_INTERF = 104
for _n, _v in BODIES:  # same bodies with the fingerboard interference at 0 (a control)
    GROUPS[f"body_{_n}_i0"] = (BODY_NOTES, {P_INSTR: _v, P_INTERF: 0.0})
GROUPS["tc_off"] = (TC_NOTES, {})
GROUPS["tc_on"] = (TC_NOTES, {P_TC: 0.5})
GROUPS["tc_on_Ap8"] = (TC_NOTES, {P_TC: 0.5, P_HA_GAIN: 1.0})
GROUPS["tc_on_Am8"] = (TC_NOTES, {P_TC: 0.5, P_HA_GAIN: 0.0})
GROUPS["tc_on_Bp8"] = (TC_NOTES, {P_TC: 0.5, P_HB_GAIN: 1.0})
GROUPS["tc_on_Ap8_h4"] = (TC_NOTES, {P_TC: 0.5, P_HA_GAIN: 1.0, P_HA_SEL: 0.5})
GROUPS["tc_off_Ap8"] = (TC_NOTES, {P_HA_GAIN: 1.0})
GROUPS["fing_mid"] = (FING_NOTES, {P_FINGER: 0.0})
GROUPS["fing_bridge"] = (FING_NOTES, {P_FINGER: 0.5})
GROUPS["fing_nut"] = (FING_NOTES, {P_FINGER: 1.0})
GROUPS["pan_dyn1"] = (PAN_NOTES, {P_PANPOT: 0.0})
GROUPS["pan_dyn2"] = (PAN_NOTES, {P_PANPOT: 0.33})
GROUPS["pan_acoust"] = (PAN_NOTES, {})
GROUPS["pan_balance"] = (PAN_NOTES, {P_PANPOT: 1.0})
GROUPS["pan_virtual"] = (PAN_NOTES, {P_STRMODEL: 1.0})
GROUPS["sordino"] = (PAN_NOTES, {P_SORDINO: 0.5})
GROUPS["virtual_fing_bridge"] = (FING_NOTES, {P_STRMODEL: 1.0, P_FINGER: 0.5})


def write_midi(tag: str, notes: list[tuple[int, int]]) -> tuple[Path, list]:
    MIDI.mkdir(parents=True, exist_ok=True)
    sched = [(k, v, 0.3 + i * SPACING_S) for i, (k, v) in enumerate(notes)]
    mid = mido.MidiFile(ticks_per_beat=480)
    tr = mido.MidiTrack()
    mid.tracks.append(tr)
    tr.append(mido.MetaMessage("set_tempo", tempo=500000, time=0))
    ev = []
    for k, v, t in sched:
        ev.append((t, 1, mido.Message("note_on", note=k, velocity=v)))
        ev.append((t + HOLD_S, 0, mido.Message("note_off", note=k, velocity=64)))
    last = 0
    for t, _, msg in sorted(ev, key=lambda e: (e[0], e[1])):
        tick = round(t * 960)
        tr.append(msg.copy(time=max(0, tick - last)))
        last = max(last, tick)
    path = MIDI / f"{tag}.mid"
    mid.save(path)
    path.with_suffix(".json").write_text(json.dumps(sched))
    return path, sched


def render(tag: str, force: bool = False) -> Path:
    notes, settings = GROUPS[tag]
    out = WAV / f"{tag}.wav"
    if out.exists() and not force:
        return out
    WAV.mkdir(parents=True, exist_ok=True)
    mid, _ = write_midi(tag, notes)
    args = ["uv", "run", "tools/swam/render.py", str(mid), str(out), "--tail", "2.5"]
    for k, v in settings.items():
        args += ["--set", f"{k}={v}"]
    cmd = ["flock", "/tmp/swam-render.lock", "systemd-run", "--user", "--scope", "-q"]
    cmd += ["-p", "MemoryMax=4G", "-p", "MemorySwapMax=512M", "--", "env", "WINEDEBUG=-all", *args]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError(f"render {tag} failed: {r.stderr[-400:]}")
    return out


def load(tag: str):
    """Stereo array (n, 2) and the scheduled notes [(key, vel, onset_s)]."""
    x, rate = sf.read(WAV / f"{tag}.wav")
    assert rate == FS
    return x, json.loads((MIDI / f"{tag}.json").read_text())


def segment(x: np.ndarray, notes: list, i: int) -> np.ndarray:
    """Samples for note i: 50 ms before nominal onset to 20 ms before the next note."""
    t = notes[i][2]
    end = notes[i + 1][2] - 0.02 if i + 1 < len(notes) else t + 3.0
    return x[max(0, int((t - 0.05) * FS)) : int(end * FS)]


# ---------------------------------------------------------------- analysis


def mono(seg: np.ndarray) -> np.ndarray:
    return seg.mean(axis=1) if seg.ndim == 2 else seg


def spec(x: np.ndarray, on: int, t0: float, t1: float, nfft: int = 1 << 17):
    """Hann amplitude spectrum of x over t0..t1 s after the onset (peak of a unit sine = 1)."""
    s = x[on + int(t0 * FS) : on + int(t1 * FS)]
    w = np.hanning(len(s))
    a = np.abs(np.fft.rfft(s * w, nfft)) * 2 / w.sum()
    return a, np.fft.rfftfreq(nfft, 1 / FS)


def track_partials(x: np.ndarray, on: int, f0_nom: float, fmax: float = 5500.0):
    """Frequencies of partials 1.. up to fmax, found one after another: each search is centred on
    the extrapolation of the last three partials (so inharmonicity is followed). A partial counts
    only if its peak stands 10 dB above the lowest bin between it and its neighbours. Returns
    (freqs, k) with k the partial numbers of the kept ones."""
    a, fq = spec(x, on, 0.05, 0.6)
    df = fq[1]
    out: list[float] = []
    ks: list[int] = []
    miss = 0
    k = 1
    f0 = f0_nom
    while True:
        if len(out) >= 3:
            kk = np.array(ks[-4:], float)
            ratio = np.polyfit(kk, np.array(out[-4:]) / kk, 1)
            pred = k * np.polyval(ratio, k)
        else:
            pred = k * f0
        if pred > fmax:
            break
        lo, hi = int((pred - 0.3 * f0) / df), int((pred + 0.3 * f0) / df)
        j = lo + int(np.argmax(a[lo:hi]))
        v_lo = a[max(j - int(0.45 * f0 / df), 0) : j - int(0.15 * f0 / df)]
        v_hi = a[j + int(0.15 * f0 / df) : j + int(0.45 * f0 / df)]
        valley = min(v_lo.min(), v_hi.min())
        if a[j] > 3.2 * valley and a[j] > 1e-6:
            out.append(float(fq[j]))
            ks.append(k)
            miss = 0
            if len(out) == 2:
                f0 = out[1] - out[0] if ks[1] - ks[0] == 1 else f0
        else:
            miss += 1
            if miss > 4:
                break
        k += 1
        if k > 400:
            break
    return np.array(out), np.array(ks)


WINDOWS = {"A": (0.05, 0.25), "B": (0.25, 0.75), "C": (0.75, 1.4)}


def partial_levels(x: np.ndarray, on: int, freqs: np.ndarray, f0: float, win: str) -> np.ndarray:
    """Level (dBFS, unit sine = 0 dB) of the spectrum peak within +-0.15 f0 of each frequency."""
    t0, t1 = WINDOWS[win]
    a, fq = spec(x, on, t0, t1)
    df = fq[1]
    h = int(0.15 * f0 / df)
    out = []
    for f in freqs:
        j = int(f / df)
        out.append(a[j - h : j + h + 1].max())
    return 20 * np.log10(np.maximum(out, 1e-9))


def onset_of(m: np.ndarray) -> int:
    from refgap.gap_measure import onset_robust

    return onset_robust(m, FS)[0]


def pooled(tags: list[str], ref: str, wins=("A", "B", "C")):
    """For each note in the render list, partial frequencies from `ref` and the level of every
    partial for every tag and window. Returns rows: dict(note=i, key, vel, k, f, L[tag][win])."""
    data = {t: load(t) for t in tags}
    notes = data[ref][1]
    rows = []
    for i, (key, vel, _t) in enumerate(notes):
        segs = {t: mono(segment(data[t][0], data[t][1], i)) for t in tags}
        ons = {t: onset_of(segs[t]) for t in tags}
        f0n = 440.0 * 2 ** ((key - 12 - 69) / 12)
        fr, ks = track_partials(segs[ref], ons[ref], f0n)
        if len(fr) < 3:
            continue
        f0 = fr[0] / ks[0]
        lev = {t: {w: partial_levels(segs[t], ons[t], fr, f0, w) for w in wins} for t in tags}
        for n in range(len(fr)):
            rows.append(
                dict(
                    note=i,
                    key=key,
                    vel=vel,
                    k=int(ks[n]),
                    f=float(fr[n]),
                    L={t: {w: float(lev[t][w][n]) for w in wins} for t in tags},
                )
            )
    return rows


def running_median(f, y, centre, half_oct):
    out = np.full(len(centre), np.nan)
    for n, c in enumerate(centre):
        m = np.abs(np.log2(f / c)) <= half_oct
        if m.sum() >= 3:
            out[n] = np.median(y[m])
    return out


BINS = [40, 56, 80, 112, 160, 225, 320, 450, 640, 900, 1280, 1800, 2560, 3600, 5100]


def bin_stats(f: np.ndarray, d: np.ndarray):
    """Per half-octave bin: n, median, 16th and 84th percentile of d."""
    out = []
    for lo, hi in zip(BINS[:-1], BINS[1:], strict=True):
        m = (f >= lo) & (f < hi) & np.isfinite(d)
        if m.sum() == 0:
            out.append((lo, hi, 0, np.nan, np.nan, np.nan))
        else:
            q = np.percentile(d[m], [16, 50, 84])
            out.append((lo, hi, int(m.sum()), q[1], q[0], q[2]))
    return out


def ratio_arrays(rows, tag: str, ref: str, win: str, floor: float = -85.0):
    """f, ratio dB, key, vel, note index for partials above the level floor in both renders."""
    f, d, key, vel, ni = [], [], [], [], []
    for r in rows:
        a, b = r["L"][tag][win], r["L"][ref][win]
        if a < floor or b < floor:
            continue
        f.append(r["f"])
        d.append(a - b)
        key.append(r["key"])
        vel.append(r["vel"])
        ni.append(r["note"])
    return tuple(np.array(v) for v in (f, d, key, vel, ni))


def loo_residual(f, d, ni, half_oct=1 / 6):
    """Residual of each point about the median of points from OTHER notes within +-half_oct."""
    res = np.full(len(f), np.nan)
    for n in range(len(f)):
        m = (np.abs(np.log2(f / f[n])) <= half_oct) & (ni != ni[n])
        if m.sum() >= 3:
            res[n] = d[n] - np.median(d[m])
    return res


def cmd_bodies(suffix: str = "") -> dict:
    tags = [f"body_{n}{suffix}" for n, _ in BODIES]
    ref = tags[0]
    TABLES.mkdir(parents=True, exist_ok=True)
    cache = TABLES / f"bodies_rows{suffix}.json"
    if cache.exists():
        rows = json.loads(cache.read_text())
    else:
        rows = pooled(tags, ref)
        cache.write_text(json.dumps(rows))
    out: dict = {"suffix": suffix, "n_rows": len(rows)}
    for t in tags[1:]:
        res = {}
        for w in "ABC":
            f, d, key, vel, ni = ratio_arrays(rows, t, ref, w)
            res[w] = dict(
                bins=bin_stats(f, d),
                loo_rms=float(np.sqrt(np.nanmean(loo_residual(f, d, ni) ** 2))),
                spread=float(np.std(d)),
            )
        # time dependence: same partial, window B minus window A, and C minus B
        dd = {}
        for w0, w1 in (("A", "B"), ("B", "C")):
            xs = [
                (r["L"][t][w1] - r["L"][ref][w1]) - (r["L"][t][w0] - r["L"][ref][w0])
                for r in rows
                if min(r["L"][t][w0], r["L"][ref][w0], r["L"][t][w1], r["L"][ref][w1]) > -85
            ]
            dd[w0 + w1] = (float(np.median(xs)), float(np.sqrt(np.mean(np.square(xs)))), len(xs))
        res["time"] = dd
        # velocity dependence at keys 40, 52, 64 (window A): rms of ratio differences
        vd = []
        for key in (40, 52, 64):
            by: dict = {}
            for r in rows:
                if r["key"] == key and min(r["L"][t]["A"], r["L"][ref]["A"]) > -85:
                    by.setdefault(r["vel"], {})[r["k"]] = r["L"][t]["A"] - r["L"][ref]["A"]
            ks = set(by[30]) & set(by[75]) & set(by[120])
            for v0, v1 in ((30, 75), (75, 120), (30, 120)):
                z = [by[v1][k] - by[v0][k] for k in ks]
                vd.append(
                    (key, v0, v1, float(np.mean(z)), float(np.sqrt(np.mean(np.square(z)))), len(z))
                )
        res["vel"] = vd
        out[t] = res
    return out


def show_bodies(out: dict) -> None:
    for t, res in out.items():
        if not t.startswith("body_"):
            continue
        print("==", t)
        for w in "ABC":
            r = res[w]
            print(
                f" win {w}: spread {r['spread']:.1f} dB,"
                f" leave-one-note-out rms {r['loo_rms']:.1f} dB"
            )
            print(
                "   "
                + "  ".join(
                    f"{lo}-{hi}Hz:{med:+.1f}[{a:+.1f},{b:+.1f}]n{n}"
                    for lo, hi, n, med, a, b in r["bins"]
                    if n
                )
            )
        print(" time shift of ratio (median, rms, n):", res["time"])
        print(
            " velocity shift (key,v0,v1,mean,rms,n):",
            [tuple(round(v, 1) if isinstance(v, float) else v for v in x) for x in res["vel"]],
        )


def cmd_onset(suffix: str = "") -> dict:
    """Bloom (broadband peak time and 10-90 % rise), 3-10 kHz first-5-ms burst, and the fixed-
    frequency onset component, per body on the 11 notes at velocity 75."""
    from refgap import gap_measure as G

    tags = [f"body_{n}{suffix}" for n, _ in BODIES]
    edges = np.geomspace(40, 5000, 60)
    cen = np.sqrt(edges[:-1] * edges[1:])
    res: dict = {}
    wave_ref: list = []
    for ti, t in enumerate(tags):
        x, notes = load(t)
        feats = []
        early = []
        for i in range(11):
            seg = mono(segment(x, notes, i))
            on = onset_of(seg)
            f0n = 440.0 * 2 ** ((notes[i][0] - 12 - 69) / 12)
            fr, _snr, f0, _b = G.find_partials(seg, FS, on, f0n)
            rb = G.rise_block(seg, FS, on, f0, fr)
            hb = G.hf_block(seg, FS, on)
            w = hb["wave_0_5"]
            tb, eb = onsetm.bb_env(seg, FS, on, f0)
            bl = 20 * np.log10(
                eb[(tb >= 0.03) & (tb <= 0.05)].mean() / eb[(tb >= 0.004) & (tb <= 0.012)].mean()
            )
            if ti == 0:
                wave_ref.append(w)
                corr = 1.0
            else:
                corr = float(np.corrcoef(w, wave_ref[i])[0, 1])
            feats.append(
                dict(
                    tpk_bb=rb["tpk_bb_max"] * 1e3,
                    rise_bb=rb["rise_bb"] * 1e3,
                    hf_0_5=hb["hf_0_5"],
                    hf_tpk=hb["hf_tpk"] * 1e3,
                    hf_corr=corr,
                    bloom=float(bl),
                    hf_abs=hb["hf_0_5"] + 20 * np.log10(hb["steady"]),
                    level=20 * np.log10(hb["steady"]),
                    rise_p1=rb["rise_p"][0] * 1e3,
                )
            )
            s0 = seg[on : on + int(0.03 * FS)]
            a = np.abs(np.fft.rfft(s0 * np.hanning(len(s0)), 1 << 15)) ** 2
            fq = np.fft.rfftfreq(1 << 15, 1 / FS)
            bp = np.array(
                [
                    a[(fq >= lo) & (fq < hi)].sum()
                    for lo, hi in zip(edges[:-1], edges[1:], strict=True)
                ]
            )
            early.append(10 * np.log10(bp / bp.sum()))
        res[t] = dict(feats=feats, early=np.array(early).tolist(), centres=cen.tolist())
    return res


def show_onset(res: dict) -> None:
    tags = list(res)
    ref = tags[0]
    keys = ["bloom", "tpk_bb", "rise_bb", "hf_0_5", "hf_abs", "level", "hf_tpk", "hf_corr"]
    print("per body: median over 11 notes (min..max) of each measure; difference to", ref)
    for t in tags:
        line = []
        for k in keys:
            v = np.array([f[k] for f in res[t]["feats"]])
            if t != ref and k != "hf_corr":
                v = v - np.array([f[k] for f in res[ref]["feats"]])
            line.append(f"{k} {np.median(v):+.2f} ({v.min():+.2f}..{v.max():+.2f})")
        print(t, " | ".join(line))
    cen = np.array(res[ref]["centres"])
    m = (cen >= 100) & (cen <= 300)
    for t in tags:
        e = np.array(res[t]["early"])
        med = np.median(e, 0)
        iqr = np.subtract(*np.percentile(e, [75, 25], axis=0))
        j = np.argmax(med[m])
        print(
            t,
            f"onset-spectrum peak {cen[m][j]:.0f} Hz at {med[m][j]:.1f} dB re total;",
            f"across-note IQR there {iqr[m][j]:.1f} dB;",
            "diff to ref 100-300 Hz max abs",
            f"{np.abs(med[m] - np.median(np.array(res[ref]['early']), 0)[m]).max():.1f} dB",
        )


def partial_b(seg: np.ndarray, key: int) -> tuple[float, float]:
    """(f0 Hz, inharmonicity B) from the regression over strong partials 2-10 (gap_measure)."""
    from refgap import gap_measure as G

    f0n = 440.0 * 2 ** ((key - 12 - 69) / 12)
    on = G.onset_robust(seg, FS)[0]
    _f, _snr, f0, bcoef = G.find_partials(seg, FS, on, f0n)
    return float(f0), float(bcoef)


def chan_features(seg: np.ndarray, key: int, vel: int) -> dict:
    """refgap.features for one channel plus slow-beat and doublet numbers and B."""
    from refgap import extra, features
    from refgap import measure as M

    f = features.note_features(seg, key, vel)
    tr = M.tracks(seg, key)
    on = tr["on"]
    fr = tr["fr"]
    f["f0_hz"], f["B"] = partial_b(seg, key)
    f["beat"] = [features.slow_beat(seg, on, fr[k - 1], tr["f0"])[0] for k in (1, 2, 3, 4)]
    f["doublet"] = [extra.doublet(seg, on, fr, k) for k in (6, 7, 8)]
    return f


def cmd_feat(tags: list[str]) -> dict:
    """chan_features on mono, left and right for every note of every tag (cached as json)."""
    TABLES.mkdir(parents=True, exist_ok=True)
    out: dict = {}
    for t in tags:
        cache = TABLES / f"feat_{t}.json"
        if cache.exists():
            out[t] = json.loads(cache.read_text())
            continue
        x, notes = load(t)
        rows = []
        for i, (key, vel, _t) in enumerate(notes):
            seg = segment(x, notes, i)
            row = {"key": key, "vel": vel, "note": i}
            row["mono"] = chan_features(seg.mean(axis=1), key, vel)
            row["L"] = chan_features(seg[:, 0], key, vel)
            row["R"] = chan_features(seg[:, 1], key, vel)
            on = onset_of(seg.mean(axis=1))
            lw = seg[on + int(0.1 * FS) : on + int(0.2 * FS)]
            row["lr_db"] = float(
                20 * np.log10(np.sqrt((lw[:, 0] ** 2).mean()) / np.sqrt((lw[:, 1] ** 2).mean()))
            )
            side = lw[:, 0] - lw[:, 1]
            row["side_db"] = float(
                20 * np.log10(np.sqrt((side**2).mean()) / np.sqrt((lw.mean(axis=1) ** 2).mean()))
            )
            rows.append(row)
        cache.write_text(json.dumps(rows))
        out[t] = rows
    return out


def lr_by_partial(tag: str, note: int):
    """L-R level (dB) of partials 1-8 in windows 0.05-0.25, 0.25-0.75, 0.75-1.4 s."""
    x, notes = load(tag)
    seg = segment(x, notes, note)
    on = onset_of(seg.mean(axis=1))
    key = notes[note][0]
    fr, ks = track_partials(seg.mean(axis=1), on, 440.0 * 2 ** ((key - 12 - 69) / 12), fmax=1500)
    f0 = fr[0] / ks[0]
    rows = []
    for w in "ABC":
        a = partial_levels(seg[:, 0], on, fr, f0, w)
        b = partial_levels(seg[:, 1], on, fr, f0, w)
        rows.append((a - b)[:8])
    return np.array(rows)


def cmd_tc() -> dict:
    tags = ["tc_off", "tc_on", "tc_on_Ap8", "tc_on_Am8", "tc_on_Bp8", "tc_on_Ap8_h4", "tc_off_Ap8"]
    rows = pooled(tags, "tc_off")
    out: dict = {}
    for t in tags[1:]:
        res = {}
        for w in "ABC":
            by: dict = {}
            for r in rows:
                if r["L"]["tc_off"][w] > -85:
                    by.setdefault(r["k"], []).append(r["L"][t][w] - r["L"]["tc_off"][w])
            res[w] = {
                k: (float(np.median(v)), float(np.max(np.abs(v))), len(v))
                for k, v in sorted(by.items())
                if k <= 16
            }
        # across notes for the largest-change partial
        bn: dict = {}
        for r in rows:
            bn.setdefault((r["key"], r["vel"]), {})[r["k"]] = r["L"][t]["A"] - r["L"]["tc_off"]["A"]
        res["notes"] = {
            f"{k[0]}_{k[1]}": {kk: round(v, 2) for kk, v in d.items() if kk <= 6}
            for k, d in bn.items()
        }
        # high partials pooled
        hi = [
            r["L"][t]["A"] - r["L"]["tc_off"]["A"]
            for r in rows
            if r["k"] > 6 and r["L"]["tc_off"]["A"] > -85
        ]
        res["hi_median"] = float(np.median(hi)) if hi else float("nan")
        res["hi_maxabs"] = float(np.max(np.abs(hi))) if hi else float("nan")
        out[t] = res
    return out


def show_tc(out: dict) -> None:
    for t, res in out.items():
        print("==", t)
        for w in "ABC":
            print(
                " win",
                w,
                " ".join(
                    f"k{k}:{m:+.1f}(max{mx:.1f},n{n})"
                    for k, (m, mx, n) in res[w].items()
                    if k <= 10
                ),
            )
        hi = f"median {res['hi_median']:.2f} dB, max abs {res['hi_maxabs']:.2f} dB"
        print(" partials >6 pooled:", hi)


def tilt(f: dict) -> float:
    """Partials 5-12 against 1-4 (power sum, dB) at 100-200 ms."""
    pl = np.array(f["pl"])
    hi = 10 * np.log10(np.sum(10 ** (pl[4:12] / 10)))
    lo = 10 * np.log10(np.sum(10 ** (pl[0:4] / 10)))
    return float(hi - lo)


def show_feat(feats: dict, vels=(75,), ch: str = "mono") -> None:
    cols = "key vel   f0Hz  B*1e5  lvl   p1   p2   p3   p4   p5   p6  tilt  hiE  p1late"
    cols += "  cent  wob  bloom  beat2 interp"
    for t, rows in feats.items():
        print("==", t)
        print(cols)
        for r in rows:
            if r["vel"] not in vels:
                continue
            f = r[ch]
            pl = f["pl"]
            print(
                f"{r['key']:3d} {r['vel']:3d} {f['f0_hz']:6.1f} {f['B'] * 1e5:6.1f}"
                f" {f['lvl_100_200']:5.1f}"
                f" {pl[0]:5.1f}{pl[1]:5.1f}{pl[2]:5.1f}{pl[3]:5.1f}{pl[4]:5.1f}{pl[5]:5.1f}"
                f" {tilt(f):5.1f} {f['hi_early']:5.0f} {f['p1_late']:6.1f} {f['cents_20_100']:5.1f}"
                f" {f['wobble_db']:4.1f} {f['bloom_db']:5.1f} {f['beat'][1]:5.2f}"
                f" {f['interp_frac']:.3f}"
            )


def cmd_cmp(a: str, b: str) -> list:
    """Per note: level of (b - a) re a, per channel, 0-0.5 s after the onset (dB)."""
    xa, notes = load(a)
    xb, _ = load(b)
    rows = []
    for i, (key, vel, _t) in enumerate(notes):
        sa, sb = segment(xa, notes, i), segment(xb, notes, i)
        on = onset_of(sa.mean(axis=1))
        n = min(len(sa), len(sb))
        w = slice(on, min(on + int(0.5 * FS), n))
        r = []
        for c in range(2):
            d = np.sqrt(np.mean((sb[w, c] - sa[w, c]) ** 2) + 1e-30)
            ref = np.sqrt(np.mean(sa[w, c] ** 2) + 1e-30)
            r.append(float(20 * np.log10(d / ref)))
        rows.append((key, vel, r[0], r[1]))
    return rows


def rel_to_mean(rows, tags, win="A", floor=-85.0):
    """Per partial present in all bodies: level minus the mean over bodies (dB)."""
    f, d = [], {t: [] for t in tags}
    for r in rows:
        v = [r["L"][t][win] for t in tags]
        if min(v) < floor:
            continue
        f.append(r["f"])
        m = float(np.mean(v))
        for t, x in zip(tags, v, strict=True):
            d[t].append(x - m)
    return np.array(f), {t: np.array(v) for t, v in d.items()}


def decay_by_bin(rows, tag, ref, floor=-85.0):
    """Per bin: median of (ratio(B) - ratio(A)) / 0.35 s in dB/s (+ = decays slower)."""
    f, dd = [], []
    for r in rows:
        v = [r["L"][tag]["A"], r["L"][ref]["A"], r["L"][tag]["B"], r["L"][ref]["B"]]
        if min(v) < floor:
            continue
        f.append(r["f"])
        dd.append(((v[2] - v[3]) - (v[0] - v[1])) / 0.35)
    return bin_stats(np.array(f), np.array(dd))


def fmt_bins(stats, with_n=True):
    out = []
    for _lo, _hi, n, med, a, b in stats:
        out.append(f"{med:+.1f} [{a:+.0f},{b:+.0f}] n{n}" if n >= 3 else "-")
    return out


def cmd_report() -> None:
    tags = [f"body_{n}" for n, _ in BODIES]
    lines = []
    hdr = "| bin (Hz) | " + " | ".join(t[5:] for t in tags[1:]) + " |"
    lines += [
        "Ratio (dB re MILANO_V3), window 0.05-0.25 s, default settings; median [16th,84th pct] nN",
        "",
        hdr,
        "|---" * 7 + "|",
    ]
    for suf, name in (("", "default"), ("_i0", "interference 0")):
        rows = json.loads((TABLES / f"bodies_rows{suf}.json").read_text())
        tg = [f"body_{n}{suf}" for n, _ in BODIES]
        cols = []
        for t in tg[1:]:
            f, d, *_ = ratio_arrays(rows, t, tg[0], "A")
            cols.append(fmt_bins(bin_stats(f, d)))
        lines += ["", f"[{name}]"]
        for j, (lo, hi) in enumerate(zip(BINS[:-1], BINS[1:], strict=True)):
            lines.append(f"| {lo}-{hi} | " + " | ".join(c[j] for c in cols) + " |")
        lines += [
            "",
            f"[{name}] decay difference re MILANO_V3 (dB/s, + = slower decay), 0.15 s to 0.5 s",
        ]
        cols = [fmt_bins(decay_by_bin(rows, t, tg[0])) for t in tg[1:]]
        for j, (lo, hi) in enumerate(zip(BINS[:-1], BINS[1:], strict=True)):
            lines.append(f"| {lo}-{hi} | " + " | ".join(c[j] for c in cols) + " |")
        f, rel = rel_to_mean(rows, tg)
        lines += ["", f"[{name}] level re the mean of the 7 bodies (dB), window A"]
        cols = [fmt_bins(bin_stats(f, rel[t])) for t in tg]
        lines.append("| bin | " + " | ".join(t[5:] for t in tg) + " |")
        for j, (lo, hi) in enumerate(zip(BINS[:-1], BINS[1:], strict=True)):
            lines.append(f"| {lo}-{hi} | " + " | ".join(c[j] for c in cols) + " |")
    (TABLES / "bodies_report.txt").write_text("\n".join(lines))
    print("\n".join(lines))


BAND_EDGES = 40.0 * 2 ** (np.arange(0, 7.1, 1 / 3))  # 40 Hz .. 5.1 kHz in 1/3-octave steps
BAND_WINS = {"onset": (0.0, 0.03), "body": (0.03, 0.3), "tail": (0.3, 0.8)}


def band_powers(x: np.ndarray, on: int, t0: float, t1: float) -> np.ndarray:
    s = x[on + int(t0 * FS) : on + int(t1 * FS)]
    a = np.abs(np.fft.rfft(s * np.hanning(len(s)), 1 << 16)) ** 2
    fq = np.fft.rfftfreq(1 << 16, 1 / FS)
    return np.array(
        [
            a[(fq >= lo) & (fq < hi)].sum()
            for lo, hi in zip(BAND_EDGES[:-1], BAND_EDGES[1:], strict=True)
        ]
    )


def cmd_bands(suffix: str = "") -> dict:
    """1/3-octave band energy of each body re MILANO_V3 over the 11 notes at velocity 75 (all
    content, partials and noise): median over notes, 16th and 84th percentile, per window."""
    tags = [f"body_{n}{suffix}" for n, _ in BODIES]
    pw: dict = {}
    for t in tags:
        x, notes = load(t)
        pw[t] = {w: [] for w in BAND_WINS}
        for i in range(11):
            seg = mono(segment(x, notes, i))
            on = onset_of(seg)
            for w, (t0, t1) in BAND_WINS.items():
                pw[t][w].append(band_powers(seg, on, t0, t1))
    out: dict = {"centres": np.sqrt(BAND_EDGES[:-1] * BAND_EDGES[1:]).tolist()}
    for t in tags[1:]:
        out[t] = {}
        for w in BAND_WINS:
            a, r = np.array(pw[t][w]), np.array(pw[tags[0]][w])
            tot = r.sum(1, keepdims=True)
            ok = r > tot * 10 ** (-80 / 10)  # bands within 80 dB of the note's total in the ref
            d = np.where(ok, 10 * np.log10((a + 1e-30) / (r + 1e-30)), np.nan)
            out[t][w] = [
                np.nanpercentile(d[:, j], [16, 50, 84]).tolist() if ok[:, j].sum() >= 4 else None
                for j in range(d.shape[1])
            ]
    return out


def lr_balance(tag: str) -> list[tuple[int, int, float, float]]:
    """(key, vel, mean L-R dB over 0.05-1.45 s in 100 ms frames, range of the frames)."""
    x, notes = load(tag)
    out = []
    for i, (key, vel, _t) in enumerate(notes):
        seg = segment(x, notes, i)
        on = onset_of(seg.mean(axis=1))
        fr = []
        for a in np.arange(0.05, 1.5, 0.1):
            s = seg[on + int(a * FS) : on + int((a + 0.1) * FS)]
            if len(s) < 4000:
                break
            fr.append(
                20 * np.log10(np.sqrt((s[:, 0] ** 2).mean()) / np.sqrt((s[:, 1] ** 2).mean()))
            )
        out.append((key, vel, float(np.mean(fr)), float(np.ptp(fr))))
    return out


def cmd_plots() -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    PLOTS.mkdir(parents=True, exist_ok=True)
    names = [n for n, _ in BODIES]
    ref = f"body_{names[0]}"
    rows = json.loads((TABLES / "bodies_rows.json").read_text())
    rows0 = json.loads((TABLES / "bodies_rows_i0.json").read_text())
    bands = json.loads((TABLES / "bands.json").read_text())
    cen = np.array(bands["centres"])

    # 1. body ratio versus frequency
    fig, axs = plt.subplots(2, 3, figsize=(15, 8), sharex=True, sharey=True)
    for ax, n in zip(axs.flat, names[1:], strict=True):
        t = f"body_{n}"
        f, d, *_ = ratio_arrays(rows, t, ref, "A")
        f0, d0, *_ = ratio_arrays(rows0, t + "_i0", ref + "_i0", "A")
        ax.scatter(f, d, s=7, c="0.65", label="partials, default (0.05-0.25 s)")
        ax.scatter(f0, d0, s=7, c="tab:cyan", alpha=0.6, label="partials, interference 0")
        for w, c, ls in (
            ("onset", "k", "-"),
            ("body", "tab:red", "--"),
            ("tail", "tab:green", ":"),
        ):
            v = bands[t][w]
            xs = [cen[j] for j, e in enumerate(v) if e]
            ys = [e[1] for e in v if e]
            ax.plot(
                xs, ys, c=c, ls=ls, lw=2, label=f"1/3-oct bands, {w} window, median of 11 notes"
            )
        ax.axhline(0, c="0.3", lw=0.5)
        ax.set_xscale("log")
        ax.set_xlim(40, 5000)
        ax.set_ylim(-20, 20)
        ax.set_title(f"{n} re {names[0]}")
        ax.grid(alpha=0.3)
    axs[1, 0].set_xlabel("frequency (Hz)")
    axs[1, 1].set_xlabel("frequency (Hz)")
    axs[1, 2].set_xlabel("frequency (Hz)")
    axs[0, 0].set_ylabel("level ratio (dB)")
    axs[1, 0].set_ylabel("level ratio (dB)")
    axs[0, 0].legend(fontsize=7, loc="lower left")
    fig.suptitle("SWAM pizzicato: body level re MILANO_V3 against frequency")
    fig.tight_layout()
    fig.savefig(PLOTS / "body_ratio.png", dpi=110)
    plt.close(fig)

    # 2. is it a filter? time and velocity dependence
    fig, axs = plt.subplots(1, 3, figsize=(15, 4.8))
    for n, c in (("TORINO_V3", "tab:blue"), ("NAPOLI_V3", "tab:orange"), ("ELECTRIC", "tab:green")):
        t = f"body_{n}"
        for w, ls in (("onset", "-"), ("body", "--"), ("tail", ":")):
            v = bands[t][w]
            axs[0].plot(
                [cen[j] for j, e in enumerate(v) if e],
                [e[1] for e in v if e],
                c=c,
                ls=ls,
                label=f"{n} {w}",
            )
    axs[0].set_xscale("log")
    axs[0].set_xlabel("frequency (Hz)")
    axs[0].set_ylabel("band ratio re MILANO_V3 (dB)")
    axs[0].set_title("same bodies, three windows after the onset")
    axs[0].legend(fontsize=6, ncol=3)
    axs[0].grid(alpha=0.3)
    for suf, rr, c in (("", rows, "tab:red"), ("_i0", rows0, "tab:cyan")):
        for n, mk in (("TORINO_V3", "o"), ("NAPOLI_V3", "x")):
            t, r0 = f"body_{n}{suf}", f"body_{names[0]}{suf}"
            xs, ys = [], []
            for key in (40, 52, 64):
                by: dict = {}
                for r in rr:
                    if r["key"] == key and min(r["L"][t]["A"], r["L"][r0]["A"]) > -85:
                        by.setdefault(r["vel"], {})[r["k"]] = r["L"][t]["A"] - r["L"][r0]["A"]
                for k in set(by[30]) & set(by[120]):
                    xs.append(by[30][k])
                    ys.append(by[120][k])
            axs[1].scatter(
                xs,
                ys,
                s=14,
                c=c,
                marker=mk,
                alpha=0.7,
                label=f"{n}{' interference 0' if suf else ' default'}",
            )
    axs[1].plot([-15, 25], [-15, 25], "k", lw=0.5)
    axs[1].set_xlabel("ratio at velocity 30 (dB)")
    axs[1].set_ylabel("ratio at velocity 120 (dB)")
    axs[1].set_title("same partial, keys 40/52/64: a filter lies on the line")
    axs[1].legend(fontsize=7)
    axs[1].grid(alpha=0.3)
    for n in names[1:]:
        st = decay_by_bin(rows, f"body_{n}", ref)
        axs[2].plot(
            [np.sqrt(lo * hi) for lo, hi, k, *_ in st if k >= 3],
            [m for _l, _h, k, m, *_ in st if k >= 3],
            marker="o",
            label=n,
        )
    axs[2].axhline(0, c="0.3", lw=0.5)
    axs[2].set_xscale("log")
    axs[2].set_xlabel("frequency (Hz)")
    axs[2].set_ylabel("decay-rate difference re MILANO_V3 (dB/s, + slower)")
    axs[2].set_title("partial decay, 0.15 to 0.5 s")
    axs[2].legend(fontsize=7)
    axs[2].grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(PLOTS / "body_filter_test.png", dpi=110)
    plt.close(fig)

    # 3. timbral correction
    tc = cmd_tc()
    fig, axs = plt.subplots(1, 2, figsize=(12, 4.5), sharey=True)
    labs = {
        "tc_on": "on, gains 0 dB",
        "tc_on_Ap8": "on, A +8 dB (A=2)",
        "tc_on_Am8": "on, A -8 dB (A=2)",
        "tc_on_Bp8": "on, B +8 dB (B=3)",
        "tc_on_Ap8_h4": "on, A +8 dB, A=4",
    }
    for ax, w in zip(axs, ("A", "C"), strict=True):
        for t, lab in labs.items():
            ks = [k for k in tc[t][w] if k <= 10]
            ax.plot(ks, [tc[t][w][k][0] for k in ks], marker="o", label=lab)
        ax.set_xlabel("partial number")
        ax.set_title("0.05-0.25 s" if w == "A" else "0.75-1.4 s")
        ax.grid(alpha=0.3)
    axs[0].set_ylabel("level change re Timbral Correction off (dB, median of 9 notes)")
    axs[0].legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(PLOTS / "timbral_correction.png", dpi=110)
    plt.close(fig)

    # 4. fingering and panning
    pos = {
        "fing_mid": "Mid",
        "fing_bridge": "Near the Bridge",
        "fing_nut": "Near the Nut+Open",
        "virtual_fing_bridge": "Virtual string",
    }
    ft = {t: json.loads((TABLES / f"feat_{t}.json").read_text()) for t in pos}
    fig, axs = plt.subplots(2, 2, figsize=(13, 9))
    for t, lab in pos.items():
        for r in ft[t]:
            if (r["key"], r["vel"]) == (52, 75):
                axs[0, 0].plot(range(1, 13), r["mono"]["pl"], marker=".", label=lab)
    axs[0, 0].set_xlabel("partial number")
    axs[0, 0].set_ylabel("level 100-200 ms (dBFS)")
    axs[0, 0].set_title("key 52 velocity 75: partial levels by position")
    axs[0, 0].legend(fontsize=7)
    axs[0, 0].grid(alpha=0.3)
    keys = [49, 52, 55, 58, 61]
    for j, (t, lab) in enumerate(pos.items()):
        v = [
            next(r for r in ft[t] if r["key"] == k and r["vel"] == 75)["mono"]["p1_late"]
            for k in keys
        ]
        axs[0, 1].bar(np.arange(5) + j * 0.2 - 0.3, v, width=0.2, label=lab)
    axs[0, 1].set_xticks(range(5), [str(k) for k in keys])
    axs[0, 1].set_xlabel("written key")
    axs[0, 1].set_ylabel("partial 1 decay 0.3-0.8 s (dB/s)")
    axs[0, 1].set_title("velocity 75: fundamental decay by position")
    axs[0, 1].grid(alpha=0.3)
    for tag, mk in (
        ("pan_dyn1", "o"),
        ("pan_dyn2", "s"),
        ("pan_acoust", "x"),
        ("pan_balance", "+"),
        ("pan_virtual", "^"),
    ):
        lb = lr_balance(tag)
        axs[1, 0].scatter(
            [f"{k}/{v}" for k, v, *_ in lb[:7]],
            [m for *_, m, _r in lb[:7]],
            marker=mk,
            s=40,
            label=tag,
        )
    axs[1, 0].set_ylabel("mean L-R level (dB)")
    axs[1, 0].set_title("panpot type: stereo balance per note (key/velocity)")
    axs[1, 0].legend(fontsize=7)
    axs[1, 0].grid(alpha=0.3)
    pt = {
        t: json.loads((TABLES / f"feat_{t}.json").read_text())
        for t in ("pan_acoust", "pan_dyn1", "pan_virtual")
    }
    w = 0.25
    for j, (t, lab) in enumerate(
        (("pan_acoust", "Real, Acoustic"), ("pan_dyn1", "Real, Dyn1"), ("pan_virtual", "Virtual"))
    ):
        rr = [r for r in pt[t] if r["key"] == 49][:3]
        vals = [r["mono"]["doublet"][0][0] for r in rr]
        axs[1, 1].bar(np.arange(3) + j * w - w, vals, width=w, label=lab)
    axs[1, 1].set_xticks(
        range(3), [f"v{r['vel']}" for r in [r for r in pt["pan_acoust"] if r["key"] == 49][:3]]
    )
    axs[1, 1].set_ylabel("strongest line 3-12 Hz from partial 6, re partial 6 (dB)")
    axs[1, 1].set_title("key 49: the 6 Hz line by string model and panpot")
    axs[1, 1].legend(fontsize=7)
    axs[1, 1].grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(PLOTS / "fingering_pan.png", dpi=110)
    plt.close(fig)
    print("plots written to", PLOTS)


AUD_NOTES = [(40, 75), (46, 75), (52, 75), (58, 75), (64, 75), (52, 120)]


def cmd_audition() -> None:
    """Six notes by seven bodies, 2.5 s, matched to -20 LUFS within a note (lowered together if a
    peak would pass -1 dBFS)."""
    import pyloudnorm as pyln

    meter = pyln.Meter(FS)
    out = CACHE / "audition"
    data = {}
    for n, _v in BODIES:
        data[n] = load(f"body_{n}")
    for key, vel in AUD_NOTES:
        i = BODY_NOTES.index((key, vel))
        clips = {}
        for n, (x, notes) in data.items():
            a = int((notes[i][2] - 0.02) * FS)
            c = x[a : a + int(2.5 * FS)].copy()
            m = int(0.03 * FS)
            c[-m:] *= np.linspace(1, 0, m)[:, None]
            clips[n] = c
        target = -20.0
        gains = {n: 10 ** ((target - meter.integrated_loudness(c)) / 20) for n, c in clips.items()}
        peak = max(np.abs(clips[n]).max() * gains[n] for n in clips)
        drop = 1.0
        if peak > 10 ** (-1 / 20):
            drop = 10 ** (-1 / 20) / peak
        for n, c in clips.items():
            d = out / n
            d.mkdir(parents=True, exist_ok=True)
            sf.write(d / f"note_k{key}_v{vel}.wav", c * gains[n] * drop, FS, subtype="PCM_24")
        lu = [round(float(meter.integrated_loudness(clips[n] * gains[n] * drop)), 1) for n in clips]
        pk = [
            round(float(20 * np.log10(np.abs(clips[n] * gains[n] * drop).max())), 1) for n in clips
        ]
        print(f"k{key} v{vel}: LUFS {lu} peak dBFS {pk}")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "render":
        names = sys.argv[2:] or list(GROUPS)
        for n in names:
            print("render", n, flush=True)
            print(render(n))
    elif cmd == "bodies":
        show_bodies(cmd_bodies(sys.argv[2] if len(sys.argv) > 2 else ""))
    elif cmd == "feat":
        vels = tuple(int(v) for v in sys.argv[2].split(","))
        ch = sys.argv[3]
        show_feat(cmd_feat(sys.argv[4:]), vels, ch)
    elif cmd == "cmp":
        for key, vel, ll, rr in cmd_cmp(sys.argv[2], sys.argv[3]):
            print(f"{key:3d} {vel:3d}  L {ll:7.1f} dB  R {rr:7.1f} dB")
    elif cmd == "report":
        cmd_report()
    elif cmd == "bands":
        sfx = sys.argv[2] if len(sys.argv) > 2 else ""
        res = cmd_bands(sfx)
        (TABLES / f"bands{sfx}.json").write_text(json.dumps(res))
        c = res["centres"]
        for t in res:
            if t == "centres":
                continue
            for w in BAND_WINS:
                print(
                    t, w, " ".join(f"{c[j]:.0f}:{v[1]:+.0f}" for j, v in enumerate(res[t][w]) if v)
                )
    elif cmd == "plots":
        cmd_plots()
    elif cmd == "audition":
        cmd_audition()
    elif cmd == "tc":
        show_tc(cmd_tc())
    elif cmd == "onset":
        show_onset(cmd_onset(sys.argv[2] if len(sys.argv) > 2 else ""))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
