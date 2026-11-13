//! Finite-difference string core: a stiff, lossy string on a fixed grid (Bilbao, *Numerical
//! Sound Synthesis*, ch. 7), ported from the round-2 spike (`fd-spike/fd.py` in the tracker).
//!
//! ```text
//! rho_A u_tt = T u_xx - EI u_xxxx - 2 rho_A s0 u_t + 2 rho_A s1 u_txx - K(x,t) u - R(x,t) u_t + f(x,t)
//! ```
//!
//! Simply supported at the nut (x = 0) and the bridge (x = L). Discretised as
//!
//! ```text
//! dtt u = c^2 dxx u - kap^2 dxxxx u - 2 s0 dt. u + 2 s1 dt- dxx u - (K mu_t. u + R dt. u) / rho_A + f / rho_A
//! ```
//!
//! The finger stiffness `K` and every damping `R` are diagonal and treated implicitly, so the
//! update stays explicit: one division-free pass over the grid per sample with per-point
//! coefficients that are only rebuilt where a contact changes.
//!
//! - **Grid.** `N = floor(L / h_min)` with Bilbao's bound including `s1`; `h = L / N`. The
//!   wave speed is tuned in `prepare` so the open string's first mode is exactly `open_hz`.
//!   The grid never changes while playing.
//! - **Fingers.** Raised-cosine stiffness + damping bump, [`FINGER_WIDTH_CELLS`] grid cells
//!   wide (so the bump is resolved the same way on every string and rate). Its centre moves
//!   continuously (sub-cell), so slides have no grid steps. A nut-side damping strip with a
//!   smooth edge follows the stopping finger.
//! - **Tuning.** `prepare` solves the damped discrete eigenproblem of the whole string with a
//!   finger at each of many positions (a quarter cell apart) and keeps pitch-vs-position;
//!   pitch to position is then a monotone interpolation in that table. This is the
//!   fundamental the scheme actually produces, losses, finger, nut strip and all.
//! - **Stopped-note decay.** The cheap candidate from the review: extra uniform passive
//!   damping while a finger stops the string, calibrated per string and semitone against
//!   SWAM's held-note level drop.
//! - **Energy.** See [`EnergyReport`] and `docs/architecture.md`: the discrete energy
//!   balance including the work done by changing contact stiffness holds to rounding.
//!
//! One polarisation this round: [`BridgeForce::normal`] is 0. The per-polarisation state is
//! [`Pol`]; the contact coefficients are shared, so a second polarisation (and a fingerboard
//! barrier acting per point after the linear update) adds a second `Pol` without touching
//! the contact code.
//!
//! **Output match.** [`CoreMatch`] is a fixed shelf chain fitted so the bare FD string's
//! long-term spectrum on the four takes matches the bare waveguide's, which is what the body
//! bank was fitted against: the scheme loses far more above 500 Hz. The engine's core
//! ([`Switch`](crate::switch::Switch)) runs it on this core's bridge force; [`Fd`]'s own
//! output (and every test of the core alone) is the raw force.

use std::sync::{Arc, Mutex, OnceLock};

use crate::gesture::{
    BridgeForce, CoreParam, FINGERS, FingerTarget, GLIDE_PEAK_SPEED, Gesture, MAX_DAMP_AMOUNT,
    OPEN_HZ, StringCore, Tunable, glide_progress,
};

/// Speaking length, nut to bridge, metres.
pub const LENGTH_M: f64 = 1.06;
/// String tension, newtons (all four strings).
pub const TENSION_N: f64 = 290.0;
/// Inharmonicity coefficient of the open string.
pub const STIFFNESS_B: f64 = 1e-4;
/// Finger stiffness per unit length at full pressure, N/m^2 (spike: pitch depends on it by
/// about 10 cents per decade, so it is fixed and the position is calibrated).
pub const FINGER_K: f64 = 1e7;
/// Finger damping per unit length with the finger at the nut, N s/m^2. It falls in
/// proportion to the sounding length ([`finger_r_at`]): at a fixed R the fingertip's loss
/// grows with the square of the frequency it sees, and high on the neck it took the
/// fundamental itself down at up to 80 dB/s (SWAM: about 30 to 50).
pub const FINGER_R: f64 = 1000.0;
/// Finger bump width in grid cells (spike: 4.5 passes tuning and zipper; 2.25 fails).
pub const FINGER_WIDTH_CELLS: f64 = 4.5;
/// Nut-side damping strip (the player's other fingers), N s/m^2.
pub const MUTE_R: f64 = 5.0;
/// Largest frequency-dependent loss the grid is designed for, m^2/s (brightness clamps here).
pub const SIGMA1_CAP: f64 = 2e-3;
/// Highest finger position, semitones above the open string.
pub const MAX_SEMIS: f64 = 25.0;
/// Gesture limit: fastest finger travel along the string, m/s (about an octave in 50 ms on
/// the E string). Slides asked to go faster are stretched to this speed.
pub const MAX_FINGER_SPEED: f64 = 10.0;
/// Gesture limit: shortest press or release of a finger, seconds.
pub const MIN_PRESS_S: f64 = 0.001;
/// A finger landing reaches full stiffness over this time.
pub const LAND_S: f64 = 0.0015;
/// Pluck force at `force` = 1, newtons.
pub const PLUCK_MAX_N: f64 = 8.0;
/// Width of the plucking finger, metres (limited to the sounding segment).
pub const PLUCK_WIDTH_M: f64 = 0.02;
/// The plucking finger lets go over this time.
pub const PLUCK_RELEASE_S: f64 = 0.0003;
/// Gesture limit: shortest pluck load time.
pub const MIN_LOAD_S: f64 = 0.0005;
/// Impulse of a hammer-on or pull-off with normalised impulse 1, N s.
pub const IMPULSE_NS: f64 = 0.01;
/// Duration of a finger impulse, seconds.
pub const IMPULSE_S: f64 = 0.001;
/// Bridge force (N) to engine units.
pub const OUT_GAIN: f64 = 0.0102;

/// Output match: first-order shelves `(zero Hz, pole Hz)`, each `(s/wz + 1)/(s/wp + 1)`
/// (unity at DC), fitted by least squares so the bare FD string's third-octave LTAS on the four
/// takes matches the bare waveguide's within 1.9 dB rms (30 Hz-8.5 kHz, 48 kHz, release
/// [`PLUCK_RELEASE_S`]). Net: +12 dB/octave from 194 Hz to 1.3 kHz, flattening above 4.9 kHz.
pub const CORE_MATCH: [(f64, f64); 3] = [(194.2, 1298.7), (194.2, 1298.7), (4878.9, 1298.7)];
/// Gain after [`CORE_MATCH`]: the fit's mean offset (-7.6 dB) plus +3.8 dB. With
/// [`PLUCK_GAIN_DB`] it puts the FD core's four takes within 1 dB of SWAM's integrated loudness.
pub const CORE_MATCH_GAIN: f64 = 0.6464;

/// [`CORE_MATCH`] at one sample rate: bilinear transform, prewarped at each corner.
#[derive(Clone, Copy, Debug, Default)]
pub struct CoreMatch {
    c: [(f64, f64, f64); 3],
    z: [(f64, f64); 3],
}

impl CoreMatch {
    pub fn prepare(&mut self, fs: f64) {
        let nyq = 0.49 * fs;
        for (c, &(fz, fp)) in self.c.iter_mut().zip(CORE_MATCH.iter()) {
            let iz = 1.0 / (std::f64::consts::PI * fz.min(nyq) / fs).tan();
            let ip = 1.0 / (std::f64::consts::PI * fp.min(nyq) / fs).tan();
            let a0 = ip + 1.0;
            *c = ((iz + 1.0) / a0, (1.0 - iz) / a0, (1.0 - ip) / a0);
        }
        self.reset();
    }

    pub fn reset(&mut self) {
        self.z = [(0.0, 0.0); 3];
    }

    #[inline]
    pub fn tick(&mut self, x: f64) -> f64 {
        // A silent core feeds exact zeros: let the tail end instead of going denormal.
        if x == 0.0 && self.z[2].1.abs() < 1e-20 {
            self.reset();
            return 0.0;
        }
        let mut v = x;
        for (&(b0, b1, a1), z) in self.c.iter().zip(self.z.iter_mut()) {
            let y = b0 * v + b1 * z.0 - a1 * z.1;
            *z = (v, y);
            v = y;
        }
        v * CORE_MATCH_GAIN
    }
}

