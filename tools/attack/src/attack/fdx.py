"""FD stiff lossy string (two polarisations) on a modal bridge, for onset-mechanism tests.

Scheme as the tracker's fd-spike `fd.py` (Bilbao NSS ch. 7, explicit, sigma0/sigma1 loss) on the
sounding segment only: the stopping finger is a rigid end (x = 0). The bridge end (x = L) of
each polarisation p is a shared node whose displacement is the bridge's,
b_p = sum_k phi[k, p] q_k, with body modes m_k (q'' + 2 z_k w_k q' + w_k^2 q) = phi[k] . F and
F_p = T (u_p[N-1] - u_p[N]) / h the string's pull on the bridge. Both sides use centred
second differences with the force taken at time n (leapfrog), so a lossless run keeps a
discrete energy bounded (not proven here; a lossless run's bridge-force rms stays within 0.3 %).
Bridge masses of 0 mean a rigid bridge.

Tension modulation (Kirchhoff-Carrier) scales c^2 by 1 + EA/(2 T L) * int (u_y'^2 + u_z'^2) dx,
evaluated from the previous step and soft-limited (tanh) to the rise the grid margin allows, so
an extreme drive cannot push c past the stability limit; the tension change
dT = EA/(2L) int (...) dx is returned per sample (the part of it the bridge's break angle
turns into a force on the top is a separate, velocity-squared drive).

Excitation: a force on a raised-cosine patch (width `plW`) at distance `pos * L` from the bridge,
direction angle `theta` (0 = polarisation 0), with a time profile `prof` (N per unit) and an
optional friction-noise force `noise` (N) added in the pluck direction during the slip.
Output: the bridge force of each polarisation per sample (N), plus bridge velocities.
"""

from __future__ import annotations

import math

import numpy as np
from numba import njit

TENS = 290.0
LEN = 1.06
OPEN = {"E": 41.2034, "A": 55.0, "D": 73.4162, "G": 97.9989}
LN1000 = 3.0 * math.log(10.0)


def xi_of(w, c, kap):
    return (-c * c + math.sqrt(c**4 + 4 * kap * kap * w * w)) / (2 * kap * kap)


def make(
    f0: float,
    open_hz: float,
    fs: int = 48000,
    B: float = 1e-4,
    T60=(5.3, 1.0),
    f2: float = 2000.0,
    margin: float = 1.002,
) -> dict:
    """String segment sounding f0 cut from an open string of LEN tuned to open_hz. `margin` > 1
    widens the grid spacing beyond the stability limit (tension modulation raises c)."""
    c = 2 * LEN * open_hz
    L = LEN * open_hz / f0
    kap = math.sqrt(B) * c * LEN / math.pi
    rho = TENS / c**2
    k = 1.0 / fs
    x1, x2 = xi_of(2 * math.pi * f0, c, kap), xi_of(2 * math.pi * f2, c, kap)
    t1, t2 = T60
    s0 = LN1000 / (x2 - x1) * (x2 / t1 - x1 / t2)
    s1 = LN1000 / (x2 - x1) * (-1.0 / t1 + 1.0 / t2)
    a = c * c * k * k + 4 * s1 * k
    hmin = math.sqrt((a + math.sqrt(a * a + 16 * kap * kap * k * k)) / 2) * margin
    N = int(math.floor(L / hmin))
    return dict(
        f0=f0, c=c, L=L, kap=kap, rho=rho, k=k, fs=fs, s0=s0, s1=s1, N=N, h=L / N, margin=margin
    )


