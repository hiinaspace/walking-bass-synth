//! `render`: MIDI file in, 32-bit float mono WAV out, through the same `Engine` the plugin runs.
//!
//! ```text
//! render <in.mid> <out.wav> [--sr 48000] [--tail 3.0] [--set name=value ...]
//! render --demo <out.wav> [--sr ...] [--tail ...] [--set ...]
//! render --notes <in.txt> <out.wav> [...]   (lines: seconds string semis velocity hold)
//! render --demo-mid <out.mid>        (write the built-in demo as a MIDI file)
//! render --list-params
//! ```
//!
//! `--auto FILE` changes parameters during a MIDI render, as a host's automation or modulators
//! would (lines: seconds name value).

use std::process::ExitCode;

use dsp::{Engine, FingerTarget, Gesture, InterpParams, MidiEvent, Param};
use midly::num::{u4, u7, u15, u28};
use midly::{Format, Header, MetaMessage, MidiMessage, Smf, Timing, TrackEvent, TrackEventKind};

const BLOCK: usize = 64;

/// One event at an absolute time in seconds.
#[derive(Clone, Copy, Debug, PartialEq)]
struct Timed {
    t: f64,
    ev: MidiEvent,
}

const USAGE: &str = "usage:
  render <in.mid> <out.wav> [--sr 48000] [--tail 3.0] [--set name=value ...] [--auto file]
  render --demo <out.wav> [--sr 48000] [--tail 3.0] [--set name=value ...]
  render --demo-mid <out.mid>
  render --list-params";

struct Args {
    input: Option<String>,
    output: String,
    demo: bool,
    sr: u32,
    tail: f64,
    sets: Vec<(Param, f64)>,
    auto: Option<String>,
}

fn parse_args(argv: &[String]) -> Result<Args, String> {
    let mut pos = Vec::new();
    let mut demo = false;
    let mut sr = 48_000u32;
    let mut tail = 3.0f64;
    let mut sets = Vec::new();
    let mut auto = None;
    let mut i = 0;
    while i < argv.len() {
        let a = argv[i].as_str();
        let mut value = || {
            i += 1;
            argv.get(i)
                .cloned()
                .ok_or_else(|| format!("{a} needs a value"))
        };
        match a {
            "--demo" => demo = true,
            "--sr" => {
                sr = value()?.parse().map_err(|e| format!("bad --sr: {e}"))?;
                if !(8_000..=384_000).contains(&sr) {
                    return Err(format!("--sr {sr} out of range"));
                }
            }
            "--tail" => {
                tail = value()?.parse().map_err(|e| format!("bad --tail: {e}"))?;
                if !(0.0..=600.0).contains(&tail) {
                    return Err(format!("--tail {tail} out of range"));
                }
            }
            "--auto" => auto = Some(value()?),
            "--set" => {
                let kv = value()?;
                let (k, v) = kv
                    .split_once('=')
                    .ok_or_else(|| format!("--set wants name=value, got {kv}"))?;
                let p = Param::from_name(k)
                    .ok_or_else(|| format!("unknown parameter {k} (see --list-params)"))?;
                let v: f64 = v.parse().map_err(|e| format!("bad value for {k}: {e}"))?;
                sets.push((p, v));
            }
            s if s.starts_with("--") => return Err(format!("unknown option {s}")),
            s => pos.push(s.to_string()),
        }
        i += 1;
    }
    let (input, output) = match (demo, pos.as_slice()) {
        (true, [out]) => (None, out.clone()),
        (false, [inp, out]) => (Some(inp.clone()), out.clone()),
        _ => return Err(USAGE.to_string()),
    };
    Ok(Args {
        input,
        output,
        demo,
        sr,
        tail,
        sets,
        auto,
    })
}

