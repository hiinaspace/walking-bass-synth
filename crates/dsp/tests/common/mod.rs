//! Shared helpers for the engine tests: scripted rendering and pitch measurement.
#![allow(dead_code)]

use dsp::{Engine, MidiEvent};

pub const BLOCK: usize = 64;

pub fn on(key: u8, vel: f32) -> MidiEvent {
    MidiEvent::NoteOn {
        channel: 0,
        key,
        velocity: vel,
    }
}

pub fn off(key: u8, vel: f32) -> MidiEvent {
    MidiEvent::NoteOff {
        channel: 0,
        key,
        velocity: vel,
    }
}

pub fn engine(sr: f64) -> Engine {
    let mut e = Engine::default();
    e.prepare(sr);
    e
}

/// Render `seconds` of audio with events given as (time in seconds, event), in 64-sample
/// blocks with sample-accurate offsets.
pub fn render(e: &mut Engine, events: &[(f64, MidiEvent)], seconds: f64) -> Vec<f32> {
    let sr = e.sample_rate();
    let n = (seconds * sr).round() as usize;
    let mut ev: Vec<(usize, MidiEvent)> = events
        .iter()
        .map(|&(t, e)| ((t * sr).round() as usize, e))
        .collect();
    ev.sort_by_key(|x| x.0);
    let mut out = vec![0.0f32; n];
    let mut k = 0;
    let mut pos = 0;
    while pos < n {
        let len = BLOCK.min(n - pos);
        while k < ev.len() && ev[k].0 < pos + len {
            e.handle_event(ev[k].0.saturating_sub(pos) as u32, ev[k].1);
            k += 1;
        }
        e.process(&mut out[pos..pos + len]);
        pos += len;
    }
    out
}

pub fn midi_hz(note: f64) -> f64 {
    440.0 * ((note - 69.0) / 12.0).exp2()
}

pub fn cents(f: f64, reference: f64) -> f64 {
    1200.0 * (f / reference).log2()
}

/// YIN (cumulative-mean-normalised difference) period estimate over `x[start..]`.
/// Returns a coarse frequency, octave-safe for a plucked string.
pub fn yin(x: &[f32], sr: f64, start: usize, fmin: f64, fmax: f64) -> Option<f64> {
    let max_lag = (sr / fmin).ceil() as usize;
    let min_lag = (sr / fmax).floor().max(2.0) as usize;
    let w = max_lag * 2;
    if start + w + max_lag >= x.len() {
        return None;
    }
    let seg = &x[start..start + w + max_lag];
    let mut d = vec![0.0f64; max_lag + 1];
    for (tau, dv) in d.iter_mut().enumerate().skip(1) {
        let mut s = 0.0;
        for j in 0..w {
            let diff = seg[j] as f64 - seg[j + tau] as f64;
            s += diff * diff;
        }
        *dv = s;
    }
    let mut cmnd = vec![1.0f64; max_lag + 1];
    let mut run = 0.0;
    for tau in 1..=max_lag {
        run += d[tau];
        cmnd[tau] = if run > 0.0 {
            d[tau] * tau as f64 / run
        } else {
            1.0
        };
    }
    let mut tau = min_lag;
    let mut found = None;
    while tau < max_lag {
        if cmnd[tau] < 0.15 {
            while tau + 1 < max_lag && cmnd[tau + 1] < cmnd[tau] {
                tau += 1;
            }
            found = Some(tau);
            break;
        }
        tau += 1;
    }
    let tau = found
        .or_else(|| (min_lag..max_lag).min_by(|&a, &b| cmnd[a].partial_cmp(&cmnd[b]).unwrap()))?;
    // Parabolic refinement.
    let (a, b, c) = (cmnd[tau - 1], cmnd[tau], cmnd[tau + 1]);
    let den = a - 2.0 * b + c;
    let shift = if den.abs() > 1e-12 {
        0.5 * (a - c) / den
    } else {
        0.0
    };
    Some(sr / (tau as f64 + shift))
}

