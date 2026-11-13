"""Plots for docs/swam-pizz-controls.md, written to cache/swamprobe/plots/.

uv run --project tools/refgap python -m refgap.plots
"""

from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from refgap import measure as M  # noqa: E402
from refgap.render import CACHE  # noqa: E402

PLOTS = CACHE / "plots"
COL = {"0": "#4c78a8", "default": "#e45756", "max": "#54a24b"}
LAB = {"0": "interference 0", "default": "default (0.8)", "max": "max (1.0)"}


def tables(name: str):
    return json.loads((CACHE / "tables" / f"{name}.json").read_text())


def note_seg(tag: str, key: int, vel: int):
    x, notes = M.load(tag)
    for k, v, s in M.slices(x, notes):
        if (k, v) == (key, vel):
            return s
    raise KeyError((tag, key, vel))


def fig_partials():
    fig, ax = plt.subplots(2, 3, figsize=(13, 6.2), sharey=True, sharex=True)
    for r, (key, vel) in enumerate([(52, 120), (46, 120)]):
        for c, (name, tag) in enumerate(
            [("0", "a_i000"), ("default", "a_default"), ("max", "a_i100")]
        ):
            seg = note_seg(tag, key, vel)
            tr = M.tracks(seg, key)
            for k in range(1, 9):
                ax[r, c].plot(tr["tg"], M.db(tr["P"][k - 1]), lw=1.1, label=f"{k}")
            ax[r, c].set_title(f"key {key} v{vel}, {LAB[name]}", fontsize=10)
            ax[r, c].set_ylim(-85, -5)
            ax[r, c].grid(alpha=0.25)
    ax[0, 0].legend(title="partial", ncol=4, fontsize=7, loc="lower left")
    for a in ax[1]:
        a.set_xlabel("time after onset (s)")
    for a in ax[:, 0]:
        a.set_ylabel("partial level (dB)")
    fig.suptitle("Fingerboard interference at 0, default, max: partial envelopes of the same note")
    fig.tight_layout()
    fig.savefig(PLOTS / "interference_partials.png", dpi=110)
    plt.close(fig)


def fig_control():
    sw = tables("interf")["sweep"]
    lv = sorted(sw, key=float)
    xs = [float(v) for v in lv]
    notes = ["40_90", "52_90", "49_120", "46_120"]
    fig, ax = plt.subplots(2, 3, figsize=(14, 7))
    for nk in notes:
        ax[0, 0].plot(xs, [sw[v][nk]["cents_20_100"] for v in lv], "o-", ms=3, label=nk)
        ax[0, 1].plot(xs, [sw[v][nk]["hi_early"] for v in lv], "o-", ms=3, label=nk)
        ax[0, 2].plot(xs, [sw[v][nk]["wobble_db"] for v in lv], "o-", ms=3, label=nk)
    ax[0, 0].set_ylabel("early pitch offset (cents)")
    ax[0, 1].set_ylabel("partials 5-12 slope, 60-250 ms (dB/s)")
    ax[0, 2].set_ylabel("partial ripple (dB rms)")
    for a in ax[0]:
        a.set_xlabel("normalised control value (default 0.8)")
        a.axvline(0.8, color="gray", ls=":", lw=1)
        a.grid(alpha=0.25)
    ax[0, 0].legend(title="key_vel", fontsize=8)
    v = tables("interf")["vel"]
    for key, col in ((40, "#4c78a8"), (52, "#e45756")):
        rows = v[f"{key}_default"]
        ax[1, 0].plot(
            [r["vel"] for r in rows],
            [r["diff"][2][4] for r in rows],
            "o-",
            color=col,
            label=f"key {key}",
        )
    ax[1, 0].set_xlabel("velocity")
    ax[1, 0].set_ylabel("difference re signal, 150-500 ms (dB)")
    ax[1, 0].set_title("default minus interference 0", fontsize=10)
    ax[1, 0].legend()
    ax[1, 0].grid(alpha=0.25)
    ex = tables("extra")
    t40 = ex["thr40"]
    ax[1, 1].plot([r[1] for r in t40], [r[3] for r in t40], "o-", color="#4c78a8")
    ax[1, 1].set_xlabel("velocity")
    ax[1, 1].set_ylabel("difference re signal, 150-500 ms (dB)")
    ax[1, 1].set_title("key 40 (open E), velocity step 1", fontsize=10)
    ax[1, 1].grid(alpha=0.25)
    mp = ex["map"]
    for key in sorted({r[0] for r in mp}):
        rr = [r for r in mp if r[0] == key]
        ax[1, 2].plot([r[1] for r in rr], [r[3] for r in rr], "o-", ms=3, label=str(key))
    ax[1, 2].set_xlabel("velocity")
    ax[1, 2].set_ylabel("difference re signal, 150-500 ms (dB)")
    ax[1, 2].set_title("other keys (40 open E, 45 open A)", fontsize=10)
    ax[1, 2].legend(title="key", fontsize=7, ncol=2)
    ax[1, 2].grid(alpha=0.25)
    fig.suptitle("What the interference control changes, against its value and velocity")
    fig.tight_layout()
    fig.savefig(PLOTS / "interference_control.png", dpi=110)
    plt.close(fig)


