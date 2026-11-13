# Real plucked basses against SWAM and this synth

Five gaps were measured between SWAM and this synth. This note asks which of them also appear in
real plucked double basses, and which are SWAM design choices. SWAM was measured from outside
only (rendered through `tools/swam/render.py`). All numbers below are medians over notes unless
stated. Reference audio is in `cache/` and is not committed.

Code: `tools/refgap/src/refgap/`. Raw rows: `cache/refgap/results/*.jsonl` and
`cache/refgap/results/rows.csv`. All tables: `cache/refgap/results/tables.md`. Estimator checks:
`cache/refgap/validation.txt`.

## Verdicts

| gap | verdict | one line |
|---|---|---|
| 1. upper partials 5-12 decay fast, then slow | real basses do this | 55 to 80 percent of real notes show a knee; SWAM has it at velocity 30 and 75 but loses it at 120. Real notes show no dynamic dependence in paired comparisons; SWAM's is huge |
| 2. bloom, 20-40 ms rise, key-to-key variation | real basses do this, modestly; SWAM's is slower than real on one estimator | real broadband peak 16 to 22 ms (Iowa) and 25 to 29 ms (Karoryfer), notes spread by 10 to 25 ms; SWAM 14 to 20 ms on the first-peak estimator but 44 ms on the argmax one; ours 16 to 18 and 29 to 30 ms |
| 3. random 3-10 kHz noise in the first ms | real basses have a burst, SWAM's is two to four times larger; randomness cannot be told | real burst +5 / +10 / +14 dB at pp / mf / ff, peaking 1 to 2 ms after the onset; SWAM +20 to +27; ours +34 to +44 |
| 4a. hard notes start sharp | real basses do this, small; SWAM exaggerates | Iowa ff reads +6 cents (56 percent of notes above +5), pp and mf near 0 to +2; SWAM +7 / +14 / +29; ours +0.4 to +1.4 |
| 4b. hard notes are brighter | cannot tell from this data | VSCO brightens like SWAM (+7 dB tilt, paired); Iowa pp to ff does not (-0.1 dB) |
| 5a. slow beating on low partials | real basses do this; rate not resolved below 2 Hz | 12 to 22 percent of real notes beat above 2.5 Hz and about as many again at 2 Hz or slower; SWAM 17 / 17 / 33 percent; ours 8 |
| 5b. buzz | cannot tell from this data | the valley-fill measure is limited by recording noise in every real set |

## What changed after the independent check

An independent check failed the first version of this note on eight points. Each is fixed below.

1. Onset. Most Iowa pp and mf split files start inside the previous note's ring, flat at -22 to
   -40 dB re the new note's peak, and the pluck comes 14 to 20 ms in. The plain -40 dB detector
   fired at sample 0 there, so every window was 14 to 20 ms early. `gap_measure.onset_robust` now
   compares the 1 ms envelope with its own level over the first 2 ms and takes the first 12 dB
   rise over it, walked back to where the rise began. With a silent start it is the same -40 dB
   rule as before, so SWAM, ours and clean files are unchanged. Onset moved by more than 5 ms in
   77 of 79 Iowa pp notes, 72 of 84 mf, 17 of 87 ff, 53 of 116 Karoryfer and 8 of 37 VSCO notes
   (median shift 18 to 21 ms for Iowa, 16 ms for Karoryfer). Gaps 2, 3 and 4 were re-measured, and
   the audition clips were recut with the earlier part silenced.
2. Pitch. 16 trusted Iowa notes had a detected pitch outside the note range of their parent file
   (sulE C3-E3 read as MIDI 24 to 31 and 43, the open E1 as 40, C4-D4 and C4-G4 as 36 to 37).
   `refgap.pitchfix` checks each against a harmonic comb (share of 30-1500 Hz energy on the
   harmonics of the candidate pitch). One was re-pitched to its file-order label (the open E1,
   comb score 0.96) and 15 were dropped, because the label did not fit either (scores 0.00 to
   0.64; a re-pitch needs 0.85). Three more notes whose inventory and label pitch were both in
   range but neither fitted were dropped (19 trusted notes dropped, 1 re-pitched in all). The 92
   notes that are not "trusted" but were used at their label pitch were checked too, and 63 were
   dropped (score under 0.6).
