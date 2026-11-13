# SWAM pizzicato onset: what makes it sound upright

Black-box measurements of SWAM Double Bass 3 (pizzicato) against our FD string, and tests of
onset mechanisms on a Python copy of the FD string. Tools: `tools/attack/`. Bulk output and the
reference audio: `cache/attack/` (not committed).

## Summary

- Round 2 (after an independent check failed round 1) found the mechanism for most of the bloom:
  **the body rings up**. SWAM's partials peak 20-40 ms after the onset because the body's
  resonances need time to build; our fitted body bank has mode Q of 2-8, too damped to ring.
  Doubling every mode's Q (gains kept) moves the per-partial peak times to SWAM's, on held-out
  notes as well as on the fit notes (details below).
- The second part is **how the finger lets go**. A finger that pulls the string slowly (100 ms,
  the "sticking" phase) and then slips off in 2 ms gives per-partial envelope shapes closer to
  SWAM's than today's 3 ms push and 1 ms release.
- **Pluck noise** is a separate, random 4-8 kHz burst in the first 5 ms. A noise burst of the
  bodyfit kind, new noise each note, matches SWAM's level and timing within 2-5 dB and 1 ms.
- **Upper partials die too slowly** in ours. More high-frequency string loss (T60 at 2 kHz 0.3 s)
  helps a little; a second, lossier polarisation helps a little more. Both leave most of the gap.
- **The technique is fine.** FD string plus modal body can do all of this. What is missing is a
  body bank that rings (higher Q, and mode frequencies that match the real body), a sticking
  pluck, a noise burst, more HF string loss, and tension modulation for the sharp start of hard
  notes.
- Round 1's recommended set (fast pluck, +18 dB shelf) was wrong: it was not closer to SWAM in
  timing and its envelope shapes were worse. It is withdrawn.
- Not fixed: the broadband time to first peak is not measurably closer (it depends on which
  partials land on which body mode, and our modes are not SWAM's); upper partials still lack
  SWAM's bright start and quick darkening; at keys 61-70 the new pluck makes a body knock
  7 dB above SWAM's.
- Not checked: whether the new notes read as upright to the owner.

Audition (loudness-matched, peaks at or below -1 dBFS, 24-bit):

- `cache/attack/audition/{swam,current,recommended}/note_kKK_vVV.wav`: written keys
  40, 46, 49, 52, 55, 61, 64, 70 at velocity 60 and 120. "recommended" is now the round-2 set
  (`audition.RECOMMENDED`).
  - Each clip is set to -20 LUFS, then the three files of a clip are scaled down together if a
    peak would pass -1 dBFS. So keys 61 and 70 sit at -21 to -26 LUFS. The three files of a clip
    stay within 1.1 dB of each other (the meter's absolute gate treats quiet tails differently
    once a set is scaled down). Loudness differences between velocities are removed.
- `.../phrase10.wav`: the first 10 s of `corpus/takes/2026-11-12_s_take1_a.mid`, all three cut
  to 11.5 s.
  - SWAM plays the full MIDI, bends and legato included.
  - The models pluck every note separately, damp it over 60 ms at note-off, and ignore bends and
    pedal.

## Round 2: response to the independent check

The check scored round 1 with its own metrics (`tools/attack/src/attack/onsetm.py` is a copy,
with one change: the onset is found on a 30 Hz causal high-pass, so a sub-audible swell cannot
move it). Per note:

- `tpk_bb`, `rise_bb`: broadband time of the first maximum, and its 10-90 % rise, in ms.
- `tpk_p`, `rise_p`: the same per partial (1-8), median |error| over partials.
- `penv`: rms dB error of partials 1-12 over 0-150 ms, each re its own 120-200 ms level.
- `hf_0_5`: 4-8 kHz level in 0-5 ms re the steady level; `hf_t`: time of its peak.
- `sl_hi_e`, `sl_hi_l`: decay slope of partials 5-12 at 60-250 ms and 300-800 ms, dB/s.

Every round-2 run used `tools/bodyfit/out/body_modes.json` as it stood on 2026-11-12 (28
modes, uncommitted edits by another agent included); a later refit will change these numbers.

Search: `tools/attack/src/attack/search.py`. Fit half: written keys 40, 46, 52, 58, 64, 70 at
velocities 30/60/90/120 (24 notes). Score half (never used to choose): keys 43, 49, 55, 61, 67
at the same velocities plus the check's six new notes (42/45, 47/100, 51/75, 57/50, 63/110,
68/85; `cache/attack/heldout_swam.wav`), 26 notes.

