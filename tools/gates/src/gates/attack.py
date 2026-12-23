"""The first 100 ms and what changes with force: real bass beside synths.

    uv run --project tools/gates python -m gates.attack <label> [<label> ...]

Per note: energy in 0-30 ms against 60-120 ms in four bands (dB); early pitch (cents: partials
1-6 at 30-90 ms over 300-700 ms, by phase); the click: 0-30 ms level of each band
under the lowest (dB); start level of the partials by frequency at each dynamic.
"""

from __future__ import annotations

import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import soundfile as sf
from refgap import gap_real as R
from refgap.gap_measure import onset_robust
from scipy.signal import butter, sosfiltfilt

from gates.measure import decimate, tracks
from gates.run import OUT, room_noise

BANDS = ((40, 200), (200, 700), (700, 2500), (2500, 9000))
EDGE = (60, 130, 200, 300, 450, 650, 900, 1300, 2400)


def feats(x, fs, f0, noise):
    on, _ = onset_robust(x, fs)
    out, click = [], []
    for a, b in BANDS:
        y = sosfiltfilt(butter(3, (a, min(b, 0.45 * fs)), "band", fs=fs, output="sos"), x) ** 2
        s = [y[on + int(p * fs) : on + int(q * fs)].mean() for p, q in ((0, 0.03), (0.06, 0.12))]
        out.append(10 * np.log10(s[0] / max(s[1], 1e-30)))
        click.append(10 * np.log10(s[0]))
    tr = tracks(x, fs, f0, noise)
    y, fd = decimate(x[int(tr["onset"] * fs) :], fs)
    c = []
    for k in range(min(6, len(tr["f"]))):
        f = tr["f"][k]
        n = int(max(2.5 / f0, 0.03) * fd) | 1
        w = np.hanning(n)
        z = np.convolve(y * np.exp(-2j * np.pi * f * np.arange(len(y)) / fd), w / w.sum(), "same")
        ph = np.unwrap(np.angle(z))

        def slope(a, b, ph=ph):
            i = slice(int(a * fd), int(b * fd))
            return np.polyfit(np.arange(len(ph[i])) / fd, ph[i], 1)[0] / 2 / np.pi

        if len(ph) > 0.7 * fd and tr["good"][k][:130].all():
            c.append(1200 * np.log2((f + slope(0.03, 0.09)) / (f + slope(0.3, 0.7))))
    p = 10 * np.log10(np.maximum(tr["p"][:, 8:18].mean(1), 1e-30))
    p = p - p.max()
    fk = tr["f"]
    lv = [np.median(p[(fk >= a) & (fk < b)]) if ((fk >= a) & (fk < b)).any() else np.nan
          for a, b in zip(EDGE, EDGE[1:], strict=False)]  # fmt: skip
    click = np.array(click) - click[0]
    return out, float(np.median(c)) if len(c) > 2 else np.nan, lv, click


def real(job):
    e, f0, _ = job
    x, fs = R.mono(R.ROOT / e["path"])
    return e["layer"], *feats(x, fs, f0, room_noise(e))


def synth(job):
    lab, v, i = job
    p = OUT / f"{lab}-notes{v}.wav"
    fs = sf.info(p).samplerate
    x, _ = sf.read(p, start=int((0.24 + 2.0 * i) * fs), frames=int(1.7 * fs))
    f0 = [41.203, 55.0, 73.416, 97.999][i // 13] * 2 ** (i % 13 / 12)
    return {45: "pp", 80: "mf", 115: "ff"}[v], *feats(x, fs, f0, None)


def show(name, r):
    for la in ("pp", "mf", "ff"):
        q = [a for a in r if a[0] == la]
        if q:
            b, c, lv, cl = (np.array([a[i] for a in q], float) for i in (1, 2, 3, 4))
            print(
                f"{name:8s}{la}  attack {np.nanmedian(b, 0).round(1)}",
                f" early pitch {np.nanpercentile(c, (25, 50, 75)).round(1)}",
                f" click {np.nanmedian(cl, 0).round(0)[1:]}",
                f" start {np.nanmedian(lv, 0).round(0)}",
            )


def main():
    js = [j for j in R.entries() if j[0]["source"] == "iowa" and j[0].get("string") in R.OPEN]
    js = [j for j in js if 0 <= int(j[2]) - R.OPEN[j[0]["string"]] <= 12]
    js.sort(key=lambda t: t[0]["parent"])
    print("attack: dB, 0-30 ms over 60-120 ms in", BANDS, "\nstart: dB by band edge", EDGE)
    with ProcessPoolExecutor(2) as ex:
        show("real", list(ex.map(real, js, chunksize=8)))
        for lab in sys.argv[1:]:
            vs = [v for v in (45, 80, 115) if (OUT / f"{lab}-notes{v}.wav").exists()]
            show(
                lab, list(ex.map(synth, [(lab, v, i) for v in vs for i in range(52)], chunksize=8))
            )


if __name__ == "__main__":
    main()