const MAX_IMPULSE: f64 = 4.0;
const HF_HZ: f64 = 2000.0;
const LN1000: f64 = 6.907_755_278_982_137; // 3 ln 10: amplitude falls 60 dB at s * T60
const DB_PER_NEPER: f64 = 8.685_889_638_065_037;
const GRID_MARGIN: f64 = 1.002;
const MUTE_EDGE_SPEED: f64 = 20.0;
/// Default T60s the engine's `Decay`/`Brightness` defaults map to (scale 1).
const REF_DECAY_S: f64 = 3.5;
const REF_BRIGHT_S: f64 = 0.35;

/// Per string (E, A, D, G): open-string T60 at the fundamental and at [`HF_HZ`], seconds,
/// at the default `Decay`/`Brightness`. Tuned so the held-note level drop from 0.1 s to 0.9 s
/// matches SWAM (`docs/swam-measurements.md`).
const OPEN_T60: [[f64; 2]; 4] = [[5.3, 1.0], [4.0, 1.0], [4.55, 1.0], [3.9, 1.0]];

/// Extra level drop of a stopped note, dB/s, per string and whole semitone 0..=25 (linear in
/// between). Uniform passive damping while a finger stops the string. Fitted at 48 kHz by
/// `examples/fd_decay_sweep.rs decay`.
#[rustfmt::skip]
const STOP_EXTRA_DB_S: [[f64; TABLE_LEN]; 4] = [
    [0.0, 1.3, 2.9, 4.5, 3.7, 4.6, 4.5, 5.0, 4.7, 5.7, 4.9, 4.5, 4.0, 3.9, 3.8, 5.1, 5.4, 5.7, 5.3, 5.0, 5.2, 5.4, 7.1, 8.1, 8.3, 11.3],
    [0.0, 1.1, 1.6, 1.2, 2.2, 1.3, 1.1, 0.9, 0.5, 0.5, 1.7, 2.0, 2.3, 2.1, 2.4, 2.0, 2.2, 3.9, 5.1, 6.3, 8.5, 10.2, 12.3, 12.8, 13.2, 14.2],
    [0.0, 3.0, 3.0, 2.5, 2.7, 3.7, 4.0, 4.3, 4.1, 4.3, 3.9, 4.2, 5.8, 7.3, 8.6, 10.7, 12.4, 14.5, 15.3, 16.1, 16.8, 17.3, 17.7, 18.3, 18.3, 18.3],
    [0.0, 2.0, 2.2, 2.1, 2.3, 1.8, 2.2, 3.8, 5.4, 6.6, 8.6, 10.3, 12.4, 13.2, 14.0, 14.9, 15.4, 15.8, 16.7, 16.7, 16.7, 16.8, 17.1, 15.8, 15.9, 12.7],
];

/// Pluck level correction, dB, per string and whole semitone 0..=25 (linear in between), so
/// a pluck sounds as loud as on the waveguide (RMS over the first 300 ms after the pluck,
/// attack included, velocity 80, through the body and [`CoreMatch`]), except that its peak
/// (first 150 ms) may pass the waveguide's by at most 1 dB; then all lowered 0.4 dB so the
/// takes match SWAM's loudness (`tests/fd.rs` checks the rule with that offset). Fitted at 48 kHz by
/// `examples/fd_decay_sweep.rs level`. High FD notes decay faster than the waveguide's (as
/// SWAM's do), so an RMS match alone put their attacks up to 7 dB over the waveguide's and
/// into the output limiter; with the peak cap they are up to about 6 dB quieter in RMS.
#[rustfmt::skip]
const PLUCK_GAIN_DB: [[f64; TABLE_LEN]; 4] = [
    [1.0, 1.1, 1.0, 1.1, 1.4, 1.8, 1.6, 1.7, 1.8, 2.2, 2.1, 1.9, 1.6, 1.5, 1.5, 1.7, 1.8, 2.0, 2.0, 1.8, 1.9, 1.9, 1.6, 1.5, 0.9, -0.2],
    [1.2, 1.6, 1.6, 1.8, 2.1, 2.1, 1.9, 1.6, 1.5, 1.5, 1.6, 1.7, 1.9, 2.0, 1.7, 1.9, 1.9, 1.6, 1.4, 0.8, -0.1, 0.4, 1.6, 1.2, -0.1, -0.6],
    [1.3, 1.8, 1.6, 1.5, 1.5, 1.6, 1.6, 1.9, 1.9, 1.7, 1.8, 1.9, 1.6, 1.4, 0.6, 0.0, 0.5, 1.6, 1.1, -0.1, -0.5, -0.9, -1.5, -2.1, -1.3, -0.6],
    [1.0, 1.6, 1.9, 1.9, 1.7, 1.8, 1.9, 1.5, 1.3, 0.5, -0.2, 0.6, 1.5, 1.0, -0.1, -0.5, -0.9, -1.4, -2.1, -1.4, -0.6, -1.0, -1.4, -1.3, -2.8, -3.2],
];

/// Entries in the per-semitone tables: 0..=MAX_SEMIS.
const TABLE_LEN: usize = MAX_SEMIS as usize + 1;

/// Linear interpolation in a per-semitone table.
fn table_at(t: &[f64; TABLE_LEN], semis: f64) -> f64 {
    let s = semis.clamp(0.0, (TABLE_LEN - 1) as f64);
    let i = (s.floor() as usize).min(TABLE_LEN - 2);
    let f = s - i as f64;
    t[i] + (t[i + 1] - t[i]) * f
}

// Left-hand damping (`Damp`): extra dB/s at LIFT_REF_HZ, growing as f0^LIFT_RATE_EXP. The
// law is the waveguide's; the constants are refitted here to SWAM's note-off on A1 and D2.
const LIFT_RATE_DB_S: f64 = 56.0;
const LIFT_REF_HZ: f64 = 55.0;
const LIFT_RATE_EXP: f64 = 1.95;
const LIFT_RATE_MAX_DB_S: f64 = 300.0;
const MUTE_RATE_DB_S: f64 = 3000.0;
const DAMP_SMOOTH_S: f64 = 0.002;
/// Ghost (dead) note: below this pressure the contact damps the whole string.
const GHOST_PRESSURE: f64 = 0.5;
const GHOST_RATE_DB_S: f64 = 600.0;

/// Below this displacement everywhere (metres), with nothing driving it, the string is silent.
const SILENT_U: f64 = 1e-12;
const SILENT_CHECK: u32 = 64;
/// The smoothed uniform loss is applied to the grid every this many samples.
const S0_EVERY: u32 = 16;
const MAX_FORCE_PTS: usize = 48;
/// Internal contacts: a released finger keeps its own contact while it leaves, so a slot can
/// land again elsewhere at once.
const CONTACTS: usize = 2 * FINGERS;

// ---------------------------------------------------------------------------------------
// Grid and coefficient profiles (shared by the runtime and the calibration).

/// The fixed grid of one string at one sample rate.
#[derive(Clone, Copy, Debug)]
pub struct Grid {
    /// Number of cells; points 0..=n, 0 and n are the fixed ends.
    pub n: usize,
    pub h: f64,
    pub k: f64,
    /// Wave speed (tuned), m/s.
    pub c: f64,
    /// Stiffness parameter sqrt(EI / rho_A), m^2/s.
    pub kappa: f64,
    /// Linear mass density, kg/m.
    pub rho_a: f64,
    /// Finger bump width, metres.
    pub width: f64,
}

impl Grid {
    fn new(fs: f64, c: f64, n: usize) -> Self {
        let h = LENGTH_M / n as f64;
        Self {
            n,
            h,
            k: 1.0 / fs,
            c,
            kappa: STIFFNESS_B.sqrt() * c * LENGTH_M / std::f64::consts::PI,
            rho_a: TENSION_N / (c * c),
            width: FINGER_WIDTH_CELLS * h,
        }
    }

    /// Smallest stable grid spacing for this wave speed (Bilbao, with s1 at its cap).
    fn h_min(fs: f64, c: f64) -> f64 {
        let k = 1.0 / fs;
        let kappa = STIFFNESS_B.sqrt() * c * LENGTH_M / std::f64::consts::PI;
        let a = c * c * k * k + 4.0 * SIGMA1_CAP * k;
        ((a + (a * a + 16.0 * kappa * kappa * k * k).sqrt()) / 2.0).sqrt()
    }

    /// `xi(omega)`: the spatial-frequency-squared at which the stiff string oscillates at omega.
    fn xi(&self, w: f64) -> f64 {
        let (c2, k2) = (self.c * self.c, self.kappa * self.kappa);
        (-c2 + (c2 * c2 + 4.0 * k2 * w * w).sqrt()) / (2.0 * k2)
    }

