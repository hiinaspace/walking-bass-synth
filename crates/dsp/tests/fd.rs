//! The finite-difference string core (`src/fd.rs`): tuning, decay, damping, the discrete
//! energy balance with moving contacts, soak, slides, and switching cores while playing.
//!
//! These tests are on the linear core: fingerboard contact and tension modulation are off
//! (`fbi` 0, `tmod` 0), so they check the same scheme, calibration and losses as before
//! round 5. The nonlinear forces are tested in `tests/fd_nonlinear.rs`.
//!
//! Long sweeps are `#[ignore]`d: `cargo test --release -p walking-bass-dsp --test fd -- --ignored`.

mod common;
use common::*;
use dsp::fd::{EnergyReport, Fd, MAX_FINGER_SPEED};
use dsp::gesture::{
    CoreParam, FingerTarget, Gesture, OPEN_HZ, OPEN_NOTE, STRINGS, StringCore, Tunable,
};
use dsp::{Engine, Param};

const RATES: [f64; 3] = [44_100.0, 48_000.0, 96_000.0];

fn contact(string: usize, finger: u8, semis: f32, pressure: f32, travel_s: f32) -> Gesture {
    Gesture::Finger {
        string: string as u8,
        finger,
        target: FingerTarget::Contact { semis, pressure },
        travel_s,
        pressure_s: 0.005,
        impulse: [0.0; 2],
    }
}

fn release(string: usize, finger: u8, impulse: f32) -> Gesture {
    Gesture::Finger {
        string: string as u8,
        finger,
        target: FingerTarget::Released,
        travel_s: 0.0,
        pressure_s: 0.005,
        impulse: [0.0, impulse],
    }
}

fn pluck(string: usize, force: f32) -> Gesture {
    Gesture::Pluck {
        string: string as u8,
        force,
        pos: 0.22,
        angle: 0.0,
        load_s: 0.003,
    }
}

fn fd(fs: f64, string: usize) -> Fd {
    let mut c = Fd::new();
    c.prepare(fs, OPEN_HZ[string]);
    c.set_core_param(CoreParam::Interference, 0.0);
    c.set_core_param(CoreParam::TensionMod, 0.0);
    c
}

fn run(c: &mut Fd, seconds: f64, fs: f64, out: &mut Vec<f32>) {
    for _ in 0..(seconds * fs).round() as usize {
        out.push(c.tick().parallel as f32);
    }
}

fn rms_db(x: &[f32]) -> f64 {
    let p: f64 = x.iter().map(|&v| (v as f64) * (v as f64)).sum::<f64>() / x.len() as f64;
    10.0 * (p + 1e-30).log10()
}

/// 50 ms RMS level (dB) centred `t` seconds into `x`.
fn level(x: &[f32], fs: f64, t: f64) -> f64 {
    let w = (0.05 * fs) as usize;
    let c = (t * fs) as usize;
    rms_db(&x[c - w / 2..c + w / 2])
}

// ---------------------------------------------------------------------------------------
// Tuning
// ---------------------------------------------------------------------------------------

/// Measured pitch error (cents) of a held note `semis` above `string`'s open pitch.
fn pitch_error(fs: f64, string: usize, semis: f64) -> f64 {
    let mut c = fd(fs, string);
    let mut x = Vec::new();
    if semis > 0.0 {
        c.gesture(&contact(string, 0, semis as f32, 1.0, 0.0));
    }
    run(&mut c, 0.01, fs, &mut x);
    x.clear();
    c.gesture(&pluck(string, 0.5));
    run(&mut c, 1.6, fs, &mut x);
    let nominal = OPEN_HZ[string] * (semis / 12.0).exp2();
    let f = measure_f0(&x, fs, 0.3, 1.2).expect("no pitch");
    cents(f, nominal)
}

fn pitch_limit(fs: f64) -> f64 {
    if fs == 48_000.0 { 2.0 } else { 3.0 }
}

#[test]
fn pitch_spot_checks_per_string_and_rate() {
    let mut worst = 0.0f64;
    for &fs in &RATES {
        let semis: &[f64] = if fs == 48_000.0 {
            &[0.0, 4.37, 12.13, 19.0, 22.37, 24.0]
        } else {
            &[7.5, 19.0]
        };
        for s in 0..STRINGS {
            for &st in semis {
                let e = pitch_error(fs, s, st);
                worst = worst.max(e.abs());
                assert!(
                    e.abs() <= pitch_limit(fs),
                    "string {s} +{st} @ {fs}: {e:+.2} cents"
                );
            }
        }
    }
    eprintln!("worst spot pitch error {worst:.2} cents");
}

/// Every string, every rate, 0..=24 semitones (the interpreter's legato reach) in whole and
/// fractional (+0.37) steps.
#[test]
#[ignore]
fn pitch_table_full_sweep() {
    for &fs in &RATES {
        for s in 0..STRINGS {
            let mut line = format!("{fs:.0} string {s}:");
            let mut worst = 0.0f64;
            for i in 0..=24 {
                for frac in [0.0, 0.37] {
                    let st = i as f64 + frac;
                    if st > 24.0 {
                        continue;
                    }
                    let e = pitch_error(fs, s, st);
                    worst = worst.max(e.abs());
                    line += &format!(" {e:+.2}");
                    assert!(
                        e.abs() <= pitch_limit(fs),
                        "string {s} +{st} @ {fs}: {e:+.2} cents"
                    );
                }
            }
            eprintln!("{line}  (worst {worst:.2})");
        }
    }
}

