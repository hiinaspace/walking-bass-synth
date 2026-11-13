# What SWAM Double Bass does (measured from outside)

SWAM Double Bass 3.0.1 in pizzicato mode is the owner's reference for sound and response. These are black-box measurements of its output on this repo's test MIDI (`corpus/midi/`), rendered with `tools/swam/render.py` at default settings (`--shift 0`; the corpus is written in SWAM's convention) with reverb and early reflections off. No SWAM audio is committed.

Not measured yet: the owner's own preset (these are factory defaults), arco and other play modes, three or more keys held at once, pitch-bend and string-select controllers. Legato, slides and string choice are in the last section.

## Pitch

SWAM sounds one octave below the MIDI note: note 40 gives E1 (41.2 Hz). The owner's left hand is used to that mapping.

## Velocity (grid_single)

- Level follows roughly velocity^1.7: about 27 dB between velocity 20 and 127 on every string.
- Brightness barely moves with velocity. The spectral centroid of the first 100 ms stays within a few percent from velocity 20 to 127.
- CC11 (expression) has no effect on pizzicato level. SWAM needs to have seen one CC11 before it makes any sound after loading; that is all.

## Decay of a held note (grid_single, velocity 80)

| Note (sounding) | Level drop, 0.1 s to 0.9 s |
|---|---|
| E1 | 11 dB/s |
| G1 to E2 | 17 to 22 dB/s |
| G2 to C#3 | 15 to 21 dB/s |
| E3, G3 | 25 to 33 dB/s |

So a held low note is down 60 dB in roughly 3 to 5 seconds, and notes high on the neck die in about 2. Harder plucks on the low strings decay slightly slower.

## Note-off (grid_release)

- Release velocity is ignored: five release velocities from 1 to 127 give the same output to 0.1 dB.
- The note is damped, not cut. After note-off the level falls about 3 dB in the first 50 ms, then at roughly 70 dB/s on A1 and 100 dB/s on D2, so it is inaudible within about half a second.
- Very short notes (50 to 100 ms) still sound at full attack level and then damp at the same rate.

## Sustain pedal (grid_pedal)

The pedal means "let ring".

- Pedal down (value 64 or more; 63 counts as up) before note-off: the note keeps ringing with its natural held-note decay.
- Pedal pressed 30 ms after note-off: it catches what is left and the damping stops.
- Pedal up with no key held: damping starts then, at the note-off rate.
- With the pedal held through a walking line, each new note is plucked normally and replaces the previous one.

## Consequences for this synth (implemented)

- `pedal_mode` defaults to let-ring.
- Release velocity and CC11 may still be used here (`release_vel_depth`, `cc11_depth`), but both
  default to 0, since SWAM's feel does not depend on them.
- The velocity curve default is exponent 1.7, with a pluck width that barely changes with force.
  This synth measures 26-27 dB from velocity 20 to 127 on grid_single (SWAM: 25-28 dB).
- `transpose` defaults to -12, so MIDI 40 = E1 as in SWAM, and the corpus is written that way.
- Note-off damping on grid_release, 50 to 300 ms after note-off: this synth about 70 dB/s on A1
  and 96 dB/s on D2 (SWAM: 69 and 108).

## Legato, slides and string choice (grid_ls_*)

Question: when two keys overlap, which of five things does SWAM do, and how long is the slide? The inputs were pairs of overlapping notes on a 1 ms MIDI grid (`corpus/midi/grid_ls_*.mid`, written by `tools/corpus`, listed in `corpus/midi/README.txt`): a held note H goes down at 0 and a second note S goes down 400 ms later unless a table says otherwise (H is released after S; hold times for each grid are in the README). Rendered at defaults, pizzicato, reverb off. Pitch is the tracked f0 in written semitones (SWAM sounds an octave lower; note 40 = 40.0 here). Analysis: `tools/swam/legato.py` (per-case features, classification, tracker self-test), `tools/swam/legato_summary.py` (the tables below); `tools/swam/take_example.py` draws the owner's take. Features are in `cache/refs/swam/legato/feat/` (git-ignored, like the audio).

Correction note (second pass). The first pass classified with `bassmeter`'s f0 tracker, which loses a quiet or decaying note. A random-pair test of the first rule (section "Checks of the rule", below) showed three wrong claims, now corrected in place: a held-note age limit of 2.1 s (none exists up to at least 4 s), a D-string velocity limit of 80 and G of 55 (it is 50 on every string), and a cap of 4 semitones on slides (the limit is the string; wide slides need a very soft key). The class tables of section 1 and the L/R odd-even pattern come from the same classifier and are the least reliable part of this section. Everything marked "re-measured" uses the guided tracker in `tools/swam/heldout/` (`meas.py`, validated on synthetic glides; an instant step reads as up to 34 ms, so the 40 ms line between jump and slide is uncertain by about 10 ms).

What the classes mean (they are what the interpreter has to choose between):

| code | what is heard | evidence |
|---|---|---|
| S slide | pitch glides from H to S, no new attack, H's string keeps sounding | pitch change takes 40 ms or more and is smooth, no high-frequency attack burst |
| J jump | same as S but faster than 40 ms: a hammer-on or pull-off | no attack burst, pitch change under 40 ms |
| P pluck | a new note on S, H is gone | attack burst of 15 dB or more, or a 12 dB step in the high band |
| L layer | S sounds on another string and H keeps ringing | H's fundamental stays |
| R replace | a soft new note on another string, H damped | H's fundamental falls away, no burst |
| . | nothing clearly audible | |

Tracker check: synthetic glides of 2 and 7 semitones in 80 ms to 1.5 s are recovered within 0.8 percent of the duration (`legato.py selftest`, PASS). The class codes come from two thresholds (burst 12 dB step / 15 dB rise, slide at least 60 ms) and are less trustworthy at the boundary than inside a region.

### 1. Which pairs slide, jump or re-pluck

Held note 52 (A string, velocity 100), second note S at +1..+12 and -1..-12, second velocity (vs) 1 to 127. Rows are the interval, columns vs.

```
 iv    1   5  10  20  30  45  60  80 100 127        iv    1   5  10  20  30  45  60  80 100 127
  +1   S   S   S   S   S   S   P   P   P   P        -1    S   S   S   S   S   J   P   P?  P?  P
  +2   S   S   S   S   S   S   P   P   P   P        -2    S   S   S   S   S   J   P   P?  P?  P
  +3   S   S   S   S   S   J   P   P   P   P        -3    S   S   S   S   S   J   P   P   P   P
  +4   S   S   S   S   S   J   P   P   P   P        -4    .   .   R   R   P   P   P   P   P   P
  +5   L   L   L   L   L   L   L   L   L   P        -5    .   .   .   L   L   L   L   L   L   L
  +6   R   R   R   R   R   P   P   P   P   P        -6    .   .   .   R   P   P   P   P   P   P
  +7   L   L   L   L   L   L   L   L   L   L        -7    .   .   .   .   .   L   L   L   L   L
  +8   R   R   R   R   R   P   P   P   P   P        -8    .   .   .   .   .   P   P   P   P   P
  +9   R   R   R   R   P   P   P   P   P   P        -9    .   .   .   .   R   P   P   P   P   P
 +10   L   L   L   L   L   L   L   L   L   L       -10    .   .   .   .   .   L   L   L   L   L
 +11   .   .   .   .   .   P   P   P   P   P       -11    .   .   .   .   .   L   L   L   L   L
 +12   .   .   .   .   .   L   L   L   L   P       -12    .   .   .   L   L   L   L   L   L   L
```

The "P?" cells at -1 and -2 with vs 80 and 100 were measured as S by the classifier. Looked at again they have a 19 to 26 dB attack burst and a 66 ms pitch change, which is a new pluck whose old note falls away; a real slide of this size takes 100 to 500 ms at that velocity or is under 40 ms. Treat them as P. The same goes for the held-velocity-127 row below (burst only 9 to 16 dB, so it is the least certain cell in this section).

Plain statements:

- Within one string, a second key slides when it is pressed lightly (velocity 50 or less) and is a new pluck when it is pressed firmly (52 or more); section 5 has the re-measured line, which is the same on every string. The interval limit of +4/-3 stated in the first pass was only the E-string window of held note 52. Re-measured (`grid_ls_val_wide`, held 55, 60, 63, intervals -8 to +14, velocity 2 and 12): a soft key slides as far as the string goes (held 55 up to +6, held 60 to at least +14, held 63 to at least +11). From |iv| 5 up, only keys of about velocity 24 or less slide; at velocity 25 to 51 the pitch jumps to the new note without a pluck (a 40 to 80 ms transition, class J) in 11 of 14 random pairs, and plucks in 3.
- Beyond the string, the second key plays on another string (L or R) and the held note either rings on (L) or is damped (R). On this grid L occurred at intervals 5, 7, 10, 12 in both directions and R at 4, 6, 8, 9 when soft; firm keys at the R intervals become ordinary plucks. I have no explanation for the odd/even pattern; it repeated for held notes 50, 52 and 55 (`grid_ls_adv`) with the first classifier, which cannot tell a quiet new note from silence, so treat the L versus R split as uncertain. Whether the held note rings or is damped is unobservable to the interpreter's choice (both are a new note on another string).
- At interval 11 and 12 and downward beyond -4 soft keys made no clear sound in the first pass. The re-check explains part of it: wide upward soft slides are very long (about 0.8 s at velocity 2 for +8 and still moving at +12 after 1.4 s), which the first classifier called R or '.'.

Held velocity (vh) 20 to 127 against second velocity, intervals +2 and -2 (`grid_ls_vel_held`): the slide-versus-pluck line is at vs 50 to 60 for every held velocity from 20 to 110 (S or J up to 50, P from 60). At held velocity 127 and interval -2 the row reads `S S S S S J J . S S S S` and I could not separate "slide" from "pluck over a very loud held note": 127 is the one case where the held note masks the burst. Held velocity does not move the threshold.

### 2. Slide time, shape, delay, level

Slide time in ms (10 to 90 percent of the pitch change, divided by 0.8), H = 52 at velocity 100, where the class is S or J (`grid_ls_vel_up`, `grid_ls_vel_down`). Numbers 40 ms and under are jumps:

| iv \ vs | 1 | 5 | 10 | 20 | 30 | 45 |
|---|---|---|---|---|---|---|
| +1 | 334 | 222 | 141 | 78 | 56 | 44 |
| +2 | 534 | 347 | 228 | 113 | 72 | 47 |
| +3 | 678 | 428 | 278 | 153 | 112 | 38 |
| +4 | 716 | 478 | 306 | 162 | 100 | 22 |
| -1 | 297 | 197 | 119 | 59 | 41 | 28 |
| -2 | 503 | 316 | 206 | 106 | 69 | 28 |
| -3 | 641 | 406 | 263 | 134 | 87 | 13 |

Re-fit on random-pair slides (held note older than 0.1 s, `heldout` sets): the observed time divided by the table time has median 0.65 at |iv| 1 (table factor 0.60), 1.0 at 2, 1.2 at 3 and 1.4 at 4. For +5 to +8 (`grid_ls_val_wide`) the times are about 1.55, 1.6, 1.67 and 1.76 of the +2 time and keep growing by about 0.05 per semitone. Near the velocity line the pitch change is never shorter than 40 to 50 ms in the random pairs (62 to 77 ms at velocity 46 to 50), so the rule floors it at 45 ms instead of the 13 to 25 ms the velocity-45 column suggests.

How it factorises (hand-check with the table): at a given vs the time scales with the interval by about 0.6 : 1 : 1.25 : 1.36 for 1, 2, 3, 4 semitones (columns vs 1 to 10 agree within 5 percent), and with vs by 534, 347, 228, 113, 72 ms for +2 at vs 1, 5, 10, 20, 30 (a bit steeper than 1/vs between 20 and 45). Downward slides take 0.93 of the upward time at the same |interval|. For wider same-string slides (`grid_ls_shape`, 5 to 95 percent): 4 semitones 662, 425, 273 ms and 7 semitones 822, 528, 348 ms at vs 1, 5, 10, so 7 is about 1.24 times 4. The floor is roughly 20 to 40 ms (jumps) at vs 45 and above. The slide time did not depend on the register (checked at held notes 40, 44, 47, 52, 60 in `grid_ls_shape`).

Shape: linear in pitch (semitones against time). Root-mean-square deviation from a straight line is 0.006 to 0.04 semitones, and progress at 10, 30, 50, 70, 90 percent of the time is 0.14, 0.32, 0.50, 0.68, 0.87 (a straight line gives 0.1 .. 0.9 with the 10 to 90 mapping; the small offset is the measurement window). A straight line in fret position (a log-pitch ruler gives the same up to the position-to-pitch curve) is no better a fit, so I take it as linear in semitones.

Start delay: the pitch starts to move 10 to 25 ms after the second key-down at vs 1 to 10 (median 15 ms), 8 to 14 ms at vs 20 and 30 (median 12 ms). I treat that as no delay beyond the tracker's own resolution (2.5 ms hop, 20 ms analysis window).

Level: during and after a slide there is no new attack; the level carries on decaying from where H was. Against H played alone (`legato.py level`), a slide at +2 is 5 to 7 dB below the alone level at 100 ms after the key-down, then 1 to 2 dB below at 300 ms and 4.5 to 7 dB below at 0.6 to 1 s, for every vs from 1 to 45. A pluck of the same pair runs from 3.6 dB below (vs 60) to 7 dB above (vs 127, at 300 ms), a new note at that velocity. So the slide's loudness does not follow the second velocity.

Confidence: high for the table within the cells shown (3 percent scatter between neighbouring cells where the classification is stable), medium for the factorisation (it is my fit, not a model SWAM states), low for interval 5 and above because those are only slides inside the E-string window.

### 3. Second key released while H is held, and the reverse

Second key released while H is still down (`grid_ls_rel`, `grid_ls_reloff`): pitch returns to the held key's pitch. The return is quick for a normal release: 10 to 20 ms (t50) and 40 to 47 ms for the whole return when going down from +2, about 12 ms when going up from -2 (the held note is lower). The speed is set by the release velocity of the second key: release velocity 20 takes 112 ms (up) and 110 ms (down), release velocity 127 takes 95 to 112 ms up and 9 to 16 ms down. The held-note pitch comes back to within 0.1 semitone. The sustain pedal and the held time (60 to 1000 ms) do not change this; a pedal down in the same cases gave the same return as the default. If the second key is released before the slide has finished (a short second note) the pitch stops where it was and returns from there. In the owner's take (below), a 94 ms second note at vs 12 and interval -2 only travelled about one of two semitones, then returned over 200 ms (release velocity 7).

The reverse, H released while S is down: if H is let go 5 ms or more after S went down, the slide is unchanged (the same 206 to 225 ms slide for vs 10, the same 69 to 87 ms for vs 30, with H released 0, 3, 5, 10 ms later and up to 600 ms later). If H is released between 5 ms before and 0 after S went down, it still slides; if released 7 ms or more before S went down, S is a new soft note (a jump of 6 to 13 ms and no slide). So SWAM's rule is: a pair is legato when the held key is still down or went up at most 5 ms earlier. Confidence: high for the 5 ms edge on two cells (`grid_ls_gap_fine`, intervals +2 and -2, vs 10 and 30), medium for firm keys (vs 40 and above are plucks regardless).

Age of the held note at the time of the second key. The first pass reported a limit at 2.1 s; that was the f0 tracker losing the quiet note. Re-measured with the guided tracker (`grid_ls_val_age`, `grid_ls_val_age2`, about 100 cases: held 47 to 67, held velocity 40 to 100, second velocity 3 to 40, ages 1.5 to 6 s): a soft second key slides at every age tried, with the same time as at 1 s (47 to 49 at velocity 3: 409, 412, 403 ms at 2.1, 2.5 and 3.0 s, while the held note has fallen by 60 dB or more). Random pairs at 2.5 to 2.9 s agree. At 6 s the held note is gone and nothing can be tracked; ages above 4 s were not measured, so the rule has no age limit but is unverified there. With the held note under about 25 ms old the second key plucked in 12 of 12 take pairs; at 60 to 150 ms soft keys slide as usual (`grid_ls_val_vel`, held 52, 55, 59). The range 25 to 60 ms was not mapped; the rule uses 40 ms.

Key-up gap, re-checked (`grid_ls_val_gap`): with the held note 1 s old and the second key at +-2, velocity 28, the pair slides when the held key went up at most 5 ms before the second key and plucks from 10 ms before (with or without the sustain pedal; the pedal does not extend legato). With the held note only 340 ms old the result is irregular: at +2 without pedal gaps of 60 and 45 ms still slide, 30 to 10 ms read as an abrupt switch, 120 ms plucks; with the pedal every gap slides at +2; at -2 only 5 ms or less slide. Two random pairs with a young held note (0.34 s) slid with the held key up 41 ms and about 5 ms earlier. So young held notes tolerate a larger gap, I could not isolate a rule, and the 6 ms grace stays.

### 4. Chains, trills and the pedal

Three- and four-note chains (`grid_ls_chain`, each note 350 ms after the last, each held until 150 ms after the next one): every soft (velocity 15 to 20) overlapped note slides with its own pair time (up2 109 ms and 109 ms; four notes up by a semitone at vs 20: 75, 66, 109 ms; a down chain 112 and 100 ms). A firm note (velocity 90) in the chain is a new pluck at that point only, and the pair after it slides again at its own velocity. A leap beyond the string (iv +7) in a chain is a new note (the held one is not slid). So the choice depends only on the pair (second velocity, interval, string window), not on how many notes came before.

Trills (two pitches alternating, `trill_*`): the slides keep the pair time as long as the note period allows. With period 350 ms and vs 20 each note travels the full interval in 100 to 160 ms; at period 80 ms and vs 20 the pitch only moves 0.2 to 0.5 semitone before the next key (not enough time), so the trill is almost a vibrato; at vs 50 the slide for 1 and 2 semitones is 31 to 47 ms and complete at every period from 80 ms up (4 semitones at period 80 ms is only partly done); at vs 90 it is a jump of 6 to 40 ms and after the first notes either "leg" or "new" (a pluck) in a pattern that depends on the period: periods of 80 and 120 ms are mostly legato jumps, periods of 200 and 350 ms mostly new plucks. This last piece is the least certain; the pair threshold of section 5 says vs 90 should always be a pluck, and the trills deviate when the held note is only 80 to 120 ms old.

Pedal (`pedal_chain_*`, `pedal_trill_*`): the same classes and times as the pedal-less chains. The pedal does not change the slide decision.

### 5. Is the light-velocity threshold absolute or relative to the held velocity?

Absolute. At held note 52, interval +2: last slide at vs 50, first pluck at vs 52, for held velocity 40, 70, 100 and 127 (`grid_ls_thresh`, 2 velocity steps). At interval -2 the same for 40 and 70 (50 / 52); the 100 and 127 rows have the loud-hold effect of section 1 above. Held velocity 20 to 110 in `grid_ls_vel_held` agrees: S or J up to 50, P from 60 at every held velocity.

It does not depend on the register. The first pass (`grid_ls_thresh_reg`) read the line at 85 for held 55 and 57 and no pluck at held 60; that was the classifier taking fast hammer-on steps for slides. Re-measured on a new grid (`grid_ls_val_vel`: held 50, 55, 57, 59, 62 at velocity 100, intervals +-1 and +-2, vs 35 to 85) every cell with vs 52 or more that stays on the string is a pluck (burst 15 to 25 dB), and every cell with vs 50 or less is a slide or jump. In random pairs the last slide is at 50 and the first pluck at 53 or 54; the few exceptions at vs 55 to 59 are slides at -1 and -2 with held velocity 118 or 127 (the loud held note masks the burst). Held 50 and 55 at -2 pluck at every velocity because the target (48, 53) is on the next string down. The velocity line is therefore 51 on every string.

### 6. String choice, windows, and SWAM parameters

String and window for same-string slides (`grid_ls_reg_dense`: held 40 to 66 against targets from -8 to +9, vs 20, 800 ms hold). A pair slides when both notes sit in the window of one string; the window runs from the lowest to the highest target reached by a slide for each held note:

| held note | string | lowest and highest target that slides |
|---|---|---|
| 40 .. 49 | E | low end 40 (41 or 42 for held 48, 49), high end 49 to 52 |
| 50 .. 54 | A | 48 or 49 .. 56 (57 for 54) |
| 55 .. 59 | D (from 55) | 52 or 54 .. 61 (62 for 56, 59) |
| 60 .. 66 | G (from 60) | 56 to 59 .. 69 to 71 at velocity 20; to at least 74 at velocity 2 and 12 |

Read as string ranges in written pitch (the second note must be inside the held note's string): E 40..51, A 49..56, D 54..61, G 59..74 or above (soft slides from held 60 reach 74 in `grid_ls_val_wide`; the top is not found, the rule uses 78). The strings overlap by 2 to 3 semitones, and a held note in the overlap can slide on either. Held note 45 belongs to E; held 50 to A; 55 to D; 60 to G. Outside that range the second note is a new note on another string (L or R). The window is the same for first-note velocities 20 to 127 (`grid_ls_reg_vel`, vs 30 and 60). Confidence: medium; the edges are accurate to one semitone and I have not tested a second velocity other than 20 and 30 across the whole range.

SWAM parameters (`render.py --param INDEX=VALUE`, `grid_ls_params` and `grid_ls_adv`, each against the default render of the same grid). Indices are from the plug-in's parameter list; the parameter names were not read here.

| parameter | value | effect |
|---|---|---|
| 81 | 0.0 | no slides at all: every pair is a new pluck (+2, +4) or a 6 to 9 ms jump (-2) |
| 81 | 0.25 | slide time 0.82 of the default (+2, vs 1: 425 ms against 519) |
| 81 | 0.5 (default) | 519 ms (+2, vs 1), 338 at vs 5, 119 at vs 20 |
| 81 | 0.75 | 1.35 times the default (703 ms at vs 1) |
| 81 | 1.0 | 1.63 times the default (844 ms at vs 1), and +4 slides at vs 10 and up instead of layering |
| 95 | 0.0 and 1.0 | no difference on any measured pair |
| 96 | 0.0 | +4 at vs 40 slides (75 ms) where the default is R (72 ms); at vs 30 116 ms against 103 |
| 96 | 1.0 | same as 0.0 except 91 ms at vs 40 |
| 23 | 0.5 and 1.0 (same result) | the new note on another string layers (L, held note rings) where the default damps (R), at +6 to +9 |

So parameter 81 is the slide/legato control (off at zero, longer toward 1), and 23 controls whether a string change damps the held note. Confidence: parameter 81 high (4 values, the whole grid), 96 and 23 low (one grid each, differences on a few cells of the "wide" intervals, only two values tried). SWAM's own labels for these controls were not read.

### What was not measured

- Three keys held at once (a chord with a slide inside it) and the second-key-while-two-held case.
- Intervals larger than the E-string window other than 5 to 12 semitones at held notes 50, 52, 55.
- Held notes below 40 or above 66, and the very top of the G string.
- Second-velocity steps finer than 2 near the threshold other than at held note 52, and the held-velocity-127 row.
- The even/odd interval alternation between L and R above, and why 11 is silent.
- Held-note age above 4 s (at 6 s the note is gone and untrackable).
- Why a few soft keys on a chain or random pair pluck when the rule says slide (6 of 159 in the last test set; for example 60 to 63 at velocity 19 inside a chain plucked): state-dependent, not found.
- Soft wide intervals (|iv| 9 and over, velocity 25 to 51): jump or pluck; 2 of 5 plucked.
- The 25 to 60 ms near-simultaneous range, and the larger key-up gap tolerance of a young held note (0.34 s).
- The top of the G string (74 to 77).
- Other presets and play modes, pitch-bend and string-select controllers.
- The two-key release order when both are released within 5 ms.

### The owner's example (take a, about 15 s)

Take `corpus/takes/2026-11-12_s_take1_a.mid`, rendered `cache/takes/swam/2026-11-12_s_take1_a.wav`, plot `cache/refs/swam/legato/example_take_a_15s.png` (git-ignored). Events from 14.36 s to 15.9 s (note, on, off in seconds, velocity, release velocity):

| note | on | off | vel | release vel |
|---|---|---|---|---|
| 50 | 14.363 | 15.012 | 127 | 22 |
| 52 | 14.968 | 15.007 | 111 | 22 |
| 47 | 15.093 | 15.681 | 127 | 1 |
| 45 | 15.234 | 15.328 | 12 | 7 |
| 50 | 15.705 | 15.744 | 99 | 26 |
| 52 | 15.831 | 16.408 | 116 | 12 |

What SWAM's pitch does:

- 50 held at 127, then 52 at velocity 111 at 14.968 (overlap 44 ms, +2, vs 111, at held note 50): firm key, new pluck. The pitch reading jumps up past 52 (53.2 for a few ms, the burst) and settles at 52.0 about 80 ms later. No glide from 50. This is the section-1 "firm key above 52 plucks" rule.
- 47 at 15.093 comes 86 ms after the 52 was released and 81 ms after the 50 was released, so it is a new note (no legato); the pitch shows two odd frames (46.7, 49.1) around the onset and then 47.0.
- 45 at velocity 12 at 15.234 while 47 (velocity 127) is held: -2 at a very soft second key. This is a slide by the table (vs 12 at -2 takes about 190 ms). The pitch starts to fall at 15.24 and falls about linearly from 47.1 to 46.0 by 15.33 (about 11 semitones per second). The second key is released at 15.328, 94 ms after it went down, so the slide stops about halfway (46.0, never reaching 45). Then the pitch returns to 47.0 over about 200 ms (release velocity 7 is slow, as in section 3). The level stays continuous (-10.6 to -11.9 dB, no new attack).
- 50 at 15.705 (velocity 99), 24 ms after the 47 was released: a new note (gap of more than 5 ms), a pluck with burst and pitch scatter in the first 60 ms (44.7 to 51.8 on the tracker) before settling to 50.
- 52 at 15.831 (velocity 116), 87 ms after the 50 was released: a new pluck. The rendering shows 52 at 15.86 with a short initial wobble.

For the interpreter the take gives one slide (the 47 to 45 pair), truncated by the second key's release, and the rest are separate notes or firm plucks.

### Our synth against SWAM on the same grids

Rendered with a copy of `target/release/render` taken at 15:25 on 2026-11-12 (the synth was not rebuilt), the first grids with the first classifier (`legato_summary.py REF SYNTH`) and the four new grids with the guided tracker (`heldout/valmy.py`). Where it differs:

- Velocity threshold: the synth slides up to vs 30 and plucks from 40 (H = 52); SWAM slides up to 50 and plucks from 52 on every string. In `grid_ls_val_vel` the synth reads a jump (J) at vs 52 to 70 where SWAM plucks. Held velocity 20 never slides in the synth (all P); SWAM behaves the same for held velocity 20 to 127.
- Interval window: the synth slides from -2 to +7 (to -8 or -9 at high notes) regardless of the string, plucks at interval 8 and above and downward beyond -2. SWAM slides inside the string (E 40..51, A 49..56, D 54..61, G 59..74 or more), needs a soft key for |iv| 5 and over, and otherwise starts a note on another string. The synth's window is a fixed offset from the held note, not a string.
- Slide time: the synth gives 147 to 72 ms nearly independent of the interval; SWAM is 297 to 716 ms at vs 1 and 41 to 162 ms at vs 20 to 30 by interval. In `grid_ls_val_wide` the synth's slide is about 120 to 131 ms for every interval, SWAM's grows from about 0.35 s to 0.8 s and more. In `grid_ls_val_age2` the synth's slides are 0 to 24 ms jumps where SWAM slides 40 to 415 ms.
- Gap: the synth needs the held key to stay down 3 to 5 ms after the second key goes down; SWAM still slides with the held key up to 5 ms before. In `grid_ls_val_gap` at a gap of 1000 ms the synth plucks at overlaps of 0 and -5 ms where SWAM slides.
- Held-note age: the synth slides at all ages up to 1.2 s at vs 5 to 20 and plucks from 1.5 s (held 40) or 2.1 s (held 100); SWAM slides at every age tried up to 4 s. At iv +7 the synth slides at all ages where SWAM uses another string.
- Return after the second key's release: the synth returns in 8 to 19 ms for all release velocities and intervals; SWAM takes 40 to 47 ms up at the default and 100 to 115 ms at release velocity 20 or 127. Down: SWAM 9 to 16 ms at the default, 110 to 119 ms at 20.
- Chains and trills: same slide-or-new choice for soft and firm chains, but the synth slides every soft note in about 100 ms regardless of interval, slides wide leaps (+7) instead of starting a new note, and its trills at period 200 and 350 ms give about 100 ms slides against 106 to 166 ms in SWAM.
- Pedal: no difference.

### Checks of the rule

The first rule (age limit, per-string velocity limits, |iv| cap) was tested on random overlapping pairs and chains (seeded generator `tools/swam/heldout/gen.py`; predictions written to a file before rendering; scored by `score.py` against the guided tracker). Its failures traced to the three errors listed in the correction note, which came from the first classifier (I did not keep a single overall score for it). The rule below was refitted on the first two held-out sets, so those two are no longer independent (93.9 and 86.5 percent lenient). Set 3 (159 pairs, seed 20261114, predictions frozen before rendering, rule not changed afterwards) scores 90.6 percent of overlap decisions right with lenient scoring and 86.8 percent strict; 91.1 percent lenient if the one unclassifiable pair is left out. Slide time: median error 7.8 percent, 79 percent within 25 percent, p90 33.5 percent, max 56 percent (n = 58 slides). The 15 wrong cases (lenient) by predicted against observed: 7 predicted slide or jump that plucked, 3 predicted new note that slid or jumped, 2 predicted slide that read as another string, 1 unclassifiable, and 2 abrupt switches whose duration disagreed with the predicted time.

Scoring definitions. Strict: a predicted slide must observe S or J, a predicted new note must observe P, L, R or a soft new note, a predicted JUMP must observe J. Lenient additionally accepts an abrupt switch with no attack and no measurable glide (class JR, which could be a jump or a soft new note) for any prediction whose time is under 60 ms, and accepts slide versus jump when the observed time is 30 to 50 ms. That leniency is mine and flatters the numbers by about 4 points (86.8 against 90.6 on set 3). On the takes (in-sample, the rule was tuned there) the rule gets 88.1 percent lenient, 95.2 percent without the 12 unclassifiable cases.

### Proposed interpreter rule (what to implement)

```
# inputs: held note H (pitch ph, down at t0, velocity vh), second note S (pitch ps, velocity vs,
#         down at t1), whether H is still down at t1 (or went up at most 6 ms before t1)
# vs, vh are MIDI velocities 1..127; times in seconds; pitches written semitones (SWAM: 40 = E1 - 12).

STRINGS = {"E": (40, 51), "A": (49, 56), "D": (54, 61), "G": (59, 78)}   # slide windows
def string_of(p):    return "E" if p < 50 else "A" if p < 55 else "D" if p < 60 else "G"

LEGATO_GRACE = 0.006    # H up at most 6 ms before S down still counts as overlapping
NEAR_SIMULT  = 0.040    # H younger than this when S arrives: new pluck (take pairs, 12 of 12)
VEL_LIMIT    = 51       # vs above this is a new pluck; every string, held velocity does not matter
WIDE_IV, WIDE_VS = 5, 24   # in-window |iv| >= 5 slides only if vs <= 24, else JUMP
JUMP_T = 0.045; T_FLOOR = 0.045
# no held-note age limit (measured to 4 s)

def choose(ph, vh, ps, vs, overlap, age):
    iv = ps - ph
    if not overlap or age < NEAR_SIMULT:  return PLUCK
    lo, hi = STRINGS[string_of(ph)]
    if not (lo <= ps <= hi):
        if vs > VEL_LIMIT:  return PLUCK
        return NEW_NOTE_OTHER_STRING        # LAYER (held rings) or REPLACE (held damped): both a new
                                            # soft note for the interpreter; the L/R split is uncertain
    if vs > VEL_LIMIT:  return PLUCK
    if abs(iv) >= WIDE_IV and vs > WIDE_VS:  return JUMP     # pitch step in about 45 ms, no attack
    return SLIDE

# slide time, seconds
G   = {1: .66, 2: 1.0, 3: 1.22, 4: 1.40, 5: 1.55, 6: 1.60, 7: 1.67, 8: 1.76}   # beyond 8: 1.76 + 0.05*(n-8)
T2  = interp over log(vs) of {1: .534, 5: .347, 10: .228, 20: .113, 30: .072, 45: .047}
T   = max(T2(vs) * G[|iv|] * (0.93 if iv < 0 else 1.0), 0.045)
START_DELAY = 0.0                                      # 10-25 ms, no delay modelled
SHAPE = linear in semitones from ph to ps over T
LEVEL = no new attack: H's decay continues; do not scale by vs
# when S goes up before the slide has finished: stop, return to ph over the release time
RETURN = from the second key's release: 0.045 s (up) / 0.012 s (down) at release velocity 64,
         0.11 s at release velocity 20 (both directions), 0.11 s up and 0.012 s down at 127
```

The pseudocode is `tools/swam/heldout/rule.py` verbatim in its constants. The weakest parts: WIDE_VS and the JUMP-versus-pluck choice for wide soft-to-medium keys, the near-simultaneous 40 ms, the G top (74 to 78), the gap tolerance of young held notes, and long slides for wide soft intervals (still moving after 1.4 s, so truncated by the held time). Everything above is for SWAM at default settings with parameter 81 at 0.5; if the preset has 81 at another value the slide times scale as in section 6.
