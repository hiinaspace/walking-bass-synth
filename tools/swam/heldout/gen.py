# /// script
# dependencies = ["mido", "numpy"]
# ///
"""Random overlapping-pair and chain MIDI with predictions frozen from rule.py.

gen.py OUT.mid PREDICTIONS.json [SEED]
"""

import json
import random
import sys
from collections import Counter

import mido

from rule import LEGATO_GRACE, choose

SEED = int(sys.argv[3]) if len(sys.argv) > 3 else 20261114
rng = random.Random(SEED)
events = []  # (t, kind, a, b)
cases = []
t = 0.5


def note(p, on, off, v):
    events.append((on, "on", p, v))
    events.append((off, "off", p, 64))


def rand_vs():
    r = rng.random()
    if r < 0.45:
        return max(1, min(127, int(round(2 ** rng.uniform(0, 7)))))
    if r < 0.85:
        return rng.randint(25, 95)
    return rng.randint(96, 127)


def rand_iv():
    if rng.random() < 0.6:
        return rng.choice([i for i in range(-4, 5) if i])
    return rng.choice([i for i in range(-12, 13) if abs(i) >= 5])


NPAIR = 140
for k in range(NPAIR):
    ph = rng.randint(40, 67)
    from rule import STRINGS, string_of

    lo, hi = STRINGS[string_of(ph)]
    inwin = [i for i in range(-6, 13) if i and lo <= ph + i <= hi]
    if rng.random() < 0.6 and inwin:
        iv = rng.choice(inwin)
        vs = rng.randint(1, 60) if rng.random() < 0.7 else rand_vs()
    else:
        iv = rand_iv()
        vs = rand_vs()
    ps = ph + iv
    vh = rng.randint(20, 127) if rng.random() < 0.85 else rng.randint(5, 19)
    r_a = rng.random()
    age = (
        rng.uniform(0.13, 1.85)
        if r_a < 0.78
        else (rng.uniform(2.1, 4.0) if r_a < 0.90 else rng.uniform(0.0, 0.12))
    )
    r = rng.random()
    if r < 0.75:
        gap = rng.uniform(0.02, 1.2)  # H up this long after S down
    elif r < 0.88:
        gap = rng.uniform(-0.012, 0.012)
    else:
        gap = rng.uniform(-0.15, -0.02)
    pedal = rng.random() < 0.2
    overlap = gap >= -LEGATO_GRACE
    fine, cls, T = choose(ph, vh, ps, vs, overlap, age)
    sdur = max(rng.uniform(0.6, 1.3), (T or 0) + 0.3)
    t0 = t + (0.1 if pedal else 0.0)
    t1 = t0 + age
    h_off = t1 + gap
    s_off = t1 + sdur
    if pedal:
        events.append((t, "cc", 64, 127))
    note(ph, t0, h_off, vh)
    note(ps, t1, s_off, vs)
    end = max(h_off, s_off) + 0.15
    if pedal:
        events.append((end, "cc", 64, 0))
        end += 0.05
    cases.append(
        dict(
            id=f"p{k:03d}",
            kind="pair",
            ph=ph,
            ps=ps,
            iv=iv,
            vh=vh,
            vs=vs,
            age=age,
            gap=gap,
            overlap=overlap,
            pedal=pedal,
            t0=t0,
            t1=t1,
            h_off=h_off,
            s_off=s_off,
            pred=fine,
            pred3=cls,
            predT=T,
            seg=(t - 0.05, end + 0.4),
        )
    )
    t = end + 1.6

NCH = 16
for k in range(NCH):
    pedal = k % 3 == 0
    n = rng.randint(3, 5)
    p = rng.randint(40, 62)
    v = rand_vs()
    start = t
    if pedal:
        events.append((t, "cc", 64, 127))
    on = t + 0.1
    prev = None
    notes = []
    for _ in range(n):
        if prev is None:
            notes.append(dict(p=p, v=rng.randint(40, 120), on=on))
            prev = notes[-1]
            continue
        iv = (
            rng.choice([-5, -4, -3, -2, -1, 1, 2, 3, 4, 5, 7])
            if rng.random() < 0.85
            else rng.choice([-7, 6, 8])
        )
        ps = max(36, min(75, prev["p"] + iv))
        iv = ps - prev["p"]
        if iv == 0:
            ps += 1
            iv = 1
        vs = rng.randint(1, 60) if rng.random() < 0.6 else rand_vs()
        age = rng.uniform(0.22, 0.75)
        prevT = prev.get("predT") or 0.0
        age = max(age, prevT + 0.15)
        t1 = prev["on"] + age
        fine, cls, T = choose(prev["p"], prev["v"], ps, vs, True, age)
        notes.append(dict(p=ps, v=vs, on=t1, pred=fine, pred3=cls, predT=T, age=age, iv=iv))
        prev = notes[-1]
    for j, nt in enumerate(notes):
        off = (
            notes[j + 1]["on"] + rng.uniform(0.02, 0.15)
            if j + 1 < n
            else nt["on"] + max(0.7, (nt.get("predT") or 0) + 0.4)
        )
        nt["off"] = off
        note(nt["p"], nt["on"], off, nt["v"])
    end = notes[-1]["off"] + 0.15
    if pedal:
        events.append((end, "cc", 64, 0))
        end += 0.05
    for j in range(1, n):
        a, b = notes[j - 1], notes[j]
        cases.append(
            dict(
                id=f"c{k:02d}_{j}",
                kind="chain",
                ph=a["p"],
                ps=b["p"],
                iv=b["p"] - a["p"],
                vh=a["v"],
                vs=b["v"],
                age=b["on"] - a["on"],
                gap=a["off"] - b["on"],
                overlap=True,
                pedal=pedal,
                t0=a["on"],
                t1=b["on"],
                h_off=a["off"],
                s_off=b["off"],
                next_on=notes[j + 1]["on"] if j + 1 < n else None,
                pred=b["pred"],
                pred3=b["pred3"],
                predT=b["predT"],
                seg=(start - 0.05, end + 0.4),
            )
        )
    t = end + 1.6

mid = mido.MidiFile(ticks_per_beat=480)
tr = mido.MidiTrack()
mid.tracks.append(tr)
tr.append(mido.MetaMessage("set_tempo", tempo=500000, time=0))  # 960 ticks per second
last = 0
order = {"off": 0, "cc": 1, "on": 2}
for tt, kind, a, b in sorted(events, key=lambda e: (round(e[0] * 960), order[e[1]])):
    tick = round(tt * 960)
    d = tick - last
    last = tick
    if kind == "on":
        tr.append(mido.Message("note_on", note=a, velocity=b, time=d))
    elif kind == "off":
        tr.append(mido.Message("note_off", note=a, velocity=b, time=d))
    else:
        tr.append(mido.Message("control_change", control=a, value=b, time=d))
mid.save(sys.argv[1])
json.dump(cases, open(sys.argv[2], "w"), indent=1)

print(
    "length",
    round(t, 1),
    "s; cases",
    len(cases),
    Counter(c["pred3"] for c in cases),
    "overlapping",
    sum(c["overlap"] for c in cases),
)
print(Counter(c["pred"] for c in cases))
