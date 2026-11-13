# SWAM Double Bass: body response and attack, fitted for this synth

SWAM Double Bass 3.0.1 (pizzicato, factory defaults, reverb off) is the owner's reference. These
are black-box measurements of its rendered output only. Tools: `tools/bodyfit/` (see its
README). Plots and tables are under `cache/bodyfit/` and are not committed. No SWAM audio is
committed.

## Summary

- SWAM behaves like a fixed linear body on a string. Its partial levels are explained by a
  per-note level, a string term that follows harmonic number and a body term at fixed frequency;
  the body term found from even and odd semitones separately agrees to 2.1 dB rms, left and
  right channel to 0.7 dB rms.
- The body (SWAM over our bare string) is a plateau from 65 to 120 Hz with peaks near 71 and
  95 Hz, a strong peak at 170 Hz, a deep dip at 270 Hz, peaks at 320, 430 and 540 Hz, and then a
  fall of about 12 dB per octave to 2.5 kHz. A 24-mode bank in `body.rs`'s form fits it to
  0.17 dB rms; 12 modes already fit to 0.7 dB, inside the measurement's own uncertainty.
- The attack differs in two ways. SWAM's string sound starts softer: in the first 5 ms its
  63-250 Hz bands are about 10 dB below ours. And SWAM adds a short noise burst at 4-8 kHz that
  is different on every pluck and grows faster than the pluck with velocity. A 4 ms fade-in of
  the string plus a 4 ms noise burst reproduces both to within a few dB.
- On the owner's four takes, after loudness matching, the fitted body plus attack is within
  1.6 dB of SWAM's long-term spectrum from 63 Hz to 1 kHz and within 3 dB in the 0-80 ms window
  of every band up to 8 kHz. Round 1 was already within 2 dB from 125 Hz to 2 kHz in these octave
  measures; what changes is the resonance structure inside the octaves, the 4-8 kHz attack
  (round 1: 14 dB short at 8 kHz) and the sub-bass (round 1: 16 dB too much below 45 Hz).
- Not checked: whether this sounds like an upright next to SWAM. That is the owner's call, on
  `cache/takes/synth-bodyfit/` against `cache/takes/swam/`.

## Data

Probe MIDI from `bodyfit-probes` (`cache/bodyfit/midi/`), rendered through SWAM and through
our synth with `--set body=0 --set gain_db=-30` (bare string, no tilt, below the limiter):

- `held`: every semitone, written 40..72 (E1..C4 sounding), held 3 s, at velocities 40, 80
  and 120 (99 notes).
- `repeat`: written 45, 52, 57, six identical plucks each at velocity 80.
- `short`: 150 ms notes at velocities 30/70/110/127. Rendered, not analysed in this round.

Each note is analysed on its own (the tools read 0.5-3 s around one note at a time). Per
partial: frequency, complex amplitude every 5 ms by heterodyning, and a straight-line fit of
level in dB from 80 ms to 1.5 s, extrapolated to the onset (so the string's decay is not folded
into the body).

## Is there a fixed linear body?

| Test | Result |
|---|---|
| Stereo | Side (L-R) is 13 dB below mid, correlation 0.98. Body term from L alone vs R alone: 0.73 dB rms apart (max 2.1). The analysis uses the mid channel. |
| Repeatability | Six identical plucks differ by -16 to -26 dB (waveform difference re signal). Per-partial level spread over repeats: 0.02-0.5 dB for harmonics 1-8, median 0.9-1.5 dB over harmonics 1-20. The random part is concentrated in the attack at 4-8 kHz (below). |
| Split half | Body term from even keys vs odd keys: 2.1 dB rms apart (max 4.6), against a body contrast of 4.5 dB rms (45-2500 Hz, affine trend removed). |
| Velocity | Velocity 80 vs 120: 2.0 dB rms apart (max 4.2). Velocity 40 vs 120: 4.5 dB rms (max 13): velocity 40 is 5-8 dB lower at 0.8-1.4 kHz and higher above 1.9 kHz, where its partials are near the noise floor. Either a velocity-dependent brightness or noise; not separated. |
| Variance explained | Weighted rms residual of the level ratio: note + string term 9.4 dB, note + body term 9.7 dB, note + string + body 7.5 dB (medians 5.2, 5.3, 4.0). Both terms are needed. |
| Decay rates | SWAM's partial decay rates follow harmonic number (11.7 dB weighted rms residual), not frequency (16.1 dB): no sign of body modes sharp enough to change decay times. |

