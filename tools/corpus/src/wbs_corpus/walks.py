"""Walking-bass lines written out as explicit note lists, with seeded humanisation.

Pitches are written MIDI numbers in SWAM's convention, one octave above sounding pitch
(E1 = 40 ... C3 = 60; the synth's default `transpose` of -12 plays 40 as E1). A bar is a list
of `N(beat, dur, pitch)` with beat and dur in quarter notes inside the bar. Plain walking bars
are four quarter notes.
"""

from __future__ import annotations

from dataclasses import dataclass

from .rng import Rng
from .smf import PPQ, Ev, note_off, note_on


@dataclass(frozen=True)
class N:
    beat: float  # position inside the bar, in quarters
    dur: float  # nominal length in quarters
    pitch: int
    kind: str = "n"  # n = normal, g = ghost (dead note: very quiet and short)


def q(*pitches: int) -> list[N]:
    """Four quarter notes."""
    assert len(pitches) == 4
    return [N(float(i), 1.0, p) for i, p in enumerate(pitches)]


def bar(*notes: N) -> list[N]:
    return list(notes)


# Swung eighth pair inside one beat: long (2/3) then short (1/3).
L, S = 2 / 3, 1 / 3
T = 1 / 3  # triplet eighth

# --- 12-bar F blues, two choruses (chords in CHORDS_BLUES, two beats per slash chord) -----------
BLUES_1 = [
    q(41, 45, 48, 47),  # 1  F7
    q(46, 50, 53, 52),  # 2  Bb7
    bar(N(0, 1, 53), N(1, 1, 51), N(2, L, 48), N(2 + L, S, 48, "g"), N(3, 1, 49)),  # 3 F7, ghost
    q(48, 51, 53, 57),  # 4  Cm7 F7
    q(58, 56, 53, 50),  # 5  Bb7
    q(47, 50, 53, 54),  # 6  Bo7
    bar(N(0, 1, 53), N(1, L, 51), N(1 + L, S, 50), N(2, 1, 48), N(3, 1, 46)),  # 7 F7, skip
    q(45, 48, 50, 54),  # 8  Am7b5 D7
    q(55, 53, 50, 47),  # 9  Gm7
    q(48, 52, 55, 54),  # 10 C7
    q(53, 57, 50, 54),  # 11 F7 D7
    q(55, 50, 48, 52),  # 12 Gm7 C7
]
BLUES_2 = [
    q(53, 57, 60, 59),  # 1
    q(58, 56, 53, 52),  # 2
    q(53, 50, 48, 47),  # 3
    q(48, 55, 53, 45),  # 4
    q(46, 50, 53, 56),  # 5
    q(59, 56, 53, 52),  # 6
    bar(N(0, 1, 53), N(1, 1, 57), N(2, L, 48), N(2 + L, S, 48, "g"), N(3, 1, 46)),  # 7 ghost
    q(45, 48, 50, 54),  # 8
    bar(N(0, 1, 55), N(1, L, 53), N(1 + L, S, 52), N(2, 1, 50), N(3, 1, 49)),  # 9 skip
    bar(N(0, 1, 48), N(1, T, 52), N(1 + T, T, 55), N(1 + 2 * T, T, 58), N(2, 1, 55), N(3, 1, 54)),
    q(53, 57, 50, 54),  # 11 (triplet is in bar 10)
    q(55, 50, 48, 46),  # 12
]
BLUES_TAG = [bar(N(0, 4, 41))]

# chord per half-bar: (pitch classes allowed on the strong beat, label)
F7, BB7, CM7, BO7 = {5, 9, 0, 3}, {10, 2, 5, 8}, {0, 3, 7, 10}, {11, 2, 5, 8}
AM7B5, D7, GM7, C7 = {9, 0, 3, 7}, {2, 6, 9, 0}, {7, 10, 2, 5}, {0, 4, 7, 10}
# Strong beats 0 and 2 of each bar must be tones of the chord sounding there.
CHORDS_BLUES = [
    (F7, F7), (BB7, BB7), (F7, F7), (CM7, F7), (BB7, BB7), (BO7, BO7),
    (F7, F7), (AM7B5, D7), (GM7, GM7), (C7, C7), (F7, D7), (GM7, C7),
]  # fmt: skip

