//! The finite-difference core's nonlinear forces (round 5): fingerboard contact, pluck
//! direction and tension modulation. Boundedness under adversarial drive, exact silence,
//! sustained tuning, level independent of the note before, block-size independence, the
//! fbi 0 / tmod 0 reduction, the energy balance of the SAV step, and the real-time cost.

mod common;
use common::*;
use dsp::fd::Fd;
use dsp::gesture::{CoreParam, FingerTarget, Gesture, OPEN_HZ, StringCore, Tunable};
use dsp::{Engine, MidiEvent, Param};

const RATES: [f64; 3] = [44_100.0, 48_000.0, 96_000.0];
/// Lowest and highest keys the engine plays (open E; G string at 24 semitones).
const KEY_LO: u8 = 40;
const KEY_HI: u8 = 79;

fn engine_fd(fs: f64) -> Engine {
    let mut e = engine(fs);
    e.set_param(Param::Core, 1.0);
    e
}

/// Render with a given block size (events at sample offsets inside blocks).
fn render_blocks(
    e: &mut Engine,
    events: &[(f64, MidiEvent)],
    seconds: f64,
    block: usize,
) -> Vec<f32> {
    let fs = e.sample_rate();
    let n = (seconds * fs).round() as usize;
    let mut ev: Vec<(usize, MidiEvent)> = events
        .iter()
        .map(|&(t, e)| ((t * fs).round() as usize, e))
        .collect();
    ev.sort_by_key(|x| x.0);
    let mut out = vec![0.0f32; n];
    let (mut k, mut pos) = (0, 0);
    while pos < n {
        let len = block.min(n - pos);
        while k < ev.len() && ev[k].0 < pos + len {
            e.handle_event(ev[k].0.saturating_sub(pos) as u32, ev[k].1);
            k += 1;
        }
        e.process(&mut out[pos..pos + len]);
        pos += len;
    }
    out
}

fn contact(string: usize, semis: f32, travel_s: f32) -> Gesture {
    Gesture::Finger {
        string: string as u8,
        finger: 0,
        target: FingerTarget::Contact {
            semis,
            pressure: 1.0,
        },
        travel_s,
        pressure_s: 0.005,
        impulse: [0.0; 2],
    }
}

fn release(string: usize) -> Gesture {
    Gesture::Finger {
        string: string as u8,
        finger: 0,
        target: FingerTarget::Released,
        travel_s: 0.0,
        pressure_s: 0.005,
        impulse: [0.0; 2],
    }
}

fn pluck(string: usize, force: f32, pos: f32) -> Gesture {
    Gesture::Pluck {
        string: string as u8,
        force,
        pos,
        angle: 0.0,
        load_s: 0.003,
    }
}

fn core(fs: f64, string: usize, fbi: f64, tmod: f64, dir: f64) -> Fd {
    let mut c = Fd::new();
    c.prepare(fs, OPEN_HZ[string]);
    c.set_core_param(CoreParam::Interference, fbi);
    c.set_core_param(CoreParam::TensionMod, tmod);
    c.set_core_param(CoreParam::PluckDir, dir);
    c
}

fn is_subnormal(x: f32) -> bool {
    x != 0.0 && x.abs() < f32::MIN_POSITIVE
}

/// Maximum plucks every 30 ms for 20 s, alternating near and far from the bridge, on the
/// lowest note (open E) and the highest (G string at 24 semitones), with the board fully in
/// (fbi 1), every pluck toward it (pluckdir 1) and full tension modulation (tmod 1), at 44.1,
/// 48 and 96 kHz. The core's own energy books must balance step by step, its energy must
/// never exceed what the plucks and the finger put in, and every output must be finite.
#[test]
fn adversarial_plucks_stay_bounded_on_the_core() {
    for &fs in &RATES {
        for (s, semis) in [(0usize, 0.0f32), (3, 24.0)] {
            let mut c = core(fs, s, 1.0, 1.0, 1.0);
            c.track_energy(true);
            if semis > 0.0 {
                c.gesture(&contact(s, semis, 0.0));
            }
            let every = (0.03 * fs) as usize;
            let mut peak = 0.0f64;
            for i in 0..(20.0 * fs) as usize {
                if i % every == every / 2 {
                    let far = (i / every) % 2 == 1;
                    c.gesture(&pluck(s, 1.0, if far { 0.45 } else { 0.08 }));
                }
                let b = c.tick();
                for v in [b.parallel, b.normal] {
                    assert!(v.is_finite(), "fs {fs} string {s}: non-finite at {i}");
                    peak = peak.max(v.abs());
                }
            }
            let r = c.energy_report();
            eprintln!(
                "fs {fs} string {s}: max H {:.3e} J, input {:.3e} J, finger work {:.3e} J, \
                 max residual {:.2e} J, peak bridge force {peak:.2} N",
                r.max_energy, r.input, r.contact_work, r.max_residual
            );
            assert!(r.max_energy.is_finite() && r.min_energy >= -1e-12);
            assert!(
                r.max_energy <= r.input + r.contact_work.max(0.0) + 1e-9,
                "fs {fs} string {s}: H {:.3e} > input {:.3e}",
                r.max_energy,
                r.input
            );
            assert!(
                r.max_residual <= 1e-9 * r.max_energy.max(1e-6),
                "fs {fs} string {s}: residual {:.3e}",
                r.max_residual
            );
        }
    }
}