3. Dynamics are now paired comparisons (same string, same file range, same note number; SWAM and
   ours by key), with an exact sign test. See "Dynamic effects as paired comparisons".
4. The `Cs2_k49_v120` Iowa clip came from a D-string C4-D4 file and was not a C#2. It is rebuilt
   from `Bass.pizz.ff.sulE.C2B2.n02` (comb score 0.94). Every real clip in the audition set now
   scores 0.88 or more on the comb at its stated pitch.
5. Gap 5 beat frequency: 41 to 66 percent of the "beating" Iowa notes have their strongest line
   below 2.3 Hz, at the edge of the 2 Hz band. That rate is not resolved, so the doc no longer
   quotes "2 to 3 Hz" and also reports the share above 2.5 Hz.
6. Loudness. Integrated loudness is not scale-invariant for a decaying clip, so the old "scale
   together" rule left clips of one note up to 1.7 dB apart. The gain is now iterated per clip.
   All clips of one note agree to 0.01 dB.
7. Iowa gating: 27 of the 36 parent recordings contain all-zero 0.5 s windows (noise-gated). The
   quietest non-zero window is then a lower bound on the noise, not a measured floor. Those notes
   are flagged `gated`, and gap 1 is shown for gated and ungated parents below.
8. Noise-floor and gating were not otherwise reworked.

## What was measured, and what each recording set can and cannot give

- Iowa: 250 plucked notes after the pitch check (79 pp, 84 mf, 87 ff), mono-summed, cut by
  file-order sequence from long parent recordings. Absolute playing level is unknown, so "pp to
  ff" is a label, not a force. The noise floor is the quietest non-zero 0.5 s of the parent.
  Gated parents (above) have only a lower bound. Pitches 28 to 67 (sounding MIDI).
- VSCO-2 CE: 37 plucked notes, layers v1 and v3 only, 28 to 59 in sounding MIDI. Its broadband
  rise is 50 ms, far slower than the other sets, and its first peak is 54 to 63 ms. After the
  onset fix that is still true, so it looks like room or processing, not the string. VSCO is
  dropped from the bloom verdict and used only where noted. No reverberation time was measured.
- Karoryfer Sneakybass: 116 plucked notes, one very quiet dynamic. It is tuned in fifths and its
  labels are an octave off, which the index corrects. No dynamics comparison. Its technique
  ("pluck" against "finger") was not checked.
- SWAM and ours: 12 written keys (40 to 67, sounding E1 to G3) at velocity 30, 75 and 120, 3.5 s
  apart. Five repeats of three notes for the randomness test. SWAM chooses its own string, so open
  versus stopped cannot be controlled there.

Not checked: absolute levels of any real set; SWAM's string choice; how many real notes were
played with a fingernail or a thumb; the previous note's ring after the onset (it is not removed,
only the part before the onset is ignored).

## Estimator floors

From `cache/refgap/validation.txt`, synthetic notes at 41, 69, 110 and 196 Hz.

- Onset with a previous-note tail: a steady tone at -40 dB re the new note gives 49.2 ms for a true
  50 ms. At -25 dB it gives 47 to 49 ms. At -15 dB it is off by up to 7 ms (42.8 to 56.3 ms). The
  plain -40 dB detector gives 0 to 1.5 ms on every tail at -25 dB or louder. Real tails were
  -22 to -40 dB, so the onset floor is about 3 ms.
- Decay slope: a single exponential at 60, 120 and 200 dB/s is recovered exactly. Two-slope fit:
  true 150 then 40 dB/s with a knee at 0.25 s is recovered as 151, 40 and 0.25 s at all four
  pitches. False knees on single exponentials: 0 of 24 at every pitch, but only when a noise-floor
  segment is supplied. Without one, 12 of 12 noise-limited partials show a false knee.
