# SWAM pizzicato controls: what they change, measured from outside

Question: what are SWAM Double Bass's own pizzicato buzz, attack noise and brightness made of?
This note answers it from renders only. SWAM is a black box here. No SWAM audio is committed:
all renders are under `cache/swamprobe/` (git-ignored). Tools: `tools/refgap/` (it reuses
`tools/attack/` onset code). Plots: `cache/swamprobe/plots/`. Audition:
`cache/listen/take1/interference/index.html`.

## Summary

- **The buzz control is "Pizzicato Fingerboard Interference"** (raw parameter 104). Its default
  is 0.6 as the plugin shows it, which is 0.8 of the normalised range (a render at 0.8 is
  identical to the default render to the last bit). The shown value at the top of the range was
  not read; the normalised maximum is 1.0.
- **What it resembles physically: a nonlinear string-against-fingerboard contact.** It adds no
  noise. Everything it changes sits on the note's own partials (under 0.1 % of the change
  energy is off the harmonics below 2 kHz). It makes the partials trade energy over 0.1-0.5 s,
  so single partials dip by 10-30 dB and come back. It also lowers the early pitch offset of
  hard notes (partial 2 by 6-22 cents; see the estimator note below), makes partials 5-12 die
  faster on soft and medium notes, and makes them hold their level on hard notes.
- **It is amplitude-gated.** On the open low E (key 40) it does nothing up to velocity 66, and
  switches on between 67 and 68 (the change goes from -121 dB to -53 dB re the signal). On every
  other key tried (42, 45, 46, 47, 50, 52, 55, 61) it is present from the softest notes tried
  (velocity 10 to 30), and grows smoothly with velocity.
- **The buzz is not a noise layer, it is a slow timbre wobble on partials.** At 0 the wobble is
  gone: partial ripple on hard notes falls from 1.4-2.4 dB rms to 0.5-0.7 dB (keys 46, 52, 61 at
  velocity 120). It is deterministic: six repeated plucks agree to 0.15 dB in ripple. Whether this
  is the owner's "buzz" is not checked. That needs an ear, and the audition is built for it.
- **On the open E at moderate velocity the control does little at 75 and something at 90.**
  At velocity 75 the waveform differs by -35 dB re the signal: little. At velocity 90 it differs by
  -12 to -14 dB at 20-150 ms and -9 to -12 dB at 150-1500 ms, so it is not nothing. What it
  changes is on single partials: partial 11 moves by +9 dB, partial 4 by +3 to +4 dB, and
  partials 7 and 10 by -3 to -5 dB (two renders; a stricter run on partials within 40 dB of the
  peak gave up to 10 dB). Early pitch moves by 4-7 cents (0 to -4 by the band-pass median, 0 to -7 by the heterodyne one). There is no
  ripple (0.0 dB rms, below 0.1). So this control cannot make a wobble on the open E at velocity
  90, but it does change some partial levels by several dB. Whether that is the buzz the owner
  hears on the open E is not checked and needs an ear.
- **Other nonlinear parts of SWAM's attack, none of them tied to this control:**
  1. The 3-10 kHz attack burst steps up by 10 dB between velocity 112 and 115 (key 52:
     -51.7 to -41.5 dBFS) while the body level moves 0.5 dB. Below 112 it follows the level (within
     3 dB re the 100-200 ms level). This is a switch, not a filter.
  2. The early pitch offset grows with velocity (key 52 with interference 0, partial 2: 9 cents
     at velocity 30, 43 at 127; partials 3 and 4 rise by 18 and 27 cents over the same range).
     The growth holds for every partial 2-4 on key 52, and on key 40 above velocity 60. The absolute cents differ by up to
     25 cents between partials, so single-number offsets depend on the estimator. That growth is
     tension-modulation-like, and a static filter cannot make it.
  3. Early decay of partials 5-12 depends on amplitude (key 52, interference 0: -74 dB/s at
     velocity 10, -31 at 90, -54 at 127).
- **Slow beating on key 49 has two parts, and only one of them depends on interference.**
  (a) Partials 6-8 (415-550 Hz) have a second line 5-6 Hz above them, 3-16 dB lower, that gives
  3-7 dB ripple at about 6 Hz. It is there at every velocity from 30 to 127, with Open Strings
  and String Resonance at 0, and with interference at 0. Those partials sit 10-21 dB below
  partials 1-2 at 100-200 ms at velocity 120. (b) Partial 2 (138 Hz) has a slow 0.5-4 Hz
  level wobble that grows with velocity at the default: 0.1 dB rms at velocity 30, 0.5 at 60,
  1.1 at 90, then 2.1 / 2.1 / 2.0 at 110 / 120 / 127. With interference at 0 it is 0.1-0.4 dB at
  every velocity. With String Resonance and Open Strings at 0 (interference at the default) it
  stays at 2.1 dB at velocity 120, so it is not from open strings. This is the part that is
  interference-driven and high-velocity-specific. Partials 3 and 4 move the same way only
  partly (see the key 49 subsection of section 3). Which of (a) and (b) the owner hears is not checked.
- **Bloom** does not depend on the interference control, Open Strings or String Resonance
  (changes of 0.5 dB or less). It does change with the **Instrument** (body model) setting:
  -1.0 to -2.6 dB, and the broadband peak moves 4-20 ms earlier.

Not checked: anything by ear; legato, chords or repeated notes; other bass models in the
Instrument list beyond one setting; the owner's own preset (these are the factory defaults);
bowed modes; whether SWAM's behaviour matches a real bass. SWAM is one product's design.

## Method

- `tools/refgap/` renders MIDI files through `tools/swam/render.py` (reverb and early
  reflections off, pizzicato, one note every 3.5-4 s, each held 2.0 s so the previous note's
  damping is finished). Many notes go in one render. Parameters are set with `--set INDEX=VALUE`
  (normalised 0..1). Written key 40 is E1 at 41.2 Hz (SWAM sounds an octave below the MIDI note).
- Analysis is per note on a mono mix. Partials 1-12 are tracked with a heterodyne
  (`attack.onsetm`), pitch from the instantaneous frequency of partials 2-4, the 3-10 kHz band
  with a zero-phase band-pass. "Ripple" is the rms (dB) of a partial's 0.08-0.9 s level about its
  own smooth trend, median over partials 2-10 within 45 dB of the strongest.
- Two things were checked first. Rendering the same MIDI twice with the same settings gives
  identical audio. Between different settings, the 3-10 kHz first-5-ms level is identical, so the
  random noise of each pluck does not depend on the interference value.
- One bug fixed on the way: with a 3.0 s hold the next note started while the previous note's
  damping tail was still audible, which put the onset detector on the old note. Hold is 2.0 s.

## 1. Fingerboard interference

Parameter list: 119 parameters. Those that exist for pizzicato are in section 3.

### What it adds

Plots: `interference_partials.png`, `interference_control.png`.

- **Onset:** the change is not a click at the onset. The difference (default minus 0) in the
  first 5 ms is -62 dB or lower re the signal on all 12 notes, and -110 dB or lower on 7 of the
  12 (keys 40, 46 and 52 at velocity 75 and 120). Soft notes and key 61 are the weak end: -62 to
  -66 dB on key 46 at velocity 30, -63 to -88 dB on key 61 at velocity 120 (the value depends on
  the onset rule: first sample above -60 dB re peak, or the onset detector). A separate render of
  key 46 at velocity 120 gave -87 dB. So the first 5 ms are very close to unchanged but not
  bit-identical; the 3-10 kHz first-5-ms level is identical. It first shows at 5-20 ms and keeps growing, and by
  150-500 ms it is as loud as the signal on hard notes (-17 to +5 dB re signal on keys 46-61
  at velocity 120). It is the partials moving, not a layer added.
- **Harmonic or noise:** harmonic. Under 0.1 % of the change energy below 2 kHz lies more than
  10 % of f0 from a partial. Spectra of the same note at 0, default and max
  overlay each other line for line: no new lines, no sidebands, no broadband floor. The 3-10 kHz
  attack burst is unchanged.
- **What changes on the partials:** energy moves between them over 0.1-0.5 s (see the plot:
  partial 2 dips by 8 dB at 0.1 s on key 52 while partial 3 rises; on key 46 partial 3 falls
  while partial 2 rises). With the control at 0 the envelopes decay smoothly.
- **Decay of partials:** late partial 5-12 levels (0.5-0.7 s) change by -1.5 to -10 dB on most
  notes (default against 0). In the first 250 ms the slope of partials 5-12 goes from about -50
  to -82 dB/s (soft and medium notes, a faster decay) and from -51 to -15 dB/s, -63 to -41, -34
  to -15 on hard notes (the upper partials hold up: a brighter start). Key 61 v120 is the one
  note where late partials 5-12 rise (+6 dB).
- **Pitch track:** early pitch offset (20-100 ms against 0.8-1.2 s). The single number depends on
  the estimator and on which partials are used, so read the per-partial table first. By
  partial, interference on (default against 0) lowers the offset of partial 2 on every hard note
  tried (by 6 to 22 cents); partials 3 and 4 move either way.

  | note | partial 2: 0 / def / max | partial 3: 0 / def / max | partial 4: 0 / def / max | median of 2-4, band-pass 0 / def / max | median of 2-4, heterodyne 0 / def / max |
  |---|---|---|---|---|---|
  | 40 v120 | 34 / 28 / 28 | 14 / -9 / -12 | -4 / -1 / -2 | 13 / 1 / 0 | 13 / -1 / -2 |
  | 46 v120 | 39 / 23 / 19 | -38 / 11 / 7 | 2 / 13 / 6 | 2 / 15 / 10 | 3 / 15 / 7 |
  | 49 v120 | 34 / 13 / -6 | 5 / 18 / 16 | 46 / 12 / 8 | 25 / 12 / 4 | 30 / 20 / 15 |
  | 52 v120 | 40 / 29 / 14 | 13 / 27 / 27 | 15 / 10 / -9 | 27 / 21 / 11 | 26 / 29 / 15 |

  Only two summary statements survive both estimators: key 40 v120 (partials 1-3 lowered; median
  13 to about 0) and the max setting on key 52 (median 27 to 11 or 15). The default on key 52
  v120 is not robust: the band-pass median goes 27 to 21, the heterodyne median goes 26 to 29,
  because the median switches between partials 2 and 3. Key 46 v120 partial 3 swings from -38 to
  +11 cents, which is the median flipping, not a pitch change of the whole note. Key 49 v120
  is mixed by partial (partial 2 lowered, partials 3-4 raised in the heterodyne reading). The
  12-note table below uses the band-pass median and carries this caveat. The offset does not move
  below velocity 90 on key 40; on stopped keys it is present at every velocity (section 2).
- **Deterministic or random:** deterministic. Same render: identical. Six repeated plucks in
  one render: first 4 ms correlate 0.55-0.81 (the random noise burst), 100-600 ms correlate
  0.90-0.98, and the ripple and pitch of the interference effect repeat to within 0.15 dB and 1-3 cents.