// ---------------------------------------------------------------------------------------
// Decay
// ---------------------------------------------------------------------------------------

fn fd_engine(fs: f64) -> Engine {
    let mut e = Engine::default();
    e.set_param(Param::Core, 1.0);
    e.set_param(Param::Interference, 0.0);
    e.set_param(Param::TensionMod, 0.0);
    e.prepare(fs);
    e
}

/// Held-note level drop (dB/s) from 0.1 s to 0.9 s after the onset through the whole
/// engine, velocity 80 as in SWAM's grid_single (the measure of `docs/swam-measurements.md`).
fn level_drop(e: &mut Engine, string: usize, semis: f32) -> f64 {
    let fs = e.sample_rate();
    e.reset();
    let mut buf = vec![0.0f32; (1.3 * fs) as usize];
    if semis > 0.0 {
        e.apply_gesture(&contact(string, 0, semis, 1.0, 0.0));
    }
    let d = (0.002 * fs) as usize;
    e.process(&mut buf[..d]);
    e.apply_gesture(&pluck(string, (80.0f32 / 127.0).powf(1.7)));
    for chunk in buf[d..].chunks_mut(BLOCK) {
        e.process(chunk);
    }
    let x = &buf[d..];
    let pk = peak(&x[..(0.15 * fs) as usize]);
    let on = x.iter().position(|v| v.abs() > 0.1 * pk).unwrap_or(0);
    let x = &x[on..];
    (level(x, fs, 0.1) - level(x, fs, 0.9)) / 0.8
}

/// SWAM v80 bands (dB/s, `docs/swam-measurements.md`) by sounding MIDI note.
fn swam_band(note: u8) -> (f64, f64) {
    match note {
        28 => (10.0, 13.0), // E1 open ~11.5
        31..=40 => (17.0, 22.0),
        43..=49 => (15.0, 21.0),
        52 | 55 => (25.0, 33.0),
        _ => unreachable!(),
    }
}

/// Tolerance on the SWAM bands: the bands are already the spread of SWAM's own notes, so the
/// tolerance only covers the measurement (two 50 ms windows on a beating note: about
/// ±0.5 dB/s run to run between velocities) and the residual of the 1-dB/s-step table fit
/// (≤ 0.5 at 48 kHz). 1 dB/s covers both.
const DECAY_TOL: f64 = 1.0;

#[test]
fn stopped_notes_decay_in_the_swam_bands_and_faster_than_open() {
    let fs = 48_000.0;
    let mut e = fd_engine(fs);
    // (string, semis): the grid_single combinations of each band, plus the open strings.
    let cases = [
        (0, 3),
        (0, 7),
        (1, 0),
        (1, 3),
        (1, 7),
        (2, 0),
        (2, 2),
        (2, 5),
        (3, 0),
        (3, 2),
        (3, 6),
        (2, 14),
        (3, 9),
        (3, 12),
    ];
    let open: Vec<f64> = (0..STRINGS).map(|s| level_drop(&mut e, s, 0.0)).collect();
    let e1 = open[0];
    eprintln!("open E1..G2 {open:.1?}");
    let (lo, hi) = swam_band(28);
    assert!(
        (lo - DECAY_TOL..=hi + DECAY_TOL).contains(&e1),
        "E1 open {e1:.1} dB/s"
    );
    for (s, st) in cases {
        let r = if st == 0 {
            open[s]
        } else {
            level_drop(&mut e, s, st as f32)
        };
        let note = OPEN_NOTE[s] + st;
        eprintln!("string {s} +{st} (note {note}): {r:.1} dB/s");
        if st == 0 {
            continue;
        }
        let (lo, hi) = swam_band(note);
        assert!(
            (lo - DECAY_TOL..=hi + DECAY_TOL).contains(&r),
            "string {s} +{st}: {r:.1} dB/s outside {lo}..{hi}"
        );
        assert!(
            r > open[s],
            "string {s} +{st} ({r:.1}) not faster than open"
        );
    }
}

/// The same check at 44.1 and 96 kHz, every semitone 1..=12, printing the table. At 96 kHz
/// stopped notes decay up to ~2 dB/s faster than at 48 kHz (the fit is at 48 kHz); the
/// allowance here is the band plus 2.5 dB/s.
#[test]
#[ignore]
fn decay_sweep_other_rates() {
    for fs in [44_100.0, 96_000.0] {
        let mut e = fd_engine(fs);
        for (s, &open_note) in OPEN_NOTE.iter().enumerate() {
            let open = level_drop(&mut e, s, 0.0);
            let mut line = format!("{fs:.0} string {s}: open {open:.1}");
            for st in 1..=12u8 {
                let r = level_drop(&mut e, s, st as f32);
                line += &format!(" {r:.1}");
                assert!(r > open, "string {s} +{st} @ {fs} not faster than open");
                let note = open_note + st;
                if let 31..=40 | 43..=49 | 52 | 55 = note {
                    let (lo, hi) = swam_band(note);
                    assert!(
                        (lo - 2.5..=hi + 2.5).contains(&r),
                        "string {s} +{st} @ {fs}: {r:.1}"
                    );
                }
            }
            eprintln!("{line}");
        }
    }
}

// ---------------------------------------------------------------------------------------
// Level against the waveguide
// ---------------------------------------------------------------------------------------

