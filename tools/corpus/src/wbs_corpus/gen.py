"""`gen`: write the test MIDI corpus into corpus/midi/ (deterministic)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

from . import grids, legato, smf, walks

REPO = Path(__file__).resolve().parents[4]
OUT = REPO / "corpus" / "midi"
# SWAM convention: written one octave above sounding pitch, so the open E string is 40.
WRITTEN_E1 = 40


def tempo_us(bpm: float) -> int:
    return round(60_000_000 / bpm)


# name -> (tempo_us, event factory, what it exercises)
FILES: dict[str, tuple[int, Callable[[], list[smf.Ev]], str]] = {
    "grid_single.mid": (
        grids.TEMPO_US,
        grids.grid_single,
        "Isolated notes, each 1 s on and 2 s gap (3 s pitch). First every semitone E1 (40) to "
        "G3 (67) at velocity 80; then E1, A1, D2, G2, C3 at velocities 20, 40, 60, 80, 100, 120, "
        "127. Release velocity 64. Exercises: pitch accuracy across the range, velocity-to-"
        "loudness/brightness curve, decay length per register.",
    ),
    "grid_release.mid": (
        grids.TEMPO_US,
        grids.grid_release,
        "A1 and D2, each held 500 ms with note-off velocities 1, 32, 64, 96, 127 (note-on 80); "
        "then A1 and D2 with note lengths 50, 100, 200, 400, 800 ms (velocity 80, release 64). "
        "3 s per note. Exercises: release-velocity to damping time, short-note behaviour.",
    ),
    "grid_legato.mid": (
        grids.TEMPO_US,
        grids.grid_legato,
        "Note pairs from A1 and from D2, intervals +-1, +-2, +-3, +-5, +-7, +-12 semitones, first "
        "note velocity 90 held 600 ms, second note velocity 30/60/90/120 held 600 ms. Part 1: the "
        "second note-on comes 60 ms BEFORE the first note-off (overlap = legato). Part 2: the "
        "same pairs with a 30 ms GAP (detached). Pairs whose second note would fall below E1 (40) "
        "are omitted (A1 -7 and -12, D2 -12). 3 s per pair. Exercises: legato vs re-pluck "
        "decision (overlap, interval, velocity margin), hammer-on/pull-off/slide choice.",
    ),
    "grid_pedal.mid": (
        grids.TEMPO_US,
        grids.grid_pedal,
        "CC64 (sustain) and CC11 (expression). Pedal: down 100 ms before note-off; down 30 ms "
        "after note-off; down and up wholly inside a held note; value 63 vs 64 around a note-off; "
        "a four-note walk with the pedal held; pedal pumped between two notes. CC11: ramp 127 to "
        "20 and back over 4 s under repeated A1 quarters; value steps 127/80/40/100/127 before "
        "notes; a ramp during one long note followed by a short note. Exercises: pedal_mode "
        "options and that CC11 scales only following notes.",
    ),
    "walk_blues_F_120.mid": (
        tempo_us(120),
        lambda: walks.walk_blues(120, 1201),
        "Two choruses of a 12-bar F blues walking line plus a one-bar tag, 120 bpm, quarter "
        "notes E1-C3 (40-60), humanised (seed 1201): timing about -3 ms +-8 ms, velocity 60-110, "
        "length 80-95% of a beat, about one in seven quarters runs 15-45 ms into the next note, "
        "release velocity 20-90. Swung-eighth skips (chorus 1 bar 7, chorus 2 bar 9), two ghost "
        "notes (chorus 1 bar 3, chorus 2 bar 7, velocity 18-34, shorter than 70 ms) and one "
        "triplet (chorus 2 bar 10). One empty bar of lead-in.",
    ),
    "walk_blues_F_180.mid": (
        tempo_us(180),
        lambda: walks.walk_blues(180, 1801),
        "The same two-chorus F blues line at 180 bpm with different humanisation (seed 1801). "
        "Exercises: fast legato/overlap decisions and short notes (beat = 333 ms).",
    ),
    "walk_rhythm_changes_Bb_200.mid": (
        tempo_us(200),
        lambda: walks.walk_rhythm(200, 2001),
        "One A section (8 bars) of Bb rhythm changes at 200 bpm, walking quarters, two beats per "
        "chord, same humanisation (seed 2001), a swung-eighth skip in bar 7, a ghost note in bar "
        "4, plus a one-bar tag. Exercises: very short notes (beat = 300 ms) and fast chord "
        "changes.",
    ),
    "ballad_two_feel_70.mid": (
        tempo_us(70),
        lambda: walks.ballad(70, 701),
        "Ballad in F at 70 bpm in a two-feel: half notes, velocities 48-96. Three slides implied "
        "by overlap plus a wide interval (the note-on of the next note arrives 100-110 ms before "
        "the note-off): G1 up to F2 (bars 4-5), A1 up to G2 (bars 8-9), E2 down to F1 (bars "
        "10-11). Exercises: long-note decay, slide detection on wide intervals, release.",
    ),
}

LEGATO_DESC = {
    "grid_ls_vel_up": "Held E2 (written 52, velocity 100) 400 ms, then a second key "
    "above (+1..+12) at velocity 1, 5, 10, 20, 30, 45, 60, 80, 100, 127, held 1600 ms; first key "
    "released 400 ms after the second.",
    "grid_ls_vel_down": "The same with the second key 1..12 semitones below the held E2.",
    "grid_ls_vel_held": "Held E2 at velocity 20, 50, 80, 110, 127, second key +2 or -2 at 12 "
    "velocities from 1 to 127 (is the soft threshold absolute or relative to the held velocity).",
    "grid_ls_reg": "Held notes at 20 pitches E1..F#3 (40..66, velocity 100), second key at "
    "intervals -12 -7 -5..-1 +1..+5 +7 +12 (>= E1), velocity 10: which targets share the held "
    "note's string (string and position map).",
    "grid_ls_reg_dense": "Every held pitch 40..66 (velocity 100) against every target from -8 to "
    "+9 semitones (>= E1) at velocity 20: the full slide window per held pitch.",
    "grid_ls_reg_vel": "grid_ls_reg subset (held 45, 50, 52, 57) at second velocities 30 and 60.",
    "grid_ls_thresh": "Held E2 at velocity 40, 70, 100, 127, second key +2 and -2 at velocity "
    "40..70 in steps of 2 (the slide/pluck boundary).",
    "grid_ls_thresh_reg": "Held notes 41, 45, 48, 50, 52, 55, 57, 60, 64 (velocity 100), second "
    "key +2 at velocity 36..92 in steps of 4 (does the slide/pluck velocity boundary move with "
    "register).",
    "grid_ls_shape": "Slow slides over larger spans (40:+4, 40:+7, 44:+7, 47:-7, 52:+4, 52:-3, "
    "60:+-4) at velocity 1, 5, 10, second key held 1800 ms (pitch-curve shape).",
    "grid_ls_time_long": "Held E2 (velocity 100 or 40), second key +2 after 1200..4000 ms at "
    "velocity 5, 10, 20, 40: when the slide stops being offered.",
    "grid_ls_time": "Held E2; second key after 50, 100, 200, 400, 800, 1200, 2000 ms, +2, -2 and "
    "+7, velocity 5, 20, 40.",
    "grid_ls_gap": "Held E2; the held key is released 300..5 ms BEFORE the second note-on "
    "(negative) or 0..600 ms after it, second key +2 and +7 at velocity 10, 40, 100.",
    "grid_ls_rel": "Held E2 kept down; the second key (+2, -2, +7; velocity 10, 40, 100) is "
    "released after 60, 120, 250, 500, 1000 ms while the first key is still held 1200 ms more.",
    "grid_ls_reloff": "Held E2 kept down, second key (+2, -2; velocity 10, 40) held 500 ms and "
    "released at velocity 1, 20, 64, 127; and the same with the sustain pedal down for the whole "
    "case (does release velocity or the pedal change the return to the held note).",
    "grid_ls_gap_fine": "Held E2; the held key released 30..0 ms before or 3..10 ms after the "
    "second key (+2, -2; velocity 10, 30): how much key-up gap still slides.",
    "grid_ls_solo": "Single notes (E2, F#2, D2, E2 at velocity 40, G#2, C#2) held 3 s, as level "
    "references for the slides.",
    "grid_ls_adv": "Held 50, 52, 55 (velocity 100), second key +3..+9 at velocity 20, for renders "
    "with Advanced Legato and the pizzicato polyphony mode changed.",
    "grid_ls_params": "Small set (+2, -2, +4; velocity 1..40) for rendering with changed SWAM "
    "parameters.",
    "grid_ls_val_vel": "Held 50, 55, 57, 59, 62 (velocity 100), second key +-1, +-2 at velocity "
    "35..85 (slide/pluck boundary per register, held note 800 ms old), plus held 52, 55, 59 only "
    "60..150 ms old.",
    "grid_ls_val_wide": "Held 55, 60, 63 (velocity 90), intervals -8..+14, second key velocity 2 "
    "and 12: where soft slides end inside a string and where the window stops.",
    "grid_ls_val_age": "Held 52 or 62 (velocity 100 or 40), second key +2 (velocity 10, 40) after "
    "1.5..6 s with the first key still down: held-note age limit.",
    "grid_ls_val_gap": "Held 53 (velocity 81), second key +-2 at velocity 28 after 340 ms or "
    "1 s; the held key released 120..0 ms before the second, with and without the sustain "
    "pedal.",
    "grid_ls_val_age2": "Held-note age 2.1..3 s again: five pitch/velocity combinations "
    "seen in random pairs with the held key released 130 ms after the second key or held "
    "on, plus held 47, 50, 55, 62 (velocity 90) with +2 at velocity 3, 15, 39.",
    "grid_ls_chain": "Three- and four-note overlapping chains (350 ms apart), trills of two "
    "pitches at 80, 120, 200, 350 ms per note with 30 ms overlap (+1, +2, +4; velocity 20, 50, "
    "90), and the same chain/trill with the sustain pedal down. 1 ms ticks; cases laid out by "
    "wbs_corpus.legato (each case 2.4 s or more, 1 s lead-in).",
}
for _n, _d in LEGATO_DESC.items():
    FILES[_n + ".mid"] = (
        grids.TEMPO_US,
        (lambda n=_n: legato.events(legato.GRIDS[n][0]())),
        _d,
    )

README_HEAD = """\
Test MIDI corpus for walking-bass-synth. Generated by `uv run --project tools/corpus gen`
(deterministic: re-running reproduces these files byte for byte).