Mechanisms, fit half, median |error| (current model first). Rows with blank cells are exploratory
runs scored before the onset high-pass was added (it changed the current model's row by under
0.5 ms); the full rows use the final scorer.

| Config | tpk_bb | rise_bb | tpk_p | rise_p | penv | hf_0_5 | sl_hi_e |
|---|---|---|---|---|---|---|---|
| current | 12.0 | 9.7 | 15.0 | 9.8 | 4.6 | 59 | 44 |
| round-1 recommended | 20.5 | 14.4 | 10.0 | 7.5 | 5.9 | 38 | 38 |
| body Q x2 alone | 5.8 | 4.2 | 8.8 | 6.2 | 4.5 | 60 | 44 |
| sticking pluck (100 ms pull, 2 ms slip) + burst | 9.8 | 8.3 | 13.1 | 8.6 | 3.4 | 4 | 47 |
| sticking pluck, slip 1 / 3 / 5 / 10 ms | 10 / 6.5 / 12 / 9.7 | | | | 4.6 / 3.5 / 6.1 / 9.9 | | |
| pull 50 / 200 ms, slip 2 ms | 16 / 11 | | | | 15 / 3.4 | | |
| uniform fade-in 15 / 30 ms (not physical; a test of "is it just a ramp") | 15 / 17 | | | | 5.0 / 6.8 | | |
| Q floor 10 / 15 / 25 on every mode | 4.7 / 4.0 / 5.8 | | | | 3.8 / 4.3 / 5.0 | | |
| Q x2 below 150 Hz, x3 above | 7.0 | | | | 4.0 | | |
| second polarisation, lossy (T60 0.4 s, 0.1 s), weight 3 | 12 | | | | 6.7 | | 31 |
| **recommended**: sticking pluck + body Q x2 + T60(2 kHz) 0.3 s + EA 5e5 N + burst | 5.0 | 3.8 | 7.5 | 5.3 | 3.5 | 4 | 42 |
| recommended + lossy second polarisation (T60 4 s / 0.08 s, +3 cents, weight 1) | 5.2 | 5.4 | 8.1 | 4.2 | 3.5 | 6 | 33 |

Recommended against current, paired over notes: mean of (|rec error| - |current error|) with a
bootstrap 95 % interval; negative means closer to SWAM.

| Metric | Fit half (n=24) | Score half (n=26) | Score half, median \|err\| current -> rec |
|---|---|---|---|
| tpk_bb (ms) | -7.6 [-13.2, -2.4] | +3.5 [-0.4, +8.1] | 4.0 -> 3.5 |
| rise_bb (ms) | -4.8 [-8.2, -1.6] | +3.3 [+1.3, +6.2] | 3.4 -> 5.0 |
| tpk_p (ms) | -4.7 [-7.2, -1.9] | -3.3 [-4.3, -2.3] | 11.3 -> 7.5 |
| rise_p (ms) | -3.4 [-5.9, -0.9] | -0.6 [-1.8, +0.6] | 5.4 -> 6.9 |
| penv (dB) | -1.0 [-1.4, -0.5] | -0.5 [-0.9, -0.1] | 5.0 -> 4.5 |
| hf_0_5 (dB) | -52.6 [-56.2, -48.9] | -52.8 [-56.3, -49.1] | 59 -> 5 |
| hf_t (ms) | -1.0 [-1.9, -0.1] | -2.4 [-3.4, -1.3] | 2.3 -> 0.5 |
| sl_hi_e (dB/s) | -3.2 [-12.1, +5.5] | -4.7 [-9.2, +0.6] | 41 -> 34 |

The check's own scripts, rerun on the new audition files and its six held-out notes:

- per-partial peak time: audition -4.0 ms [-7.0, -0.6], held-out -4.2 ms [-5.6, -2.9]; pooled
  signed error of partials 1-8 went from -15.8 ms (peaking too early) to -6.0 ms.
