//! Engine-level acceptance tests: pitch, decay, slide, clicks, event storms.

mod common;
use common::*;
use dsp::{MidiEvent, Param};

const RATES: [f64; 3] = [44_100.0, 48_000.0, 96_000.0];

#[test]
fn pitch_within_3_cents_e1_to_g3_at_all_rates() {
    let mut worst: (f64, u8, f64) = (0.0, 0, 0.0);
    for &sr in &RATES {
        for note in 28u8..=55 {
            for body in [0.0, dsp::engine::DEFAULT_BODY] {
                let mut e = engine(sr);
                e.set_param(Param::BodyAmount, body);
                let x = render(&mut e, &[(0.0, on(note, 0.8))], 2.6);
                let f = measure_f0(&x, sr, 0.3, 2.2).expect("no pitch found");
                let c = cents(f, midi_hz(note as f64));
                assert!(
                    c.abs() < 3.0,
                    "note {note} at {sr} Hz body {body}: measured {f:.4} Hz, {c:+.3} cents"
                );
                if c.abs() > worst.0.abs() {
                    worst = (c, note, sr);
                }
            }
        }
    }
    eprintln!(
        "worst pitch error {:+.4} cents (note {}, {} Hz)",
        worst.0, worst.1, worst.2
    );
}

#[test]
fn released_note_decays_below_minus_90_db_and_stays_there() {
    for &sr in &RATES {
        for (note, vel) in [(28u8, 1.0f32), (40, 0.7), (55, 0.4)] {
            let mut e = engine(sr);
            let x = render(&mut e, &[(0.0, on(note, vel)), (0.5, off(note, 0.5))], 20.0);
            let floor = 10f32.powf(-90.0 / 20.0);
            let tail_start = (1.0 * sr) as usize;
            let p = peak(&x[tail_start..]);
            assert!(
                p < floor,
                "note {note} @ {sr}: tail peak {:.1} dBFS",
                db(p as f64)
            );
            // Fully silent (exact zeros) well before the end: nothing left to go denormal.
            let last = &x[x.len() - (sr as usize)..];
            assert!(
                last.iter().all(|&v| v == 0.0),
                "note {note} @ {sr}: tail not exactly silent"
            );
            assert!(e.core().is_silent());
            // No DC in the sounding part.
            let sounding = &x[..tail_start];
            let mean = sounding.iter().map(|&v| v as f64).sum::<f64>() / sounding.len() as f64;
            assert!(mean.abs() < 1e-3, "DC {mean}");
        }
    }
}

#[test]
fn held_note_decays_on_its_own() {
    let sr = 48_000.0;
    let mut e = engine(sr);
    let x = render(&mut e, &[(0.0, on(33, 1.0))], 14.0);
    let p = peak(&x[(10.0 * sr) as usize..]);
    assert!(p < 10f32.powf(-90.0 / 20.0), "{:.1} dBFS", db(p as f64));
}

#[test]
fn slide_is_monotone_in_pitch() {
    for &sr in &RATES {
        let mut e = engine(sr);
        // Pluck A1 (33) hard, then a very soft legato note a fifth up = slow slide.
        let mut x = render(&mut e, &[(0.0, on(33, 0.9))], 0.5);
        let mut trace = Vec::new();
        e.handle_event(0, on(40, 0.05));
        let n = (0.8 * sr) as usize;
        let mut buf = [0.0f32; BLOCK];
        let mut done = 0;
        while done < n {
            e.process(&mut buf);
            x.extend_from_slice(&buf);
            trace.push(e.core().f0());
            done += BLOCK;
        }
        // Core pitch trajectory: monotone non-decreasing, ends on target.
        for w in trace.windows(2) {
            assert!(
                w[1] >= w[0] - 1e-9,
                "core f0 went down: {} -> {}",
                w[0],
                w[1]
            );
        }
        let target = midi_hz(40.0);
        assert!((cents(*trace.last().unwrap(), target)).abs() < 0.01);
        assert!(
            trace.first().unwrap() < &(target * 0.97),
            "slide had no duration"
        );
        // Acoustic trajectory: short-frame YIN every 10 ms through the slide.
        let start = (0.5 * sr) as usize;
        let mut prev = 0.0;
        let mut ups = 0;
        for k in 0..30 {
            let s = start + (k as f64 * 0.01 * sr) as usize;
            if let Some(f) = yin(&x, sr, s, 50.0, 120.0) {
                if prev > 0.0 {
                    assert!(
                        f > prev * 0.995,
                        "pitch dropped during slide at {sr}: {prev:.2} -> {f:.2}"
                    );
                    if f > prev * 1.001 {
                        ups += 1;
                    }
                }
                prev = f;
            }
        }
        assert!(ups > 5, "pitch never rose ({ups})");
        let f_end = measure_f0(&x, sr, 0.75, 0.5).unwrap();
        assert!(cents(f_end, target).abs() < 3.0, "slide landed at {f_end}");
    }
}