/// Read a Standard MIDI File into absolute-time events (all tracks merged, tempo map applied).
fn read_smf(bytes: &[u8]) -> Result<Vec<Timed>, String> {
    let smf = Smf::parse(bytes).map_err(|e| format!("cannot parse MIDI file: {e}"))?;
    // (tick, track, index, kind), merged and ordered.
    let mut all: Vec<(u64, usize, usize, TrackEventKind)> = Vec::new();
    for (ti, track) in smf.tracks.iter().enumerate() {
        let mut tick = 0u64;
        for (ei, e) in track.iter().enumerate() {
            tick += e.delta.as_int() as u64;
            all.push((tick, ti, ei, e.kind));
        }
    }
    all.sort_by_key(|&(tick, ti, ei, _)| (tick, ti, ei));

    let sec_per_tick = |us_per_beat: f64| -> f64 {
        match smf.header.timing {
            Timing::Metrical(ppq) => us_per_beat * 1e-6 / ppq.as_int().max(1) as f64,
            Timing::Timecode(fps, sub) => 1.0 / (fps.as_f32() as f64 * sub.max(1) as f64),
        }
    };
    let mut out = Vec::new();
    let mut us_per_beat = 500_000.0f64;
    let mut last_tick = 0u64;
    let mut t = 0.0f64;
    for (tick, _, _, kind) in all {
        t += (tick - last_tick) as f64 * sec_per_tick(us_per_beat);
        last_tick = tick;
        match kind {
            TrackEventKind::Meta(MetaMessage::Tempo(v)) => us_per_beat = v.as_int() as f64,
            TrackEventKind::Midi { channel, message } => {
                let channel = channel.as_int();
                let ev = match message {
                    MidiMessage::NoteOn { key, vel } => MidiEvent::NoteOn {
                        channel,
                        key: key.as_int(),
                        velocity: vel.as_int() as f32 / 127.0,
                    },
                    MidiMessage::NoteOff { key, vel } => MidiEvent::NoteOff {
                        channel,
                        key: key.as_int(),
                        velocity: vel.as_int() as f32 / 127.0,
                    },
                    MidiMessage::Controller { controller, value } => MidiEvent::Cc {
                        channel,
                        cc: controller.as_int(),
                        value: value.as_int() as f32 / 127.0,
                    },
                    _ => continue,
                };
                out.push(Timed { t, ev });
            }
            _ => {}
        }
    }
    Ok(out)
}

/// Built-in demo: two bars of walking bass in F at 120 bpm, 480 ppq.
/// Rows are (tick, key, velocity 0..127, note-on?) ; note-off velocity is release velocity.
/// Keys are written as SWAM reads them (40 = E1), played with the default transpose of -12.
/// Bar 1: F A C, a quick slide from C to D, Eb staccato, ghost D.
/// Bar 2: Bb sliding up to D, F, E, then F.
const DEMO_PPQ: u16 = 480;
const DEMO_TEMPO_US: u32 = 500_000;
#[rustfmt::skip]
const DEMO: &[(u32, u8, u8, bool)] = &[
    (0,    41, 100, true),  (440,  41, 64, false),   // F1
    (480,  45, 90,  true),  (910,  45, 64, false),   // A1
    (960,  48, 99,  true),                           // C2 ...
    (1200, 50, 40,  true),                           // ... D2, a quick slide (soft, over held C2)
    (1250, 48, 64,  false), (1420, 50, 64, false),   // release C2 (background), then D2
    (1440, 51, 92,  true),  (1530, 51, 127, false),  // Eb2 staccato, fast release
    (1680, 50, 10,  true),  (1760, 50, 64, false),   // ghost note
    (1920, 46, 102, true),                           // Bb1 ...
    (2300, 50, 15,  true),                           // ... very soft legato = slide up to D2
    (2480, 46, 64,  false), (2860, 50, 64, false),
    (2880, 53, 95,  true),  (3320, 53, 64, false),   // F2
    (3360, 52, 88,  true),  (3800, 52, 64, false),   // E2
    (3840, 41, 108, true),  (4760, 41, 40, false),   // F1, slow release
];

