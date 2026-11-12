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
//! | Note off, nothing held | `Lift{lift_s}` (release velocity only with `release_vel_depth` > 0) |
//! | CC64 | per [`PedalMode`] (default let ring, as SWAM does) |
//! | CC11 | scales pluck force of following notes (`cc11_depth`, default 0) |
//!
//! Pitch: the sounding note is the MIDI key plus `transpose` (default -12, SWAM's convention:
//! key 40 is the open E string, E1).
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
//! Scheduling: a pluck is due `pluck_delay_s` after its note-on. Each pluck is owned by the
//! note that scheduled it (a generation number). When that note stops being the one that
//! sounds (its key is released, or a legato note retargets the finger) before the pluck is due,
//! the pluck is played at once, ahead of the gesture that made it obsolete, so no pluck ever
//! sounds after its key was released or at a pitch other than its own. A new plucked note
//! cancels the old pending pluck instead (it replaces it).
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

/// What the sustain pedal (CC64) does. Default `LetRing`, which is what SWAM Double Bass does
/// (measured, `docs/swam-measurements.md`).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub enum PedalMode {
    /// Ignore CC64.
    Off,
    /// "Let ring", as SWAM: down at note-off (or within the damping that follows) keeps the
    /// note ringing with its natural decay; up with no key held starts the note-off damping.
    #[default]
    LetRing,
    /// While down, every note played over a held key is legato, whatever its velocity.
    ForceLegato,
}

impl PedalMode {
    pub fn from_index(i: u32) -> Self {
        match i {
            0 => PedalMode::Off,
            2 => PedalMode::ForceLegato,
            _ => PedalMode::LetRing,
        }
    }

    pub fn index(self) -> u32 {
        match self {
            PedalMode::Off => 0,
            PedalMode::LetRing => 1,
            PedalMode::ForceLegato => 2,
        }
    }
}

/// CC64 value (0..127) at or above which the pedal is down; 63 counts as up.
pub const PEDAL_THRESHOLD: f32 = 64.0;

/// Every threshold and mapping the interpreter uses.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct InterpParams {
    /// Semitones from the MIDI key to the sounding note (integer, -24..=12). Default -12:
    /// key 40 sounds E1, as SWAM Double Bass.
    pub transpose: i32,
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
    /// Lift time (onset of the note-off damping) at release velocity 0.5, or always when
    /// `release_vel_depth` is 0.
    pub lift_s: f32,
    /// How much release velocity changes the lift time: time = `lift_s` * 4^(depth * (1 - 2 rv)),
    /// so at depth 1 the fastest release lifts 4x faster and the slowest 4x slower.
    /// Default 0: SWAM ignores release velocity.
    pub release_vel_depth: f32,
    /// Pluck force = velocity ^ `velocity_curve`.
    pub velocity_curve: f32,
    /// Smallest pluck force for any note-on.
    pub min_force: f32,
    /// Plucked notes below this velocity are ghost notes.
    pub ghost_vel: f32,
    /// How much CC11 can reduce pluck force: scale = 1 - depth * (1 - cc11). Default 0:
    /// SWAM ignores CC11 in pizzicato.
    pub cc11_depth: f32,
    /// Delay from the left-hand `Stop` to the right-hand `Pluck`.
    pub pluck_delay_s: f32,
    /// Pluck position, fraction of the current sounding length from the bridge.
    pub pluck_pos: f32,
    /// Pluck angle, 0 = parallel to the board.
    pub pluck_angle: f32,
    pub pedal_mode: PedalMode,
}

