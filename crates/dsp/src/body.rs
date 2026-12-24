//! The body: a fixed bank of resonators fitted from outside to SWAM Double Bass, the owner's
//! reference (`docs/swam-body-fit.md`), and the plucking finger's noise burst, which is added
//! after it.
//!
//! Each mode is a TPT (topology-preserving transform, trapezoidal) state-variable bandpass in
//! `f64`, which stays accurate at 40-100 Hz where direct-form biquads in `f32` do not. The bank
//! is the whole body: no direct path and no output tilt (the fit put both at zero; SWAM's
//! spectral tilt is in the modes).
//!
//! The mode table is generated from `tools/bodyfit/out/body_modes.json` by
//! `uv run --project tools/bodyfit python -m bodyfit.emit`; the test `body_matches_fitted_json`
//! checks the running filter against the response the JSON records.

// BEGIN GENERATED MODES
const MODES: [(f64, f64, f64); 28] = [
    (24.521, 1.514, -0.136557),
    (51.026, 3.4317, 0.033778),
    (55.789, 7.7224, -0.076233),
    (58.719, 4.7269, 0.275875),
    (68.224, 4.2614, -0.902358),
    (86.701, 6.1105, -0.196063),
    (98.562, 5.4263, 0.279848),
    (115.578, 4.4927, 0.531243),
    (138.932, 5.9377, 0.056434),
    (166.894, 4.6472, 0.708555),
    (211.69, 7.6707, -0.168365),
    (229.063, 3.6533, -0.125012),
    (318.956, 4.3278, 0.145177),
    (326.771, 6.0804, -0.110838),
    (400.949, 6.0781, 0.052822),
    (514.893, 4.5784, 0.316491),
    (541.493, 3.3671, -0.413058),
    (592.694, 2.9188, 0.149558),
    (721.787, 3.9247, -0.037022),
    (953.29, 7.6976, -0.014445),
    (1151.054, 12.5385, -0.002233),
    (1292.587, 4.4206, 0.011928),
    (1408.584, 1.9975, -0.034965),
    (1423.734, 4.0826, 0.006491),
    (1587.322, 1.8992, 0.016223),
    (2599.707, 6.5901, 0.000503),
    (3102.245, 2.3736, 0.000894),
    (5325.46, 0.6716, 0.001675),
];
// END GENERATED MODES

/// Modes at or above this fraction of the sample rate are left out (the bilinear SVF cannot
/// place them; none of the fitted modes comes near it at 44.1 kHz).
const MAX_MODE_FRAC: f64 = 0.45;

/// Normalisation band: unit mean power gain over this range on a log grid.
const NORM_BAND_HZ: (f64, f64) = (40.0, 2000.0);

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
        let g = (std::f64::consts::PI * f / fs).tan();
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
    /// Per mode: its gain, or 0 when the mode is left out at this rate.
    gains: [f64; MODES.len()],
    norm: f64,
    amount: f64,
}

impl Default for Body {
    fn default() -> Self {
        Self {
            modes: [Svf::default(); MODES.len()],
            gains: [0.0; MODES.len()],
            norm: 1.0,
            amount: 1.0,
        }
    }
}

impl Body {
    pub fn prepare(&mut self, fs: f64) {
        for (i, (m, &(f, q, gain))) in self.modes.iter_mut().zip(MODES.iter()).enumerate() {
            let usable = f < MAX_MODE_FRAC * fs;
            m.set(fs, f.min(MAX_MODE_FRAC * fs), q);
            self.gains[i] = if usable { gain } else { 0.0 };
        }
        self.norm = 1.0 / self.mean_power_gain(fs).sqrt();
        self.reset();
    }

    pub fn reset(&mut self) {
        self.modes.iter_mut().for_each(Svf::reset);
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
        for (&(fm, q, _), &gain) in MODES.iter().zip(self.gains.iter()) {
            let om = wd / (std::f64::consts::PI * fm.min(MAX_MODE_FRAC * fs) / fs).tan();
            let k = 1.0 / q;
            // k jW / (1 - W^2 + k jW)
            let num = C(0.0, k * om);
            let den = C(1.0 - om * om, k * om);
            h = h.add(num.div(den).scale(gain));
        }
        h
    }

    /// Mean power gain over [`NORM_BAND_HZ`] on a log grid (pink weighting).
    fn mean_power_gain(&self, fs: f64) -> f64 {
        const N: usize = 256;
        let (lo, hi) = (NORM_BAND_HZ.0.ln(), NORM_BAND_HZ.1.ln());
        let mut sum = 0.0;
        for i in 0..N {
            let f = (lo + (hi - lo) * i as f64 / (N - 1) as f64).exp();
            sum += self.response(fs, f).norm2();
        }
        (sum / N as f64).max(1e-6)
    }

