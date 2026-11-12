//! The interpreter: MIDI keys and velocities in, bass-player [`Gesture`]s out.
//!
//! Round-1 rule table (see `docs/architecture.md`):
//!
//! | Situation | Gestures |
//! |---|---|
//! | Note on, nothing held | `Stop{glide 0}`, then `Pluck` after `pluck_delay_s` |
//! | Note on while another is held, interval <= `legato_max_semis` and velocity below the reference velocity by `legato_vel_margin` | `Stop{glide from velocity}`, no pluck |
//! | Note on while another is held, otherwise | `Stop{glide 0}`, then `Pluck` |
//! | Note off, another key still held | `Stop` back to the most recent held key (pull-off) |
//! | Note off, nothing held | `Lift{time from release velocity}` |
//! | CC64 | per [`PedalMode`] (default off) |
//! | CC11 | scales pluck force of following notes |
//!
//! Interpretation choices that the table leaves open (all are parameters):
//! - The "held note's velocity" a legato note is compared against is the velocity of the
//!   pluck that is currently sounding, so a chain of legato notes is compared with the note
//!   that started it, not with the previous (already soft) legato note.
//! - A legato note at or above `hammer_vel` is a hammer-on (`glide_s = 0`); below it is a
//!   slide whose time goes from `slide_min_s` (just under `hammer_vel`) to `slide_max_s`
//!   (velocity 0).
//! - A plucked note below `ghost_vel` is a ghost note (`pressure < 0.5`).
//! - A new pluck replaces a pluck that is scheduled but not yet played on the same string.
//! - CC120 (all sound off) mutes, CC123 (all notes off) releases everything.
//!
//! The interpreter is causal, deterministic and allocation-free.

use crate::gesture::{Gesture, OPEN_NOTE};

/// Timestamped MIDI input. Velocities and values are normalised 0..1.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum MidiEvent {
    NoteOn { channel: u8, key: u8, velocity: f32 },
    NoteOff { channel: u8, key: u8, velocity: f32 },
    Cc { channel: u8, cc: u8, value: f32 },
}

/// What the sustain pedal (CC64) does. Default `Off`, because the same pedal drives the piano.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub enum PedalMode {
    /// Ignore CC64.
    #[default]
    Off,
    /// While down, releasing the last key does not lift the finger; pedal up lifts it.
    LetRing,
    /// While down, every note played over a held key is legato, whatever its velocity.
    ForceLegato,
}

impl PedalMode {
    pub fn from_index(i: u32) -> Self {
        match i {
            1 => PedalMode::LetRing,
            2 => PedalMode::ForceLegato,
            _ => PedalMode::Off,
        }
    }
}

/// Every threshold and mapping the interpreter uses.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct InterpParams {
    /// Largest interval (semitones) that can be played legato from a held key.
    pub legato_max_semis: f32,
    /// A note over a held key is legato when its velocity is below the sounding pluck's by this much.
    pub legato_vel_margin: f32,
    /// Legato velocity at or above which the note is a hammer-on rather than a slide.
    pub hammer_vel: f32,
    /// Slide time for a legato note just below `hammer_vel`.
    pub slide_min_s: f32,
    /// Slide time for a legato note at velocity 0.
    pub slide_max_s: f32,
    /// Lift time for the fastest release (release velocity 1).
    pub lift_min_s: f32,
    /// Lift time for the slowest release (release velocity 0).
    pub lift_max_s: f32,
    /// Pluck force = velocity ^ `velocity_curve`.
    pub velocity_curve: f32,
    /// Smallest pluck force for any note-on.
    pub min_force: f32,
    /// Plucked notes below this velocity are ghost notes.
    pub ghost_vel: f32,
    /// How much CC11 can reduce pluck force: scale = 1 - depth * (1 - cc11).
    pub cc11_depth: f32,
    /// Delay from the left-hand `Stop` to the right-hand `Pluck`.
    pub pluck_delay_s: f32,
    /// Pluck position, fraction of string length from the bridge.
    pub pluck_pos: f32,
    /// Pluck angle, 0 = parallel to the board.
    pub pluck_angle: f32,
    pub pedal_mode: PedalMode,
}

