"""Load partial tables written by bodyfit.extract."""

from __future__ import annotations

from pathlib import Path

import numpy as np


def table(path: Path | str) -> dict[str, np.ndarray]:
    d = np.load(path)
    return {k: d["rows"][:, i] for i, k in enumerate(d["cols"])}


def level_at(t: dict[str, np.ndarray], t_ref: float) -> np.ndarray:
    """Level of each partial at t_ref after onset from its fitted decay line (fit made at 0.1 s)."""
    dec = np.where(np.isfinite(t["decay"]), t["decay"], 0.0)
    return t["level"] + dec * (t_ref - 0.1)


def weights(t: dict[str, np.ndarray], L: np.ndarray, span_db: float = 50.0) -> np.ndarray:
    """1 for usable partials within span_db of their note's loudest partial, else 0."""
    w = np.zeros(len(L))
    for k in np.unique(t["note"]):
        m = t["note"] == k
        top = np.nanmax(L[m])
        w[m] = ((L[m] > top - span_db) & (t["ok"][m] > 0) & (L[m] > t["floor"][m] + 15)).astype(
            float
        )
    w[~np.isfinite(L)] = 0
    return w


def pair(s: dict[str, np.ndarray], y: dict[str, np.ndarray]):
    """Match partials (note, n) between two tables; returns index arrays into each."""
    ks = {(int(a), int(b)): i for i, (a, b) in enumerate(zip(s["note"], s["n"], strict=True))}
    iy, is_ = [], []
    for j, (a, b) in enumerate(zip(y["note"], y["n"], strict=True)):
        i = ks.get((int(a), int(b)))
        if i is not None:
            is_.append(i)
            iy.append(j)
    return np.array(is_), np.array(iy)