/// RMS level (dB) over the first 300 ms after a velocity-80 pluck of a held note on `core`,
/// through the whole engine (the measure `PLUCK_GAIN_DB` is fitted to).
/// (RMS over the first 300 ms, peak over the first 150 ms) of one pluck, dB.
fn held_rms(e: &mut Engine, core: f64, string: usize, semis: f32) -> (f64, f64) {
    let fs = e.sample_rate();
    e.set_param(Param::Core, core);
    e.reset();
    let mut buf = vec![0.0f32; (0.4 * fs) as usize];
    if semis > 0.0 {
        e.apply_gesture(&contact(string, 0, semis, 1.0, 0.0));
    }
    let d = (0.002 * fs) as usize;
    e.process(&mut buf[..d]);
    e.apply_gesture(&pluck(string, (80.0f32 / 127.0).powf(1.7)));
    for chunk in buf[d..].chunks_mut(BLOCK) {
        e.process(chunk);
    }
    let pk = buf[d..d + (0.15 * fs) as usize]
        .iter()
        .fold(0.0f32, |m, v| m.max(v.abs()));
    (
        rms_db(&buf[d..d + (0.3 * fs) as usize]),
        20.0 * (pk as f64).log10(),
    )
}

/// The level rule `PLUCK_GAIN_DB` was fitted to: the FD pluck's 300 ms RMS matches the
/// waveguide's unless that would put its peak more than 1 dB over the waveguide's, then the
/// whole table sits 0.4 dB lower (the takes' loudness match).
const PEAK_ALLOW_DB: f64 = 1.0;
const TABLE_OFFSET_DB: f64 = -0.4;

/// Max distance from the level rule over `cases` at `fs`.
fn level_gap(fs: f64, cases: &[(usize, f32)]) -> f64 {
    let mut e = Engine::default();
    e.set_param(Param::Interference, 0.0);
    e.set_param(Param::TensionMod, 0.0);
    e.prepare(fs);
    let mut worst = 0.0f64;
    for &(s, st) in cases {
        let (fd, wg) = (held_rms(&mut e, 1.0, s, st), held_rms(&mut e, 0.0, s, st));
        let d = (fd.0 - wg.0).max(fd.1 - wg.1 - PEAK_ALLOW_DB) - TABLE_OFFSET_DB;
        eprintln!(
            "{fs:.0} string {s} +{st}: FD - waveguide rms {:+.2} peak {:+.2}, off the rule {d:+.2} dB",
            fd.0 - wg.0,
            fd.1 - wg.1
        );
        worst = worst.max(d.abs());
    }
    worst
}

/// Plucks on the FD string are as loud as on the waveguide everywhere on the neck, by the
/// rule above (the level table is fitted at 48 kHz; its residual there is below 0.1 dB).
#[test]
fn pluck_level_matches_the_waveguide() {
    let cases = [
        (0, 0.0),
        (0, 24.0),
        (1, 7.5),
        (2, 12.0),
        (3, 0.0),
        (3, 12.0),
        (3, 19.0),
        (3, 24.0),
        (3, 25.0),
    ];
    let worst = level_gap(48_000.0, &cases);
    assert!(worst <= 0.5, "level gap {worst:.2} dB");
}

/// Every string and semitone at 44.1 and 96 kHz (fit at 48 kHz): within 1.5 dB.
#[test]
#[ignore]
fn pluck_level_sweep_other_rates() {
    let cases: Vec<(usize, f32)> = (0..STRINGS)
        .flat_map(|s| (0..=25).map(move |st| (s, st as f32)))
        .collect();
    for fs in [44_100.0, 96_000.0] {
        let worst = level_gap(fs, &cases);
        eprintln!("{fs:.0}: worst level gap {worst:.2} dB");
        assert!(worst <= 1.5, "{fs}: level gap {worst:.2} dB");
    }
}

// ---------------------------------------------------------------------------------------
// Damping
// ---------------------------------------------------------------------------------------

/// Hold an open string, damp at 0.6 s (amount 1 over the default 30 ms, as the interpreter
/// sends at note off), optionally cancel; returns (drop in the first 50 ms, rate 50..300 ms).
fn damp_response(fs: f64, string: usize, cancel_after_s: Option<f64>) -> (f64, f64) {
    let mut e = fd_engine(fs);
    let mut x = vec![0.0f32; (1.0 * fs) as usize];
    e.apply_gesture(&pluck(string, 0.6));
    let t_off = (0.6 * fs) as usize;
    for chunk in x[..t_off].chunks_mut(BLOCK) {
        e.process(chunk);
    }
    e.apply_gesture(&Gesture::Damp {
        string: string as u8,
        amount: 1.0,
        time_s: 0.03,
    });
    let mut pos = t_off;
    if let Some(c) = cancel_after_s {
        let n = (c * fs) as usize;
        for chunk in x[pos..pos + n].chunks_mut(BLOCK) {
            e.process(chunk);
        }
        pos += n;
        e.apply_gesture(&Gesture::Damp {
            string: string as u8,
            amount: 0.0,
            time_s: 0.03,
        });
    }
    for chunk in x[pos..].chunks_mut(BLOCK) {
        e.process(chunk);
    }
    // Two periods of the fundamental: a fixed window on a 41-110 Hz note beats with the
    // waveform and scatters a 50 ms drop by +-1 dB.
    let w = (2.0 * fs / OPEN_HZ[string]).round() as usize;
    let lvl = |t: f64| {
        let c = t_off + (t * fs) as usize;
        rms_db(&x[c - w / 2..c + w / 2])
    };
    (lvl(0.0) - lvl(0.05), (lvl(0.05) - lvl(0.3)) / 0.25)
}