So a fixed linear body is a fair model, good to about 2 dB, with velocity 40 the weakest part.

## Separating string from body

Model, in dB, for partial n of note k at frequency f: `L(k, n) = a(k) + b(n) + B(f)`, with
`a` one level per note, `b` a string/excitation term smooth in log n, `B` a body term smooth in
log f (12 nodes per octave, second-difference smoothing, Huber-robust so comb notches do not pull
it). The fit is on the ratio SWAM / our bare string, so `B` is the filter our bare string needs.

What is and is not identified:

- Any trend `c0 + c1 log f` can move between `B` and `a + b` (log f = log n + log f0). The
  convention used: the per-note level `a(k)` has no trend with pitch at any velocity (so the
  synth needs no per-pitch gain fix); that put -2.4 dB per octave into the body. Leaving the
  excitation's own slope untouched instead would tilt the body by a further -2.9 dB per octave.
  The takes check below (long-term spectrum within 1.6 dB from 63 Hz to 1 kHz) supports the
  convention used.
- Above about 2.5 kHz only high harmonics of low notes exist, so harmonic number and frequency
  move together and the split is not identified. The bank holds the 2.5 kHz level flat to 4 kHz
  (low weight) and is checked on the takes instead.
- Below 42 Hz (the lowest fundamental) there are no data; the fit falls at 12 dB per octave.
- Narrow peaks: the target is sampled by the notes' partials (a semitone apart at best) and
  smoothed at 1/12 octave, so a Q above about 10 cannot be seen. Q values are lower bounds.

Guards against string errors leaking into the body:

- Method check: recovering round 1's known body (synth with body vs without) gives 0.58 dB rms
  error 45-3000 Hz (max 4.4 dB at the band edge).
- Synthetic test (`bodyfit.checks`): a body of the measured shape plus a pluck-position change
  (0.22 to 0.15 of the string, 9 dB rms over partials) plus 3.8 dB random scatter, imposed on our
  bare table. The body comes back within 0.93 dB rms (max 2.5); the pluck change leaks 0.91 dB
  rms into the body; the string term picks it up (correlation 0.94).
- Uncertainty: bootstrap over notes gives 1.0-2.5 dB (1 sd) from 45 Hz to 2.2 kHz, 3-5 dB above
  3 kHz, 4-11 dB below 40 Hz.

The string term `b(n)` (SWAM over ours, by harmonic number) is not flat: about +5 dB at
harmonics 4-5 and +7 dB at 9, where our pluck-position comb (pos 0.22) puts its notches, about
-10 dB at harmonics 11-16, and rising to +15 dB at harmonics 40-100. So SWAM's pluck has a
shallower or differently placed comb and more energy at high harmonic numbers. The high-n part
is partly collinear with the unidentified body above 2.5 kHz.

## Body response and main resonances

Plots: `cache/bodyfit/plots/target.png` (method check, SWAM-only body term, target with 2 sd
band), `cache/bodyfit/plots/fit.png` (bank fits and impulse response).

Peaks of the target (`bodyfit.peaks`), level relative to 200 Hz:

| Peak | Level | Notes |
|---|---|---|
| 71 Hz | +3.6 dB (sd 1.7) | Top of the rise from 40 Hz (about 30 dB over 50-67 Hz); start of a plateau |
| 95 Hz | +3.5 dB (sd 1.8) | Plateau 65-120 Hz, shallow dip near 135 Hz |
| 170 Hz | +3.5 dB (sd 1.4) | Q at least 4 |
| 270 Hz | dip, about 25 dB below the 170 Hz peak | |
| 320 Hz | -14.7 dB | Q at least 6 |
| 430 Hz | -14.0 dB | |
| 540 Hz | -10.3 dB | Q at least 8, 11 dB prominence |
| 680 Hz | -18 dB | then about -12 dB per octave to 2.5 kHz |