- **Bloom:** unchanged below velocity 120 (bloom 30-50 ms re 4-12 ms differs by 0.2 dB or less;
  broadband peak time identical). At velocity 120 it moves 0.4-1.2 dB and the peak time by up
  to 15 ms, the same as the other hard-note changes.

All 12 notes (difference of default against 0 is re the signal of the 0 render; the pitch
column is the band-pass median of partials 2-4 and is estimator-dependent, see above):

| key | vel | diff 20-150 ms (dB) | diff 150-500 ms (dB) | pitch 0 / def / max (cents) | slope 5-12 0 / def / max (dB/s) | ripple 0 / def / max (dB) |
|---|---|---|---|---|---|---|
| 40 | 30 | -110 | -112 | -4 / -4 / -4 | -17 / -17 / -17 | 0.0 / 0.0 / 0.0 |
| 40 | 75 | -37 | -35 | -4 / -5 / -5 | -15 / -15 / -15 | 0.0 / 0.0 / 0.0 |
| 40 | 120 | -12 | 2 | 13 / 1 / 0 | -23 / -12 / -13 | 0.1 / 0.0 / 0.1 |
| 46 | 30 | -29 | -14 | -6 / -6 / -6 | -61 / -72 / -75 | 0.3 / 0.7 / 0.8 |
| 46 | 75 | -13 | -0 | 2 / 1 / -1 | -49 / -83 / -78 | 0.3 / 0.5 / 0.4 |
| 46 | 120 | -4 | 4 | 2 / 15 / 10 | -63 / -41 / -35 | 0.6 / 1.4 / 2.2 |
| 52 | 30 | -34 | -17 | 4 / 4 / 3 | -64 / -82 / -85 | 0.3 / 0.6 / 0.6 |
| 52 | 75 | -19 | -4 | 11 / 10 / 9 | -34 / -67 / -53 | 0.2 / 0.7 / 2.2 |
| 52 | 120 | -11 | 5 | 27 / 21 / 11 | -51 / -15 / 22 | 0.5 / 2.4 / 2.1 |
| 61 | 30 | -27 | -15 | 5 / 4 / 4 | -50 / -75 / -77 | 1.9 / 1.6 / 1.5 |
| 61 | 75 | -13 | -0 | 19 / 14 / 17 | -35 / -82 / 1 | 0.6 / 0.6 / 1.4 |
| 61 | 120 | -5 | 1 | 41 / 38 / 44 | -34 / -15 / -18 | 0.7 / 2.4 / 2.1 |

Against the control value (normalised, default 0.8, steps of 0.1): the effect is not a smooth
blend. Pitch is the band-pass median of partials 2-4 (estimator-dependent). These renders are
separate from the 12-note table, so the same note can differ by 1-2 cents or dB (key 46 v120 at
0 / default / max: 3 / 16 / 12 here, 2 / 15 / 10 there).

| note | value | 0 | 0.1 | 0.2 | 0.3 | 0.4 | 0.5 | 0.6 | 0.7 | 0.8 (default) | 0.9 | 1.0 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 52_90 | pitch (cents) | 13 | 13 | 13 | 13 | 12 | 11 | 12 | 12 | 11 | 10 | 11 |
| 52_90 | slope 5-12 (dB/s) | -33 | -32 | -32 | -34 | -39 | -70 | -68 | -61 | -52 | -40 | -29 |
| 52_90 | ripple (dB) | 0.2 | 0.2 | 0.2 | 0.3 | 0.4 | 0.6 | 0.6 | 1.2 | 1.7 | 1.6 | 1.9 |
| 49_120 | pitch (cents) | 25 | 25 | 25 | 25 | 25 | 22 | 21 | 18 | 12 | 7 | 4 |
| 49_120 | slope 5-12 (dB/s) | -64 | -65 | -66 | -67 | -70 | -80 | -55 | -38 | -21 | -19 | -20 |
| 49_120 | ripple (dB) | 0.6 | 1.3 | 1.3 | 1.4 | 1.3 | 1.0 | 1.0 | 1.0 | 1.4 | 1.8 | 1.4 |
| 46_120 | pitch (cents) | 3 | 4 | 13 | 21 | 21 | 21 | 19 | 17 | 16 | 13 | 12 |
| 46_120 | slope 5-12 (dB/s) | -65 | -61 | -56 | -54 | -53 | -67 | -71 | -56 | -38 | -29 | -33 |
| 46_120 | ripple (dB) | 0.5 | 0.5 | 0.9 | 0.4 | 0.5 | 0.4 | 0.6 | 0.7 | 1.5 | 1.7 | 2.0 |
| 40_90 | pitch (cents) | -0 | -1 | -1 | -2 | -2 | -3 | -3 | -4 | -4 | -4 | -4 |
| 40_90 | slope 5-12 (dB/s) | -16 | -15 | -15 | -14 | -14 | -14 | -14 | -14 | -14 | -14 | -14 |
| 40_90 | ripple (dB) | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |

On key 52 v90 the slope of partials 5-12 drops from -34 to -70 dB/s between 0.3 and 0.5 and
comes back to -29 at 1.0. On key 49 v120 the pitch offset falls from 25 to 4 cents only above
0.4. On key 46 v120 the band-pass pitch offset jumps from 4 to 21 cents between 0.1 and 0.3
(13 at 0.2). That jump is partial 3 flipping from -29 to +16 cents between 0.2 and 0.3 while
partial 2 barely moves (39 to 38), so it is the median changing partial, not the whole note
moving. The effect is not monotonic in the setting, but it is monotonic in time and amplitude for
a given setting.

### Threshold behaviour

Plot: `interference_control.png`, bottom row.

Open E (key 40), default minus interference 0, difference re signal at 150-500 ms:

| vel | 60 | 61 | 62 | 63 | 64 | 65 | 66 | 67 | 68 | 69 | 70 | 71 | 72 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| dB | -121 | -121 | -123 | -121 | -121 | -121 | -122 | -107 | -53 | -56 | -39 | -51 | -43 |

| key | vel 30 | 50 | 70 | 90 | 110 |
|---|---|---|---|---|---|
| 40 | -112 | -119 | -40 | -12 | -3 |
| 42 | -16 | -8 | -4 | -1 | 1 |
| 45 | -10 | -2 | 2 | 4 | 5 |
| 47 | -15 | -7 | -1 | 2 | 3 |
| 50 | -17 | -9 | -4 | -1 | 1 |
| 55 | -18 | -10 | -5 | -1 | 1 |

The open E is hard-gated: nothing for velocity 60-66, then a step of about 70 dB at 67-68. The
size of the change then wanders by 10-15 dB between neighbouring velocities (-39 at 70, -51 at
71). Every other key tried, including the open A (key 45), shows the effect from velocity 30
at least, growing by about 10 dB per 20 velocity steps. Key 52 shows it at velocity 10 (-25 dB re
signal at 500-1500 ms). This looks like a gap that opens only for the biggest swing on the lowest
string, and almost no gap near a finger. It is a guess from the outside.

Repeats within one render (6 plucks of key 52 and of key 40, velocity 120):

| setting | key | first 4 ms corr, mean (min) | 100-600 ms corr, mean (min) | ripple range (dB) | pitch range (cents) | partial 5 at 0.5-0.7 s range (dB) |
|---|---|---|---|---|---|---|
| 0 | 52 | 0.77 (0.55) | 0.97 (0.90) | 0.53-0.58 | 26.5-28.1 | -45.04--44.87 |
| 0 | 40 | 0.81 (0.71) | 0.96 (0.90) | 0.07-0.09 | 13.4-16.7 | -27.84--26.76 |
| default | 52 | 0.77 (0.55) | 0.97 (0.92) | 2.44-2.73 | 20.5-22.0 | -49.10--48.67 |
| default | 40 | 0.81 (0.71) | 0.98 (0.93) | 0.05-0.06 | 1.1-3.3 | -24.33--24.09 |
| max | 52 | 0.80 (0.64) | 0.97 (0.91) | 1.94-2.17 | 9.2-12.3 | -40.55--40.40 |
| max | 40 | 0.80 (0.65) | 0.98 (0.93) | 0.05-0.07 | 0.6-2.3 | -24.85--24.43 |

### Is the buzz there at the default, and does it vanish at 0?

- **Present at default:** on stopped notes at any velocity, and on the open E from velocity 68.
  Partial ripple at velocity 120: 1.4 dB (key 46), 2.4 (key 52), 2.4 (key 61), against
  0.6, 0.5, 0.7 at 0.
- **Gone at 0:** the ripple, the upper-partial hold on hard notes and the pitch change go. A
  smooth decay of partials is left.
- **Not gone at 0:** the 6 Hz doublet on partials 6-8 of key 49 and the ripple of key 61
  at velocity 30 (1.9 dB at 0, 1.6 at default). Those come from elsewhere in SWAM. The slow
  0.5-4 Hz wobble of key 49 partial 2 does go at 0 (2.1 dB to 0.3).

## 2. Amplitude sweep at fixed pitch

Keys 40 and 52, velocity 10-127, default settings. Plot: `velocity_sweep.png`. A linear model
(same sound, scaled) would have a constant spectrum, constant pitch and constant decay. It does
not, in these ways.

Level follows velocity as in `swam-measurements.md` (key 52: 29 dB from velocity 10 to 127).

Key 40:

| vel | level 100-200 ms (dBFS) | 3-10 kHz 0-5 ms (dBFS) | same re level (dB) | pitch def / int0 (cents) | slope 5-12 def / int0 (dB/s) | 5-12 vs 1-4 at 20-40 ms (dB) |
|---|---|---|---|---|---|---|
| 10 | -48.0 | -87.8 | -39.8 | -4.5 / -4.5 | -16 / -16 | -3.9 |
| 20 | -40.9 | -79.4 | -38.5 | -4.5 / -4.5 | -17 / -17 | -4.2 |
| 30 | -35.3 | -74.1 | -38.8 | -4.5 / -4.5 | -16 / -16 | -4.2 |
| 40 | -31.1 | -69.3 | -38.2 | -4.5 / -4.5 | -16 / -16 | -4.1 |
| 50 | -27.7 | -66.8 | -39.0 | -4.6 / -4.6 | -16 / -16 | -4.0 |
| 60 | -25.0 | -62.8 | -37.8 | -4.6 / -4.6 | -15 / -15 | -4.0 |
| 70 | -22.8 | -58.5 | -35.6 | -4.6 / -4.5 | -15 / -15 | -3.9 |
| 80 | -21.0 | -57.3 | -36.2 | -4.6 / -4.3 | -14 / -15 | -3.8 |
| 90 | -19.3 | -56.4 | -37.1 | -3.8 / -1.4 | -14 / -15 | -3.9 |
| 100 | -17.8 | -54.6 | -36.8 | -3.2 / 1.1 | -13 / -15 | -4.0 |
| 115 | -14.7 | -40.9 | -26.1 | -0.6 / 9.4 | -12 / -19 | -4.2 |
| 127 | -13.3 | -40.7 | -27.4 | 3.2 / 17.2 | -12 / -25 | -4.5 |

