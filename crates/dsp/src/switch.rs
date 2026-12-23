//! A string core that holds both models (waveguide and finite difference) and switches
//! between them while playing: the engine parameter `core`.
//!
//! Each model has a gain that moves between 0 and 1 over [`XFADE_S`] (raised cosine). The
//! active model's gain rises (a silent model starts at full gain, so a pluck on it is not
//! faded in), the other's falls; a model whose gain reaches 0 is reset and stops running. A
//! model switched to from silence starts with the current finger, damping and mute state
//! replayed into it. A switch during a fade reverses it smoothly from where it is, so rapid
//! switching never cuts a sound. Plucks go only to the active model; the fading one keeps
//! receiving the left hand (fingers, damping, mutes) so its tail follows the player.
//!
//! **Range hand-off.** The finite-difference string covers stopped notes up to
//! [`fd::MAX_SEMIS`](crate::fd::MAX_SEMIS) above the open string; its grid cannot hold a
//! shorter sounding length. With the FD core selected, a finger landing beyond that hands the
//! string to the waveguide (in tune), and the next pluck within range hands it back. The
//! interpreter and the gesture stream do not change. Nothing allocates after `prepare`.
//!
//! **FD output match.** The FD model's bridge force goes through
//! [`CoreMatch`](crate::fd::CoreMatch) here, so both models feed the body with the same
//! long-term spectrum; the FD core alone stays the raw physical force.

use crate::fd::{CoreMatch, Fd, MAX_SEMIS as FD_MAX_SEMIS};
use crate::gesture::{BridgeForce, CoreParam, FINGERS, FingerTarget, Gesture, StringCore, Tunable};
use crate::waveguide::Waveguide;

/// Fade time between models.
pub const XFADE_S: f64 = 0.03;

/// Number of models.
pub const MODELS: u32 = 2;

const FD: usize = 1;

/// Waveguide + finite-difference string, one active at a time.
#[derive(Debug)]
pub struct Switch {
    wg: Waveguide,
    fd: Fd,
    /// The FD model's output match ([`CoreMatch`]), reset with it.
    fd_match: CoreMatch,
    fs: f64,
    /// The model the `core` parameter selects (0 = waveguide, 1 = finite difference).
    selected: u32,
    /// The model playing now.
    active: u32,
    /// The stopped note is beyond the FD string's range: play it on the waveguide.
    out_of_range: bool,
    /// Per model: fade position 0..=fade_n (gain is a raised cosine of pos / fade_n), and
    /// whether it is running (has state that must be ticked).
    pos: [u32; 2],
    running: [bool; 2],
    fade_n: u32,
    /// A finger gesture was withheld from the FD model (beyond its range) while it faded.
    fd_stale: bool,
    /// Finger slots in contact, (semis, pressure), as last sent.
    fingers: [Option<(f32, f32)>; FINGERS],
    string: u8,
    damp: f32,
    muted: bool,
}

impl Default for Switch {
    fn default() -> Self {
        Self::new()
    }
}

impl Switch {
    pub fn new() -> Self {
        Self {
            wg: Waveguide::new(),
            fd: Fd::new(),
            fd_match: CoreMatch::default(),
            fs: 0.0,
            selected: 0,
            active: 0,
            out_of_range: false,
            pos: [0; 2],
            running: [false; 2],
            fade_n: 1,
            fd_stale: false,
            fingers: [None; FINGERS],
            string: 0,
            damp: 0.0,
            muted: false,
        }
    }

    /// The model playing now (0 = waveguide, 1 = finite difference). With the FD core
    /// selected this is 0 while a note beyond the FD string's range sounds.
    pub fn active(&self) -> u32 {
        self.active
    }

    /// The model the `core` parameter selects.
    pub fn selected(&self) -> u32 {
        self.selected
    }

    /// Whether a fade between models is in progress.
    pub fn fading(&self) -> bool {
        let o = 1 - self.active as usize;
        (self.running[o] && self.pos[o] > 0) || self.pos[self.active as usize] < self.fade_n
    }

    pub fn waveguide(&self) -> &Waveguide {
        &self.wg
    }

    pub fn fd(&self) -> &Fd {
        &self.fd
    }

    pub fn fd_mut(&mut self) -> &mut Fd {
        &mut self.fd
    }