def total(pl):
    return 10 * np.log10(np.sum(10 ** (np.array(pl) / 10)))


def fig_velocity():
    sw = tables("sweep")
    ex = tables("extra")
    fig, ax = plt.subplots(2, 3, figsize=(14, 7))
    for key, col in ((40, "#4c78a8"), (52, "#e45756")):
        rows = sw[f"{key}_default"]
        vel = [r["vel"] for r in rows]
        ax[0, 0].plot(
            vel, [r["hf_0_5_re_steady"] for r in rows], "o-", color=col, label=f"key {key}"
        )
        ax[0, 1].plot(
            vel, [r["cents_20_100"] for r in rows], "o-", color=col, label=f"{key} default"
        )
        r0 = sw[f"{key}_i0"]
        ax[0, 1].plot(
            vel,
            [r["cents_20_100"] for r in r0],
            "s--",
            color=col,
            ms=4,
            label=f"{key} interference 0",
        )
        ax[0, 2].plot(vel, [r["hi_early"] for r in rows], "o-", color=col, label=f"{key} default")
        ax[0, 2].plot(
            vel, [r["hi_early"] for r in r0], "s--", color=col, ms=4, label=f"{key} interference 0"
        )
        br = [total(r["pl_early"][4:]) - total(r["pl_early"][:4]) for r in rows]
        ax[1, 0].plot(vel, br, "o-", color=col, label=f"key {key}")
    h = ex["hf52"]
    ax[0, 0].plot([r[0] for r in h], [r[4] for r in h], "^", color="k", ms=4, label="key 52 fine")
    ax[0, 0].set_ylabel("3-10 kHz, first 5 ms, re 100-200 ms level (dB)")
    ax[0, 1].set_ylabel("pitch, 20-100 ms vs 0.8-1.2 s (cents)")
    ax[0, 2].set_ylabel("partials 5-12 slope, 60-250 ms (dB/s)")
    ax[1, 0].set_ylabel("partials 5-12 over 1-4, at 20-40 ms (dB)")
    ax[0, 2].set_ylim(-95, 10)
    for a in (ax[0, 0], ax[0, 1], ax[0, 2], ax[1, 0]):
        a.set_xlabel("velocity")
        a.grid(alpha=0.25)
        a.legend(fontsize=7)
    for c, key in enumerate((40, 52)):
        rows = sw[f"{key}_default"]
        ref = rows[-1]["pl_early"]
        m = np.full((12, len(rows)), np.nan)
        for j, r in enumerate(rows):
            common = total(r["pl_early"]) - total(ref)
            for k in range(12):
                if r["pl_early"][k] > -75 and ref[k] > -75:
                    m[k, j] = r["pl_early"][k] - ref[k] - common
        im = ax[1, 1 + c].imshow(
            m,
            aspect="auto",
            origin="lower",
            cmap="RdBu_r",
            vmin=-15,
            vmax=15,
            extent=[0.5, len(rows) + 0.5, 0.5, 12.5],
        )
        ax[1, 1 + c].set_xticks(range(1, len(rows) + 1))
        ax[1, 1 + c].set_xticklabels([r["vel"] for r in rows], fontsize=7)
        ax[1, 1 + c].set_xlabel("velocity")
        ax[1, 1 + c].set_ylabel("partial")
        ax[1, 1 + c].set_title(
            f"key {key}: partial level at 20-40 ms,\nre velocity 127, minus the "
            "change of the total (0 = linear)",
            fontsize=8,
        )
        fig.colorbar(im, ax=ax[1, 1 + c], label="dB")
    fig.suptitle("Amplitude sweep at fixed pitch, default settings")
    fig.tight_layout()
    fig.savefig(PLOTS / "velocity_sweep.png", dpi=110)
    plt.close(fig)


