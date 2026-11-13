# refgap

Measures five gaps between this synth and SWAM on real plucked double-bass recordings, SWAM and
the synth, with one set of estimators. Results: docs/real-bass-gaps.md. Audio stays in cache/.

Order of a full run (each under the memory cap, one at a time):

1. `python -m refgap.pitchfix` (comb check of real-note pitches, writes `cache/refgap/pitchfix.json`)
2. `python -m refgap.gap_real` (real notes), `python -m refgap.gap_synth measure` (SWAM and ours,
   from renders already in `cache/refgap/synth`), `python -m refgap.gap_noise`
3. `python -m refgap.gap_validate > cache/refgap/validation.txt`
4. `python -m refgap.gap_report > cache/refgap/results/tables.md`
5. `python -m refgap.gap_audition`, then `listen build cache/refgap/audition --out cache/listen/take1/real`

Onsets come from `gap_measure.onset_robust`, which ignores the previous note's ring at the start of
the Iowa split files.
