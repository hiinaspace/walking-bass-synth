//! Walking Bass DSP: interpreter, string cores, body and the [`Engine`] that ties them.
//!
//! Pure and deterministic; nothing allocates after `prepare`. See `docs/architecture.md`.

pub mod body;
pub mod engine;
pub mod gesture;
pub mod interp;
pub mod waveguide;

pub use engine::{Engine, Param};
pub use gesture::{Gesture, StringCore};
pub use interp::{InterpParams, Interpreter, MidiEvent, PedalMode};
pub use waveguide::Waveguide;
