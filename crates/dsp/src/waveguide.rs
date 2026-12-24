//! PLACEHOLDER string core: a single-delay-loop (Karplus-Strong style) string in `f64`.
//!
//! It is here so the interpreter, engine, plugin and render tool have something clean and
//! in tune to drive. Round 3 adds a finite-difference string behind the same
//! [`StringCore`] trait.
//!
//! Loop: `v[n] = excitation[n] + catch * extra_loss * L(lagrange(line, D))`, where `L` is a
//! one-pole loss filter set from two decay times (T60 at the fundamental and at `hf_hz`).
//! `D` is solved every control update as `fs / f0 - phase_delay(L, f0)` so the loop
//! delay is exactly one period of `f0`.
//!
//! How it realises the gesture contract: one polarisation only (the bridge force's `normal`
//! is always 0). Finger slots are tracked; the contact nearest the bridge sets the pitch. A
//! landing with an impulse that becomes the sounding contact adds a small hammer pulse; a
//! pull-off impulse is ignored (the loop keeps ringing at the lower pitch, no thump).
//! `Pluck::load_s` and finger `pressure_s` (beyond the retune time) are ignored.
//!
//! Pluck onset: the string's output (not the loop) fades in over [`PLUCK_RISE_S`] from the
//! pulse start, after a ramp down over the catch time when the string was ringing
//! ([`Rise`]). SWAM's string sound starts that much softer (`docs/swam-body-fit.md`).

use crate::gesture::{
    BridgeForce, CoreParam, FINGERS, FingerTarget, Gesture, MAX_DAMP_AMOUNT, StringCore, Tunable,
    glide_progress,
};

/// Frequency at which the "brightness" decay time is specified.
pub const HF_HZ: f64 = 2000.0;
/// Highest fundamental the core will play.
pub const MAX_F0: f64 = 2000.0;
/// Lowest fundamental the core will play.
pub const MIN_F0: f64 = 30.0;

const HAMMER_TIME_S: f64 = 0.005;
const HAMMER_AMP: f64 = 0.03;
const HAMMER_WIDTH_S: f64 = 0.003;
/// Extra damping once the finger has lifted, dB/s at [`LIFT_REF_HZ`]; it grows as
/// f0^[`LIFT_RATE_EXP`] up to [`LIFT_RATE_MAX_DB_S`]. Fitted to SWAM's note-off on A1 and D2
/// (docs/swam-measurements.md); higher notes are not measured yet.
const LIFT_RATE_DB_S: f64 = 50.0;
const LIFT_REF_HZ: f64 = 55.0;
const LIFT_RATE_EXP: f64 = 1.5;
const LIFT_RATE_MAX_DB_S: f64 = 300.0;
const MUTE_RATE_DB_S: f64 = 3000.0;
const DAMP_SMOOTH_S: f64 = 0.002;
const CATCH_GAIN: f64 = 0.2;
const CATCH_RAMP_S: f64 = 0.001;
const RINGING: f64 = 1e-3;
const SILENT: f64 = 1e-6;
const ENV_RELEASE_S: f64 = 0.05;
const PLUCK_AMP: f64 = 0.45;
/// Pluck pulse width at zero force, and how much full force narrows it.
const PLUCK_WIDTH_S: f64 = 0.0007;
const PLUCK_WIDTH_FORCE: f64 = 0.2;
/// Raised-cosine fade-in of the string's output after a pluck pulse starts.
pub const PLUCK_RISE_S: f64 = 0.004;

/// Gain on a core's output around a pluck: from where it is down to 0 over `pre` samples
/// (raised cosine, the plucking finger catching a ringing string), then up to 1 over `rise`
/// samples (raised cosine) from the pulse start. Only the output is shaped; the string's
/// state is untouched.
#[derive(Clone, Copy, Debug, Default)]
pub(crate) struct Rise {
    /// Samples relative to the pulse start (negative during the ramp down).
    i: i64,
    pre: u32,
    rise: u32,
    from: f64,
    active: bool,
    gain: f64,
}