Sanity check against published double-bass measurements (from memory, not re-read for this
note): the air (Helmholtz) mode is usually reported near 55-70 Hz and the first strong body/top
modes near 100-130 Hz, with further corpus modes between 150 and 300 Hz. The 71 Hz and 95-115 Hz
features and the 170 Hz peak are in those ranges. The steep rise below 65 Hz is what a Helmholtz
resonance with little radiation below it gives.

## Resonator bank

`tools/bodyfit/out/body_modes.json`: parallel TPT SVF bandpasses (unity peak, k = 1/Q) with
signed gains plus a direct path, normalised as `body.rs` does (unit mean power gain over
40 Hz-2 kHz on a log grid). Phase: the magnitude target is made minimum phase, gains are solved
against that complex target (which sets their signs), then frequency, Q and gain are refined on
log magnitude with a small penalty on gain size so pairs of modes do not cancel.

| Modes | Weighted rms error, 42-2500 Hz | Max error | Body impulse response to -40 dB |
|---|---|---|---|
| 8 | 1.29 dB | 4.7 dB | 110 ms |
| 12 | 0.69 dB | 1.8 dB | 75 ms |
| 16 | 0.54 dB | 2.0 dB | 122 ms |
| 24 (delivered) | 0.17 dB | 0.74 dB | 80 ms |
| 32 | 0.11 dB | 0.49 dB | 86 ms |

The target itself is only known to 1-2.5 dB, so 12-16 modes are enough for the measured shape;
24 is delivered because it is still cheap (24 SVFs in f64 per sample per voice) and does not ring
longer. The fitted direct gain is -0.023 and both low-passes went to their 20 kHz bound, so in
effect there is no direct path and no output low-pass.

The 24 modes (also in the JSON):

| f Hz | Q | gain |
|---|---|---|
| 51.0 | 3.43 | +0.3378 |
| 58.7 | 4.73 | +2.7587 |
| 68.2 | 4.26 | -9.0236 |
| 86.7 | 6.11 | -1.9606 |
| 98.6 | 5.43 | +2.7985 |
| 115.6 | 4.49 | +5.3124 |
| 138.9 | 5.94 | +0.5643 |
| 166.9 | 4.65 | +7.0855 |
| 211.7 | 7.67 | -1.6836 |
| 229.1 | 3.65 | -1.2501 |
| 319.0 | 4.33 | +1.4518 |
| 326.8 | 6.08 | -1.1084 |
| 400.9 | 6.08 | +0.5282 |
| 514.9 | 4.58 | +3.1649 |
| 541.5 | 3.37 | -4.1306 |
| 592.7 | 2.92 | +1.4956 |
| 721.8 | 3.92 | -0.3702 |
| 953.3 | 7.70 | -0.1445 |
| 1151.1 | 12.54 | -0.0223 |
| 1292.6 | 4.42 | +0.1193 |
| 1408.6 | 2.00 | -0.3497 |
| 1587.3 | 1.90 | +0.1622 |
| 2599.7 | 6.59 | +0.0050 |
| 3102.2 | 2.37 | +0.0089 |

The modes are a fit to a magnitude curve, not a modal analysis: the 58.7/68.2 Hz pair with
opposite signs makes the steep rise below the air mode, and the 515/542/593 Hz trio makes the
narrow 540 Hz peak. Do not read individual modes as body modes.

## Attack transient

Plot: `cache/bodyfit/plots/attack_bands.png`. Measures (`bodyfit.attack`), per note on the held
probe: octave-band level (63 Hz-8 kHz, causal Butterworth, same filter for both) in windows
0-5, 5-15, 15-40, 40-80 ms after the onset, relative to the broadband level at 100-150 ms.
Subtracting a harmonic model extrapolated back from 80-350 ms was tried first and rejected:
SWAM's partials build up over 20-40 ms instead of starting at full level, so the residual was the
extrapolation error, not a transient.