def fig_controls():
    res = tables("ctrl")
    keys = ["49_120", "52_120", "40_90", "61_90", "55_60"]
    d = res["default"]
    metrics = [
        ("level 100-200 ms", lambda a, b: a["lvl_100_200"] - b["lvl_100_200"]),
        (
            "decay 0.1 to 0.6 s",
            lambda a, b: (
                (a["lvl_100_200"] - a["lvl_500_700"]) - (b["lvl_100_200"] - b["lvl_500_700"])
            ),
        ),
        ("partials 5-12 vs 1-4 (20-40 ms)", lambda a, b: a["early_hi_lo_db"] - b["early_hi_lo_db"]),
        ("3-10 kHz first 5 ms", lambda a, b: a["hf_0_5"] - b["hf_0_5"]),
        ("early pitch (cents)", lambda a, b: a["cents_20_100"] - b["cents_20_100"]),
        ("bloom (dB)", lambda a, b: a["bloom_db"] - b["bloom_db"]),
        ("lines off the note's harmonics", lambda a, b: a["sympathetic_db"] - b["sympathetic_db"]),
    ]
    rows, labs = [], []
    for name, r in res.items():
        if name == "default":
            continue
        vals = [np.median([abs(f(r[k], d[k])) for k in keys]) for _, f in metrics]
        if max(vals) < 0.3:
            continue
        rows.append(vals)
        labs.append(name)
    m = np.array(rows)
    fig, ax = plt.subplots(figsize=(10, 0.38 * len(labs) + 2.2))
    im = ax.imshow(m, aspect="auto", cmap="viridis", vmin=0, vmax=10)
    ax.set_xticks(range(len(metrics)))
    ax.set_xticklabels([n for n, _ in metrics], rotation=30, ha="right", fontsize=8)
    ax.set_yticks(range(len(labs)))
    ax.set_yticklabels(labs, fontsize=8)
    for i in range(m.shape[0]):
        for j in range(m.shape[1]):
            ax.text(
                j,
                i,
                f"{m[i, j]:.1f}",
                ha="center",
                va="center",
                fontsize=7,
                color="w" if m[i, j] < 6 else "k",
            )
    fig.colorbar(im, label="median |change| over 5 notes")
    ax.set_title(
        "Controls that changed pizzicato output (value 0 or 1 against default)", fontsize=10
    )
    fig.tight_layout()
    fig.savefig(PLOTS / "controls_summary.png", dpi=110)
    plt.close(fig)


def fig_key49():
    fig, ax = plt.subplots(2, 3, figsize=(14, 6.5))
    for c, (tag, lab) in enumerate(
        [
            ("c_default", "default"),
            ("c_res_both0", "string res 0, open 0"),
            ("e_i000", "interference 0"),
        ]
    ):
        seg = note_seg(tag, 49, 120)
        on = M.O.onset(seg, M.FS)
        f0 = M.O.f0_of(49)
        fr = M.O.partial_freqs(seg, M.FS, on, f0)
        tg = np.arange(0, 1.95, 0.005)
        for k in range(1, 9):
            e = M.O.partial_env(seg, M.FS, on, fr[k - 1], f0, tg, nper=4.0)
            ax[0, c].plot(tg, M.db(e), lw=1, label=str(k))
        ax[0, c].set_ylim(-100, -10)
        ax[0, c].set_title(f"key 49 v120, {lab}", fontsize=10)
        ax[0, c].set_xlabel("time after onset (s)")
        ax[0, c].grid(alpha=0.25)
        s = seg[on + int(0.3 * M.FS) : on + int(1.9 * M.FS)]
        nfft = 1 << 19
        sp = np.abs(np.fft.rfft(s * np.hanning(len(s)), nfft))
        fq = np.fft.rfftfreq(nfft, 1 / M.FS)
        m = (fq > 405) & (fq < 428)
        ax[1, c].plot(fq[m], M.db(sp[m] / len(s)), color="k")
        ax[1, c].set_xlabel("frequency (Hz), partial 6 and the line 6 Hz above it")
        ax[1, c].grid(alpha=0.25)
    ax[0, 0].set_ylabel("partial level (dB)")
    ax[1, 0].set_ylabel("spectrum, 0.3-1.9 s (dB)")
    ax[0, 0].legend(title="partial", ncol=4, fontsize=7, loc="lower left")
    fig.suptitle("Key 49 (69 Hz): partials 6-8 beat with a close second line in every setting")
    fig.tight_layout()
    fig.savefig(PLOTS / "key49_beating.png", dpi=110)
    plt.close(fig)


if __name__ == "__main__":
    PLOTS.mkdir(parents=True, exist_ok=True)
    for f in (fig_partials, fig_control, fig_velocity, fig_controls, fig_key49):
        f()
        print("done", f.__name__)
