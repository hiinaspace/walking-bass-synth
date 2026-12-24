//! Core 2, the string coupled to a moving bridge: bounded and decaying under the hardest use,
//! exactly silent afterwards, in tune through slides and the same at any block
//! size. Its cost is in `coupled_cpu.rs`.

mod common;
use common::*;
use dsp::gesture::{FingerTarget, Gesture, OPEN_HZ};
use dsp::{Engine, MidiEvent, Param};

fn coupled(fs: f64) -> Engine {
    let mut e = engine(fs);
    e.set_param(Param::Core, 2.0);
    e
}

fn run(e: &mut Engine, seconds: f64) -> Vec<f32> {
    let mut x = vec![0.0; (seconds * e.sample_rate()) as usize];
    x.chunks_mut(BLOCK).for_each(|b| e.process(b));
    x
}

fn finger(string: u8, semis: f32, travel_s: f32) -> Gesture {
    Gesture::Finger {
        string,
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

fn pluck(string: u8, force: f32) -> Gesture {
    Gesture::Pluck {
        string,
        force,
        pos: 0.15,
        angle: 0.0,
        load_s: 0.005,
    }
}

fn rms(x: &[f32]) -> f64 {
    (x.iter().map(|&v| (v as f64).powi(2)).sum::<f64>() / x.len() as f64).sqrt()
}

#[test]
fn full_force_everywhere_stays_bounded_and_dies_away() {
    // Default contact, then the most contact and tension the controls allow.
    let cases = [44_100.0, 48_000.0, 96_000.0].map(|f| [(f, 0.8, 0.0), (f, 1.0, 1.0)]);
    for (fs, fbi, tmod) in cases.into_iter().flatten().chain([(192_000.0, 1.0, 1.0)]) {
        let mut e = coupled(fs);
        e.set_param(Param::Interference, fbi);
        e.set_param(Param::TensionMod, tmod);
        e.set_param(Param::Decay, 1e3); // clamped to the longest the parameter allows
        for i in 0..40u32 {
            for s in 0..4u8 {
                e.apply_gesture(&finger(s, ((i * 7 + s as u32 * 5) % 24) as f32, 0.02));
                e.apply_gesture(&pluck(s, 1.0));
            }
            let x = run(&mut e, 0.05);
            assert!(x.iter().all(|v| v.is_finite() && v.abs() <= 1.0));
            assert!(rms(&x) > 1e-2, "{fs}: too quiet");
        }
        let mut last = f64::INFINITY;
        for _ in 0..4 {
            let r = rms(&run(&mut e, 1.0));
            assert!(r <= last * 1.02, "{fs}: grew from {last} to {r}");
            last = r;
        }
        assert_eq!(e.nan_resets(), 0);
    }
}

#[test]
fn silence_after_note_off_is_exact_zero() {
    for (fs, fbi) in [(48_000.0, 0.8), (48_000.0, 1.0), (96_000.0, 1.0)] {
        let mut e = coupled(fs);
        e.set_param(Param::Interference, fbi);
        for key in [40u8, 47, 55, 62] {
            let on = MidiEvent::NoteOn {
                channel: 0,
                key,
                velocity: 1.0,
            };
            e.handle_event(0, on);
            assert!(rms(&run(&mut e, 0.4)) > 1e-3);
            let off = MidiEvent::NoteOff {
                channel: 0,
                key,
                velocity: 0.5,
            };
            e.handle_event(0, off);
            run(&mut e, 0.2);
        }
        let x = run(&mut e, 25.0);
        let tail = &x[x.len() - (fs as usize)..];
        assert!(tail.iter().all(|&v| v == 0.0), "{fs}: {}", rms(tail));
    }
}

/// Pitch before and after a slide up a fourth, within 16 cents of tempered pitch (the body pulls
/// notes near its resonances; the recordings of the real bass scatter by more).
#[test]
fn slides_land_in_tune() {
    let fs = 48_000.0;
    let mut worst: f64 = 0.0;
    for s in 0..4u8 {
        for start in [2.0f32, 5.0] {
            let mut e = coupled(fs);
            e.apply_gesture(&finger(s, start, 0.0));
            run(&mut e, 0.05);
            e.apply_gesture(&pluck(s, 0.6));
            run(&mut e, 0.15);
            let a = run(&mut e, 1.0);
            e.apply_gesture(&finger(s, start + 5.0, 0.1));
            run(&mut e, 0.2);
            let b = run(&mut e, 1.0);
            for (x, semis) in [(&a, start), (&b, start + 5.0)] {
                let f = OPEN_HZ[s as usize] * 2f64.powf(semis as f64 / 12.0);
                assert!(rms(x) > 1e-4);
                let c = cents_off(x, fs, f, 60);
                worst = worst.max(c.abs());
                assert!(c.abs() < 16.0, "string {s} at {semis}: {c:.1} cents");
            }
        }
    }
    eprintln!("worst pitch error {worst:.1} cents");
}

/// Halfway through a slow slide the pitch is on its way, not at either end.
#[test]
fn slides_pass_through_the_middle() {
    let fs = 48_000.0;
    let mut e = coupled(fs);
    e.apply_gesture(&finger(3, 2.0, 0.0));
    run(&mut e, 0.05);
    e.apply_gesture(&pluck(3, 0.8));
    run(&mut e, 0.1);
    e.apply_gesture(&finger(3, 8.0, 0.8));
    run(&mut e, 0.35);
    let x = run(&mut e, 0.1);
    assert!(rms(&x) > 1e-4);
    let c = cents_off(&x, fs, OPEN_HZ[3] * 2f64.powf(5.0 / 12.0), 700);
    assert!(c.abs() < 150.0, "{c:.0} cents from the middle");
}

/// Choosing core 2 keeps the hand where it is, and leaves nothing of the old core sounding.
#[test]
fn switching_keeps_the_finger_and_cuts_the_sound() {
    let fs = 48_000.0;
    for from in [0.0, 1.0] {
        let mut e = engine(fs);
        e.set_param(Param::Core, from);
        e.apply_gesture(&finger(1, 7.0, 0.0));
        e.apply_gesture(&pluck(1, 0.8));
        assert!(rms(&run(&mut e, 0.3)) > 1e-3);
        e.set_param(Param::Core, 2.0);
        assert!(run(&mut e, 0.1).iter().all(|&v| v == 0.0), "from {from}");
        e.apply_gesture(&pluck(1, 0.6));
        run(&mut e, 0.15);
        let x = run(&mut e, 1.0);
        assert!(rms(&x) > 1e-4);
        let c = cents_off(&x, fs, OPEN_HZ[1] * 2f64.powf(7.0 / 12.0), 60);
        assert!(c.abs() < 16.0, "from {from}: {c:.1} cents");
        // And back: silent until the next pluck.
        e.set_param(Param::Core, from);
        assert!(run(&mut e, 0.1).iter().all(|&v| v == 0.0), "to {from}");
    }
}

/// The finger's noise is as loud right after a note-off as on a note alone.
#[test]
fn a_note_off_does_not_quieten_the_next_pluck() {
    let click = |off: bool| {
        let mut e = coupled(48_000.0);
        let ev = |key, on| match on {
            true => MidiEvent::NoteOn {
                channel: 0,
                key,
                velocity: 0.8,
            },
            false => MidiEvent::NoteOff {
                channel: 0,
                key,
                velocity: 0.5,
            },
        };
        if off {
            e.handle_event(0, ev(41, true));
            run(&mut e, 0.4);
            e.handle_event(0, ev(41, false));
            run(&mut e, 0.02);
        }
        e.handle_event(0, ev(50, true));
        let x = run(&mut e, 0.06);
        // Third difference: only the noise is left.
        let d: Vec<f32> = x
            .windows(4)
            .map(|w| w[3] - 3.0 * w[2] + 3.0 * w[1] - w[0])
            .collect();
        rms(&d)
    };
    let db = 20.0 * (click(true) / click(false)).log10();
    assert!(db.abs() < 3.0, "{db:.1} dB");
}

#[test]
fn reset_stops_the_knock() {
    let mut e = coupled(48_000.0);
    e.apply_gesture(&pluck(0, 1.0));
    e.process(&mut [0.0; 12]);
    e.reset();
    assert!(run(&mut e, 0.1).iter().all(|&v| v == 0.0));
}

/// Fine search for the strongest pitch near `f`, over its first four partials.
fn cents_off(x: &[f32], fs: f64, f: f64, half_cents: i32) -> f64 {
    let power = |f: f64| {
        let (mut re, mut im) = (0.0, 0.0);
        for (i, &v) in x.iter().enumerate() {
            let w = 0.5 - 0.5 * (std::f64::consts::TAU * i as f64 / x.len() as f64).cos();
            let (s, c) = (std::f64::consts::TAU * f * i as f64 / fs).sin_cos();
            re += v as f64 * w * c;
            im += v as f64 * w * s;
        }
        re * re + im * im
    };
    let (mut best, mut at) = (0.0, 0.0);
    for i in -half_cents..=half_cents {
        let c = i as f64 * 0.5;
        let g = f * 2f64.powf(c / 1200.0);
        let p: f64 = (1..=4).map(|k| power(g * k as f64)).sum();
        if p > best {
            (best, at) = (p, c);
        }
    }
    at
}

#[test]
fn output_does_not_depend_on_block_size() {
    let go = |block: usize| {
        let mut e = coupled(48_000.0);
        let on = MidiEvent::NoteOn {
            channel: 0,
            key: 45,
            velocity: 0.8,
        };
        e.handle_event(0, on);
        let mut x = vec![0.0f32; 24_000];
        x.chunks_mut(block).for_each(|b| e.process(b));
        x
    };
    assert!(rms(&go(64)) > 1e-3);
    assert_eq!(go(64), go(1));
    assert_eq!(go(64), go(777));
}

/// Eight plucks of one note, each from a string at rest, and the end of a long tail.
fn eight_plucks(e: &mut Engine) -> (Vec<Vec<f32>>, Vec<f32>) {
    let damp = |amount: f32| Gesture::Damp {
        string: 0,
        amount,
        time_s: 0.02,
    };
    let notes = (0..8)
        .map(|_| {
            e.apply_gesture(&damp(0.0));
            e.apply_gesture(&pluck(0, 0.8));
            let x = run(e, 0.1);
            e.apply_gesture(&damp(4.0));
            run(e, 1.5);
            x
        })
        .collect();
    let x = run(e, 25.0);
    (notes, x[x.len() - 1000..].to_vec())
}

/// Spread (standard deviation, dB) of the energy above the low partials in the first 15 ms.
fn onset_spread(notes: &[Vec<f32>]) -> f64 {
    let db: Vec<f64> = notes
        .iter()
        .map(|x| {
            let d: Vec<f32> = x[..720].windows(2).map(|w| w[1] - w[0]).collect();
            20.0 * rms(&d).log10()
        })
        .collect();
    let m = db.iter().sum::<f64>() / db.len() as f64;
    (db.iter().map(|v| (v - m).powi(2)).sum::<f64>() / db.len() as f64).sqrt()
}

#[test]
fn pluck_variation_makes_plucks_differ_and_repeats_after_reset() {
    let with = |v: f64| {
        let mut e = coupled(48_000.0);
        e.set_param(Param::Humanize, 1.0);
        e.set_param(Param::PluckVariation, v);
        let first = eight_plucks(&mut e);
        e.reset();
        assert_eq!(
            first,
            eight_plucks(&mut e),
            "amount {v}: not the same after a reset"
        );
        assert!(
            first.1.iter().all(|&v| v == 0.0),
            "amount {v}: never silent"
        );
        onset_spread(&first.0)
    };
    let (none, full) = (with(0.0), with(1.0));
    assert!(
        full > 2.0 * none,
        "spread {none:.2} dB at 0, {full:.2} at 1"
    );
}

/// Hard plucks on every string at the extremes of the controls stay bounded and end.
#[test]
fn pluck_variation_is_stable() {
    for fs in [44_100.0, 96_000.0] {
        let mut e = coupled(fs);
        e.set_param(Param::Humanize, 2.0);
        e.set_param(Param::PluckVariation, 1.0);
        e.set_param(Param::Interference, 1.0);
        for i in 0..80u32 {
            e.set_param(Param::PluckPos, if i % 2 == 0 { 0.02 } else { 0.5 });
            e.apply_gesture(&pluck((i % 4) as u8, 1.0));
            assert!(
                run(&mut e, 0.06)
                    .iter()
                    .all(|v| v.is_finite() && v.abs() <= 1.0)
            );
        }
        assert_eq!(e.nan_resets(), 0);
    }
}

/// `line` (key, velocity), a pluck every 0.3 s, then rest until the synth is exactly silent.
fn play_line(e: &mut Engine, line: &[(u8, f32)]) -> Vec<f32> {
    let mut out = Vec::new();
    for &(key, vel) in line {
        e.handle_event(5, on(key, vel));
        out.extend(run(e, 0.25));
        e.handle_event(9, off(key, 0.5));
        out.extend(run(e, 0.05));
    }
    out.extend(run(e, 26.0));
    assert!(
        out[out.len() - 1000..].iter().all(|&v| v == 0.0),
        "not silent"
    );
    out
}

const LINE: [(u8, f32); 6] = [
    (41, 0.8),
    (45, 0.6),
    (45, 0.6),
    (48, 0.3),
    (52, 0.9),
    (45, 0.6),
];

/// Humanize off: a line sounds the same whatever random numbers were used before it, on any core
/// and with pluck variation up. (The past must leave the left hand in the same places: where it
/// rests on the other strings is part of the instrument's state and is heard, about 30 dB down
/// on core 2.)
#[test]
fn humanize_off_depends_only_on_the_notes() {
    for core in [0.0, 1.0, 2.0] {
        let mut e = engine(48_000.0);
        e.set_param(Param::Core, core);
        e.set_param(Param::PluckVariation, 1.0);
        play_line(&mut e, &LINE);
        let a = play_line(&mut e, &LINE);
        // Another past: random numbers used up, by other forces and pluck positions.
        e.set_param(Param::Humanize, 2.0);
        play_line(&mut e, &LINE[..3]);
        play_line(&mut e, &LINE);
        e.set_param(Param::Humanize, 0.0);
        assert!(
            a == play_line(&mut e, &LINE),
            "core {core}: changed by its past"
        );
        // The parameter it would have varied still works from outside.
        e.set_param(Param::PluckPos, 0.3);
        assert!(
            a != play_line(&mut e, &LINE),
            "core {core}: pluck position ignored"
        );
    }
}

/// Humanize on: two passes differ, and a render from a reset still repeats.
#[test]
fn humanize_on_varies_and_repeats_after_reset() {
    let mut e = coupled(48_000.0);
    e.set_param(Param::Humanize, 1.0);
    let a = play_line(&mut e, &LINE);
    assert!(a != play_line(&mut e, &LINE));
    e.reset();
    assert!(a == play_line(&mut e, &LINE));
}