Key 52:

| vel | level 100-200 ms (dBFS) | 3-10 kHz 0-5 ms (dBFS) | same re level (dB) | pitch def / int0 (cents) | slope 5-12 def / int0 (dB/s) | 5-12 vs 1-4 at 20-40 ms (dB) |
|---|---|---|---|---|---|---|
| 10 | -44.0 | -87.2 | -43.2 | 6.3 / 6.4 | -79 / -74 | -15.9 |
| 20 | -36.9 | -79.6 | -42.7 | 4.7 / 4.8 | -79 / -70 | -15.5 |
| 30 | -31.6 | -73.0 | -41.4 | 2.6 / 3.0 | -83 / -64 | -15.9 |
| 40 | -27.4 | -69.6 | -42.3 | 5.4 / 7.1 | -86 / -57 | -16.0 |
| 50 | -24.3 | -66.9 | -42.6 | 5.9 / 6.0 | -86 / -50 | -16.4 |
| 60 | -21.7 | -63.0 | -41.3 | 6.5 / 7.4 | -81 / -42 | -16.8 |
| 70 | -20.0 | -59.7 | -39.7 | 7.9 / 9.1 | -70 / -36 | -17.3 |
| 80 | -18.6 | -57.8 | -39.1 | 10.1 / 12.0 | -66 / -35 | -17.4 |
| 90 | -17.6 | -56.8 | -39.2 | 11.9 / 14.4 | -52 / -31 | -18.4 |
| 100 | -16.8 | -53.7 | -36.9 | 14.6 / 18.1 | -43 / -34 | -18.2 |
| 115 | -15.8 | -43.0 | -27.3 | 19.1 / 23.6 | -21 / -48 | -19.1 |
| 127 | -14.6 | -39.6 | -24.9 | 21.0 / 30.2 | 0 / -54 | -20.3 |

**Per-partial level against velocity** (a linear model gives 0 everywhere):

Key 40, partial level at 20-40 ms re velocity 127, minus the change of the total (dB; blank = under -75 dB):

| vel | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 10 |  | 1 | 4 | -1 | 1 | -4 |  | -1 | -4 | -1 | -2 | 3 |
| 30 | -15 | 0 | 4 | -1 | 1 | -4 | -2 | -1 | -4 | -0 | -3 | 3 |
| 60 | -9 | 0 | 4 | -1 | 1 | -3 | -1 | -0 | -3 | 0 | -2 | 3 |
| 90 | -5 | 0 | 3 | -1 | 1 | -2 | -1 | 0 | -1 | 1 | -2 | 2 |
| 100 | -3 | 0 | 2 | -1 | 1 | -1 | -0 | 0 | -1 | 1 | -2 | 2 |
| 115 | -1 | 0 | 1 | -0 | 0 | -0 | 0 | 1 | 0 | 1 | 0 | 2 |

Key 52, partial level at 20-40 ms re velocity 127, minus the change of the total (dB; blank = under -75 dB):

| vel | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 10 | -1 | 0 | -1 | 3 | 9 | 0 | 10 |  |  |  |  |  |
| 30 | -1 | 0 | -1 | 3 | 10 | 1 | 10 | -5 | -1 | -2 |  | 3 |
| 60 | -1 | 0 | -1 | 3 | 9 | 1 | 8 | -9 | -5 | -13 | -11 | 3 |
| 90 | -0 | 0 | -1 | 2 | 6 | 1 | 5 | -7 | -6 | -2 | -6 | 4 |
| 100 | -0 | 0 | -1 | 1 | 6 | 1 | 5 | -5 | -5 | -0 | -2 | 2 |
| 115 | -0 | 0 | -0 | 1 | 3 | 1 | 2 | -1 | -2 | 1 | 0 | 2 |

- Key 40: from velocity 10 to 80 every partial 2-12 keeps its place within about 1 dB of
  constant (the table rows are nearly identical down the columns), so the shape is fixed and
  the sound scales linearly. Partial 1 (41 Hz) is the exception: it is 15 dB lower re the total at
  velocity 30 than at 127. The shape changes only above velocity 90 (partial 3 falls from +4 to
  +1 dB, partial 6 from -4 to 0). So key 40 is linear below about 90 and nonlinear above.
- Key 52: partials 5 and 7 are 9-10 dB higher, and partials 8-11 are 5-13 dB lower, re the total
  at velocity 10-60 than at 127. This is **not** a smooth tilt. A linear fit of each partial's dB
  against the sum-of-partials dB across the 12 velocities (20-40 ms) gives slopes of 1.04 (partial
  8), 0.94 (9), 1.06 (10) and 2.1 (11); slope 1 is linear scaling. The residuals about the fit
  reach 8.1 dB for partial 10, 4.9 for 8, 4.7 for 5. With interference at 0 the pattern is
  similar (slopes 1.6, 1.0, 0.9, 2.3; residual up to 9.6 dB on partial 10), so it is not made by
  the interference. Partial level against velocity here is irregular, partial by partial.
  The direction of the overall brightness depends on the time window. The ratio of partials 5-12
  to 1-4 falls with velocity at 20-40 ms (-15.9 dB at velocity 10 to -20.3 at 127; -15.8 to -17.8
  at interference 0). At 100-200 ms it rises (-24.3 dB at velocity 10, -25.1 at 60, -19.0 at 127;
  at interference 0, -23.9 to -18.5, with its low point -18.1 at velocity 100). So hard notes
  start relatively darker and become brighter later, and the second half is the interference
  effect of section 1 (hold of upper partials) plus a level-dependent part.
- **Spectral centroid** (20 ms windows) sits at 160-175 Hz for key 40 and 150-165 Hz for key 52 in
  the first 50 ms whatever the velocity. That is too low-weighted to show the change; the
  partial ratio above is the better brightness number.
- **Initial pitch offset:** the table columns above use the band-pass median of partials 2-4.
  Key 52 (interference 0): 6 cents at velocity 10, 3 at 30, 9 at 70, 18 at 100, 30 at 127.
  Per partial (heterodyne estimator, interference 0, velocity 10 / 60 / 127): partial 2 11 / 17 /
  43 cents, partial 3 14 / 21 / 29, partial 4 -7 / -3 / 18. So every partial rises with velocity
  (by 15-32 cents from 10 to 127), but the level differs by partial, and the growth is not a clean
  square law: partial 3 flattens above velocity 90. The rise is steep above about velocity 60.
  Key 40 (interference 0): partial 2 16 / 18 / 39, partial 3 -6 / -6 / 17, partial 4 -9 / -9 / -2;
  flat up to velocity 60-80, then rising. This is the signature of tension modulation (pitch up
  with amplitude); a static filter cannot move pitch. With interference on (default) at velocity
  127: key 52 partial 2 43 to 30 and partial 4 18 to 4, but partial 3 29 to 42; key 40 partial 2
  39 to 32, partial 3 17 to -11. So the interference lowers the offset of partial 2 (by 7-13 cents
  here) and moves the others either way. "The interference removes 9 and 14 cents" in the
  band-pass median (key 52: 30 to 21; key 40: 17 to 3) is true only of that estimator.
- **Partials 5-12 early slope** (60-250 ms): key 40 about -15 dB/s at all velocities up to 100
  (then -12). Key 52 (default): -79 dB/s at velocity 10-30, -86 at 40-50, -52 at 90,
  -21 at 115, +0.5 at 127 (the upper partials rise over 60-250 ms). With interference at 0:
  -74 to -31 (velocity 90) then back to -54 at 127. The decay rate of the upper partials depends on
  amplitude, and the interference control decides which way.
- **3-10 kHz first 5 ms:** a clean step. Fine sweep on key 52:

| vel | 100 | 103 | 106 | 109 | 112 | 115 | 118 | 121 | 124 | 127 |
|---|---|---|---|---|---|---|---|---|---|---|
| 3-10 kHz 0-5 ms (dBFS) | -52.7 | -54.2 | -53.2 | -52.2 | -51.7 | -41.5 | -41.1 | -41.2 | -42.7 | -40.8 |
| level 100-200 ms (dBFS) | -16.9 | -16.7 | -16.5 | -16.4 | -16.3 | -15.8 | -15.6 | -15.3 | -15.0 | -14.7 |

  The burst jumps by 10.2 dB between velocity 112 and 115 and then stays flat to 127. Below, it
  tracks the 100-200 ms level (re level -36 to -43 dB). On key 40 it jumps by 13.7 dB between
  100 and 115. The pre-onset floor is 20 dB or more below the burst down to velocity 10.
  The step is independent of the interference control (same values at 0, default and max).

**Which behaviours need a nonlinear mechanism, and which are a velocity-mapped filter**

| Behaviour | Verdict | Evidence |
|---|---|---|
| Level against velocity (about velocity^1.7) | velocity curve | `swam-measurements.md` |
| Attack burst level up to velocity 112 | linear (scales with level) | re level -36 to -43 dB, flat within about 3 dB |
| Attack burst step at velocity 112-115 | switch (a velocity-layer or threshold, not a filter) | +10 dB at 0.5 dB level change, both keys |
| Open-E partial shape up to velocity 80 | linear | rows constant within 1 dB |
| Per-partial levels of partials 5-11 on key 52 against velocity | cannot tell. Not a simple velocity-mapped filter (it would give a smooth, monotonic tilt) | slopes 0.74-2.1 against linear, residuals up to 8 dB, non-monotonic, same at interference 0. Looks like something per partial (layer interpolation or a resonance), not a tilt |
| Brightness against velocity (partials 5-12 vs 1-4) | cannot tell. Direction depends on the window | falls with velocity at 20-40 ms (-4.4 dB), rises at 100-200 ms (+5 dB); a filter alone would move both the same way |
| Early pitch offset | nonlinear (tension modulation) | every partial 2-4 rises 15-32 cents from velocity 10 to 127 on key 52; filter cannot move pitch. The cents value per note depends on the estimator |
| Early decay of partials 5-12 | nonlinear, amplitude-dependent | slope depends on velocity and flips sign with the interference setting |
| Interference partial exchange and its gate | nonlinear, thresholded | open E gate at velocity 67-68, harmonic-only change |
| Key 49 partial 2 slow wobble (0.5-4 Hz) | nonlinear, interference-driven | 0.1 dB rms at velocity 30, 2.1 at 110-127 at default; 0.1-0.4 at interference 0; unchanged with String Resonance and Open Strings at 0 |
| Partial 1 of the open E growing faster than the others | nonlinear (or body) | 15 dB across velocity 30-127 |

## 3. Other pizzicato controls

One control at a time, at 0 and at 1 (normalised), on five notes: key 49 v120, 52 v120, 40
v90, 61 v90, 55 v60. Each cell is the median change from the default (min to max over the
notes). Level is 100-200 ms. Decay is the change in how much the level falls from 0.1 s to
0.6 s (positive means slower decay). "5-12 vs 1-4" is the level of partials 5-12 against 1-4 at
20-40 ms. Plot: `controls_summary.png`.