# --- Rhythm changes A section, Bb (two beats per chord) ------------------------------------
RH_A = [
    q(46, 50, 43, 47),  # 1 Bb  G7
    q(48, 51, 53, 51),  # 2 Cm7 F7
    q(50, 53, 43, 47),  # 3 Dm7 G7
    bar(N(0, 1, 48), N(1, 1, 55), N(2, L, 53), N(2 + L, S, 53, "g"), N(3, 1, 52)),  # 4 Cm7 F7
    q(53, 56, 46, 50),  # 5 Fm7 Bb7
    q(51, 55, 52, 55),  # 6 Eb  Edim7
    bar(N(0, 1, 53), N(1, L, 50), N(1 + L, S, 48), N(2, 1, 43), N(3, 1, 47)),  # 7 Bb/F G7, skip
    q(48, 51, 53, 45),  # 8 Cm7 F7
]
BB, G7_, DM7, FM7, BB7_, EB, EDIM = (
    {10, 2, 5, 9},
    {7, 11, 2, 5},
    {2, 5, 9, 0},
    {5, 8, 0, 3},
    {10, 2, 5, 8},
    {3, 7, 10},
    {4, 7, 10, 1},
)
CHORDS_RH = [
    (BB, G7_), (CM7, F7), (DM7, G7_), (CM7, F7),
    (FM7, BB7_), (EB, EDIM), ({5, 10, 2}, G7_), (CM7, F7),
]  # fmt: skip

# --- Ballad in two (F), half notes. Slides are marked by an overlap into the next note --------
HALF = 2.0
BALLAD = [
    (41, 48), (50, 45), (43, 50), (48, 43), (53, 48), (46, 53),
    (45, 52), (50, 45), (55, 50), (48, 52), (41, 48),
]  # fmt: skip
BALLAD_END = 41
# (bar index, which half note) -> overlap into the next note in ms (a slide, wide interval)
BALLAD_SLIDES = {(3, 1): 100, (7, 1): 100, (9, 1): 110}
CHORDS_BALLAD = [
    ({5, 9, 0, 4},) * 2, ({2, 5, 9, 0},) * 2, ({7, 10, 2, 5},) * 2, ({0, 4, 7, 10},) * 2,
    ({5, 9, 0, 4},) * 2, ({10, 2, 5, 9},) * 2, ({9, 0, 4, 7},) * 2, ({2, 6, 9, 0},) * 2,
    ({7, 10, 2, 5},) * 2, ({0, 4, 7, 10},) * 2, ({5, 9, 0, 4},) * 2,
]  # fmt: skip


@dataclass
class Placed:
    on: int
    off: int
    pitch: int
    vel: int
    off_vel: int
    kind: str


