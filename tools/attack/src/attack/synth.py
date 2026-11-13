"""Render one note from the FD string (`fdx`) through the fitted body bank, for a mechanism config.

Config keys (defaults = the Rust FD core today, one polarisation, rigid bridge):
    kind     "pulse" (force ramp up `load`, down `rel`) or "release" (pre-loaded, let go over `rel`)
    load     s;  rel  s;  pos  fraction of the sounding length from the bridge;  plW  m
    theta    pluck direction, rad (0 = polarisation 0, the one the body bank listens to)
    slip     friction-noise force during the release, re the pluck force (white, per sample)
    bridge   None, or dict(f, q, m, phi) body modes at the bridge (see fdx)
    EA       N, tension modulation (0 = off)
    rad      "force" (bank on F_0), "vel" (bank on bridge velocity, mode 0), or a weight w for
             F_0 + w F_1
    burst    level of the bodyfit direct noise burst (0 = off; 1 = tools/bodyfit/out/attack.json)
    fade     string fade-in time, s (bodyfit stopgap), 0 = off
    bodyQ    multiplier on every body-bank mode Q (1 = the fit)
    bodyQmin floor on every body-bank mode Q after the multiplier (0 = none)
    bodyQsplit  None, or [f, m]: modes at or above f Hz get Q x m, those below get Q x bodyQ
    load_v, rel_v   [at velocity 0, at 127]: override load / rel, linear in velocity
    dT       weight of the tension change in the body drive (break-angle term), 0 = off;
             needs EA > 0
    T60hf    string T60 at 2 kHz, s (overrides the per-string value)
    shelf    dB, first-order high shelf (corner 400 Hz) on the body drive: stands in for a body
             bank refit with more gain above the low modes
    pos_m    pluck distance from the bridge in metres (overrides pos; capped at 0.4 of the length)
    kind "stick": the finger pulls the string over `load` (raised cosine, the sticking phase; the
             string moves with it, so the body sees the slow rise) and lets go over `rel`
             (raised cosine, the slip); the release starts at the note time
    pol2     None, or dict(w, T60=(t_f0, t_2k), cents, pos_m): a second, independent
             polarisation rendered with its own loss and tuning (a different bridge admittance
             in the other direction: Weinreich's double decay); body drive F_0 + w F_1
    gmax     soft limit on the relative tension rise (None = 0.9 of the grid margin)
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
from scipy.signal import butter, lfilter, sosfilt

from attack import fdx

FS = 48000
PRE = 0.03
BODY = Path("tools/bodyfit/out/body_modes.json")
OPEN_T60 = {"E": (5.3, 1.0), "A": (4.0, 1.0), "D": (4.55, 1.0), "G": (3.9, 1.0)}
PLUCK_MAX_N = 8.0
OUT_GAIN = 0.0102

DEFAULT = dict(
    kind="pulse",
    load=0.003,
    rel=0.001,
    pos=0.22,
    plW=0.02,
    theta=0.0,
    slip=0.0,
    bridge=None,
    EA=0.0,
    rad="force",
    burst=0.0,
    fade=0.0,
    seed=0,
    vel_curve=1.7,
    bodyQ=1.0,
    load_v=None,
    rel_v=None,
    pos_m=None,
    dT=0.0,
    T60hf=None,
    shelf=0.0,
    pol2=None,
    gmax=None,
    bodyQmin=0.0,
    bodyQsplit=None,
)


def string_for(key: int) -> str:
    return "E" if key < 45 else "A" if key < 50 else "D" if key < 55 else "G"


def _bp(fs, f, q):
    g = math.tan(math.pi * min(f, 0.45 * fs) / fs)
    k = 1.0 / q
    a0 = 1 + k * g + g * g
    return np.array([k * g, 0, -k * g]) / a0, np.array(
        [1, 2 * (g * g - 1) / a0, (1 - k * g + g * g) / a0]
    )


def body_modes(path: Path = BODY):
    d = json.loads(Path(path).read_text())
    return [(m["freq_hz"], m["q"], m["gain"]) for m in d["modes"]], d.get("direct_gain", 0.0)


def body_filter(
    x: np.ndarray,
    fs: int = FS,
    path: Path = BODY,
    qmul: float = 1.0,
    qmin: float = 0.0,
    qsplit: tuple[float, float] | None = None,
) -> np.ndarray:
    """The fitted bank, normalised to unit rms gain over 40 Hz-2 kHz. With qmul != 1 the gains
    each mode's peak gain stays as fitted (the bandpasses have unit gain at f) and only the
    bandwidth narrows."""
    modes, direct = body_modes(path)
    if qsplit is not None:  # (f_split, multiplier at and above it); qmul applies below
        modes = [(f, q * (qsplit[1] if f >= qsplit[0] else qmul), g) for f, q, g in modes]
    else:
        modes = [(f, q * qmul, g) for f, q, g in modes]
    modes = [(f, max(q, qmin), g) for f, q, g in modes]
    grid = np.exp(np.linspace(np.log(40), np.log(2000), 256))
    z = np.exp(-2j * np.pi * grid / fs)
    h = np.zeros(len(grid), complex)
    y = np.zeros(len(x))
    for f, q, g in modes:
        b, a = _bp(fs, f, q)
        h += g * (b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z)
        y += g * lfilter(b, a, x)
    h += direct
    y += direct * x
    return y / math.sqrt(np.mean(np.abs(h) ** 2))


def high_shelf(x: np.ndarray, db: float, fc: float = 400.0) -> np.ndarray:
    """First-order high shelf: unity at DC, 10^(db/20) well above fc (bilinear)."""
    g = 10 ** (db / 20)
    w = math.tan(math.pi * fc / FS)
    # H(s) = (g s + w) / (s + w) with s prewarped
    b = np.array([g + w, w - g]) / (1 + w)
    a = np.array([1.0, (w - 1) / (1 + w)])
    return lfilter(b, a, x)


def burst(n: int, start: int, amp: float, rng) -> np.ndarray:
    """bodyfit attack.json burst: white noise HP 4 kHz / LP 16 kHz one-poles, 0.5 ms linear
    attack, 4 ms exponential decay, cut at 24.5 ms."""
    w = rng.standard_normal(n)
    a = math.exp(-2 * math.pi * 4000 / FS)
    w = lfilter([(1 + a) / 2, -(1 + a) / 2], [1, -a], w)
    b = math.exp(-2 * math.pi * 16000 / FS)
    w = lfilter([1 - b], [1, -b], w)
    t = (np.arange(n) - start) / FS
    e = np.where(t < 0, 0, np.where(t < 5e-4, t / 5e-4, np.exp(-(t - 5e-4) / 0.004)))
    e[t > 0.0245] = 0
    return amp * w * e


def _string_drive(key: int, vel: int, c: dict, n: int, pre: float, t60, cents: float = 0.0):
    """Bridge force (N) of one string render, and the sample where the release starts."""
    s = string_for(key)
    f0 = 440.0 * 2 ** ((key - 12 - 69) / 12) * 2 ** (cents / 1200)
    p = fdx.make(f0, fdx.OPEN[s], FS, T60=t60, margin=1.1 if c["EA"] else 1.002)
    pos = c["pos"] if c["pos_m"] is None else min(c["pos_m"] / p["L"], 0.4)
    force = PLUCK_MAX_N * (vel / 127) ** c["vel_curve"]
    pre_f = 0.0
    if c["kind"] == "release":
        prof, i_rel = fdx.profile(n, FS, force, "release", pre, c["rel"], t0=0.0)
        pre_f = force
    elif c["kind"] == "stick":
        t = np.arange(n) / FS - pre
        e = np.zeros(n)
        m1 = (t >= -c["load"]) & (t < 0)
        e[m1] = 0.5 * (1 - np.cos(np.pi * (t[m1] + c["load"]) / c["load"]))
        m2 = (t >= 0) & (t < c["rel"])
        e[m2] = 0.5 * (1 + np.cos(np.pi * t[m2] / c["rel"]))
        prof, i_rel = force * e, int(round(pre * FS))
    else:
        prof, i_rel = fdx.profile(n, FS, force, "pulse", c["load"], c["rel"], t0=pre)
    rng = np.random.default_rng(c["seed"] + 1000 * key + vel)
    noise = None
    if c["slip"] > 0:
        nr = max(1, int(c["rel"] * FS))
        nz = np.zeros(n)
        nz[i_rel : i_rel + nr] = rng.standard_normal(nr) * c["slip"] * force
        noise = nz
    r = fdx.run(
        p, n, prof, pos, c["plW"], c["theta"], noise, c["bridge"], c["EA"], pre_f, c["gmax"]
    )
    return r, i_rel


def render(key: int, vel: int, cfg: dict | None = None, dur: float = 1.5) -> np.ndarray:
    c = dict(DEFAULT)
    c.update(cfg or {})
    s = string_for(key)
    t60 = OPEN_T60[s] if c["T60hf"] is None else (OPEN_T60[s][0], c["T60hf"])
    u = vel / 127
    for name in ("load", "rel"):
        if c[name + "_v"] is not None:
            lo, hi = c[name + "_v"]
            c[name] = lo + (hi - lo) * u
    extra = c["load"] if c["kind"] == "stick" else 0.0
    pre = PRE + extra
    n = int((dur + pre) * FS)
    r, i_rel = _string_drive(key, vel, c, n, pre, t60)
    if c["rad"] == "force":
        drive = r["F"][:, 0]
    elif c["rad"] == "vel":
        drive = r["V"][:, 0] * 50.0  # 50 kg/s: scale only (loudness is matched later)
    else:
        drive = r["F"][:, 0] + float(c["rad"]) * r["F"][:, 1]
    if c["dT"]:
        drive = drive + c["dT"] * r["dT"]
    if c["pol2"]:
        q = dict(c["pol2"])
        c2 = dict(c)
        if "pos_m" in q:
            c2["pos_m"] = q["pos_m"]
        r2, _ = _string_drive(key, vel, c2, n, pre, tuple(q["T60"]), q.get("cents", 0.0))
        drive = drive + q["w"] * r2["F"][:, 0]
    drive = drive * OUT_GAIN
    if c["shelf"]:
        drive = high_shelf(drive, c["shelf"])
    if c["fade"] > 0:
        i0 = int(pre * FS)
        nf = int(c["fade"] * FS)
        g = np.ones(n)
        g[:i0] = 0
        g[i0 : i0 + nf] = 0.5 * (1 - np.cos(np.pi * np.arange(nf) / nf))
        drive = drive * g
    y = body_filter(
        drive - drive[0], qmul=c["bodyQ"], qmin=c["bodyQmin"], qsplit=c["bodyQsplit"]
    )  # held static force: the body is at rest under it
    rng = np.random.default_rng(c["seed"] + 1000 * key + vel + 7)
    if c["burst"] > 0:
        y += burst(
            n,
            int(pre * FS) if c["kind"] != "release" else i_rel,
            0.008
            * c["burst"]
            * 0.45
            * (vel / 127) ** c["vel_curve"]
            * ((vel / 127) ** c["vel_curve"]) ** 0.7,
            rng,
        )
    # the engine's DC blocker (5 Hz one-pole high-pass)
    y = sosfilt(butter(1, 5, "hp", fs=FS, output="sos"), y)
    return y[int(extra * FS) :]
