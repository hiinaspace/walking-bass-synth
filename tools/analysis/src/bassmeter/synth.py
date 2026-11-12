"""Ground-truth signal synthesis for the self-test and for demos."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .audio_io import midi_to_hz

SR = 48000
E1 = 41.2034446141


def partial_freqs(f0: float, B: float, n: np.ndarray) -> np.ndarray:
    return n * f0 * np.sqrt(1.0 + B * n**2)


@dataclass
class ToneSpec:
    f0: float
    B: float
    t60: np.ndarray  # per-partial T60 (seconds), index 0 = partial 1
    amps: np.ndarray
    # optional two-stage partials: {n: (a2_rel, t60_late)}; early T60 comes from `t60`
    two_stage: dict[int, tuple[float, float]] = field(default_factory=dict)


def default_spec(f0: float, B: float, t60_1: float, n_partials: int = 30, seed: int = 0):
    n = np.arange(1, n_partials + 1)
    t60 = t60_1 / (1.0 + 0.12 * (n - 1))
    amps = n**-0.7
    return ToneSpec(f0, B, t60, amps)


def tone(
    spec: ToneSpec, dur: float, sr: int = SR, t0: float = 0.1, seed: int = 0, attack: float = 0.001
) -> np.ndarray:
    """Inharmonic decaying tone starting at t0 (seconds), partials below 0.45 sr."""
    rng = np.random.default_rng(seed)
    t = (np.arange(int(dur * sr))) * (1.0 / sr)
    x = np.zeros_like(t)
    tt = t - t0
    on = tt >= 0
    env_att = np.clip(tt / attack, 0, 1) if attack > 0 else on.astype(float)
    n = np.arange(1, len(spec.t60) + 1)
    freqs = partial_freqs(spec.f0, spec.B, n)
    for i, f in enumerate(freqs):
        if f > 0.45 * sr:
            break
        a1 = 6.907755 / spec.t60[i]
        env = np.exp(-a1 * np.where(on, tt, 0.0))
        if (i + 1) in spec.two_stage:
            a2rel, t60l = spec.two_stage[i + 1]
            env = env + a2rel * np.exp(-6.907755 / t60l * np.where(on, tt, 0.0))
        ph = rng.uniform(0, 2 * np.pi)
        x += spec.amps[i] * env * np.cos(2 * np.pi * f * t + ph)
    return x * env_att * on


def add_noise(x: np.ndarray, level_db: float = -60.0, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    rms = np.sqrt(np.mean(x**2))
    return x + rng.standard_normal(len(x)) * rms * 10 ** (level_db / 20)


def glide_tone(
    f_traj: np.ndarray,
    sr: int = SR,
    n_partials: int = 8,
    t60: float = 4.0,
    seed: int = 0,
    t60_spread: float = 0.0,
    B: float = 0.0,
    amp_exp: float = 1.0,
) -> np.ndarray:
    """Tone following a given per-sample f0 trajectory (Hz).

    Partial n sits at n*sqrt(1+B n^2) times the instantaneous f0, has amplitude n^-amp_exp and
    T60 = t60 / (1 + t60_spread (n-1)). With t60_spread > 0 the spectral shape changes over
    time (upper partials die first), as on a plucked string; 0 keeps one shared envelope."""
    rng = np.random.default_rng(seed)
    phi = (2 * np.pi * np.cumsum(f_traj)) * (1.0 / sr)
    t = (np.arange(len(f_traj))) * (1.0 / sr)
    x = np.zeros(len(f_traj))
    for n in range(1, n_partials + 1):
        t60n = t60 / (1.0 + t60_spread * (n - 1))
        x += (
            n**-amp_exp
            * np.exp(-6.907755 / t60n * t)
            * np.cos(n * np.sqrt(1.0 + B * n * n) * phi + rng.uniform(0, 2 * np.pi))
        )
    return x * np.clip(t / 0.005, 0, 1)


def cosine_slide_cents(t: np.ndarray, t_start: float, dur: float, c0: float, c1: float):
    u = np.clip((t - t_start) / dur, 0, 1)
    return c0 + (c1 - c0) * 0.5 * (1 - np.cos(np.pi * u))


def pluck_sequence(notes, dur: float, sr: int = SR, seed: int = 0, noise_db: float = -70.0):
    """notes: list of (pitch, t_on, t_off, vel 0..1, attack_s). Monophonic additive pluck.

    Returns (signal, truth list of dicts). Damping after note-off: 30 ms exponential."""
    rng = np.random.default_rng(seed)
    out = np.zeros(int(dur * sr))
    for k, (pitch, t_on, t_off, vel, att) in enumerate(notes):
        f0 = midi_to_hz(pitch)
        spec = default_spec(f0, 1.5e-4, 2.5 * (41.2 / f0) ** 0.3)
        nxt = notes[k + 1][1] if k + 1 < len(notes) else dur
        t_end = min(dur, max(t_off + 0.4, nxt + 0.2))
        seg = tone(spec, t_end, sr, t0=t_on, seed=seed + k, attack=att)
        tt = (np.arange(len(seg))) * (1.0 / sr)
        damp = np.where(tt > t_off, np.exp(-(tt - t_off) / 0.03), 1.0)
        # a following note chokes this one
        choke = np.where(tt > nxt, np.exp(-(tt - nxt) / 0.01), 1.0)
        seg = seg * damp * choke * vel * 0.3
        out[: len(seg)] += seg
    out += rng.standard_normal(len(out)) * 10 ** (noise_db / 20)
    return out
