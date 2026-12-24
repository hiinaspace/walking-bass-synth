//! The gesture contract between the interpreter and the string cores.
//!
//! All quantities are physical or normalised, never MIDI. See `docs/architecture.md`.

/// Strings on the instrument: 0 = E1, 1 = A1, 2 = D2, 3 = G2.
pub const STRINGS: usize = 4;

/// Left-hand finger slots per string.
pub const FINGERS: usize = 2;

/// Where one left-hand finger slot wants to be.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum FingerTarget {
    /// Off the string.
    Released,
    /// On the string. `semis` is the fully-stopped pitch above the open string (fractional
    /// allowed; 0 = at the nut). `pressure` 0..1: 1 = fully stopped, low = a ghost/dead note
    /// with its own calibrated damping.
    Contact { semis: f32, pressure: f32 },
}

/// What the two hands are doing to one string.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Gesture {
    /// Left hand, one persistent finger slot (`finger` < [`FINGERS`]).
    ///
    /// `Contact` on a released slot: the finger lands (`impulse` != 0 makes it a hammer-on).
    /// `Contact` on a slot already in contact: it moves there over `travel_s` while pressed (a
    /// slide along [`glide_progress`], linear in semitones with eased ends; 0 = as fast as the
    /// core allows); a new target during a move starts from where the finger is now.
    /// `Released`: the finger leaves over
    /// `pressure_s`; `impulse` != 0 makes it a pull-off pluck. Releasing does NOT damp.
    ///
    /// The sounding length is set by the contact nearest the bridge (the highest `semis`);
    /// open string = all slots released.
    ///
    /// `impulse` is the signed transverse impulse the finger gives the string,
    /// `[parallel to the board, normal to it]`, normalised (about 1 = a firm hammer-on).
    Finger {
        string: u8,
        finger: u8,
        target: FingerTarget,
        travel_s: f32,
        pressure_s: f32,
        impulse: [f32; 2],
    },
    /// Left hand relaxes onto the string: the explicit end-of-note damping. `amount` 0 = none
    /// (also cancels a damping in progress: the pedal catching a note), 1 = the calibrated
    /// note-off rate, reached over `time_s`. Amounts above 1 damp faster in proportion, up
    /// to [`MAX_DAMP_AMOUNT`] (the hand stopping a string the line has left).
    Damp {
        string: u8,
        amount: f32,
        time_s: f32,
    },
    /// Right hand. `force` 0..1 (maps to newtons inside the core). `pos` is the pluck point as a
    /// fraction of the CURRENT sounding length from the bridge, so a stopped note is never
    /// plucked behind the finger. `angle` 0 = parallel to the board, 1 = straight into it.
    /// `load_s` is how long the finger loads the string before letting go.
    /// A pluck ends a [`Gesture::Mute`] on that string (the same hand); it does not end a
    /// [`Gesture::Damp`].
    Pluck {
        string: u8,
        force: f32,
        pos: f32,
        angle: f32,
        load_s: f32,
    },
    /// Right hand rests on the string: hard stop (panic, all-sound-off).
    Mute { string: u8, time_s: f32 },
}

impl Gesture {
    /// The string this gesture acts on.
    pub fn string(&self) -> u8 {
        match *self {
            Gesture::Finger { string, .. }
            | Gesture::Damp { string, .. }
            | Gesture::Pluck { string, .. }
            | Gesture::Mute { string, .. } => string,
        }
    }
}

/// Force one string puts on the bridge, in two polarisations.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct BridgeForce {
    /// Parallel to the top plate (the polarisation a pizzicato mostly excites).
    pub parallel: f64,
    /// Normal to the top plate.
    pub normal: f64,
}

