"""Offline audition: our bare string through the fitted body and attack model, on the owner's takes.

    uv run --project tools/bodyfit python -m bodyfit.audition \
        --body tools/bodyfit/out/body_modes.json --attack tools/bodyfit/out/attack.json

Inputs: cache/bodyfit/takes-bare/<take>.wav (render --set body=0, below the limiter),
corpus/takes/<take>.mid, cache/takes/swam/<take>.wav, and the round-1 renders
cache/takes/synth-r1c/<take>.wav for "before". Writes loudness-matched (to SWAM's mid channel,
integrated LUFS) mono WAVs to cache/takes/synth-bodyfit/ and prints, against SWAM:

* long-term octave-band spectrum (each file's band power re its own total), before and after,
* early (0-80 ms), middle (80-400 ms) and late (400-800 ms) octave-band levels summed over
  plucked notes, in dB
  after loudness matching. Late windows are cut at the next pluck; notes with less than 0.6 s
  to the next pluck are left out of the late figure.

Which notes are plucked (not legato) is read from the bare render: a pluck puts a broadband pulse
on the output, so the 3 kHz+ band jumps by more than 12 dB within 15 ms of the note-on.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib
import mido
import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy.signal import butter, sosfilt, welch

from . import attackmodel, bodyrs, data

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

TAKES = [
    "2026-11-12_s_take1_a",
    "2026-11-12_s_take1_b",
    "2026-11-12_s_take1_c",
    "2026-11-12_s_take1_d",
]
OCT = 31.25 * 2 ** np.arange(9)  # 31 Hz .. 8 kHz
EB = 62.5 * 2 ** np.arange(8)
SYN_LAT = 0.002


def note_ons(mid: Path):
    t, out = 0.0, []
    for msg in mido.MidiFile(str(mid)):
        t += msg.time
        if msg.type == "note_on" and msg.velocity > 0:
            out.append((t, msg.velocity, msg.note))
    return out


def plucked(bare, sr, notes):
    sos = butter(2, 3000, btype="high", fs=sr, output="sos")
    h = sosfilt(sos, bare)
    out = []
    for t, v, k in notes:
        s = int((t + SYN_LAT) * sr)
        pre = h[max(0, s - int(0.012 * sr)) : max(1, s - int(0.002 * sr))]
        post = h[s : s + int(0.015 * sr)]
        if post.size == 0:
            continue
        e_pre = np.mean(pre**2) + 1e-20
        if 10 * np.log10(np.max(post**2) / e_pre) > 12:
            j = int(np.argmax(np.abs(post) > 0.3 * np.abs(post).max()))
            out.append((s / sr + j / sr, v, k))
    return out


def swam_latency():
    S = data.table("cache/bodyfit/tables/swam_held_mid.npz")
    keys, lat = S["key"], S["latency"]
    ks = np.unique(keys)
    return ks, np.array([np.median(lat[keys == k]) for k in ks])


def ltas(x, sr):
    f, p = welch(x, sr, nperseg=1 << 14)
    tot = p[(f >= 20) & (f < 11300)].sum()
    return np.array(
        [10 * np.log10(p[(f >= c / np.sqrt(2)) & (f < c * np.sqrt(2))].sum() / tot) for c in OCT]
    )


def window_bands(x, sr, onsets, a, b, nxt):
    sos = [
        butter(
            2, [c / np.sqrt(2), min(c * np.sqrt(2), 0.45 * sr)], btype="band", fs=sr, output="sos"
        )
        for c in EB
    ]
    acc = np.zeros(len(EB) + 1)
    cnt = 0
    for t, tn in zip(onsets, nxt, strict=True):
        if a >= 0.4 and tn - t < 0.6:
            continue
        s0, s1 = int((t + a) * sr), int(min(t + b, tn) * sr)
        lo = max(0, s0 - int(0.2 * sr))
        seg = x[lo:s1]
        if s1 <= s0 or s1 > len(x):
            continue
        acc[0] += np.sum(seg[s0 - lo :] ** 2)
        for i, so in enumerate(sos):
            y = sosfilt(so, seg)[s0 - lo :]
            acc[i + 1] += np.sum(y**2)
        cnt += 1
    return 10 * np.log10(acc / sr + 1e-30), cnt


def match(x, sr, ref_lufs, meter):
    return x * 10 ** ((ref_lufs - meter.integrated_loudness(x)) / 20)


def soft_limit(x, knee=0.8):
    """Like the engine's output limiter: linear to the knee, tanh shoulder above it."""
    a = np.abs(x)
    over = a > knee
    y = x.copy()
    y[over] = np.sign(x[over]) * (knee + (1 - knee) * np.tanh((a[over] - knee) / (1 - knee)))
    return y


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--body", type=Path, required=True)
    ap.add_argument("--attack", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=Path("cache/takes/synth-bodyfit"))
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()
    body = bodyrs.BodySpec.load(a.body)
    att = attackmodel.AttackSpec.load(a.attack) if a.attack else None
    lk, lv = swam_latency()
    a.out.mkdir(parents=True, exist_ok=True)
    L = {"before": [], "after": []}
    E = {"before": [], "after": []}
    names = ["all", *[f"{int(c)}" for c in EB]]
    for take in TAKES:
        bare, sr = sf.read(f"cache/bodyfit/takes-bare/{take}.wav")
        sw, _ = sf.read(f"cache/takes/swam/{take}.wav", always_2d=True)
        sw = sw.mean(1)
        r1, _ = sf.read(f"cache/takes/synth-r1c/{take}.wav", always_2d=True)
        r1 = r1.mean(1)
        meter = pyln.Meter(sr)
        ref = meter.integrated_loudness(sw)
        notes = note_ons(Path(f"corpus/takes/{take}.mid"))
        pl = plucked(bare, sr, notes)
        y = attackmodel.apply(att, body, sr, bare, pl, refine=False)
        y = match(y, sr, ref, meter)
        r1 = match(r1, sr, ref, meter)
        peak = 20 * np.log10(np.abs(y).max())
        y = soft_limit(y)
        if not a.no_write:
            sf.write(a.out / f"{take}.wav", y.astype(np.float32), sr, subtype="FLOAT")
        print(
            f"{take}: {len(notes)} note-ons, {len(pl)} plucked; SWAM {ref:.1f} LUFS; "
            f"after peak {peak:.1f} dBFS before the soft limiter"
        )
        ls = ltas(sw, sr)
        L["before"].append(ltas(r1, sr) - ls)
        L["after"].append(ltas(y, sr) - ls)
        # onsets: synth = detected pulse; SWAM = note time + its measured latency at that key
        t_syn = [p[0] for p in pl]
        t_sw = [p[0] - SYN_LAT + np.interp(p[2], lk, lv) for p in pl]
        nxt_syn = [*t_syn[1:], len(bare) / sr]
        nxt_sw = [*t_sw[1:], len(sw) / sr]
        for key, sig in (("before", r1), ("after", y)):
            row = []
            for w0, w1 in ((0.0, 0.08), (0.08, 0.4), (0.4, 0.8)):
                es, _ = window_bands(sw, sr, t_sw, w0, w1, nxt_sw)
                ey, cnt = window_bands(sig, sr, t_syn, w0, w1, nxt_syn)
                row.append(ey - es)
                if key == "after":
                    print(f"   window {w0 * 1000:.0f}-{w1 * 1000:.0f} ms: {cnt} notes")
            E[key].append(row)
    print("== long-term octave spectrum, synth minus SWAM (dB, each re own total), mean of 4 takes")
    print("          " + " ".join(f"{int(c):>6d}" for c in OCT))
    for k in ("before", "after"):
        m = np.mean(L[k], 0)
        print(f"  {k:7s} " + " ".join(f"{x:+6.1f}" for x in m))
        print(
            "  per-take range "
            + " ".join(f"{np.ptp(np.array(L[k])[:, i]):6.1f}" for i in range(len(OCT)))
        )
    print("== early / late band level, synth minus SWAM (dB, loudness-matched), mean of 4 takes")
    print("                 " + " ".join(f"{n:>6s}" for n in names))
    for k in ("before", "after"):
        m = np.mean(E[k], 0)
        print(f"  {k:7s} 0-80    " + " ".join(f"{x:+6.1f}" for x in m[0]))
        print(f"  {k:7s} 80-400  " + " ".join(f"{x:+6.1f}" for x in m[1]))
        print(f"  {k:7s} 400-800 " + " ".join(f"{x:+6.1f}" for x in m[2]))
    np.savez(
        "cache/bodyfit/tables/audition.npz",
        oct=OCT,
        eb=EB,
        **{f"L_{k}": np.array(v) for k, v in L.items()},
        **{f"E_{k}": np.array(v) for k, v in E.items()},
    )
    fig, ax = plt.subplots(1, 4, figsize=(18, 4), sharey=True)
    for k, c in (("before", "C1"), ("after", "C0")):
        ax[0].plot(OCT, np.mean(L[k], 0), "o-", color=c, label=k)
        for j, ttl in enumerate(("0-80 ms", "80-400 ms", "400-800 ms")):
            ax[j + 1].plot(EB, np.mean(E[k], 0)[j][1:], "o-", color=c, label=k)
            ax[j + 1].set_title(f"{ttl} band level, synth - SWAM")
    ax[0].set_title("long-term spectrum, synth - SWAM")
    for x in ax:
        x.set_xscale("log")
        x.axhline(0, color="k", lw=0.5)
        x.grid(alpha=0.3)
        x.set_ylim(-25, 20)
    ax[0].legend()
    plt.tight_layout()
    plt.savefig("cache/bodyfit/plots/audition.png", dpi=70)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
