//! The engine the plugin and the render tool both run: interpreter -> four string cores ->
//! body (+ the plucking finger's noise bursts) -> output trim and soft limiter.

use crate::body::{Body, Burst};
use crate::bridge::Bridge;
use crate::fd::xorshift;
use crate::gesture::{BridgeForce, CoreParam, Gesture, OPEN_HZ, STRINGS, StringCore, Tunable};
use crate::interp::{InterpParams, Interpreter, MidiEvent, PedalMode};
use crate::switch::Switch;

/// Every engine parameter, addressable by enum (plugin) or by name (`render --set`).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Param {
    /// Output gain in dB.
    GainDb,
    /// Body amount 0..1.
    BodyAmount,
    /// T60 at the fundamental, seconds.
    Decay,
    /// T60 at 2 kHz, seconds.
    Brightness,
    /// Pluck position, fraction of the current sounding length from the bridge.
    PluckPos,
    /// MIDI velocity 0..127: the firmest second key that slides over a held one (SWAM: 51).
    LegatoVel,
    /// Scales every slide time (1 = SWAM's measured times).
    SlideScale,
    /// 0..1: how much release velocity changes the lift time (0 = ignored, as SWAM).
    ReleaseVelDepth,
    /// Exponent.
    VelocityCurve,
    /// 0 = off, 1 = let ring, 2 = force legato.
    PedalMode,
    /// 0..1.
    Cc11Depth,
    /// Velocity 0..1 below which a plucked note is a ghost note.
    GhostVel,
    /// Seconds from left-hand stop to pluck.
    PluckDelay,
    /// Semitones from MIDI key to sounding note, integer -24..=12 (default -12: key 40 = E1).
    Transpose,
    /// String model for all four strings: 0 = waveguide, 1 = finite difference (both safe to
    /// change while playing: the old model fades out), 2 = finite difference coupled to the
    /// body (changing to or from it cuts the sound).
    Core,
    /// Fingerboard interference 0..1 (finite-difference core only; 0 = no board contact).
    Interference,
    /// Pluck direction 0..1: the fraction of the pluck's motion toward the fingerboard
    /// (finite-difference core only).
    PluckDir,
    /// Tension modulation amount 0..1 (finite-difference core only; 0 = linear string).
    TensionMod,
    /// How much one pluck's finger differs from the next, 0..1 (core 2 only; nothing while
    /// `Humanize` is 0).
    PluckVariation,
    /// The player's unevenness, 0..2 (see [`InterpParams::humanize`]). At 0 the engine uses no
    /// random numbers: a pluck depends only on the notes and parameters.
    Humanize,
}

impl Param {
    pub const ALL: [Param; 20] = [
        Param::GainDb,
        Param::BodyAmount,
        Param::Decay,
        Param::Brightness,
        Param::PluckPos,
        Param::LegatoVel,
        Param::SlideScale,
        Param::ReleaseVelDepth,
        Param::VelocityCurve,
        Param::PedalMode,
        Param::Cc11Depth,
        Param::GhostVel,
        Param::PluckDelay,
        Param::Transpose,
        Param::Core,
        Param::Interference,
        Param::PluckDir,
        Param::TensionMod,
        Param::PluckVariation,
        Param::Humanize,
    ];

    pub fn name(self) -> &'static str {
        match self {
            Param::GainDb => "gain_db",
            Param::BodyAmount => "body",
            Param::Decay => "decay",
            Param::Brightness => "brightness",
            Param::PluckPos => "pluck_pos",
            Param::LegatoVel => "legato_vel",
            Param::SlideScale => "slide_scale",
            Param::ReleaseVelDepth => "release_vel_depth",
            Param::VelocityCurve => "velocity_curve",
            Param::PedalMode => "pedal_mode",
            Param::Cc11Depth => "cc11_depth",
            Param::GhostVel => "ghost_vel",
            Param::PluckDelay => "pluck_delay",
            Param::Transpose => "transpose",
            Param::Core => "core",
            Param::Interference => "fbi",
            Param::PluckDir => "pluckdir",
            Param::TensionMod => "tmod",
            Param::PluckVariation => "pluck_var",
            Param::Humanize => "humanize",
        }
    }

    pub fn from_name(s: &str) -> Option<Param> {
        Param::ALL.into_iter().find(|p| p.name() == s)
    }
}