    /// Loss coefficients (s0, s1) from T60 at `f1` and at [`HF_HZ`].
    fn sigmas(&self, f1: f64, t1: f64, t2: f64) -> (f64, f64) {
        let tau = std::f64::consts::TAU;
        let (x1, x2) = (self.xi(tau * f1), self.xi(tau * HF_HZ));
        let t1 = t1.max(1e-3);
        let t2 = t2.clamp(1e-3, t1);
        let s1 = LN1000 / (x2 - x1) * (-1.0 / t1 + 1.0 / t2);
        let s1 = s1.clamp(0.0, SIGMA1_CAP);
        // s0 + s1 xi(w1) = ln(1000) / t1, which also holds when s1 was clamped.
        let s0 = (LN1000 / t1 - s1 * x1).max(0.0);
        (s0, s1)
    }

    /// Index range `[lo, hi]` of grid points strictly inside `(a, b)`, clipped to the interior.
    fn span(&self, a: f64, b: f64) -> (usize, usize) {
        let lo = (a / self.h).floor() + 1.0;
        let hi = (b / self.h).ceil() - 1.0;
        let lo = lo.max(1.0);
        let hi = hi.min((self.n - 1) as f64);
        if hi < lo {
            (1, 0)
        } else {
            (lo as usize, hi as usize)
        }
    }
}

/// Finger damping (N s/m^2) of a finger centred at `x`: [`FINGER_R`] scaled by the sounding
/// length. The calibration uses the same law, so pitch stays calibrated.
pub fn finger_r_at(x: f64) -> f64 {
    FINGER_R * ((LENGTH_M - x.max(0.0)) / LENGTH_M).clamp(0.0, 1.0)
}

/// cos(y) for |y| <= pi/2: Taylor series to y^16 (error below 1e-12), much cheaper than
/// `f64::cos` in the per-sample contact rebuild.
#[inline]
fn cos_small(y: f64) -> f64 {
    let z = y * y;
    let mut p = 1.0 / 20_922_789_888_000.0; // 1/16!
    for d in [
        -1.0 / 87_178_291_200.0,
        1.0 / 479_001_600.0,
        -1.0 / 3_628_800.0,
        1.0 / 40_320.0,
        -1.0 / 720.0,
        1.0 / 24.0,
        -0.5,
        1.0,
    ] {
        p = p * z + d;
    }
    p
}

/// sin(y) for |y| <= pi/2: Taylor series to y^17 (error below 1e-13).
#[inline]
fn sin_small(y: f64) -> f64 {
    let z = y * y;
    let mut p = 1.0 / 355_687_428_096_000.0; // 1/17!
    for d in [
        -1.0 / 1_307_674_368_000.0,
        1.0 / 6_227_020_800.0,
        -1.0 / 39_916_800.0,
        1.0 / 362_880.0,
        -1.0 / 5_040.0,
        1.0 / 120.0,
        -1.0 / 6.0,
        1.0,
    ] {
        p = p * z + d;
    }
    p * y
}

/// Raised-cosine bump of width `w` centred at `x0`, at `x`: cos^2(pi d / w).
#[inline]
fn bump(x: f64, x0: f64, w: f64) -> f64 {
    let d = x - x0;
    if d.abs() >= 0.5 * w {
        0.0
    } else {
        let c = cos_small(std::f64::consts::PI * d / w);
        c * c
    }
}

/// Nut-side strip: 1 well left of `edge`, 0 right of it, a half-cosine over `w`.
#[inline]
fn strip(x: f64, edge: f64, w: f64) -> f64 {
    let d = x - edge;
    if d <= -0.5 * w {
        1.0
    } else if d >= 0.5 * w {
        0.0
    } else {
        0.5 * (1.0 - sin_small(std::f64::consts::PI * d / w))
    }
}

/// What one contact puts on the grid.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
struct Shape {
    x: f64,
    /// Peak stiffness, N/m^2.
    k: f64,
    /// Peak damping, N s/m^2.
    r: f64,
}

/// The nut-side strip: edge position and weight 0..1.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
struct StripShape {
    edge: f64,
    weight: f64,
}

/// Fill stiffness `kk` and damping `rr` (per unit length) on points `lo..=hi`.
fn fill_profile(
    g: &Grid,
    shapes: &[Shape],
    strip_s: StripShape,
    lo: usize,
    hi: usize,
    kk: &mut [f64],
    rr: &mut [f64],
) {
    for l in lo..=hi {
        let x = l as f64 * g.h;
        let (mut k, mut r) = (0.0, 0.0);
        for s in shapes {
            if s.k > 0.0 || s.r > 0.0 {
                let b = bump(x, s.x, g.width);
                k += s.k * b;
                r += s.r * b;
            }
        }
        if strip_s.weight > 0.0 {
            r += MUTE_R * strip_s.weight * strip(x, strip_s.edge, g.width);
        }
        kk[l] = k;
        rr[l] = r;
    }
}

/// Points a contact's bump touches.
fn shape_span(g: &Grid, s: &Shape) -> (usize, usize) {
    g.span(s.x - 0.5 * g.width, s.x + 0.5 * g.width)
}

/// Points the strip's edge region touches (left of it is uniform).
fn strip_span(g: &Grid, s: &StripShape) -> (usize, usize) {
    g.span(s.edge - 0.5 * g.width, s.edge + 0.5 * g.width)
}

/// Points the strip touches at all.
fn strip_extent(g: &Grid, s: &StripShape) -> (usize, usize) {
    g.span(-1.0, s.edge + 0.5 * g.width)
}

// ---------------------------------------------------------------------------------------
// Calibration: damped discrete eigenproblem.

#[derive(Clone, Copy, Debug, Default, PartialEq)]
struct C64 {
    re: f64,
    im: f64,
}

impl C64 {
    const ZERO: C64 = C64 { re: 0.0, im: 0.0 };
    fn new(re: f64, im: f64) -> Self {
        Self { re, im }
    }
    fn re(re: f64) -> Self {
        Self { re, im: 0.0 }
    }
    fn mul(self, o: C64) -> C64 {
        C64::new(
            self.re * o.re - self.im * o.im,
            self.re * o.im + self.im * o.re,
        )
    }
    fn scale(self, s: f64) -> C64 {
        C64::new(self.re * s, self.im * s)
    }
    fn add(self, o: C64) -> C64 {
        C64::new(self.re + o.re, self.im + o.im)
    }
    fn sub(self, o: C64) -> C64 {
        C64::new(self.re - o.re, self.im - o.im)
    }
    fn inv(self) -> C64 {
        let d = self.re * self.re + self.im * self.im;
        C64::new(self.re / d, -self.im / d)
    }
    fn div(self, o: C64) -> C64 {
        self.mul(o.inv())
    }
    fn abs(self) -> f64 {
        self.re.hypot(self.im)
    }
    fn exp(self) -> C64 {
        let m = self.re.exp();
        C64::new(m * self.im.cos(), m * self.im.sin())
    }
}

/// Finds the string mode nearest a guess: nonlinear inverse iteration (Ruhe) on the
/// quadratic eigenproblem `(z^2 D - z P + C) phi = 0` of the two-step scheme, where
/// `u^n = z^n phi`. Every matrix is pentadiagonal, so each step is one banded solve.
struct Eig {
    g: Grid,
    s0: f64,
    s1: f64,
    kk: Vec<f64>,
    rr: Vec<f64>,
    band: Vec<[C64; 5]>,
    x: Vec<C64>,
    y: Vec<C64>,
    v: Vec<f64>,
}

impl Eig {
    fn new(g: Grid, s0: f64, s1: f64) -> Self {
        let m = g.n - 1;
        Self {
            g,
            s0,
            s1,
            kk: vec![0.0; g.n + 1],
            rr: vec![0.0; g.n + 1],
            band: vec![[C64::ZERO; 5]; m],
            x: vec![C64::ZERO; m],
            y: vec![C64::ZERO; m],
            v: vec![0.0; m],
        }
    }

    /// Set the contact profile (finger at `xf`, or none).
    fn set_finger(&mut self, xf: Option<f64>) {
        let g = self.g;
        let shapes = [Shape {
            x: xf.unwrap_or(-1.0),
            k: if xf.is_some() { FINGER_K } else { 0.0 },
            r: xf.map_or(0.0, finger_r_at),
        }];
        let strip_s = StripShape {
            edge: xf.map_or(-1.0, |x| x - g.width),
            weight: if xf.is_some() { 1.0 } else { 0.0 },
        };
        fill_profile(&g, &shapes, strip_s, 1, g.n - 1, &mut self.kk, &mut self.rr);
    }

    /// Start vector: half-sine on `(a, L)`.
    fn start_vector(&mut self, a: f64) {
        let g = self.g;
        let a = a.max(0.0);
        for i in 0..g.n - 1 {
            let x = (i + 1) as f64 * g.h;
            let s = if x > a {
                (std::f64::consts::PI * (x - a) / (LENGTH_M - a)).sin()
            } else {
                0.0
            };
            self.v[i] = s;
        }
        self.renorm_from_v_real();
    }