def humanise(
    notes: list[tuple[float, N]], bpm: float, seed: int, vel_base: int = 86, vel_span: int = 9
) -> list[Placed]:
    """Turn (absolute_beat, N) into ticks with seeded timing, velocity, length and release.

    - onset: gaussian around -3 ms (slightly ahead), sigma 8 ms, clipped to +-22 ms
    - velocity: base + accents on beats 1 and 3 + uniform spread, clipped to 60..110 (ghosts 18..34)
    - length: 80..95% of nominal; ~14% of full quarters instead run 15..45 ms into the next note
    - release velocity: 20..90
    """
    rng = Rng(seed)
    tpm = PPQ * bpm / 60000.0  # ticks per millisecond
    notes = sorted(notes, key=lambda x: (x[0], x[1].pitch))
    on = []
    for beat, n in notes:
        jitter = max(-22.0, min(22.0, -3.0 + 8.0 * rng.normal()))
        if n.kind == "g":
            jitter = max(-30.0, min(30.0, jitter * 1.5))
        on.append(max(0, round(beat * PPQ + jitter * tpm)))
    out: list[Placed] = []
    for i, (beat, n) in enumerate(notes):
        nxt_on = on[i + 1] if i + 1 < len(notes) else None
        nominal = round(n.dur * PPQ)
        start = on[i]
        if n.kind == "g":
            vel = rng.randint(18, 34)
            length = round(min(n.dur * PPQ * 0.55, 70 * tpm))
            off = start + max(1, length)
            off_vel = rng.randint(20, 60)
        else:
            accent = 7 if beat % 4 == 0 else (4 if beat % 4 == 2 else 0)
            vel = max(60, min(110, vel_base + accent + rng.randint(-vel_span, vel_span)))
            frac = rng.uniform(0.80, 0.95)
            off = start + round(nominal * frac)
            same_next = i + 1 < len(notes) and notes[i + 1][1].pitch == n.pitch
            if n.dur >= 1.0 and nxt_on is not None and not same_next and rng.chance(0.14):
                off = nxt_on + round(rng.uniform(15, 45) * tpm)
            elif nxt_on is not None:
                off = min(off, nxt_on - round(8 * tpm))
            off = max(off, start + round(40 * tpm))
            off_vel = rng.randint(20, 90)
        out.append(Placed(start, off, n.pitch, vel, off_vel, n.kind))
    return out


def to_events(placed: list[Placed]) -> list[Ev]:
    ev: list[Ev] = []
    for p in placed:
        ev.append(note_on(p.on, p.pitch, p.vel))
        ev.append(note_off(p.off, p.pitch, p.off_vel))
    return ev


def flatten(bars: list[list[N]], start_bar: int = 0) -> list[tuple[float, N]]:
    return [(4.0 * (start_bar + b) + n.beat, n) for b, bar_ in enumerate(bars) for n in bar_]


LEAD_BEATS = 4.0  # one empty bar of lead-in


def walk_blues(bpm: int, seed: int) -> list[Ev]:
    notes = flatten(BLUES_1 + BLUES_2 + BLUES_TAG, start_bar=1)
    return to_events(humanise(notes, bpm, seed))


def walk_rhythm(bpm: int, seed: int) -> list[Ev]:
    notes = flatten(RH_A + [bar(N(0, 4, 46))], start_bar=1)
    return to_events(humanise(notes, bpm, seed))


def ballad(bpm: int, seed: int) -> list[Ev]:
    rng = Rng(seed)
    tpm = PPQ * bpm / 60000.0
    seq: list[tuple[int, int, int]] = []  # (bar, half, pitch)
    for b, pair in enumerate(BALLAD):
        for h, p in enumerate(pair):
            seq.append((b, h, p))
    seq.append((len(BALLAD), 0, BALLAD_END))
    starts = []
    for b, h, _p in seq:
        beat = 4.0 * (b + 1) + 2.0 * h
        starts.append(
            max(0, round(beat * PPQ + max(-25.0, min(25.0, -2.0 + 9.0 * rng.normal())) * tpm))
        )
    placed: list[Placed] = []
    for i, (b, h, p) in enumerate(seq):
        vel = max(48, min(96, 70 + rng.randint(-9, 12) + (5 if h == 0 else 0)))
        off_vel = rng.randint(15, 70)
        if i == len(seq) - 1:
            off = starts[i] + round(3.4 * PPQ)  # last note rings
        elif (b, h) in BALLAD_SLIDES:
            # a slide: the next note-on arrives before this note-off, over a wide interval
            off = starts[i + 1] + round(BALLAD_SLIDES[(b, h)] * tpm)
        else:
            off = starts[i] + round(HALF * PPQ * rng.uniform(0.86, 0.97))
        placed.append(Placed(starts[i], off, p, vel, off_vel, "n"))
    return to_events(placed)