impl Default for InterpParams {
    fn default() -> Self {
        Self {
            legato_max_semis: 7.0,
            legato_vel_margin: 0.15,
            hammer_vel: 0.4,
            slide_min_s: 0.03,
            slide_max_s: 0.2,
            lift_min_s: 0.015,
            lift_max_s: 0.15,
            velocity_curve: 1.0,
            min_force: 0.05,
            ghost_vel: 0.12,
            cc11_depth: 0.6,
            pluck_delay_s: 0.002,
            pluck_pos: 0.22,
            pluck_angle: 0.3,
            pedal_mode: PedalMode::Off,
        }
    }
}

impl InterpParams {
    /// Replace any non-finite or out-of-range field with something usable.
    pub fn sanitised(mut self) -> Self {
        let d = Self::default();
        fn fix(v: f32, lo: f32, hi: f32, def: f32) -> f32 {
            if v.is_finite() { v.clamp(lo, hi) } else { def }
        }
        self.legato_max_semis = fix(self.legato_max_semis, 0.0, 24.0, d.legato_max_semis);
        self.legato_vel_margin = fix(self.legato_vel_margin, -1.0, 1.0, d.legato_vel_margin);
        self.hammer_vel = fix(self.hammer_vel, 0.0, 1.0, d.hammer_vel);
        self.slide_min_s = fix(self.slide_min_s, 0.001, 2.0, d.slide_min_s);
        self.slide_max_s = fix(self.slide_max_s, self.slide_min_s, 2.0, d.slide_max_s);
        self.lift_min_s = fix(self.lift_min_s, 0.001, 2.0, d.lift_min_s);
        self.lift_max_s = fix(self.lift_max_s, self.lift_min_s, 2.0, d.lift_max_s);
        self.velocity_curve = fix(self.velocity_curve, 0.1, 5.0, d.velocity_curve);
        self.min_force = fix(self.min_force, 0.0, 1.0, d.min_force);
        self.ghost_vel = fix(self.ghost_vel, 0.0, 1.0, d.ghost_vel);
        self.cc11_depth = fix(self.cc11_depth, 0.0, 1.0, d.cc11_depth);
        self.pluck_delay_s = fix(self.pluck_delay_s, 0.0, 0.05, d.pluck_delay_s);
        self.pluck_pos = fix(self.pluck_pos, 0.02, 0.5, d.pluck_pos);
        self.pluck_angle = fix(self.pluck_angle, 0.0, 1.0, d.pluck_angle);
        self
    }
}

const QUEUE_CAP: usize = 16;
const MAX_HELD: usize = 16;

#[derive(Clone, Copy, Debug)]
struct Scheduled {
    due: u64,
    seq: u64,
    g: Gesture,
}

/// Fixed-capacity queue of gestures ordered by (due sample, insertion order).
#[derive(Debug)]
struct GestureQueue {
    items: [Option<Scheduled>; QUEUE_CAP],
    seq: u64,
    dropped: u64,
}

impl GestureQueue {
    fn new() -> Self {
        Self {
            items: [None; QUEUE_CAP],
            seq: 0,
            dropped: 0,
        }
    }

    fn clear(&mut self) {
        self.items = [None; QUEUE_CAP];
    }

    fn push(&mut self, due: u64, g: Gesture) {
        let s = Scheduled {
            due,
            seq: self.seq,
            g,
        };
        self.seq += 1;
        if let Some(slot) = self.items.iter_mut().find(|i| i.is_none()) {
            *slot = Some(s);
            return;
        }
        // Full: evict the earliest entry. Cannot happen with the round-1 rules (at most one
        // pending pluck per string, everything else is due immediately), but stays bounded.
        self.dropped += 1;
        if let Some(idx) = self.earliest_index() {
            self.items[idx] = Some(s);
        }
    }

