//! Offline sweeps behind two per-semitone tables of the finite-difference core in
//! `src/fd.rs`.
//!
//! For every string and every whole semitone 0..=`MAX_SEMIS` it plays one held note through
//! the full engine (finger lands, pluck 2 ms later at velocity 80, as the interpreter does).
//!
//! - `decay` (`STOP_EXTRA_DB_S`): measures the level drop from 0.1 s to 0.9 s after the onset
//!   (50 ms RMS windows, the measure used for SWAM in `docs/swam-measurements.md`) and prints
//!   the extra damping each note needs to reach the target curve below. Run with the table
//!   set to zero for a fresh fit; with the table in place it prints the residual.
//! - `level` (`PLUCK_GAIN_DB`): plays the same note on the waveguide and prints the gain the
//!   FD pluck needs for the same RMS over the first 300 ms after the pluck (attack included),
//!   but never so much that its peak (first 150 ms) passes the waveguide's by more than
//!   [`PEAK_ALLOW_DB`]: high FD notes decay faster and would otherwise be boosted into the
//!   limiter. The table in `src/fd.rs` then sits 0.4 dB lower (the takes' loudness match),
//!   so with it in place every residual reads about +0.4. Fit `decay` first:
//!   the level depends on it. Run with the table set to zero for a fresh fit (the sweep turns
//!   the fingerboard contact and tension modulation off, so the core is linear and one pass
//!   is exact); with it in place it prints the residual.
//!
//! ```text
//! cargo run --release -p walking-bass-dsp --example fd_decay_sweep [decay|level] [sample_rate]
//! ```

use dsp::fd::MAX_SEMIS;
use dsp::gesture::{FingerTarget, Gesture, OPEN_NOTE, STRINGS};
use dsp::{Engine, Param};

/// Target held-note level drop (dB/s) of a stopped note against its sounding MIDI note: a
/// smooth curve through SWAM's grid_single measurements (bands: G1..E2 17-22, G2..C#3 15-21,
/// E3/G3 25-33), extended up the neck with the slope SWAM shows from D3 to G3, flattened.
pub const STOPPED_TARGET: [(f64, f64); 12] = [
    (29.0, 14.0),
    (31.0, 17.0),
    (34.0, 17.5),
    (38.0, 18.0),
    (42.0, 18.5),
    (46.0, 19.5),
    (49.0, 20.5),
    (50.0, 22.5),
    (52.0, 25.5),
    (54.0, 30.0),
    (55.0, 32.5),
    (67.0, 50.0),
];

/// Open-string targets, SWAM grid_single velocity 80 (E1, A1, D2, G2).
pub const OPEN_TARGET: [f64; STRINGS] = [11.5, 15.1, 13.8, 15.1];

pub fn target(string: usize, semis: u32) -> f64 {
    if semis == 0 {
        return OPEN_TARGET[string];
    }
    let m = OPEN_NOTE[string] as f64 + semis as f64;
    let t = &STOPPED_TARGET;
    if m <= t[0].0 {
        return t[0].1;
    }
    for w in t.windows(2) {
        if m <= w[1].0 {
            let s = (m - w[0].0) / (w[1].0 - w[0].0);
            return w[0].1 + (w[1].1 - w[0].1) * s;
        }
    }
    t[t.len() - 1].1
}

fn rms_db(x: &[f32]) -> f64 {
    let p: f64 = x.iter().map(|&v| (v as f64) * (v as f64)).sum::<f64>() / x.len() as f64;
    10.0 * (p + 1e-30).log10()
}

/// In `level`, how far (dB) an FD note's peak may pass the waveguide's.
pub const PEAK_ALLOW_DB: f64 = 1.0;