impl Default for InterpParams {
    fn default() -> Self {
        Self {
            transpose: -12,
            legato_max_semis: 7.0,
            legato_vel_margin: 0.15,
            hammer_vel: 0.4,
            slide_min_s: 0.03,
            slide_max_s: 0.2,
            lift_s: 0.03,
            release_vel_depth: 0.0,
            velocity_curve: 1.7,
            min_force: 0.01,
            ghost_vel: 0.12,
            cc11_depth: 0.0,
            pluck_delay_s: 0.002,
            pluck_pos: 0.22,
            pluck_angle: 0.3,
            pedal_mode: PedalMode::LetRing,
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
        self.transpose = self.transpose.clamp(-24, 12);
        self.legato_max_semis = fix(self.legato_max_semis, 0.0, 24.0, d.legato_max_semis);
        self.legato_vel_margin = fix(self.legato_vel_margin, -1.0, 1.0, d.legato_vel_margin);
        self.hammer_vel = fix(self.hammer_vel, 0.0, 1.0, d.hammer_vel);
        self.slide_min_s = fix(self.slide_min_s, 0.001, 2.0, d.slide_min_s);
        self.slide_max_s = fix(self.slide_max_s, self.slide_min_s, 2.0, d.slide_max_s);
        self.lift_s = fix(self.lift_s, 0.001, 2.0, d.lift_s);
        self.release_vel_depth = fix(self.release_vel_depth, 0.0, 1.0, d.release_vel_depth);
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

/// Owner of a gesture that no note owns (stops, lifts, mutes).
const NO_OWNER: u32 = 0;

#[derive(Clone, Copy, Debug)]
struct Scheduled {
    due: u64,
    seq: u64,
    /// Generation of the note that scheduled it, or [`NO_OWNER`].
    owner: u32,
    g: Gesture,
}

/// How much a gesture matters if the queue overflows: the lowest is evicted first.
/// A release (`Lift`) or `Mute` is never evicted for anything but a newer release.
fn keep_rank(g: &Gesture) -> u8 {
    match g {
        Gesture::Pluck { .. } => 0,
        Gesture::Stop { .. } => 1,
        Gesture::Lift { .. } | Gesture::Mute { .. } => 2,
    }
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

    fn next_seq(&mut self) -> u64 {
        let s = self.seq;
        self.seq += 1;
        s
    }

    fn push(&mut self, due: u64, owner: u32, g: Gesture) {
        let s = Scheduled {
            due,
            seq: self.next_seq(),
            owner,
            g,
        };
        if let Some(slot) = self.items.iter_mut().find(|i| i.is_none()) {
            *slot = Some(s);
            return;
        }
        // Full. Cannot happen when the queue is drained after every event (the engine does):
        // it then holds at most one pending pluck plus one event's immediate gestures. Stay
        // bounded anyway: evict the least important entry (plucks first, then stops, then the
        // oldest release), and drop the new gesture instead if it matters less than all of them.
        self.dropped += 1;
        let victim = self
            .items
            .iter()
            .enumerate()
            .filter_map(|(i, it)| it.map(|x| (i, keep_rank(&x.g), x.due, x.seq)))
            .min_by_key(|&(_, rank, due, seq)| (rank, due, seq));
        if let Some((idx, rank, _, _)) = victim
            && rank <= keep_rank(&g)
        {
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

    /// Make every pending gesture of `owner` due now, ordered after everything already queued
    /// for now and before anything pushed after this call.
    fn promote(&mut self, owner: u32, now: u64) {
        if owner == NO_OWNER {
            return;
        }
        for i in 0..QUEUE_CAP {
            if let Some(s) = self.items[i]
                && s.owner == owner
                && s.due > now
            {
                let seq = self.next_seq();
                self.items[i] = Some(Scheduled { due: now, seq, ..s });
            }
        }
    }
}

#[derive(Clone, Copy, Debug, Default)]
struct Held {
    key: u8,
    /// Velocity of the pluck that sounds while this key is the top key.
    ref_vel: f32,
    /// Generation of that pluck.
    gen_: u32,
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
    /// LetRing: the last key was released while the pedal was down (no lift sent yet).
    sustained: bool,
    /// The last key was released and the string is being damped by that lift: a pedal press
    /// now catches the note (LetRing).
    damping: bool,
    /// Last `Stop` sent: where the left hand is (for re-stopping a caught note).
    stop_semis: f32,
    stop_pressure: f32,
    /// Last pluck generation handed out (0 = none; it is never [`NO_OWNER`] once used).
    generation: u32,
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
            damping: false,
            stop_semis: 0.0,
            stop_pressure: 1.0,
            generation: NO_OWNER,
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
        self.damping = false;
        self.stop_semis = 0.0;
        self.stop_pressure = 1.0;
    }

    pub fn params(&self) -> &InterpParams {
        &self.params
    }

    pub fn set_params(&mut self, p: InterpParams) {
        self.params = p.sanitised();
    }

    /// Gestures dropped or evicted because the queue was full (should stay 0).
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

    /// Interpret one MIDI event arriving at absolute sample `now`. Callers should drain
    /// [`Interpreter::pop_due`] after each event (the engine does), so the queue only ever
    /// holds pending plucks plus one event's immediate gestures.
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

    /// Sounding semitones above the open E string for a MIDI key (keys below it clamp to 0).
    fn semis(&self, key: u8) -> f32 {
        (key as i32 + self.params.transpose - OPEN_NOTE[0] as i32).max(0) as f32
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
        p.lift_s * 4f32.powf(p.release_vel_depth * (1.0 - 2.0 * release_vel))
    }

    fn delay_samples(&self, s: f32) -> u64 {
        (s as f64 * self.sample_rate).round().max(0.0) as u64
    }

    fn stop(&mut self, now: u64, semis: f32, glide_s: f32, pressure: f32) {
        self.stop_semis = semis;
        self.stop_pressure = pressure;
        self.queue.push(
            now,
            NO_OWNER,
            Gesture::Stop {
                string: 0,
                semis,
                glide_s,
                pressure,
            },
        );
    }

    fn lift(&mut self, now: u64, time_s: f32) {
        self.damping = true;
        self.queue
            .push(now, NO_OWNER, Gesture::Lift { string: 0, time_s });
    }

    fn next_generation(&mut self) -> u32 {
        self.generation = self.generation.wrapping_add(1).max(1);
        self.generation
    }

    fn note_on(&mut self, now: u64, key: u8, vel: f32) {
        self.remove_held(key);
        self.sustained = false;
        self.damping = false;
        let semis = self.semis(key);
        let force_legato = self.params.pedal_mode == PedalMode::ForceLegato && self.pedal_down;
        let legato_from = self.top().filter(|h| {
            let interval = (self.semis(h.key) - semis).abs();
            interval <= self.params.legato_max_semis
                && (force_legato || vel < h.ref_vel - self.params.legato_vel_margin)
        });
        if let Some(h) = legato_from {
            // The finger moves: a pluck still pending for the note it leaves plays first.
            self.queue.promote(h.gen_, now);
            self.stop(now, semis, self.glide_for(vel), 1.0);
            self.push_held(Held {
                key,
                ref_vel: h.ref_vel,
                gen_: h.gen_,
            });
        } else {
            self.stop(now, semis, 0.0, self.pluck_pressure(vel));
            self.queue.cancel_plucks(0);
            let gen_ = self.next_generation();
            let due = now + self.delay_samples(self.params.pluck_delay_s);
            let g = Gesture::Pluck {
                string: 0,
                force: self.pluck_force(vel),
                pos: self.params.pluck_pos,
                angle: self.params.pluck_angle,
            };
            self.queue.push(due, gen_, g);
            self.push_held(Held {
                key,
                ref_vel: vel,
                gen_,
            });
        }
    }

    fn note_off(&mut self, now: u64, key: u8, release_vel: f32) {
        let Some(top) = self.top() else { return };
        let was_top = top.key == key;
        if self.remove_held(key).is_none() || !was_top {
            return;
        }
        // The sounding note's key is up: its pluck, if still pending, plays now and not later.
        self.queue.promote(top.gen_, now);
        if let Some(back) = self.top() {
            // Pull-off back to the key still held; it inherits the sounding pluck.
            let h = &mut self.held[self.n_held - 1];
            h.ref_vel = top.ref_vel;
            h.gen_ = top.gen_;
            let semis = self.semis(back.key);
            self.stop(now, semis, 0.0, 1.0);
        } else if self.params.pedal_mode == PedalMode::LetRing && self.pedal_down {
            self.sustained = true;
        } else {
            let t = self.lift_for(release_vel);
            self.lift(now, t);
        }
    }

    fn cc(&mut self, now: u64, cc: u8, value: f32) {
        match cc {
            11 => self.cc11 = value,
            64 => {
                let down = value * 127.0 >= PEDAL_THRESHOLD - 0.5;
                let was = self.pedal_down;
                self.pedal_down = down;
                if self.params.pedal_mode != PedalMode::LetRing || was == down {
                    return;
                }
                if down && self.n_held == 0 && self.damping {
                    // Pressed during the note-off damping: catch what is left of the note.
                    self.damping = false;
                    self.sustained = true;
                    let (semis, pressure) = (self.stop_semis, self.stop_pressure);
                    self.stop(now, semis, 0.0, pressure);
                } else if !down && self.sustained {
                    self.sustained = false;
                    if self.n_held == 0 {
                        let t = self.lift_for(0.5);
                        self.lift(now, t);
                    }
                }
            }
            120 => {
                self.n_held = 0;
                self.sustained = false;
                self.damping = false;
                self.queue.clear();
                self.queue.push(
                    now,
                    NO_OWNER,
                    Gesture::Mute {
                        string: 0,
                        time_s: 0.01,
                    },
                );
            }
            123 if self.n_held > 0 || self.sustained => {
                self.n_held = 0;
                self.sustained = false;
                self.queue.cancel_plucks(0);
                let t = self.lift_for(0.5);
                self.lift(now, t);
                // All notes off is a panic, not a release: a pedal press must not catch it.
                self.damping = false;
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

    fn interp_with(p: InterpParams) -> Interpreter {
        let mut i = Interpreter::new(p);
        i.prepare(SR);
        i
    }

    /// Feed events in the engine's order (at each sample: gestures already due, then each
    /// event followed by what it makes due), returning (sample, gesture).
    fn run(i: &mut Interpreter, events: &[(u64, MidiEvent)], until: u64) -> Vec<(u64, Gesture)> {
        let mut out = Vec::new();
        let mut ev = events.iter().peekable();
        for now in 0..=until {
            while let Some(g) = i.pop_due(now) {
                out.push((now, g));
            }
            while let Some(&&(t, e)) = ev.peek() {
                if t != now {
                    break;
                }
                i.handle(now, e);
                ev.next();
                while let Some(g) = i.pop_due(now) {
                    out.push((now, g));
                }
            }
        }
        out
    }

    fn delay() -> u64 {
        (InterpParams::default().pluck_delay_s as f64 * SR).round() as u64
    }

    fn plucks(g: &[(u64, Gesture)]) -> Vec<u64> {
        g.iter()
            .filter(|(_, g)| matches!(g, Gesture::Pluck { .. }))
            .map(|x| x.0)
            .collect()
    }

    #[test]
    fn default_transpose_maps_key_40_to_open_e() {
        let mut i = interp();
        let g = run(&mut i, &[(0, on(40, 0.8))], 10);
        assert!(matches!(g[0].1, Gesture::Stop { semis, .. } if semis == 0.0));
        let mut i = interp_with(InterpParams {
            transpose: 0,
            ..Default::default()
        });
        let g = run(&mut i, &[(0, on(40, 0.8))], 10);
        assert!(matches!(g[0].1, Gesture::Stop { semis, .. } if semis == 12.0));
        // Out-of-range transpose is clamped.
        let p = InterpParams {
            transpose: 99,
            ..Default::default()
        }
        .sanitised();
        assert_eq!(p.transpose, 12);
    }

    #[test]
    fn note_on_nothing_held_stops_then_plucks() {
        let mut i = interp();
        let g = run(&mut i, &[(10, on(52, 0.8))], 1000);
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
                let want = 0.8f32.powf(InterpParams::default().velocity_curve);
                assert!((force - want).abs() < 1e-6);
                assert!((pos - InterpParams::default().pluck_pos).abs() < 1e-6);
            }
            other => panic!("expected pluck, got {other:?}"),
        }
    }

    #[test]
    fn notes_below_e1_clamp_to_open_string() {
        let mut i = interp();
        let g = run(&mut i, &[(0, on(32, 0.8))], 500);
        assert!(matches!(g[0].1, Gesture::Stop { semis, .. } if semis == 0.0));
    }

    #[test]
    fn soft_note_over_held_key_is_legato_without_pluck() {
        // Hammer-on: velocity below margin but above hammer_vel.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(52, 0.8)), (2000, on(54, 0.5))], 4000);
        let after: Vec<_> = g.iter().filter(|(t, _)| *t >= 2000).collect();
        assert_eq!(after.len(), 1, "{after:?}");
        assert!(
            matches!(after[0].1, Gesture::Stop { semis, glide_s, .. } if semis == 14.0 && glide_s == 0.0)
        );

        // Slide: very soft, glide between the min and max slide times, softer = longer.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(52, 0.8)), (2000, on(57, 0.1))], 4000);
        let after: Vec<_> = g.iter().filter(|(t, _)| *t >= 2000).collect();
        assert_eq!(after.len(), 1, "{after:?}");
        let Gesture::Stop { glide_s: g1, .. } = after[0].1 else {
            panic!()
        };
        let p = InterpParams::default();
        assert!(g1 > p.slide_min_s && g1 < p.slide_max_s, "{g1}");
        let mut i = interp();
        let g = run(&mut i, &[(0, on(52, 0.8)), (2000, on(57, 0.02))], 4000);
        let Gesture::Stop { glide_s: g2, .. } = g.last().unwrap().1 else {
            panic!()
        };
        assert!(g2 > g1);
    }

    #[test]
    fn legato_chain_compares_with_the_sounding_pluck() {
        let mut i = interp();
        let ev = [
            (0, on(52, 0.8)),
            (1000, on(54, 0.5)),
            (2000, on(56, 0.5)), // still 0.3 below the 0.8 pluck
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
        let g = run(&mut i, &[(0, on(52, 0.8)), (2000, on(54, 0.75))], 4000);
        let after: Vec<_> = g.iter().filter(|(t, _)| *t >= 2000).map(|x| x.1).collect();
        assert!(matches!(after[0], Gesture::Stop { glide_s, .. } if glide_s == 0.0));
        assert!(matches!(after[1], Gesture::Pluck { .. }));
        // Interval too wide.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(52, 0.8)), (2000, on(64, 0.3))], 4000);
        let after: Vec<_> = g.iter().filter(|(t, _)| *t >= 2000).map(|x| x.1).collect();
        assert_eq!(after.len(), 2);
        assert!(matches!(after[1], Gesture::Pluck { .. }));
    }

    #[test]
    fn note_off_with_another_held_pulls_off() {
        let mut i = interp();
        let ev = [(0, on(52, 0.8)), (1000, on(55, 0.5)), (3000, off(55, 0.5))];
        let g = run(&mut i, &ev, 5000);
        let last = g.last().unwrap();
        assert_eq!(last.0, 3000);
        assert!(
            matches!(last.1, Gesture::Stop { semis, glide_s, .. } if semis == 12.0 && glide_s == 0.0)
        );
        // Releasing a key that is not on top changes nothing.
        let mut i = interp();
        let ev = [(0, on(52, 0.8)), (1000, on(55, 0.5)), (3000, off(52, 0.5))];
        let g = run(&mut i, &ev, 5000);
        assert!(g.iter().all(|(t, _)| *t < 3000));
        assert_eq!(i.held_count(), 1);
    }

    #[test]
    fn note_off_nothing_held_lifts_and_ignores_release_velocity_by_default() {
        let p = InterpParams::default();
        for rv in [0.0, 0.5, 1.0] {
            let mut i = interp();
            let g = run(&mut i, &[(0, on(52, 0.8)), (2000, off(52, rv))], 3000);
            assert!(
                matches!(g.last().unwrap(), (2000, Gesture::Lift { time_s, .. }) if (*time_s - p.lift_s).abs() < 1e-6),
                "{g:?}"
            );
        }
        // Note-on with velocity 0 is a note-off.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(52, 0.8)), (2000, on(52, 0.0))], 3000);
        assert!(matches!(g.last().unwrap().1, Gesture::Lift { .. }));
    }

    #[test]
    fn release_velocity_depth_makes_fast_releases_short() {
        let p = InterpParams {
            release_vel_depth: 1.0,
            ..Default::default()
        };
        let lift = |rv: f32| {
            let mut i = interp_with(p);
            let g = run(&mut i, &[(0, on(52, 0.8)), (2000, off(52, rv))], 3000);
            match g.last().unwrap().1 {
                Gesture::Lift { time_s, .. } => time_s,
                other => panic!("{other:?}"),
            }
        };
        assert!((lift(1.0) - p.lift_s / 4.0).abs() < 1e-6);
        assert!((lift(0.5) - p.lift_s).abs() < 1e-6);
        assert!((lift(0.0) - p.lift_s * 4.0).abs() < 1e-6);
    }

    #[test]
    fn pedal_off_mode_ignores_the_pedal() {
        let mut i = interp_with(InterpParams {
            pedal_mode: PedalMode::Off,
            ..Default::default()
        });
        let ev = [(0, cc(64, 1.0)), (10, on(52, 0.8)), (2000, off(52, 0.5))];
        let g = run(&mut i, &ev, 3000);
        assert!(matches!(g.last().unwrap(), (2000, Gesture::Lift { .. })));
    }

    #[test]
    fn pedal_lets_ring_by_default_and_lifts_on_pedal_up() {
        assert_eq!(InterpParams::default().pedal_mode, PedalMode::LetRing);
        let mut i = interp();
        let ev = [
            (0, cc(64, 1.0)),
            (10, on(52, 0.8)),
            (2000, off(52, 0.5)),
            (4000, cc(64, 0.0)),
        ];
        let g = run(&mut i, &ev, 5000);
        assert!(!g.iter().any(|(t, _)| *t == 2000));
        assert!(
            matches!(g.last().unwrap(), (4000, Gesture::Lift { time_s, .. }) if *time_s == InterpParams::default().lift_s)
        );
    }

    #[test]
    fn pedal_threshold_is_64() {
        for (v, rings) in [(63u8, false), (64, true)] {
            let mut i = interp();
            let ev = [
                (0, on(52, 0.8)),
                (100, cc(64, v as f32 / 127.0)),
                (2000, off(52, 0.5)),
            ];
            let g = run(&mut i, &ev, 3000);
            let lifted = g.iter().any(|(_, g)| matches!(g, Gesture::Lift { .. }));
            assert_eq!(lifted, !rings, "value {v}: {g:?}");
        }
    }

    #[test]
    fn pedal_pressed_after_note_off_catches_the_note() {
        let mut i = interp();
        let ms = |t: u64| t * 48;
        let ev = [
            (0, on(45, 0.8)),
            (ms(500), off(45, 0.5)),
            (ms(530), cc(64, 1.0)),
            (ms(2030), cc(64, 0.0)),
        ];
        let g = run(&mut i, &ev, ms(2100));
        let after: Vec<_> = g.iter().filter(|(t, _)| *t >= ms(500)).collect();
        assert_eq!(after.len(), 3, "{after:?}");
        assert!(matches!(after[0], (t, Gesture::Lift { .. }) if *t == ms(500)));
        // The finger goes back down where it was: damping stops, the pitch is unchanged.
        assert!(
            matches!(after[1], (t, Gesture::Stop { semis, glide_s, pressure, .. }) if *t == ms(530) && *semis == 5.0 && *glide_s == 0.0 && *pressure == 1.0)
        );
        assert!(matches!(after[2], (t, Gesture::Lift { .. }) if *t == ms(2030)));
        // Pedal pressed and released while the key is still held: no effect.
        let mut i = interp();
        let ev = [
            (0, on(50, 0.8)),
            (ms(300), cc(64, 1.0)),
            (ms(900), cc(64, 0.0)),
            (ms(1500), off(50, 0.5)),
        ];
        let g = run(&mut i, &ev, ms(1600));
        let after: Vec<_> = g.iter().filter(|(t, _)| *t > 1000).collect();
        assert_eq!(after.len(), 1, "{after:?}");
        assert!(matches!(after[0], (t, Gesture::Lift { .. }) if *t == ms(1500)));
    }

    #[test]
    fn notes_under_a_held_pedal_pluck_normally() {
        let mut i = interp();
        let ms = |t: u64| t * 48;
        let mut ev = vec![(0, cc(64, 1.0))];
        for (k, key) in [45u8, 47, 50, 52].into_iter().enumerate() {
            let t = ms(100 + 500 * k as u64);
            ev.push((t, on(key, 0.63)));
            ev.push((t + ms(450), off(key, 0.5)));
        }
        let g = run(&mut i, &ev, ms(2500));
        assert_eq!(plucks(&g).len(), 4, "{g:?}");
        assert!(!g.iter().any(|(_, g)| matches!(g, Gesture::Lift { .. })));
        let stops: Vec<f32> = g
            .iter()
            .filter_map(|(_, g)| match g {
                Gesture::Stop { semis, glide_s, .. } if *glide_s == 0.0 => Some(*semis),
                _ => None,
            })
            .collect();
        assert_eq!(stops, [5.0, 7.0, 10.0, 12.0]);
    }

    #[test]
    fn pedal_force_legato_ignores_velocity() {
        let mut i = interp_with(InterpParams {
            pedal_mode: PedalMode::ForceLegato,
            ..Default::default()
        });
        let ev = [(0, cc(64, 1.0)), (10, on(52, 0.8)), (2000, on(54, 1.0))];
        let g = run(&mut i, &ev, 4000);
        let after: Vec<_> = g.iter().filter(|(t, _)| *t >= 2000).collect();
        assert_eq!(after.len(), 1);
        assert!(matches!(after[0].1, Gesture::Stop { .. }));
    }

    #[test]
    fn cc11_is_ignored_by_default_and_scales_with_depth() {
        let ev = [(0, cc(11, 0.0)), (10, on(52, 1.0))];
        let mut i = interp();
        let g = run(&mut i, &ev, 1000);
        assert!(matches!(g.last().unwrap().1, Gesture::Pluck { force, .. } if force == 1.0));
        let mut i = interp_with(InterpParams {
            cc11_depth: 0.6,
            ..Default::default()
        });
        let g = run(&mut i, &ev, 1000);
        let Gesture::Pluck { force, .. } = g.last().unwrap().1 else {
            panic!()
        };
        assert!((force - 0.4).abs() < 1e-6);
    }

    #[test]
    fn soft_pluck_is_a_ghost_note() {
        let mut i = interp();
        let g = run(&mut i, &[(0, on(52, 0.05))], 1000);
        assert!(matches!(g[0].1, Gesture::Stop { pressure, .. } if pressure < 0.5));
        assert!(matches!(g[1].1, Gesture::Pluck { .. }));
    }

    #[test]
    fn new_pluck_replaces_pending_pluck() {
        let mut i = interp();
        let g = run(&mut i, &[(0, on(52, 0.8)), (1, on(64, 0.8))], 1000);
        assert_eq!(plucks(&g), [1 + delay()]);
        assert_eq!(i.dropped(), 0);
    }

    /// A pluck that is still pending when its key goes up plays at the note-off, before the
    /// lift, never after it: for every note length and pluck delay.
    #[test]
    fn released_note_never_plucks_late() {
        for delay_ms in [2.0f32, 10.0, 50.0] {
            for len_ms in [1u64, 5, 20, 60] {
                let mut i = interp_with(InterpParams {
                    pluck_delay_s: delay_ms / 1000.0,
                    ..Default::default()
                });
                let off_t = 100 + len_ms * 48;
                let g = run(&mut i, &[(100, on(52, 0.8)), (off_t, off(52, 0.5))], 10_000);
                let p = plucks(&g);
                assert_eq!(p.len(), 1, "delay {delay_ms} len {len_ms}: {g:?}");
                assert!(
                    p[0] <= off_t,
                    "delay {delay_ms} len {len_ms}: pluck at {}",
                    p[0]
                );
                let pi = g.iter().position(|x| matches!(x.1, Gesture::Pluck { .. }));
                let li = g.iter().position(|x| matches!(x.1, Gesture::Lift { .. }));
                assert!(pi < li, "pluck must come before the lift: {g:?}");
            }
        }
    }

    #[test]
    fn retargeted_or_pulled_off_note_never_plucks_late() {
        let p = InterpParams {
            pluck_delay_s: 0.02,
            ..Default::default()
        };
        // Legato retarget inside the pluck delay: the pluck comes first, at the old pitch.
        let mut i = interp_with(p);
        let g = run(&mut i, &[(0, on(52, 0.8)), (100, on(54, 0.5))], 5000);
        let seq: Vec<_> = g.iter().map(|x| (x.0, x.1)).collect();
        assert!(matches!(seq[0], (0, Gesture::Stop { semis, .. }) if semis == 12.0));
        assert!(matches!(seq[1], (100, Gesture::Pluck { .. })), "{seq:?}");
        assert!(matches!(seq[2], (100, Gesture::Stop { semis, .. }) if semis == 14.0));
        assert_eq!(seq.len(), 3);
        // Pull-off inside the pluck delay.
        let mut i = interp_with(p);
        let ev = [(0, on(52, 0.8)), (2000, on(57, 0.9)), (2100, off(57, 0.5))];
        let g = run(&mut i, &ev, 5000);
        assert_eq!(plucks(&g), [960, 2100]);
        let last = g.last().unwrap();
        assert!(matches!(last, (2100, Gesture::Stop { semis, .. }) if *semis == 12.0));
    }

    #[test]
    fn all_notes_off_cancels_a_pending_pluck() {
        let mut i = interp_with(InterpParams {
            pluck_delay_s: 0.02,
            ..Default::default()
        });
        let g = run(&mut i, &[(0, on(52, 0.8)), (100, cc(123, 0.0))], 5000);
        assert!(plucks(&g).is_empty(), "{g:?}");
        assert!(matches!(g.last().unwrap(), (100, Gesture::Lift { .. })));
    }

    #[test]
    fn same_time_gestures_come_out_in_order() {
        let mut i = interp();
        let mut i2 = interp();
        i.handle(5, on(52, 0.8));
        i.handle(5, off(52, 0.8));
        let got: Vec<_> = std::iter::from_fn(|| i.pop_due(5)).collect();
        assert!(matches!(got[0], Gesture::Stop { .. }));
        assert!(matches!(got[1], Gesture::Pluck { .. }));
        assert!(matches!(got[2], Gesture::Lift { .. }));
        assert_eq!(got.len(), 3);
        i2.handle(0, cc(120, 1.0));
        assert!(matches!(i2.pop_due(0), Some(Gesture::Mute { .. })));
    }

    /// Without draining between events the queue can fill; it must still never lose a lift.
    #[test]
    fn overflow_never_drops_a_release() {
        let mut i = interp();
        for k in 0..40u8 {
            i.handle(0, on(40 + k, 0.8));
            i.handle(0, off(40 + k, 0.5));
        }
        let got: Vec<_> = std::iter::from_fn(|| i.pop_due(1000)).collect();
        assert!(i.dropped() > 0);
        let lifts = got
            .iter()
            .filter(|g| matches!(g, Gesture::Lift { .. }))
            .count();
        assert!(lifts >= 1);
        assert!(
            matches!(got.last().unwrap(), Gesture::Lift { .. }),
            "{got:?}"
        );
    }
}