- `penv`: audition 5.05 -> 3.84 dB median (closer on 13/16), held-out 4.38 -> 3.61 (5/6).
- 4-8 kHz in 0-5 ms: median |error| 60 -> 3.7 dB (audition), 58 -> 2.5 dB (held-out).
- broadband peak and rise: no measurable change (audition -1.4 ms [-8.2, +4.3], held-out
  +5.4 ms [-4.8, +21.4]); per-partial rise: no measurable change.
- early decay of partials 5-12: median |error| 23 -> 20 dB/s (audition), 44 -> 36 (held-out).

Why the broadband peak does not follow: SWAM's broadband peak time is erratic from key to key
(key 49: 11 ms; key 58: 49-54 ms; key 64: 39-49 ms). With a ringing body the peak lands where a
low partial sits on a body mode. Ours now rings, but at our fitted mode frequencies: key 49
(69 Hz) sits on our strongest mode (68 Hz) and peaks at 58-69 ms against SWAM's 11; key 58
(117 Hz) peaks at 16 ms against SWAM's 53. The fit half improved because keys 46 and 64 happen to
line up. A body refit that gets the mode frequencies right is the fix; it was not done.

Checks on the new model:

- Onset waveforms: `cache/attack/plots/r2_onset_waveforms.png`. Partial envelopes:
  `cache/attack/plots/r2_partials_v60.png`.
- First 15 ms peak re the 100-200 ms rms (a thump or knock): SWAM 2-12 dB; recommended within
  3 dB of SWAM up to key 55 but 13.7-19.3 dB at keys 61 and 70 (SWAM 6.7-11.7). That is the
  string's static bridge force dropping at the release, rung through the sharper low body
  modes; it may be heard as a knock on high notes.
- The 100 ms pull leaks a sub-audible swell (mostly below 20 Hz) through the lowest body mode:
  -25 to -44 dB re the steady level in the 30 ms before the release, against about -95 dB in
  SWAM.
- Tension limit: the Kirchhoff-Carrier factor is now soft-limited (tanh) to 0.9 of what the
  grid margin allows (`fdx.run(gmax=...)`). `attack.stability`: 8 N pulses for 20 s, then 5 s
  of silence, EA 5e5 N, margin 1.1. Without the limit, key 70 with alternating pulses every
  30 ms diverges, and same-sign or random pulses every 75 ms reach g - 1 = 0.46-0.47. With
  it, every run stays finite, g - 1 stays at or below 0.19, max bridge force 18 N, and the
  sound decays in the silence. Key 40 never got near the limit (g - 1 at most 0.10).

What round 1 got wrong, from the check:

- Its "recommended" set had no noise burst in the audition (the config never set it). Fixed.
- Its +18 dB high shelf is a static EQ. It cannot make a time-varying bloom, and it made the
  per-partial shapes worse. Withdrawn.
- Its glide calibration used EA 3.5e5 N while the text said 5e5-7e5. Round 2 uses 5e5.
- The phrase files had different lengths (SWAM 14.5 s, models 11.5 s). All are 11.5 s now.
- `fdx.py` cited an `energy_check` that does not exist. The docstring now says what was
  measured instead: a lossless run's bridge-force rms drifts by 0.2-0.3 % over 20 s.
- The Wollman et al. citation was misattributed (corrected below).

## What was measured (SWAM)

Probes are in `tools/attack/src/attack/probes.py`. The grid covers written keys 40-70 every 3
semitones at velocities 30/60/90/120, each note held 1.5 s. The repeat probe plays 6 plucks each of
(40, 90), (52, 90), (64, 90) and (52, 30). Analysis code is in `analyse.py`, `early.py` and
`score.py`. The partial-envelope fit was checked on synthetic notes: 50 % time error has a median of
0.2 ms at 41 Hz and 0.0 ms at 233 Hz, and a 0.0040 glide was recovered as 0.0042.

