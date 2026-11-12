# Architecture

A monophonic plucked double-bass physical model, played from a MIDI keyboard's left hand. Native Linux CLAP for Bitwig.

## Signal path

```
MIDI events ──> Interpreter ──> Gestures ──> StringCore(s) ──> bridge force ──> Body ──> audio
 (note on/off,   (what a bass     (what the     (physics)                        (resonator
  velocities,     player would     two hands                                      bank)
  CC64, CC11)     do)              are doing)
```

The split that matters is between the **interpreter** and the **string core**. The interpreter knows about keys, overlaps and velocities. The string core knows about a string, a left-hand finger and a plucking finger. They meet at the `Gesture` type and nothing else crosses. Every string core (the placeholder waveguide now, the finite-difference string later) implements the same trait, so cores can be swapped and A/B'd without touching the interpreter or the plugin.

## Crates

| Crate | Depends on | Purpose |
|---|---|---|
| `crates/dsp` | nothing plugin-related | Interpreter, string cores, body, `Engine`. Pure, deterministic, no allocation after `prepare`. |
| `crates/render` | `dsp` | CLI: MIDI file in, 48 kHz float WAV out, through the same `Engine` the plugin runs. This is the agents' ear. |
| `crates/plugin` | `dsp`, nice-plug | Thin CLAP wrapper: parameters, event translation, MIDI logger. No DSP of its own. |

## The gesture contract (`dsp::gesture`)

All quantities are physical or normalised, never MIDI.

```rust
pub enum Gesture {
    /// Left hand: put (or move) the stopping finger on a string.
    /// `semis` is the pitch above the open string in semitones (fractional allowed);
    /// 0.0 means open string (no finger). `glide_s` is how long the finger takes to
    /// travel from where it is now: 0 = land fresh (hammer-on if the string is ringing),
    /// >0 = slide while pressed. `pressure` 0..1 (1 = fully stopped, low = ghost/dead note).
    Stop { string: u8, semis: f32, glide_s: f32, pressure: f32 },
    /// Left hand: lift the finger over `time_s`. The string is damped as the finger
    /// leaves (this is how a walking-bass note ends).
    Lift { string: u8, time_s: f32 },
    /// Right hand: pluck. `force` 0..1 (maps to newtons inside the core), `pos` is the
    /// pluck point as a fraction of the current sounding length (bridge to stopping finger)
    /// from the bridge, so a stopped note is never plucked behind the finger. `angle`
    /// 0 = parallel to the board, 1 = straight into it.
    Pluck { string: u8, force: f32, pos: f32, angle: f32 },
    /// Right hand: rest the plucking finger on the string to stop it.
    Mute { string: u8, time_s: f32 },
}

pub trait StringCore {
    fn prepare(&mut self, sample_rate: f64, open_hz: f64);
    fn gesture(&mut self, g: &Gesture);
    /// One sample of transverse force on the bridge.
    fn tick(&mut self) -> f64;
    fn reset(&mut self);
}
```

String numbering: 0 = E1 (41.20 Hz), 1 = A1, 2 = D2, 3 = G2. Round 1 uses string 0 only, so every MIDI key is `semis = key + transpose - 28` on the E string (notes below E1 clamp to the open string). Automatic string and position choice comes later and lives entirely in the interpreter.

`transpose` (semitones, integer, -24..+12) defaults to -12: MIDI 40 sounds E1, as SWAM Double Bass does and as the owner's left hand expects (`docs/swam-measurements.md`). The corpus in `corpus/midi/` is written in that convention (written 40 = E1).

## Interpreter (`dsp::interp`)

Input: timestamped `MidiEvent`s (note on with velocity, note off with release velocity, CC). Output: `Gesture`s, some immediate and some scheduled a few milliseconds later (a small fixed-capacity queue; no allocation).

It is causal and adds no latency: overlap is already known when a note-on arrives.

Round 1 rules (deliberately few; constants are parameters, not literals):

| Situation | Gestures |
|---|---|
| Note on, nothing held | `Stop{glide 0}` then, `pluck_delay_s` later, `Pluck{force = velocity^velocity_curve}` |
| Note on while another is held, interval ≤ `legato_max_semis` and velocity below the held note's by `legato_vel_margin` | `Stop{glide from velocity}` and no pluck (slide or hammer-on) |
| Note on while another is held, otherwise | `Stop{glide 0}` then `Pluck` |
| Note off, another key still held | `Stop` back to the held note (pull-off) |
| Note off, nothing held | `Lift{lift_s}`; release velocity changes the time only if `release_vel_depth` > 0 (default 0) |
| Note off, nothing held, pedal down (let ring) | nothing: the note rings with its natural decay |
| CC64 down (≥ 64) while a released note is being damped, nothing held (let ring) | `Stop` at the same place: the damping stops, the note rings on |
| CC64 up, nothing held, a note was let ring | `Lift{lift_s}` |
| CC64 in the other modes | off: ignored; force legato: while down, every note over a held key is legato |
| CC11 | Scales pluck force of following notes by `1 - cc11_depth (1 - cc11)`; `cc11_depth` defaults to 0 |
| CC120 / CC123 | `Mute` and clear everything / `Lift` and cancel any pending pluck |

`pedal_mode` defaults to **let ring**, measured from SWAM Double Bass, the owner's reference (`docs/swam-measurements.md`, "Sustain pedal"): pedal down at note-off keeps the note ringing; pressed after note-off (SWAM was measured 30 ms after) it catches what is left of the damped note; pedal up with no key held starts the damping; new notes under a held pedal pluck normally and replace the old one. An earlier default of off assumed the pedal had to stay free for a layered piano; the owner's reference says otherwise. Off and force legato stay as options.

Defaults that follow SWAM's measurements: release velocity and CC11 have no effect (`release_vel_depth = 0`, `cc11_depth = 0`); `velocity_curve = 1.7`, about 27 dB from velocity 20 to 127 with little brightness change; note-off damping about 3 dB in the first 50 ms, then roughly 70 dB/s on A1 and 100 dB/s on D2 (the core's lift damping grows with f0).

### Scheduling

A pluck is due `pluck_delay_s` after its note-on (2 ms by default). Every scheduled pluck carries an owner, the generation of the note that scheduled it. When that note stops being the sounding note before its pluck is due (its key is released, or a legato note retargets the finger), the pluck is played at once, ahead of the gesture that made it obsolete: a short note still sounds, and no pluck ever lands after its note-off or at another note's pitch. A new plucked note cancels the pending pluck instead. CC120 and CC123 cancel it.

Same-sample order inside `Engine::process`: first the gestures scheduled earlier that fall due at this sample, then the events in the order they were queued, each followed at once by the gestures it makes due. The queue (16 entries) therefore only ever holds the pending pluck plus one event's immediate gestures. If it ever overflows, plucks are evicted first, then stops; a `Lift` or `Mute` is only ever replaced by a newer one. The output depends only on absolute event times, so any host block partition gives bit-identical audio (tested with blocks of 1, 17, 64, 512 samples and one whole-buffer block).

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

- `cargo test` (pitch within 3 cents across E1–G3 for the placeholder, decay to silence, no NaN under random event streams).
- `render` a corpus MIDI file and run `tools/analysis` on it.
- `clap-validator` on the built `.clap`.

S judges realism, feel and timing. Nothing automated stands in for that.