What SWAM's first 80 ms has, against our bare string through the fitted body:

- Slower start of the string. 0-5 ms, 63-250 Hz bands: SWAM 19-36 dB below the steady broadband
  level, ours 7-24 dB (about 10 dB more). By 5-15 ms the gap is 0-5 dB. The broadband 1 ms
  envelope of SWAM's notes reaches its first maximum 20-42 ms after onset (10-90 % rise 10-26 ms);
  our bare string peaks at 1-4 ms, through the fitted body at 7-16 ms.
- A noise burst at 4-8 kHz. 8 kHz band, 0-5 ms: SWAM -25 to -27 dB (re steady broadband) at
  velocity 120 and -39 to -43 dB at velocity 40, ours -53 to -55 dB. It falls about 11 dB from
  0-5 to 5-15 ms and is gone into the string's own level by 15-40 ms. It is random: across six
  identical plucks the deviation from their mean is -3 to +8 dB relative to the mean at 4-8 kHz
  in the first 15 ms, while at 2 kHz and below it is 7-47 dB under the mean. Relative to the
  string it grows by 13-16 dB from velocity 40 to 120 (pluck amplitude to the power 1.7 already, so about
  force^0.7 on top). It barely depends on pitch (-25 to -27 dB at velocity 120 in all three
  registers).
- More 1 kHz early in high notes (E3-C4): the 1 kHz band from 0 to 40 ms is 5-7 dB above ours. That is a
  pluck/string brightness difference, not body.

Proposed attack model (`tools/bodyfit/out/attack.json`, offline twin
`tools/bodyfit/src/bodyfit/attackmodel.py`):