impl Rise {
    /// Start: the pulse begins `pre` samples from now and the output rises over `rise`.
    pub(crate) fn start(&mut self, pre: u32, rise: u32) {
        self.from = self.current();
        self.pre = pre;
        self.rise = rise.max(1);
        self.i = -(pre as i64);
        self.active = true;
    }

    /// The gain the next sample would get if nothing changed.
    fn current(&self) -> f64 {
        if self.active { self.gain } else { 1.0 }
    }

    #[inline]
    pub(crate) fn tick(&mut self) -> f64 {
        if !self.active {
            return 1.0;
        }
        let i = self.i;
        let g = if i < 0 {
            let s = (i + self.pre as i64) as f64 / self.pre as f64;
            self.from * 0.5 * (1.0 + (std::f64::consts::PI * s).cos())
        } else if i < self.rise as i64 {
            0.5 * (1.0 - (std::f64::consts::PI * i as f64 / self.rise as f64).cos())
        } else {
            self.active = false;
            1.0
        };
        self.gain = g;
        self.i += 1;
        g
    }

    pub(crate) fn reset(&mut self) {
        *self = Self::default();
    }
}

/// A raised-cosine displacement pulse minus a delayed copy of itself (a pluck-position comb).
/// Zero-mean, starts and ends with zero slope, so it never clicks and adds no DC.
#[derive(Clone, Copy, Debug, Default)]
struct Pulse {
    active: bool,
    /// Samples since the pulse started; negative = not yet started.
    t: f64,
    width: f64,
    amp: f64,
    /// Comb delay in samples; 0 = no comb (unipolar bump).
    comb: f64,
}

impl Pulse {
    fn start(width: f64, amp: f64, comb: f64, pre_delay: f64) -> Self {
        Self {
            active: true,
            t: -pre_delay,
            width: width.max(2.0),
            amp,
            comb,
        }
    }

    fn shape(&self, t: f64) -> f64 {
        if t < 0.0 || t >= self.width {
            0.0
        } else {
            0.5 * (1.0 - (std::f64::consts::TAU * t / self.width).cos())
        }
    }

    fn tick(&mut self) -> f64 {
        if !self.active {
            return 0.0;
        }
        let mut v = self.shape(self.t);
        if self.comb > 0.0 {
            v -= self.shape(self.t - self.comb);
        }
        self.t += 1.0;
        if self.t >= self.width + self.comb {
            self.active = false;
        }
        v * self.amp
    }
}

/// Raised-cosine dip of the loop gain lasting one period: the plucking finger catching a
/// ringing string before it plucks again.
#[derive(Clone, Copy, Debug, Default)]
struct Catch {
    remaining: u32,
    total: u32,
    ramp: u32,
}

impl Catch {
    fn gain(&mut self) -> f64 {
        if self.remaining == 0 {
            return 1.0;
        }
        let i = self.total - self.remaining;
        self.remaining -= 1;
        let depth = if i < self.ramp {
            0.5 * (1.0 - (std::f64::consts::PI * i as f64 / self.ramp as f64).cos())
        } else if i >= self.total - self.ramp {
            let j = self.total - i;
            0.5 * (1.0 - (std::f64::consts::PI * j as f64 / self.ramp as f64).cos())
        } else {
            1.0
        };
        1.0 - (1.0 - CATCH_GAIN) * depth
    }
}

/// The placeholder single-delay-loop string.
#[derive(Debug, Clone)]
pub struct Waveguide {
    fs: f64,
    open_hz: f64,
    line: Vec<f64>,
    mask: usize,
    wpos: usize,

    // Pitch, as log2(Hz).
    lf: f64,
    lf_from: f64,
    lf_to: f64,
    glide_i: u32,
    glide_n: u32,
    f0: f64,
    delay: f64,
    /// Left-hand finger slots: `(semis, pressure)` when in contact.
    fingers: [Option<(f64, f64)>; FINGERS],

    // Loss filter.
    t60_f0: f64,
    t60_hf: f64,
    loss_a: f64,
    loss_b: f64,
    loss_z: f64,