| control (raw index) | value | level 100-200 ms | decay 0.1-0.6 s | 5-12 vs 1-4 | 3-10 kHz first 5 ms | pitch (cents) | bloom (dB) |
|---|---|---|---|---|---|---|---|
| Bow/Pizz Position (4) | 0 | -0.1 (-0.7 to +2.8) | +0.1 (-4.7 to +1.5) | +0.3 (-6.0 to +6.3) | +0.0 (-0.1 to +0.0) | +2.7 (-1.9 to +15.8) | -0.2 (-0.6 to +0.7) |
| Bow/Pizz Position (4) | 1 | +0.0 (-0.5 to +0.7) | -0.1 (-1.0 to +0.1) | -0.6 (-3.9 to +4.6) | -0.0 (-0.1 to +0.0) | +2.1 (-7.6 to +4.4) | -0.1 (-0.8 to +0.0) |
| Pizz/C.Legno Tone (28) | 0 | -0.7 (-1.6 to +0.1) | -0.5 (-0.7 to +0.2) | +7.2 (+2.1 to +7.5) | +0.5 (-1.3 to +2.9) | -0.3 (-3.0 to +5.5) | +0.0 (-0.0 to +1.8) |
| Pizz/C.Legno Tone (28) | 1 | -0.3 (-2.4 to +0.6) | +0.3 (-1.0 to +0.9) | -6.1 (-9.2 to -4.5) | -1.4 (-2.0 to +0.4) | +5.4 (-4.6 to +7.2) | +0.7 (-1.1 to +1.2) |
| String Resonance (34) | 0 | -1.2 (-2.7 to -0.8) | -8.2 (-10.7 to -3.4) | +0.1 (-0.1 to +0.2) | +0.0 (-0.0 to +0.0) | +0.0 (-10.4 to +3.0) | -0.2 (-0.5 to -0.1) |
| String Resonance (34) | 1 | +0.5 (+0.2 to +0.8) | +1.7 (+1.1 to +3.0) | -0.0 (-0.1 to +0.0) | +0.0 (-0.0 to +0.0) | +0.1 (-0.0 to +1.1) | +0.1 (+0.0 to +0.2) |
| Instrument (24) | 0 | +0.0 (+0.0 to +0.0) | +0.0 (-0.0 to -0.0) | +0.0 (+0.0 to +0.0) | +0.0 (+0.0 to +0.0) | +0.0 (+0.0 to +0.0) | +0.0 (+0.0 to +0.0) |
| Instrument (24) | 1 | +2.1 (+0.5 to +2.8) | +0.5 (-1.2 to +1.7) | -3.1 (-8.7 to -0.1) | -2.6 (-4.8 to -0.4) | -2.2 (-8.4 to +10.5) | -1.6 (-2.6 to -1.0) |
| Attack Control (82) | 0 | +0.0 (+0.0 to +0.0) | +0.0 (-0.0 to -0.0) | +0.0 (+0.0 to +0.0) | +0.0 (+0.0 to +0.0) | +0.0 (+0.0 to +0.0) | +0.0 (+0.0 to +0.0) |
| Attack Control (82) | 1 | +1.6 (-0.4 to +5.0) | -0.2 (-0.4 to +1.5) | -0.0 (-1.9 to +0.6) | +1.2 (-2.0 to +8.0) | +1.3 (-0.4 to +8.9) | +0.0 (-0.6 to +0.1) |
| Strings Model (94) | 0 | +0.0 (+0.0 to +0.0) | +0.0 (-0.0 to -0.0) | +0.0 (+0.0 to +0.0) | +0.0 (+0.0 to +0.0) | +0.0 (+0.0 to +0.0) | +0.0 (+0.0 to +0.0) |
| Strings Model (94) | 1 | -0.4 (-1.8 to +0.7) | -0.4 (-2.8 to +1.9) | +0.1 (-6.2 to +2.9) | +1.3 (-1.8 to +1.7) | +0.1 (-6.6 to +9.6) | -0.7 (-1.5 to -0.1) |
| Random Finger (100) | 0 | +0.0 (-0.1 to +0.0) | -0.0 (-0.0 to +0.0) | -0.0 (-0.3 to +0.2) | +0.0 (-0.0 to +1.1) | +0.1 (-1.3 to +1.4) | -0.0 (-0.0 to +0.0) |
| Random Finger (100) | 1 | -0.0 (-0.0 to +0.1) | +0.0 (-0.0 to +0.0) | -0.0 (-0.1 to +0.2) | +0.0 (-1.3 to +0.0) | -0.1 (-1.4 to +1.4) | -0.0 (-0.0 to +0.0) |
| Open Strings (35) | 0 | -0.0 (-0.0 to +0.0) | -0.0 (-0.1 to +0.0) | +0.0 (-0.1 to +0.1) | +0.0 (-0.0 to +0.0) | +0.1 (-0.4 to +0.1) | +0.0 (-0.0 to +0.0) |
| Open Strings (35) | 1 | +0.0 (-0.0 to +0.0) | +0.0 (-0.0 to +0.1) | +0.0 (-0.1 to +0.1) | +0.0 (-0.0 to +0.0) | -0.0 (-0.1 to +0.5) | -0.0 (-0.0 to +0.0) |

Parameters that changed nothing (all metrics identical to 0.1 dB and 0.1 cent at 0 and at 1) in
pizzicato: Bow Pressure (3), Bow Pressure Accent (5), Attack Ramp Speed (6), Bowing Sensitivity (9),
Rosin (26), Bow Noise (27), Random Bow Amount (99), Dynamic Transitions (101), Interactive Bow
Compensation (103), SW (114), BP Mix (115), F N (116), Swap Enabled (117). Instrument at 0,
Attack Control at 0 and Strings Model at 0 also equal the default (so those are the default
choices). Open Strings (35) changed nothing measurable either: at most 0.5 dB and 0.5 cent.

What the others do:

- **String Resonance (34):** the string and body ring-out. At 0 every partial decays faster
  (about 8 dB more over 0.1-0.6 s, range 3-11 dB); at 1 slower by 1.7 dB. It does not change the
  spectrum balance, the burst, the bloom (0.2 dB) or the pitch. It is a sustain control.
- **Pizz/C.Legno Tone (28):** a tilt of partials 5-12 against 1-4 at the attack (+7.2 dB at 0,
  -6.1 dB at 1, median). The burst moves 1.3-1.4 dB. Decay, level and bloom hardly move. It is
  the nearest to a brightness control for the pizzicato.
- **Bow/Pizz Position (4):** the pluck-position comb. The balance of partials moves by up to
  6 dB (some partials up, some down: a comb, not a tilt), key 40 v90 gains 16 cents of early
  pitch offset at 0. Level, decay and burst are unchanged.
- **Instrument (24):** at 1 a different bass model: level +2.1 dB, partials 5-12 against 1-4
  -3.1 dB, burst -2.6 dB, bloom -1.6 dB (range -2.6 to -1.0) and broadband peak 4-20 ms earlier.
  This is the only control that moves the bloom.
- **Attack Control (82):** at 1 soft notes get louder and brighter (key 55 v60: level +5.0 dB,
  burst +8.0 dB; loud notes under 2 dB). It remaps the velocity curve.
- **Strings Model (94):** at 1 little changes on the played note; the level of lines off the
  note's harmonics changes by about 4 dB and the bloom by -0.7 dB.
- **Random Finger (100):** pitch moves by up to 1.4 cents on single notes. Nothing else.

**Bloom and the body controls:** bloom (30-50 ms against 4-12 ms) is 0.2-3.9 dB at the default
and changes by under 0.8 dB with Interference, Open Strings, String Resonance, Pizz Tone and
Position; the Instrument model changes it by 1.0-2.6 dB. So the bloom lives in the body model,
not in the string-resonance or contact controls.

### Slow beating on key 49 (69 Hz)

Short answer: the slow beating is two things. The 6 Hz doublet on partials 6-8 is independent
of interference, open strings, string resonance and velocity. The 0.5-4 Hz wobble of partial 2
(and partly 3-4) is interference-driven and grows with velocity; it does not need open strings.

Plot: `key49_beating.png`. Key 49 at velocities 30-127 with the default, with Open Strings and
String Resonance both at 0, and with Interference at 0. First, the 6 Hz doublet on partials 4-8
(rms ripple about a cubic trend, 0.08-0.9 s):

| setting | vel | ripple p4 / p5 / p6 / p7 / p8 (dB) | line near p6: offset (Hz), level re p6 (dB) |
|---|---|---|---|
| default | 30 | 1.0 / 2.8 / 4.9 / 5.1 / 5.7 | +5.7, -5 |
| default | 60 | 1.8 / 0.9 / 4.9 / 5.4 / 5.8 | +6.0, -5 |
| default | 90 | 0.5 / 1.0 / 3.9 / 7.0 / 6.9 | +4.7, -8 |
| default | 110 | 1.4 / 0.3 / 4.6 / 5.4 / 4.1 | +6.0, -12 |
| default | 120 | 1.3 / 0.3 / 4.6 / 4.3 / 3.4 | +6.1, -10 |
| default | 127 | 1.0 / 0.3 / 4.1 / 3.6 / 2.7 | -3.0, -12 |
| string res 0, open 0 | 30 | 1.8 / 4.0 / 5.3 / 4.6 / 6.1 | +5.5, -5 |
| string res 0, open 0 | 60 | 3.2 / 3.1 / 4.0 / 5.3 / 5.9 | +5.6, -3 |
| string res 0, open 0 | 90 | 1.2 / 3.7 / 4.5 / 4.7 / 5.4 | +5.6, -6 |
| string res 0, open 0 | 110 | 1.1 / 1.9 / 3.6 / 4.5 / 4.6 | +5.0, -4 |
| string res 0, open 0 | 120 | 1.3 / 2.2 / 2.7 / 5.7 / 5.9 | +6.0, -13 |
| string res 0, open 0 | 127 | 1.1 / 2.7 / 3.0 / 5.7 / 5.9 | +6.1, -16 |
| interference 0 | 30 | 0.5 / 1.8 / 4.6 / 4.0 / 5.8 | +5.7, -10 |
| interference 0 | 60 | 0.3 / 0.6 / 5.3 / 4.7 / 5.1 | +6.0, -8 |
| interference 0 | 90 | 0.5 / 0.3 / 3.6 / 3.7 / 6.1 | +5.6, -10 |
| interference 0 | 110 | 0.5 / 0.3 / 3.5 / 4.1 / 6.3 | +5.6, -8 |
| interference 0 | 120 | 0.9 / 0.4 / 3.0 / 3.5 / 5.0 | +5.8, -12 |
| interference 0 | 127 | 1.0 / 0.4 / 3.5 / 3.6 / 4.3 | +6.3, -13 |