/// The same drive through the engine: alternating maximum-velocity notes on the lowest and
/// highest keys every 30 ms for 20 s, fbi, pluckdir and tmod at 1, at three rates. Output is
/// finite, inside [-1, 1] and never subnormal.
#[test]
fn adversarial_notes_stay_finite_in_the_engine() {
    for &fs in &RATES {
        let mut e = engine_fd(fs);
        for p in [Param::Interference, Param::PluckDir, Param::TensionMod] {
            e.set_param(p, 1.0);
        }
        let mut ev = Vec::new();
        let mut prev: Option<u8> = None;
        for i in 0..(20.0 / 0.03) as usize {
            let t = i as f64 * 0.03;
            let key = if i % 2 == 0 { KEY_LO } else { KEY_HI };
            if let Some(k) = prev {
                ev.push((t, off(k, 0.5)));
            }
            ev.push((t, on(key, 1.0)));
            prev = Some(key);
        }
        let x = render(&mut e, &ev, 20.5);
        let peak = x.iter().fold(0.0f32, |m, v| m.max(v.abs()));
        eprintln!("fs {fs}: engine peak {peak:.3}");
        assert!(x.iter().all(|v| v.is_finite() && v.abs() <= 1.0));
        assert!(!x.iter().any(|&v| is_subnormal(v)));
    }
}

/// After a note-off the output decays to exact zero (not a subnormal tail), with the
/// default board and tension modulation and with both at maximum.
#[test]
fn silence_after_note_off_is_exact_zero() {
    for full in [false, true] {
        let fs = 48_000.0;
        let mut e = engine_fd(fs);
        if full {
            for p in [Param::Interference, Param::PluckDir, Param::TensionMod] {
                e.set_param(p, 1.0);
            }
        }
        let ev = [
            (0.0, on(49, 1.0)),
            (0.8, off(49, 0.5)),
            (1.0, on(KEY_LO, 1.0)),
            (1.6, off(KEY_LO, 0.5)),
        ];
        let x = render(&mut e, &ev, 14.0);
        assert!(!x.iter().any(|&v| is_subnormal(v)), "subnormal output");
        let last = x.iter().rposition(|&v| v != 0.0).unwrap_or(0) as f64 / fs;
        eprintln!("full {full}: last non-zero sample at {last:.2} s");
        assert!(last < 12.0, "still sounding at {last:.2} s");
    }
}

/// A note's level does not depend on the note before it. Round 5's first build played the
/// first G-string note after a high G-string note about 30 dB quiet and nearly linear: the
/// nut-side strip and the leaving finger still stopped the string while the pluck loaded.
/// Each note is compared with the same note played alone, 0.1-0.3 s after its onset.
#[test]
fn a_note_after_a_high_note_keeps_its_level() {
    let fs = 48_000.0;
    let level = |x: &[f32], t0: f64| {
        let (a, b) = (((t0 + 0.1) * fs) as usize, ((t0 + 0.3) * fs) as usize);
        let p = x[a..b]
            .iter()
            .map(|&v| (v as f64) * (v as f64))
            .sum::<f64>()
            / (b - a) as f64;
        10.0 * p.max(1e-30).log10()
    };
    let mut bad = Vec::new();
    for (first, second) in [(79u8, 60u8), (79, 59), (77, 57), (74, 55)] {
        let vel = 120.0 / 127.0;
        let mut e = engine_fd(fs);
        let alone = render(&mut e, &[(0.0, on(second, vel))], 0.5);
        let mut e = engine_fd(fs);
        let ev = [
            (0.0, on(first, vel)),
            (2.0, off(first, 0.5)),
            (2.4, on(second, vel)),
        ];
        let after = render(&mut e, &ev, 2.9);
        let d = level(&after, 2.4) - level(&alone, 0.0);
        eprintln!("{first} then {second}: {d:+.2} dB against {second} alone");
        if d.abs() > 1.5 {
            bad.push(format!("{first} then {second}: {d:+.2} dB"));
        }
    }
    assert!(bad.is_empty(), "{bad:#?}");
}