    fn earliest_index(&self) -> Option<usize> {
        let mut best: Option<(usize, u64, u64)> = None;
        for (i, it) in self.items.iter().enumerate() {
            if let Some(s) = it
                && best.is_none_or(|(_, d, q)| (s.due, s.seq) < (d, q))
            {
                best = Some((i, s.due, s.seq));
            }
        }
        best.map(|b| b.0)
    }

    fn next_due(&self) -> Option<u64> {
        self.items.iter().flatten().map(|s| s.due).min()
    }

    fn pop_due(&mut self, now: u64) -> Option<Gesture> {
        let idx = self.earliest_index()?;
        let s = self.items[idx]?;
        if s.due <= now {
            self.items[idx] = None;
            Some(s.g)
        } else {
            None
        }
    }

    fn cancel_plucks(&mut self, string: u8) {
        for it in self.items.iter_mut() {
            if let Some(s) = it
                && matches!(s.g, Gesture::Pluck { string: st, .. } if st == string)
            {
                *it = None;
            }
        }
    }
}

#[derive(Clone, Copy, Debug, Default)]
struct Held {
    key: u8,
    /// Velocity of the pluck that sounds while this key is the top key.
    ref_vel: f32,
}

/// Turns MIDI into gestures. Round 1: everything on string 0.
#[derive(Debug)]
pub struct Interpreter {
    params: InterpParams,
    sample_rate: f64,
    held: [Held; MAX_HELD],
    n_held: usize,
    queue: GestureQueue,
    cc11: f32,
    pedal_down: bool,
    /// LetRing: the last key was released while the pedal was down.
    sustained: bool,
}

impl Default for Interpreter {
    fn default() -> Self {
        Self::new(InterpParams::default())
    }
}

impl Interpreter {
    pub fn new(params: InterpParams) -> Self {
        Self {
            params: params.sanitised(),
            sample_rate: 48_000.0,
            held: [Held::default(); MAX_HELD],
            n_held: 0,
            queue: GestureQueue::new(),
            cc11: 1.0,
            pedal_down: false,
            sustained: false,
        }
    }

    pub fn prepare(&mut self, sample_rate: f64) {
        self.sample_rate = sample_rate;
        self.reset();
    }

    pub fn reset(&mut self) {
        self.n_held = 0;
        self.queue.clear();
        self.cc11 = 1.0;
        self.pedal_down = false;
        self.sustained = false;
    }

    pub fn params(&self) -> &InterpParams {
        &self.params
    }

    pub fn set_params(&mut self, p: InterpParams) {
        self.params = p.sanitised();
    }

    /// Gestures dropped because the queue was full (should stay 0).
    pub fn dropped(&self) -> u64 {
        self.queue.dropped
    }

    /// Number of keys currently held.
    pub fn held_count(&self) -> usize {
        self.n_held
    }

    /// Earliest sample at which a queued gesture becomes due.
    pub fn next_due(&self) -> Option<u64> {
        self.queue.next_due()
    }

    /// Pop the next gesture due at or before `now`, in order.
    pub fn pop_due(&mut self, now: u64) -> Option<Gesture> {
        self.queue.pop_due(now)
    }

    /// Interpret one MIDI event arriving at absolute sample `now`.
    pub fn handle(&mut self, now: u64, ev: MidiEvent) {
        match ev {
            MidiEvent::NoteOn { key, velocity, .. } if velocity > 0.0 => {
                self.note_on(now, key, sanitise_unit(velocity))
            }
            MidiEvent::NoteOn { key, .. } => self.note_off(now, key, 0.5),
            MidiEvent::NoteOff { key, velocity, .. } => {
                self.note_off(now, key, sanitise_unit(velocity))
            }
            MidiEvent::Cc { cc, value, .. } => self.cc(now, cc, sanitise_unit(value)),
        }
    }

    fn semis(key: u8) -> f32 {
        key.saturating_sub(OPEN_NOTE[0]) as f32
    }