    // Extra damping in dB/s: a linear ramp toward a target, then smoothed.
    damp_from: f64,
    damp_to: f64,
    damp_i: u32,
    damp_n: u32,
    damp_cur: f64,
    damp_k: f64,
    ghost_rate: f64,
    pass_gain: f64,
    /// A `Damp` (or `Mute`) is in force.
    lifting: bool,
    /// The plucking hand rests on the string (`Mute`); only a new pluck ends it.
    muted: bool,

    pluck: Pulse,
    hammer: Pulse,
    /// Lift thump: goes to the output, not into the loop.
    thump: Pulse,
    catch: Catch,
    /// Output fade around a pluck.
    rise: Rise,

    env: f64,
    env_k: f64,
    silent: bool,
}

impl Default for Waveguide {
    fn default() -> Self {
        Self::new()
    }
}

impl Waveguide {
    pub fn new() -> Self {
        Self {
            fs: 0.0,
            open_hz: crate::gesture::OPEN_HZ[0],
            line: Vec::new(),
            mask: 0,
            wpos: 0,
            lf: 0.0,
            lf_from: 0.0,
            lf_to: 0.0,
            glide_i: 0,
            glide_n: 0,
            f0: 0.0,
            delay: 0.0,
            fingers: [None; FINGERS],
            t60_f0: 3.5,
            t60_hf: 0.35,
            loss_a: 0.0,
            loss_b: 1.0,
            loss_z: 0.0,
            damp_from: 0.0,
            damp_to: 0.0,
            damp_i: 0,
            damp_n: 0,
            damp_cur: 0.0,
            damp_k: 0.0,
            ghost_rate: 0.0,
            pass_gain: 1.0,
            lifting: false,
            muted: false,
            pluck: Pulse::default(),
            hammer: Pulse::default(),
            thump: Pulse::default(),
            catch: Catch::default(),
            rise: Rise::default(),
            env: 0.0,
            env_k: 0.0,
            silent: true,
        }
    }

    /// Current fundamental the loop is tuned to, Hz.
    pub fn f0(&self) -> f64 {
        self.f0
    }

    /// Whether the loop has decayed to silence and is being skipped.
    pub fn is_silent(&self) -> bool {
        self.silent && !self.pluck.active && !self.hammer.active && !self.thump.active
    }

    fn clamp_lf(&self, lf: f64) -> f64 {
        let hi = MAX_F0.min(self.fs / 8.0).log2();
        lf.clamp(MIN_F0.log2(), hi)
    }

    fn period(&self) -> f64 {
        self.fs / self.f0
    }

    /// Recompute the loss filter and delay for the current `lf`.
    fn update_tuning(&mut self) {
        let f0 = self.lf.exp2();
        self.f0 = f0;
        let t0 = self.t60_f0;
        let t1 = self.t60_hf.min(t0);
        // Per-pass magnitude targets at f0 and at HF.
        let g0 = 10f64.powf(-3.0 / (t0 * f0));
        let g1 = 10f64.powf(-3.0 / (t1 * f0));
        let w0 = std::f64::consts::TAU * f0 / self.fs;
        let w1 = std::f64::consts::TAU * HF_HZ.min(0.45 * self.fs) / self.fs;
        let (c0, c1) = (w0.cos(), w1.cos());
        let r = (g1 / g0).powi(2);
        let mut a = 0.0;
        if r < 1.0 - 1e-12 {
            // (r-1)a^2 + 2(r c1 - c0)a + (r-1) = 0; roots are reciprocal, take |a| < 1.
            let qa = r - 1.0;
            let qb = 2.0 * (r * c1 - c0);
            let disc = qb * qb - 4.0 * qa * qa;
            if disc >= 0.0 {
                let s = disc.sqrt();
                let ra = (-qb + s) / (2.0 * qa);
                let rb = (-qb - s) / (2.0 * qa);
                a = if ra.abs() < 1.0 { ra } else { rb };
            } else {
                a = -0.999;
            }
        }
        // Bounded so the loss filter's phase delay stays a few samples (extreme brightness
        // settings are then only approximated).
        let a = a.clamp(-0.95, 0.0);
        // |H(w0)| = g * (1+a) / |1 + a e^{-jw0}| must equal g0. The DC gain is g, the
        // filter's maximum, so it must stay below 1 for the loop to be passive.
        let mag_den = (1.0 + 2.0 * a * c0 + a * a).sqrt();
        let g = (g0 * mag_den / (1.0 + a)).min(0.999_99);
        self.loss_a = a;
        self.loss_b = g * (1.0 + a);
        // Phase delay of the loss filter at f0.
        let tau = -(a * w0.sin()).atan2(1.0 + a * c0) / w0;
        let d = self.fs / f0 - tau;
        self.delay = d.clamp(3.0, (self.line.len() - 4) as f64);
    }