/// Defaults for the parameters that live in the engine itself.
pub const DEFAULT_DECAY_S: f64 = 3.5;
pub const DEFAULT_BRIGHTNESS_S: f64 = 0.35;
pub const DEFAULT_BODY: f64 = 1.0;
/// Default string model (0 = waveguide, 1 = finite difference).
pub const DEFAULT_CORE: u32 = 0;
/// Defaults of the finite-difference core's nonlinear controls.
pub const DEFAULT_FBI: f64 = crate::fd::FBI_DEFAULT;
pub const DEFAULT_PLUCK_DIR: f64 = crate::fd::PLUCK_DIR_DEFAULT;
pub const DEFAULT_TMOD: f64 = crate::fd::TMOD_DEFAULT;
/// The engine is exact by default; the plugin turns this on ([`HUMANIZE_LIVE`]).
pub const DEFAULT_HUMANIZE: f64 = 0.0;
/// The amount the owner chose by ear (round 7, take C).
pub const HUMANIZE_LIVE: f64 = 1.0;
/// Default pluck variation: none.
pub const DEFAULT_PLUCK_VAR: f64 = 0.0;

const MAX_PENDING: usize = 1024;
const SMOOTH_S: f64 = 0.02;
const DC_HZ: f64 = 5.0;
/// Fixed output level at 0 dB gain: the four recorded takes play within 1 dB of SWAM Double
/// Bass's integrated loudness on either core (the FD core's own level is set in
/// `fd::CORE_MATCH_GAIN`).
const OUTPUT_TRIM: f64 = 5.040_806_191_026_695; // +14.05 dB
/// Soft limiter: linear below the knee, asymptotic to 1.0 above it.
pub const KNEE: f64 = 0.8;
/// Weight of the normal (into the top plate) bridge-force component in the scalar body
/// input, which is `parallel + BODY_NORMAL_WEIGHT * normal` summed over the strings. The
/// body takes one input until it models both directions.
pub const BODY_NORMAL_WEIGHT: f64 = 1.0;

/// Scalar body drive from one string's bridge force.
#[inline]
fn body_drive(f: BridgeForce) -> f64 {
    f.parallel + BODY_NORMAL_WEIGHT * f.normal
}

/// Level of core 2 against the others, so the same take comes out as loud on each.
const COUPLED_TRIM: f64 = 1.05;
/// Knock of a full-force pluck on the bridge (core 2): one sine cycle, newtons and seconds. The
/// recordings have a burst at 200 Hz to 2.5 kHz that is gone by 60 ms and is no partial.
const KNOCK_N: f64 = 1.0;
const KNOCK_S: f64 = 0.001;
/// What the pluck variation control adds at 1 to the knock and the finger noise, each times a
/// random number in -1..1 of its own: levels in dB, natural logs of the knock's length and the
/// noise's decay, the knock's direction on the bridge (radians), the second and third harmonic
/// of its shape (over the first), and the latest start of the noise in seconds.
const VARY_KNOCK_DB: f64 = 5.0;
const VARY_KNOCK_LEN: f64 = 0.7;
const VARY_KNOCK_DIR: f64 = 0.8;
const VARY_KNOCK_SHAPE: f64 = 0.7;
const VARY_NOISE_DB: f64 = 6.0;
const VARY_NOISE_DECAY: f64 = 0.6;
const VARY_NOISE_DELAY_S: f64 = 0.004;
const FINGER_SEED: u64 = 0xa076_1d64_78bd_642f;

/// One knock: a sine cycle, or with variation a sum of three, so it always starts, ends and
/// averages at zero.
#[derive(Clone, Copy, Default)]
struct Knock {
    /// Samples since it began, and its length in samples (0 = not sounding).
    t: f64,
    len: f64,
    /// Newtons on each axis, and the second and third harmonic over the first.
    amp: [f64; 2],
    shape: [f64; 2],
}

