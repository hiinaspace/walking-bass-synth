# Architecture

A monophonic plucked double-bass physical model, played from a MIDI keyboard's left hand. Native Linux CLAP for Bitwig.

## Signal path

```
MIDI events ──> Interpreter ──> Gestures ──> StringCore x4 ──> bridge forces ──> Body ──> audio
 (note on/off,   (what a bass     (what the     (physics, one       (summed)       (resonator
  velocities,     player would     two hands     core per string)                    bank)
  CC64, CC11)     do)              are doing)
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
    /// there over travel_s while pressed (a slide; 0 = as fast as the core allows).
    /// Released = the finger leaves over pressure_s; impulse != 0 makes it a pull-off pluck.
    /// Releasing does NOT damp. semis = fully-stopped pitch above the open string. The
    /// sounding length is set by the contact nearest the bridge (highest semis); open string
    /// = all slots released. pressure 0..1 (1 fully stopped; low = ghost/dead note with its
    /// own calibrated damping). impulse = signed transverse impulse [parallel to the board,
    /// normal to it], normalised (about 1 = a firm hammer-on).
    Finger { string: u8, finger: u8, target: FingerTarget, travel_s: f32, pressure_s: f32, impulse: [f32; 2] },
    /// Left hand relaxes onto the string: the explicit end-of-note damping. amount 0 = none
    /// (also cancels a damping in progress: the pedal catching a note), 1 = the calibrated
    /// note-off rate, reached over time_s.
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

Hammer-on, pull-off, slide and a fresh placement are different gestures: a hammer-on is a second slot landing above a held contact with an impulse; a pull-off is that slot releasing with an impulse while the lower contact is still down, so the lower contact sounds again; a slide is the same slot travelling; a fresh placement for a pluck lands with no impulse. Ending a note is a separate `Damp`, so lifting a finger (a pull-off) never damps by itself.

Core knobs (decay, brightness) are a separate trait, `Tunable` with `CoreParam`, so the contract carries none of them.

String numbering: 0 = E1 (41.20 Hz), 1 = A1, 2 = D2, 3 = G2 (`OPEN_HZ`, `OPEN_NOTE`).

`transpose` (semitones, integer, -24..+12) defaults to -12: MIDI 40 sounds E1, as SWAM Double Bass does and as the owner's left hand expects (`docs/swam-measurements.md`). The corpus in `corpus/midi/` is written in that convention (written 40 = E1).

### How the placeholder waveguide realises it

One polarisation: `normal` is always 0. It keeps the finger slots and tunes to the contact nearest the bridge. A landing with an impulse that becomes the sounding contact adds a small hammer pulse; a pull-off impulse is ignored, so a pull-off makes no thump and the loop keeps ringing at the lower pitch. `Damp` ramps in the calibrated note-off damping (about 3 dB in the first 50 ms, then roughly 70 dB/s on A1 and 100 dB/s on D2, growing with f0); `Damp { amount: 0 }` cancels it. `load_s` is ignored.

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
- A slide moves the bump along a smoothstep path. Its duration is at least 1.5 Δx / 10 m/s.
- Pressure scales K. Below 0.5 the note is a ghost: it gets a heavy uniform damping, 600 to 1200 dB/s.
- A hammer-on impulse is a 1 ms force pulse, 0.01 N s per unit, just on the bridge side of the landing finger. A pull-off impulse is a pulse at the releasing finger over `max(pressure_s, 1 ms)`.

**Tuning.** Contacts are finite and smooth, so where the finger sits is not where the note sounds. `prepare` therefore solves the damped quadratic eigenproblem (z²D − zP + C)φ = 0 for the lowest mode. It uses Ruhe's nonlinear inverse iteration with banded complex solves, for every finger position from −W/2 to 25 semitones (`fd::MAX_SEMIS`) in steps of h/4. Pitch-to-position is a monotone interpolation of log2 f over that table. The calibration is cached per (rate, string): about 0.1 s at 48 kHz and 0.2 s at 96 kHz. Measured on rendered plucked notes, the worst error at 0..24 semitones, whole and fractional (+0.37), is 0.60 cents at 48 kHz, 0.58 at 44.1 kHz and 0.27 at 96 kHz. The ignored test `pitch_table_full_sweep` measures this. Legato notes (hammer-ons and slides up to 23 semitones, measured 0.15 to 0.95 s after the move) read about 1 cent flat; the worst is 1.5 cents at 48 kHz, 1.6 at 44.1 kHz and 2.7 at 96 kHz.

**Losses.**
- sigma0 and sigma1 are set from a two-point T60 fit: per string, T60 at the fundamental (5.3/4.0/4.55/3.9 s, E..G) and 1.0 s at 2 kHz. The `decay` and `brightness` knobs scale the two T60s relative to their defaults, 3.5 s and 0.35 s.
- The faster decay of stopped notes is passive damping, not a contact loss (the cheap option). It is an extra uniform sigma0 while a finger stops the string, taken from `STOP_EXTRA_DB_S[string][semitone]` and interpolated in pitch. That table comes from `examples/fd_decay_sweep.rs decay`, which plays every string at every semitone 0..25 through the engine and fits a smooth target through SWAM's v80 level drop (0.1 to 0.9 s), extended above G3. Its residual at 48 kHz is 0.0 dB/s.
- The uniform sigma0 (open losses + stop table + `Damp` + ghost + mute) moves through a 2 ms smoother, and a change of it rebuilds every point's coefficients. That rebuild runs every 16 samples (and once more when the smoother settles), not every sample. The energy balance uses the sigma0 actually applied.
- `Damp` adds a uniform sigma0 of 56 dB/s × (f0 / 55 Hz)^1.95 (at most 300), ramped over `time_s` and smoothed over 2 ms. `Mute` adds 3000 dB/s.

**Pluck.** The force rises as a raised cosine over `load_s` (at least 0.5 ms) to `force` × 8 N, then releases over 1 ms. It acts at `pos` of the current sounding length from the bridge. Its width is 2 cm, narrowed so it stays inside the sounding segment. `angle` is ignored. The output is the bridge force, including the stiffness term: `(T u_{N-1} − EI δxx u_{N-1}) / h`. It is scaled by 0.0102. The pluck force is also scaled by `PLUCK_GAIN_DB[string][semitone]` (−0.3 to +11.8 dB), so a velocity-80 pluck has the waveguide's RMS over its first 300 ms anywhere on the neck. The table comes from `examples/fd_decay_sweep.rs level`; its residual is 0.0 dB at 48 kHz, and the swept gap is at most 0.07 dB at 44.1 kHz and 0.57 dB at 96 kHz (ignored test `pluck_level_sweep_other_rates`). A window that skipped the attack (50 to 350 ms) needed up to +19 dB on the G string and drove those attacks into the output limiter. Hammer-on and pull-off impulses are not scaled. `walk_blues_F_120` renders at −21.30 LUFS against the waveguide's −21.91.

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
- **High notes have a sharper attack than the waveguide.** At the same 300 ms RMS, FD notes at written 72 to 80 peak 7 to 11 dB higher, and their RMS falls 7 to 16 dB from the first 50 ms to 50 to 350 ms (the waveguide's about 3 dB). Nothing clips (peaks reach −1.2 dBFS at velocity 90). Whether it sounds right is the owner's call.
- **Fast slides at 96 kHz are near the click limit.** The HF (above 6 kHz) 2 ms RMS of a 0.5 to 12 semitone slide in 0.15 s is −60.8 dB against the signal, as it was with constant finger R.
- **The calibration and stop table assume the default `decay`/`brightness`.** Other settings scale the open-string losses, so their pitch and stopped-decay errors are unmeasured.
- **A finger landing on a displaced string stores the bump's spring energy at once.** A real finger meets the string where it is. In the random-landing test, the fingers added about 0.3 × the energy the plucks put in. A landing whose spring rest position starts at the string's current displacement is deferred.
- **Physics not modelled yet.** The pluck angle and the normal polarisation, the fingerboard barrier (no buzz or slap), any pluck-finger catch or release noise, and a lift thump.

## Engine (`dsp::engine`)

`Engine<C: StringCore + Tunable = Switch>` owns the interpreter, four cores (string `s` prepared at `OPEN_HZ[s]`) and the body. Each gesture goes to the core of its string. Every sample the four bridge forces are summed, in a fixed order, into the body's single input as `parallel + BODY_NORMAL_WEIGHT * normal`. The weight stays 1.0 until the body models both directions. The default core, `Switch`, holds the waveguide and the FD string. The parameter `core` (0 = waveguide, the default; 1 = finite difference) selects between them through `Tunable::select_core`, and can be switched while playing. In the plugin it is the "String model" parameter, stable id `core`. In `render` it is `--set core=1`.

## Interpreter (`dsp::interp`)

Input: timestamped `MidiEvent`s (note on with velocity, note off with release velocity, CC). Output: `Gesture`s, some immediate and some scheduled a few milliseconds later (a small fixed-capacity queue; no allocation).

It is causal and adds no latency: overlap is already known when a note-on arrives. The line is monophonic, like SWAM.

### String choice

All of it lives in the interpreter; the cores only ever see their own string.

- A plucked note goes on the highest string whose open note is at or below it (the lowest position, `pluck_string`): E1-G#1 on E, A1-C#2 on A, D2-F#2 on D, G2 and up on G. Notes below E1 play the open E string.
- A legato note stays on the string that is sounding whenever its pitch is reachable there: at or above the open note and at most `LEGATO_REACH_SEMIS` (24) above it. Otherwise it is plucked on its own string, as if it were not legato.
- When a plucked note lands on another string, the previous string gets `Damp` at the note-off rate, also with the pedal down (SWAM replaces the old note under a held pedal).
- Ownership: every finger contact is owned by the key that put it there. A key only moves or lifts its own fingers on its own string, so releasing one key can never silence or retarget another string.

### Rules

Constants are parameters, not literals.

| Situation | Gestures |
|---|---|
| Note on, nothing held | On the note's string: previous string `Damp` (if it was still sounding); a `Damp { amount: 0 }` if this string was damped; a finger lands with no impulse (none for an open string; other fingers on the string leave); `pluck_delay_s` later `Pluck { force = velocity^velocity_curve }` |
| Note on while another is held, interval <= `legato_max_semis`, velocity below the sounding pluck's by `legato_vel_margin`, reachable on the sounding string | No pluck. Velocity >= `hammer_vel`, going up: hammer-on (a second finger lands above with `HAMMER_IMPULSE`). Going down: pull-off (a finger lands silently at the lower stop, then the sounding finger releases with `PULL_OFF_IMPULSE`). Velocity below `hammer_vel`: slide (the sounding finger travels over `slide_min_s`..`slide_max_s`) |
| Note on while another is held, otherwise | As with nothing held (pluck, on the note's own string) |
| Note off of the sounding key, another key still held | Back to the most recent held key on the sounding string: pull-off going down, hammer-on going up. If that pitch is not reachable there: a left-hand tap (finger lands with `HAMMER_IMPULSE`, no pluck) on its own string, and the released note's string gets `Damp` |
| Note off of a key that is not sounding | Its finger leaves if it is still down behind the sounding one (silent) |
| Note off, nothing held | `Damp { amount: 1, time_s: lift_s }`; release velocity changes the time only if `release_vel_depth` > 0 (default 0) |
| Note off, nothing held, pedal down (let ring) | nothing: the note rings with its natural decay |
| CC64 down (>= 64) while a released note is being damped, nothing held (let ring) | `Damp { amount: 0, time_s: CATCH_S }`: the damping stops, the note rings on |
| CC64 up, nothing held, a note was let ring | `Damp { amount: 1, time_s: lift_s }` |
| CC64 in the other modes | off: ignored; force legato: while down, every note over a held key is legato (if reachable) |
| CC11 | Scales pluck force of following notes by `1 - cc11_depth (1 - cc11)`; `cc11_depth` defaults to 0 |
| CC120 / CC123 | `Mute` every string and clear everything / `Damp` every string and cancel any pending pluck |

A plucked note below `ghost_vel` is a ghost note: its finger lands with pressure < 0.5 (also on an open string) and the core's ghost damping applies.

`pedal_mode` defaults to **let ring**, measured from SWAM Double Bass, the owner's reference (`docs/swam-measurements.md`, "Sustain pedal"): pedal down at note-off keeps the note ringing; pressed after note-off (SWAM was measured 30 ms after) it catches what is left of the damped note; pedal up with no key held starts the damping; new notes under a held pedal pluck normally and replace the old one. An earlier default of off assumed the pedal had to stay free for a layered piano; the owner's reference says otherwise. Off and force legato stay as options.

Defaults that follow SWAM's measurements: release velocity and CC11 have no effect (`release_vel_depth = 0`, `cc11_depth = 0`); `velocity_curve = 1.7`, about 27 dB from velocity 20 to 127 with little brightness change; note-off damping about 3 dB in the first 50 ms, then roughly 70 dB/s on A1 and 100 dB/s on D2 (the core's damping grows with f0).

### Scheduling

A pluck is due `pluck_delay_s` after its note-on (2 ms by default). Every scheduled pluck carries an owner, the generation of the note that scheduled it. When that note stops being the sounding note before its pluck is due (its key is released, or a legato note retargets the finger), the pluck is played at once, ahead of the gesture that made it obsolete: a short note still sounds, and no pluck ever lands after its note-off or at another note's pitch. A new plucked note cancels the pending pluck instead, on any string. CC120 and CC123 cancel it.

Same-sample order inside `Engine::process`: first the gestures scheduled earlier that fall due at this sample, then the events in the order they were queued, each followed at once by the gestures it makes due. The queue (16 entries) therefore only ever holds the pending pluck plus one event's immediate gestures (at most seven). If it ever overflows, plucks are evicted first, then finger gestures; a `Damp` or `Mute` is only ever replaced by a newer one. The output depends only on absolute event times, so any host block partition gives bit-identical audio (tested with blocks of 1, 17, 64, 512 samples and one whole-buffer block).

Any randomness must be seeded and deterministic so renders are reproducible.

## Body (`dsp::body`)

Round 1: a handful of fixed resonators (air mode near 65 Hz, top mode near 115 Hz, a few broad ones above) so the bare string does not sound like a guitar, followed by an output tilt (two one-pole lowpasses, 150 and 300 Hz). The tilt is a rough match to SWAM's long-term spectrum on the owner's own playing (`corpus/takes/`): with it the octave bands from 45 Hz to 2 kHz are within about 3 dB of SWAM; without it the synth was 14, 23 and 36 dB brighter at 500 Hz, 1 kHz and 2 kHz. Known gaps: above 2.8 kHz the synth is now darker than SWAM, and below 45 Hz it has 13 to 22 dB more energy. The body amount defaults to 1 (the tilt only applies to the body path). Round 5 replaces the coefficients with a fitted bank. Use a resonator form that stays accurate at 40–100 Hz in floating point (state-variable/TPT or coupled form in `f64`), not direct-form biquads in `f32`.

## Output level

At 0 dB output gain the engine applies a fixed trim (+15 dB), set so that excerpts of the owner's playing come out within about 1 dB of SWAM's loudness at its default level (-18 to -24 LUFS integrated, depending on the excerpt), peaking between -2 and -5 dBFS. The soft limiter's knee is at 0.8 (-1.9 dBFS); the hardest notes reach its shoulder.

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