    /// One sample: `x` (the summed bridge forces) through the body, plus `after` (a path that
    /// bypasses the body: the finger-noise bursts), mixed with the bare `x` by the amount.
    #[inline]
    pub fn tick(&mut self, x: f64, after: f64) -> f64 {
        let mut y = 0.0;
        for (m, &gain) in self.modes.iter_mut().zip(self.gains.iter()) {
            y += gain * m.tick(x);
        }
        let wet = y * self.norm + after;
        x + (wet - x) * self.amount
    }
}

/// Peak of a burst at full force, in the engine's units before the output trim. The fitted
/// model (`tools/bodyfit/out/attack.json`) puts it at 0.008 of the waveguide's pluck pulse
/// (0.45 x 1.06 at the default angle), times force^0.7 on top of the pulse's own force.
pub const BURST_PEAK: f64 = 0.008 * 0.45 * 1.06;
/// Burst level grows as force^this (the pulse's force^1 times SWAM's extra force^0.7).
pub const BURST_FORCE_EXP: f64 = 1.7;
/// Linear rise, then exponential decay (time constant), then cut after [`BURST_DECAYS`]
/// time constants.
pub const BURST_ATTACK_S: f64 = 0.0005;
pub const BURST_DECAY_S: f64 = 0.004;
pub const BURST_DECAYS: f64 = 6.0;
/// One-pole high-pass and low-pass corners of the burst's white noise.
pub const BURST_HP_HZ: f64 = 4000.0;
pub const BURST_LP_HZ: f64 = 16_000.0;
/// Seed of string 0's noise generator (string `s` uses a generator seeded from this + s).
pub const BURST_SEED: u64 = 7;

/// The plucking finger's noise as it leaves the string: a short burst of high-passed white
/// noise, new noise on every pluck, from a seeded generator (deterministic renders). One per
/// string; the engine starts it on every `Pluck` and adds it after the body.
#[derive(Clone, Copy, Debug, Default)]
pub struct Burst {
    seed: u64,
    rng: u64,
    hp_a: f64,
    hp_x1: f64,
    hp_y1: f64,
    lp_b: f64,
    lp_y1: f64,
    /// 1 / rms of the filtered noise, so the envelope sets the rms level.
    noise_norm: f64,
    /// Samples since the burst started; `len` = not running.
    t: u32,
    len: u32,
    attack_n: f64,
    decay_k: f64,
    /// This burst's decay per sample, and samples before it starts.
    k: f64,
    wait: u32,
    fs: f64,
    peak: f64,
    env: f64,
}

impl Burst {
    pub fn prepare(&mut self, fs: f64, string: usize) {
        self.fs = fs;
        self.seed = splitmix(BURST_SEED.wrapping_add(string as u64));
        self.hp_a = (-std::f64::consts::TAU * BURST_HP_HZ.min(0.45 * fs) / fs).exp();
        self.lp_b = (-std::f64::consts::TAU * BURST_LP_HZ.min(0.45 * fs) / fs).exp();
        // Power gain of the two one-poles for white noise: the energy of their impulse
        // response (it has decayed below 1e-30 long before 4096 samples at any rate here).
        let (mut x1, mut y1, mut z1, mut e) = (0.0, 0.0, 0.0, 0.0);
        for i in 0..4096 {
            let x = if i == 0 { 1.0 } else { 0.0 };
            let y = 0.5 * (1.0 + self.hp_a) * (x - x1) + self.hp_a * y1;
            let z = (1.0 - self.lp_b) * y + self.lp_b * z1;
            (x1, y1, z1) = (x, y, z);
            e += z * z;
        }
        // Uniform noise on [-1, 1) has variance 1/3.
        self.noise_norm = 1.0 / (e / 3.0).sqrt();
        self.attack_n = (BURST_ATTACK_S * fs).max(1.0);
        self.decay_k = (-1.0 / (BURST_DECAY_S * fs)).exp();
        self.len = ((BURST_ATTACK_S + BURST_DECAYS * BURST_DECAY_S) * fs) as u32 + 1;
        self.reset();
    }

    pub fn reset(&mut self) {
        self.rng = self.seed;
        self.hp_x1 = 0.0;
        self.hp_y1 = 0.0;
        self.lp_y1 = 0.0;
        self.t = self.len;
        self.env = 0.0;
        self.wait = 0;
    }