/// Click metric: the largest second difference just after an event, relative to the largest
/// in the 50 ms before it. A click (step or kink) shows up as a spike far above the
/// signal's own curvature.
fn click_ratio(x: &[f32], sr: f64, t: f64) -> f64 {
    let n = (t * sr) as usize;
    let before = max_curvature(x, n - (0.05 * sr) as usize, n);
    let after = max_curvature(x, n, n + (0.02 * sr) as usize);
    after / before.max(1e-12)
}

/// A click must exceed this ratio. Pitch changes are allowed the curvature growth a clean
/// sinusoid would show at the new pitch (curvature scales with f^2).
const CLICK_LIMIT: f64 = 2.0;

/// (label, events, event time, semitones of pitch change at the event)
/// (label, events, event time s, pitch change in semitones)
type ClickCase = (String, Vec<(f64, MidiEvent)>, f64, f64);

fn click_cases(note: u8) -> Vec<ClickCase> {
    let mut v = Vec::new();
    for rv in [1.0f32, 0.0] {
        v.push((
            format!("lift rv {rv}"),
            vec![(0.0, on(note, 0.8)), (0.6, off(note, rv))],
            0.6,
            0.0,
        ));
    }
    v.push((
        "hammer-on".into(),
        vec![(0.0, on(note, 0.9)), (0.6, on(note + 2, 0.5))],
        0.6,
        2.0,
    ));
    v.push((
        "slide".into(),
        vec![(0.0, on(note, 0.9)), (0.6, on(note + 5, 0.15))],
        0.6,
        5.0,
    ));
    v.push((
        "pull-off".into(),
        vec![
            (0.0, on(note, 0.9)),
            (0.3, on(note + 2, 0.5)),
            (0.6, off(note + 2, 0.5)),
        ],
        0.6,
        0.0,
    ));
    v
}

#[test]
fn no_clicks_at_note_off_hammer_on_legato_and_pull_off() {
    let mut worst = (0.0, String::new());
    for &sr in &RATES {
        for note in [28u8, 36, 43] {
            for (label, ev, t, semis) in click_cases(note) {
                let mut e = engine(sr);
                let x = render(&mut e, &ev, 1.0);
                let allowed = CLICK_LIMIT * (2.0 * semis / 12.0).exp2();
                let r = click_ratio(&x, sr, t) / allowed * CLICK_LIMIT;
                if r > worst.0 {
                    worst = (r, format!("{label} note {note} @ {sr}"));
                }
                assert!(r < CLICK_LIMIT, "{label} note {note} @ {sr}: ratio {r:.2}");
            }
        }
    }
    eprintln!("worst click ratio {:.3} ({})", worst.0, worst.1);
}

/// Positive control: the click metric does flag a small discontinuity.
#[test]
fn click_metric_flags_a_small_step() {
    let sr = 48_000.0;
    let mut e = engine(sr);
    let mut x = render(&mut e, &[(0.0, on(36, 0.8))], 1.0);
    let n = (0.6 * sr) as usize;
    let local = peak(&x[n - 2000..n]);
    for v in &mut x[n..] {
        *v += 0.01 * local; // a step of 1% of the local peak (-40 dB)
    }
    let r = click_ratio(&x, sr, 0.6);
    eprintln!("1% step click ratio {r:.2}");
    assert!(r > CLICK_LIMIT * 2.0, "metric missed a 1% step: {r}");
}

