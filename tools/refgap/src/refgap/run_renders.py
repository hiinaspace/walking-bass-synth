"""Render every probe set (stage a, b, c, d). One heavy command at a time; cached by tag.

uv run --project tools/refgap python -m refgap.run_renders a
"""

from __future__ import annotations

import sys
import time

from refgap import render as R

KEYS_A = [40, 46, 52, 61]
VELS_A = [30, 75, 120]
VELS_B = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 115, 127]
KEYS_B = [40, 52]
NOTES_C = [(49, 120), (52, 120), (40, 90), (61, 90), (55, 60)]
CTRL = {  # raw parameter index: name
    3: "bow_pressure",
    4: "pos",
    5: "bow_pressure_accent",
    6: "attack_ramp",
    9: "bowing_sens",
    24: "instrument",
    26: "rosin",
    27: "bow_noise",
    28: "pizz_tone",
    34: "string_res",
    35: "open_strings",
    82: "attack_control",
    94: "strings_model",
    99: "random_bow",
    100: "random_finger",
    101: "dyn_transitions",
    103: "interactive_bow",
    114: "sw",
    115: "bp_mix",
    116: "fn",
    117: "swap",
}


def timed(tag, notes, st, **kw):
    t = time.time()
    p = R.render(tag, notes, st, **kw)
    print(f"{tag} {time.time() - t:.0f}s", flush=True)
    return p


def stage_a():
    pairs = [(k, v) for k in KEYS_A for v in VELS_A]
    n = R.schedule(pairs)
    timed("a_default", n, {})
    for lvl in [0.0, 0.3, 0.6, 0.8, 1.0]:
        timed(f"a_i{int(lvl * 100):03d}", n, {R.P_FB_INTERF: lvl})
    rep = R.schedule([(52, 120)] * 6 + [(40, 120)] * 6, spacing=3.2)
    timed("a_rep_default", rep, {})
    timed("a_rep_i000", rep, {R.P_FB_INTERF: 0.0})
    timed("a_rep_i100", rep, {R.P_FB_INTERF: 1.0})


def stage_b():
    for key in KEYS_B:
        n = R.schedule([(key, v) for v in VELS_B])
        timed(f"b_k{key}", n, {})
    n = R.schedule([(52, v) for v in VELS_B])
    timed("b_k52_i000", n, {R.P_FB_INTERF: 0.0})
    timed("b_k52_i100", n, {R.P_FB_INTERF: 1.0})


def stage_c():
    n = R.schedule(NOTES_C, spacing=4.0)
    timed("c_default", n, {})
    for idx, name in CTRL.items():
        for val in (0.0, 1.0):
            timed(f"c_{name}_{int(val)}", n, {idx: val})
    timed("c_res_both0", n, {R.P_STRING_RES: 0.0, R.P_OPEN_STR: 0.0})
    timed("c_res_both1", n, {R.P_STRING_RES: 1.0, R.P_OPEN_STR: 1.0})
    timed("c_res_both0_i0", n, {R.P_STRING_RES: 0.0, R.P_OPEN_STR: 0.0, R.P_FB_INTERF: 0.0})


def stage_d():
    n = R.schedule([(40, v) for v in VELS_B])
    timed("b_k40_i000", n, {R.P_FB_INTERF: 0.0})
    timed("b_k40_i100", n, {R.P_FB_INTERF: 1.0})


def stage_e():
    n = R.schedule([(40, 90), (52, 90), (49, 120), (46, 120)])
    for i in range(11):
        timed(f"e_i{i * 10:03d}", n, {R.P_FB_INTERF: i / 10})


def stage_f():
    n = R.schedule([(49, v) for v in (30, 60, 90, 110, 120, 127)])
    timed("f_k49", n, {})
    timed("f_k49_res0", n, {R.P_STRING_RES: 0.0, R.P_OPEN_STR: 0.0})
    timed("f_k49_i0", n, {R.P_FB_INTERF: 0.0})
    n = R.schedule([(52, v) for v in range(100, 128, 3)])
    timed("f_hf52", n, {})
    n = R.schedule([(40, v) for v in range(60, 73)])
    timed("f_thr40", n, {})
    timed("f_thr40_i0", n, {R.P_FB_INTERF: 0.0})
    n = R.schedule([(k, v) for k in (40, 45, 50, 55, 42, 47) for v in (30, 50, 70, 90, 110)])
    timed("f_map", n, {})
    timed("f_map_i0", n, {R.P_FB_INTERF: 0.0})


AUD = [(40, 75), (40, 90), (40, 120), (46, 120), (52, 75), (52, 120), (61, 120), (49, 120)]


def stage_g():
    n = R.schedule(AUD, spacing=4.0)
    timed("aud_0", n, {R.P_FB_INTERF: 0.0})
    timed("aud_default", n, {})
    timed("aud_max", n, {R.P_FB_INTERF: 1.0})


if __name__ == "__main__":
    for s in sys.argv[1:]:
        {
            "a": stage_a,
            "b": stage_b,
            "c": stage_c,
            "d": stage_d,
            "e": stage_e,
            "f": stage_f,
            "g": stage_g,
        }[s]()
