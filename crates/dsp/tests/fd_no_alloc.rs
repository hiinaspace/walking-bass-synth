//! The finite-difference core and core switching must not allocate after `prepare`.
//!
//! Debug builds only (see `no_alloc.rs`, which also holds the checker's positive control;
//! one test per binary here, since the violation counter is process-wide).
#![cfg(debug_assertions)]

mod common;
use assert_no_alloc::{AllocDisabler, assert_no_alloc, reset_violation_count, violation_count};
use common::*;
use dsp::Param;
use dsp::gesture::{FingerTarget, Gesture};

#[global_allocator]
static A: AllocDisabler = AllocDisabler;

#[test]
fn fd_core_and_switching_do_not_allocate_after_prepare() {
    for sr in [48_000.0, 96_000.0] {
        let mut e = engine(sr);
        e.set_param(Param::Core, 1.0);
        let mut rng = Rng(0xfd_a110c);
        let mut buf = [0.0f32; BLOCK];
        reset_violation_count();
        assert_no_alloc(|| {
            for b in 0..(4.0 * sr) as usize / BLOCK {
                if b % 5 == 0 {
                    // Up to written 107: keys beyond the FD range hand the string to the waveguide.
                    let key = 28 + rng.below(80) as u8;
                    e.handle_event(rng.below(BLOCK as u64) as u32, on(key, rng.unit() as f32));
                    e.handle_event(rng.below(BLOCK as u64) as u32, off(key, rng.unit() as f32));
                }
                if b % 13 == 0 {
                    e.apply_gesture(&Gesture::Finger {
                        string: rng.below(4) as u8,
                        finger: rng.below(2) as u8,
                        target: FingerTarget::Contact {
                            semis: rng.range(0.0, 40.0) as f32,
                            pressure: rng.unit() as f32,
                        },
                        travel_s: rng.range(0.0, 0.2) as f32,
                        pressure_s: 0.005,
                        impulse: [0.0, rng.unit() as f32],
                    });
                }
                if b % 31 == 0 {
                    let p = Param::ALL[rng.below(Param::ALL.len() as u64) as usize];
                    e.set_param(p, rng.unit());
                }
                if b % 200 == 0 {
                    // Toggle the model while playing.
                    e.set_param(Param::Core, (b / 200 % 2) as f64);
                }
                e.process(&mut buf);
            }
            e.reset();
        });
        assert_eq!(
            violation_count(),
            0,
            "allocation inside the audio path at {sr}"
        );
    }
}
