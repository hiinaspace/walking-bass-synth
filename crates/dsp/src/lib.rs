//! Walking Bass DSP: interpreter, string cores, body and the [`Engine`] that ties them.
//!
//! Pure and deterministic; nothing allocates after `prepare`. See `docs/architecture.md`.

pub mod body;
pub mod bridge;
mod bridge_modes;
pub mod engine;
pub mod fd;
pub mod gesture;
pub mod interp;
pub mod switch;
pub mod waveguide;

pub use engine::{Engine, Param};
pub use fd::Fd;
pub use gesture::{BridgeForce, FingerTarget, Gesture, StringCore};
pub use interp::{InterpParams, Interpreter, MidiEvent, PedalMode};
pub use switch::Switch;
pub use waveguide::Waveguide;