    /// Make the next burst's noise a function of `key` alone, not of the bursts before it.
    pub fn reseed(&mut self, key: u64) {
        self.rng = splitmix(self.seed ^ key);
    }

    /// A pluck with `force` 0..1 starts a new burst (it replaces one still running).
    pub fn start(&mut self, force: f64) {
        self.start_with_gain(force, 1.0);
    }

    /// As [`Burst::start`], with the burst's level times `gain` (a gain of exactly 1 gives
    /// the same samples as `start`).
    pub fn start_with_gain(&mut self, force: f64, gain: f64) {
        self.start_varied(force, gain, 0.0, 1.0);
    }

    /// As [`Burst::start_with_gain`], `delay_s` later and dying away `decay` times as slowly.
    pub fn start_varied(&mut self, force: f64, gain: f64, delay_s: f64, decay: f64) {
        if !force.is_finite() || force <= 0.0 || self.len == 0 || gain.is_nan() || gain <= 0.0 {
            return;
        }
        self.peak = BURST_PEAK * force.min(1.0).powf(BURST_FORCE_EXP) * gain.min(1.0);
        self.t = 0;
        self.wait = (delay_s.max(0.0) * self.fs) as u32;
        self.k = if decay == 1.0 {
            self.decay_k
        } else {
            self.decay_k.powf(1.0 / decay.max(0.1))
        };
    }

    #[inline]
    pub fn tick(&mut self) -> f64 {
        if self.t >= self.len {
            return 0.0;
        }
        if self.wait > 0 {
            self.wait -= 1;
            return 0.0;
        }
        let t = self.t as f64;
        self.env = if t < self.attack_n {
            t / self.attack_n
        } else if t < self.attack_n + 1.0 {
            1.0
        } else {
            self.env * self.k
        };
        self.t += 1;
        // xorshift64*, top 53 bits to [-1, 1).
        let mut s = self.rng;
        s ^= s >> 12;
        s ^= s << 25;
        s ^= s >> 27;
        self.rng = s;
        let r = s.wrapping_mul(0x2545_f491_4f6c_dd1d) >> 11;
        let x = r as f64 * (2.0 / (1u64 << 53) as f64) - 1.0;
        let y = 0.5 * (1.0 + self.hp_a) * (x - self.hp_x1) + self.hp_a * self.hp_y1;
        self.hp_x1 = x;
        self.hp_y1 = flush(y);
        let z = flush((1.0 - self.lp_b) * y + self.lp_b * self.lp_y1);
        self.lp_y1 = z;
        if self.t >= self.len {
            // Done: clear the filters so the next burst starts from rest.
            self.hp_x1 = 0.0;
            self.hp_y1 = 0.0;
            self.lp_y1 = 0.0;
        }
        z * self.noise_norm * self.env * self.peak
    }
}

/// SplitMix64 finaliser: spreads a small seed over all 64 bits (never 0 for xorshift).
fn splitmix(x: u64) -> u64 {
    let mut z = x.wrapping_add(0x9e37_79b9_7f4a_7c15);
    z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
    (z ^ (z >> 31)) | 1
}

#[cfg(test)]
mod tests {
    use super::*;

    const RATES: [f64; 3] = [44_100.0, 48_000.0, 96_000.0];

    #[test]
    fn normalised_body_is_unity_on_a_sweep() {
        for fs in RATES {
            let mut b = Body::default();
            b.prepare(fs);
            let g = b.mean_power_gain(fs) * b.norm * b.norm;
            assert!((g - 1.0).abs() < 1e-9, "{g}");
        }
    }

    /// The fitted shape: the air-mode rise, the 170 Hz peak, the 270 Hz dip.
    #[test]
    fn body_has_air_rise_170_hz_peak_and_270_hz_dip() {
        let mut b = Body::default();
        b.prepare(48_000.0);
        let m = |f: f64| b.response(48_000.0, f).norm2().sqrt();
        assert!(m(71.0) > m(50.0));
        assert!(m(170.0) > m(135.0));
        assert!(m(170.0) > 4.0 * m(270.0));
    }

    /// Numbers after `key` in the JSON text, in order (the file is plain and machine-written).
    fn json_numbers(src: &str, key: &str) -> Vec<f64> {
        let pat = format!("\"{key}\":");
        src.match_indices(&pat)
            .map(|(i, _)| {
                let rest = src[i + pat.len()..].trim_start();
                let end = rest
                    .find(|c: char| !(c.is_ascii_digit() || "+-.eE".contains(c)))
                    .unwrap_or(rest.len());
                rest[..end].parse::<f64>().expect("number")
            })
            .collect()
    }

    const JSON: &str = include_str!("../../../tools/bodyfit/out/body_modes.json");

