"""Proposed attack model, as the synth would run it: a shaped noise burst at each pluck, added
after the body (`post_body`, a finger-noise path that bypasses the body's HF roll-off) or before
it, and optionally a raised-cosine fade-in of the string over `rise_ms` after the pluck.

Per pluck: white noise (seeded) -> one-pole high-pass at `hp_hz` -> one-pole low-pass at
`lp_hz`, times an envelope that rises linearly over `attack_ms` and then decays exponentially
with time constant `decay_ms` (cut at 6 time constants). Its envelope peak is `level` times the
pluck pulse's amplitude (in the waveguide: `PLUCK_AMP * force`), so it scales with velocity
exactly as the pluck does, times force^`force_exp` (force = (velocity / 127)^1.7, the synth's
default curve) and (f0 / 110 Hz)^`pitch_exp`. The burst starts `lead_ms` before the pluck pulse:
the finger touches and scrapes the string before it lets go.

Offline the pluck amplitude is read from the bare render: the waveguide's output contains the
displacement pulse itself, so the bare signal's peak in the first 3 ms after a pluck is that
amplitude.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from scipy.signal import lfilter


@dataclass
class AttackSpec:
    level: float = 0.0
    attack_ms: float = 0.5
    decay_ms: float = 3.0
    hp_hz: float = 500.0
    lp_hz: float = 6000.0
    pitch_exp: float = 0.0
    force_exp: float = 0.0
    lead_ms: float = 0.0
    post_body: bool = True
    rise_ms: float = 0.0
    seed: int = 7

    @staticmethod
    def load(path: Path | str) -> AttackSpec:
        d = json.loads(Path(path).read_text())
        return AttackSpec(**{k: v for k, v in d.items() if k in AttackSpec.__annotations__})

    def save(self, path: Path | str) -> None:
        Path(path).write_text(json.dumps(asdict(self), indent=1) + "\n")


def _shape(spec: AttackSpec, sr: int, rng: np.random.Generator) -> np.ndarray:
    n = int((spec.attack_ms + 6 * spec.decay_ms) * 1e-3 * sr) + 1
    t = np.arange(n) / sr * 1000
    env = np.where(
        t < spec.attack_ms,
        t / max(spec.attack_ms, 1e-6),
        np.exp(-(t - spec.attack_ms) / spec.decay_ms),
    )
    w = rng.standard_normal(n)
    a = np.exp(-2 * np.pi * spec.hp_hz / sr)
    w = lfilter([(1 + a) / 2, -(1 + a) / 2], [1, -a], w)  # one-pole high-pass
    b = np.exp(-2 * np.pi * spec.lp_hz / sr)
    w = lfilter([1 - b], [1, -b], w)
    w /= np.sqrt(np.mean(w**2)) + 1e-30
    return env * w


def burst(spec: AttackSpec, sr: int, n: int, plucks, bare: np.ndarray) -> np.ndarray:
    """plucks: (time s, velocity, written key) per pluck; bare: the bare string signal."""
    out = np.zeros(n)
    if spec.level <= 0:
        return out
    rng = np.random.default_rng(spec.seed)
    for t, vel, key in plucks:
        s = int(t * sr)
        if s >= n:
            continue
        amp = np.max(np.abs(bare[s : s + int(0.003 * sr)])) if s < len(bare) else 0.0
        f0 = 440 * 2 ** ((key - 12 - 69) / 12)
        force = (vel / 127) ** 1.7
        b = (
            _shape(spec, sr, rng)
            * spec.level
            * amp
            * (f0 / 110) ** spec.pitch_exp
            * force**spec.force_exp
        )
        s = max(0, s - int(spec.lead_ms * 1e-3 * sr))
        e = min(n, s + len(b))
        out[s:e] += b[: e - s]
    return out


def rise_gain(spec: AttackSpec, sr: int, n: int, plucks) -> np.ndarray:
    """Gain for the string signal: a raised-cosine fade-in of rise_ms at each pluck."""
    g = np.ones(n)
    if spec.rise_ms <= 0:
        return g
    m = int(spec.rise_ms * 1e-3 * sr)
    k = int(0.001 * sr)  # ramp down over 1 ms before the pluck, as the waveguide's catch does
    ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(m) / m)
    down = 0.5 + 0.5 * np.cos(np.pi * np.arange(1, k + 1) / k)
    for t, _vel, _key in plucks:
        s = int(t * sr)
        e = min(n, s + m)
        if s < n:
            g[s:e] = np.minimum(g[s:e], ramp[: e - s])
            a = max(0, s - k)
            g[a:s] = np.minimum(g[a:s], down[k - (s - a) :])
    return g


def apply(
    spec: AttackSpec | None, body, sr: int, bare: np.ndarray, notes, refine: bool = True
) -> np.ndarray:
    """Bare string -> (rise) -> body -> (+ burst): the offline twin of the proposed synth path.

    notes: (approximate pluck time s, velocity, key); each time is refined to the pulse onset in
    the bare signal (first sample above 5 % of the local peak, within 30 ms)."""
    from . import bodyrs, harm

    if spec is None:
        return bodyrs.filter(body, sr, bare) if body is not None else bare
    plucks = []
    for t, vel, key in notes:
        tb = harm.find_onset(bare, sr, max(t - 0.005, 0.0), window=0.03) if refine else t
        plucks.append((tb, vel, key))
    x = bare * rise_gain(spec, sr, len(bare), plucks)
    nb = burst(spec, sr, len(bare), plucks, bare)
    if not spec.post_body:
        x = x + nb
    if body is not None:
        x = bodyrs.filter(body, sr, x)
    if spec.post_body:
        x = x + nb
    return x