- Burst: white noise, one-pole high-pass at 4 kHz, one-pole low-pass at 16 kHz, envelope linear
  up over 0.5 ms then exponential decay with a 4 ms time constant, cut after 24.5 ms. Peak level
  0.008 x pluck amplitude (`PLUCK_AMP * force`) x force^0.7. Added after the body (a direct
  finger-noise path; the body's own response above 2.5 kHz is not identified). New noise every
  pluck.
- String fade-in: the string's output (not the loop) times a raised-cosine ramp from 0 to 1 over
  4 ms starting at the pluck pulse, preceded by a 1 ms ramp down (the existing catch ramp).

On the held probe with this model, the 4 and 8 kHz bands in 0-5 and 5-15 ms are 0-8 dB below
SWAM at both velocities (the burst level is set by the takes, below); the 63-250 Hz bands at
0-5 ms are within 5 dB for E2-C4 at velocity 120 and still 7-9 dB high for E1-D#2 at
velocity 40. The burst level was
first matched on the probe at velocity 120 (0.016) and then halved, because on the owner's takes
that level was 6-8 dB too strong at 4-8 kHz; the probe and the takes disagree by that much and
this is not explained.

## Offline audition on the owner's takes

`cache/takes/synth-bodyfit/` (same names as `cache/takes/swam/`): the four excerpts rendered
with `--set body=0 --set gain_db=-24` (`cache/bodyfit/takes-bare/`), then the fitted bank and the
attack model in Python exactly as `body.rs` would run them, loudness-matched to SWAM's mid channel
(integrated LUFS), then a tanh soft limiter above 0.8 like the engine's. Plucks were found from
the bare render (87-167 per take; legato notes get no burst or fade-in). "Before" is round 1
(`cache/takes/synth-r1c/`), loudness-matched the same way. Plot:
`cache/bodyfit/plots/audition.png`.

Long-term octave spectrum, synth minus SWAM, each relative to its own total (mean of 4 takes):

| | 31 | 63 | 125 | 250 | 500 | 1k | 2k | 4k | 8k |
|---|---|---|---|---|---|---|---|---|---|
| before | +16.1 | +1.6 | -0.9 | +0.9 | +0.3 | -0.7 | +3.2 | -18.8 | -62.6 |
| after | -14.4 | -0.8 | -0.2 | +1.4 | +0.7 | +1.6 | +7.3 | +2.5 | +0.9 |

Band levels summed over plucked notes, synth minus SWAM after loudness matching (dB):

| | all | 63 | 125 | 250 | 500 | 1k | 2k | 4k | 8k |
|---|---|---|---|---|---|---|---|---|---|
| before 0-80 ms | +0.9 | +3.8 | +0.4 | 0.0 | +0.5 | -1.6 | +0.3 | -2.4 | -14.4 |
| before 80-400 ms | -0.3 | +0.8 | -0.9 | -0.2 | +1.7 | -0.6 | +0.1 | -1.4 | -11.8 |
| before 400-800 ms | -1.9 | -1.8 | -2.5 | -0.6 | +2.0 | -1.6 | -1.1 | -5.2 | -18.8 |
| after 0-80 ms | +0.2 | +0.5 | -0.1 | +0.5 | 0.0 | 0.0 | +2.8 | +2.4 | +3.0 |
| after 80-400 ms | -0.3 | -1.6 | -0.5 | +1.1 | +1.3 | +1.3 | +2.3 | +0.2 | -10.3 |
| after 400-800 ms | -1.4 | -3.1 | -1.7 | +0.9 | +1.2 | 0.0 | -0.2 | -4.4 | -18.1 |

The 400-800 ms row uses only notes with at least 0.6 s to the next pluck (74 notes over the four
takes).

What still differs:

- 2 kHz octave, long-term +7.3 dB, though the per-note windows show only +2 to +3 dB. The rest
  comes from outside the plucked-note windows (slides, note-offs or overlaps); not traced.
- Late high end: at 400-800 ms SWAM has 4 dB more at 4 kHz and 18 dB more at 8 kHz. Our string
  loses its highs faster than SWAM's (string loss, `brightness`), or SWAM has a sustained noise
  floor there; not separated. Not a body matter.
- Below 45 Hz SWAM has broadband content at about -49 dB re total, ours -60 to -77 dB. Whether
  that is SWAM's fundamental of E1/F1 or a low thump is not identified.
- The attack is matched in band energy per window, not in sound: the noise colour above 8 kHz,
  the burst's exact envelope and the string fade-in shape are guesses that fit these numbers.
- The string term (pluck comb, high-harmonic content) differs from SWAM's (above) and is not in
  this proposal.
- Velocity 40's body differs from velocity 120's above 800 Hz by up to 8 dB; one fixed body is
  used.

## Adopting it in the synth

**Status (round 4): adopted, with differences.** What went in and what differs from the plan
below:

- **Bank.** Adopted as a generated table (`bodyfit.emit` writes `MODES` from
  `tools/bodyfit/out/body_modes.json`; the test `body_matches_fitted_json` holds the running
  filter to the JSON's 48 kHz response within 0.5 dB). No direct path, no tilt, same
  normalisation, modes at or above 0.45 fs get gain 0 (instead of clamping their frequency).
  **Differs:** the bank is not the 24 rows above. Played through the synth, they left the takes
  4 to 5.6 dB too bright from 1.26 to 2 kHz and 15 to 30 dB short below 45 Hz, on the owner's
  takes and on the held-out SWAM renders alike. The shipped bank keeps those 24 modes under one
  common gain (copy: `body_modes_probe.json`) and adds four (24.5, 55.8, 1424 and 5325 Hz),
  fitted by `fit.py --correct takes_correction.json --extend 4` to the probe target corrected by
  the measured error. Third-octave LTAS against SWAM on the takes: 1.9 dB rms (waveguide), 1.8
  (FD); 2 kHz third still +3.9 / +2.0, 49 Hz -4.6 on both.
- **Test.** Changed as suggested (71 > 50 Hz, 170 > 135 Hz, 170 Hz > 4 x 270 Hz).
- **String fade-in.** Adopted on the waveguide as described (`PLUCK_RISE_S = 0.004`). Longer
  rises (10, 20 ms) did not lower the takes' crest factor, so it stays 4 ms.
- **Noise burst.** Adopted as described, in the engine (one `Burst` per string, started on
  each `Pluck`, added after the bank inside the body amount). Peak
  `0.008 * 0.45 * 1.06 * force^1.7` (1.06 is the default pluck angle's gain). Same on both
  cores. It measures about 3 dB stronger than SWAM's on the takes (-47.9 / -49.3 dB against
  -51 / -52, 4-8 kHz re 100-150 ms); not trimmed.
- **FD core (not in the plan).** The FD string was 15 to 32 dB darker than the waveguide above
  500 Hz, so the bank alone left it 11.5 dB rms off SWAM. Its pluck release went from 1 ms to
  0.3 ms and `Switch` runs its output through a fitted shelf match (`fd::CoreMatch`) to the bare
  waveguide's spectrum; `PLUCK_GAIN_DB` was refitted with a peak cap. See
  `docs/architecture.md`.
- **Level.** `OUTPUT_TRIM` is +14.05 dB: the takes are within 1 dB of SWAM on both cores.
  **Not met:** the takes' crest factor is 2.1 to 3.3 dB over SWAM's on three of four (both
  cores), and on FD overlapping hard notes on keys 52/53 pass the limiter knee by up to 1.2 dB.
- **Not done:** the pluck width and loading time are unchanged (3 ms from the interpreter); the
  non-harmonic residual is still 5 to 9 dB below SWAM's.

The original plan:

`crates/dsp/src/body.rs`:

1. Replace `MODES` with the 24 rows above (frequency, Q, gain). The SVF prewarps each mode, so
   the table holds at 44.1, 48 and 96 kHz; the `min(0.45 fs)` clamp is unchanged.
2. Set `DIRECT` to 0.0 (fitted -0.023) and drop the direct path's low-pass, or keep
   `DIRECT = -0.023` with `DIRECT_LP_HZ` at 20 kHz; the difference is under 0.1 dB.
3. Remove `TILT_HZ` and the two output one-poles: the fitted bank already contains SWAM's tilt.
4. Keep the normalisation (unit mean power gain, 40 Hz-2 kHz). The response falls 34 dB from
   100 Hz to E1's fundamental (41.2 Hz) and 18 dB from 1 kHz to 5 kHz.
5. The test `body_has_air_and_top_peaks_below_200_hz` must change: with this body
   |H(64 Hz)| < |H(85 Hz)| (both on the plateau). Suggested: |H(71)| > |H(50)| (air-mode rise),
   |H(170)| > |H(135)| and |H(170)| > |H(270)| (170 Hz peak, 270 Hz dip).
6. Output level: the bare-string-to-body level changes; re-check the engine's `OUTPUT_TRIM`
   against SWAM's loudness on the takes as before.

Attack (`crates/dsp/src/waveguide.rs` and the body/engine):

1. String fade-in: in the waveguide, multiply the core's output (not the value written into the
   delay line) by a gain that is ramped to 0 over the existing `CATCH_RAMP_S` pre-delay before a
   pluck and then rises as a raised cosine to 1 over 4 ms from the pulse start
   (`PLUCK_RISE_S = 0.004`). On a pluck from silence it is just the 4 ms rise.
2. Noise burst: on each `Pluck`, start a burst with peak `0.008 * PLUCK_AMP * force *
   force^0.7` (white noise from a seeded per-voice generator, one-pole high-pass 4 kHz, one-pole
   low-pass 16 kHz, 0.5 ms linear attack, 4 ms exponential decay, stop after 24.5 ms) and add it
   to the body's output. The core already sees the force; it can expose the burst sample next to
   the bridge force, or the body can take a `pluck(amp)` call from the engine.
3. Keep `PLUCK_WIDTH_S`; the early 1-2 kHz excess of high notes and the comb difference are left
   for the string round.

Then render the takes with the synth itself and compare against `cache/takes/synth-bodyfit/`
(the offline version) before asking the owner to listen.