fn demo_events() -> Vec<Timed> {
    let spt = DEMO_TEMPO_US as f64 * 1e-6 / DEMO_PPQ as f64;
    DEMO.iter()
        .map(|&(tick, key, vel, is_on)| {
            let v = vel as f32 / 127.0;
            let ev = if is_on {
                MidiEvent::NoteOn {
                    channel: 0,
                    key,
                    velocity: v,
                }
            } else {
                MidiEvent::NoteOff {
                    channel: 0,
                    key,
                    velocity: v,
                }
            };
            Timed {
                t: tick as f64 * spt,
                ev,
            }
        })
        .collect()
}

fn write_demo_mid(path: &str) -> Result<(), String> {
    let mut track: Vec<TrackEvent> = vec![TrackEvent {
        delta: u28::new(0),
        kind: TrackEventKind::Meta(MetaMessage::Tempo(DEMO_TEMPO_US.into())),
    }];
    let mut last = 0u32;
    for &(tick, key, vel, is_on) in DEMO {
        let message = if is_on {
            MidiMessage::NoteOn {
                key: u7::new(key),
                vel: u7::new(vel),
            }
        } else {
            MidiMessage::NoteOff {
                key: u7::new(key),
                vel: u7::new(vel),
            }
        };
        track.push(TrackEvent {
            delta: u28::new(tick - last),
            kind: TrackEventKind::Midi {
                channel: u4::new(0),
                message,
            },
        });
        last = tick;
    }
    track.push(TrackEvent {
        delta: u28::new(0),
        kind: TrackEventKind::Meta(MetaMessage::EndOfTrack),
    });
    let mut smf = Smf::new(Header::new(
        Format::SingleTrack,
        Timing::Metrical(u15::new(DEMO_PPQ)),
    ));
    smf.tracks.push(track);
    smf.save(path)
        .map_err(|e| format!("cannot write {path}: {e}"))
}

/// Notes on named strings, bypassing the interpreter's choice of string: each line is
/// `seconds string(0..3) semitones velocity(1..127) hold`. The finger lands 60 ms early.
fn read_notes(text: &str) -> Result<Vec<(f64, Gesture)>, String> {
    let p = InterpParams::default();
    let mut out = Vec::new();
    for (i, l) in text.lines().enumerate().filter(|(_, l)| !l.is_empty()) {
        let v: Vec<f64> = l.split_whitespace().flat_map(str::parse).collect();
        let [t, s, semis, vel, hold] = v[..] else {
            return Err(format!("line {}: want five numbers", i + 1));
        };
        let string = s as u8;
        let finger = |on: bool| Gesture::Finger {
            string,
            finger: 0,
            target: if on {
                FingerTarget::Contact {
                    semis: semis as f32,
                    pressure: 1.0,
                }
            } else {
                FingerTarget::Released
            },
            travel_s: 0.0,
            pressure_s: 0.01,
            impulse: [0.0; 2],
        };
        let damp = |amount: f32| Gesture::Damp {
            string,
            amount,
            time_s: 0.02,
        };
        out.push((t - 0.06, finger(semis > 0.0)));
        out.push((t, damp(0.0)));
        out.push((
            t,
            Gesture::Pluck {
                string,
                force: ((vel / 127.0) as f32).powf(p.velocity_curve),
                pos: p.pluck_pos,
                angle: p.pluck_angle,
                load_s: p.pluck_load_s,
            },
        ));
        out.push((t + hold, damp(3.0)));
    }
    out.sort_by(|a, b| a.0.total_cmp(&b.0));
    Ok(out)
}

