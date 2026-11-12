//! Real-time-safe MIDI logger.
//!
//! The audio thread pushes fixed-size [`Record`]s into a lock-free SPSC ring (`rtrb`); a
//! background thread drains it and appends JSON lines to
//! `~/.local/state/walking-bass-synth/midi-<start-timestamp>.jsonl`. The file is created on
//! the first record, so scanning the plugin creates no files. Nothing on the audio thread
//! allocates, locks or does I/O: `push` is a wait-free ring write plus atomic increments.

use std::fs::{File, OpenOptions};
use std::io::{BufWriter, Write};
use std::path::PathBuf;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering};
use std::thread::JoinHandle;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

const RING: usize = 4096;

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Kind {
    NoteOn,
    NoteOff,
    Cc,
}

/// One received event, as plain data.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Record {
    pub kind: Kind,
    pub channel: u8,
    /// Key for notes, controller number for CCs.
    pub number: u8,
    /// Velocity (notes) or value (CCs), 0..1 as the host sent it.
    pub value: f32,
    /// Absolute sample time since the plugin was activated.
    pub sample: u64,
    /// Monotonic nanoseconds since the logger started (taken at the start of the block).
    pub mono_ns: u64,
}

struct Shared {
    stop: AtomicBool,
    dropped: AtomicU64,
    sample_rate: AtomicU32,
}

/// Audio-thread side.
pub struct MidiLogger {
    producer: rtrb::Producer<Record>,
    shared: Arc<Shared>,
    epoch: Instant,
    thread: Option<JoinHandle<()>>,
}

impl MidiLogger {
    /// Start the background writer. Call from a non-real-time thread.
    pub fn start(dir: PathBuf) -> std::io::Result<Self> {
        let (producer, consumer) = rtrb::RingBuffer::new(RING);
        let shared = Arc::new(Shared {
            stop: AtomicBool::new(false),
            dropped: AtomicU64::new(0),
            sample_rate: AtomicU32::new(0),
        });
        let epoch = Instant::now();
        let start_unix = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default();
        let sh = shared.clone();
        let thread = std::thread::Builder::new()
            .name("walking-bass-midi-log".into())
            .spawn(move || writer_thread(consumer, sh, dir, start_unix))?;
        Ok(Self {
            producer,
            shared,
            epoch,
            thread: Some(thread),
        })
    }

    /// Nanoseconds since the logger started. A vDSO clock read: no syscall, lock or allocation.
    #[inline]
    pub fn now_ns(&self) -> u64 {
        self.epoch.elapsed().as_nanos() as u64
    }

    pub fn set_sample_rate(&self, sr: f32) {
        self.shared.sample_rate.store(sr as u32, Ordering::Relaxed);
    }

    /// Wait-free; drops (and counts) the record if the ring is full.
    #[inline]
    pub fn push(&mut self, r: Record) {
        if self.producer.push(r).is_err() {
            self.shared.dropped.fetch_add(1, Ordering::Relaxed);
        }
    }
}

impl Drop for MidiLogger {
    fn drop(&mut self) {
        self.shared.stop.store(true, Ordering::Release);
        if let Some(t) = self.thread.take() {
            let _ = t.join();
        }
    }
}

/// `~/.local/state/walking-bass-synth` (honours `XDG_STATE_HOME`).
pub fn default_dir() -> Option<PathBuf> {
    if let Some(x) = std::env::var_os("XDG_STATE_HOME").filter(|x| !x.is_empty()) {
        return Some(PathBuf::from(x).join("walking-bass-synth"));
    }
    std::env::var_os("HOME").map(|h| {
        PathBuf::from(h)
            .join(".local")
            .join("state")
            .join("walking-bass-synth")
    })
}

/// UTC `YYYYMMDDTHHMMSS.mmmZ` from a Unix time (civil-from-days, no time crate needed).
pub fn timestamp(d: Duration) -> String {
    let secs = d.as_secs() as i64;
    let days = secs.div_euclid(86_400);
    let sod = secs.rem_euclid(86_400);
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = if month <= 2 { y + 1 } else { y };
    format!(
        "{year:04}{month:02}{day:02}T{:02}{:02}{:02}.{:03}Z",
        sod / 3600,
        (sod / 60) % 60,
        sod % 60,
        d.subsec_millis()
    )
}