- Partial 1 does not beat (ripple 0.0-0.3 dB). Partials 2-4 are covered in the next subsection.
- Partials 6, 7 and 8 have a second line 5-6 Hz above the main line (once 3 Hz below at
  velocity 127), 3-16 dB lower. It gives 3-7 dB ripple at about 6 Hz, plus a 0.7-1.3 Hz waviness
  of the envelope. It is as deep at velocity 30 as at 127, so it is not high-velocity-specific
  (it is only louder in absolute terms at high velocity).
- This doublet is unchanged with Open Strings and String Resonance at 0, and with Interference
  at 0. So it is not sympathetic open strings and not the contact model. It looks like a second
  string polarisation or body mode inside SWAM's note. A black box cannot say which.
- It is the lower-level of the two key-49 effects: at velocity 120 partials 6-8 are 10-21 dB below partials 1-2 (100-200 ms level).

**Slow wobble of the low partials (0.5-4 Hz), rms dB of the level about a linear trend,
0.1-1.6 s.** This one does depend on the interference control and on velocity.

| setting | vel | partial 1 | partial 2 | partial 3 | partial 4 |
|---|---|---|---|---|---|
| default | 30 | 0.1 | 0.1 | 0.1 | 1.3 |
| default | 60 | 0.2 | 0.5 | 0.8 | 2.7 |
| default | 90 | 0.3 | 1.1 | 1.4 | 1.8 |
| default | 110 | 0.3 | 2.1 | 3.2 | 2.2 |
| default | 120 | 0.2 | 2.1 | 2.2 | 2.6 |
| default | 127 | 0.2 | 2.0 | 1.8 | 3.0 |
| interference 0 | 30 | 0.2 | 0.1 | 0.4 | 0.8 |
| interference 0 | 60 | 0.3 | 0.3 | 4.1 | 0.2 |
| interference 0 | 90 | 0.3 | 0.4 | 2.4 | 0.6 |
| interference 0 | 110 | 0.2 | 0.4 | 2.0 | 0.5 |
| interference 0 | 120 | 0.4 | 0.3 | 1.3 | 1.1 |
| interference 0 | 127 | 0.6 | 0.3 | 1.2 | 1.2 |
| string res 0, open 0 | 30 | 0.0 | 0.1 | 0.1 | 0.8 |
| string res 0, open 0 | 60 | 0.1 | 0.3 | 0.3 | 2.1 |
| string res 0, open 0 | 90 | 0.3 | 0.5 | 0.4 | 3.7 |
| string res 0, open 0 | 110 | 0.3 | 1.5 | 0.5 | 1.9 |
| string res 0, open 0 | 120 | 0.4 | 2.1 | 1.6 | 1.3 |
| string res 0, open 0 | 127 | 0.3 | 2.1 | 1.9 | 1.2 |

- **Partial 2 (138 Hz) is the clean case.** Its level at 100-200 ms and velocity 120 is -23 dBFS
  at the default (-14 at interference 0), against -14 for partial 1 and -16 for partial 3.
  At the default the wobble grows from 0.1 dB (velocity 30) to 2.1 dB (110-127). With
  interference at 0 it stays 0.1-0.4 dB at every velocity. With String Resonance and Open Strings
  at 0 and interference at the default it is still 2.1 dB at velocity 120. So the slow wobble of
  partial 2 is interference-driven, grows with velocity, and is not from open strings. The
  interference also lowers partial 2 by about 9 dB at that time, so part of the wobble is the
  partial being pulled down and recovering.
- Partials 3 and 4 are murkier. With interference at 0, partial 3 sits 11-15 dB lower than at the
  default (-27 to -32 against -16 to -20 dBFS at velocities 90-127), and still wobbles by
  1.2-4.1 dB (4.1 dB at velocity 60), so its values cannot all be pinned on the control.
  Partial 4 is weak (-38 to -60 dBFS at 100-200 ms). Its wobble at the default (1.3-3.0 dB) is
  several times that at interference 0 (0.2-1.2 dB) at velocities 60-127. Both stay large
  with String Resonance and Open Strings at 0 (partial 4: 3.7 dB at velocity 90).
- The plot `key49_beating.png` shows partial 2 dipping and recovering at the default but not at
  interference 0, which fits this table.
- Whether this slow wobble, the 6 Hz doublet, or both is the beat the owner hears is not
  checked. The 0.5-4 Hz wobble of partial 2 is the more audible by level; the doublet is more
  like a beat in rate. It needs an ear; the audition holds key 49 at velocity 120 in all three
  interference settings.

## What this means for our synth

- A contact model does most of "buzz", "bright start on hard notes" and "faster fall of upper
  partials on soft notes" at once, and it needs an amplitude gate on the lowest string. That is
  the evidence for the contact step in the research notes' ranking, not proof of it: SWAM may be
  doing it with a cheaper trick that looks like contact.
- The 10 dB attack-burst step at velocity 112-115 can be copied directly as a velocity switch.
- Bloom is body, not contact: do not expect a contact model to produce it.
- Hard-note pitch glide needs tension modulation (amplitude squared), and contact reduces it.

## Reproduce

```sh
uv run --project tools/refgap python -m refgap.run_renders a b c d e f g   # about 60 renders
uv run --project tools/refgap python -m refgap.interf
uv run --project tools/refgap python -m refgap.sweep
uv run --project tools/refgap python -m refgap.ctrl
uv run --project tools/refgap python -m refgap.extra
uv run --project tools/refgap python -m refgap.recheck wobble   # also: pitch psweep onset tilt open40
uv run --project tools/refgap python -m refgap.plots
uv run --project tools/refgap python -m refgap.audition
uv run --project tools/listen listen build cache/swamprobe/audition --out cache/listen/take1/interference
```

Wrap each in `systemd-run --user --scope -q -p MemoryMax=5G -p MemorySwapMax=512M --`; the
renders run under `flock /tmp/swam-render.lock`.

## Audition

`cache/swamprobe/audition/{interference-0,interference-default,interference-max}/` hold the
same 8 notes (2.5 s each; keys 40 at velocity 75, 90, 120; 46 at 120; 52 at 75, 120; 61 at 120;
49 at 120). One gain per note is shared by the three versions: the default is set to -20 LUFS
and all three are scaled down together if a peak would pass -1 dBFS (all peaks are at or under
-2.7 dBFS). The listening page then matches the loudness again. What to listen for: on key 52 at
120 and 46 at 120, partials swell and fade over 0.1-0.5 s with the control up; on key 40 at 75
the three should sound the same (the change is 35 dB down), on key 40 at 120 they differ by pitch
and by upper-partial level. On key 40 at 90 several partials move by 3-9 dB (a timbre change, no
wobble). On key 49 at 120 listen for the slow swell and dip of the low notes (partial 2 at 138 Hz,
about 2 dB) with the control up, and for the faster 6 Hz shimmer higher up that stays in all three.

## Second probe: instrument bodies, timbral correction, fingering, panning

This probe sweeps the controls the first probe left alone. SWAM is still a black box, in
pizzicato mode, reverb and early reflections off, every other control at its factory value.
Renders: `cache/swamprobe2/wav/` (git-ignored, about 40 renders of 9-17 notes). Tables:
`cache/swamprobe2/tables/`. Plots: `cache/swamprobe2/plots/` (`body_ratio.png`,
`body_filter_test.png`, `timbral_correction.png`, `fingering_pan.png`). Code:
`tools/refgap/src/refgap/probe2.py`. Audition: `cache/listen/take1/bodies/index.html`.

All controls in the manual list are automatable and listed by the plugin: Alternate Fingering
(12), Instrument (24), Sordino (25), Pizz/C.Legno Poly (23), Timbral Correction (29), Harmonic A
gain (30), Harm. A select (31), Harmonic B gain (32), Harm. B select (33), Strings Model (94),
Random Finger (100), Panpot Type (102). Their raw values were read back from the plugin text:

| control | raw value to text |
|---|---|
| Instrument (24) | 0 MILANO V3 (default), 0.09 MILANO, 0.25 TORINO V3, 0.42 TORINO, 0.59 NAPOLI V3, 0.75 NAPOLI, 0.92 ELECTRIC |
| Alternate Fingering (12) | 0 Mid Position, 0.25 Near the Bridge, 0.75 Near the Nut + Open |
| Strings Model (94) | 0 Real, 0.5 Virtual Adaptive Resizing |
| Panpot Type (102) | 0 Dyn 1, 0.17 Dyn 2, 0.5 Acoust (default), 0.84 Balance |
| Sordino (25), Timbral Correction (29) | 0 OFF, 0.5 ON |
| Harmonic A / B gain (30, 32) | raw 0 to 1 is -8 to +8 dB (0.5 = 0.00 dB, the default); Harm. A/B select (31, 33) picks harmonic 1-6 |

The first probe's "Instrument at 1" was the last body, ELECTRIC, not a generic "other model".
The 0.17 / 0.33 / 0.5 / 0.67 / 0.83 / 1.0 values were used to pick the other six bodies. Not
checked: Pizzicato Poly (it needs overlapping notes) and Random Finger beyond the default.

### Summary

- **Seven bodies exist.** In the first 30 ms the level ratio between two bodies is a smooth
  function of frequency alone: the spread across 11 notes is 0.6-1.5 dB per third-octave band
  (3 dB for ELECTRIC). MILANO is within 1-2 dB of MILANO V3 everywhere. The other five share one
  shape against MILANO V3: +2 to +4 dB at 45-230 Hz, a peak of +6 to +9 dB at 285 Hz, +4 to +7 dB
  at 360 Hz, a dip of -3 to -9 dB at 570-900 Hz, +3 to +6 dB at 1.8-2.9 kHz.
- **After the first 30 ms it is not a pure post filter.** The ratio grows with time at 285 Hz
  (+6 dB at onset, +12 to +18 dB at 0.3-0.8 s for TORINO, NAPOLI V3 and NAPOLI) and at 45-70 Hz
  (+3 to +7 dB). Per-partial ratios at the same frequency move by 3-5 dB with velocity and note.
  Body choice changes partial decay by about +1 to +7 dB/s (slower) in 300-1300 Hz. It does not
  change the 3-10 kHz burst (same noise, same absolute level within 0.15 dB, except ELECTRIC at
  -1.4 dB) and barely changes the bloom (ELECTRIC only, -2.1 dB).
- **Timbral Correction adds nothing at its defaults.** On with both gains at 0 dB, the output
  equals the off output to the last decimal in every partial. It is a two-band EQ of up to
  +/-8 dB on any one chosen harmonic from 1 to 6, applied statically. None of SWAM's default
  spectrum comes from it.
- **Alternate Fingering changes the string.** On key 49 (two possible strings) Mid and Near the
  Bridge give the same sound and Near the Nut differs. On keys 52-61 there are two or three
  distinct renderings. Partials 2-3 move by 6-19 dB, partial 1 decay by 4-10 dB/s, the
  interference ripple by 0.4-2.2 dB between positions at the same pitch.
- **Panpot Type does nothing to the slow modulation, and almost nothing at all in pizzicato.**
  Balance equals Acoustic to float rounding (-108 to -117 dB). Dyn 1 and Dyn 2 differ from
  Acoustic by a time shift of up to 0.65 ms per note and 0.1-0.4 dB of level, and from each
  other by -38 dB. The output is stereo with a note-dependent balance of -2.4 to +2.2 dB.
