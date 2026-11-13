//! Real-time cost of the finite-difference core: time per 64-sample engine block with all
//! four strings ringing and every string's finger sliding, at 48 and 96 kHz.
//!
//! ```text
//! taskset -c 2 cargo run --release -p walking-bass-dsp --example fd_bench [seconds] [core]
//! ```
//!
//! Prints mean, 99th and 99.9th percentile and worst block time, each as a fraction of the
//! block period (64 / sample rate), and how many blocks overran it. The first second is
//! warm-up and not counted. The worst case on a desktop is dominated by preemption (it lands
//! as often on blocks without a gesture); pin to a core and run on an idle machine.

use std::time::Instant;

use dsp::gesture::{FingerTarget, Gesture, STRINGS};
use dsp::{Engine, Param};

const BLOCK: usize = 64;

fn main() {
    let secs: f64 = std::env::args()
        .nth(1)
        .map_or(20.0, |s| s.parse().expect("seconds"));
    // Optional second argument: 0 = time the waveguide instead (a baseline for how much of
    // the worst case is the machine rather than the core).
    let core: f64 = std::env::args()
        .nth(2)
        .map_or(1.0, |s| s.parse().expect("core"));
    for fs in [48_000.0, 96_000.0] {
        let mut e = Engine::default();
        e.set_param(Param::Core, core);
        e.prepare(fs);
        let mut buf = [0.0f32; BLOCK];
        let blocks = (secs * fs / BLOCK as f64) as usize;
        let warm = (fs / BLOCK as f64) as usize;
        let mut times = Vec::with_capacity(blocks);
        let pluck_every = (0.5 * fs / BLOCK as f64) as usize;
        let slide_every = (0.3 * fs / BLOCK as f64) as usize;
        let mut up = [true; STRINGS];
        let mut sink = 0.0f32;
        let mut worst_gesture = 0.0f64;
        let mut worst_quiet = 0.0f64;
        for b in 0..blocks {
            let mut gestured = false;
            for (s, up) in up.iter_mut().enumerate() {
                gestured |= b % slide_every == s || b % pluck_every == s;
                if b % slide_every == s {
                    *up = !*up;
                    let semis = if *up { 9.0 } else { 2.0 };
                    e.apply_gesture(&Gesture::Finger {
                        string: s as u8,
                        finger: 0,
                        target: FingerTarget::Contact {
                            semis,
                            pressure: 1.0,
                        },
                        travel_s: 0.25,
                        pressure_s: 0.005,
                        impulse: [0.0; 2],
                    });
                }
                if b % pluck_every == s {
                    e.apply_gesture(&Gesture::Pluck {
                        string: s as u8,
                        force: 0.6,
                        pos: 0.22,
                        angle: 0.0,
                        load_s: 0.003,
                    });
                }
            }
            let t = Instant::now();
            e.process(&mut buf);
            let dt = t.elapsed().as_secs_f64();
            sink += buf[0];
            if b >= warm {
                times.push(dt);
                if gestured {
                    worst_gesture = worst_gesture.max(dt);
                } else {
                    worst_quiet = worst_quiet.max(dt);
                }
            }
        }
        std::hint::black_box(sink);
        times.sort_by(|a, b| a.partial_cmp(b).unwrap());
        let period = BLOCK as f64 / fs;
        let mean = times.iter().sum::<f64>() / times.len() as f64;
        let p99 = times[(times.len() as f64 * 0.99) as usize];
        let max = times[times.len() - 1];
        let p999 = times[(times.len() as f64 * 0.999) as usize];
        let over = times.iter().filter(|&&t| t > period).count();
        let n: Vec<usize> = e.cores().iter().map(|c| c.fd().grid().unwrap().n).collect();
        let model = if core >= 0.5 { "FD" } else { "waveguide" };
        println!(
            "{model} {fs:.0} Hz, grid N = {n:?}: block period {:.0} us; mean {:.1} us ({:.1} %), p99 {:.1} us ({:.1} %), worst {:.1} us ({:.1} %), {} blocks",
            period * 1e6,
            mean * 1e6,
            100.0 * mean / period,
            p99 * 1e6,
            100.0 * p99 / period,
            max * 1e6,
            100.0 * max / period,
            times.len()
        );
        println!(
            "    p99.9 {:.1} us ({:.1} %), {over} blocks over the period",
            p999 * 1e6,
            100.0 * p999 / period
        );
        println!(
            "    worst block with a gesture {:.1} us ({:.1} %), worst block without {:.1} us ({:.1} %)",
            worst_gesture * 1e6,
            100.0 * worst_gesture / period,
            worst_quiet * 1e6,
            100.0 * worst_quiet / period
        );
    }
}