#[test]
fn damp_matches_the_note_off_targets_and_amount_zero_cancels() {
    for fs in [48_000.0, 96_000.0] {
        // SWAM grid_release: A1 2.3-2.6 dB then 66-73 dB/s, D2 4.0-4.6 dB then 110-120.
        let (d_a, r_a) = damp_response(fs, 1, None);
        let (d_d, r_d) = damp_response(fs, 2, None);
        eprintln!(
            "{fs}: A1 first 50 ms {d_a:.1} dB then {r_a:.0} dB/s; D2 {d_d:.1} dB, {r_d:.0} dB/s"
        );
        assert!((1.8..=4.0).contains(&d_a), "A1 first 50 ms {d_a:.1} dB");
        assert!((2.5..=5.5).contains(&d_d), "D2 first 50 ms {d_d:.1} dB");
        assert!((60.0..=82.0).contains(&r_a), "A1 rate {r_a:.0} dB/s");
        assert!((88.0..=125.0).contains(&r_d), "D2 rate {r_d:.0} dB/s");
        // Cancelled 20 ms in: back to the held decay (open A1 ~15 dB/s).
        let (_, r_c) = damp_response(fs, 1, Some(0.02));
        eprintln!("{fs}: A1 cancelled after 20 ms: {r_c:.1} dB/s");
        assert!(r_c < 22.0, "amount 0 did not cancel: {r_c:.1} dB/s");
    }
}

#[test]
fn low_pressure_contact_gives_a_dead_note() {
    let fs = 48_000.0;
    let s = 1;
    let note = |pressure: f32| {
        let mut c = fd(fs, s);
        let mut x = Vec::new();
        c.gesture(&contact(s, 0, 7.0, pressure, 0.0));
        run(&mut c, 0.01, fs, &mut x);
        x.clear();
        c.gesture(&pluck(s, 0.5));
        run(&mut c, 0.6, fs, &mut x);
        x
    };
    let full = note(1.0);
    let ghost = note(0.15);
    let drop_full = level(&full, fs, 0.05) - level(&full, fs, 0.35);
    let drop_ghost = level(&ghost, fs, 0.05) - level(&ghost, fs, 0.35);
    eprintln!("drop 0.05..0.35 s: pressed {drop_full:.1} dB, ghost {drop_ghost:.1} dB");
    assert!(peak(&ghost) > 0.1 * peak(&full), "ghost note silent");
    assert!(drop_ghost > drop_full + 40.0, "ghost note rings");
}

// ---------------------------------------------------------------------------------------
// Energy balance
// ---------------------------------------------------------------------------------------

/// Plays `script` (time s, gesture) on one string with energy bookkeeping on and returns
/// the report.
/// (time s, gesture) pairs.
type Script = Vec<(f64, Gesture)>;

fn energy_run(fs: f64, string: usize, script: &[(f64, Gesture)], seconds: f64) -> EnergyReport {
    let mut c = fd(fs, string);
    c.track_energy(true);
    let mut k = 0;
    let n = (seconds * fs) as usize;
    for i in 0..n {
        while k < script.len() && (script[k].0 * fs) as usize <= i {
            c.gesture(&script[k].1);
            k += 1;
        }
        let y = c.tick();
        assert!(y.parallel.is_finite());
    }
    c.energy_report()
}

/// The balance H(n+1/2) - H(n-1/2) = W_K - k Q + k P must hold to rounding at every step,
/// H must stay non-negative, and the books must close over the run. W_K (work done by the
/// time-varying contact stiffness) is not sign-definite: it is the energy a moving or
/// pressing finger exchanges with the string, and must stay small next to the pluck input.
///
/// A finger sliding towards the bridge does real work on a vibrating string (for a slow slide
/// the adiabatic invariant H/f is conserved, so H grows with the pitch), so the bound on
/// contact work is `pump`: the largest allowed H as a multiple of the work put in.
fn check_balance(label: &str, r: &EnergyReport, pump: f64) {
    let scale = r.max_energy.max(1e-30);
    eprintln!(
        "{label}: steps {}, max H {:.3e} J, residual {:.1e} of max H, contact work {:+.2e} J \
         (largest step {:.1e}), input {:.3e} J, dissipated {:.3e} J, min H {:.1e}",
        r.steps,
        r.max_energy,
        r.max_residual / scale,
        r.contact_work,
        r.max_step_contact_work,
        r.input,
        r.dissipated,
        r.min_energy
    );
    assert!(r.max_energy > 0.0, "{label}: nothing played");
    assert!(
        r.max_residual <= 1e-9 * scale,
        "{label}: step residual {:.2e} of max H",
        r.max_residual / scale
    );
    assert!(r.min_energy >= -1e-9 * scale, "{label}: negative energy");
    let closing = r.energy - (r.input + r.contact_work - r.dissipated);
    assert!(
        closing.abs() <= 1e-6 * scale,
        "{label}: books do not close ({closing:.2e} J)"
    );
    assert!(
        r.max_energy <= pump * r.input,
        "{label}: H reached {:.2} x the work put in (allowed {pump:.2})",
        r.max_energy / r.input
    );
}

#[test]
fn energy_balance_static_finger() {
    let s = 1;
    let r = energy_run(
        48_000.0,
        s,
        &[(0.0, contact(s, 0, 5.0, 1.0, 0.0)), (0.01, pluck(s, 0.8))],
        1.0,
    );
    check_balance("static finger", &r, 1.0);
    assert_eq!(r.contact_work, 0.0);
}

