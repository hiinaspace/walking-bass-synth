//! The gesture contract between the interpreter and the string cores.
//!
//! All quantities are physical or normalised, never MIDI. See `docs/architecture.md`.

/// What the two hands are doing to one string.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Gesture {
    /// Left hand: put (or move) the stopping finger on a string.
    /// `semis` is the pitch above the open string in semitones (fractional allowed);
    /// 0.0 means open string (no finger). `glide_s` is how long the finger takes to
    /// travel from where it is now: 0 = land fresh (hammer-on if the string is ringing),
    /// >0 = slide while pressed. `pressure` 0..1 (1 = fully stopped, low = ghost/dead note).
    Stop {
        string: u8,
        semis: f32,
        glide_s: f32,
        pressure: f32,
    },
    /// Left hand: lift the finger over `time_s`. The string is damped as the finger
    /// leaves (this is how a walking-bass note ends).
    Lift { string: u8, time_s: f32 },
    /// Right hand: pluck. `force` 0..1 (maps to newtons inside the core), `pos` is the
    /// pluck point as a fraction of the current sounding length (bridge to stopping finger)
    /// from the bridge, so a stopped note is never plucked behind the finger. `angle`
    /// 0 = parallel to the board, 1 = straight into it.
    Pluck {
        string: u8,
        force: f32,
        pos: f32,
        angle: f32,
    },
    /// Right hand: rest the plucking finger on the string to stop it.
    Mute { string: u8, time_s: f32 },
}

impl Gesture {
    /// The string this gesture acts on.
    pub fn string(&self) -> u8 {
        match *self {
            Gesture::Stop { string, .. }
            | Gesture::Lift { string, .. }
            | Gesture::Pluck { string, .. }
            | Gesture::Mute { string, .. } => string,
        }
    }
}

/// One physical string model. Every core (the placeholder waveguide now, the
/// finite-difference string later) implements this, so cores can be swapped and A/B'd.
pub trait StringCore {
    /// Allocate and size everything. Nothing may allocate after this.
    fn prepare(&mut self, sample_rate: f64, open_hz: f64);
    /// Apply a gesture at the current sample.
    fn gesture(&mut self, g: &Gesture);
    /// One sample of transverse force on the bridge.
    fn tick(&mut self) -> f64;
    /// Silence the string and clear all state (keeps the preparation).
    fn reset(&mut self);
}

/// Open-string frequencies, string 0 = E1 .. 3 = G2 (equal temperament, A4 = 440 Hz).
pub const OPEN_HZ: [f64; 4] = [
    41.203_444_614_108_74,
    55.0,
    73.416_191_979_351_6,
    97.998_858_995_437_3,
];

/// MIDI note number of each open string.
pub const OPEN_NOTE: [u8; 4] = [28, 33, 38, 43];