impl Knock {
    #[inline]
    fn tick(&mut self) -> [f64; 2] {
        if self.t >= self.len {
            return [0.0; 2];
        }
        let x = std::f64::consts::TAU * (self.t / self.len);
        self.t += 1.0;
        let mut y = x.sin();
        if self.shape != [0.0; 2] {
            y += self.shape[0] * (2.0 * x).sin() + self.shape[1] * (3.0 * x).sin();
        }
        self.amp.map(|a| a * y)
    }
}

/// Interpreter + one string core per string + body. No allocation after [`Engine::prepare`].
///
/// Generic over the core type: everything core-specific goes through [`StringCore`] and
/// [`Tunable`], so another core (or an enum switching between cores) drops in here.
pub struct Engine<C: StringCore + Tunable = Switch> {
    interp: Interpreter,
    /// String `s` is prepared at `OPEN_HZ[s]`; gestures are routed by their string.
    cores: [C; STRINGS],
    body: Body,
    /// The body of core 2, which the strings drive and which moves them back.
    bridge: Bridge,
    /// The knock now sounding.
    knock: Knock,
    /// Pluck variation amount and the random numbers behind it (unused at 0).
    variation: f64,
    humanize: f64,
    rng: u64,
    coupled: bool,
    /// One finger-noise burst per string, started by that string's plucks.
    bursts: [Burst; STRINGS],
    sample_rate: f64,
    now: u64,
    next_due: Option<u64>,
    pending: [(u32, MidiEvent); MAX_PENDING],
    n_pending: usize,
    dropped_events: u64,
    gain_target: f64,
    gain: f64,
    body_target: f64,
    body_amt: f64,
    smooth_k: f64,
    dc_r: f64,
    dc_x1: f64,
    dc_y1: f64,
    resets: u64,
    /// Sample of the last note-off event (any key), for the burst gate.
    last_off: Option<u64>,
}

impl Default for Engine<Switch> {
    fn default() -> Self {
        let mut e = Self::new(std::array::from_fn(|_| Switch::new()));
        e.set_param(Param::Core, DEFAULT_CORE as f64);
        e
    }
}

impl<C: StringCore + Tunable> Engine<C> {
    /// `cores[s]` plays string `s` (0 = E1 .. 3 = G2).
    pub fn new(cores: [C; STRINGS]) -> Self {
        Self {
            interp: Interpreter::default(),
            cores,
            body: Body::default(),
            bridge: Bridge::default(),
            knock: Knock::default(),
            variation: DEFAULT_PLUCK_VAR,
            humanize: DEFAULT_HUMANIZE,
            rng: FINGER_SEED,
            coupled: false,
            bursts: [Burst::default(); STRINGS],
            sample_rate: 0.0,
            now: 0,
            next_due: None,
            pending: [(
                0,
                MidiEvent::Cc {
                    channel: 0,
                    cc: 0,
                    value: 0.0,
                },
            ); MAX_PENDING],
            n_pending: 0,
            dropped_events: 0,
            gain_target: 1.0,
            gain: 1.0,
            body_target: DEFAULT_BODY,
            body_amt: DEFAULT_BODY,
            smooth_k: 0.0,
            dc_r: 0.0,
            dc_x1: 0.0,
            dc_y1: 0.0,
            resets: 0,
            last_off: None,
        }
    }

    /// Allocate and size everything for `sample_rate`. Must be called before `process`.
    pub fn prepare(&mut self, sample_rate: f64) {
        self.sample_rate = sample_rate;
        self.interp.prepare(sample_rate);
        for (core, &hz) in self.cores.iter_mut().zip(&OPEN_HZ) {
            core.prepare(sample_rate, hz);
            core.set_core_param(CoreParam::Decay, DEFAULT_DECAY_S);
            core.set_core_param(CoreParam::Brightness, DEFAULT_BRIGHTNESS_S);
        }
        self.body.prepare(sample_rate);
        self.bridge.prepare(sample_rate);
        for (s, b) in self.bursts.iter_mut().enumerate() {
            b.prepare(sample_rate, s);
        }
        self.smooth_k = 1.0 - (-1.0 / (SMOOTH_S * sample_rate)).exp();
        self.dc_r = (-std::f64::consts::TAU * DC_HZ / sample_rate).exp();
        self.reset();
    }