fn render_notes(notes: &[(f64, Gesture)], sr: u32, tail: f64, sets: &[(Param, f64)]) -> Vec<f32> {
    let mut e = Engine::default();
    e.prepare(sr as f64);
    for &(p, v) in sets {
        e.set_param(p, v);
    }
    let end = notes.last().map_or(0.0, |n| n.0) + tail;
    let mut out = vec![0.0f32; (end * sr as f64) as usize];
    let mut k = 0;
    for (b, buf) in out.chunks_mut(16).enumerate() {
        while k < notes.len() && notes[k].0 * sr as f64 <= (b * 16) as f64 {
            e.apply_gesture(&notes[k].1);
            k += 1;
        }
        e.process(buf);
    }
    out
}

/// Parameter changes: `seconds name value` per line, in any order.
fn read_auto(text: &str) -> Result<Vec<(f64, Param, f64)>, String> {
    let mut out = Vec::new();
    for (i, l) in text.lines().enumerate().filter(|(_, l)| !l.is_empty()) {
        let bad = || format!("automation line {}: want `seconds name value`", i + 1);
        let v: Vec<&str> = l.split_whitespace().collect();
        let [t, name, value] = v[..] else {
            return Err(bad());
        };
        let p = Param::from_name(name).ok_or_else(|| format!("unknown parameter {name}"))?;
        let (t, value) = (t.parse(), value.parse());
        out.push((t.map_err(|_| bad())?, p, value.map_err(|_| bad())?));
    }
    out.sort_by(|a: &(f64, Param, f64), b| a.0.total_cmp(&b.0));
    Ok(out)
}

/// Run the engine over `events` in 64-sample blocks with sample-accurate offsets. A change in
/// `auto` takes effect at its sample, before that sample's events.
fn render(
    events: &[Timed],
    sr: u32,
    tail: f64,
    sets: &[(Param, f64)],
    auto: &[(f64, Param, f64)],
) -> Vec<f32> {
    let srf = sr as f64;
    let mut engine = Engine::default();
    engine.prepare(srf);
    for &(p, v) in sets {
        engine.set_param(p, v);
    }
    let mut ev: Vec<(u64, MidiEvent)> = events
        .iter()
        .map(|e| ((e.t * srf).round() as u64, e.ev))
        .collect();
    ev.sort_by_key(|e| e.0); // stable: simultaneous events keep file order
    let end_t = events.iter().map(|e| e.t).fold(0.0, f64::max) + tail;
    let n = (end_t * srf).ceil() as usize;
    let mut out = vec![0.0f32; n];
    let mut k = 0;
    let mut pos = 0usize;
    let at = |a: &(f64, Param, f64)| (a.0.max(0.0) * srf).round() as usize;
    let mut auto = auto.iter().peekable();
    while pos < n {
        while let Some(a) = auto.next_if(|a| at(a) <= pos) {
            engine.set_param(a.1, a.2);
        }
        let mut len = BLOCK.min(n - pos);
        if let Some(a) = auto.peek() {
            len = len.min(at(a) - pos);
        }
        while k < ev.len() && ev[k].0 < (pos + len) as u64 {
            engine.handle_event((ev[k].0 - pos as u64) as u32, ev[k].1);
            k += 1;
        }
        engine.process(&mut out[pos..pos + len]);
        pos += len;
    }
    out
}

fn write_wav(path: &str, sr: u32, x: &[f32]) -> Result<(), String> {
    let spec = hound::WavSpec {
        channels: 1,
        sample_rate: sr,
        bits_per_sample: 32,
        sample_format: hound::SampleFormat::Float,
    };
    let mut w = hound::WavWriter::create(path, spec).map_err(|e| format!("{path}: {e}"))?;
    for &s in x {
        w.write_sample(s).map_err(|e| format!("{path}: {e}"))?;
    }
    w.finalize().map_err(|e| format!("{path}: {e}"))
}