/// One held note on `core`: (level drop in dB/s from 0.1 s to 0.9 s after its audio onset,
/// RMS level in dB over the first 300 ms after the pluck, peak in dB over the first 150 ms).
pub fn held_note(
    e: &mut Engine,
    core: f64,
    string: u8,
    semis: f32,
    velocity: f32,
) -> (f64, f64, f64) {
    let fs = e.sample_rate();
    e.set_param(Param::Core, core);
    e.reset();
    let mut buf = vec![0.0f32; (1.3 * fs) as usize];
    if semis > 0.0 {
        e.apply_gesture(&Gesture::Finger {
            string,
            finger: 0,
            target: FingerTarget::Contact {
                semis,
                pressure: 1.0,
            },
            travel_s: 0.0,
            pressure_s: 0.005,
            impulse: [0.0; 2],
        });
    }
    let d = (0.002 * fs) as usize;
    e.process(&mut buf[..d]);
    e.apply_gesture(&Gesture::Pluck {
        string,
        force: velocity.powf(1.7),
        pos: 0.22,
        angle: 0.0,
        load_s: 0.003,
    });
    for chunk in buf[d..].chunks_mut(64) {
        e.process(chunk);
    }
    let x = &buf[d..];
    let w = (0.05 * fs) as usize;
    let early = (0.15 * fs) as usize;
    let pk = x[..early].iter().fold(0.0f32, |m, v| m.max(v.abs()));
    let on = x.iter().position(|v| v.abs() > 0.1 * pk).unwrap_or(0);
    let at = |t: f64| {
        let c = on + (t * fs) as usize;
        rms_db(&x[c - w / 2..c + w / 2])
    };
    let rms = rms_db(&x[..(0.3 * fs) as usize]);
    ((at(0.1) - at(0.9)) / 0.8, rms, 20.0 * (pk as f64).log10())
}

fn main() {
    let mode = std::env::args().nth(1).unwrap_or_else(|| "decay".into());
    let fs: f64 = std::env::args()
        .nth(2)
        .map_or(48_000.0, |s| s.parse().expect("sample rate"));
    let mut e = Engine::default();
    e.set_param(Param::Core, 1.0);
    // Fitted on the linear core: no fingerboard contact, no tension modulation.
    e.set_param(Param::Interference, 0.0);
    e.set_param(Param::TensionMod, 0.0);
    e.prepare(fs);
    let top = MAX_SEMIS as u32;
    let vel = 80.0 / 127.0;
    match mode.as_str() {
        "decay" => {
            println!(
                "// measured - target (dB/s) per semitone 0..={top}, then the extra each needs"
            );
            for s in 0..STRINGS {
                let meas: Vec<f64> = (0..=top)
                    .map(|st| held_note(&mut e, 1.0, s as u8, st as f32, vel).0)
                    .collect();
                let resid: Vec<String> = meas
                    .iter()
                    .enumerate()
                    .map(|(i, m)| format!("{:+.1}", m - target(s, i as u32)))
                    .collect();
                println!("// string {s} residual: {}", resid.join(" "));
                let need: Vec<String> = meas
                    .iter()
                    .enumerate()
                    .map(|(i, m)| {
                        if i == 0 {
                            "0.0".to_string()
                        } else {
                            format!("{:.1}", (target(s, i as u32) - m).max(0.0))
                        }
                    })
                    .collect();
                println!("[{}],", need.join(", "));
            }
        }
        "level" => {
            println!(
                "// FD minus waveguide (dB, RMS 0-300 ms or peak - {PEAK_ALLOW_DB} dB, whichever \
                 is higher, velocity 80) per semitone 0..={top}"
            );
            for s in 0..STRINGS {
                let diff: Vec<f64> = (0..=top)
                    .map(|st| {
                        let fd = held_note(&mut e, 1.0, s as u8, st as f32, vel);
                        let wg = held_note(&mut e, 0.0, s as u8, st as f32, vel);
                        (fd.1 - wg.1).max(fd.2 - wg.2 - PEAK_ALLOW_DB)
                    })
                    .collect();
                let resid: Vec<String> = diff.iter().map(|d| format!("{d:+.1}")).collect();
                println!("// string {s} residual: {}", resid.join(" "));
                let need: Vec<String> = diff.iter().map(|d| format!("{:.1}", -d)).collect();
                println!("[{}],", need.join(", "));
            }
        }
        _ => panic!("mode is decay or level"),
    }
}