    /// x = v / (v.v).
    fn renorm_from_v_real(&mut self) {
        let vv: f64 = self.v.iter().map(|a| a * a).sum();
        for (x, &v) in self.x.iter_mut().zip(&self.v) {
            *x = C64::re(v / vv);
        }
    }

    /// Use the real part of the current vector as the new normalisation vector.
    fn retarget_v(&mut self) {
        let mut nrm = 0.0;
        for (v, x) in self.v.iter_mut().zip(&self.x) {
            *v = x.re;
            nrm += x.re * x.re;
        }
        let nrm = nrm.sqrt().max(1e-300);
        self.v.iter_mut().for_each(|v| *v /= nrm);
        let s = self
            .v
            .iter()
            .zip(&self.x)
            .fold(C64::ZERO, |acc, (&v, &x)| acc.add(x.scale(v)));
        let si = s.inv();
        self.x.iter_mut().for_each(|x| *x = x.mul(si));
    }

    /// Iterate from `z`; returns the converged eigenvalue.
    fn iterate(&mut self, mut z: C64, max_iter: usize) -> Option<C64> {
        let g = self.g;
        let m = g.n - 1;
        let (k, h) = (g.k, g.h);
        let h2 = h * h;
        let h4 = h2 * h2;
        let k2 = k * k;
        let cc = k2 * g.c * g.c + 2.0 * self.s1 * k;
        let kap = k2 * g.kappa * g.kappa;
        let p1 = cc / h2 + 4.0 * kap / h4;
        let p2 = -kap / h4;
        let coff = 2.0 * self.s1 * k / h2;
        let ck = k2 / (2.0 * g.rho_a);
        let cr = k / (2.0 * g.rho_a);
        for _ in 0..max_iter {
            let z2 = z.mul(z);
            // Build Q(z) (band) and r = Q'(z) x.
            for i in 0..m {
                let l = i + 1;
                let a = self.kk[l] * ck;
                let b = self.rr[l] * cr;
                let dd = 1.0 + self.s0 * k + a + b;
                let cd = 1.0 - self.s0 * k + a - b - 4.0 * self.s1 * k / h2;
                let d4 = if i == 0 || i == m - 1 { 5.0 } else { 6.0 };
                let pd = 2.0 - 2.0 * cc / h2 - kap * d4 / h4;
                let qd = z2.scale(dd).sub(z.scale(pd)).add(C64::re(cd));
                let q1 = z.scale(-p1).add(C64::re(coff));
                let q2 = z.scale(-p2);
                self.band[i] = [q2, q1, qd, q1, q2];
                let dq = z.scale(2.0 * dd).sub(C64::re(pd));
                let mut r = self.x[i].mul(dq);
                let mut nb1 = C64::ZERO;
                if i >= 1 {
                    nb1 = nb1.add(self.x[i - 1]);
                }
                if i + 1 < m {
                    nb1 = nb1.add(self.x[i + 1]);
                }
                let mut nb2 = C64::ZERO;
                if i >= 2 {
                    nb2 = nb2.add(self.x[i - 2]);
                }
                if i + 2 < m {
                    nb2 = nb2.add(self.x[i + 2]);
                }
                r = r.add(nb1.scale(-p1)).add(nb2.scale(-p2));
                self.y[i] = r;
            }
            // Zero the band entries that fall outside the matrix.
            self.band[0][0] = C64::ZERO;
            self.band[0][1] = C64::ZERO;
            if m > 1 {
                self.band[1][0] = C64::ZERO;
                self.band[m - 1][3] = C64::ZERO;
                self.band[m - 2][4] = C64::ZERO;
            }
            self.band[m - 1][4] = C64::ZERO;
            if !band_solve(&mut self.band, &mut self.y) {
                return None;
            }
            let s = self
                .v
                .iter()
                .zip(&self.y)
                .fold(C64::ZERO, |acc, (&v, &y)| acc.add(y.scale(v)));
            if s.abs() == 0.0 || !s.re.is_finite() || !s.im.is_finite() {
                return None;
            }
            let dz = s.inv();
            z = z.sub(dz);
            let si = s.inv();
            for (x, y) in self.x.iter_mut().zip(&self.y) {
                *x = y.mul(si);
            }
            if dz.abs() < 1e-13 {
                return Some(z);
            }
        }
        Some(z)
    }

    fn freq(&self, z: C64) -> f64 {
        z.im.atan2(z.re) / (std::f64::consts::TAU * self.g.k)
    }
}

/// Solve a pentadiagonal system in place (no pivoting; the matrix is a shifted string
/// operator, far from singular except at the eigenvalue being sought).
fn band_solve(a: &mut [[C64; 5]], b: &mut [C64]) -> bool {
    let m = b.len();
    for i in 0..m {
        let p = a[i][2];
        if p.abs() < 1e-300 {
            return false;
        }
        let pi = p.inv();
        for r in 1..=2 {
            if i + r >= m {
                break;
            }
            let f = a[i + r][2 - r].mul(pi);
            if f == C64::ZERO {
                continue;
            }
            for c in 0..=2 {
                let t = a[i][2 + c];
                a[i + r][2 - r + c] = a[i + r][2 - r + c].sub(f.mul(t));
            }
            b[i + r] = b[i + r].sub(f.mul(b[i]));
        }
    }
    for i in (0..m).rev() {
        let mut s = b[i];
        if i + 1 < m {
            s = s.sub(a[i][3].mul(b[i + 1]));
        }
        if i + 2 < m {
            s = s.sub(a[i][4].mul(b[i + 2]));
        }
        b[i] = s.div(a[i][2]);
    }
    true
}

/// Everything `prepare` computes for one (sample rate, open pitch): the tuned grid and the
/// pitch-vs-finger-position table.
#[derive(Debug)]
pub struct Calib {
    pub grid: Grid,
    /// Loss coefficients at the default decay/brightness, used for the table.
    pub s0: f64,
    pub s1: f64,
    /// Finger centre positions (m from the nut), ascending.
    pub xs: Vec<f64>,
    /// log2 of the fundamental with the finger at `xs[i]`, ascending.
    pub lfs: Vec<f64>,
    /// log2 of the open string's fundamental (= log2(open_hz) after tuning).
    pub lf_open: f64,
}

impl Calib {
    /// Finger centre for a fully-stopped pitch `semis` above the open string.
    pub fn x_of_semis(&self, semis: f64) -> f64 {
        let lf = self.lf_open + semis / 12.0;
        let t = &self.lfs;
        let n = t.len();
        if lf <= t[0] {
            return self.xs[0];
        }
        if lf >= t[n - 1] {
            return self.xs[n - 1];
        }
        let i = t.partition_point(|&v| v <= lf).clamp(1, n - 1);
        let (a, b) = (t[i - 1], t[i]);
        let s = if b > a { (lf - a) / (b - a) } else { 0.0 };
        self.xs[i - 1] + (self.xs[i] - self.xs[i - 1]) * s
    }
}

fn string_index(open_hz: f64) -> usize {
    let mut best = 0;
    for (i, &f) in OPEN_HZ.iter().enumerate() {
        if (f.ln() - open_hz.ln()).abs() < (OPEN_HZ[best].ln() - open_hz.ln()).abs() {
            best = i;
        }
    }
    best
}

