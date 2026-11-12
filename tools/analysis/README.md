# bassmeter

Numeric checks for rendered plucked double-bass audio (mono WAV, E1 = 41.2 Hz up to about G3),
so an agent can verify a physical model before the owner listens. Estimators are validated
against synthetic signals with known ground truth: run `bassmeter selftest` and read
[SELFTEST.md](SELFTEST.md).

```
uv run --project tools/analysis bassmeter selftest [--out DIR]
uv run --project tools/analysis bassmeter measure render.wav [--midi in.mid [--transpose -12]] [--ref ref.wav] --out DIR
uv run --project tools/analysis bassmeter compare DIR_A/metrics.json DIR_B/metrics.json
```

`selftest` exits non-zero if any graded error exceeds its threshold (f0 1 cent, per-partial T60
10 %, B 20 %, glide tracking 3 cents, plus onset, click, attack and loudness checks) and
rewrites `SELFTEST.md`.

## measure

Writes `DIR/metrics.json` and `DIR/report.png`; prints a one-line-per-note summary.

* Segmentation: with `--midi`, MIDI onsets snapped to a detected audio onset within -30..+150 ms
  (the audio onset delay is recorded as `onset_delay_ms`); the nominal pitch is the MIDI note
  plus `--transpose` (default -12, the corpus convention: written 40 sounds E1).
  Without MIDI, detected onsets, and the nominal pitch is the nearest 12-TET note to the
  measured f0 (so `f0_cents_error` is then only a deviation from the nearest semitone).
* Per note: `f0_hz`, `f0_cents_error`, `inharmonicity_B` (joint fit of f_n = n f0 sqrt(1+B n^2)
  over up to 24 partials), `partials[]` 1..20 with `t60_s` (and `t60_early_s`/`t60_late_s` when
  a two-exponential model is clearly better), `attack_10_90_ms` (+ `attack_resolved`),
  `centroid_0_50ms_hz`, `centroid_50_500ms_hz`, `sample_peak_dbfs`, `true_peak_dbfs`,
  `integrated_lufs` (pyloudnorm; notes shorter than 0.5 s are zero-padded, flagged), and with
  MIDI `release_20db_ms` / `release_40db_ms` after note-off.
* Whole file: `ltas` (1/6-octave centres 30 Hz-8 kHz, band power in dB re full scale, silent
  frames excluded), `dc_offset`, `finite` (NaN/Inf count; analysis continues with them zeroed),
  `clicks` (times), `level` statistics (with whole-file `integrated_lufs` and 4x-oversampled
  `true_peak_dbfs`), `f0_track` (10 ms hop, Hz and cents) and `slides`
  (intervals where f0 moves faster than 300 cents/s). The f0 track is blanked from 30 ms before
  to 80 ms after each onset, where a pluck makes the heterodyne phase meaningless.
* `--ref`: ref is level-matched (RMS over active frames) and aligned at the first onset.
  `ref_comparison` has multi-resolution STFT distances (FFT 512..8192), log-mel distance, and
  the per-register LTAS difference in dB (test minus ref). Reference audio stays out of git
  (see repo AGENTS.md).

## Methods, in one paragraph each

* **f0 and B** (`bassmeter.f0.measure_f0_B`): Hann window of up to 0.6 s starting 40 ms after
  the onset, 16x zero-padded FFT, parabolic interpolation of the log magnitude at each
  partial, iterative partial identification with the running (f0, B) fit, outlier rejection,
  least squares. With no prior, a harmonic comb with negative teeth gives the first guess.
* **T60** (`bassmeter.decay`): heterodyne at each partial frequency and a Hann low-pass of
  five f0 periods; this is an exact exponential-preserving smoother, so slopes are unbiased.
  Fit from half a window after the onset down to 40 dB below the start or 10 dB above the
  noise floor. Two-stage only if a sum-of-two-exponentials fit cuts the residual by 4x or more.
* **f0 trajectory** (`bassmeter.track`): Viterbi harmonic-salience coarse track (100 ms
  window, salience normalised per frame so decayed tails keep their contrast; a 50 ms window
  could not resolve 55 Hz partials and wandered an octave once upper partials faded), smoothed,
  then iterated harmonic heterodyne refinement (harmonics 1..6, low-pass 0.4 f0) with B fitted
  jointly from settled frames (otherwise B biases f0 by 1-3 cents) and an SNR-adaptive
  smoothing width (about 10 ms on loud frames, up to 90 ms on noisy tails). Frames under the
  noise floor (amplitude SNR < 100) are NaN. Chosen over pYIN
  because it is precise at 41 Hz with 5-250 ms slides; pYIN/autocorrelation were not tried.
* **Onsets**: trailing max-hold of |x| over 25 ms (kills the 41 Hz ripple) and a 6 dB rise test.
* **Clicks**: 4th-order 1.5 kHz high-pass; a spike is flagged if it is 25x the louder of the
  two neighbouring 20 ms regions (before / after), so plucks, which are loud afterwards, are
  not flagged.

## Limits (read before trusting a number)

* The self-test signals are the model class the estimators assume (ideal inharmonic partials,
  exponential decay, white noise). Real recordings add beating polarisations, sympathetic
  strings and non-white noise; expect worse than the self-test accuracy and treat the T60 of
  a beating partial as approximate. No real recording was available to validate against.
* Attack times shorter than about one period of f0 (24 ms at E1) are not resolvable by any
  envelope; `attack_resolved: false` marks them.
* The steady-state f0/B/T60 of a note with a slide inside its analysis window are not valid;
  the note carries `steady_state_valid: false` and a warning. Use `f0_track` there.
* Without MIDI, f0 on windows shorter than ~0.15 s may pick a wrong partial identity; a
  warning is emitted.
* The f0 track has edge effects within about 100 ms of the file start and end.
* Glide accuracy is 1.2 cents max on smooth trajectories (cosine slides, vibrato, constant
  pitch) with plucked-string decay and B up to 4e-4. A trajectory with slope discontinuities
  (a 50 ms linear step) errs by up to ~9 cents for 3-6 frames at the corners: the filter
  bandwidth is limited by the harmonic spacing (f0), so it cannot resolve corners finer than
  ~20 ms at 41-55 Hz. That row is reported, not graded.