    /// Clear all sounding state (keeps parameters).
    pub fn reset(&mut self) {
        self.interp.reset();
        self.cores.iter_mut().for_each(|c| c.reset());
        self.body.reset();
        self.bridge.reset();
        self.bursts.iter_mut().for_each(Burst::reset);
        self.knock = Knock::default();
        self.now = 0;
        self.next_due = None;
        self.n_pending = 0;
        self.gain = self.gain_target;
        self.body_amt = self.body_target;
        self.body.set_amount(self.body_amt);
        self.dc_x1 = 0.0;
        self.dc_y1 = 0.0;
        self.rng = FINGER_SEED;
        self.last_off = None;
    }

    pub fn sample_rate(&self) -> f64 {
        self.sample_rate
    }

    pub fn interp(&self) -> &Interpreter {
        &self.interp
    }

    /// The string cores, index = string.
    pub fn cores(&self) -> &[C; STRINGS] {
        &self.cores
    }

    /// Apply a gesture to its string now, bypassing the interpreter (tests, core A/B tools).
    /// Gestures for strings that do not exist are ignored. A `Pluck` also starts that
    /// string's finger-noise burst.
    pub fn apply_gesture(&mut self, g: &Gesture) {
        let s = g.string() as usize;
        if let Some(c) = self.cores.get_mut(s) {
            c.gesture(g);
            if let Gesture::Pluck { force, pos, .. } = *g {
                if self.humanize <= 0.0 {
                    // Noise that depends on this pluck alone, so the same note played the same
                    // way sounds the same wherever the playback started.
                    let key = (force.to_bits() as u64) << 32 | pos.to_bits() as u64;
                    self.bursts[s].reseed(key);
                }
                let since = self.last_off.map_or(f64::INFINITY, |t| {
                    self.now.saturating_sub(t) as f64 / self.sample_rate.max(1.0)
                });
                let mut gain = c.burst_gain(since);
                if self.coupled {
                    // The click follows the note's level (the burst's own law is steeper).
                    gain *= (force as f64)
                        .max(1e-3)
                        .powf(1.0 - crate::body::BURST_FORCE_EXP);
                    self.knock = Knock {
                        t: 0.0,
                        len: KNOCK_S * self.sample_rate,
                        amp: [KNOCK_N * force as f64, 0.0],
                        shape: [0.0; 2],
                    };
                    if self.humanize > 0.0 && self.variation > 0.0 {
                        let a = self.variation;
                        let mut r = || a * xorshift(&mut self.rng);
                        let db = |x: f64| 10f64.powf(x / 20.0);
                        let k = &mut self.knock;
                        k.len *= (VARY_KNOCK_LEN * r()).exp();
                        let (y, x) = (VARY_KNOCK_DIR * r()).sin_cos();
                        let n = k.amp[0] * db(VARY_KNOCK_DB * r());
                        k.amp = [n * x, n * y];
                        k.shape = [VARY_KNOCK_SHAPE * r(), VARY_KNOCK_SHAPE * r()];
                        let gain = gain * db(VARY_NOISE_DB * r());
                        let decay = (VARY_NOISE_DECAY * r()).exp();
                        let delay = VARY_NOISE_DELAY_S * r().abs();
                        self.bursts[s].start_varied(force as f64, gain, delay, decay);
                        return;
                    }
                }
                self.bursts[s].start_with_gain(force as f64, gain);
            }
        }
    }

    /// Events dropped because more than 1024 arrived in one block.
    pub fn dropped_events(&self) -> u64 {
        self.dropped_events
    }

    /// Times the engine had to reset itself after a non-finite sample (should stay 0).
    pub fn nan_resets(&self) -> u64 {
        self.resets
    }

    /// Queue an event at `sample_offset` within the next `process` block.
    pub fn handle_event(&mut self, sample_offset: u32, ev: MidiEvent) {
        if self.n_pending == MAX_PENDING {
            self.dropped_events += 1;
            return;
        }
        // Keep the pending list ordered by offset (stable: equal offsets stay in order).
        let mut i = self.n_pending;
        while i > 0 && self.pending[i - 1].0 > sample_offset {
            self.pending[i] = self.pending[i - 1];
            i -= 1;
        }
        self.pending[i] = (sample_offset, ev);
        self.n_pending += 1;
    }

