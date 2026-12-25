# Architecture

A monophonic plucked double-bass physical model, played from a MIDI keyboard's left hand. Native Linux CLAP for Bitwig.

## Signal path

```
MIDI events ──> Interpreter ──> Gestures ──> StringCore x4 ──> bridge forces ──> Body ──> trim ──> audio
 (note on/off,   (what a bass     (what the     (physics, one       (summed)       (fitted     + soft
  velocities,     player would     two hands     core per string)                    bank, plus  limiter
  CC64, CC11)     do)              are doing)                                        finger
                                                                                     noise)
```

The split that matters is between the **interpreter** and the **string cores**. The interpreter knows about keys, overlaps, velocities and which string a note goes on. A string core knows about one string, the left-hand fingers touching it and a plucking finger. They meet at the `Gesture` type and nothing else crosses. Every string core (the placeholder waveguide now, the finite-difference string later) implements the same trait, so cores can be swapped and A/B'd without touching the interpreter or the plugin.

## Crates

| Crate | Depends on | Purpose |
|---|---|---|
| `crates/dsp` | nothing plugin-related | Interpreter, string cores, body, `Engine`. Pure, deterministic, no allocation after `prepare`. |
| `crates/render` | `dsp` | CLI: MIDI file in, 48 kHz float WAV out, through the same `Engine` the plugin runs. This is the agents' ear. |
| `crates/plugin` | `dsp`, nice-plug | Thin CLAP wrapper: parameters, event translation, MIDI logger. No DSP of its own. |

## The gesture contract (`dsp::gesture`)

All quantities are physical or normalised, never MIDI. Every gesture names its string; the engine routes it to that string's core.

```rust
pub const STRINGS: usize = 4;  // 0 = E1, 1 = A1, 2 = D2, 3 = G2
pub const FINGERS: usize = 2;  // left-hand finger slots per string

pub enum FingerTarget { Released, Contact { semis: f32, pressure: f32 } }

pub enum Gesture {
    /// Left hand, one persistent finger slot. Contact on a released slot = the finger lands
    /// (impulse != 0 makes it a hammer-on). Contact on a slot already in contact = it moves
    /// there over travel_s while pressed (a slide along glide_progress: constant speed in
    /// semitones with eased ends; 0 = as fast as the core allows); a new target during a
    /// move starts from where the finger is.
    /// Released = the finger leaves over pressure_s; impulse != 0 makes it a pull-off pluck.
    /// Releasing does NOT damp. semis = fully-stopped pitch above the open string. The
    /// sounding length is set by the contact nearest the bridge (highest semis); open string
    /// = all slots released. pressure 0..1 (1 fully stopped; low = ghost/dead note with its
    /// own calibrated damping). impulse = signed transverse impulse [parallel to the board,
    /// normal to it], normalised (about 1 = a firm hammer-on).
    Finger { string: u8, finger: u8, target: FingerTarget, travel_s: f32, pressure_s: f32, impulse: [f32; 2] },
    /// Left hand relaxes onto the string: the explicit end-of-note damping. amount 0 = none
    /// (also cancels a damping in progress: the pedal catching a note), 1 = the calibrated
    /// note-off rate, reached over time_s. Amounts above 1 damp faster in proportion, up to
    /// MAX_DAMP_AMOUNT (4).
    Damp { string: u8, amount: f32, time_s: f32 },
    /// Right hand. force 0..1 (maps to newtons inside the core). pos = pluck point as a
    /// fraction of the CURRENT sounding length from the bridge. angle 0 = parallel to the
    /// board, 1 = straight into it. load_s = how long the finger loads the string before
    /// letting go. A pluck ends a Mute on its string (same hand), not a Damp.
    Pluck { string: u8, force: f32, pos: f32, angle: f32, load_s: f32 },
    /// Right hand rests on the string: hard stop (panic, all-sound-off).
    Mute { string: u8, time_s: f32 },
}

pub struct BridgeForce { pub parallel: f64, pub normal: f64 }

pub trait StringCore {
    fn prepare(&mut self, sample_rate: f64, open_hz: f64);
    fn gesture(&mut self, g: &Gesture);
    /// One sample of force on the bridge, both polarisations.
    fn tick(&mut self) -> BridgeForce;
    fn reset(&mut self);
}
```

Hammer-on, pull-off, slide and a fresh placement are different gestures: a hammer-on is a second slot landing above a held contact with an impulse; a pull-off is that slot releasing with an impulse while the lower contact is still down, so the lower contact sounds again; a slide is the same slot travelling; a fresh placement for a pluck lands with no impulse. Ending a note is a separate `Damp`, so lifting a finger (a pull-off) never damps by itself. The interpreter currently sends no impulses: every legato move is a slide, as SWAM's are (a fast one is a jump); the impulse paths stay in the contract and the cores.

