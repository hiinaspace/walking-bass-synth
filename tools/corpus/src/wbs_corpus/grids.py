"""Articulation grids: isolated, release, legato and pedal/expression test files.

All grid files use tempo 480000 us/quarter (125 bpm), so one tick is exactly one millisecond
and every timing below is written in ms.
"""

from __future__ import annotations

from .smf import Ev, cc, note_off, note_on

TEMPO_US = 480_000  # 1 tick == 1 ms at 480 PPQ
# Written MIDI numbers, SWAM's convention: one octave above sounding pitch (40 sounds E1).
E1, A1, D2, G2, C3, G3 = 40, 45, 50, 55, 60, 67
B1, E2 = 47, 52
LEAD_IN = 1000
OFF_VEL = 64  # default release velocity where the file is not about release velocity


class Seq:
    """Append-only event list with a ms cursor."""

    def __init__(self) -> None:
        self.ev: list[Ev] = []

    def note(self, t: int, note: int, vel: int, length: int, off_vel: int = OFF_VEL) -> int:
        self.ev.append(note_on(t, note, vel))
        self.ev.append(note_off(t + length, note, off_vel))
        return t + length

    def cc(self, t: int, num: int, val: int) -> None:
        self.ev.append(cc(t, num, val))


def grid_single() -> list[Ev]:
    s = Seq()
    t = LEAD_IN
    for n in range(E1, G3 + 1):  # every semitone E1..G3 at velocity 80
        s.note(t, n, 80, 1000)
        t += 3000
    for n in (E1, A1, D2, G2, C3):  # five notes across the velocity range
        for v in (20, 40, 60, 80, 100, 120, 127):
            s.note(t, n, v, 1000)
            t += 3000
    return s.ev


def grid_release() -> list[Ev]:
    s = Seq()
    t = LEAD_IN
    for n in (A1, D2):  # 500 ms held, release velocity sweep
        for ov in (1, 32, 64, 96, 127):
            s.note(t, n, 80, 500, off_vel=ov)
            t += 3000
    for n in (A1, D2):  # note length sweep at fixed velocities
        for length in (50, 100, 200, 400, 800):
            s.note(t, n, 80, length)
            t += 3000
    return s.ev


INTERVALS = (1, -1, 2, -2, 3, -3, 5, -5, 7, -7, 12, -12)
SECOND_VELS = (30, 60, 90, 120)


def grid_legato() -> list[Ev]:
    """Pairs: first note velocity 90, held 600 ms. Part 1: the second note-on arrives 60 ms before
    the first note-off (overlap). Part 2: it arrives 30 ms after it (detached). Second note is held
    600 ms. Pairs whose second note falls below E1 (written 40) are skipped."""
    s = Seq()
    t = LEAD_IN
    for overlap_ms in (60, -30):  # negative = gap
        for start in (A1, D2):
            for iv in INTERVALS:
                second = start + iv
                if second < E1:
                    continue
                for v2 in SECOND_VELS:
                    s.note(t, start, 90, 600)
                    s.note(t + 600 - overlap_ms, second, v2, 600)
                    t += 3000
    return s.ev


def grid_pedal() -> list[Ev]:
    s = Seq()
    s.cc(0, 64, 0)
    s.cc(0, 11, 127)
    t = LEAD_IN
    # 1. Sustain pedal timing relative to note-off (A1 held 500 ms, off at t+500).
    #    a: pedal down 100 ms before note-off, up 1500 ms after it.
    s.cc(t + 400, 64, 127)
    s.note(t, A1, 80, 500)
    s.cc(t + 2000, 64, 0)
    t += 4000
    #    b: pedal down 30 ms AFTER note-off (late), up 1500 ms later.
    s.note(t, A1, 80, 500)
    s.cc(t + 530, 64, 127)
    s.cc(t + 2030, 64, 0)
    t += 4000
    #    c: pedal down and up entirely while the note is held (no effect expected).
    s.note(t, D2, 80, 1500)
    s.cc(t + 300, 64, 127)
    s.cc(t + 900, 64, 0)
    t += 4000
    #    d: pedal value 63 (below the usual 64 threshold) around the note-off, then 64.
    s.cc(t + 400, 64, 63)
    s.note(t, D2, 80, 500)
    s.cc(t + 1500, 64, 0)
    t += 3000
    s.cc(t + 400, 64, 64)
    s.note(t, D2, 80, 500)
    s.cc(t + 1500, 64, 0)
    t += 3000
    # 2. A four-note legato-ish walk (quarters at 500 ms) with the pedal down throughout.
    s.cc(t, 64, 127)
    for i, n in enumerate((A1, B1, D2, E2)):
        s.note(t + 100 + i * 500, n, 80, 450)
    s.cc(t + 100 + 4 * 500 + 600, 64, 0)
    t += 5000
    # 3. Pedal pumped around two consecutive notes (down at note-off, up before next note-on).
    s.note(t, A1, 80, 400)
    s.cc(t + 400, 64, 127)
    s.cc(t + 900, 64, 0)
    s.note(t + 1000, D2, 80, 400)
    s.cc(t + 1400, 64, 127)
    s.cc(t + 2500, 64, 0)
    t += 4000
    # 4. CC11 expression ramps. Eight repeated A1 quarters (500 ms) while CC11 ramps 127 -> 20
    #    in steps of 40 ms across 4 s, then straight back up to 127 over the next 4 s.
    s.cc(t, 11, 127)
    for i in range(8):
        s.note(t + i * 500, A1, 80, 450)
    steps = 100
    for i in range(steps + 1):
        s.cc(t + i * 40, 11, round(127 + (20 - 127) * i / steps))
    t += 4000 + 500
    for i in range(8):
        s.note(t + i * 500, A1, 80, 450)
    for i in range(steps + 1):
        s.cc(t + i * 40, 11, round(20 + (127 - 20) * i / steps))
    t += 4000 + 1000
    # 5. CC11 steps right before each note: 127, 80, 40, 100 (value jumps, no ramp).
    for v in (127, 80, 40, 100, 127):
        s.cc(t - 100, 11, v)
        s.note(t, D2, 80, 800)
        t += 2000
    # 6. One long note (3 s) with a CC11 ramp during it, then a short note after: does the
    #    interpreter apply CC11 only to following notes?
    s.cc(t, 11, 127)
    s.note(t, A1, 80, 3000)
    for i in range(51):
        s.cc(t + 200 + i * 40, 11, round(127 - 87 * i / 50))
    s.note(t + 3500, A1, 80, 800)
    s.cc(t + 5000, 11, 127)
    return s.ev