    fn set_damp_target(&mut self, rate: f64, time_s: f64) {
        self.damp_from = self.current_damp_target();
        self.damp_to = rate;
        self.damp_n = (time_s.max(0.0) * self.fs).round() as u32;
        self.damp_i = 0;
    }

    fn current_damp_target(&self) -> f64 {
        if self.damp_n == 0 || self.damp_i >= self.damp_n {
            self.damp_to
        } else {
            let s = self.damp_i as f64 / self.damp_n as f64;
            self.damp_from + (self.damp_to - self.damp_from) * s
        }
    }

    fn wake(&mut self) {
        if self.silent {
            self.silent = false;
        }
    }

    fn read_lagrange(&self) -> f64 {
        let base = self.delay.floor() - 1.0;
        let d = self.delay - base; // in [1, 2)
        let b = base as usize;
        let idx = |k: usize| self.line[self.wpos.wrapping_sub(b + k) & self.mask];
        let (x0, x1, x2, x3) = (idx(0), idx(1), idx(2), idx(3));
        let (dm1, dm2, dm3) = (d - 1.0, d - 2.0, d - 3.0);
        let h0 = -dm1 * dm2 * dm3 / 6.0;
        let h1 = d * dm2 * dm3 / 2.0;
        let h2 = -d * dm1 * dm3 / 2.0;
        let h3 = d * dm1 * dm2 / 6.0;
        h0 * x0 + h1 * x1 + h2 * x2 + h3 * x3
    }

    /// The contact nearest the bridge: `(slot, semis, pressure)`.
    fn sounding(&self) -> Option<(usize, f64, f64)> {
        let mut best: Option<(usize, f64, f64)> = None;
        for (f, c) in self.fingers.iter().enumerate() {
            if let Some((semis, pressure)) = *c
                && best.is_none_or(|b| semis > b.1)
            {
                best = Some((f, semis, pressure));
            }
        }
        best
    }

    fn ringing(&self) -> bool {
        !self.silent && self.env > RINGING
    }

