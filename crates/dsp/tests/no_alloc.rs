//! `Engine::process`, `handle_event` and `set_param` must not allocate after `prepare`.
//!
//! Debug builds only: nice-plug enables assert_no_alloc's `disable_release`, so in
//! release the checker (and `violation_count`) does not exist.
#![cfg(debug_assertions)]

mod common;
use assert_no_alloc::{AllocDisabler, assert_no_alloc, reset_violation_count, violation_count};
use common::*;
use dsp::Param;

#[global_allocator]
static A: AllocDisabler = AllocDisabler;

#[test]
fn checker_detects_allocation() {
    reset_violation_count();
    assert_no_alloc(|| {
        let v: Vec<u8> = Vec::with_capacity(16);
        std::hint::black_box(v);
    });
    assert!(violation_count() > 0, "assert_no_alloc is not active");
}

#[test]
fn engine_does_not_allocate_after_prepare() {
    let sr = 48_000.0;
    let mut e = engine(sr);
    let mut rng = Rng(42);
    let mut buf = [0.0f32; BLOCK];
    reset_violation_count();
    assert_no_alloc(|| {
        for b in 0..(5.0 * sr) as usize / BLOCK {
            if b % 7 == 0 {
                let key = 28 + rng.below(30) as u8;
                e.handle_event(rng.below(BLOCK as u64) as u32, on(key, rng.unit() as f32));
                e.handle_event(rng.below(BLOCK as u64) as u32, off(key, rng.unit() as f32));
            }
            if b % 31 == 0 {
                let p = Param::ALL[rng.below(Param::ALL.len() as u64) as usize];
                e.set_param(p, rng.unit());
            }
            e.process(&mut buf);
        }
        e.reset();
    });
    assert_eq!(violation_count(), 0, "allocation inside the audio path");
}
