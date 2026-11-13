# bodyfit

Black-box fit of SWAM Double Bass's body response and attack transient, measured from its
rendered output only, into a resonator bank of the form `crates/dsp/src/body.rs` runs, plus a
proposed attack model. Results and how to adopt them: `docs/swam-body-fit.md`.

All audio and intermediate tables live under `cache/bodyfit/` (not committed). Run every step
from the repo root, each inside a memory cap, for example:

    systemd-run --user --scope -q -p MemoryMax=5G -p MemorySwapMax=512M -- \
        uv run --project tools/bodyfit python -m bodyfit.<module> ...

| Step | Module | Reads | Writes |
|---|---|---|---|
| Probe MIDI | `bodyfit-probes cache/bodyfit/midi` | | `held/short/repeat.mid`, `probes.json` |
| Render | `tools/swam/render.py` (with the flock) and `target/release/render --set body=0 --set gain_db=-30` | probe MIDI | `cache/bodyfit/{swam,synth0}/*.wav` |
| Partial tables | `extract WAV held OUT.npz [--chan L/R/mid]` | one note at a time | `cache/bodyfit/tables/*.npz` |
| Body target | `target` | tables | `tables/target.npz`, `plots/target.png` |
| Checks | `checks` | tables | printout (split-half, velocity, stereo, synthetic guard) |
| Peaks | `peaks` | `target.npz` | printout |
| Bank fit | `fit [--modes 24] [--sweep 8,12,16,24,32]` | `target.npz` | `out/body_modes.json`, `plots/fit.png` |
| Attack | `attack --body out/body_modes.json [--attack out/attack.json]` | held, repeat WAVs | `tables/attack_bands.npz`, `plots/attack_bands.png` |
| Audition | `audition --body ... --attack ...` | `cache/bodyfit/takes-bare/`, SWAM and r1c takes | `cache/takes/synth-bodyfit/*.wav`, `plots/audition.png` |
| Takes correction | `fit --correct out/takes_correction.json --extend 4 --out out/body_modes.json` | `target.npz`, the base bank named in the correction | `out/body_modes.json` (base modes under one gain plus N extra) |
| Emit | `emit [--json PATH] [--check]` | `out/body_modes.json` | `MODES` in `crates/dsp/src/body.rs`, `check_48k` in the JSON |
| Evidence | `evalr4 NAME=DIR[:BAREDIR] ... [--json OUT] [--names a,b] [--midi DIR] [--swam DIR]` | synth renders (and their `body=0` renders), SWAM renders, the MIDI | printout: LUFS, peaks, crest, third-octave and octave LTAS, early/late bands, rise, centroid, 4-8 kHz burst, non-harmonic residual |

`out/body_modes_probe.json` is the 24-mode bank fitted from the probes alone;
`out/takes_correction.json` is minus the mean third-octave error of the synth with that bank
on the four takes (waveguide core), which `--correct` applies from 800 Hz to 5.5 kHz and below
45 Hz. `--modes-only` fits without a direct path or output low-pass (Q at most 12).

`bodyrs.py` is the Python twin of `body.rs` (same bilinear SVF bandpasses, direct path,
one-pole low-passes and normalisation); `attackmodel.py` is the offline twin of the proposed
attack path.