@njit(cache=True)
def _sim(
    N,
    h,
    k,
    c2,
    kap2,
    s0,
    s1,
    rho,
    tens,
    nsteps,
    plpos,
    plW,
    ang,
    prof,
    noise,
    mw,
    mz,
    mm,
    phi,
    EAo2TL,
    gmax,
    outF,
    outV,
    outD,
    u0,
):
    u = u0.copy()
    um = u0.copy()
    up = np.zeros((2, N + 2))
    w = np.zeros((2, N + 2))
    wm = np.zeros((2, N + 2))
    M = mw.shape[0]
    q = np.zeros(M)
    qm = np.zeros(M)
    qp = np.zeros(M)
    h2 = h * h
    k2 = k * k
    irho = 1.0 / rho
    den = 1.0 + s0 * k
    cm = 1.0 - s0 * k
    p0 = int(math.ceil((plpos - 0.5 * plW) / h))
    p1 = int(math.floor((plpos + 0.5 * plW) / h))
    if p0 < 1:
        p0 = 1
    if p1 > N - 1:
        p1 = N - 1
    shp = np.zeros(N + 1)
    ssum = 0.0
    for j in range(p0, p1 + 1):
        shp[j] = 0.5 * (1.0 + math.cos(2 * math.pi * (j * h - plpos) / plW))
        ssum += shp[j] * h
    if ssum > 0:
        for j in range(N + 1):
            shp[j] /= ssum  # force density per newton
    dirc = (math.cos(ang), math.sin(ang))
    for n in range(nsteps):
        # tension modulation from the current state
        g = 1.0
        if EAo2TL > 0.0:
            acc = 0.0
            for p in range(2):
                for j in range(N):
                    d = (u[p, j + 1] - u[p, j]) / h
                    acc += d * d * h
            x = EAo2TL * acc
            if gmax > 0.0:
                x = gmax * math.tanh(x / gmax)  # soft limit: c stays inside the grid's margin
            g = 1.0 + x
            outD[n] = tens * x  # tension change, N
        c2n = c2 * g
        for p in range(2):
            # ghost: u_xx = 0 at both ends
            for j in range(1, N):
                w[p, j] = (u[p, j + 1] - 2 * u[p, j] + u[p, j - 1]) / h2
            w[p, 0] = 0.0
            w[p, N] = 0.0
            f = prof[n] * dirc[p] + noise[n] * dirc[p]
            for j in range(1, N):
                d4 = (w[p, j + 1] - 2 * w[p, j] + w[p, j - 1]) / h2
                rhs = (
                    2 * u[p, j]
                    - cm * um[p, j]
                    + k2 * (c2n * w[p, j] - kap2 * d4)
                    + 2 * s1 * k * (w[p, j] - wm[p, j])
                )
                if f != 0.0 and shp[j] > 0.0:
                    rhs += k2 * irho * f * shp[j]
                up[p, j] = rhs / den
        # bridge
        Fy = tens * (u[0, N - 1] - u[0, N]) / h
        Fz = tens * (u[1, N - 1] - u[1, N]) / h
        by = 0.0
        bz = 0.0
        for j in range(M):
            if mm[j] <= 0.0:
                qp[j] = 0.0
                continue
            fj = phi[j, 0] * Fy + phi[j, 1] * Fz
            a = mz[j] * mw[j] * k
            qp[j] = (2 * q[j] - (1 - a) * qm[j] - k2 * mw[j] * mw[j] * q[j] + k2 * fj / mm[j]) / (
                1 + a
            )
            by += phi[j, 0] * qp[j]
            bz += phi[j, 1] * qp[j]
        up[0, N] = by
        up[1, N] = bz
        up[0, 0] = 0.0
        up[1, 0] = 0.0
        outF[n, 0] = tens * (up[0, N - 1] - up[0, N]) / h
        outF[n, 1] = tens * (up[1, N - 1] - up[1, N]) / h
        outV[n, 0] = (up[0, N] - u[0, N]) / k
        outV[n, 1] = (up[1, N] - u[1, N]) / k
        tmp = um
        um = u
        u = up
        up = tmp
        tmp = wm
        wm = w
        w = tmp
        tmp1 = qm
        qm = q
        q = qp
        qp = tmp1
    return u