- Rise: a note with an instant attack reads a broadband peak at 14, 10, 7 and 5 ms (41, 69, 110
  and 196 Hz) on both peak definitions, and a partial-3 peak at 25, 15, 10 and 10 ms. Anything
  near those values cannot be called a bloom. The two definitions part ways when the true rise is
  slow: tau 10 ms reads 36 to 44 ms on the first-peak rule and 46 to 54 ms on the argmax rule;
  tau 20 ms reads 46 to 56 and 68 to 77 ms. So SWAM's flat-topped broadband peak reads very
  differently on the two rules, and both are given.
- First-5 ms high-frequency burst: a 3 ms burst at rms 0.003, 0.01 and 0.03 reads -39, -30 and
  -21 dB re the steady level, against -58 to -39 with no burst. It tracks the injected level.
- Sharpness, Hann-frame estimator (`sharp45`): a +25 cent glide with 30 ms time constant reads
  6.3 cents, the true window mean. It needs at least three agreeing partials and often gets none
  on SWAM at velocity 120 (2 of 12 notes). Added `sharp_if`: power-weighted instantaneous
  frequency of partials 2 to 7 over max(5 ms, L/2) to 85 ms, median of agreeing partials. The
  same glide reads 6.8, 9.0 and 8.2 cents at 69, 110 and 196 Hz (power-weighted truth 7.8); the
  first 20 ms reads 9.7 to 13.9. No glide reads -0.5 to +0.5. It does not work below 55 Hz.
  Neither estimator gives the pitch at the first millisecond. A window mean of +6 cents is
  consistent with a 25 cent start that decays in about 30 ms, but the real glide shape is not
  resolved. The null (same estimator at 200 to 280 ms) is the jitter floor: Iowa 1.4 / 1.9 / 2.7
  cents (median absolute, pp / mf / ff).
- Valley fill (buzz): clean harmonic synthetic notes read -42 to -58 dB. Per-period clicks at
  amplitudes 0.003, 0.01 and 0.03 raise it to -44, -36, and -22 to -31 dB. A real recording's noise
  floor also raises it, so it is an upper bound on buzz, not a measure of it.
- Beating: a depth-0.3 two-tone beat reads 1.4 to 1.9 dB rms at 2, 5 and 10 Hz and the right
  frequency. A knee decay with no beat reads 0.45 to 0.58 dB. The "beating present" threshold is
  1.0 dB rms with prominence above 10. The band starts at 2 Hz, so a modulation slower than that
  piles up at the band edge.
- Randomness test (4 ms 3-10 kHz waveform correlation across repeats): VSCO 0.43, Karoryfer 0.43,
  SWAM 0.39 and ours 0.36 against a random-noise null of 0.33 (95th percentile 0.45). Every set is
  inside or near the null, so this test cannot separate them.

## Gap 1. Upper partials 5 to 12: fast early decay, slower tail

Power sum of partials 5 to 12. Early slope is 60 to 250 ms, late slope is 300 to 800 ms, in dB/s.

| set | early | late | notes with a knee |
|---|---|---|---|
| Iowa pp | -61 | -28 | 13 of 23 |
| Iowa mf | -67 | -23 | 44 of 56 |
| Iowa ff | -82 | -35 | 29 of 42 |
| VSCO v1 | -40 | -23 | 9 of 21 |
| VSCO v3 | -20 | -14 | 3 of 12 |
| Karoryfer | -87 | -35 | 58 of 68 |
| SWAM v30 | -81 | -45 | 10 of 12 |
| SWAM v75 | -53 | -44 | 6 of 12 |
| SWAM v120 | -17 | -31 | 1 of 12 (8 notes get steeper later) |
| ours (all velocities) | -54 | -47 | 3 of 12 |