- **The 6 Hz line on partials 6-8 is a Real string model property.** With String Model Virtual
  it is 9-19 dB weaker on partial 6. It does not depend on channel or Panpot Type.
- **Sordino is a gentle static low-pass**: -0.5 dB at 400-800 Hz, -1.1 dB at 0.8-1.3 kHz,
  -2.0 dB at 1.3-2.6 kHz. Nothing under 400 Hz.

### 1. Instrument bodies

Method. 17 notes per body (written keys 40, 43, ..., 70 at velocity 75; 40, 52, 64 at 30 and 120),
once at the default settings and once with Fingerboard Interference at 0 (a control, because the
interference moves partial levels around by 10-30 dB and hides a body effect). Partial
frequencies come from the MILANO V3 render of each note (tracked one partial after another, so
inharmonicity is followed) and every body is read at the same frequencies: the spectrum peak
within +/-0.15 f0, in three windows after the onset (A 0.05-0.25 s, B 0.25-0.75 s,
C 0.75-1.4 s). Ratios are in dB, body minus MILANO V3. A second estimate uses 1/3-octave band
energy of the whole signal (partials and noise) at velocity 75, in three windows (onset
0-30 ms, body 30-300 ms, tail 0.3-0.8 s), median over 11 notes.

Estimator limits. Tracked partials end near 1.8-2.2 kHz (above that the partials are under the
noise floor), so the 2-5 kHz part of the response comes from the band-energy method only, in the
onset window, where the attack noise carries it. The 56-80 Hz bin has no tracked partial (the
first partial of the lowest notes does not pass the peak test), so 40-80 Hz rests on the band
method and on 40-56 Hz partials. Resolution is a third of an octave; narrow modes are not
resolved. Eleven notes only. The same-partial scatter of a pure filter is not zero: MILANO
against MILANO V3 on key 40 at interference 0 gives 1.3 dB rms across velocities, which I take
as the estimator floor.

**Band ratio, dB re MILANO V3 (onset 0-30 ms / body 30-300 ms / tail 0.3-0.8 s), median of 11
notes at velocity 75.** A dash means under 4 notes had that band within 80 dB of the note total.

| band centre (Hz) | MILANO | TORINO_V3 | TORINO | NAPOLI_V3 | NAPOLI | ELECTRIC |
|---|---|---|---|---|---|---|
| 45 | -0/-1/+1 | +4/+7/+6 | +4/+5/+7 | +4/+5/+6 | +3/+6/+7 | +2/-2/+9 |
| 57 | -1/+2/-0 | +4/+6/+6 | +3/+7/+6 | +3/+5/+7 | +3/+8/+7 | +0/-5/+4 |
| 71 | -1/+2/-0 | +3/+5/+5 | +3/+7/+5 | +2/+5/+5 | +2/+7/+7 | +2/+0/+5 |
| 90 | -1/-1/-0 | +2/+2/+3 | +1/+2/+3 | +1/+3/+3 | +1/+1/+2 | +2/-1/+0 |
| 113 | -0/+0/-3 | +2/+1/+2 | +2/+1/-0 | +2/+1/-1 | +2/-0/-2 | +4/+0/+0 |
| 143 | +0/+1/+1 | +3/+3/+4 | +3/+4/+4 | +3/+3/+4 | +4/+3/+2 | +3/+1/+4 |
| 180 | -0/+1/+1 | +3/+3/+3 | +2/+3/+3 | +3/+3/+3 | +2/+3/+3 | +1/+1/+2 |
| 226 | -1/-0/-0 | +2/+3/+3 | +1/+2/+2 | +2/+4/+3 | +1/+5/+5 | +2/+3/+3 |
| 285 | -1/+5/+5 | +7/+8/+8 | +6/+12/+13 | +7/+13/+14 | +6/+14/+18 | +9/+4/+11 |
| 359 | +1/-4/-2 | +5/+4/+7 | +4/-0/+5 | +4/+3/+5 | +4/+8/+5 | +7/+8/+7 |
| 453 | -0/-1/+1 | +1/+1/+1 | +0/+1/+4 | -2/+0/+4 | -1/+0/+2 | +4/-1/+1 |
| 570 | +0/-1/-3 | -3/-3/-3 | -3/-3/-4 | -7/-4/-3 | -6/-7/-3 | -4/-4/-4 |
| 718 | +0/+3/+0 | -4/-4/-3 | -4/-0/+0 | -5/-1/+2 | -9/-7/-5 | -7/-3/-3 |
| 905 | +0/+0/+1 | -2/-1/+2 | -2/+0/+3 | -3/-1/+0 | -4/+1/+2 | -3/-1/+1 |
| 1140 | +1/+1/+1 | -2/-2/+3 | -1/-1/+2 | -0/-0/+2 | -1/-1/-1 | -1/-2/-1 |
| 1437 | -2/+0/-1 | -2/-3/-1 | -4/-1/-1 | -4/-3/-3 | -4/-3/-7 | -4/-6/-4 |
| 1810 | -2/-1/- | +1/+2/- | -2/+1/- | +3/+1/- | +6/+3/- | +3/+2/- |
| 2874 | -0/-/- | +6/-/- | +6/-/- | +4/-/- | +6/-/- | +2/-/- |
| 3620 | +0/-/- | +2/-/- | +2/-/- | +2/-/- | +2/-/- | -1/-/- |
| 4561 | -0/-/- | -0/-/- | -1/-/- | -0/-/- | -3/-/- | -5/-/- |

Plot: `body_ratio.png` (grey dots are partials at the default, cyan dots partials at
interference 0, lines are the three windows).

**Is it a smooth function of frequency alone? Yes in the first 30 ms, no later.**

| body | onset window: half spread across notes (median over bands) | body window | tail window | partial ratio spread, all partials (default / interference 0), dB | same partial, velocity 30 vs 120, rms dB (default / interference 0) |
|---|---|---|---|---|---|
| MILANO | 0.7 | 3.0 | 3.1 | 5.7 / 6.2 | 5.2 / 1.3 |
| TORINO V3 | 0.6 | 1.1 | 1.2 | 4.0 / 3.7 | 3.9 / 1.4 |
| TORINO | 1.1 | 3.2 | 3.7 | 6.3 / 6.6 | 5.4 / 1.9 |
| NAPOLI V3 | 1.5 | 3.0 | 4.2 | 6.9 / 7.2 | 3.8 / 2.4 |
| NAPOLI | 1.4 | 4.3 | 5.0 | 8.1 / 8.3 | 4.4 / 2.7 |
| ELECTRIC | 3.0 | 3.5 | 2.7 | 6.0 / 5.9 | 5.9 / 3.6 |

(The last column is key 40, window A, the worst of keys 40/52/64 is 8 dB for NAPOLI. See
`body_filter_test.png`, middle: points on the diagonal are filter-like.) Reading.

- Onset window: the ratio does not depend on the note. A linear body filter after a common
  excitation is consistent with the first 30 ms for all bodies except ELECTRIC.
- TORINO V3 with interference at 0 is filter-like at every time and velocity (1.1-1.4 dB, near
  the estimator floor). At the default its same-partial scatter is 3.9 dB, so the interference
  contact model is not independent of the body: the ratio depends on how each body's partials
  trade energy.
- MILANO, TORINO, NAPOLI V3, NAPOLI and ELECTRIC are not filter-like later even with
  interference at 0 (same-partial velocity scatter 1.9-3.6 dB at key 40, up to 6-8 dB on key 52
  and 64; ratio grows with time by 3-12 dB at 45-70 Hz and 285 Hz). That fits a body that is
  coupled to the string (it changes how the string loses energy), not a filter after it. A
  black box cannot tell a coupled resonator from a per-body parameter set.

**Decay.** Difference in partial decay rate re MILANO V3 between 0.15 s and 0.5 s (dB/s,
positive = slower), median over partials, default settings (interference 0 agrees within 2 dB/s
unless noted):

| bin (Hz) | MILANO | TORINO V3 | TORINO | NAPOLI V3 | NAPOLI | ELECTRIC |
|---|---|---|---|---|---|---|
| 40-56 | +0.7 | +1.0 | +1.7 | -0.2 | +4.1 | +11.7 |
| 80-225 | -0.2 to +0.5 | +0.8 to +1.0 | +0.8 to +1.4 | +0.6 to +1.2 | -0.3 to +1.7 | -0.1 to +0.7 |
| 225-320 | +0.9 | +1.3 | +1.7 | +0.8 | +1.4 | +1.3 |
| 320-450 | +2.3 | +3.4 | +6.6 | +5.8 | +3.4 | +1.7 |
| 450-640 | +0.8 | +1.6 | +1.7 | +5.8 | +1.2 | -1.8 |
| 640-900 | -1.1 | +1.3 | +6.9 | +6.1 | +2.3 | +2.6 |
| 900-1280 | +1.2 | +3.0 | +6.4 | +5.8 | +7.8 | +0.9 |

The scatter inside a bin is large (16th to 84th percentile spans 10-30 dB/s above 450 Hz). So
the body choice changes decay by about 1 dB/s below 300 Hz and by 1-8 dB/s at 320-1300 Hz,
body by body. The ELECTRIC bass rings 12 dB/s longer in 40-56 Hz (4 notes; 18 dB/s at the high
end of the range).

**Bloom, burst, thump (11 notes at velocity 75, difference to MILANO V3, median and range).**

| body | bloom 30-50 ms re 4-12 ms (dB) | 3-10 kHz burst 0-5 ms, absolute (dB) | level 100-200 ms (dB) | burst waveform correlation (best lag within 2 ms) |
|---|---|---|---|---|
| MILANO | +0.1 (-0.6 to +0.9) | +0.1 | -0.6 | 0.95 |
| TORINO V3 | -0.5 (-1.5 to +0.3) | +0.1 | +2.9 | 0.94 |
| TORINO | -0.1 (-1.3 to +0.2) | +0.1 | +1.6 | 0.93 |
| NAPOLI V3 | -0.3 (-1.3 to +0.2) | -0.1 | +2.9 | 0.95 |
| NAPOLI | -0.2 (-1.3 to +2.2) | -0.1 | +1.6 | 0.95 |
| ELECTRIC | -2.1 (-3.4 to +0.6) | -1.4 | +1.8 | 0.79 |