    pub fn set_param(&mut self, p: Param, v: f64) {
        if !v.is_finite() {
            return;
        }
        let mut ip: InterpParams = *self.interp.params();
        match p {
            Param::GainDb => {
                self.gain_target = 10f64.powf(v.clamp(-60.0, 12.0) / 20.0);
                return;
            }
            Param::BodyAmount => {
                self.body_target = v.clamp(0.0, 1.0);
                return;
            }
            Param::Decay => {
                self.cores
                    .iter_mut()
                    .for_each(|c| c.set_core_param(CoreParam::Decay, v));
                return;
            }
            Param::Brightness => {
                self.cores
                    .iter_mut()
                    .for_each(|c| c.set_core_param(CoreParam::Brightness, v));
                return;
            }
            Param::Core => {
                let i = v.round().clamp(0.0, 2.0) as u32;
                if self.coupled != (i == 2) {
                    // A cut, not a fade: the two kinds of core do not share a body.
                    self.coupled = i == 2;
                    self.bridge.reset();
                    self.body.reset();
                    self.bursts.iter_mut().for_each(Burst::reset);
                    self.knock = Knock::default();
                    self.dc_x1 = 0.0;
                    self.dc_y1 = 0.0;
                }
                self.cores.iter_mut().for_each(|c| c.select_core(i));
                return;
            }
            Param::Humanize | Param::PluckVariation => {
                if p == Param::Humanize {
                    self.humanize = v.clamp(0.0, 2.0);
                    ip.humanize = self.humanize as f32;
                } else {
                    self.variation = v.clamp(0.0, 1.0);
                }
                let var = if self.humanize > 0.0 {
                    self.variation
                } else {
                    0.0
                };
                for c in &mut self.cores {
                    c.set_core_param(CoreParam::Humanize, self.humanize);
                    c.set_core_param(CoreParam::PluckVariation, var);
                }
            }
            Param::Interference | Param::PluckDir | Param::TensionMod => {
                let cp = match p {
                    Param::Interference => CoreParam::Interference,
                    Param::PluckDir => CoreParam::PluckDir,
                    _ => CoreParam::TensionMod,
                };
                self.cores.iter_mut().for_each(|c| c.set_core_param(cp, v));
                return;
            }
            Param::PluckPos => ip.pluck_pos = v as f32,
            Param::LegatoVel => ip.legato_max_vel = v as f32,
            Param::SlideScale => ip.slide_scale = v as f32,
            Param::ReleaseVelDepth => ip.release_vel_depth = v as f32,
            Param::VelocityCurve => ip.velocity_curve = v as f32,
            Param::PedalMode => ip.pedal_mode = PedalMode::from_index(v.round().max(0.0) as u32),
            Param::Cc11Depth => ip.cc11_depth = v as f32,
            Param::GhostVel => ip.ghost_vel = v as f32,
            Param::PluckDelay => ip.pluck_delay_s = v as f32,
            Param::Transpose => ip.transpose = v.round().clamp(-24.0, 12.0) as i32,
        }
        self.interp.set_params(ip);
    }

    #[inline]
    fn apply_due(&mut self) {
        while let Some(due) = self.next_due {
            if due > self.now {
                break;
            }
            if let Some(g) = self.interp.pop_due(self.now) {
                self.apply_gesture(&g);
            }
            self.next_due = self.interp.next_due();
        }
    }

    /// Interpret one event and apply at once every gesture it makes due, so one sample's
    /// events never pile up in the interpreter's queue.
    #[inline]
    fn apply_event(&mut self, ev: MidiEvent) {
        if let MidiEvent::NoteOff { .. } = ev {
            self.last_off = Some(self.now);
        }
        self.interp.handle(self.now, ev);
        self.next_due = self.interp.next_due();
        self.apply_due();
    }