The Iowa early slopes differ between dynamics because the sets hold different notes (ff has more
high notes, which darken faster: -54 low, -80 mid, -101 high in ff). Paired on the same note:

| pair | pairs | median change in early slope | slower in the loud note | p |
|---|---|---|---|---|
| Iowa pp to ff | 48 | -5.7 dB/s | 21 of 48 | 0.47 |
| Iowa pp to mf | 46 | +3.5 dB/s | 25 of 46 | 0.66 |
| Iowa mf to ff | 65 | +0.9 dB/s | 33 of 65 | 1.0 |
| VSCO v1 to v3 | 9 | +14.8 dB/s | 8 of 9 | 0.04 |
| SWAM 30 to 120 | 12 | +61.9 dB/s | 11 of 12 | 0.006 |
| ours 30 to 120 | 12 | 0.0 dB/s | 4 of 12 | 0.39 |

So real Iowa notes show no dynamic dependence of the early slope (the earlier claim that harder
playing darkens faster is withdrawn: it was a sample-composition effect). VSCO shows a small
change in SWAM's direction. SWAM's 62 dB/s swing is far outside any paired real change (-6 to +15).

Fitted two-slope parameters for the power sum, notes with a knee (dB/s, seconds):

| set | s1 | s2 | knee time |
|---|---|---|---|
| Iowa pp | -68 | -21 | 0.31 |
| Iowa mf | -59 | -5 | 0.46 |
| Iowa ff | -56 | -17 | 0.47 |
| VSCO v1 | -64 | -13 | 0.37 |
| Karoryfer | -71 | -8 | 0.42 |
| SWAM v30 | -73 | -41 | 0.45 |
| SWAM v75 | -48 | -21 | 0.78 |
| SWAM v120 | -36 | -16 | 0.89 |
| ours | -110 | -26 | 0.57 |

Per partial, the pooled real knees (Iowa, VSCO, Karoryfer) are s1 -30 to -134 and s2 -2 to -13
dB/s, with knee times 0.27 to 0.75 s. Real partials 1 and 2 also show knees (Iowa 111 of 238 and 94
of 197 fits). Ours has no knee on partials 1 to 3 in any of 36 notes. SWAM has one on 1 of 36 for
partial 1, 5 of 36 for partial 2 and 9 of 36 for partial 3.

Gated parents. Iowa notes from gated parents read less steep early slopes than ungated ones
(pp -59 against -78, mf -64 against -79, ff -81 against -92) and a similar knee share (65 of 95
against 21 of 26). The floor of a gated parent is a lower bound, so late slopes there may be
optimistic. The ungated notes are all on the E string, so the two groups are
not matched and the difference is not attributed to gating.

Open against stopped. In Iowa, at the same pitch and dynamic, an open string darkens much more
slowly in the early upper partials than the same pitch on another string: -9 to -72 against -61
to -152 dB/s (nine pitch and dynamic pairs, all show it). SWAM open notes are slower too (-10 to
-68 against -32 to -86). Ours has a fixed gap (-47 against -61) at every velocity.

Verdict: real basses do this. A fast early fall of the upper partials followed by a slow tail is
present in most real notes, and the open-string difference is large. SWAM reproduces the knee at
velocity 30 and 75, but its darkening gets much weaker with velocity and is gone at 120, where
Iowa notes (paired) do not change. SWAM at 120 (-17 dB/s) is far from Iowa ff (-82) and
Karoryfer (-87) and close to VSCO v3 (-20), the one real set that shows a smaller version of the
same trend (+15 dB/s paired) and that may carry room tail. Ours has an early slope
inside the real range, but no velocity dependence and no knee on the low partials.

Not checked: the "rings 1.6 to 4.7 s" figure for ours was a ring-time measure. This note compares
slopes, not ring time, and the late slope of ours (-47 dB/s) is steeper than the real sets
(-23 to -35) in the 300 to 800 ms window. The two are not the same measurement and were not
reconciled here. VSCO v3 is shallow and may carry room tail.

## Gap 2. Bloom