    /// The const table is the JSON's modes, and the running filter (impulse response, DFT)
    /// matches the normalised response the JSON records (computed by its Python twin) within
    /// 0.5 dB at 48 kHz.
    #[test]
    fn body_matches_fitted_json() {
        let f = json_numbers(JSON, "freq_hz");
        let q = json_numbers(JSON, "q");
        let g = json_numbers(JSON, "gain");
        assert_eq!(f.len(), MODES.len());
        for (i, &(mf, mq, mg)) in MODES.iter().enumerate() {
            assert_eq!(
                (mf, mq, mg),
                (f[i], q[i], g[i]),
                "mode {i}: run bodyfit.emit"
            );
        }
        let start = JSON.find("\"check_48k\"").expect("check_48k");
        // The list runs from its first '[' to the matching ']'.
        let open = start + JSON[start..].find('[').expect("check_48k list");
        let mut depth = 0;
        let mut end = open;
        for (i, c) in JSON[open..].char_indices() {
            depth += match c {
                '[' => 1,
                ']' => -1,
                _ => 0,
            };
            if depth == 0 {
                end = open + i;
                break;
            }
        }
        let nums: Vec<f64> = JSON[open..end]
            .split(|c: char| !(c.is_ascii_digit() || "+-.eE".contains(c)))
            .filter_map(|s| s.parse::<f64>().ok())
            .collect();
        let fs = 48_000.0;
        let mut b = Body::default();
        b.prepare(fs);
        let n = 2 * 48_000;
        let ir: Vec<f64> = (0..n)
            .map(|i| b.tick(if i == 0 { 1.0 } else { 0.0 }, 0.0))
            .collect();
        assert!(
            nums.len() >= 40 && nums.len().is_multiple_of(2),
            "{}",
            nums.len()
        );
        for pair in nums.chunks(2) {
            let (fc, want) = (pair[0], pair[1]);
            let w = std::f64::consts::TAU * fc / fs;
            let (mut re, mut im) = (0.0, 0.0);
            for (k, &y) in ir.iter().enumerate() {
                re += y * (w * k as f64).cos();
                im -= y * (w * k as f64).sin();
            }
            let got = 10.0 * (re * re + im * im).log10();
            assert!(
                (got - want).abs() < 0.5,
                "{fc} Hz: {got:.2} dB, JSON {want:.2}"
            );
        }
    }

    /// Stable and decaying at every rate: the impulse response's energy in its second half
    /// second is negligible, and it stays bounded.
    #[test]
    fn impulse_response_decays_at_all_rates() {
        for fs in RATES {
            let mut b = Body::default();
            b.prepare(fs);
            let n = fs as usize;
            let (mut early, mut late) = (0.0, 0.0);
            for i in 0..n {
                let y = b.tick(if i == 0 { 1.0 } else { 0.0 }, 0.0);
                assert!(y.is_finite() && y.abs() < 10.0);
                if i < n / 2 {
                    early += y * y;
                } else {
                    late += y * y;
                }
            }
            assert!(late < early * 1e-9, "{fs}: late/early {}", late / early);
        }
    }

    #[test]
    fn body_amount_zero_is_the_bare_string() {
        let mut b = Body::default();
        b.prepare(48_000.0);
        b.set_amount(0.0);
        for i in 0..1000 {
            let x = (i as f64 * 0.1).sin();
            assert_eq!(b.tick(x, 0.3), x);
        }
    }

    #[test]
    fn burst_is_deterministic_bounded_and_ends() {
        for fs in RATES {
            let mut a = Burst::default();
            a.prepare(fs, 2);
            let mut b = a;
            a.start(1.0);
            b.start(1.0);
            let n = (0.03 * fs) as usize;
            let xa: Vec<f64> = (0..n).map(|_| a.tick()).collect();
            let xb: Vec<f64> = (0..n).map(|_| b.tick()).collect();
            assert_eq!(xa, xb);
            let peak = xa.iter().fold(0.0f64, |m, x| m.max(x.abs()));
            assert!(peak > 0.3 * BURST_PEAK && peak < 6.0 * BURST_PEAK, "{peak}");
            assert_eq!(xa[n - 1], 0.0, "ends");
            // A second pluck gets new noise.
            a.start(1.0);
            let x2: Vec<f64> = (0..n).map(|_| a.tick()).collect();
            assert_ne!(xa, x2);
            // After reset the sequence starts over.
            a.reset();
            a.start(1.0);
            let x3: Vec<f64> = (0..n).map(|_| a.tick()).collect();
            assert_eq!(xa, x3);
        }
    }
}
