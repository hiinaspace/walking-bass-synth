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