| Quantity | SWAM | Current FD model |
|---|---|---|
| Onset latency re MIDI | 13.5 ms (key 40) to 7.4 ms (key 70) | n/a |
| 3-10 kHz level, 0-5 ms, re steady | -23 to -29 dB (vel 120); -34 to -45 dB (vel 30) | about 50 dB lower |
| HF lead over the low band (10 % times) | 4-7 ms at low keys, about 2 ms at key 70 | about 2 ms less |
| Bloom (level 30-50 ms minus 4-12 ms), key 52, vel 30/90/120 | +5.2 / +4.0 / +2.6 dB | +6.2 at every velocity |
| Bloom, key 64 | +6.1 / +4.6 / +2.9 dB | +1.5 |
| Bloom, key 70 | -0.7 / -2.4 / -4.0 dB | -9.8 (starts too loud) |
| Bloom, keys 40-49 | about +1 dB | +3.5 to +4.0 |
| Partials 5-12 at 15 ms re 120-150 ms (median) | +12 to +30 dB (vel 40), 0 to +9 dB (vel 120) | +2.5 to +5 dB at every velocity |
| T60 of partials 5-12, vel 30, keys 46-64 | 0.35-1.2 s | 1.6-4.7 s |
| T60 of partial 1, keys 64/70 | 2.3 / 1.4 s | 3.7 / 3.9 s |
| Early pitch glide (20-100 ms vs 0.8-1.2 s), vel 120, keys 46/52/64 | +20 / +28 / +15 cents | about 0 |
| Same glide, vel 30 | +9 / +6 / 0 cents | about 0 |
| Repeat spread: bloom, front level, spectrum | 0.02-0.05 dB, 0.04-0.08 dB, under 0.7 dB | deterministic |
| Repeat spread: first 4 ms waveform correlation | 0.04-0.91 (mean 0.66-0.91) | 1.0 |

- **Spectral balance** (`plots/spectra_swam_current_recommended.png`). At 5-35 ms, SWAM's partials 4-12 are
  15-40 dB above ours. By 0.8-1.1 s, SWAM at velocity 30 is darker than ours above partial 4,
  and SWAM at velocity 120 is brighter. Our spectrum does not change with velocity.
- **Bloom** is mostly a body effect on the fundamental at mid keys:
  - it does not grow with the period, and it is erratic from key to key;
  - partial 1 at 15 ms re steady reads -3.6, +5.7, -3.5 and +9.7 dB at keys 55, 56, 58 and 60;
  - but it shrinks with velocity, because the brighter, fast-decaying upper partials fill the
    first 12 ms of a hard note.
- **Two-stage decay**: upper partials fall at -50 to -150 dB/s over 60-250 ms, then at -20 to
  -90 dB/s.
- **Pluck noise** is broadband with most of its energy in 3-10 kHz. It is random from pluck to
  pluck, scales with velocity, and starts with the onset. It is most of the "pluck" heard before
  the tone.
- **Body thump**: no separate low, pitch-independent thump was found in the onset waveforms. The
  residual spectra (`cache/attack/tables/swam_grid.pkl`, `res_spec`) were not analysed in detail.

## Literature (what sources say, then inference)