fn build_calib(fs: f64, open_hz: f64) -> Calib {
    let si = string_index(open_hz);
    let [t1, t2] = OPEN_T60[si];
    // Continuum first mode = open_hz, then correct for the grid.
    let mut c = 2.0 * LENGTH_M * open_hz / (1.0 + STIFFNESS_B).sqrt();
    let mut n = (LENGTH_M / (Grid::h_min(fs, c) * GRID_MARGIN)).floor() as usize;
    n = n.max(8);
    let lf_target = open_hz.log2();
    for _ in 0..4 {
        let grid = Grid::new(fs, c, n);
        let sig = grid.sigmas(open_hz, t1, t2);
        let mut e = Eig::new(grid, sig.0, sig.1);
        e.set_finger(None);
        e.start_vector(0.0);
        let z0 = C64::new(-sig.0 * grid.k, std::f64::consts::TAU * open_hz * grid.k).exp();
        let f = e.iterate(z0, 60).map_or(open_hz, |z| e.freq(z));
        c *= open_hz / f;
        if grid.h < Grid::h_min(fs, c) {
            n -= 1;
        }
    }
    let grid = Grid::new(fs, c, n);
    let sig = grid.sigmas(open_hz, t1, t2);

    // Pitch vs finger position, from the bump fully off the nut end to past MAX_SEMIS.
    let x_end = LENGTH_M * (1.0 - (-(MAX_SEMIS + 0.5) / 12.0f64).exp2());
    let dx = 0.25 * grid.h;
    let x0 = -0.5 * grid.width;
    let count = ((x_end - x0) / dx).ceil() as usize + 1;
    let mut xs = Vec::with_capacity(count);
    let mut lfs = Vec::with_capacity(count);
    let mut e = Eig::new(grid, sig.0, sig.1);
    let mut z: Option<C64> = None;
    for j in 0..count {
        let xf = x0 + j as f64 * dx;
        e.set_finger(Some(xf));
        let guess = open_hz * LENGTH_M / (LENGTH_M - xf.max(0.0));
        let mut found = None;
        if let Some(zp) = z {
            e.retarget_v();
            if let Some(zz) = e.iterate(zp, 40) {
                let f = e.freq(zz);
                if (1200.0 * (f / guess).log2()).abs() < 100.0 {
                    found = Some(zz);
                }
            }
        }
        if found.is_none() {
            e.start_vector(xf + 0.5 * grid.width);
            let z0 = C64::new(-sig.0 * grid.k, std::f64::consts::TAU * guess * grid.k).exp();
            found = e.iterate(z0, 80);
        }
        let zz = found.unwrap_or(C64::new(0.0, std::f64::consts::TAU * guess * grid.k));
        z = Some(zz);
        let f = e.freq(zz);
        xs.push(xf);
        lfs.push(f.log2());
    }
    // Monotone (pitch rises as the finger moves toward the bridge).
    for j in 1..lfs.len() {
        if lfs[j] <= lfs[j - 1] {
            lfs[j] = lfs[j - 1] + 1e-12;
        }
    }
    Calib {
        grid,
        s0: sig.0,
        s1: sig.1,
        xs,
        lfs,
        lf_open: lf_target,
    }
}

type CacheEntry = (u64, u64, Arc<Calib>);

/// Calibration for (`fs`, `open_hz`), computed once per process and shared.
pub fn calibration(fs: f64, open_hz: f64) -> Arc<Calib> {
    static CACHE: OnceLock<Mutex<Vec<CacheEntry>>> = OnceLock::new();
    let cache = CACHE.get_or_init(|| Mutex::new(Vec::new()));
    let key = (fs.to_bits(), open_hz.to_bits());
    if let Ok(c) = cache.lock()
        && let Some(e) = c.iter().find(|e| (e.0, e.1) == key)
    {
        return e.2.clone();
    }
    let cal = Arc::new(build_calib(fs, open_hz));
    if let Ok(mut c) = cache.lock() {
        if let Some(e) = c.iter().find(|e| (e.0, e.1) == key) {
            return e.2.clone();
        }
        c.push((key.0, key.1, cal.clone()));
    }
    cal
}

// ---------------------------------------------------------------------------------------
// Runtime.

/// One left-hand contact.
#[derive(Clone, Copy, Debug, Default)]
struct Contact {
    /// The finger is pressing (false while it leaves and after).
    on: bool,
    semis: f64,
    glide_from: f64,
    glide_to: f64,
    glide_i: u32,
    glide_n: u32,
    x: f64,
    /// Contact envelope 0..1 and its per-sample slew.
    env: f64,
    env_step: f64,
    pressure: f64,
    pressure_to: f64,
    pressure_step: f64,
}

impl Contact {
    fn active(&self) -> bool {
        self.on || self.env > 0.0
    }

    fn shape(&self) -> Shape {
        if !self.active() {
            return Shape::default();
        }
        Shape {
            x: self.x,
            k: FINGER_K * self.env * k_scale(self.pressure),
            r: finger_r_at(self.x) * self.env,
        }
    }
}