#[test]
fn energy_balance_with_moving_contacts() {
    let s = 2;
    // (label, script, pump allowance: 1.1 x the adiabatic gain of the highest pitch reached
    // over the pitch at the pluck, or 1.1 when the pitch only falls).
    let up = |semis: f64| 1.1 * (semis / 12.0).exp2();
    let cases: Vec<(&str, Script, f64)> = vec![
        (
            "interrupted slide",
            vec![
                (0.0, contact(s, 0, 2.0, 1.0, 0.0)),
                (0.01, pluck(s, 0.8)),
                (0.2, contact(s, 0, 9.0, 1.0, 0.3)),
                (0.32, contact(s, 0, 4.0, 1.0, 0.2)),
                (0.4, contact(s, 0, 12.0, 1.0, 0.05)),
            ],
            up(10.0),
        ),
        (
            "abrupt landing on a ringing string",
            vec![
                (0.0, pluck(s, 1.0)),
                (0.05, contact(s, 0, 7.0, 1.0, 0.0)),
                (0.3, release(s, 0, 0.0)),
                (0.3005, contact(s, 1, 3.0, 1.0, 0.0)),
            ],
            up(7.0),
        ),
        (
            "pressure changes",
            vec![
                (0.0, contact(s, 0, 5.0, 1.0, 0.0)),
                (0.01, pluck(s, 0.8)),
                (0.2, contact(s, 0, 5.0, 0.3, 0.0)),
                (0.3, contact(s, 0, 5.0, 1.0, 0.0)),
                (0.4, contact(s, 0, 5.0, 0.05, 0.0)),
                (0.5, contact(s, 0, 5.0, 0.9, 0.0)),
            ],
            up(0.0),
        ),
        (
            "hammer-on and pull-off",
            vec![
                (0.0, contact(s, 0, 2.0, 1.0, 0.0)),
                (0.01, pluck(s, 0.8)),
                (
                    0.2,
                    Gesture::Finger {
                        string: s as u8,
                        finger: 1,
                        target: FingerTarget::Contact {
                            semis: 4.0,
                            pressure: 1.0,
                        },
                        travel_s: 0.0,
                        pressure_s: 0.002,
                        impulse: [0.0, 1.0],
                    },
                ),
                (0.4, release(s, 1, 0.6)),
            ],
            up(2.0),
        ),
    ];
    for (label, script, pump) in &cases {
        check_balance(label, &energy_run(48_000.0, s, script, 0.8), *pump);
    }
    // Repeated reversals at the speed limit, both slots, at two rates.
    for fs in [48_000.0, 96_000.0] {
        let mut rng = Rng(0xfd_0001);
        let mut script = vec![(0.0, contact(s, 0, 3.0, 1.0, 0.0)), (0.01, pluck(s, 0.9))];
        let mut t = 0.05;
        while t < 1.0 {
            let slot = rng.below(2) as u8;
            // Pressures stay above the ghost range (a dead note would end the run early),
            // with a re-pluck now and then.
            let g = if rng.below(10) == 0 {
                pluck(s, rng.range(0.3, 1.0) as f32)
            } else if rng.below(6) == 0 {
                release(s, slot, 0.0)
            } else {
                contact(
                    s,
                    slot,
                    rng.range(0.0, 14.0) as f32,
                    rng.range(0.6, 1.0) as f32,
                    rng.range(0.0, 0.05) as f32,
                )
            };
            script.push((t, g));
            t += rng.range(0.005, 0.04);
        }
        check_balance(
            &format!("reversals @ {fs}"),
            &energy_run(fs, s, &script, 1.1),
            up(11.0),
        );
    }
}

// ---------------------------------------------------------------------------------------
// Soak
// ---------------------------------------------------------------------------------------

fn wild(rng: &mut Rng, lo: f64, hi: f64) -> f32 {
    if rng.below(12) == 0 {
        [f32::NAN, f32::INFINITY, f32::NEG_INFINITY, -1e9, 1e9, -0.0][rng.below(6) as usize]
    } else {
        rng.range(lo, hi) as f32
    }
}

fn random_gesture(rng: &mut Rng, s: usize) -> Gesture {
    let string = s as u8;
    match rng.below(10) {
        0..=4 => Gesture::Finger {
            string,
            finger: rng.below(3) as u8, // 2 = out of range, must be ignored
            target: if rng.below(4) == 0 {
                FingerTarget::Released
            } else {
                FingerTarget::Contact {
                    semis: wild(rng, -2.0, 30.0),
                    pressure: wild(rng, -0.2, 1.2),
                }
            },
            travel_s: wild(rng, 0.0, 0.3),
            pressure_s: wild(rng, 0.0, 0.05),
            impulse: [wild(rng, -2.0, 2.0), wild(rng, -2.0, 2.0)],
        },
        5..=7 => Gesture::Pluck {
            string,
            force: wild(rng, -0.1, 1.2),
            pos: wild(rng, -0.1, 1.1),
            angle: wild(rng, 0.0, 1.0),
            load_s: wild(rng, 0.0, 0.02),
        },
        8 => Gesture::Damp {
            string,
            amount: wild(rng, -0.2, 1.2),
            time_s: wild(rng, 0.0, 0.1),
        },
        _ => Gesture::Mute {
            string,
            time_s: wild(rng, 0.0, 0.05),
        },
    }
}