- Chadefaux et al. 2012, JASA 131(1), harp plucking
  ([pdf](https://www.lam.jussieu.fr/Membres/LeCarrou/Articles/A5_Chadefaux_HarpPluckingDescription.pdf);
  [modelling](https://www.lam.jussieu.fr/Membres/LeCarrou/Articles/A6_Chadefaux_HarpPluckingModeling.pdf)).
  - The finger sticks for 56-431 ms, then slips off in 1.2-6.1 ms.
  - Finger force reaches about 15 N.
  - The finger's width acts as a low-pass at c/(2 width).
  - The initial polarisation of the string matters.
  - The paper cites a guitar slip of about 0.5 ms (Pavlidou).
- Double decay ([JOS](https://www.dsprelated.com/freebooks/pasp/String_Coupling_Effects.html)):
  two polarisations meeting the bridge with different admittance give a fast decay followed by
  a slow one (JOS credits Weinreich). The
  [KTH Weinreich page](https://www.speech.kth.se/music/5_lectures/weinreic/weinreic.html) as
  linked only says that strong string-bridge coupling gives a loud, quickly decaying sound and
  weak coupling a quiet, sustained one; it does not discuss polarisations.
- JOS on bridge admittance and a separate radiation filter
  ([CCRMA](https://ccrma.stanford.edu/~jos/pasp05/Building_Synthetic_Guitar_Bridge.html)).
- Richardson et al., IOA, on plucked-string sound
  ([pdf](https://www.ioa.org.uk/system/files/proceedings/be_richardson_sah_bryant_j_rolph_w_weston_plucked_string_sound_analysis_and_perception.pdf)):
  the sound is string partials shaped by the body, plus short body transients.
- Wollman et al., ISMA 2010
  ([pdf](https://www.phys.unsw.edu.au/jw/reprints/WollmanISMA2010.pdf)), on torsional modes of a
  bowed double-bass string: when the body radiates sound effectively, the string's transverse
  (translational) waves have a lower quality factor; the torsional modes measured had Q of about
  15-20. It is about bowing, not pizzicato, and says nothing about the Q of the body's own
  resonances. (Round 1 wrongly cited it as saying the body's resonances have low Q.)
- Guettler, Buen & Askenfelt, double bass on a stage floor
  ([pdf](https://www.ioa.org.uk/system/files/proceedings/k_guettler_a_buen_a_askenfelt_an_in_depth_analysis_of_the_double_bass-stage_floor_contact.pdf)):
  high bridge mobility.
- Ducceschi & Bilbao, double-bass string collisions with the fingerboard
  ([DAFx](https://dafx.de/paper-archive/details/VW3ckMHQUdwpOen-KsadwA)).
- Brown 2004, a double-bass dissertation
  ([pdf](https://doublebassblog.org/downloads/2004_Brown_WEB_Dissertation.pdf)).
- Woodhouse 2004, "On the synthesis of guitar plucks", Acta Acustica 90 (not read).

Inference, not from a source:

- What separates an upright onset from an electric bass is mainly these four:
  - the finger lets go quickly, which gives a bright start;
  - the string has strong frequency-dependent loss and the bridge is mobile, so the upper partials
    die quickly;
  - tension modulation at pizzicato amplitudes gives the velocity-dependent sharp start;
  - finger and string noise.
- An electric bass has a rigid bridge, steel strings with low loss, and a pickup in place of a
  radiating body. That matches our current model.
- Round 2: the bloom behaves like body resonances ringing up (a resonance of quality Q at f
  builds over about Q/(pi f)): raising the bank's Q moves the per-partial peaks onto SWAM's, and
  SWAM's per-partial rise falls with partial frequency (median 24 ms below 150 Hz, 6 ms at
  600-1200 Hz, from the check's 232 partials). A real upright's top and air modes ring like
  this; an electric bass has no radiating body, so it has no bloom. This is inference from the
  measurements, not from a source.
- We cannot tell from outside whether SWAM's bloom comes from string-body coupling or from a
  filter. In our tests, an energy-consistent two-way coupling to 4 body modes did not move the
  bloom error. It got worse as the mode masses got lighter: front error 4.7 / 6.3 / 12 dB at
  3 / 1 / 0.3 kg.

## Mechanism tests (round 1)

Round 1 tables use `score.py`'s metrics, not the check's. Its "recommended" row is withdrawn
(see round 2).

Code:

- `fdx.py`: the FD string, with two polarisations, a modal bridge and tension modulation, in numba.
- `synth.py`: the configs, plus the fitted body bank.
- `experiments.py`: scoring.

Configs were chosen on the fit half (keys 40, 46, 52, 58, 64, 70, 4 velocities each) and scored on
the held-out half (keys 43, 49, 55, 61, 67).

Error measures, model against SWAM:

- `penv`: rms dB of the envelopes of partials 1-12 over 0-150 ms, each re its own 120-150 ms level.
- `bloom` and `front`: rms dB error of the bloom, and of the 4-12 ms level re 100-150 ms.
- `|tpk|`: median absolute error of the broadband time to peak, in ms.
- `hi0-5`: model minus SWAM, 3-10 kHz level in 0-5 ms.
- `spE` and `spL`: rms dB of partials 2-12 re partial 1, at 5-35 ms and 100-150 ms.

Fit half, selected rows:

| Config | penv | bloom | front | \|tpk\| | hi0-5 | spE | spL |
|---|---|---|---|---|---|---|---|
| current (3 ms load, 1 ms release, pos 0.22 L, rigid bridge) | 3.48 | 4.24 | 4.46 | 8.0 | -52.4 | 19.9 | 15.8 |
| stopgap (4 ms fade + bodyfit burst) | 3.62 | 3.68 | 3.59 | 7.5 | -1.9 | n/a | n/a |
| load 12 ms | 3.63 | 10.3 | 9.1 | 7.5 | -88 | n/a | n/a |
| static pre-load, release 5 ms | 2.06 | 5.63 | 8.54 | 9.0 | -80 | n/a | n/a |
| body Q x2 / x4 | 4.14 / 3.89 | 3.70 / 3.91 | 3.87 / 5.40 | 4 / 29 | n/a | n/a | n/a |
| bridge coupling, 4 modes, 1 kg | 4.30 | 4.10 | 6.31 | 14 | n/a | n/a | n/a |
| 2 polarisations, theta 0.5 rad, coupled bridge, rad weight 0.3 | 4.19 | 4.08 | 5.85 | 14 | n/a | n/a | n/a |
| pos 0.4 m absolute | 3.42 | 2.37 | 2.71 | 6.0 | -48 | n/a | n/a |
| tension modulation alone, EA 3.5e5 N | 3.60 | 4.06 | 4.30 | 8.0 | -49 | n/a | n/a |
| load 1 ms + T60(2 kHz) 0.3 s + 18 dB shelf | 3.69 | 2.43 | 3.15 | 14.5 | -36.3 | 13.8 | 13.8 |
| **recommended** (below) | 3.76 | 1.69 | 2.52 | 13.0 | -30.4 | 12.3 | 13.4 |

Held-out half:

| Config | penv | benv | bloom | front | \|tpk\| | hi0-5 | spE | spL |
|---|---|---|---|---|---|---|---|---|
| current | 4.16 | 1.47 | 3.80 | 4.03 | 30 | -53.0 | 21.4 | 15.7 |
| stopgap | 4.16 | 1.36 | 3.64 | 3.74 | 29 | -2.7 | 20.9 | 15.9 |
| recommended | 4.34 | 1.42 | 2.26 | 3.18 | 41 | -31.0 | 12.5 | 13.3 |

The full table is printed by `experiments table`. Plots:

- `plots/env_v30_current_recommended.png` and `plots/env_v120_current_recommended.png`;
- `plots/spectra_swam_current_recommended.png`;
- the earlier SWAM-only plots in `cache/attack/plots/`.

Notes on the tests:

- **Release from a static pre-load** fits the partial envelopes best (penv 2.06). It also makes a
  bridge-force step, a thump that SWAM does not have, and that wrecks the front level.
- **Fixed pluck position** is a problem. With the pluck at a fixed absolute position, the comb
  notches move onto low partials (for example partial 5 at key 64 and partial 3 at key 58). SWAM's
  spectra show no comb at all.
  - SWAM's tonal part repeats exactly, so this is not per-note position jitter. Its excitation is
    smoother than a point pluck.
- **Tension modulation** with EA = 3.5e5 N and the current pluck reproduces SWAM's glide:

  | Key | Velocity | Model (cents) | SWAM (cents) |
  |---|---|---|---|
  | 46 | 120 | 21.8 | 20.2 |
  | 52 | 120 | 30.0 | 28.3 |
  | 64 | 120 | 24.7 | 15.3 |
  | 46-64 | 30 | 0-1 | 0-9 |

  - With the recommended, smaller-amplitude pluck the glide drops to 4-13 cents, so EA should be
    refit to roughly 5e5-7e5 N.
  - A bridge drive from the tension change (break-angle term) added little and moved the time to
    peak. It is not recommended yet.
- **Not reproduced**: at velocity 120, SWAM's upper partials hold level or rise over 60-250 ms.
  Tension modulation as modelled does not do this. It may need fingerboard collision or a stronger
  nonlinear coupling, and that was not tested.

## Recommendation for the Rust FD core (in order)

Round 2 replaces round 1's list.

1. **A body bank that rings.**
   - Stand-in tested: every mode's Q x2, peak gains kept (`body_filter(qmul=2)`). This is what
     moved the per-partial peaks onto SWAM's.
   - The real fix is a refit of `tools/bodyfit` with fewer, sharper modes, scored on onset
     timing per key as well as on the steady spectrum, so that the mode frequencies are SWAM's.
     Today's fit (28 modes, Q 1.5-12.5) smooths the response and puts the strongest mode at
     68 Hz, which makes key 49 bloom where SWAM does not.
   - Cost: none at run time (same bank, new constants).
2. **A sticking pluck.**
   - The finger pulls the string over 100 ms (raised cosine, the string moves with it), then
     slips off over 2 ms (raised cosine). Today: a 3 ms push and 1 ms release.
   - The pull starts 100 ms before the note sounds, so the engine needs 100 ms of look-ahead,
     or the pull can be shortened: 50 ms was much worse here (penv 15 dB), 200 ms about the
     same as 100 ms.
   - At keys 61-70 it makes a body knock about 7 dB above SWAM's (see the checks above); a
     slower slip at high keys or the body refit may cure it. Not tested.
   - Cost: constants and a longer force profile.
3. **Pluck noise burst.** Keep the bodyfit burst (4-16 kHz noise, 0.5 ms attack, 4 ms decay),
   new random noise each note, velocity-scaled. It matches SWAM's 4-8 kHz level within about
   3 dB and its timing within 1 ms. Cost: negligible.
4. **More HF string loss.** T60 at 2 kHz from 1.0 s to 0.3 s on every string. Cost: constants;
   the grid gets slightly coarser.
5. **Tension modulation** (Kirchhoff-Carrier), EA 5e5 N, grid margin 1.1, with the tanh limit
   on the tension factor at 0.9 of the margin. It gives hard notes SWAM's sharp start (15-28
   cents). Cost: about +50-80 % on the string core.
6. **Optional: a second, lossier polarisation** (T60 4 s at f0, 0.08 s at 2 kHz, +3 cents,
   weight 1). On the score half it moves the early decay of partials 5-12 from 34 to 29 dB/s
   median |error| (interval includes no change) and the late decay from 18 to 15 dB/s
   (-2.1 [-3.7, -0.3]); everything else is unchanged. It costs a second string. Build it only if the owner hears the upper partials as lasting too long after 1-5.

Not recommended: two-way bridge coupling, the +18 dB shelf, fixed pluck position in metres,
uniform fade-ins (a fade-in of 15-30 ms made the envelope shapes worse than the body change).

The technique (FD string plus modal body) is right. The bloom comes from the body bank being
too damped and in the wrong places, not from the string scheme.

## Unknowns and what needs the owner's ear

- Whether the recommended notes and the phrase read as upright, and whether the bloom now
  sounds like SWAM's.
- Whether the knock at keys 61-70 is audible and objectionable.
- Upper partials (5-12) still lack SWAM's bright start and quick darkening over 60-250 ms
  (median slope error 20-36 dB/s). The second polarisation closes only a little of it.
- The broadband time to first peak is not closer, because our body modes are not at SWAM's
  frequencies. Needs the body refit.
- Per-partial 10-90 % rise is not measurably closer (the check's estimator resolves about 5 ms).
- Legato, bends and the phrase were not modelled; the models' phrase is plucked notes only.
- The residual spectra (looking for a low thump) and the noise spectrum by velocity were only
  partly analysed.

## Reproduce

```
cd tools/attack   # uv project; everything runs from the repo root with --project tools/attack
uv run --project tools/attack python -m attack.probes
# render cache/attack/midi/{grid,repeat}.mid with tools/swam/render.py
uv run --project tools/attack python -m attack.experiments ref-features
uv run --project tools/attack python -m attack.experiments run NAME '{json}' --half fit
uv run --project tools/attack python -m attack.experiments table
uv run --project tools/attack python -m attack.audition phrase-midi   # then render it with SWAM
uv run --project tools/attack python -m attack.audition write
# round 2
uv run --project tools/attack python -m attack.search ref
uv run --project tools/attack python -m attack.search run NAME '{json}' --half fit
uv run --project tools/attack python -m attack.search cmp current NAME --half score
uv run --project tools/attack python -m attack.stability
uv run --project tools/attack python -m attack.r2_plot
```

Run the heavy steps under a memory-limited scope, as the repo's AGENTS.md says.