/// Stiffness scale for a pressure 0..1: full at and above the ghost threshold.
fn k_scale(p: f64) -> f64 {
    if p >= GHOST_PRESSURE {
        1.0
    } else {
        let q = p / GHOST_PRESSURE;
        q * q
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
enum ForceKind {
    /// Load over `n_up` samples, let go over `n_down`.
    Pluck,
    /// Raised-cosine pulse over `n_up` samples with area `amp` (N s).
    Pulse,
}

/// A force on a few grid points (the plucking finger, a hammer-on, a pull-off).
#[derive(Clone, Copy, Debug)]
struct Force {
    active: bool,
    kind: ForceKind,
    t: u32,
    n_up: u32,
    n_down: u32,
    amp: f64,
    lo: usize,
    cnt: usize,
    /// Per-point weights, sum(h * w) = 1 (force density per newton).
    w: [f64; MAX_FORCE_PTS],
}

impl Default for Force {
    fn default() -> Self {
        Self {
            active: false,
            kind: ForceKind::Pulse,
            t: 0,
            n_up: 1,
            n_down: 1,
            amp: 0.0,
            lo: 1,
            cnt: 0,
            w: [0.0; MAX_FORCE_PTS],
        }
    }
}

impl Force {
    fn place(&mut self, g: &Grid, centre: f64, width: f64) {
        let width = width.min((MAX_FORCE_PTS - 1) as f64 * g.h);
        let (lo, hi) = g.span(centre - 0.5 * width, centre + 0.5 * width);
        let mut total = 0.0;
        self.cnt = 0;
        if hi >= lo {
            self.lo = lo;
            for l in lo..=hi {
                let b = bump(l as f64 * g.h, centre, width);
                self.w[l - lo] = b;
                total += b;
            }
            self.cnt = hi - lo + 1;
        }
        if total <= 0.0 {
            // Narrower than a cell: the nearest point takes it all.
            let l = ((centre / g.h).round() as usize).clamp(1, g.n - 1);
            self.lo = l;
            self.cnt = 1;
            self.w[0] = 1.0;
            total = 1.0;
        }
        let s = 1.0 / (total * g.h);
        self.w[..self.cnt].iter_mut().for_each(|w| *w *= s);
    }

    /// Force in newtons at the current sample, then advance.
    fn next(&mut self, fs: f64) -> f64 {
        if !self.active {
            return 0.0;
        }
        let t = self.t as f64;
        let v = match self.kind {
            ForceKind::Pluck => {
                let (u, d) = (self.n_up as f64, self.n_down as f64);
                if t < u {
                    self.amp * 0.5 * (1.0 - (std::f64::consts::PI * t / u).cos())
                } else if t < u + d {
                    self.amp * 0.5 * (1.0 + (std::f64::consts::PI * (t - u) / d).cos())
                } else {
                    0.0
                }
            }
            ForceKind::Pulse => {
                let n = self.n_up as f64;
                if t < n {
                    let tau = n / fs;
                    self.amp / tau * (1.0 - (std::f64::consts::TAU * t / n).cos())
                } else {
                    0.0
                }
            }
        };
        self.t += 1;
        let end = match self.kind {
            ForceKind::Pluck => self.n_up + self.n_down,
            ForceKind::Pulse => self.n_up,
        };
        if self.t >= end {
            self.active = false;
        }
        v
    }
}

/// State of one transverse polarisation: displacement at three time levels and its second
/// spatial difference at two.
#[derive(Clone, Debug, Default)]
struct Pol {
    /// u^{n-1}, u^n, u^{n+1}
    u0: Vec<f64>,
    u1: Vec<f64>,
    u2: Vec<f64>,
    /// dxx u^{n-1}, dxx u^n
    w0: Vec<f64>,
    w1: Vec<f64>,
}

impl Pol {
    fn alloc(n: usize) -> Self {
        Self {
            u0: vec![0.0; n + 1],
            u1: vec![0.0; n + 1],
            u2: vec![0.0; n + 1],
            w0: vec![0.0; n + 1],
            w1: vec![0.0; n + 1],
        }
    }

    fn clear(&mut self) {
        for v in [
            &mut self.u0,
            &mut self.u1,
            &mut self.u2,
            &mut self.w0,
            &mut self.w1,
        ] {
            v.iter_mut().for_each(|x| *x = 0.0);
        }
    }

    /// One linear update into `u2`. `a` = [k^2 c^2, k^2 kappa^2 / h^2, 2 sigma1 k];
    /// `cmx`/`idn` are the per-point coefficients.
    #[inline]
    fn step(&mut self, n: usize, ih2: f64, a: [f64; 3], cmx: &[f64], idn: &[f64]) {
        let [a1, a2, a3] = a;
        let u0 = &self.u0[..=n];
        let u1 = &self.u1[..=n];
        let u2 = &mut self.u2[..=n];
        let w0 = &self.w0[..=n];
        let w1 = &mut self.w1[..=n];
        let cmx = &cmx[..=n];
        let idn = &idn[..=n];
        for l in 1..n {
            w1[l] = (u1[l + 1] - 2.0 * u1[l] + u1[l - 1]) * ih2;
        }
        for l in 1..n {
            let d4 = w1[l + 1] - 2.0 * w1[l] + w1[l - 1];
            u2[l] = (2.0 * u1[l] - cmx[l] * u0[l] + a1 * w1[l] - a2 * d4 + a3 * (w1[l] - w0[l]))
                * idn[l];
        }
    }

    fn rotate(&mut self) {
        std::mem::swap(&mut self.u0, &mut self.u1); // u0 = u^n, u1 = u^{n-1}
        std::mem::swap(&mut self.u1, &mut self.u2); // u1 = u^{n+1}, u2 = u^{n-1} (scratch)
        std::mem::swap(&mut self.w0, &mut self.w1);
    }
}

/// Discrete energy bookkeeping (tests): `H^{n+1/2} - H^{n-1/2} = W_K - k Q + k P`.
#[derive(Clone, Copy, Debug, Default)]
pub struct EnergyReport {
    /// Steps checked.
    pub steps: u64,
    /// Numerical energy after the last step, J.
    pub energy: f64,
    /// Largest energy seen, J.
    pub max_energy: f64,
    /// Smallest energy seen (must stay >= 0), J.
    pub min_energy: f64,
    /// Largest |balance residual| of one step, J.
    pub max_residual: f64,
    /// Total work by changing contact stiffness (finger landing, moving, pressing), J.
    pub contact_work: f64,
    /// Largest positive contact work in one step, J.
    pub max_step_contact_work: f64,
    /// Total energy dissipated, J.
    pub dissipated: f64,
    /// Total work by external forces (plucks, impulses), J.
    pub input: f64,
}

#[derive(Clone, Debug, Default)]
struct EnergyTrack {
    on: bool,
    kk_prev: Vec<f64>,
    h_prev: f64,
    have_prev: bool,
    rep: EnergyReport,
}

/// The finite-difference string.
#[derive(Debug, Default)]
pub struct Fd {
    fs: f64,
    open_hz: f64,
    string: usize,
    cal: Option<Arc<Calib>>,
    g: Option<Grid>,
    pol: Pol,

    // Contact coefficients: stiffness and damping per unit length, and the update's
    // per-point coefficients derived from them and s0.
    kk: Vec<f64>,
    rr: Vec<f64>,
    cmx: Vec<f64>,
    idn: Vec<f64>,
    /// Force density this sample (N/m), only on force points.
    fbuf: Vec<f64>,
    contacts: [Contact; CONTACTS],
    shapes: [Shape; CONTACTS],
    slot: [usize; FINGERS],
    strip_s: StripShape,
    strip_edge_to: f64,

    // Losses.
    decay_scale: f64,
    bright_scale: f64,
    s0_base: f64,
    s1: f64,
    s0: f64,
    s0_used: f64,
    s0_count: u32,
    damp_from: f64,
    damp_to: f64,
    damp_i: u32,
    damp_n: u32,
    damp_k: f64,
    lifting: bool,
    muted: bool,

    pluck: Force,
    tap: Force,
    pull: Force,

    silent: bool,
    quiet_count: u32,
    tick_count: u32,
    full_rebuild: bool,
    energy: EnergyTrack,
}

impl Fd {
    pub fn new() -> Self {
        Self {
            decay_scale: 1.0,
            bright_scale: 1.0,
            silent: true,
            slot: std::array::from_fn(|i| i),
            ..Default::default()
        }
    }

    /// The grid in use (after `prepare`).
    pub fn grid(&self) -> Option<Grid> {
        self.g
    }

    /// The calibration in use (after `prepare`).
    pub fn calib(&self) -> Option<&Calib> {
        self.cal.as_deref()
    }

    /// Nominal fundamental of the current sounding contact, Hz.
    pub fn f0(&self) -> f64 {
        self.open_hz * (self.stop_semis() / 12.0).exp2()
    }

    /// Whether the string is at rest and being skipped.
    pub fn is_silent(&self) -> bool {
        self.silent && !self.pluck.active && !self.tap.active && !self.pull.active
    }

    /// Current total uniform loss coefficient s0, 1/s.
    pub fn sigma0(&self) -> f64 {
        self.s0
    }

    /// Largest |u| on the string now, metres.
    pub fn max_displacement(&self) -> f64 {
        self.pol.u1.iter().fold(0.0, |m, v| m.max(v.abs()))
    }

    /// Turn per-step energy bookkeeping on (tests; costs a few passes per sample).
    pub fn track_energy(&mut self, on: bool) {
        self.energy.on = on;
        self.energy.have_prev = false;
        self.energy.rep = EnergyReport {
            min_energy: f64::INFINITY,
            ..Default::default()
        };
        if let Some(g) = self.g {
            self.energy.kk_prev.resize(g.n + 1, 0.0);
            self.energy.kk_prev.copy_from_slice(&self.kk);
        }
    }

    pub fn energy_report(&self) -> EnergyReport {
        self.energy.rep
    }

    /// Index of the stopping contact: the pressing one nearest the bridge, else the leaving
    /// one nearest the bridge.
    fn stopping(&self) -> Option<usize> {
        let mut best: Option<usize> = None;
        for pass in 0..2 {
            for (i, c) in self.contacts.iter().enumerate() {
                let ok = if pass == 0 {
                    c.on
                } else {
                    !c.on && c.env > 0.0
                };
                if ok && best.is_none_or(|b| c.semis > self.contacts[b].semis) {
                    best = Some(i);
                }
            }
            if best.is_some() {
                return best;
            }
        }
        best
    }

    fn stop_semis(&self) -> f64 {
        self.stopping()
            .filter(|&i| self.contacts[i].on)
            .map_or(0.0, |i| self.contacts[i].semis)
    }

    fn x_of(&self, semis: f64) -> f64 {
        self.cal.as_ref().map_or(0.0, |c| c.x_of_semis(semis))
    }

    fn update_losses(&mut self) {
        let Some(g) = self.g else { return };
        let [t1, t2] = OPEN_T60[self.string];
        let (s0, s1) = g.sigmas(
            self.open_hz,
            t1 * self.decay_scale,
            t2 * self.decay_scale.min(1.0) * self.bright_scale,
        );
        self.s0_base = s0;
        self.s1 = s1;
    }

    fn stop_extra_db_s(&self, semis: f64) -> f64 {
        table_at(&STOP_EXTRA_DB_S[self.string], semis) / self.decay_scale
    }

    fn damp_target_now(&self) -> f64 {
        if self.damp_n == 0 || self.damp_i >= self.damp_n {
            self.damp_to
        } else {
            let s = self.damp_i as f64 / self.damp_n as f64;
            self.damp_from + (self.damp_to - self.damp_from) * s
        }
    }

    fn set_damp_target(&mut self, rate: f64, time_s: f64) {
        self.damp_from = self.damp_target_now();
        self.damp_to = rate;
        self.damp_n = (time_s.max(0.0) * self.fs).round() as u32;
        self.damp_i = 0;
    }

    fn free_contact(&self) -> usize {
        let used = |i: usize| self.slot.contains(&i);
        if let Some(i) = (0..CONTACTS).find(|&i| !self.contacts[i].active() && !used(i)) {
            return i;
        }
        // All busy: take the leaving one closest to gone.
        (0..CONTACTS)
            .filter(|&i| !self.contacts[i].on && !used(i))
            .min_by(|&a, &b| {
                self.contacts[a]
                    .env
                    .partial_cmp(&self.contacts[b].env)
                    .unwrap_or(std::cmp::Ordering::Equal)
            })
            .unwrap_or(0)
    }

    fn sounding_length(&self) -> f64 {
        LENGTH_M * (-self.stop_semis() / 12.0).exp2()
    }

    fn start_pulse(&mut self, which: u8, centre: f64, width: f64, impulse: f64, dur_s: f64) {
        let Some(g) = self.g else { return };
        let f = if which == 0 {
            &mut self.tap
        } else {
            &mut self.pull
        };
        f.place(&g, centre, width);
        f.kind = ForceKind::Pulse;
        f.amp = impulse;
        f.n_up = ((dur_s * self.fs).round() as u32).max(2);
        f.n_down = 0;
        f.t = 0;
        f.active = true;
        self.silent = false;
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
        let Some(g) = self.g else { return };
        let fin = |v: f32, d: f32| if v.is_finite() { v as f64 } else { d as f64 };
        let imp = (fin(impulse[0], 0.0)).hypot(fin(impulse[1], 0.0));
        let imp = imp.min(MAX_IMPULSE);
        let press_s = fin(pressure_s, 0.005).clamp(MIN_PRESS_S, 2.0);
        let ci = self.slot[f];
        match target {
            FingerTarget::Contact { semis, pressure } => {
                let semis = fin(semis, 0.0).clamp(0.0, MAX_SEMIS);
                let pressure = fin(pressure, 1.0).clamp(0.0, 1.0);
                if self.contacts[ci].on {
                    let c = &mut self.contacts[ci];
                    let from = c.semis;
                    if (semis - c.glide_to).abs() > 1e-9 || (c.glide_n == 0 && semis != from) {
                        let dx = (self.x_of(semis) - self.x_of(from)).abs();
                        let min_t = GLIDE_PEAK_SPEED * dx / MAX_FINGER_SPEED;
                        let t = fin(travel_s, 0.0).clamp(0.0, 10.0).max(min_t);
                        let c = &mut self.contacts[ci];
                        c.glide_from = from;
                        c.glide_to = semis;
                        c.glide_i = 0;
                        c.glide_n = ((t * self.fs).round() as u32).max(1);
                    }
                    let c = &mut self.contacts[ci];
                    c.pressure_to = pressure;
                    c.pressure_step = 1.0 / (press_s * self.fs);
                } else {
                    // Landing. A contact still leaving stays where it is.
                    let ci = if self.contacts[ci].env > 0.0 {
                        let n = self.free_contact();
                        self.slot[f] = n;
                        n
                    } else {
                        ci
                    };
                    let x = self.x_of(semis);
                    let c = &mut self.contacts[ci];
                    let was_active = c.env > 0.0;
                    c.on = true;
                    c.semis = semis;
                    c.glide_n = 0;
                    c.glide_to = semis;
                    c.x = x;
                    if !was_active {
                        c.env = 0.0;
                        c.pressure = pressure;
                    }
                    c.env_step = 1.0 / (LAND_S * self.fs);
                    c.pressure_to = pressure;
                    c.pressure_step = 1.0 / (press_s * self.fs);
                    if imp > 0.0 {
                        // The finger hits the string just on the bridge side of where it stops.
                        self.start_pulse(
                            0,
                            x + 0.75 * g.width,
                            g.width,
                            imp * IMPULSE_NS,
                            IMPULSE_S,
                        );
                    }
                }
            }
            FingerTarget::Released => {
                let c = &mut self.contacts[ci];
                if c.on {
                    c.on = false;
                    c.glide_n = 0;
                    c.env_step = 1.0 / (press_s * self.fs);
                    let x = c.x;
                    if imp > 0.0 {
                        // The finger drags the string sideways as it lets go.
                        self.start_pulse(
                            1,
                            x + 0.5 * g.width,
                            g.width,
                            imp * IMPULSE_NS,
                            press_s.max(IMPULSE_S),
                        );
                    }
                }
            }
        }
    }

    /// Advance contacts and losses by one sample; rebuild the coefficients that changed.
    fn control(&mut self) {
        let Some(g) = self.g else { return };
        let mut lo = usize::MAX;
        let mut hi = 0usize;
        let mut widen = |r: (usize, usize)| {
            if r.1 >= r.0 {
                lo = lo.min(r.0);
                hi = hi.max(r.1);
            }
        };
        // Contacts.
        for i in 0..CONTACTS {
            let c = self.contacts[i];
            if !c.active() {
                continue;
            }
            let mut c2 = c;
            if c2.glide_n > 0 {
                c2.glide_i += 1;
                let s = (c2.glide_i as f64 / c2.glide_n as f64).min(1.0);
                let sh = glide_progress(s);
                c2.semis = c2.glide_from + (c2.glide_to - c2.glide_from) * sh;
                if c2.glide_i >= c2.glide_n {
                    c2.semis = c2.glide_to;
                    c2.glide_n = 0;
                }
                c2.x = self.x_of(c2.semis);
            }
            let env_to = if c2.on { 1.0 } else { 0.0 };
            if c2.env != env_to {
                if c2.env < env_to {
                    c2.env = (c2.env + c2.env_step).min(env_to);
                } else {
                    c2.env = (c2.env - c2.env_step).max(env_to);
                }
            }
            if c2.pressure != c2.pressure_to {
                if c2.pressure < c2.pressure_to {
                    c2.pressure = (c2.pressure + c2.pressure_step).min(c2.pressure_to);
                } else {
                    c2.pressure = (c2.pressure - c2.pressure_step).max(c2.pressure_to);
                }
            }
            self.contacts[i] = c2;
            let shape = c2.shape();
            if shape != self.shapes[i] {
                widen(shape_span(&g, &self.shapes[i]));
                widen(shape_span(&g, &shape));
                self.shapes[i] = shape;
            }
        }
        // Nut-side strip follows the stopping finger.
        let stop = self.stopping();
        let w_to = self
            .contacts
            .iter()
            .filter(|c| c.on)
            .map(|c| c.env)
            .fold(stop.map_or(0.0, |i| self.contacts[i].env), f64::max);
        if let Some(i) = stop {
            self.strip_edge_to = self.contacts[i].x - g.width;
        }
        let mut st = self.strip_s;
        st.weight = w_to;
        if st.weight <= 1e-9 || self.strip_s.weight <= 1e-9 {
            st.edge = self.strip_edge_to;
        } else {
            let step = MUTE_EDGE_SPEED / self.fs;
            let d = self.strip_edge_to - st.edge;
            st.edge += d.clamp(-step, step);
        }
        if st != self.strip_s {
            if st.weight != self.strip_s.weight {
                widen(strip_extent(&g, &self.strip_s));
                widen(strip_extent(&g, &st));
            } else {
                widen(strip_span(&g, &self.strip_s));
                widen(strip_span(&g, &st));
            }
            self.strip_s = st;
        }
        if hi >= lo {
            fill_profile(
                &g,
                &self.shapes,
                self.strip_s,
                lo,
                hi,
                &mut self.kk,
                &mut self.rr,
            );
        }

        // Uniform losses.
        if self.damp_n > 0 && self.damp_i < self.damp_n {
            self.damp_i += 1;
        }
        let mut extra_db = self.damp_target_now();
        if let Some(i) = stop {
            let c = &self.contacts[i];
            extra_db += c.env * self.stop_extra_db_s(c.semis);
            if c.pressure < GHOST_PRESSURE {
                extra_db += c.env * GHOST_RATE_DB_S * (2.0 - c.pressure / GHOST_PRESSURE);
            }
        }
        let target = self.s0_base + extra_db / DB_PER_NEPER;
        self.s0 += (target - self.s0) * self.damp_k;
        if (target - self.s0).abs() <= 1e-9 * (1.0 + target) {
            self.s0 = target;
        }
        // A change of the uniform loss rebuilds every point (one division each), so it is
        // applied every S0_EVERY samples (or once it settles), not every sample. The energy
        // balance uses the s0 actually applied, so it stays exact.
        self.s0_count = self.s0_count.wrapping_add(1);
        let s0_due = self.s0_count.is_multiple_of(S0_EVERY) || self.s0 == target;
        if (self.s0 != self.s0_used && s0_due) || self.full_rebuild {
            self.s0_used = self.s0;
            self.full_rebuild = false;
            lo = 1;
            hi = g.n - 1;
        }
        if hi >= lo {
            let ck = g.k * g.k / (2.0 * g.rho_a);
            let cr = g.k / (2.0 * g.rho_a);
            let sk = self.s0_used * g.k;
            for l in lo..=hi {
                let a = self.kk[l] * ck;
                let b = self.rr[l] * cr;
                self.cmx[l] = 1.0 - sk + a - b;
                self.idn[l] = 1.0 / (1.0 + sk + a + b);
            }
        }
    }

    /// One sample of the string. Returns the bridge force, newtons.
    fn step(&mut self) -> f64 {
        let Some(g) = self.g else { return 0.0 };
        self.control();
        let forcing = self.pluck.active || self.tap.active || self.pull.active;
        if self.silent && !forcing {
            if self.energy.on {
                self.energy.kk_prev.copy_from_slice(&self.kk);
            }
            return 0.0;
        }
        self.silent = false;
        let n = g.n;
        let k2 = g.k * g.k;
        let ih2 = 1.0 / (g.h * g.h);
        let a1 = k2 * g.c * g.c;
        let a2 = k2 * g.kappa * g.kappa * ih2;
        let a3 = 2.0 * self.s1 * g.k;
        self.pol.step(n, ih2, [a1, a2, a3], &self.cmx, &self.idn);

        // External forces (implicit-free: added to the explicit right-hand side).
        let fk = k2 / g.rho_a;
        let fs = self.fs;
        let track = self.energy.on;
        for f in [&mut self.pluck, &mut self.tap, &mut self.pull] {
            if !f.active {
                continue;
            }
            let v = f.next(fs);
            for j in 0..f.cnt {
                let l = f.lo + j;
                let d = v * f.w[j];
                self.pol.u2[l] += fk * d * self.idn[l];
                if track {
                    self.fbuf[l] += d;
                }
            }
        }

        let u2 = &self.pol.u2;
        let wb = (u2[n - 2] - 2.0 * u2[n - 1]) * ih2;
        let ei = g.rho_a * g.kappa * g.kappa;
        let out = (TENSION_N * u2[n - 1] - ei * wb) / g.h;

        if track {
            self.account_energy(&g);
        }
        self.pol.rotate();

        self.tick_count = self.tick_count.wrapping_add(1);
        if self.tick_count.is_multiple_of(SILENT_CHECK) {
            let m = self.pol.u1.iter().fold(0.0f64, |m, v| m.max(v.abs()));
            let m = m.max(self.pol.u0.iter().fold(0.0f64, |m, v| m.max(v.abs())));
            if !m.is_finite() {
                // Never expected; keep the core bounded if it happens.
                self.pol.clear();
                self.silent = true;
            } else if m < SILENT_U && !(self.pluck.active || self.tap.active || self.pull.active) {
                self.quiet_count += 1;
                if self.quiet_count >= 4 {
                    self.pol.clear();
                    self.silent = true;
                    self.quiet_count = 0;
                }
            } else {
                self.quiet_count = 0;
            }
        }
        out
    }

    /// Energy balance for the step just computed (`u2` = u^{n+1}, `u1` = u^n, `u0` = u^{n-1}).
    fn account_energy(&mut self, g: &Grid) {
        let n = g.n;
        let (h, k) = (g.h, g.k);
        let ra = g.rho_a;
        let ei = ra * g.kappa * g.kappa;
        let ih2 = 1.0 / (h * h);
        let p = &self.pol;
        let (u0, u1, u2) = (&p.u0, &p.u1, &p.u2);
        let wv = |u: &[f64], l: usize| (u[l + 1] - 2.0 * u[l] + u[l - 1]) * ih2;
        let mut kin = 0.0;
        let mut pot_t = 0.0;
        let mut pot_b = 0.0;
        let mut s_term = 0.0;
        let mut pot_k = 0.0;
        let mut q = 0.0;
        let mut q1 = 0.0;
        let mut pin = 0.0;
        let mut wk = 0.0;
        for l in 0..n {
            let a = (u2[l + 1] - u2[l]) / h;
            let b = (u1[l + 1] - u1[l]) / h;
            pot_t += a * b;
            let vp = ((u2[l + 1] - u1[l + 1]) - (u2[l] - u1[l])) / (k * h);
            s_term += vp * vp;
            let dc = ((u2[l + 1] - u0[l + 1]) - (u2[l] - u0[l])) / (2.0 * k * h);
            q1 += dc * dc;
        }
        for l in 1..n {
            let v = (u2[l] - u1[l]) / k;
            kin += v * v;
            pot_b += wv(u2, l) * wv(u1, l);
            pot_k += self.kk[l] * (u2[l] * u2[l] + u1[l] * u1[l]);
            let dc = (u2[l] - u0[l]) / (2.0 * k);
            q += (2.0 * self.s0_used * ra + self.rr[l]) * dc * dc;
            pin += self.fbuf[l] * dc;
            wk += (self.kk[l] - self.energy.kk_prev[l]) * (u1[l] * u1[l] + u0[l] * u0[l]);
        }
        let hn = 0.5 * ra * h * kin + 0.5 * TENSION_N * h * pot_t + 0.5 * ei * h * pot_b
            - 0.5 * self.s1 * ra * h * k * s_term
            + 0.25 * h * pot_k;
        let dq = k * h * (q + 2.0 * self.s1 * ra * q1);
        let dp = k * h * pin;
        let dw = 0.25 * h * wk;
        let e = &mut self.energy;
        if e.have_prev {
            let res = hn - e.h_prev - (dw - dq + dp);
            e.rep.max_residual = e.rep.max_residual.max(res.abs());
        }
        e.have_prev = true;
        e.h_prev = hn;
        e.rep.steps += 1;
        e.rep.energy = hn;
        e.rep.max_energy = e.rep.max_energy.max(hn);
        e.rep.min_energy = e.rep.min_energy.min(hn);
        e.rep.contact_work += dw;
        e.rep.max_step_contact_work = e.rep.max_step_contact_work.max(dw);
        e.rep.dissipated += dq;
        e.rep.input += dp;
        e.kk_prev.copy_from_slice(&self.kk);
        self.fbuf.iter_mut().for_each(|x| *x = 0.0);
    }
}

impl Tunable for Fd {
    fn set_core_param(&mut self, p: CoreParam, value: f64) {
        if !value.is_finite() {
            return;
        }
        match p {
            CoreParam::Decay => self.decay_scale = (value / REF_DECAY_S).clamp(0.05, 8.0),
            CoreParam::Brightness => {
                self.bright_scale = (value / REF_BRIGHT_S).clamp(0.05, 8.0);
            }
        }
        self.update_losses();
    }
}

impl StringCore for Fd {
    fn prepare(&mut self, sample_rate: f64, open_hz: f64) {
        self.fs = sample_rate;
        self.open_hz = open_hz;
        self.string = string_index(open_hz);
        let cal = calibration(sample_rate, open_hz);
        let g = cal.grid;
        self.g = Some(g);
        self.cal = Some(cal);
        self.pol = Pol::alloc(g.n);
        self.kk = vec![0.0; g.n + 1];
        self.rr = vec![0.0; g.n + 1];
        self.cmx = vec![0.0; g.n + 1];
        self.idn = vec![0.0; g.n + 1];
        self.fbuf = vec![0.0; g.n + 1];
        self.energy.kk_prev = vec![0.0; g.n + 1];
        self.damp_k = 1.0 - (-1.0 / (DAMP_SMOOTH_S * sample_rate)).exp();
        self.update_losses();
        self.reset();
    }

    fn reset(&mut self) {
        self.pol.clear();
        self.contacts = [Contact::default(); CONTACTS];
        self.shapes = [Shape::default(); CONTACTS];
        self.slot = std::array::from_fn(|i| i);
        self.strip_s = StripShape::default();
        self.strip_edge_to = 0.0;
        self.kk.iter_mut().for_each(|x| *x = 0.0);
        self.rr.iter_mut().for_each(|x| *x = 0.0);
        self.fbuf.iter_mut().for_each(|x| *x = 0.0);
        self.damp_from = 0.0;
        self.damp_to = 0.0;
        self.damp_i = 0;
        self.damp_n = 0;
        self.lifting = false;
        self.muted = false;
        self.pluck = Force::default();
        self.tap = Force::default();
        self.pull = Force::default();
        self.silent = true;
        self.quiet_count = 0;
        // The update cadences restart too, so a render after `reset` matches a fresh one.
        self.s0_count = 0;
        self.tick_count = 0;
        self.s0 = self.s0_base;
        self.full_rebuild = true;
        if self.g.is_some() {
            self.control();
        }
        if self.energy.on {
            self.track_energy(true);
        }
    }

    fn gesture(&mut self, g: &Gesture) {
        if self.g.is_none() {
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
                force, pos, load_s, ..
            } => {
                let Some(grid) = self.g else { return };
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
                let load = if load_s.is_finite() {
                    (load_s as f64).clamp(MIN_LOAD_S, 0.1)
                } else {
                    0.003
                };
                if self.muted {
                    self.lifting = false;
                    self.muted = false;
                    self.set_damp_target(0.0, 0.0);
                }
                let ls = self.sounding_length();
                let centre = LENGTH_M - pos * ls;
                // Keep the finger on the sounding segment: off the bridge and clear of the
                // stopping finger's bump.
                let room = (pos * ls).min((1.0 - pos) * ls - grid.width).max(0.0);
                let width = PLUCK_WIDTH_M.min(2.0 * room);
                let gain_db = table_at(&PLUCK_GAIN_DB[self.string], self.stop_semis());
                let gain = 10f64.powf(gain_db / 20.0);
                let f = &mut self.pluck;
                f.place(&grid, centre, width);
                f.kind = ForceKind::Pluck;
                f.amp = PLUCK_MAX_N * force * gain;
                f.n_up = ((load * self.fs).round() as u32).max(1);
                f.n_down = ((PLUCK_RELEASE_S * self.fs).round() as u32).max(1);
                f.t = 0;
                f.active = force > 0.0;
                if f.active {
                    self.silent = false;
                }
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
                    // The right hand is stopping the string; only a pluck ends that.
                } else if amount > 0.0 {
                    self.lifting = true;
                    let rate = LIFT_RATE_DB_S * (self.f0() / LIFT_REF_HZ).powf(LIFT_RATE_EXP);
                    self.set_damp_target(amount * rate.min(LIFT_RATE_MAX_DB_S), t);
                } else if self.lifting {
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
            parallel: self.step() * OUT_GAIN,
            normal: 0.0,
        }
    }
}