fn soak(seed: u64, fs: f64, seconds: f64) {
    let mut rng = Rng(seed | 1);
    for s in 0..STRINGS {
        let mut c = fd(fs, s);
        let n = (seconds * fs) as usize;
        let mut max = 0.0f64;
        for i in 0..n {
            if i % 64 == 0 {
                let k = match rng.below(20) {
                    0 => rng.below(12),
                    1..=4 => 1,
                    _ => 0,
                };
                for _ in 0..k {
                    c.gesture(&random_gesture(&mut rng, s));
                }
            }
            let y = c.tick().parallel;
            assert!(
                y.is_finite(),
                "non-finite at {i} (seed {seed}, string {s}, {fs})"
            );
            max = max.max(y.abs());
        }
        assert!(
            c.max_displacement() < 0.05,
            "string ran away: {} m (seed {seed})",
            c.max_displacement()
        );
        assert!(max < 4.0, "output {max} (seed {seed}, string {s}, {fs})");
    }
}

#[test]
fn seeded_soak_stays_finite_and_bounded() {
    soak(0x50a6_0001, 44_100.0, 8.0);
    soak(0x50a6_0002, 48_000.0, 8.0);
    soak(0x50a6_0003, 96_000.0, 8.0);
}

#[test]
#[ignore]
fn long_soak() {
    for i in 0..12u64 {
        soak(0x50a6_1000 + i, RATES[(i % 3) as usize], 30.0);
    }
}

/// The engine's NaN guard must never fire with the FD core under a MIDI and parameter storm.
#[test]
fn engine_storm_never_trips_the_nan_guard() {
    for (seed, fs) in [(7u64, 48_000.0), (8, 96_000.0), (9, 44_100.0)] {
        let mut rng = Rng(seed);
        let mut e = fd_engine(fs);
        let mut buf = [0.0f32; BLOCK];
        for b in 0..(15.0 * fs / BLOCK as f64) as usize {
            let k = match rng.below(16) {
                0 => rng.below(20),
                1..=4 => 1,
                _ => 0,
            };
            for _ in 0..k {
                let key = 20 + rng.below(50) as u8;
                let ev = match rng.below(9) {
                    0..=3 => on(key, rng.unit() as f32),
                    4..=7 => off(key, rng.unit() as f32),
                    _ => dsp::MidiEvent::Cc {
                        channel: 0,
                        cc: [1u8, 11, 64][rng.below(3) as usize],
                        value: rng.unit() as f32,
                    },
                };
                e.handle_event(rng.below(BLOCK as u64) as u32, ev);
            }
            if b % 97 == 0 {
                let p = Param::ALL[rng.below(Param::ALL.len() as u64) as usize];
                if p != Param::Core {
                    e.set_param(p, rng.unit() * 2.0);
                }
            }
            e.process(&mut buf);
            assert!(buf.iter().all(|v| v.is_finite() && v.abs() <= 1.0));
        }
        assert_eq!(e.nan_resets(), 0, "NaN guard fired (seed {seed}, {fs})");
    }
}

// ---------------------------------------------------------------------------------------
// Slides
// ---------------------------------------------------------------------------------------

/// 4th-order Butterworth high-pass (two RBJ biquads), in place.
fn highpass(x: &mut [f64], fs: f64, fc: f64) {
    for q in [0.541_196_1, 1.306_563] {
        let w = std::f64::consts::TAU * fc / fs;
        let (sn, cs) = w.sin_cos();
        let al = sn / (2.0 * q);
        let a0 = 1.0 + al;
        let b = [
            (1.0 + cs) / 2.0 / a0,
            -(1.0 + cs) / a0,
            (1.0 + cs) / 2.0 / a0,
        ];
        let a = [-2.0 * cs / a0, (1.0 - al) / a0];
        let (mut x1, mut x2, mut y1, mut y2) = (0.0, 0.0, 0.0, 0.0);
        for v in x.iter_mut() {
            let y = b[0] * *v + b[1] * x1 + b[2] * x2 - a[0] * y1 - a[1] * y2;
            x2 = x1;
            x1 = *v;
            y2 = y1;
            y1 = y;
            *v = y;
        }
    }
}

/// Highest 2 ms RMS above 6 kHz in `x[a..b]`, in dB relative to the full-band RMS of
/// `x[a..b]`.
fn hf_click_db(x: &[f32], fs: f64, a: usize, b: usize) -> f64 {
    let pre = (0.05 * fs) as usize; // let the filter settle
    let mut hp: Vec<f64> = x[a - pre..b].iter().map(|&v| v as f64).collect();
    highpass(&mut hp, fs, 6000.0);
    let hp = &hp[pre..];
    let w = (0.002 * fs) as usize;
    let mut worst = 0.0f64;
    let mut i = 0;
    while i + w <= hp.len() {
        let p = hp[i..i + w].iter().map(|v| v * v).sum::<f64>() / w as f64;
        worst = worst.max(p);
        i += w / 2;
    }
    10.0 * (worst + 1e-30).log10() - rms_db(&x[a..b])
}

