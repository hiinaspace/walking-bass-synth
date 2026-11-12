//! Round-1 body: a fixed bank of resonators so the bare string reads as a wooden double-bass
//! body rather than a guitar. Round 5 replaces the table with a fitted bank.
//!
//! Each mode is a TPT (topology-preserving transform, trapezoidal) state-variable bandpass in
//! `f64`, which stays accurate at 40-100 Hz where direct-form biquads in `f32` do not.

/// (frequency Hz, Q, gain) of each mode. Air (Helmholtz) mode near 65 Hz, main top mode near
/// 115 Hz, then a few broader plate modes. Values chosen by ear-plausibility, not fitted.
const MODES: [(f64, f64, f64); 9] = [
    (64.0, 4.0, 0.9),
    (114.0, 6.0, 0.8),
    (178.0, 6.0, 0.45),
    (265.0, 5.0, 0.4),
    (390.0, 5.0, 0.3),
    (560.0, 6.0, 0.25),
    (820.0, 5.0, 0.18),
    (1300.0, 4.0, 0.12),
    (2400.0, 3.0, 0.08),
];

/// Gain of the direct (string straight through) path inside the body.
const DIRECT: f64 = 0.5;
/// The direct path is gently low-passed: wood, not steel.
const DIRECT_LP_HZ: f64 = 2500.0;

/// Output tilt: two one-pole lowpasses on the body's output. A rough match to SWAM Double
/// Bass, the owner's reference: on his own playing its long-term spectrum is level to about
/// 130 Hz and then falls 6.5, 14, 23.5 and 36 dB in the octaves centred on 250 Hz, 500 Hz,
/// 1 kHz and 2 kHz relative to this synth without the tilt. Round 5 replaces it with a fit.
const TILT_HZ: [f64; 2] = [150.0, 300.0];

#[derive(Clone, Copy, Debug, Default)]
struct Svf {
    a1: f64,
    a2: f64,
    a3: f64,
    k: f64,
    ic1: f64,
    ic2: f64,
}

impl Svf {
    fn set(&mut self, fs: f64, f: f64, q: f64) {
        let g = (std::f64::consts::PI * f.min(0.45 * fs) / fs).tan();
        self.k = 1.0 / q;
        self.a1 = 1.0 / (1.0 + g * (g + self.k));
        self.a2 = g * self.a1;
        self.a3 = g * self.a2;
    }

    /// Unity-peak bandpass.
    #[inline]
    fn tick(&mut self, x: f64) -> f64 {
        let v3 = x - self.ic2;
        let v1 = self.a1 * self.ic1 + self.a2 * v3;
        let v2 = self.ic2 + self.a2 * self.ic1 + self.a3 * v3;
        self.ic1 = flush(2.0 * v1 - self.ic1);
        self.ic2 = flush(2.0 * v2 - self.ic2);
        self.k * v1
    }

    fn reset(&mut self) {
        self.ic1 = 0.0;
        self.ic2 = 0.0;
    }
}

#[inline]
fn flush(x: f64) -> f64 {
    if x.abs() < 1e-30 { 0.0 } else { x }
}

/// Complex number helper for the normalisation sum.
#[derive(Clone, Copy)]
struct C(f64, f64);

impl C {
    fn add(self, o: C) -> C {
        C(self.0 + o.0, self.1 + o.1)
    }
    fn mul(self, o: C) -> C {
        C(self.0 * o.0 - self.1 * o.1, self.0 * o.1 + self.1 * o.0)
    }
    fn scale(self, s: f64) -> C {
        C(self.0 * s, self.1 * s)
    }
    fn div(self, o: C) -> C {
        let d = o.0 * o.0 + o.1 * o.1;
        C(
            (self.0 * o.0 + self.1 * o.1) / d,
            (self.1 * o.0 - self.0 * o.1) / d,
        )
    }
    fn norm2(self) -> f64 {
        self.0 * self.0 + self.1 * self.1
    }
}

/// Fixed resonator body with a single "amount" control (0 = bare string, 1 = full body).
#[derive(Clone, Debug)]
pub struct Body {
    modes: [Svf; MODES.len()],
    lp_a: f64,
    lp_z: f64,
    tilt_a: [f64; 2],
    tilt_z: [f64; 2],
    norm: f64,
    amount: f64,
}