    /// Render `out.len()` mono samples, applying queued events at their offsets.
    /// Events with offsets past the end of the block are applied at its last sample.
    ///
    /// Same-sample order: gestures scheduled earlier that fall due at this sample first, then
    /// the events in the order they were queued, each followed by the gestures it makes due.
    /// The output depends only on the absolute event times, not on how the host splits blocks.
    pub fn process(&mut self, out: &mut [f32]) {
        let n = out.len();
        let mut ev_i = 0;
        if self.sample_rate <= 0.0 {
            out.fill(0.0);
            self.n_pending = 0;
            return;
        }
        for (i, o) in out.iter_mut().enumerate() {
            self.apply_due();
            while ev_i < self.n_pending && (self.pending[ev_i].0 as usize <= i || i + 1 == n) {
                let ev = self.pending[ev_i].1;
                self.apply_event(ev);
                ev_i += 1;
            }

            // Fixed summation order, so the output stays deterministic.
            let mut s = 0.0;
            if self.coupled {
                let w = self.bridge.displacement();
                let mut f = [0.0; 2];
                for c in self.cores.iter_mut() {
                    c.set_bridge(w);
                    let b = c.tick();
                    f[0] += b.normal;
                    f[1] += b.parallel;
                }
                // The hand's knock on the bridge as the string leaves the finger.
                let k = self.knock.tick();
                f[0] += k[0];
                f[1] += k[1];
                s = self.bridge.tick(f);
            } else {
                for c in self.cores.iter_mut() {
                    s += body_drive(c.tick());
                }
            }
            let mut noise = 0.0;
            for b in self.bursts.iter_mut() {
                noise += b.tick();
            }
            self.body_amt += (self.body_target - self.body_amt) * self.smooth_k;
            self.body.set_amount(self.body_amt);
            let b = if self.coupled {
                COUPLED_TRIM * (s + noise)
            } else {
                self.body.tick(s, noise)
            };
            // DC blocker.
            let y = b - self.dc_x1 + self.dc_r * self.dc_y1;
            self.dc_x1 = b;
            self.dc_y1 = if y.abs() < 1e-30 { 0.0 } else { y };
            self.gain += (self.gain_target - self.gain) * self.smooth_k;
            let mut v = soft_limit(y * OUTPUT_TRIM * self.gain);
            if !v.is_finite() {
                // Never expected; keep the output bounded if it happens.
                self.resets += 1;
                self.cores.iter_mut().for_each(|c| c.reset());
                self.body.reset();
                self.bridge.reset();
                self.bursts.iter_mut().for_each(Burst::reset);
                self.knock = Knock::default();
                self.dc_x1 = 0.0;
                self.dc_y1 = 0.0;
                v = 0.0;
            }
            // Below -600 dBFS is silence; never hand the host an f32 subnormal.
            *o = if v.abs() < 1e-30 { 0.0 } else { v as f32 };
            self.now += 1;
        }
        if n == 0 {
            // Zero-length block: still apply the events so nothing is lost.
            for k in 0..self.n_pending {
                let ev = self.pending[k].1;
                self.apply_event(ev);
            }
        }
        self.n_pending = 0;
    }
}

/// Linear below [`KNEE`], smooth (C1) tanh shoulder above it, bounded by 1.0.
#[inline]
pub fn soft_limit(x: f64) -> f64 {
    let a = x.abs();
    if a <= KNEE {
        x
    } else {
        let room = 1.0 - KNEE;
        let y = KNEE + room * ((a - KNEE) / room).tanh();
        y.copysign(x)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn limiter_is_bounded_and_continuous() {
        assert_eq!(soft_limit(0.5), 0.5);
        assert!(soft_limit(1e9) <= 1.0 && soft_limit(1e9) > 0.99);
        assert!(soft_limit(f64::INFINITY) <= 1.0);
        assert!(soft_limit(-1e9) >= -1.0);
        let e = 1e-9;
        assert!((soft_limit(KNEE + e) - soft_limit(KNEE - e)).abs() < 1e-8);
    }

    #[test]
    fn param_names_round_trip() {
        for p in Param::ALL {
            assert_eq!(Param::from_name(p.name()), Some(p));
        }
    }
}