- **Bloom** is unchanged (under 0.5 dB) except for ELECTRIC (-2.1 dB, and its broadband peak
  comes about 21 ms earlier by the median; that peak-time estimate is noisy, the 10-90 % rise
  time medians of -0.7 to -5.2 ms are as well, so only ELECTRIC's change is believed).
- **The 3-10 kHz first-5-ms burst is body-independent.** It has the same absolute level
  (within 0.15 dB; relative to the later level it looks 1.4-2.9 dB lower only because the body
  makes the steady part louder by 1.6-2.9 dB) and the same waveform (0.93-0.95 correlation after
  allowing 2 ms of shift; shifts come from the onset detector). ELECTRIC is 1.4 dB lower and
  0.79 correlated. So the burst is generated before the body and not shaped by it.
- **Fixed-frequency onset component.** In the 0-30 ms spectrum of the 11 notes the median
  power peaks at 168 Hz in six bodies (182 Hz in ELECTRIC) at -7.6 to -8.6 dB re the onset total.
  The spread across notes there is 2.8-3.3 dB (10 dB for ELECTRIC), so the component does not
  move with the note. Its level changes by body only as the body gain at 170 Hz does (+3 dB).
  Limits: a 30 ms window resolves about 50 Hz and keys 40-46 have f0 of 41-58 Hz, so this
  cannot separate the thump from low partials of those notes. It is a bump at 170 Hz in common
  to all notes, not a resolved resonance.

**Body magnitude response, estimated.** Taken from the onset-window rows of the band table
(the part that behaves as a filter), relative to MILANO V3 (0 dB). Only ratios are
identifiable; the absolute response of any one body is not. Main features:

| feature | frequency | size re MILANO V3 (MILANO is flat within 2 dB) |
|---|---|---|
| low lift | 45-230 Hz | +2 to +4 dB (ELECTRIC +0 to +2) |
| main peak | 285 Hz, about a third of an octave wide (226 Hz +2, 359 Hz +4 to +7) | +6 to +9 dB |
| dip | 570-720 Hz | -3 to -7 dB (NAPOLI -9 at 718 Hz, ELECTRIC -7) |
| mild dip | 0.9-1.4 kHz | -1 to -4 dB |
| upper bump | 1.8-2.9 kHz | +3 to +6 dB (NAPOLI +6 at 1.8 kHz, TORINO V3 and TORINO +6 at 2.9 kHz) |
| above 3.6 kHz | | about 0 to +2 dB; ELECTRIC -1 to -5 dB |

MILANO V3 (and MILANO) are the bodies with the flat 285 Hz band and no upper bump. The other
five bodies differ from each other by 1-3 dB in the onset window except at 570-720 Hz (NAPOLI
2-5 dB deeper) and for ELECTRIC at 45-60 Hz and above 3.6 kHz.

### 2. Timbral correction

Nine notes (keys 40, 46, 52, 58, 64, 70 at 75; 52 at 30 and 120; 64 at 120), partial level
change re Timbral Correction off, median over notes, three windows. Plot:
`timbral_correction.png`.

| setting | partial 1 | partial 2 | partial 3 | partial 4 | partial 5 | partials 7+ |
|---|---|---|---|---|---|---|
| on, gains 0 dB | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| gain A +8 dB, off (control) | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| on, A = 2, gain +8 dB | +0.3 | +7.5 / +7.8 / +8.0 | +0.7 | +0.5 | +0.6 | median -0.7 |
| on, A = 2, gain -8 dB | -0.3 | -7.9 / -8.0 / -8.0 | -1.2 | -0.5 | -0.4 | median 0.0 |
| on, B = 3, gain +8 dB | 0.0 | +1.3 | +7.5 / +7.3 / +8.0 | +2.5 | +0.5 | median +0.8 |
| on, A = 4, gain +8 dB | 0.0 | +0.5 | +2.1 | +8.0 | +4.2 | median +0.6 |

(Three values are windows A / B / C.) What this shows.

- With both gains at their default 0 dB the correction does nothing at all, switched on or off.
  So no part of SWAM's pizzicato spectrum at its defaults comes from this block. The block
  does nothing with its gain set while it is off.
- The chosen harmonic moves by the full gain (+7.5 to +8.0, -7.9 to -8.0 dB). The change is
  the same early and late (0.05-0.25, 0.25-0.75, 0.75-1.4 s): static, not time-varying.
- It follows the harmonic number (2, 3, 4 give 2, 3, 4 times the note's f0), not a fixed
  frequency.
- The neighbouring harmonics get some of it, and more so for higher harmonics: +0.3 / +0.7 at
  partials 1 and 3 for A = 2, +1.3 / +2.5 at 2 and 4 for B = 3, +2.1 / +4.2 at 3 and 5 for
  A = 4. The upper neighbour gets more than the lower one. This is a peak filter of fixed
  relative width that I cannot fully separate from the interference effect (the largest single
  partial changes in partials 7+ are 5.8-12.4 dB, where partials trade energy).
- Not checked: Harm. A or B above 4 and the range between 0 and +/-8 dB.

### 3. Alternate Fingering

Written keys 49, 52, 55, 58, 61 (sounding C#2 to C#3; the bass strings sound E1 A1 D2 G2) at
velocities 75 and 120, in each position, and once more with String Model Virtual at the Near
the Bridge position. Tables below are the mono mix at velocity 75. Level columns are the
partial level at 100-200 ms in dBFS. "Tilt" is partials 5-12 against 1-4 in dB. B is the
inharmonicity coefficient from partials 2-10 and is only reliable on key 49 (values under
about 3e-5 on the other keys sit at the estimator floor). The slope of partials 5-12 over
60-250 ms hits the noise floor (below -60 dB/s means gone within 50 ms).

| key | position | B (1e-5) | partial 1 decay 0.3-0.8 s (dB/s) | p1 | p2 | p3 | p4 (dBFS, 100-200 ms) | tilt 5-12 vs 1-4 (dB) | partials 5-12 slope 60-250 ms (dB/s) | early pitch (cents) | ripple (dB rms) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 49 | Mid | 7.1 | -15.5 | -21.4 | -25.9 | -23.1 | -57.7 | -22.3 | -102 | 13.1 | 1.8 |
| 49 | Bridge | 7.5 | -15.6 | -21.4 | -25.9 | -23.1 | -57.5 | -22.1 | -103 | 12.2 | 1.9 |
| 49 | Nut+Open | 1.5 | -11.7 | -22.1 | -20.0 | -31.2 | -44.7 | -17.3 | -61 | 12.3 | 0.4 |
| 49 | Virtual | 0.0 | -10.9 | -21.5 | -21.7 | -25.4 | -46.8 | -21.1 | -75 | 12.4 | 0.6 |
| 52 | Mid | 0.4 | -15.9 | -23.8 | -17.2 | -34.6 | -38.7 | -24.5 | -69 | 9.9 | 0.8 |
| 52 | Bridge | 0.9 | -20.6 | -23.6 | -24.0 | -31.6 | -54.2 | -20.8 | -83 | 8.3 | 1.9 |
| 52 | Nut+Open | 0.0 | -11.1 | -25.3 | -14.3 | -50.8 | -35.8 | -25.6 | -36 | 11.9 | 0.4 |
| 52 | Virtual | 1.9 | -16.0 | -22.6 | -19.7 | -31.3 | -44.3 | -22.8 | -63 | 11.4 | 0.4 |
| 55 | Mid | 0.0 | -15.2 | -16.8 | -21.4 | -40.5 | -39.0 | -23.3 | -41 | 14.2 | 0.4 |
| 55 | Bridge | 6.3 | -20.7 | -16.4 | -29.4 | -36.7 | -55.3 | -24.2 | -84 | 14.7 | 0.8 |
| 55 | Nut+Open | 0.4 | -12.9 | -17.8 | -18.4 | -46.2 | -37.0 | -18.9 | -45 | 11.8 | 0.2 |
| 55 | Virtual | 0.9 | -19.3 | -16.6 | -29.5 | -36.5 | -50.2 | -22.3 | -76 | 9.0 | 0.8 |
| 58 | Mid | 2.7 | -20.3 | -14.3 | -32.9 | -36.5 | -49.6 | -28.1 | -62 | 11.5 | 0.7 |
| 58 | Bridge | 1.4 | -20.2 | -14.3 | -35.0 | -36.3 | -46.4 | -30.0 | -49 | 16.7 | 0.5 |
| 58 | Nut+Open | 0.5 | -15.2 | -14.5 | -28.2 | -41.7 | -40.3 | -24.9 | -31 | 3.7 | 0.3 |
| 58 | Virtual | 12.7 | -23.0 | -15.1 | -35.3 | -38.8 | -45.0 | -29.3 | -53 | 2.3 | 0.8 |
| 61 | Mid | 4.3 | -21.8 | -15.5 | -43.4 | -30.8 | -33.7 | -25.4 | -80 | 13.3 | 0.6 |
| 61 | Bridge | 10.8 | -26.9 | -16.2 | -49.0 | -31.6 | -34.9 | -22.8 | -51 | 17.3 | 2.9 |
| 61 | Nut+Open | 1.6 | -21.8 | -15.5 | -43.8 | -31.2 | -34.0 | -25.5 | -85 | 12.0 | 1.4 |
| 61 | Virtual | 0.0 | -28.2 | -16.9 | -39.5 | -36.5 | -33.1 | -24.3 | -52 | 16.4 | 2.5 |

Velocity 120 is in `cache/swamprobe2/tables/fing.md`; its ranges are smaller (partial 2 changes
1.4-9.3 dB between positions).

**Which string.** Only key 49 can be answered from the outside. Its pitch (sounding C#2) fits
only the E string (ninth semitone) or the A string (fourth semitone). Mid and Near the Bridge
are the same sound (waveforms 35 dB apart at velocity 75, partial levels within 0.2 dB,
inharmonicity 7.1 and 7.5e-5, partial 1 decay -15.5 and -15.6 dB/s). Near the Nut + Open
differs on every measure (inharmonicity 1.5e-5, decay -11.7 dB/s, partial 3 8 dB lower,
partial 4 13 dB higher, tilt 5 dB brighter, ripple 0.4 against 1.8-1.9 dB). The thicker string
at the same pitch has the larger inharmonicity, so Mid and Bridge are the E string (high
fret) and Nut is the A string (low fret). That follows the manual's "near the nut = lowest
fret numbers". It is an inference from one note.

On keys 52 to 61 the pitch can be played on three or four strings. At velocity 75 key 52 gives three different
sounds (waveform differences 3 dB, 3 dB and +3 dB re signal), key 55 gives three (mid and bridge
are nearest, -8 dB), key 58 mid and nut are the nearest pair (-12 dB), key 61 mid and nut again
(-10 dB). At velocity 120 key 58 mid and bridge are the nearest pair. So the grouping
changes with velocity: it is not a fixed lookup, and which string the sound is on is not
decided by pitch alone. I could not assign strings to these. Inharmonicity is under the
estimator floor, and decay depends on pitch too.

**What differs between strings at the same pitch** (range over the three positions, velocity 75;
velocity 120 in brackets):

| measure | key 49 | 52 | 55 | 58 | 61 |
|---|---|---|---|---|---|
| partial 2 level (dB) | 5.9 (6.5) | 9.7 (6.3) | 11.0 (9.3) | 6.8 (1.4) | 5.7 (2.5) |
| partial 3 level (dB) | 8.1 (2.7) | 19.2 (12.7) | 9.4 (6.5) | 5.5 (1.0) | 0.7 (5.4) |
| tilt 5-12 vs 1-4 (dB) | 5.0 (3.1) | 4.8 (5.7) | 5.4 (2.1) | 5.1 (1.5) | 2.7 (2.8) |
| partial 1 decay (dB/s) | 3.9 (3.8) | 9.6 (1.3) | 7.8 (8.3) | 5.0 (3.2) | 5.1 (5.5) |
| early pitch offset (cents) | 0.9 (8.8) | 3.6 (1.9) | 2.9 (14.3) | 13.1 (6.1) | 5.3 (9.0) |
| ripple (dB rms) | 1.5 (0.6) | 1.6 (1.1) | 0.7 (1.3) | 0.4 (0.3) | 2.2 (0.5) |

- Partial 1 level changes little (1-3 dB). The change is in partials 2-4: it is the pluck
  position comb, which depends on the string, seen as 6-19 dB moves of single partials.
- The partial 1 decay is the clearest string signature: the Nut position holds the fundamental
  longer on keys 49 to 55 (-11 to -13 dB/s against -15 to -21), which fits a freer or open string.
  The Bridge position decays fastest on keys 52, 55 and 61.
- Early decay of partials 5-12 differs by 30-47 dB/s at velocity 75 (hard floor-limited, so
  read as "different", not as a number), the Nut position is about 25-40 dB/s slower than Mid
  on keys 49-58.
- Early pitch offset differs by 1-13 cents without a pattern by position. Not a string
  signature. The velocity-driven part (first probe) is much larger.
- Interference ripple: key 49 Nut ripples 0.4 dB, Mid and Bridge 1.8-1.9 dB; key 52 Mid and
  Nut 0.8 and 0.4, Bridge 1.9; key 61 Bridge 2.9. So the ripple is a string property (the
  contact model sees the string), not a body property.
- Against Strings Model Virtual (Near the Bridge): partial levels are a different spectrum
  again, not one of the real ones; the fundamental decay is 3-10 dB/s slower than Real Bridge on key 49 and 55 and 1-4 dB/s faster on keys 58 and 61.

So string effects at fixed pitch are large (up to 19 dB per partial) and are not the body
effect: the body ratio was flat across notes in the first 30 ms, string choice alone gives
6-19 dB partial changes at the same frequencies.

### 4. Panpot Type and the slow modulation

Eight notes (key 49 at 120, 75, 30, and 120 again; 52, 40, 64, 58 at 100), once per Panpot Type,
once with String Model Virtual, once with Sordino on. Plot: `fingering_pan.png`, lower row.

**Stereo.** The output is stereo and L and R are near copies. Per-note balance (mean
L-R level over 0.05-1.45 s) is note dependent and the same for every Panpot Type:

| key / velocity | 49/120 | 49/75 | 49/30 | 52/100 | 40/100 | 64/100 | 58/100 |
|---|---|---|---|---|---|---|---|
| L-R (dB), Acoust and Balance | +1.35 | +2.21 | +1.85 | -0.54 | -0.17 | +0.54 | -2.40 |
| L-R (dB), Dyn 1 / Dyn 2 | +1.32 | +2.20 / +2.19 | +1.83 / +1.82 | -0.55 / -0.54 | -0.16 / -0.15 | +0.50 | -2.40 / -2.41 |

L and R correlate 0.982-0.997 over 0.1-0.9 s; after the best gain the residual is -14 to -22 dB
re L. There is also an inter-channel delay of 1 to 6 samples (0.02-0.13 ms) with the sign
depending on the note. The balance moves by 0.2-1.3 dB inside one note. All of this is the same
for all four Panpot Types. L-R balance does not change with velocity beyond 0.9 dB.

**Panpot Type.** Acoust and Balance are identical to float rounding (-108 to -117 dB).
Dyn 1 and Dyn 2 are 38 dB below the signal apart from each other, and 2.5-29 dB below the signal
apart from Acoust on the waveform. In partial levels the Dyn types are +0.1 to +0.4 dB (median;
rms 0.5-1.7 dB over partials) from Acoust. The waveform difference is a time shift: across the
five notes tried the Dyn waveform leads or lags Acoust by -31 to +31 samples (up to 0.65 ms), the same
in both channels. I did not separate a time offset from a pitch offset of under one cent. So the
"small movements of the player" are a small per-note timing or phase change here, with no
change to timbre, balance or ripple that these estimators see.

**The slow modulation and the 6 Hz line (key 49).**

| setting | partial 6: line level re partial 6 (dB) and offset (Hz) at v120 / v75 / v30 | partial 8: line level (dB) at v120 / v75 / v30 | partial 2 slow beat, rms dB (v120 / v75) | ripple, median partials 2-10 (dB; v120 / v75) |
|---|---|---|---|---|
| Acoust | -11.6 (+5.7) / -2.5 (+6.1) / -5.0 (+6.0) | -12.8 / -2.8 / -3.2 | 0.29 / 0.34 | 1.52 / 1.41 |
| Balance | identical to Acoust | | | |
| Dyn 1 | -11.9 (+6.2) / -3.2 (+6.0) / -5.2 (+6.0) | -12.1 / -2.9 / -3.4 | 0.30 / 0.35 | 1.68 / 1.26 |
| Dyn 2 | -11.8 (+6.2) / -3.2 (+5.9) / -5.2 (+6.0) | -12.0 / -3.0 / -3.4 | 0.30 / 0.35 | 1.68 / 1.26 |
| Virtual | -20.4 (edge) / -21.3 (+5.8) / -15.0 (edge) | -17.7 / -11.3 / -8.5 | 0.61 / 0.49 | 1.67 / 0.66 |
| Sordino | -11.6 (+5.7) / -2.5 (+6.1) / -5.0 (+6.0) | -12.9 / -2.8 / -3.2 | 0.30 / 0.34 | 1.50 / 1.40 |

("edge" means the strongest line is at the 3 Hz limit of the search, which is the foot of the
main line, not a separate line.)

- **Panpot Type.** The second line 5.7-6.2 Hz above partial 6 is there in all four types, at the
  same level within 0.6 dB, at 3-12 dB below the main line. The slow ripple of the partials
  moves by 0.1-0.2 dB between types at the same velocity (inside the estimator noise: the same
  note repeated in one render varies by 0.14 dB). The two repeats of key 49 at 120 in one
  render agree to 0.14 dB. Neither effect depends on Panpot Type.
- **Mono against stereo.** The line is in L, R and the mono mix alike: partial 6, v120,
  -11.6 / -11.7 / -11.6 dB (L / R / mono) at the default. The partial ripple of L, R and mono
  agree to 0.0-0.3 dB (v120 default 1.30 / 1.44 / 1.52 dB). The modulation is in the string
  signal before it is panned, not in a pan movement.
- **String Model Virtual.** The 6 Hz line is weaker by 9 dB (v120, partial 6, 20.4 against
  11.6), 19 dB (v75, 21.3 against 2.5) and 10 dB (v30, 15.0 against 5.0), and by 5-9 dB on
  partial 8. So it is a property of the Real (four strings) model. The partial 2 slow beat is
  about twice as big (0.61 against 0.30 dB at v120). The ripple at v75 halves (0.66 against 1.41), at v120 it is the same.
- The interference-driven 0.5-4 Hz wobble of the first probe (partial 2 at 2.1 dB with a
  0.1-1.6 s linear trend) is measured here with a different window (0.3-1.9 s, quadratic trend)
  and reads 0.3 dB. The two numbers are not comparable; the comparison within this probe is
  unchanged by Panpot Type, channel and Sordino.

### 5. String Model and Sordino

**Strings Model Real against Virtual.** In pizzicato Virtual (one ideal string) sounds like a
different set of strings, not like a quieter one. The inharmonicity of key 49 goes from 7.1e-5 to
under 2e-5 (an ideal string; its other positions are under the floor). Fundamental decay on
key 49: -10.9 dB/s against -15.5 (Real Mid); partial 5 is 11 dB higher. Over the eight notes
the partial levels differ from Real by 4.3 dB rms in the first 0.25 s, 7.5 dB at 0.25-0.75 s,
9.4 dB at 0.75-1.4 s (median -0.4, +0.5, +3.2 dB): it is a re-arrangement of
partials, with later partials holding up more on the low notes. The 6 Hz line weakens (above).
The early pitch offset does not change (key 49: 12.4 against 10.4-13.1 cents). The mono level
is +0.7 dB (key 49). The stereo balance stays within 0.4 dB. Compared with the three real
Alternate Fingering positions, Virtual is not any of them; it is nearest to Near the Nut + Open
on key 49 (fundamental decay -10.9 against -11.7 dB/s, ripple 0.6 against 0.4). The effect of
Virtual with Alternate Fingering at Bridge is the last block of the fingering table.

**Sordino.** On the 8 notes the output differs from Sordino off by -25 to -27 dB on the
waveform, which is a low-pass. The partial levels change by -0.0 dB below 150 Hz, -0.1 dB at
150-400 Hz, -0.5 dB at 400-800 Hz, -1.1 dB at 800-1300 Hz and -2.0 dB at 1.3-2.6 kHz in the
first 0.25 s (-1.2 dB at 800-1300 Hz at 0.25-0.75 s: static, and decay is unchanged). The level at
100-200 ms moves by under 0.1 dB, the ripple by 0.0-0.1 dB, the 6 Hz line by 0.0-0.1 dB, balance
and bloom by under 0.05 dB and 0.0 dB. So in pizzicato it is a mute on the
highest partials only, of about 1 dB at 1 kHz. Not checked: higher bands than 2.6 kHz (nothing
above the noise floor in partials), the burst level, bowed modes.

### What was not checked

- Anything by ear. The audition holds six notes by seven bodies. Start with keys 40, 52 and 58
  at velocity 75: compare MILANO V3 against NAPOLI and ELECTRIC for the 285 Hz weight and the
  dip at 600-700 Hz.
- Pizzicato Poly mode (needs overlapping notes), Random Finger beyond the default, legato.
- Whether the body differences exist for velocities under 30 and over 120 on all notes (only
  keys 40, 52, 64 had three velocities).
- Strings for keys 52-61; the string identification above is from key 49 only.
- The 56-80 Hz bin of partials (not sampled), content above 2 kHz in partials (below the floor).

### Reproduce

```sh
# each under: systemd-run --user --scope -q -p MemoryMax=4G -p MemorySwapMax=512M --
uv run --project tools/refgap python -m refgap.probe2 render      # 31 renders, under flock
uv run --project tools/refgap python -m refgap.probe2 bodies      # also: bodies _i0, bands, bands _i0
uv run --project tools/refgap python -m refgap.probe2 onset       # bloom, burst, onset spectrum
uv run --project tools/refgap python -m refgap.probe2 tc
uv run --project tools/refgap python -m refgap.probe2 feat 75,120 mono fing_mid fing_bridge fing_nut
uv run --project tools/refgap python -m refgap.probe2 plots
uv run --project tools/refgap python -m refgap.probe2 audition
uv run --project tools/listen listen build cache/swamprobe2/audition --out cache/listen/take1/bodies
```
