# wbs-refs: pizzicato double-bass reference samples

    uv run --project tools/refs fetch                 # all three sources
    uv run --project tools/refs fetch --only vsco     # or sneakybass, iowa

Downloads into `cache/refs/<source>/` (never committed; `cache/` carries a `CACHEDIR.TAG`) and
writes `tools/refs/index.json` (committed): one entry per file with source, path relative to
`cache/refs`, licence (SPDX id plus the URL that states it; verbatim text for Iowa), articulation,
the pitch from the filename (`label`, `label_midi`, octave convention C4 = 60), the MEASURED
fundamental (`f0_hz`, `f0_midi` nearest note, `f0_cents` off that note, `f0_status`, `f0_trusted`),
`label_delta_semitones`, `f0_outlier`, dynamic/velocity `layer`, round-robin `rr`, duration, peak
dBFS, sample rate, size and sha256. The per-source block holds the upstream commit and
`label_offset_semitones`.

Downloads are sequential, skip files already present (size-checked, atomic `.part` rename), retry
with backoff, pause 250 ms between files and send a generic User-Agent. Originals are not
converted. Re-running only re-measures files that changed.

## How f0 is measured (and how far to trust it)

Two independent estimators in `wbs_refs/f0.py`, combined in `wbs_refs/audio.py`:

1. Long-window autocorrelation (`f0_acf_hz`): one 1.5 s window 0.25 s after the onset, unbiased FFT
   autocorrelation, parabolic refinement. Always answers, but on a bass the body resonances
   (about 60-130 Hz) can make a lag of several string periods look right, so it lands one or two
   octaves low on higher or weak notes.
2. YIN on five 250 ms frames (`f0_yin_hz`): answers only when at least two frames agree, and
   otherwise stays silent rather than guessing.

`f0_status` says how far to trust `f0_hz`:

- `verified`: both agree within 50 cents; `f0_hz` is their geometric mean. This is the only status
  to rely on, and `f0_trusted` is true exactly for verified entries of a pitched articulation.
- `single`: one estimator answered; a number is present but unconfirmed.
- `disputed`: both answered with different notes; the YIN value is reported.
- `none`: neither answered; `f0_hz` is null.

Every file also has `spectral_peak_hz`, the strongest peak in 25-400 Hz over the first 0.5 s.

`pitched` is decided from the data, not from the folder name: an articulation set is pitched if at
least 25% of its files are `verified` AND at the source's label offset. See
`sources.<name>.articulation_pitch_stats`. Result: Sneakybass `pluck` (62%), VSCO and Iowa are
pitched; Sneakybass `mute`, `ghost`, `finger` and `noise` (0-10%) are not. For `mute` and `ghost` the
reason is audible in the spectrum: the strongest peak is a body resonance whatever note is played (median
65 Hz; only 12 distinct values across the 148 mute files, 22 across 144 ghost files, for notes
spanning C1-C4), so there is no string fundamental to measure. Their `f0_*`
fields still hold whatever the estimators produced, but `pitched` is false, `f0_trusted` is false and
`f0_note` says so; the number is noise. Do not use it.

Pitched entries: 393 `verified` (trusted), 70 `single`, 22 `disputed`, and 2 `none` (Sneakybass
a4 and bb4 plucks rr4 and rr2, the top of the range: neither estimator finds a period even with
relaxed thresholds). So 2 of 487 pitched entries carry no f0; all the rest have a number, and 393
have a trusted one.

- `label_offset_semitones` (per source) is the modal (measured - labelled) difference over the main
  articulation. `f0_outlier` is true where an entry disagrees with that offset. 31 trusted entries
  are outliers: genuinely odd samples or mislabelled splits, check by ear before relying on one.
- `f0_cents` is a per-sample tuning measurement good to a few cents for `verified` entries.
- For pitch-checking, filter on `f0_trusted` (and optionally `f0_outlier == false`). Within the
  E1-C3 range this project cares about, verified numbers are good for labelling, not sub-cent work.
- The Iowa onset-detector parameters were tuned on these same 36 files.

## Sources

### Karoryfer Sneakybass: `cache/refs/sneakybass/` (660 files, 397 MB)

- Licence: CC0 1.0 (SPDX `CC0-1.0`). `LICENSE` in the repo, and its `readme.txt` says
  "Free for any use, CC0 (paraphrased from the upstream readme)." Redistributable.
- A 1958 Otto Rubner double bass played pizzicato "very quietly", Thomastik Spirocore strings,
  tuned in fifths C-G-D-A (so the lowest open string is C1, 32.7 Hz).
  https://github.com/sfzinstruments/karoryfer.sneakybass (fetched per file from the pinned
  commit via raw.githubusercontent.com, listing through the git trees API).
- Folders: `pluck` (148 files, normal pizzicato), `ghost` (144, very soft), `mute` (148, palm
  muted), `finger` (148, fingering noise: the left hand moving on the string, not a note),
  `noise` (72, release noise). Four round-robins per note (two for `noise`). No velocity layers:
  one dynamic, quiet. Peak level -24 to 0 dBFS (pluck), -31 to -14 (mute), -26 to -2 (ghost).