/// Instantaneous frequency by heterodyne: demodulate with the nominal trajectory's phase,
/// low-pass with 80 ms Blackman-Harris blocks every 5 ms (main lobe +-50 Hz, so the second
/// partial, at least 55 Hz away, is rejected by > 90 dB), and add the phase slope between
/// blocks to the nominal frequency.
fn heterodyne_track(x: &[f32], nominal: &[f64], fs: f64) -> Vec<f64> {
    let mut ph = 0.0f64;
    let mut zr = Vec::with_capacity(x.len());
    for (v, f) in x.iter().zip(nominal) {
        zr.push((*v as f64 * ph.cos(), -(*v as f64) * ph.sin()));
        ph += std::f64::consts::TAU * f / fs;
    }
    let block = (0.08 * fs) as usize;
    let hop = (0.005 * fs) as usize;
    let win: Vec<f64> = (0..block)
        .map(|i| {
            let t = std::f64::consts::TAU * i as f64 / block as f64;
            0.35875 - 0.48829 * t.cos() + 0.14128 * (2.0 * t).cos() - 0.01168 * (3.0 * t).cos()
        })
        .collect();
    let mut out = Vec::new();
    let mut prev: Option<f64> = None;
    let mut b0 = 0;
    while b0 + block <= x.len() {
        let (mut re, mut im) = (0.0, 0.0);
        for (i, w) in win.iter().enumerate() {
            re += zr[b0 + i].0 * w;
            im += zr[b0 + i].1 * w;
        }
        let p = im.atan2(re);
        if let Some(q) = prev {
            let mut d = p - q;
            while d > std::f64::consts::PI {
                d -= std::f64::consts::TAU;
            }
            while d < -std::f64::consts::PI {
                d += std::f64::consts::TAU;
            }
            let fn_mid = nominal[b0 + block / 2 - hop / 2];
            out.push(fn_mid + d / (std::f64::consts::TAU * hop as f64 / fs));
        }
        prev = Some(p);
        b0 += hop;
    }
    out
}

#[test]
fn slides_are_monotone_and_click_free() {
    let s = 1;
    let mut worst_click = f64::NEG_INFINITY;
    for fs in [48_000.0, 96_000.0] {
        for (from, to, travel) in [(2.0f32, 7.0f32, 0.3f32), (7.0, 2.0, 0.3), (0.5, 12.0, 0.15)] {
            let mut c = fd(fs, s);
            let mut x = Vec::new();
            c.gesture(&contact(s, 0, from, 1.0, 0.0));
            run(&mut c, 0.01, fs, &mut x);
            c.gesture(&pluck(s, 0.8));
            run(&mut c, 0.4, fs, &mut x);
            let start = x.len();
            let mut nominal = vec![c.f0(); start];
            c.gesture(&contact(s, 0, to, 1.0, travel));
            for _ in 0..((travel as f64 + 0.15) * fs) as usize {
                x.push(c.tick().parallel as f32);
                nominal.push(c.f0());
            }
            // The core's own pitch moves one way only.
            let up = to > from;
            for w in nominal[start..].windows(2) {
                assert!(if up { w[1] >= w[0] } else { w[1] <= w[0] });
            }
            // The sound follows it, one way only.
            let a = start - (0.1 * fs) as usize;
            let track = heterodyne_track(&x[a..], &nominal[a..], fs);
            let mut lo = f64::INFINITY;
            let mut hi = 0.0f64;
            for w in track.windows(2) {
                let bad = if up {
                    w[1] < w[0] * 0.995
                } else {
                    w[1] > w[0] * 1.005
                };
                assert!(
                    !bad,
                    "{from}->{to} @ {fs}: pitch went the wrong way {:.2} -> {:.2}",
                    w[0], w[1]
                );
                lo = lo.min(w[1]);
                hi = hi.max(w[1]);
            }
            let span = 12.0 * (hi / lo).log2();
            assert!(
                (span - (to - from).abs() as f64).abs() < 0.5,
                "{from}->{to}: tracked span {span:.2} semis"
            );
            let db = hf_click_db(&x, fs, start, x.len());
            worst_click = worst_click.max(db);
            eprintln!("slide {from}->{to} in {travel} s @ {fs}: HF 2 ms peak {db:.1} dB");
            assert!(db <= -60.0, "{from}->{to} @ {fs}: HF click {db:.1} dB");
        }
    }
    eprintln!("worst slide HF {worst_click:.1} dB re signal");
}

#[test]
fn finger_speed_is_clamped() {
    let fs = 48_000.0;
    let s = 0;
    let mut c = fd(fs, s);
    c.gesture(&contact(s, 0, 0.0, 1.0, 0.0));
    for _ in 0..100 {
        c.tick();
    }
    let x0 = c.calib().unwrap().x_of_semis(0.0);
    let x1 = c.calib().unwrap().x_of_semis(12.0);
    c.gesture(&contact(s, 0, 12.0, 1.0, 0.0)); // "as fast as the core allows"
    let mut t = 0;
    while (c.f0() - OPEN_HZ[s] * 2.0).abs() > 1e-9 {
        c.tick();
        t += 1;
        assert!(t < fs as usize, "slide never arrived");
    }
    let mean_speed = (x1 - x0).abs() / (t as f64 / fs);
    eprintln!(
        "instant octave slide took {:.1} ms, mean {mean_speed:.2} m/s",
        1e3 * t as f64 / fs
    );
    assert!(mean_speed <= MAX_FINGER_SPEED);
}

// ---------------------------------------------------------------------------------------
// Switching cores
// ---------------------------------------------------------------------------------------

#[test]
fn switching_core_while_playing_is_click_free() {
    for fs in [48_000.0, 96_000.0] {
        for (from, to) in [(0.0, 1.0), (1.0, 0.0)] {
            let mut e = Engine::default();
            e.set_param(Param::Core, from);
            e.prepare(fs);
            let mut x = render(&mut e, &[(0.0, on(45, 0.8)), (0.0, on(52, 0.6))], 0.5);
            e.set_param(Param::Core, to);
            let a = x.len();
            let mut buf = [0.0f32; BLOCK];
            for _ in 0..(0.3 * fs) as usize / BLOCK {
                e.process(&mut buf);
                x.extend_from_slice(&buf);
            }
            assert_eq!(e.cores()[1].active(), to as u32);
            let db = hf_click_db(&x, fs, a, a + (0.06 * fs) as usize);
            let base = hf_click_db(&x, fs, a - (0.12 * fs) as usize, a - (0.06 * fs) as usize);
            let l0 = rms_db(&x[a - (0.05 * fs) as usize..a]);
            let l1 = rms_db(&x[a + (0.05 * fs) as usize..a + (0.1 * fs) as usize]);
            eprintln!(
                "core {from}->{to} @ {fs}: HF {db:.1} dB (before {base:.1}), level {l0:.1} -> {l1:.1} dB"
            );
            assert!(db <= -60.0, "switch click {db:.1} dB");
            // The new model replays the finger but cannot know the old one's vibration: the
            // note is re-sounded only by the next pluck. The fade must not gain.
            assert!(l1 < l0 + 1.0);
        }
    }
}