    fn top(&self) -> Option<Held> {
        (self.n_held > 0).then(|| self.held[self.n_held - 1])
    }

    fn remove_held(&mut self, key: u8) -> Option<usize> {
        let idx = self.held[..self.n_held].iter().position(|h| h.key == key)?;
        self.held.copy_within(idx + 1..self.n_held, idx);
        self.n_held -= 1;
        Some(idx)
    }

    fn push_held(&mut self, h: Held) {
        if self.n_held == MAX_HELD {
            self.held.copy_within(1.., 0);
            self.n_held -= 1;
        }
        self.held[self.n_held] = h;
        self.n_held += 1;
    }

    fn pluck_force(&self, vel: f32) -> f32 {
        let p = &self.params;
        let scale = 1.0 - p.cc11_depth * (1.0 - self.cc11);
        (vel.powf(p.velocity_curve) * scale).clamp(p.min_force, 1.0)
    }

    fn pluck_pressure(&self, vel: f32) -> f32 {
        let g = self.params.ghost_vel;
        if g > 0.0 && vel < g {
            0.2 + 0.25 * (vel / g)
        } else {
            1.0
        }
    }

    fn glide_for(&self, vel: f32) -> f32 {
        let p = &self.params;
        if vel >= p.hammer_vel {
            0.0
        } else {
            let t = if p.hammer_vel > 0.0 {
                vel / p.hammer_vel
            } else {
                0.0
            };
            p.slide_max_s + (p.slide_min_s - p.slide_max_s) * t
        }
    }

    fn lift_for(&self, release_vel: f32) -> f32 {
        let p = &self.params;
        p.lift_max_s + (p.lift_min_s - p.lift_max_s) * release_vel
    }

    fn delay_samples(&self, s: f32) -> u64 {
        (s as f64 * self.sample_rate).round().max(0.0) as u64
    }

    fn note_on(&mut self, now: u64, key: u8, vel: f32) {
        self.remove_held(key);
        self.sustained = false;
        let semis = Self::semis(key);
        let force_legato = self.params.pedal_mode == PedalMode::ForceLegato && self.pedal_down;
        let legato_from = self.top().filter(|h| {
            let interval = (Self::semis(h.key) - semis).abs();
            interval <= self.params.legato_max_semis
                && (force_legato || vel < h.ref_vel - self.params.legato_vel_margin)
        });
        if let Some(h) = legato_from {
            self.queue.push(
                now,
                Gesture::Stop {
                    string: 0,
                    semis,
                    glide_s: self.glide_for(vel),
                    pressure: 1.0,
                },
            );
            self.push_held(Held {
                key,
                ref_vel: h.ref_vel,
            });
        } else {
            self.queue.push(
                now,
                Gesture::Stop {
                    string: 0,
                    semis,
                    glide_s: 0.0,
                    pressure: self.pluck_pressure(vel),
                },
            );
            self.queue.cancel_plucks(0);
            let due = now + self.delay_samples(self.params.pluck_delay_s);
            self.queue.push(
                due,
                Gesture::Pluck {
                    string: 0,
                    force: self.pluck_force(vel),
                    pos: self.params.pluck_pos,
                    angle: self.params.pluck_angle,
                },
            );
            self.push_held(Held { key, ref_vel: vel });
        }
    }

    fn note_off(&mut self, now: u64, key: u8, release_vel: f32) {
        let Some(top) = self.top() else { return };
        let was_top = top.key == key;
        if self.remove_held(key).is_none() || !was_top {
            return;
        }
        if let Some(back) = self.top() {
            // Pull-off back to the key still held; it inherits the sounding pluck.
            self.held[self.n_held - 1].ref_vel = top.ref_vel;
            self.queue.push(
                now,
                Gesture::Stop {
                    string: 0,
                    semis: Self::semis(back.key),
                    glide_s: 0.0,
                    pressure: 1.0,
                },
            );
        } else if self.params.pedal_mode == PedalMode::LetRing && self.pedal_down {
            self.sustained = true;
        } else {
            self.queue.push(
                now,
                Gesture::Lift {
                    string: 0,
                    time_s: self.lift_for(release_vel),
                },
            );
        }
    }