def profile(
    nsteps: int,
    fs: int,
    F: float,
    kind: str = "pulse",
    load: float = 0.003,
    rel: float = 0.001,
    t0: float = 0.0,
) -> tuple[np.ndarray, int]:
    """Force profile and the sample where the release starts.

    pulse:   linear up over `load`, linear down over `rel` (the Rust core today).
    release: string held statically deflected by F until t0 + load, then let go over `rel`
             with a raised-cosine shape (a finger letting go). Pair with run(pre_F=F).
    """
    t = np.arange(nsteps) / fs - t0
    e = np.zeros(nsteps)
    if kind == "pulse":
        m1 = (t >= 0) & (t < load)
        e[m1] = t[m1] / load
        m2 = (t >= load) & (t < load + rel)
        e[m2] = 1 - (t[m2] - load) / rel
    else:
        e[t < load] = 1.0
        m2 = (t >= load) & (t < load + rel)
        e[m2] = 0.5 * (1 + np.cos(np.pi * (t[m2] - load) / rel))
    return F * e, int(round((t0 + load) * fs))


def run(
    p: dict,
    nsteps: int,
    prof: np.ndarray,
    pos: float = 0.22,
    plW: float = 0.02,
    theta: float = 0.0,
    noise: np.ndarray | None = None,
    bridge: dict | None = None,
    EA: float = 0.0,
    pre_F: float = 0.0,
    gmax: float | None = None,
) -> dict:
    """gmax: soft limit on the relative tension rise (default 0.9 of what the grid's margin
    allows, (margin^2 - 1) * 0.9; 0 = no limit)."""
    N = p["N"]
    if gmax is None:
        gmax = 0.9 * (p["margin"] ** 2 - 1)
    if bridge is None:
        mw = np.zeros(1)
        mz = np.zeros(1)
        mm = np.zeros(1)
        phi = np.zeros((1, 2))
    else:
        mw = 2 * np.pi * np.asarray(bridge["f"], float)
        mz = 1 / (2 * np.asarray(bridge["q"], float))
        mm = np.asarray(bridge["m"], float)
        phi = np.asarray(bridge["phi"], float).reshape(-1, 2)
    outF = np.zeros((nsteps, 2))
    outV = np.zeros((nsteps, 2))
    outD = np.zeros(nsteps)
    noise = np.zeros(nsteps) if noise is None else noise
    plpos = p["L"] - pos * p["L"]
    width = min(plW, 2 * pos * p["L"] * 0.95)
    u0 = np.zeros((2, N + 2))
    if pre_F:
        sh = static_shape(p, pre_F, plpos, width)
        u0[0, : N + 1] = sh * math.cos(theta)
        u0[1, : N + 1] = sh * math.sin(theta)
    _sim(
        N,
        p["h"],
        p["k"],
        p["c"] ** 2,
        p["kap"] ** 2,
        p["s0"],
        p["s1"],
        p["rho"],
        TENS,
        nsteps,
        plpos,
        width,
        theta,
        prof,
        noise,
        mw,
        mz,
        mm,
        phi,
        EA / (2 * TENS * p["L"]),
        gmax,
        outF,
        outV,
        outD,
        u0,
    )
    return dict(F=outF, V=outV, dT=outD)


def static_shape(p: dict, F: float, plpos: float, plW: float) -> np.ndarray:
    """Static deflection (N+1 points, ends 0) under force F (N) on the raised-cosine patch:
    T u'' - EI u'''' + f = 0 with simply supported ends, on the scheme's own grid."""
    N, h = p["N"], p["h"]
    x = np.arange(N + 1) * h
    shp = np.where(
        np.abs(x - plpos) < plW / 2, 0.5 * (1 + np.cos(2 * np.pi * (x - plpos) / plW)), 0.0
    )
    shp /= shp.sum() * h
    m = N - 1
    D2 = np.diag(np.full(m, -2.0)) + np.diag(np.ones(m - 1), 1) + np.diag(np.ones(m - 1), -1)
    D2 /= h * h
    D4 = D2 @ D2  # u_xx = 0 at the ends (odd ghost points) makes D4 = D2 D2
    EI = p["kap"] ** 2 * p["rho"]
    u = np.linalg.solve(TENS * D2 - EI * D4, -F * shp[1:N])
    return np.concatenate([[0.0], u, [0.0]])