    fn finger(
        &mut self,
        finger: u8,
        target: FingerTarget,
        travel_s: f32,
        pressure_s: f32,
        impulse: [f32; 2],
    ) {
        let f = finger as usize;
        if f >= FINGERS {
            return;
        }
        let fin = |v: f32, def: f32| if v.is_finite() { v } else { def };
        let was_on = self.fingers[f].is_some();
        let before = self.sounding().map_or(0.0, |c| c.1);
        self.fingers[f] = match target {
            FingerTarget::Released => None,
            FingerTarget::Contact { semis, pressure } => Some((
                fin(semis, 0.0).max(0.0) as f64,
                fin(pressure, 1.0).clamp(0.0, 1.0) as f64,
            )),
        };
        let now = self.sounding();
        let (after, pressure) = now.map_or((0.0, 1.0), |c| (c.1, c.2));
        // Ghost (dead) note damping follows the sounding contact's pressure.
        self.ghost_rate = if pressure < 0.5 {
            600.0 + 600.0 * (1.0 - pressure / 0.5)
        } else {
            0.0
        };
        let sounding_here = now.is_some_and(|c| c.0 == f);
        let imp = (impulse[0] as f64).hypot(impulse[1] as f64);
        let imp = if imp.is_finite() { imp.min(4.0) } else { 0.0 };
        let hammer = !was_on && sounding_here && imp > 0.0 && !self.lifting;
        if after != before {
            let target = self.clamp_lf(self.open_hz.log2() + after / 12.0);
            // Any string still running glides, however quiet: SWAM slides a decayed held note
            // too, and a snap there is a pitch step. Only a silent (stopped) loop retunes at once.
            let ringing = !self.silent;
            let travel = fin(travel_s, 0.0).clamp(0.0, 5.0) as f64;
            // A finger that was on and still is: it slides while pressed.
            let moving = was_on && self.fingers[f].is_some();
            if ringing && moving && travel > 0.0 {
                self.start_glide(target, travel);
            } else if ringing {
                // A finger landing, leaving or moving at once: a quick retune.
                let t = if self.fingers[f].is_none() {
                    (fin(pressure_s, 0.0) as f64).clamp(0.0, 0.05)
                } else {
                    0.0
                };
                self.start_glide(target, if t > 0.0 { t } else { HAMMER_TIME_S });
            } else {
                self.lf = target;
                self.glide_n = 0;
                self.update_tuning();
            }
        }
        if hammer {
            let target = self.clamp_lf(self.open_hz.log2() + after / 12.0);
            let comb = 0.3 * self.fs / target.exp2();
            self.hammer = Pulse::start(HAMMER_WIDTH_S * self.fs, HAMMER_AMP * imp, comb, 0.0);
            self.wake();
        }
    }

    fn start_glide(&mut self, target_lf: f64, time_s: f64) {
        let n = (time_s * self.fs).round().max(1.0) as u32;
        self.lf_from = self.lf;
        self.lf_to = target_lf;
        self.glide_i = 0;
        self.glide_n = n;
    }
}

impl Tunable for Waveguide {
    fn set_core_param(&mut self, p: CoreParam, value: f64) {
        if !value.is_finite() {
            return;
        }
        match p {
            CoreParam::Decay => self.t60_f0 = value.clamp(0.05, 30.0),
            CoreParam::Brightness => self.t60_hf = value.clamp(0.01, 30.0),
            // The waveguide has no fingerboard and no tension modulation.
            CoreParam::Interference
            | CoreParam::PluckDir
            | CoreParam::TensionMod
            | CoreParam::PluckVariation
            | CoreParam::Humanize => return,
        }
        if self.fs > 0.0 {
            self.update_tuning();
        }
    }
}

impl StringCore for Waveguide {
    fn prepare(&mut self, sample_rate: f64, open_hz: f64) {
        self.fs = sample_rate;
        self.open_hz = open_hz;
        let need = (sample_rate / MIN_F0).ceil() as usize + 8;
        let len = need.next_power_of_two();
        self.line = vec![0.0; len];
        self.mask = len - 1;
        self.damp_k = 1.0 - (-1.0 / (DAMP_SMOOTH_S * sample_rate)).exp();
        self.env_k = (-1.0 / (ENV_RELEASE_S * sample_rate)).exp();
        self.reset();
    }

    fn reset(&mut self) {
        self.line.iter_mut().for_each(|x| *x = 0.0);
        self.wpos = 0;
        self.lf = self.clamp_lf(self.open_hz.log2());
        self.fingers = [None; FINGERS];
        self.glide_i = 0;
        self.glide_n = 0;
        self.loss_z = 0.0;
        self.damp_from = 0.0;
        self.damp_to = 0.0;
        self.damp_i = 0;
        self.damp_n = 0;
        self.damp_cur = 0.0;
        self.ghost_rate = 0.0;
        self.lifting = false;
        self.muted = false;
        self.pluck = Pulse::default();
        self.hammer = Pulse::default();
        self.thump = Pulse::default();
        self.catch = Catch::default();
        self.rise.reset();
        self.env = 0.0;
        self.silent = true;
        if self.fs > 0.0 {
            self.update_tuning();
            self.pass_gain = 1.0;
        }
    }