pub fn record_json(r: &Record) -> String {
    let (kind, num_key, val_key) = match r.kind {
        Kind::NoteOn => ("note_on", "key", "velocity"),
        Kind::NoteOff => ("note_off", "key", "velocity"),
        Kind::Cc => ("cc", "cc", "value"),
    };
    let v = if r.value.is_finite() { r.value } else { 0.0 };
    format!(
        "{{\"type\":\"{kind}\",\"channel\":{},\"{num_key}\":{},\"{val_key}\":{v},\"sample\":{},\"mono_ns\":{}}}",
        r.channel, r.number, r.sample, r.mono_ns
    )
}

fn open_log(dir: &PathBuf, start_unix: Duration) -> Option<(PathBuf, BufWriter<File>)> {
    std::fs::create_dir_all(dir).ok()?;
    let ts = timestamp(start_unix);
    for n in 0..100 {
        let name = if n == 0 {
            format!("midi-{ts}.jsonl")
        } else {
            format!("midi-{ts}-{n}.jsonl")
        };
        let path = dir.join(name);
        if let Ok(f) = OpenOptions::new().append(true).create_new(true).open(&path) {
            return Some((path, BufWriter::new(f)));
        }
    }
    None
}

fn writer_thread(
    mut consumer: rtrb::Consumer<Record>,
    shared: Arc<Shared>,
    dir: PathBuf,
    start_unix: Duration,
) {
    let mut out: Option<BufWriter<File>> = None;
    let mut failed = false;
    let mut reported_dropped = 0u64;
    loop {
        let stopping = shared.stop.load(Ordering::Acquire);
        let mut wrote = false;
        while let Ok(r) = consumer.pop() {
            if out.is_none() && !failed {
                match open_log(&dir, start_unix) {
                    Some((_, mut w)) => {
                        let _ = writeln!(
                            w,
                            "{{\"type\":\"session\",\"plugin\":\"walking-bass\",\"version\":\"{}\",\"start_unix_s\":{:.3},\"sample_rate\":{}}}",
                            env!("CARGO_PKG_VERSION"),
                            start_unix.as_secs_f64(),
                            shared.sample_rate.load(Ordering::Relaxed)
                        );
                        out = Some(w);
                    }
                    None => failed = true,
                }
            }
            if let Some(w) = out.as_mut() {
                let _ = writeln!(w, "{}", record_json(&r));
                wrote = true;
            }
        }
        let dropped = shared.dropped.load(Ordering::Relaxed);
        if dropped != reported_dropped
            && let Some(w) = out.as_mut()
        {
            let _ = writeln!(w, "{{\"type\":\"dropped\",\"total\":{dropped}}}");
            reported_dropped = dropped;
            wrote = true;
        }
        if wrote && let Some(w) = out.as_mut() {
            let _ = w.flush();
        }
        if stopping {
            break;
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    if let Some(mut w) = out {
        let _ = w.flush();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn timestamp_formats_utc() {
        // 2026-11-12T13:05:01.250Z
        let d = Duration::from_millis(1_794_488_701_250);
        assert_eq!(timestamp(d), "20261112T130501.250Z");
        assert_eq!(timestamp(Duration::ZERO), "19700101T000000.000Z");
    }

    #[test]
    fn logger_writes_json_lines() {
        let dir = std::env::temp_dir().join(format!("wbs-logger-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        {
            let mut l = MidiLogger::start(dir.clone()).unwrap();
            l.set_sample_rate(48_000.0);
            l.push(Record {
                kind: Kind::NoteOn,
                channel: 0,
                number: 40,
                value: 0.5,
                sample: 128,
                mono_ns: l.now_ns(),
            });
            l.push(Record {
                kind: Kind::Cc,
                channel: 1,
                number: 64,
                value: 1.0,
                sample: 256,
                mono_ns: l.now_ns(),
            });
        }
        let files: Vec<_> = std::fs::read_dir(&dir).unwrap().flatten().collect();
        assert_eq!(files.len(), 1);
        let name = files[0].file_name().into_string().unwrap();
        assert!(
            name.starts_with("midi-") && name.ends_with(".jsonl"),
            "{name}"
        );
        let text = std::fs::read_to_string(files[0].path()).unwrap();
        let lines: Vec<_> = text.lines().collect();
        assert_eq!(lines.len(), 3, "{text}");
        assert!(lines[0].contains("\"type\":\"session\"") && lines[0].contains("48000"));
        assert!(lines[1].starts_with(
            "{\"type\":\"note_on\",\"channel\":0,\"key\":40,\"velocity\":0.5,\"sample\":128"
        ));
        assert!(lines[2].contains("\"type\":\"cc\"") && lines[2].contains("\"cc\":64"));
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn no_file_without_records() {
        let dir = std::env::temp_dir().join(format!("wbs-logger-empty-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        drop(MidiLogger::start(dir.clone()).unwrap());
        assert!(!dir.exists());
    }
}