#[test]
fn rapid_core_toggling_stays_finite_and_bounded() {
    let fs = 48_000.0;
    let mut e = engine(fs);
    let mut buf = [0.0f32; BLOCK];
    let mut max = 0.0f32;
    for b in 0..(3.0 * fs) as usize / BLOCK {
        if b % 40 == 0 {
            e.handle_event(0, on(33 + (b / 40 % 24) as u8, 0.9));
        }
        if b % 3 == 0 {
            e.set_param(Param::Core, (b / 3 % 2) as f64);
        }
        e.process(&mut buf);
        for &v in &buf {
            assert!(v.is_finite());
            max = max.max(v.abs());
        }
    }
    assert!(max <= 1.0);
    assert_eq!(e.nan_resets(), 0);
}

/// Keys above the FD string's range (more than `MAX_SEMIS` above the open G) play in tune on
/// the waveguide with the FD core selected, at the waveguide's level, and the next pluck in
/// range goes back to the FD string.
#[test]
fn notes_beyond_the_fd_range_hand_off_to_the_waveguide() {
    let fs = 48_000.0;
    // Written keys (transpose -12): 81, 88, 95, 103 sound 440, 659, 988 and 1568 Hz.
    for key in [81u8, 88, 95, 103] {
        let nominal = midi_hz(key as f64 - 12.0);
        let mut levels = [0.0; 2];
        for core in [1.0, 0.0] {
            let mut e = Engine::default();
            e.set_param(Param::Core, core);
            e.prepare(fs);
            let x = render(&mut e, &[(0.01, on(key, 0.7))], 0.6);
            if core == 1.0 {
                assert_eq!(e.cores()[3].active(), 0, "key {key} not handed off");
            }
            let start = (0.15 * fs) as usize;
            let coarse = yin(&x, fs, start, 0.7 * nominal, 1.4 * nominal).expect("no pitch");
            let len = (0.3 * fs) as usize;
            let f1 = refine_phase(&x, fs, start, len, coarse);
            let f = refine_phase(&x, fs, start, len, f1);
            let c = cents(f, nominal);
            levels[core as usize] = rms_db(&x[(0.06 * fs) as usize..(0.36 * fs) as usize]);
            eprintln!("key {key} core {core}: {f:.2} Hz ({c:+.2} cents)");
            assert!(c.abs() <= 3.0, "key {key} core {core}: {c:+.2} cents");
        }
        assert!(
            (levels[1] - levels[0]).abs() <= 1.0,
            "key {key}: level FD {:.1} vs waveguide {:.1} dB",
            levels[1],
            levels[0]
        );
    }
    // Back in range: the next pluck plays on the FD string, in tune.
    let mut e = fd_engine(fs);
    let x = render(
        &mut e,
        &[
            (0.01, on(90, 0.7)),
            (0.3, off(90, 0.5)),
            (0.35, on(67, 0.7)),
        ],
        1.2,
    );
    assert_eq!(e.cores()[3].active(), 1);
    let f = measure_f0(&x, fs, 0.6, 0.5).expect("no pitch");
    let c = cents(f, midi_hz(55.0));
    eprintln!("back in range: {c:+.2} cents");
    assert!(c.abs() <= 2.0);
}

/// Alternating notes in and out of the FD range faster than the crossfade: every switch
/// reverses the fade, nothing is cut, and the output stays finite and bounded.
#[test]
fn rapid_range_hand_offs_stay_finite_and_bounded() {
    let fs = 48_000.0;
    let mut e = Engine::default();
    e.set_param(Param::Core, 1.0);
    e.prepare(fs);
    let mut ev = Vec::new();
    for i in 0..120 {
        let t = 0.01 + i as f64 * 0.012;
        let key = if i % 2 == 0 { 78 } else { 84 + (i % 7) as u8 };
        ev.push((t, on(key, 0.9)));
        ev.push((t + 0.011, off(key, 0.5)));
    }
    let x = render(&mut e, &ev, 2.5);
    assert!(x.iter().all(|v| v.is_finite()));
    assert!(peak(&x) <= 1.0);
    assert_eq!(e.nan_resets(), 0);
}

/// A ringing note decays until the silence cut zeroes the state, so the core never runs on
/// denormal-sized values and costs nothing when quiet.
#[test]
fn decayed_string_goes_silent() {
    let fs = 48_000.0;
    let s = 0;
    let mut c = fd(fs, s);
    c.gesture(&pluck(s, 1.0));
    let mut t = 0;
    while !c.is_silent() {
        c.tick();
        t += 1;
        assert!(t < (40.0 * fs) as usize, "open E still ringing after 40 s");
    }
    eprintln!("open E silent after {:.1} s", t as f64 / fs);
    for _ in 0..1000 {
        assert_eq!(c.tick().parallel, 0.0);
    }
}