Slide path (`gesture::glide_progress`, shared by both cores): the pitch moves at constant speed in semitones, with the first and last `GLIDE_EASE` (15 %) of `travel_s` speeding up and slowing down, so the 10-to-90 % time divided by 0.8 (how SWAM's slides were measured) is 0.85 `travel_s`. The interpreter turns a measured slide time into `travel_s` with `gesture::travel_for`.

Core knobs (decay, brightness) are a separate trait, `Tunable` with `CoreParam`, so the contract carries none of them.

String numbering: 0 = E1 (41.20 Hz), 1 = A1, 2 = D2, 3 = G2 (`OPEN_HZ`, `OPEN_NOTE`).

`transpose` (semitones, integer, -24..+12) defaults to -12: MIDI 40 sounds E1, as SWAM Double Bass does and as the owner's left hand expects (`docs/swam-measurements.md`). The corpus in `corpus/midi/` is written in that convention (written 40 = E1).

### How the placeholder waveguide realises it

One polarisation: `normal` is always 0. It keeps the finger slots and tunes to the contact nearest the bridge. A landing with an impulse that becomes the sounding contact adds a small hammer pulse; a pull-off impulse is ignored, so a pull-off makes no thump and the loop keeps ringing at the lower pitch. `Damp` ramps in the calibrated note-off damping (about 3 dB in the first 50 ms, then roughly 70 dB/s on A1 and 100 dB/s on D2, growing with f0), times `amount` (clamped to 0..`MAX_DAMP_AMOUNT`); `Damp { amount: 0 }` cancels it. Slides follow `glide_progress` in log frequency, at any level the loop is still running (it used to retune at once below an envelope of 1e-3, a pitch step where SWAM slides a decayed note); only a stopped, silent loop retunes at once. `load_s` is ignored. **Pluck onset:** the string's output (not the loop) fades in over `PLUCK_RISE_S` (4 ms, raised cosine; a pluck on a ringing string first ramps the old output down over the pluck delay), because SWAM's string sound starts that much softer (`docs/swam-body-fit.md`, attack). With it the takes' rise time (10 to 90 % of the first 80 ms envelope) is 16.1 ms against SWAM's 16.3 (3.3 ms before).

### The finite-difference string (`dsp::fd`, engine parameter `core = 1`)

**Scheme.** The stiff, lossy string of Bilbao (*Numerical Sound Synthesis*, ch. 7) with contacts, one polarisation (`normal` is always 0), simply supported ends, explicit except for the contact terms:

```
rho A d_tt u = T d_xx u - EI d_xxxx u - 2 sigma0 rho A d_t. u + 2 sigma1 rho A d_t- d_xx u
               - K(x,t) mu_t. u - R(x,t) d_t. u + f(x,t)
```

Every grid point stores its own `cmx`/`idn` coefficients, so contact stiffness `K` and damping `R` only change those two arrays. The update stays one explicit pass with no linear solve. The string is 1.06 m long, at 290 N with B = 1e-4. The wave speed is tuned so the open first mode lands on `OPEN_HZ`. The grid is the coarsest the stability bound allows (with 0.2 % margin, at sigma1 = 2e-3): N = 281/238/200/166 cells at 48 kHz (E..G), 411/352/300/255 at 96 kHz and 268/226/190/157 at 44.1 kHz. Two state vectors leave room for a second polarisation. A fingerboard barrier would be another per-point force.

**Fingers.** Each finger is a raised-cosine bump of K = 1e7 N/m² and R = 1000 N s/m² × (L − x)/L, 4.5 cells wide, applied implicitly. R scales with the sounding length beyond the finger: a constant R took so much energy from short, high notes that the G string at 24 semitones decayed at 81 dB/s with no extra damping (34 dB/s with the scaling). The bump and the nut-side strip use short Taylor series for cos and sin. There are two finger slots plus two shadow contacts, so a releasing finger keeps its contact while its slot lands somewhere else. Behind the stopping finger (nut side) a damping strip, R = 5 N s/m², follows the finger smoothly. It holds the dead segment still, as the hand does.
- A landing ramps K in over 1.5 ms.
- A release ramps K out over `pressure_s` (at least 1 ms).
- A slide moves the bump along `glide_progress` (constant speed, eased ends). Its duration is at least `GLIDE_PEAK_SPEED` (1/0.85) × Δx / 10 m/s, so the peak finger speed stays at or under 10 m/s.
- Pressure scales K. Below 0.5 the note is a ghost: it gets a heavy uniform damping, 600 to 1200 dB/s.
- A hammer-on impulse is a 1 ms force pulse, 0.01 N s per unit, just on the bridge side of the landing finger. A pull-off impulse is a pulse at the releasing finger over `max(pressure_s, 1 ms)`.

**Tuning.** Contacts are finite and smooth, so where the finger sits is not where the note sounds. `prepare` therefore solves the damped quadratic eigenproblem (z²D − zP + C)φ = 0 for the lowest mode. It uses Ruhe's nonlinear inverse iteration with banded complex solves, for every finger position from −W/2 to 25 semitones (`fd::MAX_SEMIS`) in steps of h/4. Pitch-to-position is a monotone interpolation of log2 f over that table. The calibration is cached per (rate, string): about 0.1 s at 48 kHz and 0.2 s at 96 kHz. Measured on rendered plucked notes, the worst error at 0..24 semitones, whole and fractional (+0.37), is 0.60 cents at 48 kHz, 0.58 at 44.1 kHz and 0.27 at 96 kHz. The ignored test `pitch_table_full_sweep` measures this. Legato notes (hammer-ons and slides up to 23 semitones, measured 0.15 to 0.95 s after the move) read about 1 cent flat; the worst is 1.5 cents at 48 kHz, 1.6 at 44.1 kHz and 2.7 at 96 kHz.

**Losses.**
- sigma0 and sigma1 are set from a two-point T60 fit: per string, T60 at the fundamental (5.3/4.0/4.55/3.9 s, E..G) and 1.0 s at 2 kHz. The `decay` and `brightness` knobs scale the two T60s relative to their defaults, 3.5 s and 0.35 s.
- The faster decay of stopped notes is passive damping, not a contact loss (the cheap option). It is an extra uniform sigma0 while a finger stops the string, taken from `STOP_EXTRA_DB_S[string][semitone]` and interpolated in pitch. That table comes from `examples/fd_decay_sweep.rs decay`, which plays every string at every semitone 0..25 through the engine and fits a smooth target through SWAM's v80 level drop (0.1 to 0.9 s), extended above G3. Its residual at 48 kHz is 0.0 dB/s.
- The uniform sigma0 (open losses + stop table + `Damp` + ghost + mute) moves through a 2 ms smoother, and a change of it rebuilds every point's coefficients. That rebuild runs every 16 samples (and once more when the smoother settles), not every sample. The energy balance uses the sigma0 actually applied.
- `Damp` adds a uniform sigma0 of 56 dB/s × (f0 / 55 Hz)^1.95 (at most 300), times `amount` (at most `MAX_DAMP_AMOUNT`), ramped over `time_s` and smoothed over 2 ms. `Mute` adds 3000 dB/s.

**Pluck.** The force rises as a raised cosine over `load_s` (at least 0.5 ms; the interpreter sends 3 ms) to `force` × 8 N, then releases over `PLUCK_RELEASE_S` (0.3 ms; it was 1 ms, which left the bare FD string 32 dB below the waveguide at 2 kHz). It acts at `pos` of the current sounding length from the bridge. Its width is 2 cm, narrowed so it stays inside the sounding segment. `angle` is ignored. The output is the bridge force, including the stiffness term: `(T u_{N-1} − EI δxx u_{N-1}) / h`. It is scaled by 0.0102.

**Output match.** The scheme still loses far more above 500 Hz than the waveguide does (with the 0.3 ms release, −8 to −19 dB from 500 Hz to 2 kHz), and the body bank was fitted on the waveguide. So `Switch` runs the FD model's bridge force through `fd::CoreMatch`: three first-order shelves (zeros 194, 194 and 4879 Hz, poles 1299 Hz ×3, bilinear and prewarped, so +12 dB/octave from 194 Hz to 1.3 kHz, flattening above 4.9 kHz), then `CORE_MATCH_GAIN`. It was least-squares fitted so the bare FD string's third-octave long-term spectrum on the four takes matches the bare waveguide's (1.9 dB rms, 30 Hz to 8.5 kHz, worst +6.6 dB in the 4 kHz third). The FD core alone (`Fd::tick`, and every test in `tests/fd.rs` that drives it directly) stays the raw force.

**Level.** The pluck force is also scaled by `PLUCK_GAIN_DB[string][semitone]` (−2.8 to +2.3 dB). The rule: a velocity-80 pluck has the waveguide's RMS over its first 300 ms, unless that would put its peak (first 150 ms) more than 1 dB above the waveguide's; then the whole table sits 0.4 dB lower so the four takes match SWAM's loudness. High FD notes decay faster than the waveguide's (as SWAM's do), so an RMS match alone put their attacks up to 7 dB over the waveguide's and into the limiter; with the cap, notes from about written 74 up are 2 to 8 dB quieter in RMS than on the waveguide. The table comes from `examples/fd_decay_sweep.rs level`; its residual against the rule is under 0.1 dB at 48 kHz (`pluck_level_matches_the_waveguide`), and at most 0.17 dB at 44.1 kHz and 0.41 dB at 96 kHz (ignored test `pluck_level_sweep_other_rates`). Hammer-on and pull-off impulses are not scaled.

**Energy.** With H = kinetic + tension + stiffness − σ1 correction + ¼h ΣK(u⁺² + u²), the scheme satisfies the following exactly at every step:

```
H^{n+1/2} − H^{n−1/2} = W_K − k Q + k P
W_K = h/4 Σ (Kⁿ − Kⁿ⁻¹)(uⁿ² + uⁿ⁻¹²)
Q   = h Σ (2σ0 ρA + R)(δt. u)² + 2σ1 ρA h Σ (δx+ δt. u)²
P   = h Σ f δt. u
```

W_K is the work done by contacts that change in time (landing, release, pressure, motion). It is not sign-definite. `Fd::track_energy` turns the bookkeeping on. The tests close the balance to about 1e-14 of max H per step for a static finger, interrupted slides, abrupt landings on a ringing string, pressure changes, a hammer-on and pull-off, and random reversals at the speed limit. They also bound how much energy the fingers may add: at most 1.1 × the adiabatic gain 2^(Δsemis/12) of the highest pitch reached.

**Real time.** Nothing allocates after `prepare`, including core switches (`tests/fd_no_alloc.rs`). Denormals are avoided by construction rather than by FTZ: every 64 samples the core checks max |u|. Once it has been below 1e-12 m for four checks with no force active, the state is zeroed and the update is skipped until the next gesture. Ramps are counted, and the 2 ms loss smoother snaps to its target once within 1e-9. `examples/fd_bench.rs` plays 4 strings ringing with all fingers sliding, in 64-sample blocks, on a Ryzen 7 7840U pinned to one core, on a shared desktop:

| Rate | Mean | p99 | p99.9 | Worst | Blocks over the period |
|---|---|---|---|---|---|
| 48 kHz | 8.0 % | 11.7 % | 12.6 % | 14.3 % | 0 of 10500 |
| 96 kHz | 20.0 % | 26.5 % | 30.8 % | 34.5 % | 0 of 21000 |

The waveguide on the same run: 1.6 % and 3.1 % mean. The load average was about 3.6. An earlier run under similar load had 2 of 21000 blocks over at 96 kHz, both without a gesture, so the worst case there is preemption. It has not been measured on an idle machine.

**Switching (`dsp::switch`).** `Switch` holds both models; only the active one and one fading out run. Each has a gain that moves over 30 ms (raised cosine). On a change the new model, if silent, is reset, the current fingers, damping and mute are replayed into it, and it starts at full gain, so its next pluck is not faded in. The old one fades out and keeps receiving left-hand gestures (fingers, damping, mutes), but no plucks. A change during a fade reverses it smoothly from where it is. The new model does not inherit the old one's vibration: a note ringing across a switch fades out, and the next pluck sounds on the new model.

**Range hand-off.** The FD grid cannot hold a sounding length shorter than 25 semitones above the open string (`fd::MAX_SEMIS`). With `core = 1`, a finger landing beyond that switches the string to the waveguide, which plays the note in tune; the next pluck within range switches it back. The interpreter and the gesture stream are unchanged. Written notes 81 to 101 on `core = 1` render identical to the waveguide. Above about written 104 the waveguide itself is out of tune (+310 cents at 105) and the pitch analyser fails above 101; that is outside this work.

**Limits and deferred items.**
- **The stop and level tables were fitted at 48 kHz.** At 96 kHz stopped notes decay up to about 6 dB/s faster (G string near 24 semitones); at 44.1 kHz within 1 dB/s.
- **High notes have a sharper attack than the waveguide.** Their RMS falls faster after the attack. The level rule caps their peaks at 1 dB over the waveguide's, so they are quieter overall instead (above). Whether that sounds right is the owner's call.
- **The FD core's crest factor is higher than SWAM's.** On the takes it is 2.0 to 3.3 dB over SWAM's on three of four, and hard notes on keys 52/53 with an earlier note still ringing pass the limiter knee by up to 1.2 dB (take a: 419 samples over the knee, in two places; take b: 43). Single velocity-127 notes peak at −3.1 dBFS at most.
- **Fast slides at 96 kHz are near the click limit.** The HF (above 6 kHz) 2 ms RMS of a 0.5 to 12 semitone slide in 0.15 s is −60.8 dB against the signal, as it was with constant finger R.
- **The calibration and stop table assume the default `decay`/`brightness`.** Other settings scale the open-string losses, so their pitch and stopped-decay errors are unmeasured.
- **A finger landing on a displaced string stores the bump's spring energy at once.** A real finger meets the string where it is. In the random-landing test, the fingers added about 0.3 × the energy the plucks put in. A landing whose spring rest position starts at the string's current displacement is deferred.
- **Physics not modelled yet.** The pluck angle and the normal polarisation, any pluck-finger catch or release noise, and a lift thump. (The fingerboard barrier came in round 5, below.)

### Round 5: fingerboard, pluck direction, tension modulation (FD core only)

The aim: core 1 should stop sounding like a smooth electric bass. The waveguide (core 0) renders bit-identical to round 4: takes a-d with `core=0`, compared with `cmp` against a build of 44ced7b.

The first round-5 build failed its check. This section describes the second build. What changed between the two is under "Fixes after the check".

**What was added.**
- **Fingerboard.** A one-sided barrier from the stopping point (finger or nut) to the end of the board, 0.86 m. Force density is K [η]+^1.5, with K = 1e7 and Hunt-Crossley damping β = 1e-3 s/m. The gap follows the string over the board: nut clearance 0.5 mm, action 7 mm at the board end, 1.5 mm relief. A stopped string runs on a 1 cm finger pad with zero clearance, then straight to the bridge. Every gap is multiplied by a scale: 0.01 × 2^(4 (0.8 − fbi)) at the stopping point, fading to the real clearance over 1 m toward the bridge. On an open string the scale at the nut is 6 × larger, and it fades the same way. fbi 0 turns the board off.
- **Pluck direction** (`pluckdir`, default 0.3). The fraction of the motion toward the board. Only the board sees it.
- **Tension modulation** (`tmod`, default 0). Kirchhoff-Carrier, EA = 4e5 N × tmod, over the sounding length. It is off by default; see below.
- **Scheme.** Both forces share one scalar auxiliary variable (SAV). The update stays explicit, with one rank-one correction per sample. The energy argument is in the doc comment on `Fd`. The stopped profile fades in over 20 ms once the finger has landed and is still, and out over 3 ms when it moves. Without that, a slide pumped energy into the string.
- **Losses.** Stopped notes get 3 × the open string's sigma1, capped at 2e-3 (Mansour 2016; the cap binds on D and G). Open E's high-frequency T60 is 0.85 s (was 1.0).
- **Burst.** On core 1 the burst is scaled by 0.15. After a note-off it is up to 20 dB lower, recovering linearly in dB over 150 ms.
- **Pluck timing.** A pluck now starts at the next sample tick, after all of that sample's gestures. It then moves the nut-side damping strip to the new stopping finger at once, and makes any finger still leaving bridge-side of the new note finish leaving within the pluck release time.
- **Level.** `CORE_MATCH_GAIN` is 0.3 dB lower than round 4. Takes a-d on core 1 peak at −2.7, −2.8, −7.1 and −4.3 dBFS (limiter knee −1.94). The engine test measures core 1 1.6 dB under core 0 on a walking line (allowed: 2 dB).
- **Parameters.** `fbi`, `pluckdir` and `tmod` are in the engine, the plugin (a "String model" remote-controls page) and `render --list-params`. Old ids and presets are unchanged.

**Fixes after the check.** The check found five failures. Numbers in brackets use the checker's estimators: partial ripple over partials 1-10 from 0.1 to 1.5 s, and the default render minus the fbi 0 render, re the signal, in four windows.

1. **No partial ripple** (v120: 0.07, 0.03, 0.05 dB on keys 46, 52, 61; SWAM 2.24, 3.03, 2.61). Cause: the board was hard (K 1e10) and the pad had 0.2 mm clearance, so the string only touched at the very start of loud notes. A sweep showed two regimes. A hard board at near-zero gap acts like a sitar bridge: it throws energy into the upper partials, the finger and the stopped loss remove it, and the note loses 4-8 dB. A soft board at a tiny gap scale exchanges energy slowly between the low partials, with little loss. That is what SWAM's partials do. Change: K 1e7, pad clearance 0, gap scale 0.01 fading over 1 m. Now 0.59, 2.26, 2.61 dB. Raising β (to 30 ×) or adding constant contact damping only lowered the ripple.
2. **Board effect only from v80, gone by 0.6 s at v75** (SWAM: −19 to −22 dB at v30, and it lasts). Same cause and change. Now at v30 the effect is −34 to −29 dB on key 46, −31 to −27 on 52 and −20 to −25 on 61, steady over all four windows. At v75 it is −5 to +3 dB, also steady.
3. **Burst at v120 too low** (median 9.3 dB, SWAM +20 to +27). Cause: the hard board's buzz filled the 20-40 ms window the burst is measured against. The soft board does not buzz there. Now 40.0, 35.7 and 27.4 dB on keys 46, 52, 61 (SWAM 27.3, 28.0, 27.4), and 21.0 on open E (SWAM 25.7). Stopped notes are now above SWAM; see "Short of target".
4. **First G-string note after a high G-string note came out as the linear core** (79 then 60: −30 dB). Two causes. The nut-side damping strip slid toward the new finger over its normal glide, so it still stopped the string near the old high note while the pluck loaded. And the finger of the old note was still leaving, bridge-side of the new one. Either way the pluck excited a short segment of string. Change: the pluck timing above. A new test plays 79 then 60 and compares 60 with 60 played alone: now −0.23 dB. With the change taken out, the same test reads −18.8 dB and fails.
5. **Open E above the gate was a large departure** (no change up to v77, +9 dB at v125, centroid dark-then-bright up to 876 Hz, +61 cents at v120; SWAM gates at 67-68 with at most −3 dB). Cause: the open string used a uniform gap scale over the whole board with the hard board, so above the gate it slapped. Change: the soft board, and the open scale fades from the nut like the stopped one. Now the change is −112 dB at v62, −60 at v68, −44 at v74, −35 at v80 and −8 at v122 (SWAM −119 at v60, −43 at v70, −28 at v80, −3 at v127). At v120 the change is −5 to −1 dB re signal, the early pitch is +4.8 cents, and the centroid goes 133, 141, 150, 152 Hz at 10, 50, 200, 400 ms (SWAM 180, 163, 161, 155).

**Why tension modulation is off.** Each 0.1 of `tmod` raised the early pitch by about 3 cents. The board contact alone already makes hard notes start sharper than SWAM's. It stays available as a parameter.

**Measured** (tools/refgap `round5`: keys 40, 46, 49, 52, 61 at velocities 30, 75, 120, core 1, defaults). Medians over the twelve stopped notes unless marked. Rows marked "checker" use the checker's estimators.

| | real range | SWAM | round 4 | round 5 |
|---|---|---|---|---|
| Partial ripple, dB (refgap) | — | 1.26 | 0.12 | 0.34 |
| Partial ripple v120, keys 46/52/61, dB (checker) | — | 2.24 / 3.03 / 2.61 | 0.01 / 0.01 / 0.03 | 0.59 / 2.26 / 2.61 |
| Board effect at v30, keys 46/52/61, dB re signal (checker) | — | −19..−11 / −22..−11 / −19..−11 | none | −34..−29 / −31..−27 / −25..−20 |
| Partials 5-12, early slope, dB/s | −56 to −100 | −73 | −54 | −41 |
| Open E, same slope, dB/s | several × longer | −15 | −13 | −13 |
| Partials 5-12, late slope, dB/s | −5 to −21 | −43 | −47 | −45 |
| Early pitch (20-100 ms) v120, keys 46/49/52/61, cents | about +6 | +15 / +12 / +21 / +36 | +1 / 0 / +1 / +1 | +23 / +23 / +30 / +53 |
| Open E early pitch v120, cents | — | +1 | −1 | +5 |
| Burst: 3-10 kHz, first 5 ms re 20-40 ms, dB (all notes) | +20 to +27 | 22 | 37 | 29.7 |
| Spectral centroid peak (all notes) | — | 20 ms | 5 ms | 130 ms |
| Open E board gating (change, 20-150 ms) | — | from v70 (−43 dB), v127 −3 | none | from v68 (−60 dB), v122 −8 |
| Note after a high note on the same string, dB re alone | 0 | — | 0 | −0.2 |

**Tests** (`tests/fd_nonlinear.rs`). 20 s of maximum plucks every 30 ms, on the lowest and highest notes, with fbi, pluckdir and tmod at 1, at 44.1, 48 and 96 kHz. In that run the energy books balance to under 3e-14 J per step, and the energy never exceeds the plucks' input. Silence after note-off reaches exact zero by about 7.3 s. Sustained pitch (0.5-1.5 s) has a worst error of 0.6 cents over keys 40-79 at velocities 30 and 120. Block sizes 1, 64 and 480 render identical samples, at the defaults and with tmod 0.5. fbi 0 / tmod 0 reproduces the round-4 core exactly on an open A pluck (fixture from the round-4 source). The SAV energy test covers slides, a release and an abrupt landing. A note after a high note on the same string keeps its level within 1.5 dB. The older `tests/fd.rs` tests run on the linear core (fbi 0, tmod 0).

**Cost.** Mean share of a 64-sample block, 4 strings sliding, defaults: 15.6 % at 48 kHz and 41.7 % at 96 kHz (linear core 8 % and 20 %). Tension modulation is off by default; turning it on costs more, because it reaches every point.

**Short of target.**
- **The centroid peaks late** (130 ms, SWAM 20 ms). At v75 and v120 the board moves energy into the upper partials after the attack, so some notes go dark-then-bright instead of bright-then-dark. Key 61 at v75 goes 278, 456, 536, 442 Hz at 10, 50, 200, 400 ms (SWAM 278, 199, 151, 152). Key 52 at v75 has partials 5-12 rising at +11 dB/s early. This trades against the ripple. In a short sweep, K 3e6 gave a 25 ms peak but a ripple median of 0.17 dB, and K 5e6 or a 0.5 m span gave neither. The ripple was the failure asked for, so 1e7 stays. The choice is a listening call.
- **Ripple is still short on soft notes and on key 46.** The refgap median is 0.34 dB against SWAM's 1.26. Key 46 at v120 is 0.59 against 2.24.
- **The board effect at v30 is weaker than SWAM's on keys 46 and 52** in the later windows, by 10-15 dB.
- **Hard stopped notes start sharper than SWAM** by 7-18 cents over 20-100 ms. Key 61 at v120 is +53 (SWAM +36). This is the board contact, not tension modulation, which is off.
- **The burst on hard stopped notes is high** (36-40 dB on keys 46 and 52, SWAM 27-28). Scaling the burst cannot fix it. With no burst at all the refgap median is still 25.5 dB, because the string's own release transient is measured against a quiet 20-40 ms window. The burst gain of 0.15 was chosen from the sweep (0.1 gives 28.8 dB, 0.2 gives 30.7).
- **Late decay of partials 5-12** is −45 dB/s against a real −5 to −21. The two-parameter loss cannot make a knee, and none was faked.
- **Pluck levels were fitted on the linear core.** With the board on, stopped notes are 0.1-3 dB quieter at 100-300 ms than with fbi 0.

**Not checked.** No listening by an owner; that is the judgement this round waits on. 44.1 and 96 kHz were not measured with refgap. Non-default `decay`/`brightness` with the board was not tried. A per-string board stiffness was tried only once (G at half K: key 61 v75 better, v120 worse) and not adopted. Aliasing was only scanned as the energy share above 16 kHz in the audition clips: −101 to −127 dB for round 5, against −102 to −115 for SWAM.

**Audition.** `cache/round5/audition/{swam,r4,r5}/k<key>_v<vel>.wav` (2.5 s from 20 ms before the onset) and `phrase.wav` (take a, first 20 s). Each note's three clips are at −20 LUFS integrated. Page: `cache/listen/take1/round5/index.html`. The r4 clips come from round 4's sources (a `git archive` of 44ced7b built into a separate target directory). r4's `r5_notes` render and take a used that binary with `core=1`.

### Core 2: string and body together (`dsp::fd` with `set_coupled`, `dsp::bridge`, engine parameter `core = 2`)

**Why.** Cores 0 and 1 drive the body one way, so a string never loses energy to it. On 250 recorded notes of a real bass (University of Iowa, kept in `cache/`), partials near 62 and 101 Hz decay 3 to 5 times faster than their neighbours on every string, open E, A and D decay about half as fast as the notes above them, and partials ripple at every dynamic. Core 2 is identified from those notes, not from SWAM.

**Model.** Each string is the finite-difference string of core 1 in two polarisations, both ending on one moving bridge shared by the four strings. The bridge is a bank of modes (`bridge_modes.rs`, generated by `gates.bodytable`). Each sample the bridge moves the string ends and the strings' end forces (tension, frequency-dependent loss and bending) drive the bridge. The sound is the radiation of the same modes, so body colour and body loss are one thing. `joint_conserves_energy` checks that the joint neither makes nor loses energy with the losses off.

**Losses.** `OWN_LOSS` holds each string's own damping, fitted in a closed loop (render, measure, correct). What the bridge takes comes on top of it. The two polarisations differ by `POL_DETUNE` and by their losses, which gives the beating and the fast-then-slow decay.

**Contact.** The fingerboard acts on the normal polarisation at `COUPLED_GAP_SCALE` of the real clearance, against 1% in core 1. It adds buzz to hard notes and does not cause the beating. `fbi` moves it over `COUPLED_FBI_OCTAVES`; at full, hard notes brighten late more often than the real bass does. `tmod` does nothing here: the bridge would have to feel the added tension.

**Pluck noise.** The same burst as the other cores, proportional to force, and without core 1's 20 dB dip after a note-off. That dip is SWAM's, and in a walking line it removed the finger noise from nearly every note.

**Pitch.** On a rigid bridge the string is within 1 cent. The moving bridge pulls notes near a body resonance, by up to 17 cents (string A, semitone 15); the recorded bass scatters by -14 to +33. The 3-cent rule does not apply to this core.

**Pluck variation (`pluck_var`, plugin id `pluckvar`, default 0).** Each pluck draws its own finger width, release and pull time, position and angle, knock length, level, direction and shape, and finger-noise level, decay and start. The draws are seeded, so a render repeats. Without it, four plucks of one note at one velocity differ by 1.8 dB over the first 50 ms above 500 Hz (`gates.sameness`); recorded repeats differ by 6.7 dB (Sneakybass) and 4.2 dB (VSCO, six notes only). A player's spread of velocity and pluck position brings the synth to 3.0 dB, the control to 4.1 at 0.5 and 6.2 at 1. The ranges were set once and not fitted; the gates of round 6 still pass at 1. Pluck position and variation are read once per pluck and are not smoothed in the plugin, so a host modulator that moves at note-on reaches that note.

It works only while Humanize is above 0, so one control turns off everything random.

**Controls that do nothing here:** body amount and tension modulation.

**Level.** `COUPLED_GAIN_DB` evens the notes two thirds of the way to equal loudness.

**What is not shown.**
- The gate numbers were used to set the constants, so passing them is not independent evidence. One bass, one player, one room.
- Fits of decay shape to held-out pitches did not favour body coupling or two polarisations over smooth losses. The case for coupling is the fast-decaying partials at fixed frequencies.
- CPU was measured on a busy machine: about 28% of a 64-sample block at 48 kHz and 80% at 96 kHz. Single blocks exceeded 100%. Treat 96 kHz as unsupported until that is measured on an idle machine.
- Choosing or leaving core 2 while playing cuts the sound and allocates on the audio thread.

## Engine (`dsp::engine`)

`Engine<C: StringCore + Tunable = Switch>` owns the interpreter, four cores (string `s` prepared at `OPEN_HZ[s]`) and the body. Each gesture goes to the core of its string. Every sample the four bridge forces are summed, in a fixed order, into the body's single input as `parallel + BODY_NORMAL_WEIGHT * normal`. The weight stays 1.0 until the body models both directions. The default core, `Switch`, holds the waveguide and the FD string. The parameter `core` (0 = waveguide, the default; 1 = finite difference; 2 = string and body) selects between them through `Tunable::select_core`, and can be switched while playing. In the plugin it is the "String model" parameter, stable id `core`, and defaults to 2, "String and body"; the engine and `render` keep 0. In `render` it is `--set core=1`.

## Interpreter (`dsp::interp`)

Input: timestamped `MidiEvent`s (note on with velocity, note off with release velocity, CC). Output: `Gesture`s, some immediate and some scheduled a few milliseconds later (a small fixed-capacity queue; no allocation).

It is causal and adds no latency: overlap is already known when a note-on arrives. The line is monophonic, like SWAM.

### String choice

All of it lives in the interpreter; the cores only ever see their own string. It follows SWAM Double Bass, measured from outside (`docs/swam-measurements.md`, sections 1 to 6 and "Proposed interpreter rule"); the rule there is `tools/swam/heldout/rule.py`.

- A plucked note goes on its home string (`pluck_string`): the highest string on which it is at least `HOME_MIN_SEMIS` (5) above the open note, else E. In written pitch: 40-49 on E, 50-54 on A, 55-59 on D, 60 and up on G. Keys below E1 (written 40 at the default transpose) are ignored, as in SWAM, which is silent there: no sound, and they do not count as held (they used to play the open E string, a wrong pitch).
- Each string has a slide window (`SLIDE_WINDOW_SEMIS`, semitones above the open string): E 0..11, A 4..11, D 4..11, G 4..23. In written pitch: E 40-51, A 49-56, D 54-61, G 59-78. A second key over a held one can slide only inside the window of the string the held note is on, and the slid note stays on that string. So the decision and the fingering agree.
- When a plucked note lands on another string, the previous string gets `Damp { amount: string_change_damp, time_s: string_change_s }` (default 1 and 30 ms: the note-off rate), also with the pedal down. Measured against SWAM (held note level 200 ms after the second key, synth waveguide / FD / SWAM's slowest cells): E -13 / -13.5 / -8.6 dB, A -21 / -27 / -14, D -29 / -42 / -17, G -52 / -60 / -30. So both cores already stop the old string at least as fast as SWAM, and the default stays at 1; amounts up to 4 are allowed.
- Double stops (`layer_double_stops`, default on; `layers`): when the held key is still down and the new note is plucked on another string at a 4th, 5th, minor 7th or octave (`LAYER_INTERVALS`: 5, 7, 10, 12 semitones either way), 11 below (`LAYER_INTERVALS_DOWN`), or 14 semitones or more apart (`LAYER_WIDE_SEMIS`), the held string is not damped: it rings with its natural decay until its own key goes up, then gets the note-off damping. If the upper key goes up first, its string is damped and the line is back on the held string (no slide back, no new pluck). This is SWAM's "L" against "R": in 75 random pairs the old string's level 150 ms after the second key (relative to just before) was -3 to -6 dB at those intervals, at every second velocity, and -8 to -24 dB at 2, 3, 4, 6, 8, 9, 11 up and 13 (`grid_ls_adv` shows the same split at held 50, 52, 55). The interval rule is my fit to those pairs; 2 of the 75 disagree with it (-11 ringing once at velocity 56, +5 damped once at 117). With `layer_double_stops` off every string change damps.
- Ownership: every finger contact is owned by the key that put it there. A key only moves or lifts its own fingers on its own string, so releasing one key can never silence or retarget another string.

### Rules

Constants are `InterpParams` fields or named constants in `interp.rs`, not literals. Velocities in the rule are MIDI units: vs = round(velocity × 127), at least 1.

A second key "over a held one" means: a key is held whose note is sounding (or can come back), or the last key went up at most `legato_grace_s` (6 ms) before. Then:

| Second key | What happens |
|---|---|
| Held note younger than `near_simult_s` (40 ms) | A new pluck on the home string |
| Inside the held string's window, vs <= `legato_max_vel` (51), \|interval\| < `WIDE_SEMIS` (5), or vs <= `wide_slide_max_vel` (24) | Slide: the sounding finger travels to the new stop, no pluck, over `travel_for(T)` with T from the slide-time law below |
| Inside the window, \|interval\| >= 5, vs 25..51 | Jump: the same slide over `JUMP_S` (45 ms) |
| Inside the window, vs > 51 | A new pluck on the home string |
| Outside the window, vs <= 51 | A new note on its home string: a pluck at its own velocity, fully stopped (never a ghost note) |
| Outside the window, vs > 51 | A new pluck on the home string |
| Either of the two above, on another string at a double-stop interval, the held key still down | The same pluck, and the held string rings on (double stops, above) |
| The same pitch again | A new pluck |
| Force-legato pedal down | Slide inside the window whatever the velocity (no jumps); outside it, a new note |

Slide-time law (`slide_time`): T = max(T2(vs) × G(\|interval\|) × (0.93 going down) × `slide_scale`, 45 ms). T2 is SWAM's time at an interval of 2 (`SLIDE_T2`: 534, 347, 228, 113, 72, 47 ms at vs 1, 5, 10, 20, 30, 45), interpolated in log velocity and flat outside. G (`SLIDE_INTERVAL_FACTOR`) is 0.66, 1.0, 1.22, 1.40, 1.55, 1.60, 1.67, 1.76 for 1..8 semitones, then +0.05 per semitone.

| Situation | Gestures |
|---|---|
| Note on, plucked | On the home string: previous string `Damp` (string change, above); a `Damp { amount: 0 }` if this string was damped; a finger lands with no impulse (none for an open string; other fingers on the string leave); `pluck_delay_s` later `Pluck { force = velocity^velocity_curve }` |
| Note on, slide or jump | One `Finger` move of the sounding finger on the held note's string (fingers it would cross leave); after a key-up inside the grace, a `Damp { amount: 0, time_s: CATCH_S }` first |
| Note off of the sounding key, the key now on top still held and inside the sounding string's window | The finger slides back over the return time (`return_time`, linear in release velocity: from above 0.5, 0.112, 0.046, 0.115 s and from below 0.5, 0.116, 0.013, 0.012 s at release velocity 1, 20, 64, 127; the pedal does not change it). A short second note returns from wherever its slide had got to |
| Note off of the sounding key, the key now on top still ringing on its own string (a double stop) | `Damp { amount: 1 }` at the note-off time on the released note's string; the line is back on the held string |
| Note off of the sounding key, the key now on top not reachable on the sounding string | Nothing: the released note rings on (SWAM, `grid_ls_rel` +7). The keys still held are silent; a note over them is decided as with nothing held, and the last key-up damps the sounding string |
| Note off of a double stop's lower key (its string still ringing with its note) | `Damp { amount: 1 }` at the note-off time on that string, also with the pedal down (the pedal sustains the line's last note only) |
| Note off of a key that is not sounding | Its finger leaves if it is still down behind the sounding one (silent) |
| Note off, nothing held | `Damp { amount: 1, time_s: lift_s }`; release velocity changes the time only if `release_vel_depth` > 0 (default 0) |
| Note off, nothing held, pedal down (let ring) | nothing: the note rings with its natural decay |
| CC64 down (>= 64) while a released note is being damped, nothing held (let ring) | `Damp { amount: 0, time_s: CATCH_S }`: the damping stops, the note rings on |
| CC64 up, nothing held, a note was let ring | `Damp { amount: 1, time_s: lift_s }` |
| CC64 in the other modes | off: ignored; force legato: as in the table above |
| CC11 | Scales pluck force of following notes by `1 - cc11_depth (1 - cc11)`; `cc11_depth` defaults to 0 |
| CC120 / CC123 | `Mute` every string and clear everything / `Damp` every string and cancel any pending pluck |

A plucked note below `ghost_vel` is a ghost note: its finger lands with pressure < 0.5 (also on an open string) and the core's ghost damping applies. A soft new note over a held key (outside the window) is not a ghost note. `ghost_vel` now defaults to 0 (no ghost notes), because SWAM has none: its velocity 1 to 9 notes ring with the normal decay and slide like any other held note (held-out set: a velocity-1 note at -57 dBFS 0.27 s after its key, a velocity-9 note at -69 dBFS after 1.2 s). On the 159-case held-out check this default moved agreement with SWAM from 84.9 to 88.1 % (waveguide) and 85.5 to 88.7 % (FD). The old default was 0.12; the plugin control (`ghost`) is unchanged. With the repo's guided tracker (`tools/swam/heldout/score.observe`) on the r3 held-out set plus `grid_ls_val_{age,age2,gap,vel,wide}` (619 decisions), agreement is 80.9 % strict and 84.8 % lenient on the waveguide core, and 83.5 / 87.4 % on the FD core once its pluck brightness gate is lowered from -40 to -70 dB (FD attacks measure -58 to -64 dB high-band level against SWAM's -25 to -40, with 18 to 94 dB bursts, so the -40 gate tuned on SWAM reads every FD pluck as an abrupt switch). Slide time where both slide: median error 10 %, p90 46 %, 71 to 74 % within 25 %. The largest remaining group is the +2 vs 40 G-string jump in `val_age`: SWAM reads 27 to 34 ms, the rule's 45 ms floor reads 53 to 56 ms.

Where this differs from SWAM, knowingly: three keys held at once, the 25 to 60 ms near-simultaneous range and the larger key-up gap a young held note tolerates in SWAM are not modelled (not measured or no rule found). SWAM's upward return at release velocity 64 and above gains about 1 to 2 dB; this synth's loses about 2 dB.

Parameters (engine `Param`, `render --set` name, plugin id): `LegatoVel` / `legato_vel` / `legvel` (0..127, default 51) and `SlideScale` / `slide_scale` / `slidescale` (0.25..4 in the plugin, default 1). The old `legato_max_semis`, `legato_vel_margin`, `hammer_vel` and `slide_time_max` (plugin ids `legmax`, `legmarg`, `hammer`, `slidemax`) are gone: the window, the absolute velocity line and the time law replace them. The other thresholds (`wide_slide_max_vel`, `legato_grace_s`, `near_simult_s`, `string_change_damp`, `string_change_s`, `layer_double_stops`) are `InterpParams` fields without a plugin control.

`pedal_mode` defaults to **let ring**, measured from SWAM Double Bass, the owner's reference (`docs/swam-measurements.md`, "Sustain pedal"): pedal down at note-off keeps the note ringing; pressed after note-off (SWAM was measured 30 ms after) it catches what is left of the damped note; pedal up with no key held starts the damping; new notes under a held pedal pluck normally and replace the old one. The pedal never changes a slide decision or the legato grace. An earlier default of off assumed the pedal had to stay free for a layered piano; the owner's reference says otherwise. Off and force legato stay as options.

Defaults that follow SWAM's measurements: release velocity and CC11 have no effect on plucks and damping (`release_vel_depth = 0`, `cc11_depth = 0`; release velocity does set the return time); `velocity_curve = 1.7`, about 27 dB from velocity 20 to 127 with little brightness change; note-off damping about 3 dB in the first 50 ms, then roughly 70 dB/s on A1 and 100 dB/s on D2 (the core's damping grows with f0).

### Scheduling

A pluck is due `pluck_delay_s` after its note-on (2 ms by default). Every scheduled pluck carries an owner, the generation of the note that scheduled it. When that note stops being the sounding note before its pluck is due (its key is released, or a legato note retargets the finger), the pluck is played at once, ahead of the gesture that made it obsolete: a short note still sounds, and no pluck ever lands after its note-off or at another note's pitch. A new plucked note cancels the pending pluck instead, on any string. CC120 and CC123 cancel it.

Same-sample order inside `Engine::process`: first the gestures scheduled earlier that fall due at this sample, then the events in the order they were queued, each followed at once by the gestures it makes due. The queue (16 entries) therefore only ever holds the pending pluck plus one event's immediate gestures (at most seven). If it ever overflows, plucks are evicted first, then finger gestures; a `Damp` or `Mute` is only ever replaced by a newer one. The output depends only on absolute event times, so any host block partition gives bit-identical audio (tested with blocks of 1, 17, 64, 512 samples and one whole-buffer block).

Any randomness must be seeded and deterministic so renders are reproducible.

**Humanize (`humanize`, 0..2; the engine and `render` default to 0, the plugin to 1).** The one switch for randomness, on every core.
- **Off (0):** no random number reaches the sound. A pluck depends on the notes, the parameters and what still rings. The finger noise is seeded from the pluck's own force and position, so two identical plucks are identical and a small change of either gives new noise. The interpreter's hand is state, not randomness: where the left hand last rested on the other strings changes a note about 30 dB down on core 2 until the next reset.
- **On:** each pluck's velocity gets a normal spread of 9 MIDI steps and its pluck position one of 15 % (relative), half of it drifting over about eight plucks. These are the spreads of the round 7 take the owner chose. Core 2 adds its own scatter of pluck point (8 %) and angle. All scale with the amount. Velocity changes after the slide-or-pluck decision, so it never turns a slide into a pluck, and notes under velocity 52 keep theirs. The numbers are seeded at reset, so a render from a reset repeats; a second pass without one differs.
- **From outside:** velocity and pluck position stay ordinary inputs in both states (humanize spreads around them), and pluck position can be modulated by the host. With humanize off, a host that repeats its own randomness (a Bitwig clip with a fixed Seed) repeats the sound.
- **Bounces are not special.** The plugin does not switch humanize by render mode: CLAP and VST3 use that only to say how much time there is, and a bounce should sound like what was heard.
- Tests: `humanize_off_depends_only_on_the_notes`, `humanize_on_varies_and_repeats_after_reset`, and `humanize_off_repeats` through the CLAP interface, which also checks that a host modulator reaches its own note.
- On one repeated note, humanize 1 gives a spread of 2.7 dB in `gates.sameness` (3.0 for a player's input, 0 when off).

## Body (`dsp::body`)

The body is a fixed bank of 28 parallel resonators fitted from outside to SWAM Double Bass (`docs/swam-body-fit.md`). It replaces round 1's hand-placed modes and the provisional two-pole output tilt; there is no direct path and no tilt.

- **Form.** Each mode is a TPT (trapezoidal) state-variable bandpass in `f64`, unity peak gain, k = 1/Q, with a signed gain. Modes at or above 0.45 fs get gain 0, so the bank is the same filter at 44.1, 48 and 96 kHz up to that limit. The sum is normalised to unit mean power gain over 40 Hz to 2 kHz (log-spaced grid) at the running rate, so the body amount fades between equal-loudness wet and the bare string. Body amount 0 is the bare string exactly.
- **Table.** `MODES` in `body.rs` is generated from `tools/bodyfit/out/body_modes.json` by `uv run --project tools/bodyfit python -m bodyfit.emit` (`--check` says whether it is up to date). The test `body_matches_fitted_json` parses the JSON, checks the table against it, and checks the running filter's impulse response at 48 kHz against the response the JSON records (`check_48k`, 31.5 Hz to 5 kHz in sixth octaves) within 0.5 dB.
- **Fit.** The 24 modes fitted from SWAM's probe notes (`body_modes_probe.json`) left the takes 4 to 5.6 dB too bright from 1.26 to 2 kHz and 15 to 30 dB short below 45 Hz. SWAM's energy there is a broadband floor down to about 8 Hz, not string harmonics; the held-out SWAM renders (`cache/refs/swam`) show the same two errors. `fit.py --correct takes_correction.json --extend 4` keeps the probe bank's 24 modes under one common gain and fits four more (24.5 Hz Q 1.5, 55.8 Hz, 1.42 kHz and 5.3 kHz) to the probe target corrected by the takes' measured error. On the takes the third-octave LTAS difference against SWAM (25 Hz to 10 kHz) is 1.9 dB rms on the waveguide and 1.8 dB on FD, from 26.0 and 35.2 dB with the previous build; on the held-out renders, 3.0 and 2.8 dB (25.3 before).
- **Tests.** Unity mean gain on a sweep; the 71 Hz rise, 170 Hz peak and 270 Hz dip; the JSON match; decaying impulse response at all three rates; body amount 0 is the bare string.

**Attack (finger noise).** Each string has a `Burst`, started by its plucks: seeded noise (splitmix seed per string, xorshift64*), band-limited by one-pole high-pass 4 kHz and low-pass 16 kHz, normalised to unit RMS. Its envelope rises linearly over 0.5 ms and decays exponentially with τ = 4 ms, ending after 24.5 ms. Its peak is 0.0038 × force^1.7, measured on SWAM: the burst grows faster than the string with velocity and does not depend on pitch. It is added after the bank (SWAM's burst is not body-filtered), inside the body amount, so body amount 0 has no burst. It is the same on both cores. Nothing allocates; the summation order is fixed, so output is bit-identical across block partitions and after `reset` (`attack_burst_is_present_and_deterministic`). On the takes the 4-8 kHz burst at the onset, relative to the 100-150 ms ring, is −47.9 dB (waveguide) and −49.3 dB (FD) against SWAM's −51 to −52 (−78 and −116 dB before). The pluck loading time stays the interpreter's 3 ms; the waveguide's onset fades in over 4 ms (above).

## Output level

At 0 dB output gain the engine applies a fixed trim, +14.05 dB, then the soft limiter (knee 0.8, −1.94 dBFS). The trim puts the four recorded takes (`corpus/takes/`) within 1 dB of SWAM's integrated loudness on both cores: waveguide −0.3, −0.5, −0.1, −0.3 dB; FD +0.4, +0.7, −0.4, −0.7 dB (the FD core's own level is `fd::CORE_MATCH_GAIN` and `PLUCK_GAIN_DB`). The held-out renders come out within −0.4 to +0.9 dB. On the waveguide no take reaches the knee (peaks −2.2 to −5.3 dBFS) and no velocity-127 note does, alone or in a hard chromatic line (`hard_notes_stay_under_the_limiter_knee_on_both_cores`: −2.8 and −2.3 dBFS). On FD single velocity-127 notes peak at −3.1 dBFS at most, but see the FD limits above for overlapping hard notes. The crest factor is still higher than SWAM's: waveguide 14.9, 14.9, 18.5, 15.4 dB against 12.5, 12.3, 15.9, 15.7. The takes' peaks come from keys 52 and 53 about 31 ms after the pluck; their second harmonic sits on the body's 167 Hz mode, and the waveform is peakier than SWAM's for the first 300 ms on those keys (not an attack overshoot: the rise time and the refit did not change it).

## Real-time rules for `dsp` and `plugin`

- No allocation, locks, syscalls or logging on the audio thread. The MIDI logger passes events through a lock-free ring to a background thread.
- Events are applied at their sample offset inside the block.
- Works at 44.1, 48 and 96 kHz. Flush denormals.
- Output must stay finite and bounded for any parameter values and any event stream.

## What an agent checks before asking S to listen

- `cargo test` (pitch within 3 cents across E1–G4, written 40–79, on whichever string the interpreter picks, decay to silence, no NaN under random event streams).
- `render` a corpus MIDI file and run `tools/analysis` on it.
- `clap-validator` on the built `.clap`.

S judges realism, feel and timing. Nothing automated stands in for that.