fn run(argv: &[String]) -> Result<(), String> {
    match argv {
        [flag] if flag == "--list-params" => {
            for p in Param::ALL {
                println!("{}", p.name());
            }
            return Ok(());
        }
        [flag, out] if flag == "--demo-mid" => return write_demo_mid(out),
        _ => {}
    }
    if argv.first().is_some_and(|a| a == "--notes") {
        let args = parse_args(&argv[1..])?;
        let path = args.input.as_deref().unwrap_or_default();
        let text = std::fs::read_to_string(path).map_err(|e| format!("{path}: {e}"))?;
        let x = render_notes(&read_notes(&text)?, args.sr, args.tail, &args.sets);
        return write_wav(&args.output, args.sr, &x);
    }
    let args = parse_args(argv)?;
    let events = if args.demo {
        demo_events()
    } else {
        let path = args.input.as_deref().unwrap_or_default();
        let bytes = std::fs::read(path).map_err(|e| format!("{path}: {e}"))?;
        read_smf(&bytes)?
    };
    let auto = match &args.auto {
        Some(p) => read_auto(&std::fs::read_to_string(p).map_err(|e| format!("{p}: {e}"))?)?,
        None => Vec::new(),
    };
    let x = render(&events, args.sr, args.tail, &args.sets, &auto);
    write_wav(&args.output, args.sr, &x)?;
    let peak = x.iter().fold(0.0f32, |m, v| m.max(v.abs()));
    eprintln!(
        "wrote {} ({:.2} s, {} Hz, {} events, peak {:.1} dBFS)",
        args.output,
        x.len() as f64 / args.sr as f64,
        args.sr,
        events.len(),
        20.0 * (peak.max(1e-12) as f64).log10()
    );
    Ok(())
}

fn main() -> ExitCode {
    let argv: Vec<String> = std::env::args().skip(1).collect();
    match run(&argv) {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("render: {e}");
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn demo_is_deterministic_and_bounded() {
        let a = render(&demo_events(), 48_000, 1.0, &[], &[]);
        let b = render(&demo_events(), 48_000, 1.0, &[], &[]);
        assert_eq!(a, b);
        assert!(a.iter().all(|v| v.is_finite() && v.abs() <= 1.0));
        let peak = a.iter().fold(0.0f32, |m, v| m.max(v.abs()));
        assert!(peak > 0.05, "demo is (nearly) silent: {peak}");
    }

    #[test]
    fn demo_midi_file_round_trips() {
        let dir = std::env::temp_dir().join(format!("wbs-render-test-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let p = dir.join("demo.mid");
        write_demo_mid(p.to_str().unwrap()).unwrap();
        let from_file = read_smf(&std::fs::read(&p).unwrap()).unwrap();
        std::fs::remove_dir_all(&dir).ok();
        let direct = demo_events();
        assert_eq!(from_file.len(), direct.len());
        for (a, b) in from_file.iter().zip(&direct) {
            assert_eq!(a.ev, b.ev);
            assert!((a.t - b.t).abs() < 1e-9);
        }
        assert_eq!(
            render(&from_file, 48_000, 0.5, &[], &[]),
            render(&direct, 48_000, 0.5, &[], &[])
        );
    }

    #[test]
    fn automation_acts_at_its_time() {
        let a = read_auto("1.0 pluck_pos 0.1\n0.5 decay 2\n").unwrap();
        assert_eq!((a[0].0, a[1].1), (0.5, Param::PluckPos));
        assert!(read_auto("1.0 nope 1").is_err() && read_auto("1.0 decay").is_err());
        let ev = demo_events();
        let plain = render(&ev, 48_000, 0.5, &[], &[]);
        let moved = render(&ev, 48_000, 0.5, &[], &a[1..]);
        assert_eq!(plain[..48_000], moved[..48_000]);
        assert_ne!(plain, moved);
    }

    #[test]
    fn args_parse() {
        let a: Vec<String> = ["in.mid", "out.wav", "--sr", "96000", "--set", "decay=2.5"]
            .iter()
            .map(|s| s.to_string())
            .collect();
        let p = parse_args(&a).unwrap();
        assert_eq!(p.sr, 96_000);
        assert_eq!(p.sets, vec![(Param::Decay, 2.5)]);
        assert!(parse_args(&["x".to_string()]).is_err());
    }
}