    /// Nominal fundamental of the active model, Hz.
    pub fn f0(&self) -> f64 {
        if self.active == 1 {
            self.fd.f0()
        } else {
            self.wg.f0()
        }
    }

    /// Both models at rest.
    pub fn is_silent(&self) -> bool {
        self.wg.is_silent() && self.fd.is_silent()
    }

    fn core_mut(&mut self, m: usize) -> &mut dyn StringCore {
        if m == FD { &mut self.fd } else { &mut self.wg }
    }

    /// One sample of model `m`; the FD model's bridge force goes through its output match.
    fn tick_model(&mut self, m: usize) -> BridgeForce {
        if m == FD {
            let mut f = self.fd.tick();
            if self.fd.is_coupled() {
                return f;
            }
            f.parallel = self.fd_match.tick(f.parallel);
            f
        } else {
            let mut f = self.wg.tick();
            if self.fd.is_coupled() {
                // A note above the coupled string's range: engine units back to newtons.
                f.parallel /= crate::fd::OUT_GAIN;
            }
            f
        }
    }

    /// Highest stopped pitch among the fingers in contact (0 = open).
    fn stop_semis(&self) -> f32 {
        self.fingers
            .iter()
            .flatten()
            .map(|&(s, _)| if s.is_finite() { s } else { 0.0 })
            .fold(0.0, f32::max)
    }

    fn want(&self) -> u32 {
        if self.selected == 1 && self.out_of_range {
            0
        } else {
            self.selected
        }
    }

    fn record(&mut self, g: &Gesture) {
        match *g {
            Gesture::Finger {
                string,
                finger,
                target,
                ..
            } => {
                self.string = string;
                if let Some(f) = self.fingers.get_mut(finger as usize) {
                    *f = match target {
                        FingerTarget::Released => None,
                        FingerTarget::Contact { semis, pressure } => Some((semis, pressure)),
                    };
                }
                if let FingerTarget::Contact { .. } = target
                    && self.stop_semis() as f64 > FD_MAX_SEMIS
                {
                    self.out_of_range = true;
                }
            }
            Gesture::Damp { amount, .. } => {
                if !self.muted {
                    self.damp = if amount.is_finite() { amount } else { 1.0 };
                }
            }
            Gesture::Pluck { string, .. } => {
                self.string = string;
                if self.muted {
                    self.muted = false;
                    self.damp = 0.0;
                }
                if self.stop_semis() as f64 <= FD_MAX_SEMIS {
                    self.out_of_range = false;
                }
            }
            Gesture::Mute { .. } => self.muted = true,
        }
    }

    /// Replay the left-hand state into model `m`. `skip` = a finger slot not to replay (the
    /// gesture being delivered right after).
    fn replay(&mut self, m: usize, skip: Option<usize>, releases: bool) {
        let (string, fingers, damp, muted) = (self.string, self.fingers, self.damp, self.muted);
        let c = self.core_mut(m);
        for (f, slot) in fingers.iter().enumerate() {
            if Some(f) == skip {
                continue;
            }
            let target = match *slot {
                Some((semis, pressure)) => FingerTarget::Contact { semis, pressure },
                None if releases => FingerTarget::Released,
                None => continue,
            };
            c.gesture(&Gesture::Finger {
                string,
                finger: f as u8,
                target,
                travel_s: 0.0,
                pressure_s: 0.005,
                impulse: [0.0; 2],
            });
        }
        if muted {
            c.gesture(&Gesture::Mute {
                string,
                time_s: 0.0,
            });
        } else if !releases && damp > 0.0 {
            c.gesture(&Gesture::Damp {
                string,
                amount: damp,
                time_s: 0.0,
            });
        }
    }

    /// Make `want()` the active model.
    fn switch_now(&mut self, skip: Option<usize>) {
        let to = self.want() as usize;
        if to == self.active as usize {
            return;
        }
        self.active = to as u32;
        if self.running[to] && self.pos[to] > 0 {
            // Still fading out: reverse it. It has had every left-hand gesture except FD
            // fingers beyond its range.
            if to == FD && self.fd_stale {
                self.replay(FD, skip, true);
            }
        } else {
            let c = self.core_mut(to);
            c.reset();
            if to == FD {
                self.fd_match.reset();
            }
            self.replay(to, skip, false);
            self.pos[to] = self.fade_n;
        }
        if to == FD {
            self.fd_stale = false;
        }
        self.running[to] = true;
    }

