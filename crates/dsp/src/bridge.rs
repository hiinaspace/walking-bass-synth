//! The coupled body: modes that all four strings push through the bridge and that move the
//! strings' bridge ends in return. Used by core 2 (the coupled string); cores 0 and 1 keep the
//! one-way filter in [`crate::body`].
//!
//! Each mode is a damped mass on a spring with an exact-decay two-step recursion. The bridge
//! moves in two directions (normal to the top plate, parallel to it); a mode moves it along one
//! fixed direction, so modes in different directions exchange energy between a string's two
//! polarisations. The table comes from recordings: how much faster partials decay near a mode
//! gives its coupling, the width gives its Q (`tools/gates`).
//!
//! The strings read the bridge displacement of step n and the body reads the string forces of
//! step n, so the loop is explicit. It is stable because a mode's mass (tens of grams or more)
//! is far above that of one cell of string (under a gram).

use crate::bridge_modes::BRIDGE_MODES;

const N: usize = BRIDGE_MODES.len();

/// One-pole low-pass on the sound: the recordings fall faster above the main resonances than
/// the modes' summed acceleration does.
pub const OUT_LP_HZ: f64 = 400.0;

/// Radiated acceleration to engine units (level only).
pub const RADIATION_GAIN: f64 = 0.02;

#[derive(Clone, Debug)]
pub struct Bridge {
    /// Recursion q2 = a q1 - b q0 + c F.
    a: [f64; N],
    b: [f64; N],
    c: [f64; N],
    /// Direction (normal, parallel) and radiation gain per second squared.
    dir: [[f64; 2]; N],
    rad: [f64; N],
    q1: [f64; N],
    q0: [f64; N],
    w: [f64; 2],
    lp: f64,
    lp_k: f64,
}

impl Default for Bridge {
    fn default() -> Self {
        Self {
            a: [0.0; N],
            b: [0.0; N],
            c: [0.0; N],
            dir: [[0.0; 2]; N],
            rad: [0.0; N],
            q1: [0.0; N],
            q0: [0.0; N],
            w: [0.0; 2],
            lp: 0.0,
            lp_k: 0.0,
        }
    }
}

impl Bridge {
    pub fn prepare(&mut self, fs: f64) {
        let k = 1.0 / fs;
        self.lp_k = 1.0 - (-std::f64::consts::TAU * OUT_LP_HZ * k).exp();
        for (i, &[f, q, m, th, rad]) in BRIDGE_MODES.iter().enumerate() {
            let w = std::f64::consts::TAU * f;
            let al = w / (2.0 * q);
            let e = (-al * k).exp();
            let wd = (w * w - al * al).max(0.0).sqrt();
            let on = f < 0.45 * fs;
            self.a[i] = 2.0 * e * (wd * k).cos();
            self.b[i] = e * e;
            self.c[i] = if on { k * k / m } else { 0.0 };
            self.dir[i] = [th.cos(), th.sin()];
            self.rad[i] = rad * fs * fs * RADIATION_GAIN;
        }
        self.reset();
    }

    pub fn reset(&mut self) {
        self.q1 = [0.0; N];
        self.q0 = [0.0; N];
        self.w = [0.0; 2];
        self.lp = 0.0;
    }

    /// Bridge displacement now, metres: (normal, parallel).
    pub fn displacement(&self) -> [f64; 2] {
        self.w
    }

    /// One step under the summed string force (normal, parallel), newtons. Returns the sound.
    #[inline]
    pub fn tick(&mut self, force: [f64; 2]) -> f64 {
        let (mut out, mut w0, mut w1) = (0.0, 0.0, 0.0);
        for i in 0..N {
            let d = self.dir[i];
            let f = d[0] * force[0] + d[1] * force[1];
            let q = self.a[i] * self.q1[i] - self.b[i] * self.q0[i] + self.c[i] * f;
            out += self.rad[i] * (q - 2.0 * self.q1[i] + self.q0[i]);
            w0 += d[0] * q;
            w1 += d[1] * q;
            self.q0[i] = self.q1[i];
            self.q1[i] = q;
        }
        // A body this still is at rest: end the tail instead of going denormal.
        if w0.abs() + w1.abs() < 1e-18
            && force == [0.0; 2]
            && self.lp.abs() < 1e-18
            && self.q1.iter().chain(&self.q0).all(|q| q.abs() < 1e-18)
        {
            self.reset();
            return 0.0;
        }
        self.w = [w0, w1];
        self.lp += (out - self.lp) * self.lp_k;
        self.lp
    }
}

#[cfg(test)]
impl Bridge {
    /// Take every mode's damping away.
    pub fn make_lossless(&mut self) {
        for (a, b) in self.a.iter_mut().zip(self.b.iter_mut()) {
            *a /= b.sqrt();
            *b = 1.0;
        }
    }

    /// Discrete energy of the modes, joules (exactly conserved without damping and force).
    pub fn energy(&self, fs: f64) -> f64 {
        let k = 1.0 / fs;
        (0..N)
            .filter(|&i| self.c[i] > 0.0)
            .map(|i| {
                let m = k * k / self.c[i];
                let v = (self.q1[i] - self.q0[i]) / k;
                0.5 * m * (v * v + (2.0 - self.a[i]) / (k * k) * self.q1[i] * self.q0[i])
            })
            .sum()
    }
}