Broadband time of the first peak, ms, with the corrected onsets. Instant-attack floor 5 to 14 ms
(14 / 10 / 7 / 5 ms at 41 / 69 / 110 / 196 Hz). "First peak" is the first local maximum within
1 dB of the global one; "argmax" is the global maximum.

| set | first peak | low / mid / high | argmax | argmax IQR | first-peak IQR | 10-90 rise |
|---|---|---|---|---|---|---|
| Iowa pp | 17 | 25 / 23 / 10 | 23 | 24 | 14 | 13 |
| Iowa mf | 16 | 24 / 21 / 11 | 21 | 22 | 13 | 13 |
| Iowa ff | 16 | 22 / 19 / 11 | 18 | 15 | 10 | 12 |
| Karoryfer | 25 | 24 / 32 / 20 | 29 | 30 | 25 | 15 |
| VSCO v1 (not used) | 63 | 61 / 75 / 23 | 75 | 72 | 52 | 50 |
| SWAM v30 | 20 | 26 / 20 / 16 | 44 | 28 | 16 | 16 |
| SWAM v75 | 19 | 26 / 18 / 16 | 44 | 27 | 16 | 15 |
| SWAM v120 | 14 | 20 / 14 / 10 | 45 | 33 | 16 | 11 |
| ours v30 | 16 | 16 / 16 / 18 | 29 | 14 | 2 | 11 |
| ours v75, v120 | 18 | 19 / 18 / 18 | 30 | 14 | 2 | 13-14 |

Median over partials 1 to 8 of the time of first peak: Iowa 16 to 18 ms, Karoryfer 25, SWAM 24 to
30, ours 16 to 18.

Paired dynamics: Iowa pp to ff changes the first peak by -0.8 ms (34 of 78 later, p 0.31) and
the argmax by +1.0 ms (49 of 78 later, p 0.03). SWAM 30 to 120: -4.5 ms first peak (p 0.15),
+1.0 ms argmax (p 0.15). Ours: +1.5 ms (12 of 12 later; real but small). There is no dynamic
dependence of the bloom in real notes. The earlier claim that soft notes bloom more slowly (34
against 19 ms) came from the onset offset and is withdrawn.

Real notes are 1.5 to 3 times the instant-attack floor at every pitch (Iowa low 22 to 25 ms
against 14; mid 19 to 22 against 7 to 10; high 10 to 11 against 5), so a small real bloom exists,
and low notes are slower than high notes. Key to key the peak moves by an inter-quartile range of
10 to 25 ms (first-peak rule) or 15 to 30 ms (argmax).

Verdict: real basses do this, modestly. A 16 to 22 ms broadband peak (25 to 29 ms in Karoryfer),
with a 10 to 30 ms spread between notes, is a real property. SWAM's first-peak figure (14 to 20 ms)
looks like real, but its broadband envelope has a long flat top and its argmax is 44 ms, twice
Iowa's 18 to 23 and well above Karoryfer's 29. So on the rule that sees the flat top, SWAM
blooms more slowly than any usable real set. Ours is at 16 to 18 ms on the first-peak rule (inside
real) and 29 to 30 ms on argmax (inside real for Karoryfer), but its spread between notes is 2
ms on the first-peak rule against 10 to 25 real (14 on argmax against 15 to 30 real). Which rule
matches what the ear hears as bloom was not tested.