    fn gesture(&mut self, g: &Gesture) {
        if self.fs <= 0.0 {
            return;
        }
        match *g {
            Gesture::Finger {
                finger,
                target,
                travel_s,
                pressure_s,
                impulse,
                ..
            } => self.finger(finger, target, travel_s, pressure_s, impulse),
            Gesture::Pluck {
                force, pos, angle, ..
            } => {
                let force = if force.is_finite() {
                    force.clamp(0.0, 1.0) as f64
                } else {
                    0.0
                };
                let pos = if pos.is_finite() {
                    pos.clamp(0.02, 0.5) as f64
                } else {
                    0.22
                };
                let angle = if angle.is_finite() {
                    angle.clamp(0.0, 1.0) as f64
                } else {
                    0.0
                };
                // The finger catches a ringing string first, then releases it.
                let mut pre = 0.0;
                if !self.silent && self.env > RINGING {
                    let p = self.period().round().max(8.0) as u32;
                    let ramp = ((CATCH_RAMP_S * self.fs) as u32).min(p / 4).max(1);
                    self.catch = Catch {
                        remaining: p,
                        total: p,
                        ramp,
                    };
                    pre = ramp as f64;
                }
                // A mute ends: the resting hand is the one that plucks. A left-hand damping
                // stays until `Damp { amount: 0 }`.
                if self.muted {
                    self.lifting = false;
                    self.muted = false;
                    self.set_damp_target(0.0, 0.0);
                }
                // Slightly brighter (narrower pulse) with force, as SWAM: brightness barely
                // moves with velocity. Ghost notes are duller.
                let mut width_s = PLUCK_WIDTH_S * (1.0 - PLUCK_WIDTH_FORCE * force.powf(0.6));
                width_s *= 1.0 - 0.3 * angle;
                if self.ghost_rate > 0.0 {
                    width_s *= 1.5;
                }
                let amp = PLUCK_AMP * force * (1.0 + 0.2 * angle);
                let comb = pos * self.period();
                self.pluck = Pulse::start(width_s * self.fs, amp, comb, pre);
                if force > 0.0 {
                    let rise = (PLUCK_RISE_S * self.fs).round() as u32;
                    self.rise.start(pre as u32, rise);
                }
                self.wake();
            }
            Gesture::Damp { amount, time_s, .. } => {
                let t = if time_s.is_finite() {
                    time_s.clamp(0.0, 5.0) as f64
                } else {
                    0.05
                };
                let amount = if amount.is_finite() {
                    amount.clamp(0.0, MAX_DAMP_AMOUNT) as f64
                } else {
                    1.0
                };
                if self.muted {
                    // The right hand is already stopping the string; only a pluck ends that.
                } else if amount > 0.0 {
                    self.lifting = true;
                    let rate = LIFT_RATE_DB_S * (self.f0 / LIFT_REF_HZ).powf(LIFT_RATE_EXP);
                    self.set_damp_target(amount * rate.min(LIFT_RATE_MAX_DB_S), t);
                    if self.ringing() {
                        let speed = (0.015 / t.max(0.001)).min(1.0);
                        let amp = 0.02 * amount * speed * self.env.min(0.5) / 0.5;
                        self.thump = Pulse::start(0.008 * self.fs, amp, 0.0, 0.0);
                    }
                } else if self.lifting {
                    // The finger presses again (a sustain pedal catching a released note).
                    self.lifting = false;
                    self.set_damp_target(0.0, t);
                }
            }
            Gesture::Mute { time_s, .. } => {
                let t = if time_s.is_finite() {
                    time_s.clamp(0.0, 5.0) as f64
                } else {
                    0.01
                };
                self.lifting = true;
                self.muted = true;
                self.set_damp_target(MUTE_RATE_DB_S, t);
            }
        }
    }

    fn tick(&mut self) -> BridgeForce {
        BridgeForce {
            parallel: self.tick_loop(),
            normal: 0.0,
        }
    }
}