/// Refine a coarse frequency by complex demodulation: the phase of Hann-windowed blocks of
/// `x * exp(-j 2 pi fc t)` advances linearly at `2 pi (f - fc)`; fit its slope.
/// Insensitive to amplitude decay and to fixed filtering (body), unlike a magnitude peak.
pub fn refine_phase(x: &[f32], sr: f64, start: usize, len: usize, fc: f64) -> f64 {
    let block = (0.2 * sr) as usize;
    let hop = (0.02 * sr) as usize;
    let mut ts = Vec::new();
    let mut ph = Vec::new();
    let mut b0 = start;
    while b0 + block <= start + len && b0 + block <= x.len() {
        let (mut re, mut im) = (0.0, 0.0);
        for i in 0..block {
            let n = b0 + i;
            let wv = 0.5 - 0.5 * (std::f64::consts::TAU * i as f64 / block as f64).cos();
            let arg = -std::f64::consts::TAU * fc * n as f64 / sr;
            re += x[n] as f64 * wv * arg.cos();
            im += x[n] as f64 * wv * arg.sin();
        }
        ts.push((b0 + block / 2) as f64 / sr);
        ph.push(im.atan2(re));
        b0 += hop;
    }
    // Unwrap.
    for i in 1..ph.len() {
        let mut d = ph[i] - ph[i - 1];
        while d > std::f64::consts::PI {
            d -= std::f64::consts::TAU;
        }
        while d < -std::f64::consts::PI {
            d += std::f64::consts::TAU;
        }
        ph[i] = ph[i - 1] + d;
    }
    let n = ts.len() as f64;
    let mt = ts.iter().sum::<f64>() / n;
    let mp = ph.iter().sum::<f64>() / n;
    let num: f64 = ts.iter().zip(&ph).map(|(t, p)| (t - mt) * (p - mp)).sum();
    let den: f64 = ts.iter().map(|t| (t - mt) * (t - mt)).sum();
    fc + num / den / std::f64::consts::TAU
}

/// Measured fundamental of a steady note: YIN for the period, then two phase refinements.
pub fn measure_f0(x: &[f32], sr: f64, start_s: f64, len_s: f64) -> Option<f64> {
    let start = (start_s * sr) as usize;
    let coarse = yin(x, sr, start, 35.0, 400.0)?;
    let len = (len_s * sr) as usize;
    let f1 = refine_phase(x, sr, start, len, coarse);
    Some(refine_phase(x, sr, start, len, f1))
}

pub fn peak(x: &[f32]) -> f32 {
    x.iter().fold(0.0f32, |m, v| m.max(v.abs()))
}

pub fn db(x: f64) -> f64 {
    20.0 * x.max(1e-300).log10()
}

/// Largest second difference |x[n] - 2x[n-1] + x[n-2]| in `x[a..b]`: a click detector
/// (a step or kink shows up as a spike far above the signal's own curvature).
pub fn max_curvature(x: &[f32], a: usize, b: usize) -> f64 {
    (a.max(2)..b.min(x.len()))
        .map(|n| (x[n] as f64 - 2.0 * x[n - 1] as f64 + x[n - 2] as f64).abs())
        .fold(0.0, f64::max)
}

/// Largest first difference in `x[a..b]`.
pub fn max_step(x: &[f32], a: usize, b: usize) -> f64 {
    (a.max(1)..b.min(x.len()))
        .map(|n| (x[n] as f64 - x[n - 1] as f64).abs())
        .fold(0.0, f64::max)
}

/// Tiny deterministic PRNG (xorshift64*) so randomised tests are reproducible.
pub struct Rng(pub u64);

impl Rng {
    pub fn next_u64(&mut self) -> u64 {
        let mut x = self.0;
        x ^= x >> 12;
        x ^= x << 25;
        x ^= x >> 27;
        self.0 = x;
        x.wrapping_mul(0x2545_f491_4f6c_dd1d)
    }
    pub fn unit(&mut self) -> f64 {
        (self.next_u64() >> 11) as f64 / (1u64 << 53) as f64
    }
    pub fn range(&mut self, lo: f64, hi: f64) -> f64 {
        lo + (hi - lo) * self.unit()
    }
    pub fn below(&mut self, n: u64) -> u64 {
        self.next_u64() % n.max(1)
    }
}