Not checked: VSCO is excluded because its 50 ms rise looks like room or processing. Iowa
bloom could be shortened by the cut points of the split files (file starts are the previous
note's ring; the onset is now found inside that, within about 3 ms).

## Gap 3. High-frequency noise in the first milliseconds

Level of 3 to 10 kHz in the first 5 ms, in dB re the broadband level at 120 to 200 ms. Burst is the
first 5 ms minus 20 to 40 ms. Peak time is the time of the 1 ms peak within 0 to 30 ms.

| set | level 0-5 ms | burst | peak time |
|---|---|---|---|
| Iowa pp / mf / ff | -42 / -42 / -38 | +5 / +10 / +14 | 2 / 2 / 1 ms |
| VSCO v1 / v3 | -52 / -38 | +4 / +3 | 3 / 4 ms |
| Karoryfer | -48 | +5 | 11 ms |
| SWAM v30 / v75 / v120 | -39 / -38 / -27 | +20 / +21 / +27 | 1 ms |
| ours v30 / v75 / v120 | -46 / -36 / -30 | +34 / +41 / +44 | 0 to 1 ms |

Margin over the recording's own noise in that band: Iowa pp 15 dB (81 percent of notes above
6 dB), mf 26 dB (87 percent), ff 32 dB (100 percent), VSCO 26 to 42 dB, Karoryfer 57 dB. About a
fifth of Iowa pp notes are within 6 dB of the noise, so the pp row is partly noise-limited.
Karoryfer's 11 ms peak time and weak burst (high notes -6 dB) suggest a different recording
chain; it is not used for the timing.

Paired dynamics: the burst grows with force. Iowa pp to ff +6.5 dB (66 of 78 larger, p under
0.001), pp to mf +3.4, mf to ff +4.5. SWAM 30 to 120 +6.0 dB (12 of 12), ours +10.1 dB (12 of 12).

Verdict: real basses do this. They have a small 3 to 10 kHz burst that peaks 1 to 2 ms after the
onset and grows with force, as SWAM's does. SWAM's is two to four times larger in dB terms (+20 to
+27 against +5 to +14) at every velocity, and ours larger again (+34 to +44). So the size is
SWAM-specific, and ours is the largest. The earlier statements that real soft plucks have no burst
and that real peak times are 17 to 19 ms are withdrawn (they came from the onset offset). Whether
the burst is random from note to note cannot be told: the repeat test reads the same for all sets.

Not checked: the randomness of real bursts (the test has no power, see floors); a possible
removal of the first ms by the file cut.

## Gap 4. Sharp start and brightness

Sharpness is the power-weighted instantaneous-frequency offset of partials 2 to 7 in the 5 to 85 ms
window, against 0.4 to 0.6 s, in cents (`sif_win`). Only notes with at least three agreeing
partials and f0 of 55 Hz or more are used. The null is what the same estimator reads at 200 to
280 ms.

| set | sharpness | notes | share above +5 | IQR | median abs null |
|---|---|---|---|---|---|
| Iowa pp | +0.7 | 21 | 19 % | -3.1 to +4.0 | 1.4 |
| Iowa mf | +2.3 | 25 | 32 % | -1.0 to +6.9 | 1.9 |
| Iowa ff | +6.1 | 39 | 56 % | +0.2 to +13.3 | 2.7 |
| VSCO v1 | -1.3 | 9 | 11 % | -4.0 to +2.8 | 2.0 |
| Karoryfer | +11.2 | 4 | 75 % | -6.6 to +21.4 | 5.1 |
| SWAM v30 | +7.1 | 7 | 71 % | +1.9 to +9.7 | 2.4 |
| SWAM v75 | +14.3 | 9 | 89 % | +13.4 to +20.0 | 2.9 |
| SWAM v120 | +29.4 | 8 | 100 % | +26.5 to +32.4 | 3.3 |
| ours (all) | +0.4 to +1.4 | 7 | 0 to 14 % | | 0.0 |

The Hann-frame estimator (`sharp45`) agrees in direction: Iowa -0.8 / -0.4 / +2.8, SWAM +3.0 / +10.4
/ +20.7, ours +0.3. Karoryfer has only 4 usable notes, so its number is not quoted in the verdict.
Paired: Iowa pp to ff +3.5 cents (10 of 15 sharper, p 0.30), mf to ff +2.6 (13 of 18, p 0.10);
SWAM 30 to 120 +21.2 (7 of 7, p 0.016); ours -0.3.

Brightening: tilt is the 1 to 6 kHz power over the 0 to 1 kHz power, 20 to 300 ms, paired.

