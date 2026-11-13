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
        // Pluck A1 (key 45, the E string at 5) hard, then a very soft key a major third up
        // (velocity 6) = a slow slide on the E string (about 0.44 s).
        let mut x = render(&mut e, &[(0.0, on(45, 0.9))], 0.5);
        let mut trace = Vec::new();
        e.handle_event(0, on(49, 0.05));
        let n = (1.2 * sr) as usize;
        let mut buf = [0.0f32; BLOCK];
        let mut done = 0;
        while done < n {
            e.process(&mut buf);
            x.extend_from_slice(&buf);
            trace.push(e.cores()[0].f0());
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
        let target = midi_hz(37.0); // sounding C#2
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
        let f_end = measure_f0(&x, sr, 1.15, 0.5).unwrap();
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
    // Every interval stays inside the held note's string window (notes 40, 48, 55).
    v.push((
        "fast slide".into(),
        vec![(0.0, on(note, 0.9)), (0.6, on(note + 2, 0.3))],
        0.6,
        2.0,
    ));
    v.push((
        "slide".into(),
        vec![(0.0, on(note, 0.9)), (0.6, on(note + 3, 0.15))],
        0.6,
        3.0,
    ));
    v.push((
        "return".into(),
        vec![
            (0.0, on(note, 0.9)),
            (0.3, on(note + 2, 0.3)),
            (0.6, off(note + 2, 0.5)),
        ],
        0.6,
        0.0,
    ));
    v
}