#[test]
fn ghost_note_is_short_and_quiet() {
    let sr = 48_000.0;
    let mut e = engine(sr);
    let ghost = render(&mut e, &[(0.0, on(36, 0.08))], 1.0);
    let mut e = engine(sr);
    let normal = render(&mut e, &[(0.0, on(36, 0.5))], 1.0);
    let after = (0.3 * sr) as usize;
    assert!(peak(&ghost) > 1e-3, "ghost note silent");
    assert!(peak(&ghost[after..]) < 0.05 * peak(&normal[after..]));
}

#[test]
fn render_is_deterministic() {
    let ev = [(0.0, on(29, 0.8)), (0.25, on(31, 0.5)), (0.5, off(31, 0.5))];
    let mut a = engine(48_000.0);
    let mut b = engine(48_000.0);
    assert_eq!(render(&mut a, &ev, 1.0), render(&mut b, &ev, 1.0));
}

fn random_param(rng: &mut Rng) -> (Param, f64) {
    let p = Param::ALL[rng.below(Param::ALL.len() as u64) as usize];
    // Mostly in range, sometimes wild.
    let v = match rng.below(10) {
        0 => [f64::NAN, f64::INFINITY, -1e9, 1e9, 0.0, -0.0][rng.below(6) as usize],
        _ => match p {
            Param::GainDb => rng.range(-60.0, 12.0),
            Param::Decay => rng.range(0.05, 30.0),
            Param::Brightness => rng.range(0.01, 30.0),
            Param::LegatoMaxSemis => rng.range(0.0, 24.0),
            Param::SlideTimeMax | Param::ReleaseTimeMax => rng.range(0.0, 2.0),
            Param::VelocityCurve => rng.range(0.1, 5.0),
            Param::PedalMode => rng.below(3) as f64,
            Param::PluckDelay => rng.range(0.0, 0.05),
            _ => rng.unit(),
        },
    };
    (p, v)
}

fn random_event(rng: &mut Rng) -> MidiEvent {
    match rng.below(10) {
        0..=3 => on(rng.below(128) as u8, rng.unit() as f32),
        4..=7 => off(rng.below(128) as u8, rng.unit() as f32),
        _ => MidiEvent::Cc {
            channel: 0,
            cc: [1u8, 11, 64, 120, 123, 7][rng.below(6) as usize],
            value: rng.unit() as f32,
        },
    }
}

fn storm(seed: u64, sr: f64, seconds: f64) {
    let mut rng = Rng(seed | 1);
    let mut e = engine(sr);
    let blocks = (seconds * sr / BLOCK as f64) as usize;
    let mut buf = [0.0f32; BLOCK];
    let mut max = 0.0f32;
    for _ in 0..blocks {
        // Bursty: most blocks quiet, some with many overlapping events.
        let n_ev = match rng.below(20) {
            0 => rng.below(40),
            1..=5 => rng.below(3),
            _ => 0,
        };
        for _ in 0..n_ev {
            e.handle_event(rng.below(BLOCK as u64 + 8) as u32, random_event(&mut rng));
        }
        if rng.below(50) == 0 {
            let (p, v) = random_param(&mut rng);
            e.set_param(p, v);
        }
        e.process(&mut buf);
        for &v in &buf {
            assert!(v.is_finite(), "non-finite output (seed {seed})");
            max = max.max(v.abs());
        }
    }
    assert!(max <= 1.0, "output {max} out of range (seed {seed})");
    assert_eq!(
        e.nan_resets(),
        0,
        "engine hit a non-finite sample (seed {seed})"
    );
    assert_eq!(e.interp().dropped(), 0);
}

#[test]
fn thirty_second_event_storm_stays_finite_and_bounded() {
    storm(0x5eed_0001, 48_000.0, 30.0);
    storm(0x5eed_0002, 44_100.0, 30.0);
    storm(0x5eed_0003, 96_000.0, 30.0);
}

proptest::proptest! {
    #![proptest_config(proptest::prelude::ProptestConfig {
        cases: 24,
        failure_persistence: None,
        ..Default::default()
    })]
    #[test]
    fn random_storms_stay_finite_and_bounded(seed in proptest::prelude::any::<u64>(), sr_i in 0usize..3) {
        storm(seed, RATES[sr_i], 3.0);
    }
}