    fn gain(&self, m: usize) -> f64 {
        let s = self.pos[m] as f64 / self.fade_n as f64;
        0.5 * (1.0 - (std::f64::consts::PI * s).cos())
    }
}

impl Tunable for Switch {
    fn set_core_param(&mut self, p: CoreParam, value: f64) {
        self.wg.set_core_param(p, value);
        self.fd.set_core_param(p, value);
    }

    fn select_core(&mut self, index: u32) {
        // 2 = the finite-difference string coupled to the body.
        let cut = self.fs > 0.0 && self.fd.is_coupled() != (index >= 2);
        self.fd.set_coupled(index >= 2);
        self.selected = index.min(MODELS - 1);
        if cut {
            // The string's grid changed: start both models afresh with the hand where it is.
            self.wg.reset();
            self.fd.reset();
            self.fd_match.reset();
            self.active = self.want();
            let a = self.active as usize;
            self.pos = [0; 2];
            self.running = [false; 2];
            self.pos[a] = self.fade_n;
            self.running[a] = true;
            self.fd_stale = false;
            self.replay(a, None, false);
        }
        if self.fs <= 0.0 {
            self.active = self.want();
        }
    }

    fn burst_gain(&self, since_note_off_s: f64) -> f64 {
        if self.active == FD as u32 {
            self.fd.burst_gain(since_note_off_s)
        } else {
            self.wg.burst_gain(since_note_off_s)
        }
    }
}

impl StringCore for Switch {
    fn prepare(&mut self, sample_rate: f64, open_hz: f64) {
        self.fs = sample_rate;
        self.fade_n = ((XFADE_S * sample_rate).round() as u32).max(1);
        self.wg.prepare(sample_rate, open_hz);
        self.fd.prepare(sample_rate, open_hz);
        self.fd_match.prepare(sample_rate);
        self.reset();
    }

    fn set_bridge(&mut self, w: [f64; 2]) {
        self.fd.set_bridge(w);
    }

    fn reset(&mut self) {
        self.wg.reset();
        self.fd.reset();
        self.fd_match.reset();
        self.out_of_range = false;
        self.active = self.want();
        self.pos = [0; 2];
        self.running = [false; 2];
        self.pos[self.active as usize] = self.fade_n;
        self.running[self.active as usize] = true;
        self.fd_stale = false;
        self.fingers = [None; FINGERS];
        self.damp = 0.0;
        self.muted = false;
    }

    fn gesture(&mut self, g: &Gesture) {
        self.record(g);
        let skip = match *g {
            Gesture::Finger { finger, .. } => Some(finger as usize),
            _ => None,
        };
        if self.fs > 0.0 && self.want() != self.active {
            self.switch_now(skip);
        }
        let a = self.active as usize;
        self.core_mut(a).gesture(g);
        let o = 1 - a;
        if self.running[o] {
            match *g {
                // The right hand plays only the active model.
                Gesture::Pluck { .. } => {}
                Gesture::Finger {
                    target: FingerTarget::Contact { semis, .. },
                    ..
                } if o == FD && semis.is_finite() && semis as f64 > FD_MAX_SEMIS => {
                    self.fd_stale = true;
                }
                _ => self.core_mut(o).gesture(g),
            }
        }
    }

    fn tick(&mut self) -> BridgeForce {
        if self.fs > 0.0 && self.want() != self.active {
            self.switch_now(None);
        }
        let a = self.active as usize;
        let o = 1 - a;
        if self.pos[a] < self.fade_n {
            self.pos[a] += 1;
        }
        let mut out = self.tick_model(a);
        if self.pos[a] < self.fade_n {
            let g = self.gain(a);
            out.parallel *= g;
            out.normal *= g;
        }
        if self.running[o] {
            self.pos[o] = self.pos[o].saturating_sub(1);
            if self.pos[o] == 0 {
                self.running[o] = false;
                self.core_mut(o).reset();
                if o == FD {
                    self.fd_stale = false;
                    self.fd_match.reset();
                }
            } else {
                let old = self.tick_model(o);
                let g = self.gain(o);
                out.parallel += g * old.parallel;
                out.normal += g * old.normal;
            }
        }
        out
    }
}