| pair | pairs | level change | tilt change | tilt higher in the loud note |
|---|---|---|---|---|
| Iowa pp to ff | 78 | +13.9 dB | -0.1 dB | 38 of 78 (p 0.91) |
| Iowa pp to mf | 78 | +5.3 dB | -2.5 dB | 20 of 78 |
| Iowa mf to ff | 81 | +8.6 dB | +2.1 dB | 58 of 81 |
| VSCO v1 to v3 | 9 | +12.1 dB | +7.2 dB | 9 of 9 (p 0.004) |
| SWAM 30 to 120 | 12 | +20.2 dB | +6.7 dB | 11 of 12 |
| ours 30 to 120 | 12 | +20.4 dB | +0.2 dB | 12 of 12 (tiny) |

Verdict, sharpness: real basses do this, but small. Iowa ff reads +6 cents with 56 percent of notes
above +5 and a null of 2.7, so hard real plucks start a few cents sharp; pp and mf barely do.
SWAM reads +7, +14 and +29 cents and is beyond real at velocity 75 and 120, and its velocity
scaling (+21 cents from 30 to 120, 7 of 7) is much larger than the real pp to ff step (+3.5).
Ours does not do it. The limit: neither estimator sees the first millisecond, and this does not
confirm the 15 to 28 cent onset figure; a window mean of +6 is consistent with a start of about
20 cents that dies in 30 ms, but also with other shapes.

Verdict, brightness: cannot tell. One real set (VSCO, with a possible room effect) brightens like
SWAM, and Iowa does not across pp to ff (the steps go in opposite directions, and the Iowa dynamic
labels have unknown absolute level). Ours does not brighten at all.

Not checked: pitch glide time (not resolvable here); Iowa pp has only 21 usable notes; the
brightness measure is a single tilt number, not a spectral-centroid or per-partial study.

## Gap 5. Buzz and slow beating

Valley fill is the 10th over 90th percentile bin power, 1 to 6 kHz, 20 to 300 ms. 0 means no valleys
between harmonics, more negative means a clean comb. Beating share counts notes with 2 to 15 Hz
modulation above 1.0 dB rms and prominence above 10 on partials 1 to 4. "Above 2.5 Hz" counts only
those whose strongest line is above 2.5 Hz.

| set | valley fill (dB) | beating share | above 2.5 Hz | strongest beat, dB rms | strongest line below 2.3 Hz |
|---|---|---|---|---|---|
| Iowa pp / mf / ff | -13.6 / -14.1 / -18.1 | 40 / 45 / 35 % | 20 / 22 / 12 % | 1.3 / 1.9 / 1.4 | 13 of 28 / 14 of 34 / 19 of 29 |
| VSCO v1 / v3 | -20.5 / -24.2 | 4 / 25 % | 4 / 17 % | 2.7 / 3.1 | 0 of 1 / 0 of 3 |
| Karoryfer | -26.1 | 32 % | 23 % | 2.2 | 10 of 37 |
| SWAM v30 / v75 / v120 | -38.2 / -37.3 / -37.1 | 17 / 25 / 58 % | 17 / 17 / 33 % | 1.3 / 1.5 / 2.9 | 0 of 2 / 1 of 3 / 3 of 7 |
| ours | -80 to -70 | 8 % | 8 % | 0.64 | 0 of 1 |