/// One physical string model. Every core (the placeholder waveguide now, the
/// finite-difference string later) implements this, so cores can be swapped and A/B'd.
pub trait StringCore {
    /// Allocate and size everything. Nothing may allocate after this.
    fn prepare(&mut self, sample_rate: f64, open_hz: f64);
    /// Apply a gesture at the current sample.
    fn gesture(&mut self, g: &Gesture);
    /// One sample of transverse force on the bridge.
    fn tick(&mut self) -> BridgeForce;
    /// Silence the string and clear all state (keeps the preparation).
    fn reset(&mut self);
    /// Move the string's bridge end, metres (normal, parallel), before the next [`tick`]. Only
    /// a core that is coupled to the body uses it.
    ///
    /// [`tick`]: StringCore::tick
    fn set_bridge(&mut self, _w: [f64; 2]) {}
}

/// Tunable knobs of a string core that the engine exposes as parameters. Separate from
/// [`StringCore`] so the gesture contract carries none; a core ignores knobs it lacks.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CoreParam {
    /// T60 at the fundamental, seconds.
    Decay,
    /// T60 at 2 kHz, seconds (clamped to at most `Decay`).
    Brightness,
    /// Fingerboard contact amount 0..1 (0 = no contact). Cores without a board ignore it.
    Interference,
    /// Fraction 0..1 of the pluck's motion that is toward the fingerboard.
    PluckDir,
    /// Tension modulation (Kirchhoff-Carrier) amount 0..1 (0 = linear string).
    TensionMod,
    /// How much one pluck differs from the next, 0..1 (coupled string only).
    PluckVariation,
    /// Scale of the coupled string's built-in scatter of pluck point and angle, 0..2.
    Humanize,
}

/// A string core with tunable knobs.
pub trait Tunable {
    fn set_core_param(&mut self, p: CoreParam, value: f64);
    /// Choose the string model, for a core that holds more than one (0 = waveguide,
    /// 1 = finite difference). Single-model cores ignore it.
    fn select_core(&mut self, _index: u32) {}
    /// Gain on the engine's finger-noise burst for a pluck just given to this core, from the
    /// time since the last note-off (seconds, infinite if none). Cores that keep the shared
    /// burst level return exactly 1.
    fn burst_gain(&self, _since_note_off_s: f64) -> f64 {
        1.0
    }
}

/// Largest `Damp` amount a core honours (larger values are clamped to it).
pub const MAX_DAMP_AMOUNT: f32 = 4.0;

/// Fraction of a finger move's `travel_s` spent speeding up, and again slowing down. In
/// between the sounding pitch moves at constant speed in semitones, as SWAM's slides do
/// (`docs/swam-measurements.md`, "Shape").
pub const GLIDE_EASE: f64 = 0.15;

/// Peak speed of a finger move over its mean speed.
pub const GLIDE_PEAK_SPEED: f64 = 1.0 / (1.0 - GLIDE_EASE);

/// Progress 0..1 of a finger move (in semitones) at fraction `s` of its `travel_s`: constant
/// speed with eased ends ([`GLIDE_EASE`]), so speed is continuous and the middle is linear.
/// Every core follows this path.
#[inline]
pub fn glide_progress(s: f64) -> f64 {
    let s = s.clamp(0.0, 1.0);
    let r = GLIDE_EASE;
    let v = GLIDE_PEAK_SPEED;
    if s < r {
        v * s * s / (2.0 * r)
    } else if s > 1.0 - r {
        let u = 1.0 - s;
        1.0 - v * u * u / (2.0 * r)
    } else {
        v * (s - 0.5 * r)
    }
}

/// `travel_s` for a slide whose time, measured as SWAM's were (10 to 90 percent of the pitch
/// change, divided by 0.8), is `slide_s`. On [`glide_progress`] that measure is
/// `(1 - GLIDE_EASE) * travel_s`.
#[inline]
pub fn travel_for(slide_s: f32) -> f32 {
    (slide_s as f64 / (1.0 - GLIDE_EASE)) as f32
}

/// Open-string frequencies, string 0 = E1 .. 3 = G2 (equal temperament, A4 = 440 Hz).
pub const OPEN_HZ: [f64; STRINGS] = [
    41.203_444_614_108_74,
    55.0,
    73.416_191_979_351_6,
    97.998_858_995_437_3,
];

/// MIDI note number of each open string.
pub const OPEN_NOTE: [u8; STRINGS] = [28, 33, 38, 43];