#[test]
fn no_clicks_at_note_off_slides_and_returns() {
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
    // Ghost notes are off by default (SWAM has none); with the old 12 % line a soft note is one.
    let sr = 48_000.0;
    let mut e = engine(sr);
    e.set_param(Param::GhostVel, 0.12);
    let ghost = render(&mut e, &[(0.0, on(48, 0.08))], 1.0);
    let mut e = engine(sr);
    let normal = render(&mut e, &[(0.0, on(48, 0.5))], 1.0);
    let after = (0.3 * sr) as usize;
    assert!(peak(&ghost) > 1e-3, "ghost note silent");
    assert!(peak(&ghost[after..]) < 0.05 * peak(&normal[after..]));
    // By default the same soft key rings like any other note.
    let mut e = engine(sr);
    let soft = render(&mut e, &[(0.0, on(48, 0.08))], 1.0);
    let ratio = peak(&soft[after..]) / peak(&soft);
    let ratio_normal = peak(&normal[after..]) / peak(&normal);
    assert!(
        ratio > 0.5 * ratio_normal,
        "soft note dies: {ratio} vs {ratio_normal}"
    );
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
            Param::LegatoVel => rng.range(0.0, 127.0),
            Param::SlideScale => rng.range(0.0, 5.0),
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
    // Keys on the four home strings (written 40, 50, 55, 60), all plucked.
    let ev: Vec<(u64, MidiEvent)> = [40u8, 50, 55, 60]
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

/// A second key a minor third up (slid) or a tone up (plucked when firm), released while
/// the first is held, comes back to the lower note, in tune. (A firm 55 over 52 would be
/// plucked on the D string and ring on instead, as in SWAM.)
#[test]
fn second_key_release_returns_to_the_lower_pitch() {
    for &sr in &RATES {
        for (key, iv, vel) in [
            (45u8, 3u8, 0.3f32),
            (52, 3, 0.3),
            (59, 3, 0.3),
            (45, 2, 0.7),
            (52, 2, 0.7),
            (59, 2, 0.7),
        ] {
            let mut e = engine(sr);
            let ev = [
                (0.0, on(key, 0.9)),
                (0.4, on(key + iv, vel)),
                (0.8, off(key + iv, 0.5)),
            ];
            let x = render(&mut e, &ev, 2.0);
            let up = measure_f0(&x, sr, 0.5, 0.25).unwrap();
            assert!(
                cents(up, midi_hz((key + iv) as f64 - 12.0)).abs() < 3.0,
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
            // A short firm note over a held key on the same string (released inside the
            // delay: the finger returns to the held key).
            ev.push((ms(1000.0), on(45, 0.9)));
            offs.push(ms(1600.0));
            ev.push((ms(1300.0), on(47, 0.95)));
            ev.push((ms(1300.0 + len_ms), off(47, 0.5)));
            offs.push(ms(1300.0 + len_ms));
            // A soft legato note retargeting the finger right after, then released.
            ev.push((ms(1300.0 + len_ms) + 1, on(48, 0.3)));
            ev.push((ms(1600.0), off(48, 0.5)));
            ev.push((ms(1600.0), off(45, 0.5)));
            // A loud note retargeted by a soft legato note (inside the pluck delay when the
            // delay is 50 ms; a held note younger than 40 ms would pluck instead).
            ev.push((ms(1800.0), on(50, 0.9)));
            ev.push((ms(1845.0), on(52, 0.3)));
            ev.push((ms(1845.0 + len_ms), off(52, 0.5)));
            ev.push((ms(1845.0 + len_ms), off(50, 0.5)));
            // Its pluck must land by the retarget (the finger left that note).
            offs.push(ms(1845.0));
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

/// Level in dB of `x` over two periods of `hz` centred on `t` seconds.
fn level_db(x: &[f32], sr: f64, t: f64, hz: f64) -> f64 {
    let a = ((t - 1.0 / hz) * sr) as usize;
    let b = ((t + 1.0 / hz) * sr) as usize;
    let e: f64 = x[a..b]
        .iter()
        .map(|&v| (v as f64) * (v as f64))
        .sum::<f64>()
        / (b - a) as f64;
    10.0 * (e + 1e-30).log10()
}

fn engine_on_core(sr: f64, core: u32) -> Engine {
    let mut e = engine(sr);
    e.set_param(Param::Core, core as f64);
    e
}

/// A firm note on another string stops the held note's string about as fast as SWAM does
/// (`docs/swam-measurements.md`: held-note level after a string change, slowest cells per
/// string at 200 ms: E -8.6, A -13.8, D -16.8, G -30 dB), on both cores, and without a
/// mute-like cut in the first 30 ms. The held note's part is the pair render minus the
/// second note alone (the strings and the body are linear). The intervals are ones that
/// damp in SWAM (+6, +8, -6, -9); a double stop is `double_stop_rings_like_swam`.
#[test]
fn string_change_stops_the_old_string_as_fast_as_swam() {
    let sr = 48_000.0;
    let ts = 0.4;
    // (held, second, dB at 200 ms at most)
    for (h, s, limit) in [
        (45u8, 51u8, -8.6),
        (52, 60, -13.8),
        (57, 51, -16.8),
        (64, 55, -30.0),
    ] {
        for core in [0u32, 1] {
            let mut e = engine_on_core(sr, core);
            let pair = render(&mut e, &[(0.0, on(h, 0.8)), (ts, on(s, 0.8))], 0.8);
            let mut e = engine_on_core(sr, core);
            let alone = render(&mut e, &[(ts, on(s, 0.8))], 0.8);
            let held: Vec<f32> = pair.iter().zip(&alone).map(|(a, b)| a - b).collect();
            let hz = midi_hz(h as f64 - 12.0);
            let at = |ms: f64| {
                level_db(&held, sr, ts + ms / 1000.0, hz) - level_db(&held, sr, ts - 1.0 / hz, hz)
            };
            let (l30, l100, l200) = (at(30.0), at(100.0), at(200.0));
            eprintln!("held {h} second {s} core {core}: {l30:.1} {l100:.1} {l200:.1} dB");
            assert!(l200 < limit, "held {h} core {core}: {l200:.1} dB at 200 ms");
            assert!(l100 < l30 && l200 < l100);
            assert!(
                l30 > -6.0,
                "held {h} core {core}: cut to {l30:.1} dB in 30 ms"
            );
        }
    }
}

/// A double stop (a 4th, 5th or octave on another string, the held key still down): the
/// held string keeps its natural decay, as in SWAM (old-string level 150 ms after the second
/// key, 75 random pairs: -3 to -6 dB at these intervals), and is damped when its key is
/// released. Measured against the held note played alone.
#[test]
fn double_stop_rings_like_swam() {
    let sr = 48_000.0;
    let ts = 0.4;
    let toff = 0.9;
    for (h, s) in [(45u8, 52u8), (57, 50), (52, 57), (50, 62)] {
        for core in [0u32, 1] {
            let ev = [(0.0, on(h, 0.8)), (ts, on(s, 0.8)), (toff, off(h, 0.5))];
            let mut e = engine_on_core(sr, core);
            let pair = render(&mut e, &ev, 1.3);
            let mut e = engine_on_core(sr, core);
            let alone = render(&mut e, &[(ts, on(s, 0.8))], 1.3);
            let held: Vec<f32> = pair.iter().zip(&alone).map(|(a, b)| a - b).collect();
            let mut e = engine_on_core(sr, core);
            let solo = render(&mut e, &[(0.0, on(h, 0.8))], 1.3);
            let hz = midi_hz(h as f64 - 12.0);
            let rel =
                |x: &[f32], t: f64| level_db(x, sr, t, hz) - level_db(x, sr, ts - 1.0 / hz, hz);
            let d150 = rel(&held, ts + 0.15) - rel(&solo, ts + 0.15);
            let off200 = rel(&held, toff + 0.2) - rel(&solo, toff + 0.2);
            eprintln!(
                "double stop {h} {s} core {core}: {d150:.1} dB at 150 ms, {off200:.1} dB 200 ms after release"
            );
            assert!(
                d150.abs() < 3.0,
                "held {h} second {s} core {core}: {d150:.1} dB"
            );
            assert!(
                off200 < -6.0,
                "held {h} second {s} core {core}: {off200:.1} dB after release"
            );
        }
    }
}

/// The second key's release with the held key still down: the held note speaks again at
/// the level the line had, as in SWAM (`grid_ls_reloff`: -0.9 to -2.0 dB 30 ms after the
/// release when the pitch comes down, -0.9 to +2.3 dB when it goes up), whether the second
/// note was slid or plucked, and also after a long, decayed held note.
#[test]
fn return_after_release_keeps_the_level() {
    let sr = 48_000.0;
    for core in [0u32, 1] {
        for (second, vel, hold) in [
            (54u8, 0.08f32, 0.5),
            (50, 0.08, 0.5),
            (54, 0.3, 0.5),
            (54, 0.8, 0.5),
            (50, 0.8, 0.5),
            (54, 0.08, 2.0),
        ] {
            let mut e = engine_on_core(sr, core);
            let t_on = 0.4;
            let t_off = t_on + hold;
            let ev = [
                (0.0, on(52, 0.8)),
                (t_on, on(second, vel)),
                (t_off, off(second, 0.5)),
            ];
            let x = render(&mut e, &ev, t_off + 0.6);
            let before = level_db(&x, sr, t_off - 0.03, midi_hz(second as f64 - 12.0));
            let after = level_db(&x, sr, t_off + 0.03, midi_hz(40.0));
            let d = after - before;
            eprintln!("core {core} second {second} vel {vel} hold {hold}: {d:+.1} dB");
            assert!(
                (-3.5..3.0).contains(&d),
                "core {core} second {second} vel {vel} hold {hold}: {d:+.1} dB"
            );
            let c = cents(
                measure_f0(&x, sr, t_off + 0.08, 0.45).unwrap(),
                midi_hz(40.0),
            );
            assert!(
                c.abs() < 5.0,
                "core {core} second {second} vel {vel}: {c:+.1} cents"
            );
        }
    }
}

/// Velocity-127 notes across the range, alone on both cores and as a hard walking line on the
/// waveguide: no sample reaches the limiter's knee (the output trim is not leaning on the
/// limiter). The FD core's hard line is printed, not asserted: where one string's note still
/// rings under the next, its sharper attacks can pass the knee by about 1 dB.
#[test]
fn hard_notes_stay_under_the_limiter_knee_on_both_cores() {
    let knee = dsp::engine::KNEE as f32;
    for core in [0u32, 1] {
        let sr = 48_000.0;
        let mut worst = (0.0f32, 0u8);
        for key in 40u8..=79 {
            let mut e = engine_on_core(sr, core);
            let x = render(&mut e, &[(0.0, on(key, 1.0))], 0.6);
            let p = peak(&x);
            if p > worst.0 {
                worst = (p, key);
            }
        }
        // A hard walking line: quarter notes at 180 bpm, every chromatic key from E1 up.
        let mut e = engine_on_core(sr, core);
        let ev: Vec<(f64, MidiEvent)> = (0..40u8)
            .flat_map(|i| {
                let t = i as f64 / 3.0;
                [(t, on(40 + i, 1.0)), (t + 0.3, off(40 + i, 0.5))]
            })
            .collect();
        let line = peak(&render(&mut e, &ev, 14.0));
        eprintln!(
            "core {core}: hardest single note {:.2} dBFS (key {}), hard line {:.2} dBFS",
            db(worst.0 as f64),
            worst.1,
            db(line as f64)
        );
        assert!(worst.0 < knee, "core {core} key {}: {}", worst.1, worst.0);
        if core == 0 {
            assert!(line < knee, "core {core} hard line: {line}");
        }
    }
}

/// Both cores play a default-settings walking line at the same level, at the level the takes
/// were matched to SWAM at. Within 1 dB rms, except that the FD core may sit up to 2 dB under:
/// since round 5 its fingerboard makes hard notes peakier, and its gain is set by the four
/// takes' peaks staying under the limiter knee (it measured 1.3 dB under).
#[test]
fn cores_play_at_the_same_level() {
    let sr = 48_000.0;
    let mut rng = Rng(0x1e7e1);
    let ev: Vec<(f64, MidiEvent)> = (0..48)
        .flat_map(|i| {
            let t = i as f64 * 0.4;
            let key = 40 + rng.below(28) as u8;
            let vel = rng.range(0.4, 1.0) as f32;
            [(t, on(key, vel)), (t + 0.37, off(key, 0.5))]
        })
        .collect();
    let rms: Vec<f64> = [0u32, 1]
        .iter()
        .map(|&core| {
            let x = render(&mut engine_on_core(sr, core), &ev, 20.0);
            let e = x.iter().map(|&v| (v as f64).powi(2)).sum::<f64>() / x.len() as f64;
            10.0 * e.log10()
        })
        .collect();
    eprintln!(
        "walking line rms: waveguide {:.2} dB, fd {:.2} dB",
        rms[0], rms[1]
    );
    assert!((-1.0..2.0).contains(&(rms[0] - rms[1])), "{rms:?}");
    assert!((-26.0..-18.0).contains(&rms[0]), "{rms:?}");
}

/// The attack burst: with silent strings (the recording core) a pluck still sounds, as a
/// short bright noise burst through the body that is gone 40 ms later and grows with
/// velocity. On both real cores the output (burst included) is the same on every render,
/// after a reset and for any block partition.
#[test]
fn attack_burst_is_present_and_deterministic() {
    let sr = 48_000.0;
    let energy = |x: &[f32], a: f64, b: f64| -> f64 {
        let (ia, ib) = ((a * sr) as usize, (b * sr) as usize);
        x[ia..ib].iter().map(|&v| (v as f64).powi(2)).sum::<f64>()
    };
    let burst = |vel: f32| {
        let mut e = recorder_engine(sr);
        e.set_param(Param::PluckDelay, 0.0);
        render_any(&mut e, &[(0.0, on(52, vel))], 0.2)
    };
    let x = burst(1.0);
    let all = energy(&x, 0.0, 0.2);
    let late = energy(&x, 0.04, 0.2);
    // High-frequency share: first difference energy against signal energy.
    let diff: f64 = x.windows(2).map(|w| ((w[1] - w[0]) as f64).powi(2)).sum();
    let bright = diff / all; // 2 - 2 cos(w) at 48 kHz: 4 kHz 0.27, 8 kHz 1.0, 12 kHz 2.0
    eprintln!(
        "burst peak {:.1} dBFS, after 40 ms {:.1} dB, diff/energy {bright:.2}",
        db(peak(&x) as f64),
        10.0 * (late / all).log10()
    );
    assert!(peak(&x) > 1e-3, "no burst");
    assert!(late / all < 1e-4, "burst still there after 40 ms");
    assert!(bright > 0.2, "burst not bright: {bright}");
    let soft = burst(0.5);
    assert!(peak(&soft) < 0.5 * peak(&x) && peak(&soft) > 0.0);

    for core in [0u32, 1] {
        let ev = [(0.0, on(52, 1.0))];
        let mut e = engine_on_core(sr, core);
        e.set_param(Param::PluckDelay, 0.0);
        let x = render(&mut e, &ev, 0.3);
        let mut f = engine_on_core(sr, core);
        f.set_param(Param::PluckDelay, 0.0);
        let y = render(&mut f, &ev, 0.3);
        f.reset();
        let z = render(&mut f, &ev, 0.3);
        assert!(x.iter().zip(&y).all(|(a, b)| a.to_bits() == b.to_bits()));
        let d = x
            .iter()
            .zip(&z)
            .position(|(a, b)| a.to_bits() != b.to_bits());
        assert_eq!(
            d,
            None,
            "core {core}: after reset, first difference {:?}",
            d.map(|i| (i, x[i], z[i]))
        );
        // Block partitions, with the burst running across block edges.
        let n = (0.3 * sr) as usize;
        let ev_s: Vec<(u64, MidiEvent)> = vec![(37, on(52, 1.0)), (4100, on(57, 0.9))];
        let run = |block: usize| {
            let mut e = engine_on_core(sr, core);
            e.set_param(Param::PluckDelay, 0.0);
            run_blocks(&mut e, &ev_s, n, block)
        };
        let reference = run(n);
        for block in [1, 7, 64, 333] {
            let x = run(block);
            assert!(
                x.iter()
                    .zip(&reference)
                    .all(|(a, b)| a.to_bits() == b.to_bits()),
                "core {core} block {block}"
            );
        }
    }
}

/// `render` for an engine on any core.
fn render_any<C: StringCore + Tunable>(
    e: &mut Engine<C>,
    events: &[(f64, MidiEvent)],
    seconds: f64,
) -> Vec<f32> {
    let sr = e.sample_rate();
    let ev: Vec<(u64, MidiEvent)> = events
        .iter()
        .map(|&(t, m)| ((t * sr).round() as u64, m))
        .collect();
    run_blocks(e, &ev, (seconds * sr) as usize, BLOCK)
}
