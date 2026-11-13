# /// script
# dependencies = ["numpy", "scipy", "soundfile", "mido"]
# ///
"""Per-case features from SWAM audio, one short segment at a time.
analyze.py heldout predictions.json wav out.json
analyze.py take take.mid wav out.json"""

import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

import meas
from rule import LEGATO_GRACE, choose

K = json.load(open(Path(__file__).with_name("calib.json")))["K"]
meas.K_SPAN = K


def read(wav, a, b):
    info = sf.info(wav)
    fs = info.samplerate
    a = max(0, int(a * fs))
    b = min(info.frames, int(b * fs))
    x, _ = sf.read(wav, start=a, stop=b, dtype="float64", always_2d=True)
    return x.mean(1), fs, a / fs


def features(wav, c):
    a = c["t1"] - 0.35
    t_end_abs = c["t_end"]
    b = t_end_abs + 0.45
    x, fs, off = read(wav, a, b)
    t1 = c["t1"] - off
    t_end = t_end_abs - off
    t, p, lv, span = meas.yin(x, fs, [c["ph"], c["ps"]])
    r = meas.transition(t, p, t1, t_end, c["ph"], c["ps"], pre_lo=c["t0"] - off + 0.03)
    r["span"] = span
    if "dur_raw" in r:
        r["dur"] = meas.span_correct(r["dur_raw"], span)
    th, e = meas.band_env(x, fs)
    r["burst"] = meas.burst(th, e, t1)
    r["flux"] = meas.flux(x, fs, t1)
    bs2 = (th > t1 - 0.012) & (th < t1 - 0.002)
    pk2 = (th > t1 - 0.002) & (th < t1 + 0.03)
    r["burst_s"] = float(e[pk2].max() - np.median(e[bs2])) if bs2.any() and pk2.any() else np.nan
    pk = (th > t1 - 0.003) & (th < t1 + 0.035)
    r["hf_peak"] = float(e[pk].max()) if pk.any() else np.nan
    bs = (th > t1 - 0.06) & (th < t1 - 0.008)
    r["hf_base"] = float(np.median(e[bs])) if bs.any() else np.nan

    # low-frequency level continuity (frame RMS from the tracker, dB)
    def lvat(u, w=0.02):
        s = (t > u - w) & (t < u + w)
        return float(np.median(lv[s])) if s.any() else np.nan

    r["lv_pre"] = lvat(t1 - 0.04)
    r["lv_post"] = lvat(t1 + 0.08)
    r["bright"] = r["hf_peak"] - max(r["lv_pre"], r["lv_post"])
    r["bright_pre"] = r["hf_base"] - r["lv_pre"]
    # held-note persistence: H harmonics (not shared with S) before vs after
    pa = max(t1 - 0.25, c["t0"] - off + 0.08)
    pb = t1 - 0.005
    qa = min(t1 + 0.15, t_end - 0.2)
    qb = qa + 0.2
    if pb - pa > 0.06 and qb <= t_end + 0.01 and abs(c["ps"] - c["ph"]) >= 2:
        r["h_pre"] = meas.comb_db(x, fs, pa, pb, c["ph"], c["ps"])
        r["h_post"] = meas.comb_db(x, fs, qa, qb, c["ph"], c["ps"])
        r["s_pre"] = meas.comb_db(x, fs, pa, pb, c["ps"], c["ph"])
        r["s_post"] = meas.comb_db(x, fs, qa, qb, c["ps"], c["ph"])
        # normalise by window length difference
        r["h_drop"] = r["h_post"] - r["h_pre"] - 10 * np.log10((qb - qa) / (pb - pa))
    r["reaches"] = bool(not np.isnan(r["fin"]) and abs(r["fin"] - c["ps"]) < 0.5)
    r["stays_h"] = bool(not np.isnan(r["fin"]) and abs(r["fin"] - c["ph"]) < 0.5)
    return r


def take_pairs(mid_path):
    import mido

    m = mido.MidiFile(mid_path)
    t = 0
    notes = []
    down = {}
    ped = []
    pv = 0
    for msg in m:
        t += msg.time
        if msg.type == "note_on" and msg.velocity > 0:
            down[msg.note] = len(notes)
            notes.append(dict(p=msg.note, v=msg.velocity, on=t, off=None))
        elif msg.type in ("note_off", "note_on") and msg.note in down:
            notes[down.pop(msg.note)]["off"] = t
        elif msg.type == "control_change" and msg.control == 64:
            ped.append((t, msg.value))
    pairs = []
    for j, s in enumerate(notes):
        held = [
            h
            for h in notes[:j]
            if h["off"] is not None and h["off"] >= s["on"] - LEGATO_GRACE and h["on"] < s["on"]
        ]
        if not held:
            continue
        h = max(held, key=lambda h: h["on"])
        nxt = [n["on"] for n in notes[j + 1 :] if n["on"] > s["on"]]
        pv = max([v for (tt, v) in ped if tt <= s["on"]] or [0])
        pairs.append(
            dict(
                id=f"n{j}",
                ph=h["p"],
                ps=s["p"],
                iv=s["p"] - h["p"],
                vh=h["v"],
                vs=s["v"],
                t0=h["on"],
                t1=s["on"],
                h_off=h["off"],
                s_off=s["off"],
                gap=h["off"] - s["on"],
                age=s["on"] - h["on"],
                nheld=len(held),
                pedal=pv >= 64,
                next_on=nxt[0] if nxt else None,
            )
        )
    for c in pairs:
        f, c3, T = choose(c["ph"], c["vh"], c["ps"], c["vs"], True, c["age"])
        c |= dict(pred=f, pred3=c3, predT=T)
    return pairs


def main():
    mode, src, wav, out = sys.argv[1:5]
    cases = json.load(open(src)) if mode == "heldout" else take_pairs(src)
    res = []
    for c in cases:
        ends = [c["s_off"]] + ([c["next_on"]] if c.get("next_on") else [])
        if c["h_off"] < c["s_off"] and c["h_off"] > c["t1"] + 0.05:
            pass
        c["t_end"] = min(ends)
        c["feat"] = features(wav, c)
        res.append(c)
    json.dump(res, open(out, "w"), indent=1, default=float)
    print(len(res), "cases ->", out)


if __name__ == "__main__":
    main()