- Coverage (sounding pitch, i.e. after the octave correction below): pluck, mute and finger C1 to
  C4 chromatically (labels c2 to c5); ghost and noise start at C#1.
- Caveat, octave labels: filenames name the note one octave above what sounds. `sneakybass_c2_*`
  measures C1 (32.7 Hz). `label_offset_semitones` is -12. (The SFZ also maps each sample to a
  different key than its name and applies a `tune` of a few cents; the mapping is the library's,
  the index records only what is in the files.)
- Caveat, stringing: the same pitch only exists on one string. Quiet playing, so level is low
  and the attack is soft compared with a walking-bass pluck.
- Caveat, mic: 44.1 kHz stereo instrument capture; the library does not document the microphone
  or room. The measurement downmixes to mono.

### VSCO-2 Community Edition, solo contrabass pizzicato: `cache/refs/vsco/` (40 files, 20 MB)

- Licence: CC0 1.0 (SPDX `CC0-1.0`), `LICENSE` in https://github.com/sgossner/VSCO-2-CE .
  Redistributable. (Only `Strings/Solo Contrabass/Pizz/` is fetched; the `Spic` spiccato set is not.)
- Files `BKCtbss_Pizz_<note>_v<layer>_rr<n>.wav`, 44.1 kHz stereo. Layers v1 (soft) and v3 (louder; there
  is no v2 in this folder), two round-robins each. v1 has 14 notes, v3 only 6.
- Coverage (sounding pitch): E1, F#1, G1, A#1, C2, D2, E2, F#2, G#2, A2, C#3, E3, G#3, B3 for v1
  (the low notes are the dense ones); v3 only E1, F#1, G1, A#1, C2, E2.
- Caveat, octave labels: filenames name the note an octave BELOW what sounds
  (`E0` = 41 Hz = E1). `label_offset_semitones` is +12. One file, `E0_v1_rr1`, is an estimator
  failure (it lands on a harmonic; flagged `f0_outlier`).
- Caveat, level: v1 peaks at -43 to -22 dBFS, v3 at -24 to -18; normalise before comparing across
  sets. Durations 1-6 s.

### University of Iowa Musical Instrument Samples, double bass pizzicato: `cache/refs/iowa/` (36 originals, 299 split notes)

- Source page https://theremin.music.uiowa.edu/MISdoublebass.html (Wurlitzer upright, Alison Mann,
  2001-11-20, anechoic chamber, Neumann KM 84 cardioid at 5 ft, 16-bit 44.1 kHz mono AIFF).
- Licence position: there is no formal licence. https://theremin.music.uiowa.edu/MIS.html says:
  "Since 1997, these recordings have been freely available on this website and may be downloaded
  and used for any projects, without restrictions." That is a statement of permission, not a licence
  grant with terms we can pass on, so treat the files as NOT FOR REDISTRIBUTION: use them as private
  analysis references under `cache/`, never commit them or ship derived audio (the index records
  `redistributable: false`).
- Files: `iowa/orig/` has the 36 AIFFs as published (pp/mf/ff x strings E, A, D, G x two or three
  chromatic ranges each, e.g. `Bass.pizz.mf.sulE.E1B1.aiff` is E1..B1 played one after another on
  the E string). Each one is split by onset into `iowa/split/<name>.nNN.wav` (24-bit PCM, 20 ms
  of pre-roll, at most 8 s, cut at the next onset), and the split notes are the ones indexed.
- Onset detection is a 5 ms RMS energy rise (4 dB over the previous 100 ms, 12 dB above the file's
  noise floor, 1.2 s refractory). It found exactly the number of notes named by the filename range
  in 35 of 36 files; those notes are labelled by position (`label_basis: sequence`). The other file
  (`pp.sulD.C4D4`, 2 onsets for 3 notes) is indexed with `label: null`.
  The parameters were tuned on these 36 files, so expect to retune for other recordings.
- Coverage: sounding E1 (28) up to G4 (67). Each pitch exists on several strings (e.g. A2 on A
  and on E in the C2-B2 range) and at three dynamics; `string` and `layer` (pp/mf/ff) say which.
  Peak level: pp -38 to -21, mf -33 to -13, ff -23 to -9 dBFS. These are the most useful set for
  dynamics and for string-dependence because the note, string and level are all known.
- Caveat, mic and room: anechoic, single microphone 5 ft away, so no room tail and a relatively
  thin low end compared with a close-miked bass. Split notes run 0.9 to 7.7 s; the next pluck is cut at its
  onset, so tails of sympathetic ringing from the previous note are present in the first 20 ms.
- Caveat, tuning/labels: octave labels agree with the sound (`label_offset_semitones` 0). The
  higher thumb-position notes (labels C4-G4, plus the E-string C3-E3) are the ones the f0 estimator
  gets wrong.
