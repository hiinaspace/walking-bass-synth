"""Source/filter separation of partial levels.

Model, in dB, for partial n of note k at frequency f:

    L(k, n) = a(k) + b(n) + B(f) + e

a: one level per note; b: a string/excitation term that follows harmonic number; B: a body term
at fixed frequency. B and b are piecewise linear on log axes with second-difference smoothing.
Robust (Huber, iteratively reweighted) so pluck-comb notches do not pull the fit.

Identifiability: any affine function of log f, c0 + c1 log f, can move between B and a + b
(log f = log n + log f0). The fit fixes B's gauge to zero mean and zero log-slope over its
nodes; the slope is set later by an explicit convention.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def hat_basis(u: np.ndarray, nodes: np.ndarray) -> np.ndarray:
    """Piecewise-linear interpolation matrix (len(u), len(nodes)); clamps outside."""
    u = np.clip(u, nodes[0], nodes[-1])
    j = np.clip(np.searchsorted(nodes, u) - 1, 0, len(nodes) - 2)
    w = (u - nodes[j]) / (nodes[j + 1] - nodes[j])
    M = np.zeros((len(u), len(nodes)))
    M[np.arange(len(u)), j] = 1 - w
    M[np.arange(len(u)), j + 1] = w
    return M


def d2(n: int) -> np.ndarray:
    D = np.zeros((n - 2, n))
    for i in range(n - 2):
        D[i, i : i + 3] = (1, -2, 1)
    return D


@dataclass
class SepFit:
    f_nodes: np.ndarray  # Hz
    B: np.ndarray  # dB at f_nodes (gauge: zero mean, zero log-slope)
    n_nodes: np.ndarray
    b: np.ndarray  # dB at n_nodes
    a: np.ndarray  # per note (index in notes)
    notes: np.ndarray
    resid: np.ndarray
    w: np.ndarray
    rows: np.ndarray  # mask of rows used


def default_nodes(fmin=30.0, fmax=6000.0, per_oct=12, nmax=150):
    f_nodes = fmin * 2 ** (np.arange(0, np.log2(fmax / fmin) * per_oct + 1) / per_oct)
    n_lin = np.arange(1, 17, dtype=float)
    n_log = 16 * 2 ** (np.arange(1, np.log2(nmax / 16) * 4 + 2) / 4)
    return f_nodes, np.concatenate([n_lin, n_log])


def fit(
    note, n, f, L, w0, lam_B=3.0, lam_b=3.0, huber=3.0, iters=8, f_nodes=None, n_nodes=None
) -> SepFit:
    if f_nodes is None or n_nodes is None:
        fn, nn = default_nodes()
        f_nodes = fn if f_nodes is None else f_nodes
        n_nodes = nn if n_nodes is None else n_nodes
    notes, ki = np.unique(note, return_inverse=True)
    K, NB, NF = len(notes), len(n_nodes), len(f_nodes)
    A_note = np.zeros((len(L), K))
    A_note[np.arange(len(L)), ki] = 1
    A_n = hat_basis(np.log(n), np.log(n_nodes))
    A_f = hat_basis(np.log(f), np.log(f_nodes))
    A = np.hstack([A_note, A_n, A_f])
    P = np.zeros((0, A.shape[1]))
    # smoothing penalties
    Db = d2(NB)
    Df = d2(NF)
    Pb = np.hstack([np.zeros((NB - 2, K)), np.sqrt(lam_b) * Db, np.zeros((NB - 2, NF))])
    Pf = np.hstack([np.zeros((NF - 2, K + NB)), np.sqrt(lam_B) * Df])
    # gauge: B mean 0, B log-slope 0, b(1) = 0
    lf = np.log(f_nodes) - np.log(f_nodes).mean()
    G = np.zeros((3, A.shape[1]))
    G[0, K + NB :] = 1e3 / NF
    G[1, K + NB :] = 1e3 * lf / (lf @ lf)
    G[2, K] = 1e3
    P = np.vstack([Pb, Pf, G])
    w = w0.copy()
    for _ in range(iters):
        sw = np.sqrt(w)
        M = np.vstack([A * sw[:, None], P])
        y = np.concatenate([L * sw, np.zeros(len(P))])
        x, *_ = np.linalg.lstsq(M, y, rcond=None)
        r = L - A @ x
        aw = np.abs(r)
        w = w0 * np.where(aw <= huber, 1.0, huber / np.maximum(aw, 1e-9))
    return SepFit(
        f_nodes=f_nodes,
        B=x[K + NB :],
        n_nodes=n_nodes,
        b=x[K : K + NB],
        a=x[:K],
        notes=notes,
        resid=r,
        w=w,
        rows=np.ones(len(L), bool),
    )


def eval_B(s: SepFit, f: np.ndarray) -> np.ndarray:
    return hat_basis(np.log(f), np.log(s.f_nodes)) @ s.B


def eval_b(s: SepFit, n: np.ndarray) -> np.ndarray:
    return hat_basis(np.log(n), np.log(s.n_nodes)) @ s.b