Common to all files: Standard MIDI File format 0, one track, channel 1, 480 PPQ, 4/4.
The instrument under test is a monophonic plucked double bass played from a keyboard left
hand: its interpreter chooses the articulation from key overlap, note-on velocity, interval
and note-off velocity. Pitches are written one octave above sounding pitch, as SWAM Double
Bass reads them and as the synth's default transpose (-12) plays them: E1 = 40, A1 = 45,
D2 = 50, G2 = 55, C3 = 60, G3 = 67 (sounding E1 = 41.2 Hz).

The grid_* files use tempo 125 bpm (480000 us per quarter), so one tick is exactly one
millisecond and every timing in them is exact. The walk_* and ballad_* files carry their real
tempo and humanised timing around the beat grid (the humanisation is seeded and does not
drift).

"""


def readme_text() -> str:
    parts = [README_HEAD]
    for name, (_t, _f, desc) in FILES.items():
        parts.append(f"{name}\n")
        words, line = desc.split(), "  "
        for w in words:
            if len(line) + len(w) + 1 > 92:
                parts.append(line.rstrip() + "\n")
                line = "  "
            line += w + " "
        parts.append(line.rstrip() + "\n\n")
    return "".join(parts).rstrip() + "\n"


def build() -> dict[str, bytes]:
    out = {}
    for name, (t, fac, _d) in FILES.items():
        out[name] = smf.write_smf(Path(name).stem, t, fac())
    out["README.txt"] = readme_text().encode("ascii")
    return out


def verify(files: dict[str, bytes]) -> list[str]:
    """Structural checks on the bytes plus the musical rules on the written-out lines."""
    problems: list[str] = []
    for name, data in files.items():
        if not name.endswith(".mid"):
            continue
        p = smf.read_smf(data)
        if p.ppq != 480 or p.ntrks != 1:
            problems.append(f"{name}: ppq/ntrks wrong")
        held: dict[int, int] = {}
        for _tick, raw in p.events:
            if raw[0] & 0x0F != 0:
                problems.append(f"{name}: event not on channel 1")
            kind = raw[0] & 0xF0
            if kind in (0x80, 0x90) and raw[1] < WRITTEN_E1:
                problems.append(f"{name}: note {raw[1]} is below written E1 ({WRITTEN_E1})")
            if kind == 0x90:
                if raw[1] in held:
                    problems.append(f"{name}: note {raw[1]} retriggered while held")
                held[raw[1]] = 1
            elif kind == 0x80:
                if raw.__len__() != 3 or raw[1] not in held:
                    problems.append(f"{name}: unmatched note-off {raw[1]}")
                held.pop(raw[1], None)
        if held:
            problems.append(f"{name}: notes left hanging {sorted(held)}")
        if len(data) > 8000 and not name.startswith("grid_ls_"):
            problems.append(f"{name}: {len(data)} bytes is not small")
    problems += verify_lines()
    problems += verify_humanisation(files)
    return problems


def verify_lines() -> list[str]:
    from .walks import (
        BALLAD,
        BLUES_1,
        BLUES_2,
        CHORDS_BALLAD,
        CHORDS_BLUES,
        CHORDS_RH,
        RH_A,
    )

    bad: list[str] = []

    def check(label: str, bars, chords, lo=40, hi=60):
        prev = None
        for i, b in enumerate(bars):
            ch = chords[i % len(chords)]
            for n in b:
                if not lo <= n.pitch <= hi:
                    bad.append(f"{label} bar {i + 1}: pitch {n.pitch} out of range")
                if (
                    n.kind == "n"
                    and n.beat in (0.0, 2.0)
                    and n.pitch % 12 not in ch[int(n.beat // 2)]
                ):
                    bad.append(
                        f"{label} bar {i + 1} beat {n.beat + 1:g}: {n.pitch} not a chord tone"
                    )
            seq = [n.pitch for n in b if n.kind == "n"]
            if prev is not None and abs(seq[0] - prev) > 12:
                bad.append(f"{label} bar {i + 1}: leap of {abs(seq[0] - prev)} into the bar")
            for a, c in zip(seq, seq[1:], strict=False):
                if abs(a - c) > 12:
                    bad.append(f"{label} bar {i + 1}: leap of {abs(a - c)}")
            prev = seq[-1]

    check("blues", BLUES_1 + BLUES_2, CHORDS_BLUES)
    check("rhythm", RH_A, CHORDS_RH)
    flat = [p for pair in BALLAD for p in pair]
    for i, (pair, ch) in enumerate(zip(BALLAD, CHORDS_BALLAD, strict=True)):
        for p in pair:
            if p % 12 not in ch[0] or not 40 <= p <= 60:
                bad.append(f"ballad bar {i + 1}: {p} not a chord tone or out of range")
    for a, c in zip(flat, flat[1:], strict=False):
        if abs(a - c) > 12:
            bad.append(f"ballad: leap of {abs(a - c)}")
    return bad


def verify_humanisation(files: dict[str, bytes]) -> list[str]:
    bad: list[str] = []
    for name in ("walk_blues_F_120.mid", "walk_blues_F_180.mid", "walk_rhythm_changes_Bb_200.mid"):
        p = smf.read_smf(files[name])
        vels = [raw[2] for _t, raw in p.events if raw[0] & 0xF0 == 0x90]
        normal = [v for v in vels if v >= 40]
        ghosts = [v for v in vels if v < 40]
        if not normal or min(normal) < 60 or max(normal) > 110:
            bad.append(f"{name}: normal velocities outside 60-110")
        if len(ghosts) < 1:
            bad.append(f"{name}: no ghost notes")
        offs = {raw[2] for _t, raw in p.events if raw[0] & 0xF0 == 0x80}
        if len(offs) < 8:
            bad.append(f"{name}: release velocities do not vary")
        # overlaps: a note-on arrives while another note is still held
        held, overlaps = set(), 0
        for _t, raw in p.events:
            if raw[0] & 0xF0 == 0x90:
                overlaps += bool(held)
                held.add(raw[1])
            elif raw[0] & 0xF0 == 0x80:
                held.discard(raw[1])
        if overlaps < 3:
            bad.append(f"{name}: only {overlaps} overlapping note-ons")
    return bad


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="gen", description="Generate corpus/midi/*.mid")
    ap.add_argument("--check", action="store_true", help="fail if files on disk differ")
    ap.add_argument("--verify", action="store_true", help="structural and musical checks")
    args = ap.parse_args(argv)
    files = build()
    if args.verify:
        problems = verify(files)
        for pr in problems:
            print("PROBLEM", pr, file=sys.stderr)
        print(f"verified {len(files) - 1} MIDI files: {len(problems)} problems")
        return 1 if problems else 0
    if args.check:
        diff = [
            n for n, d in files.items() if not (OUT / n).exists() or (OUT / n).read_bytes() != d
        ]
        for n in diff:
            print("DIFFERS", n, file=sys.stderr)
        print("corpus up to date" if not diff else f"{len(diff)} files differ")
        return 1 if diff else 0
    OUT.mkdir(parents=True, exist_ok=True)
    for n, d in files.items():
        (OUT / n).write_bytes(d)
        print(f"wrote {OUT / n} ({len(d)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
