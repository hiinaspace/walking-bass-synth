"""Revised interpreter rule (v2): the pseudocode of docs/swam-measurements.md, as code."""

import math

import numpy as np

STRINGS = {"E": (40, 51), "A": (49, 56), "D": (54, 61), "G": (59, 78)}


def string_of(p):
    return "E" if p < 50 else "A" if p < 55 else "D" if p < 60 else "G"


LEGATO_GRACE = 0.006
NEAR_SIMULT = 0.04
WIDE_IV = 5  # in-window intervals this wide only slide for very soft keys
WIDE_VS = 24
JUMP_T = 0.045
VEL_LIMIT = 51
G = {1: 0.66, 2: 1.00, 3: 1.22, 4: 1.40, 5: 1.55, 6: 1.60, 7: 1.67, 8: 1.76}
T2K = [1, 5, 10, 20, 30, 45]
T2V = [0.534, 0.347, 0.228, 0.113, 0.072, 0.047]
T_FLOOR = 0.045


def gfac(n):
    return G[n] if n in G else 1.76 + 0.05 * (n - 8)


def slide_time(iv, vs):
    t2 = float(np.interp(math.log(vs), [math.log(k) for k in T2K], T2V))
    t = t2 * gfac(abs(iv)) * (0.93 if iv < 0 else 1.0)
    return max(t, T_FLOOR)


def choose(ph, vh, ps, vs, overlap, age):
    """returns (fine class, 3-way class, slide time or None)"""
    iv = ps - ph
    if not overlap or age < NEAR_SIMULT:
        return "PLUCK", "NEW", None
    lo, hi = STRINGS[string_of(ph)]
    if not (lo <= ps <= hi):
        if vs > VEL_LIMIT:
            return "PLUCK", "NEW", None
        return ("LAYER" if abs(iv) in (5, 7, 10, 12) else "REPLACE"), "NEW", None
    if vs > VEL_LIMIT:
        return "PLUCK", "NEW", None
    if abs(iv) >= WIDE_IV and vs > WIDE_VS:
        return "JUMP", "JUMP", JUMP_T
    return "SLIDE", "SLIDE", slide_time(iv, vs)
