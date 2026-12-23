//! What core 2 costs. Alone in its file, so no other test shares the clock.

mod common;
use common::*;
use dsp::gesture::{FingerTarget, Gesture};
use dsp::{Engine, Param};

fn coupled(fs: f64) -> Engine {
    let mut e = engine(fs);
    e.set_param(Param::Core, 2.0);
    e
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