impl Default for Body {
    fn default() -> Self {
        Self {
            modes: [Svf::default(); MODES.len()],
            lp_a: 0.0,
            lp_z: 0.0,
            tilt_a: [0.0; 2],
            tilt_z: [0.0; 2],
            norm: 1.0,
            amount: 1.0,
        }
    }
}

impl Body {
    pub fn prepare(&mut self, fs: f64) {
        for (m, &(f, q, _)) in self.modes.iter_mut().zip(MODES.iter()) {
            m.set(fs, f, q);
        }
        self.lp_a = (-std::f64::consts::TAU * DIRECT_LP_HZ / fs).exp();
        self.tilt_a = TILT_HZ.map(|f| (-std::f64::consts::TAU * f / fs).exp());
        self.norm = 1.0 / self.mean_power_gain(fs).sqrt();
        self.reset();
    }

    pub fn reset(&mut self) {
        self.modes.iter_mut().for_each(Svf::reset);
        self.lp_z = 0.0;
        self.tilt_z = [0.0; 2];
    }

    /// Body amount, 0..1.
    pub fn set_amount(&mut self, amount: f64) {
        if amount.is_finite() {
            self.amount = amount.clamp(0.0, 1.0);
        }
    }

    /// Body response at `f` (unnormalised), from the bilinear-transform equivalents.
    fn response(&self, fs: f64, f: f64) -> C {
        let wd = (std::f64::consts::PI * f / fs).tan();
        let mut h = C(0.0, 0.0);
        for &(fm, q, gain) in MODES.iter() {
            let om = wd / (std::f64::consts::PI * fm.min(0.45 * fs) / fs).tan();
            let k = 1.0 / q;
            // k jW / (1 - W^2 + k jW)
            let num = C(0.0, k * om);
            let den = C(1.0 - om * om, k * om);
            h = h.add(num.div(den).scale(gain));
        }
        // One-pole lowpass y = (1-a) x + a y z^-1.
        let w = std::f64::consts::TAU * f / fs;
        let den = C(1.0 - self.lp_a * w.cos(), self.lp_a * w.sin());
        let mut h = h.add(C(1.0 - self.lp_a, 0.0).div(den).scale(DIRECT));
        for a in self.tilt_a {
            let den = C(1.0 - a * w.cos(), a * w.sin());
            h = h.mul(C(1.0 - a, 0.0).div(den));
        }
        h
    }

    /// Mean power gain over 40 Hz .. 2 kHz on a log grid (pink weighting).
    fn mean_power_gain(&self, fs: f64) -> f64 {
        const N: usize = 256;
        let (lo, hi) = (40f64.ln(), 2000f64.ln());
        let mut sum = 0.0;
        for i in 0..N {
            let f = (lo + (hi - lo) * i as f64 / (N - 1) as f64).exp();
            sum += self.response(fs, f).norm2();
        }
        (sum / N as f64).max(1e-6)
    }

    #[inline]
    pub fn tick(&mut self, x: f64) -> f64 {
        let mut y = 0.0;
        for (m, &(_, _, gain)) in self.modes.iter_mut().zip(MODES.iter()) {
            y += gain * m.tick(x);
        }
        self.lp_z = flush((1.0 - self.lp_a) * x + self.lp_a * self.lp_z);
        y += DIRECT * self.lp_z;
        for (z, a) in self.tilt_z.iter_mut().zip(self.tilt_a) {
            *z = flush((1.0 - a) * y + a * *z);
            y = *z;
        }
        let wet = y * self.norm;
        x + (wet - x) * self.amount
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalised_body_is_unity_ish_on_a_sweep() {
        for fs in [44_100.0, 48_000.0, 96_000.0] {
            let mut b = Body::default();
            b.prepare(fs);
            let g = b.mean_power_gain(fs) * b.norm * b.norm;
            assert!((g - 1.0).abs() < 1e-9, "{g}");
        }
    }

    #[test]
    fn body_has_air_and_top_peaks_below_200_hz() {
        let mut b = Body::default();
        b.prepare(48_000.0);
        let m = |f: f64| b.response(48_000.0, f).norm2().sqrt();
        assert!(m(64.0) > m(85.0));
        assert!(m(114.0) > m(140.0));
    }
}
