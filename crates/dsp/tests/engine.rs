//! Engine-level acceptance tests: pitch, decay, slide, clicks, event storms.

mod common;
use common::*;
use dsp::gesture::{BridgeForce, CoreParam, OPEN_HZ, STRINGS, Tunable};
use dsp::{Engine, FingerTarget, Gesture, MidiEvent, Param, StringCore};

const RATES: [f64; 3] = [44_100.0, 48_000.0, 96_000.0];

/// Written 40..79 (sounding E1 to G4) on whichever string the interpreter picks: the same
/// pitches the single-string engine played.
#[test]
fn pitch_within_3_cents_e1_to_g4_at_all_rates() {
    let mut worst: (f64, u8, f64) = (0.0, 0, 0.0);
    for &sr in &RATES {
        // Sounding E1 (MIDI 28) to G4 (67), played as SWAM keys (default transpose -12).
        for note in 28u8..=67 {
            for body in [0.0, dsp::engine::DEFAULT_BODY] {
                let mut e = engine(sr);
                e.set_param(Param::BodyAmount, body);
                let x = render(&mut e, &[(0.0, on(note + 12, 0.8))], 2.6);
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
        for (note, vel) in [(40u8, 1.0f32), (52, 0.7), (67, 0.4)] {
            let mut e = engine(sr);
            let x = render(&mut e, &[(0.0, on(note, vel)), (0.5, off(note, 0.5))], 20.0);
            // Note-off damping is SWAM's (roughly 50-100 dB/s), so allow 2.5 s to get there.
            let floor = 10f32.powf(-90.0 / 20.0);
            let tail_start = (3.0 * sr) as usize;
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
            assert!(e.cores().iter().all(|c| c.is_silent()));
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
    let x = render(&mut e, &[(0.0, on(45, 1.0))], 14.0);
    let p = peak(&x[(10.0 * sr) as usize..]);
    assert!(p < 10f32.powf(-90.0 / 20.0), "{:.1} dBFS", db(p as f64));
}

#[test]
fn slide_is_monotone_in_pitch() {
    for &sr in &RATES {
        let mut e = engine(sr);
        // Pluck A1 (key 45, the open A string) hard, then a very soft legato note a fifth up
        // = slow slide on the A string.
        let mut x = render(&mut e, &[(0.0, on(45, 0.9))], 0.5);
        let mut trace = Vec::new();
        e.handle_event(0, on(52, 0.05));
        let n = (0.8 * sr) as usize;
        let mut buf = [0.0f32; BLOCK];
        let mut done = 0;
        while done < n {
            e.process(&mut buf);
            x.extend_from_slice(&buf);
            trace.push(e.cores()[1].f0());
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
        let target = midi_hz(40.0); // sounding E2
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
        for note in [40u8, 48, 55] {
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
    let mut x = render(&mut e, &[(0.0, on(48, 0.8))], 1.0);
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
    let ghost = render(&mut e, &[(0.0, on(48, 0.08))], 1.0);
    let mut e = engine(sr);
    let normal = render(&mut e, &[(0.0, on(48, 0.5))], 1.0);
    let after = (0.3 * sr) as usize;
    assert!(peak(&ghost) > 1e-3, "ghost note silent");
    assert!(peak(&ghost[after..]) < 0.05 * peak(&normal[after..]));
}

#[test]
fn render_is_deterministic() {
    let ev = [(0.0, on(41, 0.8)), (0.25, on(43, 0.5)), (0.5, off(43, 0.5))];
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
            Param::SlideTimeMax => rng.range(0.0, 2.0),
            Param::Transpose => rng.range(-30.0, 20.0),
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

/// A string core that records every gesture with the sample it arrived at.
#[derive(Default)]
struct Recorder {
    t: u64,
    open_hz: f64,
    log: Vec<(u64, Gesture)>,
}

impl StringCore for Recorder {
    fn prepare(&mut self, _sr: f64, open_hz: f64) {
        self.open_hz = open_hz;
    }
    fn gesture(&mut self, g: &Gesture) {
        self.log.push((self.t, *g));
    }
    fn tick(&mut self) -> BridgeForce {
        self.t += 1;
        BridgeForce::default()
    }
    fn reset(&mut self) {
        self.t = 0;
        self.log.clear();
    }
}

impl Tunable for Recorder {
    fn set_core_param(&mut self, _p: CoreParam, _v: f64) {}
}

fn recorder_engine(sr: f64) -> Engine<Recorder> {
    let mut e = Engine::new(std::array::from_fn(|_| Recorder::default()));
    e.prepare(sr);
    e
}

/// Every gesture any string received, in time order (stable across strings).
fn merged_log(e: &Engine<Recorder>) -> Vec<(u64, Gesture)> {
    let mut log: Vec<_> = e.cores().iter().flat_map(|c| c.log.clone()).collect();
    log.sort_by_key(|x| x.0);
    log
}

#[test]
fn engine_prepares_each_string_and_routes_gestures_by_string() {
    let mut e = recorder_engine(48_000.0);
    for (c, hz) in e.cores().iter().zip(OPEN_HZ) {
        assert_eq!(c.open_hz, hz);
    }
    // Keys on the four strings: E1, A1, D2, G2 (written 40, 45, 50, 55), all plucked.
    let ev: Vec<(u64, MidiEvent)> = [40u8, 45, 50, 55]
        .iter()
        .enumerate()
        .map(|(k, &key)| (1000 * k as u64, on(key, 0.8)))
        .collect();
    run_blocks(&mut e, &ev, 6000, 64);
    for (s, c) in e.cores().iter().enumerate() {
        assert!(c.log.iter().all(|(_, g)| g.string() as usize == s));
        let plucks = c
            .log
            .iter()
            .filter(|(_, g)| matches!(g, Gesture::Pluck { .. }))
            .count();
        assert_eq!(plucks, 1, "string {s}: {:?}", c.log);
    }
}

/// Four strings ringing at once (driven directly, as the interpreter never does) come out
/// as the sum of each string alone: the engine sums bridge forces into one linear body.
#[test]
fn four_strings_ringing_sum() {
    let sr = 48_000.0;
    let n = (1.0 * sr) as usize;
    let pluck = |s: u8| Gesture::Pluck {
        string: s,
        force: 0.15,
        pos: 0.22,
        angle: 0.3,
        load_s: 0.003,
    };
    let render_strings = |strings: &[u8]| {
        let mut e = engine(sr);
        for &s in strings {
            e.apply_gesture(&Gesture::Finger {
                string: s,
                finger: 0,
                target: FingerTarget::Contact {
                    semis: 2.0,
                    pressure: 1.0,
                },
                travel_s: 0.0,
                pressure_s: 0.005,
                impulse: [0.0; 2],
            });
            e.apply_gesture(&pluck(s));
        }
        let mut x = vec![0.0f32; n];
        for chunk in x.chunks_mut(BLOCK) {
            e.process(chunk);
        }
        x
    };
    let all = render_strings(&[0, 1, 2, 3]);
    let alone: Vec<Vec<f32>> = (0..STRINGS as u8).map(|s| render_strings(&[s])).collect();
    assert!(
        peak(&all) < 0.8,
        "keep below the limiter knee: {}",
        peak(&all)
    );
    for a in &alone {
        assert!(peak(a) > 0.01);
    }
    let mut err = 0.0f64;
    for i in 0..n {
        let sum: f64 = alone.iter().map(|a| a[i] as f64).sum();
        err = err.max((all[i] as f64 - sum).abs());
    }
    eprintln!(
        "max |all - sum of each| = {err:.2e}, peak {:.3}",
        peak(&all)
    );
    assert!(err < 1e-5, "{err}");
}

/// Hammer-on then pull-off sounds the lower note again, in tune.
#[test]
fn hammer_on_pull_off_returns_to_the_lower_pitch() {
    for &sr in &RATES {
        for key in [45u8, 52, 59] {
            let mut e = engine(sr);
            let ev = [
                (0.0, on(key, 0.9)),
                (0.4, on(key + 3, 0.5)),
                (0.8, off(key + 3, 0.5)),
            ];
            let x = render(&mut e, &ev, 2.0);
            let up = measure_f0(&x, sr, 0.5, 0.25).unwrap();
            assert!(
                cents(up, midi_hz(key as f64 - 9.0)).abs() < 3.0,
                "{key} up {up}"
            );
            let back = measure_f0(&x, sr, 0.9, 0.9).unwrap();
            let c = cents(back, midi_hz(key as f64 - 12.0));
            assert!(
                c.abs() < 3.0,
                "key {key} @ {sr}: back at {back:.3} Hz ({c:+.2} cents)"
            );
        }
    }
}

/// Feed (absolute sample, event) through `process` in blocks of `block` samples.
fn run_blocks<C: StringCore + Tunable>(
    e: &mut Engine<C>,
    events: &[(u64, MidiEvent)],
    n: usize,
    block: usize,
) -> Vec<f32> {
    let mut out = vec![0.0f32; n];
    let mut k = 0;
    let mut pos = 0;
    while pos < n {
        let len = block.min(n - pos);
        while k < events.len() && (events[k].0 as usize) < pos + len {
            e.handle_event((events[k].0 as usize - pos) as u32, events[k].1);
            k += 1;
        }
        e.process(&mut out[pos..pos + len]);
        pos += len;
    }
    out
}

/// 20 ms and 5 ms notes (and the same over a held key, and legato-retargeted) never pluck
/// after their note-off unless the pluck had already happened, whatever the pluck delay.
#[test]
fn short_notes_never_pluck_after_their_note_off() {
    let sr = 48_000.0;
    let ms = |t: f64| (t * sr / 1000.0).round() as u64;
    for delay_ms in [2.0, 10.0, 30.0, 50.0] {
        for len_ms in [20.0, 5.0] {
            let mut e = recorder_engine(sr);
            e.set_param(Param::PluckDelay, delay_ms / 1000.0);
            let mut ev = Vec::new();
            let mut offs = Vec::new();
            // Isolated short notes.
            for (i, key) in [40u8, 45, 50].into_iter().enumerate() {
                let t = ms(100.0 + 300.0 * i as f64);
                ev.push((t, on(key, 0.8)));
                ev.push((t + ms(len_ms), off(key, 0.5)));
                offs.push(t + ms(len_ms));
            }
            // A short loud note over a held key (released inside the delay: pull-off).
            ev.push((ms(1000.0), on(45, 0.9)));
            offs.push(ms(1600.0));
            ev.push((ms(1300.0), on(52, 0.95)));
            ev.push((ms(1300.0 + len_ms), off(52, 0.5)));
            offs.push(ms(1300.0 + len_ms));
            // A soft legato note retargeting the finger right after, then released.
            ev.push((ms(1300.0 + len_ms) + 1, on(47, 0.3)));
            ev.push((ms(1600.0), off(47, 0.5)));
            ev.push((ms(1600.0), off(45, 0.5)));
            // A loud note retargeted by a soft legato note inside the pluck delay.
            ev.push((ms(1800.0), on(50, 0.9)));
            ev.push((ms(1800.0) + 20, on(52, 0.3)));
            ev.push((ms(1800.0) + 20 + ms(len_ms), off(52, 0.5)));
            ev.push((ms(1800.0) + 20 + ms(len_ms), off(50, 0.5)));
            // Its pluck must land by the retarget (the finger left that note).
            offs.push(ms(1800.0) + 20);
            ev.sort_by_key(|x| x.0);
            run_blocks(&mut e, &ev, ms(2300.0) as usize, 64);
            let log = &merged_log(&e);
            let plucks: Vec<u64> = log
                .iter()
                .filter(|(_, g)| matches!(g, Gesture::Pluck { .. }))
                .map(|x| x.0)
                .collect();
            // Every note's pluck happens no later than its note-off.
            let ons: Vec<u64> = ev
                .iter()
                .filter(
                    |(_, e)| matches!(e, MidiEvent::NoteOn { velocity, .. } if *velocity >= 0.5),
                )
                .map(|x| x.0)
                .collect();
            assert_eq!(
                plucks.len(),
                ons.len(),
                "delay {delay_ms} len {len_ms}: {log:?}"
            );
            for (p, (on_t, off_t)) in plucks.iter().zip(ons.iter().zip(&offs)) {
                assert!(
                    p >= on_t && p <= off_t,
                    "delay {delay_ms} len {len_ms}: pluck at {p}, note {on_t}..{off_t}"
                );
            }
            assert_eq!(e.interp().dropped(), 0);
        }
    }
}

/// Same event stream, any host block partition: bit-identical output.
#[test]
fn output_is_bit_identical_for_any_block_partition() {
    let sr = 48_000.0;
    let ms = |t: f64| (t * sr / 1000.0).round() as u64;
    let mut ev: Vec<(u64, MidiEvent)> = Vec::new();
    let mut rng = Rng(0x00b1_0c55);
    let cc = |c: u8, v: f32| MidiEvent::Cc {
        channel: 0,
        cc: c,
        value: v,
    };
    // A walking line with overlaps, ghosts, legato and short notes, pedal and CC11.
    let mut t = ms(10.0);
    for i in 0..40u64 {
        let key = 40 + rng.below(24) as u8;
        let vel = rng.range(0.05, 1.0) as f32;
        let len = [5.0, 20.0, 150.0, 480.0][rng.below(4) as usize];
        ev.push((t, on(key, vel)));
        ev.push((t + ms(len), off(key, rng.unit() as f32)));
        if i % 7 == 3 {
            ev.push((t + ms(len) + ms(30.0), cc(64, 1.0)));
            ev.push((t + ms(700.0), cc(64, 0.0)));
        }
        if i % 5 == 0 {
            ev.push((t + 13, cc(11, rng.unit() as f32)));
        }
        t += ms([60.0, 250.0, 500.0][rng.below(3) as usize]);
    }
    // A dense timestamp: many events at one sample.
    let dense = ms(3000.0) + 5;
    for k in 0..30u8 {
        ev.push((dense, on(40 + k, 0.7)));
        ev.push((dense, off(40 + k, 0.5)));
    }
    ev.sort_by_key(|x| x.0); // stable: same-sample events keep their order
    let n = (t + ms(1500.0)) as usize;
    let render_with = |block: usize| {
        let mut e = engine(sr);
        e.set_param(Param::PluckDelay, 0.01);
        let x = run_blocks(&mut e, &ev, n, block);
        assert_eq!(e.interp().dropped(), 0, "block {block}");
        assert_eq!(e.dropped_events(), 0, "block {block}");
        x
    };
    let reference = render_with(n);
    assert!(peak(&reference) > 0.01);
    for block in [1, 17, 64, 512] {
        let x = render_with(block);
        let first_diff = x
            .iter()
            .zip(&reference)
            .position(|(a, b)| a.to_bits() != b.to_bits());
        assert_eq!(
            first_diff, None,
            "block {block} differs from one whole-buffer block"
        );
    }
}