Written key 49 (69 Hz, sounding MIDI 37): Iowa has beating in 2 of 2 notes at pp, 1 of 2 at mf and
1 of 2 at ff, all at 2.0 to 2.4 Hz, which is the band edge (so the rate is not resolved). Karoryfer
1 of 8, at 4.5 Hz. SWAM v120 beats at 2.9 Hz and 1.7 dB; at v75 the line is at 2.0 Hz and 1.8 dB
without enough prominence. Ours reads 0.8 dB at 8 Hz, below threshold. The note that was wrongly
counted (a C#4 filed as a C#2) is gone.

Valley fill changes with dynamics in a way that suggests noise, not buzz: Iowa pp to ff -4.2 dB
(0 of 78 pairs fuller in ff; loud notes sit further above the recording noise), VSCO -5.5 dB,
SWAM +0.5 dB (no change), ours +8.8 dB (12 of 12 fuller at higher velocity).

Open E (written 40) and open strings in Iowa show no distinct valley fill against stopped notes
(-13 to -21 dB for both), though there are only 4 open notes per dynamic.

Verdict, slow beating: real basses do this, at 2 Hz or slower. About a fifth of real notes beat
above 2.5 Hz and about as many again at 2 Hz or lower (an edge pile-up, so possibly even slower).
SWAM has it (17 percent at velocity 30 and 75, 33 percent at 120). SWAM v120 is above the Iowa
range (12 to 22 percent), but not far, and the rate cannot be compared below 2 Hz. Ours has
almost none (8 percent, at 7 Hz).

Verdict, buzz: cannot tell from this data. Every real recording has far fuller valleys than SWAM
(-14 to -26 dB against -37 dB), and ours is cleaner than any recording (-70 to -80 dB). Filled
valleys in a real recording come from room noise, mic noise and real inharmonic string energy, and
this measure cannot split them. For Iowa, about a quarter of notes are within 6 dB of the
recording noise. A modulation-at-f0 measure was tried as a second buzz test. It did not respond to
synthetic clicks, so it was dropped.

## What a real bass does that neither synth does

1. Knees in the lowest partials. About half of real fits for partials 1 and 2 (111 of 238 and 94
   of 197 in Iowa) show a fast-then-slow decay. Ours has none (0 of 36), SWAM almost none (1 and 5
   of 36).
2. A large open-string against stopped-string difference in the early upper-partial decay (open
   -9 to -72 against stopped -61 to -152 dB/s in Iowa pairs). Ours has a fixed 14 dB/s gap and SWAM
   18 to 22 dB/s; neither reaches the largest real contrasts.
3. A filled, noisy floor between partials, 14 to 26 dB below the peaks against 37 dB for SWAM and
   70 dB or more for ours. This may be the recording, not the instrument.
4. A small, nearly constant bloom and burst that scale little or only mildly with force: real
   notes do not change their first-peak time with dynamic, and their burst grows by about 7 dB
   from pp to ff. SWAM's burst is 20 to 27 dB and ours 34 to 44 dB, both too big.

Withdrawn from the first version: "hard playing darkens the upper partials faster" (paired
comparison shows no change), "soft notes bloom more slowly and have no early burst" (an onset
artefact), and "beating at 2 to 3 Hz that SWAM does mainly when played hard" (SWAM does it more at
velocity 120, real does it too).

## Listening set

`cache/refgap/audition/{real-iowa,real-vsco,real-karoryfer,swam,ours}/<note>.wav`: ten notes from
E1 (41 Hz) to G3 (196 Hz) across soft, medium and hard, 2.5 s, mono, 48 kHz, 24-bit. Each clip is
levelled to -20 LUFS by iterated gain, and a note whose peak would pass -1 dBFS is lowered in all
of its clips together, so all clips of one note agree to 0.01 dB (note levels run from -20 to -26
LUFS). Every note has SWAM, ours and Iowa; VSCO is in two notes and Karoryfer in five. The real
clips start at the onset, with anything earlier (the previous note's ring) silenced. Each real
clip scores at least 0.88 on the harmonic comb at its stated pitch; the C#2 is from
`Bass.pizz.ff.sulE.C2B2.n02`. The manifest is `cache/refgap/audition/manifest.json`. The listening
page is `cache/listen/take1/real/index.html`. Spectrograms for a low, mid and high note are in
`cache/refgap/plots/`.

Pairing of dynamics: velocity 30 against pp and v1, velocity 75 against mf and v1, velocity 120
against ff and v3. This is a label match, not a level match, since the real playing force is unknown.