/// Sustained pitch, 0.5-1.5 s after the pluck, within 3 cents of equal temperament at
/// velocity 30 and 5 cents at velocity 120, on every key of every string's range.
#[test]
fn sustained_pitch_is_tempered_at_soft_and_hard_velocities() {
    let fs = 48_000.0;
    let mut worst = [(0.0f64, 0u8); 2];
    let mut bad = Vec::new();
    for key in KEY_LO..=KEY_HI {
        for (i, (vel, lim)) in [(30.0f32, 3.0), (120.0, 5.0)].into_iter().enumerate() {
            let mut e = engine_fd(fs);
            let x = render(&mut e, &[(0.0, on(key, vel / 127.0))], 1.6);
            let f = measure_f0(&x, fs, 0.5, 1.0).expect("no pitch");
            let c = cents(f, midi_hz(key as f64 - 12.0));
            if c.abs() > worst[i].0.abs() {
                worst[i] = (c, key);
            }
            if c.abs() > lim {
                bad.push(format!("key {key} vel {vel}: {c:+.2} cents"));
            }
        }
    }
    eprintln!(
        "worst sustained pitch: vel 30 {:+.2} cents (key {}), vel 120 {:+.2} cents (key {})",
        worst[0].0, worst[0].1, worst[1].0, worst[1].1
    );
    assert!(bad.is_empty(), "{bad:#?}");
}

/// The FD core renders the same samples for block sizes 1, 64 and 480, through legato notes,
/// slides and a hard open E: at the defaults, and with tension modulation on (its default is
/// 0).
#[test]
fn fd_output_is_block_size_independent() {
    let fs = 48_000.0;
    let ev = [
        (0.0, on(45, 0.9)),
        (0.3, on(47, 0.7)),
        (0.31, off(45, 0.5)),
        (0.6, on(52, 1.0)),
        (0.62, off(47, 0.5)),
        (1.0, off(52, 0.5)),
        (1.05, on(KEY_LO, 1.0)),
        (1.5, on(61, 0.4)),
        (1.9, off(KEY_LO, 0.5)),
        (2.4, off(61, 0.5)),
    ];
    for tmod in [None, Some(0.5)] {
        let make = || {
            let mut e = engine_fd(fs);
            if let Some(t) = tmod {
                e.set_param(Param::TensionMod, t);
            }
            e
        };
        let runs: Vec<Vec<f32>> = [1usize, 64, 480]
            .iter()
            .map(|&b| render_blocks(&mut make(), &ev, 3.5, b))
            .collect();
        for (i, b) in [64, 480].iter().enumerate() {
            let d = runs[0]
                .iter()
                .zip(&runs[i + 1])
                .fold(0.0f32, |m, (a, c)| m.max((a - c).abs()));
            assert!(
                d == 0.0,
                "tmod {tmod:?}: block {b} differs from block 1 by {d:.3e}"
            );
        }
    }
}

/// With the board and tension modulation off (fbi 0, tmod 0) the core reduces to the
/// round-4 linear string. The fixture is the round-4 core's bridge force for an open A pluck
/// (force 0.6, 48 kHz, 0.25 s), rendered from the round-4 source. Open A is the case whose
/// losses round 5 did not refit (stopped notes have triple the frequency-dependent loss, and
/// open E's upper decay changed). Stated tolerance: 1e-6 of the peak, sample by sample.
#[test]
fn fbi_zero_tmod_zero_reproduces_the_round_4_core() {
    let raw = include_bytes!("fixtures/r4_fd_open_a.f32");
    let want: Vec<f32> = raw
        .as_chunks::<4>()
        .0
        .iter()
        .map(|&b| f32::from_le_bytes(b))
        .collect();
    let mut c = core(48_000.0, 1, 0.0, 0.0, 0.3);
    let got: Vec<f32> = (0..want.len())
        .map(|i| {
            if i == 48 {
                c.gesture(&pluck(1, 0.6, 0.22));
            }
            c.tick().parallel as f32
        })
        .collect();
    let peak = want.iter().fold(0.0f32, |m, v| m.max(v.abs()));
    let d = want
        .iter()
        .zip(&got)
        .fold(0.0f32, |m, (a, b)| m.max((a - b).abs()));
    eprintln!(
        "fbi 0 / tmod 0 vs round 4: max difference {:.3e} of peak",
        d / peak
    );
    assert!(
        peak > 0.0 && d <= 1e-6 * peak,
        "differs by {:.3e} of peak",
        d / peak
    );
}