    fn cc(&mut self, now: u64, cc: u8, value: f32) {
        match cc {
            11 => self.cc11 = value,
            64 => {
                let down = value >= 0.5;
                let was = self.pedal_down;
                self.pedal_down = down;
                if was && !down && self.sustained {
                    self.sustained = false;
                    if self.n_held == 0 {
                        self.queue.push(
                            now,
                            Gesture::Lift {
                                string: 0,
                                time_s: self.lift_for(0.5),
                            },
                        );
                    }
                }
            }
            120 => {
                self.n_held = 0;
                self.sustained = false;
                self.queue.clear();
                self.queue.push(
                    now,
                    Gesture::Mute {
                        string: 0,
                        time_s: 0.01,
                    },
                );
            }
            123 if self.n_held > 0 || self.sustained => {
                self.n_held = 0;
                self.sustained = false;
                self.queue.push(
                    now,
                    Gesture::Lift {
                        string: 0,
                        time_s: self.lift_for(0.5),
                    },
                );
            }
            _ => {}
        }
    }
}

fn sanitise_unit(v: f32) -> f32 {
    if v.is_finite() {
        v.clamp(0.0, 1.0)
    } else {
        0.0
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const SR: f64 = 48_000.0;

    fn interp() -> Interpreter {
        let mut i = Interpreter::default();
        i.prepare(SR);
        i
    }

    fn on(key: u8, vel: f32) -> MidiEvent {
        MidiEvent::NoteOn {
            channel: 0,
            key,
            velocity: vel,
        }
    }

    fn off(key: u8, vel: f32) -> MidiEvent {
        MidiEvent::NoteOff {
            channel: 0,
            key,
            velocity: vel,
        }
    }

    fn cc(cc: u8, value: f32) -> MidiEvent {
        MidiEvent::Cc {
            channel: 0,
            cc,
            value,
        }
    }

    /// Feed events, then drain everything due up to `until`, returning (sample, gesture).
    fn run(i: &mut Interpreter, events: &[(u64, MidiEvent)], until: u64) -> Vec<(u64, Gesture)> {
        let mut out = Vec::new();
        let mut ev = events.iter().peekable();
        for now in 0..=until {
            while let Some(&&(t, e)) = ev.peek() {
                if t != now {
                    break;
                }
                i.handle(now, e);
                ev.next();
            }
            while let Some(g) = i.pop_due(now) {
                out.push((now, g));
            }
        }
        out
    }

    fn delay() -> u64 {
        (InterpParams::default().pluck_delay_s as f64 * SR).round() as u64
    }

    #[test]
    fn note_on_nothing_held_stops_then_plucks() {
        let mut i = interp();
        let g = run(&mut i, &[(10, on(40, 0.8))], 1000);
        assert_eq!(g.len(), 2, "{g:?}");
        assert_eq!(
            g[0],
            (
                10,
                Gesture::Stop {
                    string: 0,
                    semis: 12.0,
                    glide_s: 0.0,
                    pressure: 1.0
                }
            )
        );
        match g[1] {
            (t, Gesture::Pluck { force, pos, .. }) => {
                assert_eq!(t, 10 + delay());
                assert!((force - 0.8).abs() < 1e-6);
                assert!((pos - InterpParams::default().pluck_pos).abs() < 1e-6);
            }
            other => panic!("expected pluck, got {other:?}"),
        }
    }

    #[test]
    fn notes_below_e1_clamp_to_open_string() {
        let mut i = interp();
        let g = run(&mut i, &[(0, on(20, 0.8))], 500);
        assert!(matches!(g[0].1, Gesture::Stop { semis, .. } if semis == 0.0));
    }

    #[test]
    fn soft_note_over_held_key_is_legato_without_pluck() {
        // Hammer-on: velocity below margin but above hammer_vel.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(40, 0.8)), (2000, on(42, 0.5))], 4000);
        let after: Vec<_> = g.iter().filter(|(t, _)| *t >= 2000).collect();
        assert_eq!(after.len(), 1, "{after:?}");
        assert!(
            matches!(after[0].1, Gesture::Stop { semis, glide_s, .. } if semis == 14.0 && glide_s == 0.0)
        );

        // Slide: very soft, glide between the min and max slide times, softer = longer.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(40, 0.8)), (2000, on(45, 0.1))], 4000);
        let after: Vec<_> = g.iter().filter(|(t, _)| *t >= 2000).collect();
        assert_eq!(after.len(), 1, "{after:?}");
        let Gesture::Stop { glide_s: g1, .. } = after[0].1 else {
            panic!()
        };
        let p = InterpParams::default();
        assert!(g1 > p.slide_min_s && g1 < p.slide_max_s, "{g1}");
        let mut i = interp();
        let g = run(&mut i, &[(0, on(40, 0.8)), (2000, on(45, 0.02))], 4000);
        let Gesture::Stop { glide_s: g2, .. } = g.last().unwrap().1 else {
            panic!()
        };
        assert!(g2 > g1);
    }

    #[test]
    fn legato_chain_compares_with_the_sounding_pluck() {
        let mut i = interp();
        let ev = [
            (0, on(40, 0.8)),
            (1000, on(42, 0.5)),
            (2000, on(44, 0.5)), // still 0.3 below the 0.8 pluck
        ];
        let g = run(&mut i, &ev, 4000);
        assert_eq!(
            g.iter()
                .filter(|(_, g)| matches!(g, Gesture::Pluck { .. }))
                .count(),
            1
        );
    }

    #[test]
    fn note_over_held_key_otherwise_replucks() {
        // Too loud for legato.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(40, 0.8)), (2000, on(42, 0.75))], 4000);
        let after: Vec<_> = g.iter().filter(|(t, _)| *t >= 2000).map(|x| x.1).collect();
        assert!(matches!(after[0], Gesture::Stop { glide_s, .. } if glide_s == 0.0));
        assert!(matches!(after[1], Gesture::Pluck { .. }));
        // Interval too wide.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(40, 0.8)), (2000, on(52, 0.3))], 4000);
        let after: Vec<_> = g.iter().filter(|(t, _)| *t >= 2000).map(|x| x.1).collect();
        assert_eq!(after.len(), 2);
        assert!(matches!(after[1], Gesture::Pluck { .. }));
    }

    #[test]
    fn note_off_with_another_held_pulls_off() {
        let mut i = interp();
        let ev = [(0, on(40, 0.8)), (1000, on(43, 0.5)), (3000, off(43, 0.5))];
        let g = run(&mut i, &ev, 5000);
        let last = g.last().unwrap();
        assert_eq!(last.0, 3000);
        assert!(
            matches!(last.1, Gesture::Stop { semis, glide_s, .. } if semis == 12.0 && glide_s == 0.0)
        );
        // Releasing a key that is not on top changes nothing.
        let mut i = interp();
        let ev = [(0, on(40, 0.8)), (1000, on(43, 0.5)), (3000, off(40, 0.5))];
        let g = run(&mut i, &ev, 5000);
        assert!(g.iter().all(|(t, _)| *t < 3000));
        assert_eq!(i.held_count(), 1);
    }

    #[test]
    fn note_off_nothing_held_lifts_with_release_time() {
        let p = InterpParams::default();
        let mut i = interp();
        let g = run(&mut i, &[(0, on(40, 0.8)), (2000, off(40, 1.0))], 3000);
        assert!(
            matches!(g.last().unwrap(), (2000, Gesture::Lift { time_s, .. }) if (*time_s - p.lift_min_s).abs() < 1e-6)
        );
        let mut i = interp();
        let g = run(&mut i, &[(0, on(40, 0.8)), (2000, off(40, 0.0))], 3000);
        assert!(
            matches!(g.last().unwrap(), (2000, Gesture::Lift { time_s, .. }) if (*time_s - p.lift_max_s).abs() < 1e-6)
        );
        // Note-on with velocity 0 is a note-off.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(40, 0.8)), (2000, on(40, 0.0))], 3000);
        assert!(matches!(g.last().unwrap().1, Gesture::Lift { .. }));
    }

    #[test]
    fn pedal_is_ignored_by_default() {
        let mut i = interp();
        let ev = [(0, cc(64, 1.0)), (10, on(40, 0.8)), (2000, off(40, 0.5))];
        let g = run(&mut i, &ev, 3000);
        assert!(matches!(g.last().unwrap(), (2000, Gesture::Lift { .. })));
    }

    #[test]
    fn pedal_let_ring_defers_lift_to_pedal_up() {
        let mut i = Interpreter::new(InterpParams {
            pedal_mode: PedalMode::LetRing,
            ..Default::default()
        });
        i.prepare(SR);
        let ev = [
            (0, cc(64, 1.0)),
            (10, on(40, 0.8)),
            (2000, off(40, 0.5)),
            (4000, cc(64, 0.0)),
        ];
        let g = run(&mut i, &ev, 5000);
        assert!(!g.iter().any(|(t, _)| *t == 2000));
        assert!(matches!(g.last().unwrap(), (4000, Gesture::Lift { .. })));
    }

    #[test]
    fn pedal_force_legato_ignores_velocity() {
        let mut i = Interpreter::new(InterpParams {
            pedal_mode: PedalMode::ForceLegato,
            ..Default::default()
        });
        i.prepare(SR);
        let ev = [(0, cc(64, 1.0)), (10, on(40, 0.8)), (2000, on(42, 1.0))];
        let g = run(&mut i, &ev, 4000);
        let after: Vec<_> = g.iter().filter(|(t, _)| *t >= 2000).collect();
        assert_eq!(after.len(), 1);
        assert!(matches!(after[0].1, Gesture::Stop { .. }));
    }

    #[test]
    fn cc11_scales_following_plucks() {
        let mut i = interp();
        let ev = [(0, cc(11, 0.0)), (10, on(40, 1.0))];
        let g = run(&mut i, &ev, 1000);
        let Gesture::Pluck { force, .. } = g.last().unwrap().1 else {
            panic!()
        };
        assert!((force - (1.0 - InterpParams::default().cc11_depth)).abs() < 1e-6);
    }

    #[test]
    fn soft_pluck_is_a_ghost_note() {
        let mut i = interp();
        let g = run(&mut i, &[(0, on(40, 0.05))], 1000);
        assert!(matches!(g[0].1, Gesture::Stop { pressure, .. } if pressure < 0.5));
        assert!(matches!(g[1].1, Gesture::Pluck { .. }));
    }

    #[test]
    fn new_pluck_replaces_pending_pluck() {
        let mut i = interp();
        let g = run(&mut i, &[(0, on(40, 0.8)), (1, on(52, 0.8))], 1000);
        let plucks: Vec<_> = g
            .iter()
            .filter(|(_, g)| matches!(g, Gesture::Pluck { .. }))
            .collect();
        assert_eq!(plucks.len(), 1);
        assert_eq!(plucks[0].0, 1 + delay());
        assert_eq!(i.dropped(), 0);
    }

    #[test]
    fn same_time_gestures_come_out_in_order() {
        let mut i = interp();
        let mut i2 = interp();
        i.handle(5, on(40, 0.8));
        i.handle(5, off(40, 0.8));
        let a = i.pop_due(5).unwrap();
        let b = i.pop_due(5).unwrap();
        assert!(matches!(a, Gesture::Stop { .. }));
        assert!(matches!(b, Gesture::Lift { .. }));
        i2.handle(0, cc(120, 1.0));
        assert!(matches!(i2.pop_due(0), Some(Gesture::Mute { .. })));
    }
}
