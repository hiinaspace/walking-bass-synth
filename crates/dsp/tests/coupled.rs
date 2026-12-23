//! Core 2, the string coupled to a moving bridge: bounded and decaying under the hardest use,
//! exactly silent afterwards, in tune through slides, the same at any block size, and its cost.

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
    for (fs, fbi, tmod) in [
        (48_000.0, 0.8, 0.0),
        (48_000.0, 1.0, 1.0),
        (96_000.0, 1.0, 1.0),
    ] {
        let mut e = coupled(fs);
        e.set_param(Param::Interference, fbi);
        e.set_param(Param::TensionMod, tmod);
        for key in [40u8, 47, 55, 62] {
            let on = MidiEvent::NoteOn {
                channel: 0,
                key,
                velocity: 1.0,
            };
            e.handle_event(0, on);
            run(&mut e, 0.4);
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
                let c = cents_off(x, fs, f);
                worst = worst.max(c.abs());
                assert!(c.abs() < 16.0, "string {s} at {semis}: {c:.1} cents");
            }
        }
    }
    eprintln!("worst pitch error {worst:.1} cents");
}

/// Fine search for the strongest pitch near `f`, over its first four partials.
fn cents_off(x: &[f32], fs: f64, f: f64) -> f64 {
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
    for i in -60..=60 {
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
    assert_eq!(go(64), go(1));
    assert_eq!(go(64), go(777));
}

/// Four strings ringing and sliding, as a share of a 64-sample block. Release builds only.
#[test]
fn cpu_share_of_a_block() {
    if cfg!(debug_assertions) {
        return;
    }
    for (fs, amount, limit) in [
        (48_000.0, 0.0, 0.30),
        (48_000.0, 1.0, 0.60),
        (96_000.0, 0.0, f64::INFINITY),
        (96_000.0, 1.0, f64::INFINITY),
    ] {
        let mut e = coupled(fs);
        e.set_param(Param::Interference, 0.8 + 0.2 * amount);
        e.set_param(Param::TensionMod, amount);
        let (mut total, mut worst, mut n) = (0.0, 0.0f64, 0);
        let mut buf = [0.0f32; BLOCK];
        for b in 0..(4.0 * fs / BLOCK as f64) as usize {
            if b.is_multiple_of((0.3 * fs / BLOCK as f64) as usize) {
                for s in 0..4 {
                    e.apply_gesture(&finger(s, 2.0 + (b % 7) as f32, 0.2));
                    e.apply_gesture(&pluck(s, 0.9));
                }
            }
            let t = std::time::Instant::now();
            e.process(&mut buf);
            let t = t.elapsed().as_secs_f64();
            total += t;
            worst = worst.max(t);
            n += 1;
        }
        let block = BLOCK as f64 / fs;
        let share = total / n as f64 / block;
        eprintln!(
            "coupled, {fs} Hz, contact {amount}: mean {:.1}% of a block, worst {:.1}%",
            100.0 * share,
            100.0 * worst / block
        );
        assert!(share < limit);
    }
}
