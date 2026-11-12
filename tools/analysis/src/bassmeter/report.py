"""report.png: spectrogram, f0 track, partial decays, LTAS."""

from __future__ import annotations

from pathlib import Path

import matplotlib
import matplotlib.ticker

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from scipy.signal import stft  # noqa: E402

from .decay import partial_envelope  # noqa: E402
from .fileanalysis import ltas  # noqa: E402


def _spec(ax, x, sr, nfft, hop, fmin, fmax, title, onsets=None):
    nfft = min(nfft, 1 << int(np.log2(max(len(x), 64))))
    hop = min(hop, nfft // 2)
    f, t, Z = stft(x, sr, nperseg=nfft, noverlap=nfft - hop, boundary=None, padded=False)
    db = 20 * np.log10(np.abs(Z) + 1e-10)
    m = (f >= fmin) & (f <= fmax)
    top = db[m].max()
    ax.pcolormesh(
        t, f[m], np.clip(db[m], top - 90, top), shading="auto", cmap="magma", rasterized=True
    )
    ax.set_yscale("log")
    ax.set_ylim(fmin, fmax)
    ax.set_title(title, fontsize=9)
    ax.set_ylabel("Hz")
    if onsets is not None:
        for o in onsets:
            ax.axvline(o, color="w", lw=0.4, alpha=0.5)


def make_report(x: np.ndarray, sr: int, m: dict, ref: np.ndarray | None, path) -> None:
    x = np.nan_to_num(x)
    notes = m["notes"]
    onsets = [n["onset_s"] for n in notes]
    fig = plt.figure(figsize=(14, 15), constrained_layout=True)
    gs = fig.add_gridspec(4, 2)
    ax = fig.add_subplot(gs[0, :])
    _spec(
        ax,
        x,
        sr,
        8192,
        1024,
        25,
        min(8000, sr / 2),
        "spectrogram (8192-pt Hann, log frequency)",
        onsets,
    )
    ax.set_yticks([30, 50, 100, 200, 500, 1000, 2000, 4000, 8000])
    ax.set_yticklabels(["30", "50", "100", "200", "500", "1k", "2k", "4k", "8k"])
    ax.yaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
    ax2 = fig.add_subplot(gs[1, 0])
    nf = 16384
    _spec(ax2, x, sr, nf, 2048, 30, 400, "bass region (16384-pt, 340 ms window)", onsets)
    ax2.set_yticks([30, 41, 55, 82, 110, 165, 250, 400])
    ax2.set_yticklabels(["30", "41", "55", "82", "110", "165", "250", "400"])
    ax2.yaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
    ax3 = fig.add_subplot(gs[1, 1])
    tr = m.get("f0_track")
    if tr:
        t = np.array(tr["t"])
        c = np.array([np.nan if v is None else v for v in tr["cents"]])
        ax3.plot(t, c, lw=0.8, color="C0")
        for s in m.get("slides", []):
            ax3.axvspan(s["start_s"], s["end_s"], color="C1", alpha=0.25)
        for n in notes:
            if n.get("f0_cents_error") is not None:
                w = n["f0_window_s"]
                ax3.plot(w, [n["f0_cents_error"]] * 2, color="C3", lw=2)
        ax3.axhline(0, color="k", lw=0.5)
        lim = (
            max(60, min(300, np.nanpercentile(np.abs(c), 98) * 1.1)) if np.isfinite(c).any() else 60
        )
        ax3.set_ylim(-lim, lim)
        ax3.set_title(
            f"f0 track, cents vs {tr['reference']} (red = steady-state fit, orange = slides)",
            fontsize=9,
        )
    ax3.set_xlabel("s")
    ax3.set_ylabel("cents")
    # decay curves for two notes
    cand = [n for n in notes if n.get("partials")]
    pick = []
    if cand:
        pick = [cand[0]] if len(cand) == 1 else [cand[0], cand[len(cand) // 2]]
    for k in range(2):
        a = fig.add_subplot(gs[2, k])
        if k < len(pick):
            n = pick[k]
            t0, t1 = n["onset_s"], n["end_s"]
            ia, ib = int(max(0, t0 - 0.2) * sr), int(min(len(x), t1) * sr)
            for p in n["partials"]:
                if p["n"] in (1, 2, 3, 5, 8, 12, 16, 20):
                    tt, amp = partial_envelope(x[ia:ib], sr, p["freq_hz"], 5.0 / n["f0_hz"])
                    a.plot(
                        tt + ia / sr - t0,
                        20 * np.log10(amp + 1e-9),
                        lw=1,
                        label=f"n={p['n']}  T60 {p['t60_s']:.2f}s" if p["t60_s"] else f"n={p['n']}",
                    )
            a.set_ylim(-110, 0)
            a.legend(fontsize=6, ncol=2)
            a.set_title(f"partial envelopes, note at {t0:.2f} s ({n['f0_hz']:.1f} Hz)", fontsize=9)
        a.set_xlabel("s after onset")
        a.set_ylabel("dB")
        a.grid(alpha=0.3)
    ax4 = fig.add_subplot(gs[3, 0])
    ax4.semilogx(m["ltas"]["centers_hz"], m["ltas"]["level_db"], label="test")
    if ref is not None:
        c, lv = ltas(np.nan_to_num(ref), sr)
        ax4.semilogx(c, lv, label="ref", alpha=0.8)
    ax4.legend()
    ax4.set_title("LTAS, 1/6-octave band power", fontsize=9)
    ax4.set_xlabel("Hz")
    ax4.set_ylabel("dB re FS")
    ax4.grid(alpha=0.3, which="both")
    ax5 = fig.add_subplot(gs[3, 1])
    ax5.axis("off")
    lines = [
        f"{m['duration_s']:.2f} s   peak {m['level']['peak_dbfs']:.1f} dBFS   "
        f"rms {m['level']['rms_dbfs']:.1f} dBFS   DC {m['dc_offset']:.1e}   "
        f"clicks {m['clicks']['count']}   finite {m['finite']['all_finite']}",
        "",
    ]
    lines.append("  onset    f0 Hz   cents     B        attack  T60(1,2,5)")
    for n in notes[:24]:
        if n.get("f0_hz"):
            p = {q["n"]: q["t60_s"] for q in n["partials"]}
            t60 = ",".join("-" if not p.get(i) else f"{p[i]:.1f}" for i in (1, 2, 5))
            lines.append(
                f"{n['onset_s']:7.2f} {n['f0_hz']:8.2f} {n['f0_cents_error']:+6.1f} "
                f"{n['inharmonicity_B']:9.2e} {n['attack_10_90_ms']:6.1f}ms  {t60}"
            )
    if "ref_comparison" in m:
        r = m["ref_comparison"]
        lines += [
            "",
            f"ref: MR-STFT SC {r['mr_stft']['mean']['spectral_convergence']:.3f}, "
            f"logmag {r['mr_stft']['mean']['log_mag_l1_db']:.1f} dB, "
            f"log-mel {r['log_mel']['l1_db']:.1f} dB",
        ]
    ax5.text(0, 1, "\n".join(lines), family="monospace", fontsize=7, va="top")
    fig.savefig(Path(path), dpi=110)
    plt.close(fig)
