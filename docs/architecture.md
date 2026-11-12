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
    /// pluck point as a fraction of string length from the bridge, `angle` 0 = parallel
    /// to the board, 1 = straight into it.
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

String numbering: 0 = E1 (41.20 Hz), 1 = A1, 2 = D2, 3 = G2. Round 1 uses string 0 only, so every MIDI note is `semis = note - 28` on the E string (notes below E1 clamp). Automatic string and position choice comes later and lives entirely in the interpreter.

## Interpreter (`dsp::interp`)

Input: timestamped `MidiEvent`s (note on with velocity, note off with release velocity, CC). Output: `Gesture`s, some immediate and some scheduled a few milliseconds later (a small fixed-capacity queue; no allocation).

It is causal and adds no latency: overlap is already known when a note-on arrives.

Round 1 rules (deliberately few; constants are parameters, not literals):

| Situation | Gestures |
|---|---|
| Note on, nothing held | `Stop{glide 0}` then `Pluck{force from velocity}` |
| Note on while another is held, interval ≤ `legato_max_semis` and velocity below the held note's by `legato_vel_margin` | `Stop{glide from velocity}` and no pluck (slide or hammer-on) |
| Note on while another is held, otherwise | `Stop{glide 0}` then `Pluck` |
| Note off, another key still held | `Stop` back to the held note (pull-off) |
| Note off, nothing held | `Lift{time from release velocity: fast release = short}` |
| CC64 | Ignored unless `pedal_mode` says otherwise (off / let ring / force legato). Default off, because the same pedal drives the piano. |
| CC11 | Scales pluck force for following notes |

Any randomness must be seeded and deterministic so renders are reproducible.

## Body (`dsp::body`)

Round 1: a handful of fixed resonators (air mode near 65 Hz, top mode near 115 Hz, a few broad ones above) so the bare string does not sound like a guitar. Round 5 replaces the coefficients with a fitted bank. Use a resonator form that stays accurate at 40–100 Hz in floating point (state-variable/TPT or coupled form in `f64`), not direct-form biquads in `f32`.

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
