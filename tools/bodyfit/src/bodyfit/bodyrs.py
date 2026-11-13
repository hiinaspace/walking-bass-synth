"""Python twin of crates/dsp/src/body.rs: parallel TPT state-variable bandpass modes with signed
gains, a one-pole low-passed direct path, optional one-pole output low-passes, normalised to unit
mean power gain over 40 Hz - 2 kHz on a log grid.

A TPT SVF bandpass with unity peak, k = 1/Q, g = tan(pi f / fs), is exactly the bilinear
transform (prewarped at f) of k s / (s^2 + k s + 1); `filter` runs that biquad in float64 with
lfilter, so it matches body.rs to rounding.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.signal import lfilter


@dataclass
class BodySpec:
    modes: list[tuple[float, float, float]]  # (f Hz, Q, gain)
    direct: float = 0.0
    direct_lp_hz: float | None = None
    out_lp_hz: list[float] = field(default_factory=list)
    hp_hz: float | None = None  # optional 2nd-order Butterworth-like highpass (TPT SVF, Q 0.707)
    hp_q: float = 0.7071

    @staticmethod
    def load(path: Path | str) -> BodySpec:
        d = json.loads(Path(path).read_text())
        return BodySpec(
            modes=[(m["freq_hz"], m["q"], m["gain"]) for m in d["modes"]],
            direct=d.get("direct_gain", 0.0),
            direct_lp_hz=d.get("direct_lp_hz"),
            out_lp_hz=d.get("output_lp_hz", []),
            hp_hz=d.get("highpass_hz"),
            hp_q=d.get("highpass_q", 0.7071),
        )


def _bp_ba(fs: float, f: float, q: float):
    g = np.tan(np.pi * min(f, 0.45 * fs) / fs)
    k = 1.0 / q
    # H(z) = k g (1 - z^-2) / ((1 + k g + g^2) + 2 (g^2 - 1) z^-1 + (1 - k g + g^2) z^-2)
    a0 = 1 + k * g + g * g
    b = np.array([k * g, 0.0, -k * g]) / a0
    a = np.array([1.0, 2 * (g * g - 1) / a0, (1 - k * g + g * g) / a0])
    return b, a


def _hp_ba(fs: float, f: float, q: float):
    g = np.tan(np.pi * min(f, 0.45 * fs) / fs)
    k = 1.0 / q
    a0 = 1 + k * g + g * g
    b = np.array([1.0, -2.0, 1.0]) / a0
    a = np.array([1.0, 2 * (g * g - 1) / a0, (1 - k * g + g * g) / a0])
    return b, a


def _op_ba(fs: float, f: float):
    p = np.exp(-2 * np.pi * f / fs)
    return np.array([1 - p]), np.array([1.0, -p])


def _freqz(b, a, w):
    z = np.exp(-1j * w)
    num = sum(bi * z**i for i, bi in enumerate(b))
    den = sum(ai * z**i for i, ai in enumerate(a))
    return num / den


def response(spec: BodySpec, fs: float, f: np.ndarray, normalised: bool = True) -> np.ndarray:
    w = 2 * np.pi * np.asarray(f, float) / fs
    h = np.zeros(len(w), complex)
    for fm, q, g in spec.modes:
        h += g * _freqz(*_bp_ba(fs, fm, q), w)
    if spec.direct:
        d = np.ones(len(w), complex) * spec.direct
        if spec.direct_lp_hz:
            d *= _freqz(*_op_ba(fs, spec.direct_lp_hz), w)
        h += d
    for fl in spec.out_lp_hz:
        h *= _freqz(*_op_ba(fs, fl), w)
    if spec.hp_hz:
        h *= _freqz(*_hp_ba(fs, spec.hp_hz, spec.hp_q), w)
    if normalised:
        h *= norm(spec, fs)
    return h


def norm(spec: BodySpec, fs: float) -> float:
    grid = np.exp(np.linspace(np.log(40), np.log(2000), 256))
    p = np.mean(np.abs(response(spec, fs, grid, normalised=False)) ** 2)
    return 1 / np.sqrt(max(p, 1e-6))


def filter(spec: BodySpec, fs: float, x: np.ndarray) -> np.ndarray:  # noqa: A001
    y = np.zeros(len(x))
    for fm, q, g in spec.modes:
        y += g * lfilter(*_bp_ba(fs, fm, q), x)
    if spec.direct:
        d = lfilter(*_op_ba(fs, spec.direct_lp_hz), x) if spec.direct_lp_hz else x
        y += spec.direct * d
    for fl in spec.out_lp_hz:
        y = lfilter(*_op_ba(fs, fl), y)
    if spec.hp_hz:
        y = lfilter(*_hp_ba(fs, spec.hp_hz, spec.hp_q), y)
    return y * norm(spec, fs)


# The round-1 table in body.rs, for validating the analysis against a known body.
ROUND1 = BodySpec(
    modes=[
        (64.0, 4.0, 0.9),
        (114.0, 6.0, 0.8),
        (178.0, 6.0, 0.45),
        (265.0, 5.0, 0.4),
        (390.0, 5.0, 0.3),
        (560.0, 6.0, 0.25),
        (820.0, 5.0, 0.18),
        (1300.0, 4.0, 0.12),
        (2400.0, 3.0, 0.08),
    ],
    direct=0.5,
    direct_lp_hz=2500.0,
    out_lp_hz=[150.0, 300.0],
)