/// Energy balance of the SAV step with the board and tension modulation on, through hard
/// plucks, a stopped note, slides up and down, a finger leaving and an abrupt landing on a
/// ringing open string. The books balance every step, and the energy never exceeds the
/// plucks' input plus the finger's own work.
#[test]
fn sav_energy_balances_with_board_and_tension() {
    let fs = 48_000.0;
    let s = 2;
    for (fbi, tmod) in [(0.8, 0.25), (1.0, 1.0)] {
        let mut c = core(fs, s, fbi, tmod, 1.0);
        c.track_energy(true);
        let script = [
            (0.0, contact(s, 2.0, 0.0)),
            (0.01, pluck(s, 1.0, 0.22)),
            (0.2, contact(s, 9.0, 0.3)),
            (0.32, contact(s, 4.0, 0.2)),
            (0.4, contact(s, 12.0, 0.05)),
            (0.7, pluck(s, 1.0, 0.1)),
            (0.9, release(s)),
            (0.95, pluck(s, 1.0, 0.22)),
            (1.1, contact(s, 5.0, 0.0)),
        ];
        let mut k = 0;
        for i in 0..(1.6 * fs) as usize {
            while k < script.len() && (script[k].0 * fs) as usize <= i {
                c.gesture(&script[k].1);
                k += 1;
            }
            assert!(c.tick().parallel.is_finite());
        }
        let r = c.energy_report();
        eprintln!(
            "fbi {fbi} tmod {tmod}: max H {:.3e} J, input {:.3e} J, finger work {:.3e} J, \
             dissipated {:.3e} J, max residual {:.2e} J",
            r.max_energy, r.input, r.contact_work, r.dissipated, r.max_residual
        );
        assert!(r.max_residual <= 1e-9 * r.max_energy, "{r:?}");
        assert!(
            r.max_energy <= r.input + r.contact_work.max(0.0) + 1e-9,
            "{r:?}"
        );
    }
}

/// Real-time cost: the FD core with all four strings ringing and sliding, as a share of a
/// 64-sample block, at 48 and 96 kHz (mean over 6 s after 1 s of warm-up). Target under 30%
/// of the block at 48 kHz. Release builds only.
#[test]
fn fd_cpu_share_of_a_block() {
    if cfg!(debug_assertions) {
        return;
    }
    let mut share = Vec::new();
    for fs in [48_000.0, 96_000.0] {
        let mut e = engine_fd(fs);
        let mut buf = [0.0f32; BLOCK];
        let blocks = (7.0 * fs / BLOCK as f64) as usize;
        let warm = (fs / BLOCK as f64) as usize;
        let pluck_every = (0.5 * fs / BLOCK as f64) as usize;
        let slide_every = (0.3 * fs / BLOCK as f64) as usize;
        let mut up = [true; 4];
        let mut total = 0.0f64;
        for b in 0..blocks {
            for (s, up) in up.iter_mut().enumerate() {
                if b % slide_every == s {
                    *up = !*up;
                    e.apply_gesture(&contact(s, if *up { 9.0 } else { 2.0 }, 0.25));
                }
                if b % pluck_every == s {
                    e.apply_gesture(&pluck(s, 0.86, 0.22));
                }
            }
            let t = std::time::Instant::now();
            e.process(&mut buf);
            if b >= warm {
                total += t.elapsed().as_secs_f64();
            }
            std::hint::black_box(&buf);
        }
        let mean = total / (blocks - warm) as f64;
        share.push(mean / (BLOCK as f64 / fs));
    }
    eprintln!(
        "FD core, 4 strings: {:.1}% of a 64-sample block at 48 kHz, {:.1}% at 96 kHz",
        100.0 * share[0],
        100.0 * share[1]
    );
    assert!(share[0] < 0.30, "{:.1}% at 48 kHz", 100.0 * share[0]);
}