impl Waveguide {
    /// One sample of the (single-polarisation) loop output.
    #[inline]
    fn tick_loop(&mut self) -> f64 {
        if self.line.is_empty() {
            return 0.0;
        }
        let thump = self.thump.tick();
        if self.silent && !self.pluck.active && !self.hammer.active {
            return thump;
        }

        // Pitch glide (`glide_progress` in log frequency, monotone).
        if self.glide_n > 0 {
            self.glide_i += 1;
            let s = (self.glide_i as f64 / self.glide_n as f64).min(1.0);
            let sh = glide_progress(s);
            self.lf = self.lf_from + (self.lf_to - self.lf_from) * sh;
            if self.glide_i >= self.glide_n {
                self.lf = self.lf_to;
                self.glide_n = 0;
            }
            self.update_tuning();
        }

        // Extra damping.
        if self.damp_n > 0 && self.damp_i < self.damp_n {
            self.damp_i += 1;
        }
        let target = self.current_damp_target() + self.ghost_rate;
        self.damp_cur += (target - self.damp_cur) * self.damp_k;
        if self.damp_cur < 1e-9 {
            self.damp_cur = 0.0;
        }
        self.pass_gain = if self.damp_cur > 0.0 {
            10f64.powf(-self.damp_cur / (20.0 * self.f0))
        } else {
            1.0
        };

        let x = self.read_lagrange();
        let lp = self.loss_b * x - self.loss_a * self.loss_z;
        self.loss_z = lp;
        let fb = lp * self.pass_gain * self.catch.gain();
        let v = fb + self.pluck.tick() + self.hammer.tick();
        self.line[self.wpos] = v;
        self.wpos = (self.wpos + 1) & self.mask;

        let a = v.abs();
        self.env = if a > self.env {
            a
        } else {
            self.env * self.env_k
        };
        if self.env < SILENT && !self.pluck.active && !self.hammer.active {
            self.line.iter_mut().for_each(|x| *x = 0.0);
            self.loss_z = 0.0;
            self.env = 0.0;
            self.silent = true;
        }
        v * self.rise.tick() + thump
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn core(sr: f64) -> Waveguide {
        let mut w = Waveguide::new();
        w.prepare(sr, crate::gesture::OPEN_HZ[0]);
        w
    }

    #[test]
    fn loss_filter_matches_decay_targets() {
        let mut w = core(48_000.0);
        w.gesture(&land(0, 5.0, [0.0; 2]));
        let f0 = w.f0();
        let mag = |f: f64| {
            let wv = std::f64::consts::TAU * f / 48_000.0;
            let a = w.loss_a;
            w.loss_b / (1.0 + 2.0 * a * wv.cos() + a * a).sqrt()
        };
        let want0 = 10f64.powf(-3.0 / (w.t60_f0 * f0));
        let want1 = 10f64.powf(-3.0 / (w.t60_hf * f0));
        assert!((mag(f0) - want0).abs() < 1e-9);
        assert!((mag(HF_HZ) - want1).abs() < 1e-9);
    }

    #[test]
    fn silent_core_outputs_zero() {
        let mut w = core(44_100.0);
        assert!((0..10_000).all(|_| w.tick() == BridgeForce::default()));
    }

    fn land(finger: u8, semis: f32, impulse: [f32; 2]) -> Gesture {
        Gesture::Finger {
            string: 0,
            finger,
            target: FingerTarget::Contact {
                semis,
                pressure: 1.0,
            },
            travel_s: 0.0,
            pressure_s: 0.005,
            impulse,
        }
    }

    fn lift(finger: u8, impulse: [f32; 2]) -> Gesture {
        Gesture::Finger {
            string: 0,
            finger,
            target: FingerTarget::Released,
            travel_s: 0.0,
            pressure_s: 0.005,
            impulse,
        }
    }

    fn pluck() -> Gesture {
        Gesture::Pluck {
            string: 0,
            force: 0.8,
            pos: 0.22,
            angle: 0.3,
            load_s: 0.003,
        }
    }

    fn cents(a: f64, b: f64) -> f64 {
        1200.0 * (a / b).log2()
    }

    /// A slide on a string that has decayed far (below the old 1e-3 "ringing" line, still
    /// running) glides over the travel time instead of snapping (SWAM slides a held note at
    /// every age measured, to 4 s).
    #[test]
    fn quiet_string_still_glides() {
        let fs = 48_000.0;
        let mut w = core(fs);
        let open = crate::gesture::OPEN_HZ[0];
        w.gesture(&land(0, 5.0, [0.0; 2]));
        w.gesture(&pluck());
        let mut n = 0;
        while w.env > RINGING * 0.1 {
            w.tick();
            n += 1;
            assert!(n < 60 * 48_000, "never decayed");
        }
        assert!(!w.silent);
        let slide = Gesture::Finger {
            string: 0,
            finger: 0,
            target: FingerTarget::Contact {
                semis: 7.0,
                pressure: 1.0,
            },
            travel_s: 0.2,
            pressure_s: 0.005,
            impulse: [0.0; 2],
        };
        w.gesture(&slide);
        (0..4800).for_each(|_| {
            w.tick();
        });
        // 100 ms into a 200 ms glide from 5 to 7 semitones: between them, not at the end.
        let c = cents(w.f0(), open);
        assert!(c > 520.0 && c < 680.0, "mid-glide at {c} cents");
        (0..9600).for_each(|_| {
            w.tick();
        });
        assert!(cents(w.f0(), open * (7.0f64 / 12.0).exp2()).abs() < 0.01);
    }

    /// Hammer-on lands a pulse; the pull-off back is silent (no landing impulse) and
    /// returns to the lower contact's pitch.
    #[test]
    fn hammer_on_pulses_and_pull_off_does_not() {
        let fs = 48_000.0;
        let mut w = core(fs);
        let open = crate::gesture::OPEN_HZ[0];
        w.gesture(&land(0, 5.0, [0.0; 2]));
        w.gesture(&pluck());
        (0..4800).for_each(|_| {
            w.tick();
        });
        w.gesture(&land(1, 7.0, [0.0, 1.0]));
        assert!(w.hammer.active, "hammer-on must land a pulse");
        (0..4800).for_each(|_| {
            w.tick();
        });
        assert!(cents(w.f0(), open * (7.0f64 / 12.0).exp2()).abs() < 0.01);
        assert!(!w.hammer.active);
        w.gesture(&lift(1, [0.6, 0.0]));
        assert!(!w.hammer.active, "a pull-off must not land a hammer pulse");
        (0..4800).for_each(|_| {
            w.tick();
        });
        assert!(cents(w.f0(), open * (5.0f64 / 12.0).exp2()).abs() < 0.01);
        // A finger landing behind the sounding one changes nothing, impulse or not.
        w.gesture(&land(1, 2.0, [0.0, 1.0]));
        assert!(!w.hammer.active && w.glide_n == 0);
        // All fingers off: the open string.
        w.gesture(&lift(0, [0.0; 2]));
        w.gesture(&lift(1, [0.0; 2]));
        (0..4800).for_each(|_| {
            w.tick();
        });
        assert!(cents(w.f0(), open).abs() < 0.01);
    }

    /// `Damp` does not move the pitch, `Damp { amount: 0 }` ends it, and a pluck does not.
    #[test]
    fn damp_is_explicit() {
        let mut w = core(48_000.0);
        w.gesture(&land(0, 3.0, [0.0; 2]));
        w.gesture(&pluck());
        w.gesture(&Gesture::Damp {
            string: 0,
            amount: 1.0,
            time_s: 0.03,
        });
        assert!(w.lifting);
        w.gesture(&pluck());
        assert!(w.lifting, "a pluck does not end a left-hand damping");
        w.gesture(&Gesture::Damp {
            string: 0,
            amount: 0.0,
            time_s: 0.005,
        });
        assert!(!w.lifting);
        w.gesture(&Gesture::Mute {
            string: 0,
            time_s: 0.01,
        });
        w.gesture(&Gesture::Damp {
            string: 0,
            amount: 0.0,
            time_s: 0.005,
        });
        assert!(w.muted, "only a pluck ends a mute");
        w.gesture(&pluck());
        assert!(!w.muted && !w.lifting);
    }
}
