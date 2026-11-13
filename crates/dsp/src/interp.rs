//! The interpreter: MIDI keys and velocities in, bass-player [`Gesture`]s out.
//!
//! Rule table (see `docs/architecture.md`, which also has the gestures each rule sends):
//!
//! | Situation | What the bass player does |
//! |---|---|
//! | Note on, nothing held | Stop the note on its string (string choice below), pluck after `pluck_delay_s` |
//! | Note on while another is held, interval <= `legato_max_semis`, velocity below the reference velocity by `legato_vel_margin`, pitch reachable on the sounding string | Legato on the sounding string, no pluck: hammer-on (up), pull-off onto a new finger (down) or slide |
//! | Note on while another is held, otherwise | Stop and pluck, as with nothing held |
//! | Note off, another key still held | Back to the most recent held key: pull-off (down) or hammer-on (up) on the sounding string, or a left-hand tap on its own string when it cannot be reached there |
//! | Note off, nothing held | `Damp` the sounding string (release velocity only with `release_vel_depth` > 0) |
//! | CC64 | per [`PedalMode`] (default let ring, as SWAM does) |
//! | CC11 | scales pluck force of following notes (`cc11_depth`, default 0) |
//!
//! Pitch: the sounding note is the MIDI key plus `transpose` (default -12, SWAM's convention:
//! key 40 is the open E string, E1). Notes below E1 play the open E string.
//!
//! String choice: a plucked note goes on the highest string whose open note is at or below it
//! (the lowest position, [`pluck_string`]). A legato note stays on the sounding string when it
//! is reachable there (at or above the open note and at most [`LEGATO_REACH_SEMIS`] above it);
//! otherwise it is plucked on its own string. The instrument is monophonic: when a plucked note
//! lands on another string, the previous string is damped, with the pedal down too (SWAM
//! replaces the old note).
//!
//! Fingers: each string has [`FINGERS`] persistent finger slots. Every contact is owned by the
//! key that put it there; a key only ever moves or lifts its own fingers, on its own string, so
//! releasing one key can never silence or retarget another string.
//!
//! Interpretation choices that the table leaves open (all are parameters or named constants):
//! - The "held note's velocity" a legato note is compared against is the velocity of the
//!   pluck that is currently sounding, so a chain of legato notes is compared with the note
//!   that started it, not with the previous (already soft) legato note.
//! - A legato note at or above `hammer_vel` is a hammer-on (or, downward, a pull-off onto a new
//!   lower finger); below it is a slide of the sounding finger whose time goes from
//!   `slide_min_s` (just under `hammer_vel`) to `slide_max_s` (velocity 0).
//! - A plucked note below `ghost_vel` is a ghost note (finger pressure < 0.5).
//! - A new plucked note replaces a pluck that is scheduled but not yet played.
//! - CC120 (all sound off) mutes every string, CC123 (all notes off) damps every string.
//!
//! Scheduling: a pluck is due `pluck_delay_s` after its note-on. Each pluck is owned by the
//! note that scheduled it (a generation number). When that note stops being the one that
//! sounds (its key is released, or a legato note retargets the finger) before the pluck is due,
//! the pluck is played at once, ahead of the gesture that made it obsolete, so no pluck ever
//! sounds after its key was released or at a pitch other than its own. A new plucked note
//! cancels the old pending pluck instead (it replaces it).
//!
//! The interpreter is causal, deterministic and allocation-free.

use crate::gesture::{FINGERS, FingerTarget, Gesture, OPEN_NOTE, STRINGS};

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

/// Highest stop (semitones above the open string) a legato note may move to on the sounding
/// string: about the end of the fingerboard. Above it the note is plucked instead.
pub const LEGATO_REACH_SEMIS: f32 = 24.0;

/// Impulse of a hammer-on landing (into the board), normalised.
pub const HAMMER_IMPULSE: [f32; 2] = [0.0, 1.0];

/// Impulse of a pull-off (the finger drags the string sideways as it leaves), normalised.
pub const PULL_OFF_IMPULSE: [f32; 2] = [0.6, 0.0];

/// How long a finger takes to leave the string.
pub const FINGER_LIFT_S: f32 = 0.005;

/// How long a pedal press takes to cancel the note-off damping (the finger presses again).
pub const CATCH_S: f32 = 0.005;

/// Right-hand mute time for CC120 (all sound off).
pub const PANIC_MUTE_S: f32 = 0.01;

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
    /// Damping time (onset of the note-off damping) at release velocity 0.5, or always when
    /// `release_vel_depth` is 0.
    pub lift_s: f32,
    /// How much release velocity changes the damping time: time = `lift_s` * 4^(depth * (1 - 2 rv)),
    /// so at depth 1 the fastest release damps 4x faster and the slowest 4x slower.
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
    /// Delay from the left-hand finger landing to the right-hand `Pluck`.
    pub pluck_delay_s: f32,
    /// Pluck position, fraction of the current sounding length from the bridge.
    pub pluck_pos: f32,
    /// Pluck angle, 0 = parallel to the board.
    pub pluck_angle: f32,
    /// How long the plucking finger loads the string before letting go (the waveguide ignores it).
    pub pluck_load_s: f32,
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
            pluck_load_s: 0.003,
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
        self.pluck_load_s = fix(self.pluck_load_s, 0.0, 0.05, d.pluck_load_s);
        self
    }
}

/// The string a plucked note goes on, and its stop in semitones above that open string: the
/// highest string whose open note is at or below `note` (MIDI note number of the sounding
/// pitch). Notes below the open E string play it open.
pub fn pluck_string(note: i32) -> (u8, f32) {
    for s in (0..STRINGS).rev() {
        let open = OPEN_NOTE[s] as i32;
        if note >= open {
            return (s as u8, (note - open) as f32);
        }
    }
    (0, 0.0)
}

/// Stop for `note` on string `s` when a legato note can reach it there.
fn legato_reach(s: u8, note: i32) -> Option<f32> {
    let semis = (note - OPEN_NOTE[s as usize] as i32) as f32;
    (0.0..=LEGATO_REACH_SEMIS).contains(&semis).then_some(semis)
}

const QUEUE_CAP: usize = 16;
const MAX_HELD: usize = 16;

/// Owner of a gesture that no note owns (fingers, damping, mutes).
const NO_OWNER: u32 = 0;

const NO_IMPULSE: [f32; 2] = [0.0, 0.0];

#[derive(Clone, Copy, Debug)]
struct Scheduled {
    due: u64,
    seq: u64,
    /// Generation of the note that scheduled it, or [`NO_OWNER`].
    owner: u32,
    g: Gesture,
}

/// How much a gesture matters if the queue overflows: the lowest is evicted first.
/// A `Damp` or `Mute` is never evicted for anything but a newer one.
fn keep_rank(g: &Gesture) -> u8 {
    match g {
        Gesture::Pluck { .. } => 0,
        Gesture::Finger { .. } => 1,
        Gesture::Damp { .. } | Gesture::Mute { .. } => 2,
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
        // it then holds at most one pending pluck plus one event's immediate gestures (at most
        // seven). Stay bounded anyway: evict the least important entry (plucks first, then
        // finger moves, then the oldest damp or mute), and drop the new gesture instead if it
        // matters less than all of them.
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

    /// Cancel every pending pluck (the instrument is monophonic: a new plucked note replaces
    /// a pending one on any string).
    fn cancel_plucks(&mut self) {
        for it in self.items.iter_mut() {
            if let Some(s) = it
                && matches!(s.g, Gesture::Pluck { .. })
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
    /// String the note sounds on.
    string: u8,
    /// Velocity of the pluck that sounds while this key is the top key.
    ref_vel: f32,
    /// Generation of that pluck.
    gen_: u32,
}

/// The interpreter's copy of one finger slot (it sends every finger gesture, so it knows).
#[derive(Clone, Copy, Debug, Default, PartialEq)]
struct Slot {
    contact: bool,
    semis: f32,
    pressure: f32,
    /// Key whose note put the finger there; `None` once that note is over or replaced.
    owner: Option<u8>,
}

/// Turns MIDI into gestures on four strings.
#[derive(Debug)]
pub struct Interpreter {
    params: InterpParams,
    sample_rate: f64,
    held: [Held; MAX_HELD],
    n_held: usize,
    queue: GestureQueue,
    cc11: f32,
    pedal_down: bool,
    /// LetRing: the last key was released while the pedal was down (no damping sent yet).
    sustained: bool,
    /// The last key was released and the sounding string is being damped by that note-off:
    /// a pedal press now catches the note (LetRing).
    damping: bool,
    slots: [[Slot; FINGERS]; STRINGS],
    /// A `Damp` with amount > 0 is in force on the string.
    damped: [bool; STRINGS],
    /// The string was plucked or tapped and not damped or muted since.
    live: [bool; STRINGS],
    /// The sounding string (of the monophonic line).
    cur: u8,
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
            slots: [[Slot::default(); FINGERS]; STRINGS],
            damped: [false; STRINGS],
            live: [false; STRINGS],
            cur: 0,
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
        self.slots = [[Slot::default(); FINGERS]; STRINGS];
        self.damped = [false; STRINGS];
        self.live = [false; STRINGS];
        self.cur = 0;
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

    /// The string the monophonic line is sounding on.
    pub fn sounding_string(&self) -> u8 {
        self.cur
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

    /// Sounding MIDI note for a key; notes below the open E string clamp to it.
    fn note(&self, key: u8) -> i32 {
        (key as i32 + self.params.transpose).max(OPEN_NOTE[0] as i32)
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

    fn next_generation(&mut self) -> u32 {
        self.generation = self.generation.wrapping_add(1).max(1);
        self.generation
    }

    // ---- Left hand -------------------------------------------------------------------

    /// The contact nearest the bridge on string `s` (it sets the sounding length).
    fn sounding_slot(&self, s: u8) -> Option<usize> {
        let mut best: Option<usize> = None;
        for (f, sl) in self.slots[s as usize].iter().enumerate() {
            if sl.contact && best.is_none_or(|b| sl.semis > self.slots[s as usize][b].semis) {
                best = Some(f);
            }
        }
        best
    }

    /// Sounding stop on string `s` (0 = open).
    fn sounding_semis(&self, s: u8) -> f32 {
        self.sounding_slot(s)
            .map_or(0.0, |f| self.slots[s as usize][f].semis)
    }

    fn send_finger(
        &mut self,
        now: u64,
        s: u8,
        f: usize,
        target: FingerTarget,
        travel_s: f32,
        impulse: [f32; 2],
    ) {
        self.queue.push(
            now,
            NO_OWNER,
            Gesture::Finger {
                string: s,
                finger: f as u8,
                target,
                travel_s,
                pressure_s: FINGER_LIFT_S,
                impulse,
            },
        );
    }

    /// Put finger `f` on string `s` at `semis` (a landing if it was off, a move over
    /// `travel_s` if it was on), owned by `owner`.
    #[allow(clippy::too_many_arguments)]
    fn contact(
        &mut self,
        now: u64,
        s: u8,
        f: usize,
        semis: f32,
        pressure: f32,
        travel_s: f32,
        impulse: [f32; 2],
        owner: u8,
    ) {
        self.slots[s as usize][f] = Slot {
            contact: true,
            semis,
            pressure,
            owner: Some(owner),
        };
        self.send_finger(
            now,
            s,
            f,
            FingerTarget::Contact { semis, pressure },
            travel_s,
            impulse,
        );
    }

    fn release(&mut self, now: u64, s: u8, f: usize, impulse: [f32; 2]) {
        self.slots[s as usize][f] = Slot::default();
        self.send_finger(now, s, f, FingerTarget::Released, 0.0, impulse);
    }

    /// Release every contact on `s` except `keep`, the sounding one last (with `impulse`).
    fn release_others(&mut self, now: u64, s: u8, keep: Option<usize>, impulse: [f32; 2]) {
        let sounding = self.sounding_slot(s);
        for f in 0..FINGERS {
            if Some(f) != keep && Some(f) != sounding && self.slots[s as usize][f].contact {
                self.release(now, s, f, NO_IMPULSE);
            }
        }
        if let Some(f) = sounding
            && Some(f) != keep
        {
            self.release(now, s, f, impulse);
        }
    }

    /// A slot on `s` to land a new finger with: a free one, or else the contact farthest from
    /// the bridge, lifted first (it is not sounding, so lifting it changes nothing).
    fn free_slot(&mut self, now: u64, s: u8) -> usize {
        if let Some(f) = self.slots[s as usize].iter().position(|sl| !sl.contact) {
            return f;
        }
        let sounding = self.sounding_slot(s);
        let f = (0..FINGERS).find(|&f| Some(f) != sounding).unwrap_or(0);
        self.release(now, s, f, NO_IMPULSE);
        f
    }

    /// Forget `key` as the owner of any finger (its note is over or being replayed).
    fn disown(&mut self, key: u8) {
        for sl in self.slots.iter_mut().flatten() {
            if sl.owner == Some(key) {
                sl.owner = None;
            }
        }
    }

    fn owned_slot(&self, key: u8) -> Option<(u8, usize)> {
        for s in 0..STRINGS {
            for f in 0..FINGERS {
                let sl = self.slots[s][f];
                if sl.contact && sl.owner == Some(key) {
                    return Some((s as u8, f));
                }
            }
        }
        None
    }

    fn damp(&mut self, now: u64, s: u8, amount: f32, time_s: f32) {
        self.damped[s as usize] = amount > 0.0;
        if amount > 0.0 {
            self.live[s as usize] = false;
        }
        self.queue.push(
            now,
            NO_OWNER,
            Gesture::Damp {
                string: s,
                amount,
                time_s,
            },
        );
    }

    /// The left hand moves to string `s` for a new note: the previous string stops sounding
    /// (monophonic, also with the pedal down) and any damping on `s` ends.
    fn move_to_string(&mut self, now: u64, s: u8) {
        let prev = self.cur;
        if prev != s && self.live[prev as usize] {
            let t = self.lift_for(0.5);
            self.damp(now, prev, 1.0, t);
        }
        if self.damped[s as usize] {
            self.damp(now, s, 0.0, 0.0);
        }
        self.cur = s;
        self.live[s as usize] = true;
    }

    /// Stop a fresh note on `s` for a pluck: a new finger lands (no impulse) and every other
    /// finger on the string leaves. Open string = no finger, unless it is a ghost note.
    fn stop_for_pluck(&mut self, now: u64, s: u8, semis: f32, pressure: f32, key: u8) {
        if semis == 0.0 && pressure >= 1.0 {
            self.release_others(now, s, None, NO_IMPULSE);
        } else {
            let f = self.free_slot(now, s);
            self.contact(now, s, f, semis, pressure, 0.0, NO_IMPULSE, key);
            self.release_others(now, s, Some(f), NO_IMPULSE);
        }
    }

    /// Move the sounding pitch of string `s` to `semis` without a pluck. `glide_s` > 0 slides
    /// the sounding finger; 0 is a hammer-on going up and a pull-off going down. The finger
    /// that sounds afterwards is owned by `key`; the finger that stops sounding leaves.
    fn legato_to(&mut self, now: u64, s: u8, semis: f32, glide_s: f32, key: u8) {
        let si = s as usize;
        let cur = self.sounding_semis(s);
        if glide_s > 0.0 {
            let f = match self.sounding_slot(s) {
                Some(f) => f,
                None => {
                    // Sliding from the open string: the finger lands at the nut first.
                    let f = self.free_slot(now, s);
                    self.contact(now, s, f, 0.0, 1.0, 0.0, NO_IMPULSE, key);
                    f
                }
            };
            // Fingers cannot cross: lift any other finger the slide would reach.
            for g in 0..FINGERS {
                if g != f && self.slots[si][g].contact && self.slots[si][g].semis >= semis {
                    self.release(now, s, g, NO_IMPULSE);
                }
            }
            self.contact(now, s, f, semis, 1.0, glide_s, NO_IMPULSE, key);
        } else if semis > cur {
            // Hammer-on: a new finger lands above; the old one stays down behind it.
            let f = self.free_slot(now, s);
            self.contact(now, s, f, semis, 1.0, 0.0, HAMMER_IMPULSE, key);
        } else if semis < cur {
            // Pull-off onto a lower finger: put it down (silent, behind the sounding one)
            // unless one is already there, then pull the sounding finger off.
            let sounding = self.sounding_slot(s);
            let lower = (0..FINGERS).find(|&g| {
                Some(g) != sounding && self.slots[si][g].contact && self.slots[si][g].semis == semis
            });
            match lower {
                Some(g) => {
                    // Already down: it is now the note (pressed fully).
                    self.slots[si][g].owner = Some(key);
                    if self.slots[si][g].pressure != 1.0 {
                        self.contact(now, s, g, semis, 1.0, 0.0, NO_IMPULSE, key);
                    }
                    self.release_others(now, s, Some(g), PULL_OFF_IMPULSE);
                }
                None if semis == 0.0 => self.release_others(now, s, None, PULL_OFF_IMPULSE),
                None => {
                    let g = self.free_slot(now, s);
                    self.contact(now, s, g, semis, 1.0, 0.0, NO_IMPULSE, key);
                    self.release_others(now, s, Some(g), PULL_OFF_IMPULSE);
                }
            }
        } else if let Some(f) = self.sounding_slot(s) {
            // Same pitch: the finger now belongs to the new key.
            self.slots[si][f].owner = Some(key);
        }
    }

    // ---- Events ----------------------------------------------------------------------

    fn note_on(&mut self, now: u64, key: u8, vel: f32) {
        self.remove_held(key);
        self.disown(key);
        self.sustained = false;
        self.damping = false;
        let note = self.note(key);
        let force_legato = self.params.pedal_mode == PedalMode::ForceLegato && self.pedal_down;
        let legato_from = self.top().filter(|h| {
            let interval = (self.note(h.key) - note).abs() as f32;
            interval <= self.params.legato_max_semis
                && (force_legato || vel < h.ref_vel - self.params.legato_vel_margin)
        });
        let reach = legato_from.and_then(|h| legato_reach(h.string, note).map(|st| (h, st)));
        if let Some((h, semis)) = reach {
            // The finger moves: a pluck still pending for the note it leaves plays first.
            self.queue.promote(h.gen_, now);
            let glide = self.glide_for(vel);
            self.legato_to(now, h.string, semis, glide, key);
            self.push_held(Held {
                key,
                string: h.string,
                ref_vel: h.ref_vel,
                gen_: h.gen_,
            });
        } else {
            let (s, semis) = pluck_string(note);
            self.move_to_string(now, s);
            let pressure = self.pluck_pressure(vel);
            self.stop_for_pluck(now, s, semis, pressure, key);
            self.queue.cancel_plucks();
            let gen_ = self.next_generation();
            let due = now + self.delay_samples(self.params.pluck_delay_s);
            let g = Gesture::Pluck {
                string: s,
                force: self.pluck_force(vel),
                pos: self.params.pluck_pos,
                angle: self.params.pluck_angle,
                load_s: self.params.pluck_load_s,
            };
            self.queue.push(due, gen_, g);
            self.push_held(Held {
                key,
                string: s,
                ref_vel: vel,
                gen_,
            });
        }
    }

    fn note_off(&mut self, now: u64, key: u8, release_vel: f32) {
        let Some(top) = self.top() else { return };
        let was_top = top.key == key;
        if self.remove_held(key).is_none() {
            return;
        }
        if !was_top {
            // A key under the sounding one: lift its finger if it is still down behind the
            // sounding finger (on its own string; this never changes what sounds).
            if let Some((s, f)) = self.owned_slot(key)
                && self.sounding_slot(s) != Some(f)
            {
                self.release(now, s, f, NO_IMPULSE);
            }
            self.disown(key);
            return;
        }
        // The sounding note's key is up: its pluck, if still pending, plays now and not later.
        self.queue.promote(top.gen_, now);
        if let Some(back) = self.top() {
            // Back to the key still held; it inherits the sounding pluck.
            let note = self.note(back.key);
            let s = match legato_reach(top.string, note) {
                Some(semis) => {
                    self.legato_to(now, top.string, semis, 0.0, back.key);
                    top.string
                }
                None => {
                    // Not reachable on the sounding string: tap it on its own string with the
                    // left hand (a hammer-on from nowhere); the released note's string stops.
                    let (s, semis) = pluck_string(note);
                    self.move_to_string(now, s);
                    self.release_others(now, s, None, NO_IMPULSE);
                    let f = self.free_slot(now, s);
                    self.contact(now, s, f, semis, 1.0, 0.0, HAMMER_IMPULSE, back.key);
                    s
                }
            };
            let h = &mut self.held[self.n_held - 1];
            h.ref_vel = top.ref_vel;
            h.gen_ = top.gen_;
            h.string = s;
            self.disown(key);
        } else if self.params.pedal_mode == PedalMode::LetRing && self.pedal_down {
            self.sustained = true;
        } else {
            let t = self.lift_for(release_vel);
            self.damp(now, top.string, 1.0, t);
            self.damping = true;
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
                    let s = self.cur;
                    self.damp(now, s, 0.0, CATCH_S);
                    self.live[s as usize] = true;
                } else if !down && self.sustained {
                    self.sustained = false;
                    if self.n_held == 0 {
                        let t = self.lift_for(0.5);
                        self.damp(now, self.cur, 1.0, t);
                        self.damping = true;
                    }
                }
            }
            120 => {
                self.n_held = 0;
                self.sustained = false;
                self.damping = false;
                self.queue.clear();
                for s in 0..STRINGS as u8 {
                    self.live[s as usize] = false;
                    self.queue.push(
                        now,
                        NO_OWNER,
                        Gesture::Mute {
                            string: s,
                            time_s: PANIC_MUTE_S,
                        },
                    );
                }
            }
            123 if self.n_held > 0 || self.sustained => {
                self.n_held = 0;
                self.sustained = false;
                self.queue.cancel_plucks();
                let t = self.lift_for(0.5);
                for s in 0..STRINGS as u8 {
                    self.damp(now, s, 1.0, t);
                }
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

    fn is_damp(g: &Gesture) -> bool {
        matches!(g, Gesture::Damp { amount, .. } if *amount > 0.0)
    }

    /// What a string core would know from the gestures: finger slots per string, which string
    /// was last plucked or tapped, and its sounding note.
    #[derive(Clone, Copy, Debug, Default)]
    struct Model {
        fingers: [[Option<(f32, f32)>; FINGERS]; STRINGS],
        string: u8,
    }

    impl Model {
        fn apply(&mut self, g: &Gesture) {
            match *g {
                Gesture::Finger {
                    string,
                    finger,
                    target,
                    impulse,
                    ..
                } => {
                    let slot = &mut self.fingers[string as usize][finger as usize];
                    let landed = slot.is_none();
                    *slot = match target {
                        FingerTarget::Released => None,
                        FingerTarget::Contact { semis, pressure } => Some((semis, pressure)),
                    };
                    if landed && impulse != [0.0; 2] && slot.is_some() {
                        self.string = string; // a left-hand tap
                    }
                }
                Gesture::Pluck { string, .. } => self.string = string,
                _ => {}
            }
        }

        fn semis(&self, s: u8) -> f32 {
            self.fingers[s as usize]
                .iter()
                .flatten()
                .map(|c| c.0)
                .fold(0.0, f32::max)
        }

        /// Sounding MIDI note of the last plucked or tapped string.
        fn note(&self) -> f32 {
            OPEN_NOTE[self.string as usize] as f32 + self.semis(self.string)
        }

        fn pressure(&self) -> f32 {
            let s = self.string as usize;
            let top = self.fingers[s]
                .iter()
                .flatten()
                .fold(None::<(f32, f32)>, |b, c| match b {
                    Some(b) if b.0 >= c.0 => Some(b),
                    _ => Some(*c),
                });
            top.map_or(1.0, |c| c.1)
        }
    }

    fn model_of(g: &[(u64, Gesture)]) -> Model {
        let mut m = Model::default();
        g.iter().for_each(|(_, g)| m.apply(g));
        m
    }

    #[test]
    fn default_transpose_maps_key_40_to_open_e() {
        let mut i = interp();
        let g = run(&mut i, &[(0, on(40, 0.8))], 200);
        assert!(matches!(
            g.last().unwrap().1,
            Gesture::Pluck { string: 0, .. }
        ));
        assert_eq!(model_of(&g).note(), 28.0);
        let mut i = interp_with(InterpParams {
            transpose: 0,
            ..Default::default()
        });
        let g = run(&mut i, &[(0, on(40, 0.8))], 200);
        assert_eq!(model_of(&g).note(), 40.0);
        // Out-of-range transpose is clamped.
        let p = InterpParams {
            transpose: 99,
            ..Default::default()
        }
        .sanitised();
        assert_eq!(p.transpose, 12);
    }

    #[test]
    fn string_choice_table() {
        // (sounding note, string, stop): the highest string whose open note is at or below.
        let table: [(i32, u8, f32); 12] = [
            (20, 0, 0.0), // below E1: the open E string
            (28, 0, 0.0),
            (32, 0, 4.0),
            (33, 1, 0.0),
            (37, 1, 4.0),
            (38, 2, 0.0),
            (42, 2, 4.0),
            (43, 3, 0.0),
            (48, 3, 5.0),
            (55, 3, 12.0),
            (67, 3, 24.0),
            (70, 3, 27.0),
        ];
        for (note, s, semis) in table {
            assert_eq!(pluck_string(note), (s, semis), "note {note}");
        }
        // And the interpreter plays every plucked note there, written 40..79.
        for key in 40u8..=79 {
            let mut i = interp();
            let g = run(&mut i, &[(0, on(key, 0.8))], 200);
            let (s, semis) = pluck_string(key as i32 - 12);
            let m = model_of(&g);
            assert_eq!(m.string, s, "key {key}");
            assert_eq!(m.semis(s), semis, "key {key}");
        }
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
                Gesture::Finger {
                    string: 2,
                    finger: 0,
                    target: FingerTarget::Contact {
                        semis: 2.0,
                        pressure: 1.0
                    },
                    travel_s: 0.0,
                    pressure_s: FINGER_LIFT_S,
                    impulse: [0.0; 2],
                }
            )
        );
        match g[1] {
            (
                t,
                Gesture::Pluck {
                    string,
                    force,
                    pos,
                    load_s,
                    ..
                },
            ) => {
                assert_eq!(string, 2);
                assert_eq!(t, 10 + delay());
                let want = 0.8f32.powf(InterpParams::default().velocity_curve);
                assert!((force - want).abs() < 1e-6);
                assert!((pos - InterpParams::default().pluck_pos).abs() < 1e-6);
                assert_eq!(load_s, InterpParams::default().pluck_load_s);
            }
            other => panic!("expected pluck, got {other:?}"),
        }
    }

    #[test]
    fn notes_below_e1_clamp_to_open_string() {
        let mut i = interp();
        let g = run(&mut i, &[(0, on(32, 0.8))], 500);
        assert_eq!(g.len(), 1, "open string: no finger, just the pluck: {g:?}");
        assert!(matches!(g[0].1, Gesture::Pluck { string: 0, .. }));
    }

    /// A plucked note on another string damps the one that was sounding (monophonic), and a
    /// string that was damped is undamped before it plays again.
    #[test]
    fn new_string_damps_the_previous_one() {
        let mut i = interp();
        let ev = [
            (0, on(45, 0.8)),     // A1: string 1 open
            (2000, off(45, 0.5)), // damps string 1
            (4000, on(52, 0.8)),  // E2: string 2
            (6000, on(47, 0.8)),  // B1: string 1 again (key 52 still held, too loud for legato)
        ];
        let g = run(&mut i, &ev, 8000);
        let at = |t: u64| -> Vec<Gesture> { g.iter().filter(|x| x.0 == t).map(|x| x.1).collect() };
        assert!(matches!(at(2000)[..], [Gesture::Damp { string: 1, amount, .. }] if amount == 1.0));
        // String 1 is already damped: nothing more for it at 4000.
        assert!(at(4000).iter().all(|g| g.string() == 2), "{:?}", at(4000));
        let a = at(6000);
        assert!(
            matches!(a[0], Gesture::Damp { string: 2, amount, .. } if amount == 1.0),
            "{a:?}"
        );
        assert!(
            matches!(a[1], Gesture::Damp { string: 1, amount, .. } if amount == 0.0),
            "{a:?}"
        );
        assert_eq!(model_of(&g).note(), 35.0);
        assert_eq!(model_of(&g).string, 1);
    }

    #[test]
    fn soft_note_over_held_key_is_legato_without_pluck() {
        // Hammer-on: velocity below margin but above hammer_vel. A second finger lands.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(52, 0.8)), (2000, on(54, 0.5))], 4000);
        let after: Vec<_> = g.iter().filter(|(t, _)| *t >= 2000).collect();
        assert_eq!(after.len(), 1, "{after:?}");
        assert!(matches!(
            after[0].1,
            Gesture::Finger {
                string: 2,
                finger: 1,
                target: FingerTarget::Contact { semis, .. },
                travel_s,
                impulse,
                ..
            } if semis == 4.0 && travel_s == 0.0 && impulse == HAMMER_IMPULSE
        ));

        // Slide: very soft; the sounding finger travels, softer = longer.
        let slide = |vel: f32| {
            let mut i = interp();
            let g = run(&mut i, &[(0, on(52, 0.8)), (2000, on(57, vel))], 4000);
            let after: Vec<_> = g.iter().filter(|(t, _)| *t >= 2000).collect();
            assert_eq!(after.len(), 1, "{after:?}");
            match after[0].1 {
                Gesture::Finger {
                    string: 2,
                    finger: 0,
                    target: FingerTarget::Contact { semis, .. },
                    travel_s,
                    impulse,
                    ..
                } if semis == 7.0 && impulse == [0.0; 2] => travel_s,
                other => panic!("{other:?}"),
            }
        };
        let p = InterpParams::default();
        let g1 = slide(0.1);
        assert!(g1 > p.slide_min_s && g1 < p.slide_max_s, "{g1}");
        assert!(slide(0.02) > g1);
    }

    /// A legato note stays on the sounding string when it is reachable there, even where a
    /// plucked note would go on another string.
    #[test]
    fn legato_stays_on_the_sounding_string_when_reachable() {
        let mut i = interp();
        // B1 on the A string, then a soft E2 (a plucked E2 would go on the D string).
        let g = run(&mut i, &[(0, on(47, 0.8)), (2000, on(52, 0.1))], 4000);
        assert_eq!(plucks(&g).len(), 1);
        let after: Vec<_> = g.iter().filter(|(t, _)| *t >= 2000).collect();
        assert!(after.iter().all(|x| x.1.string() == 1), "{after:?}");
        let m = model_of(&g);
        assert_eq!((m.string, m.note()), (1, 40.0));
        // Below the sounding string's open note: plucked on its own string instead.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(45, 0.8)), (2000, on(43, 0.1))], 4000);
        assert_eq!(plucks(&g).len(), 2, "{g:?}");
        let m = model_of(&g);
        assert_eq!((m.string, m.note()), (0, 31.0));
        // Beyond the reach on the G string: plucked.
        let mut i = interp();
        let top = 43 + 12 + LEGATO_REACH_SEMIS as u8; // written key for the highest reach
        let g = run(
            &mut i,
            &[(0, on(top - 2, 0.8)), (2000, on(top + 1, 0.1))],
            4000,
        );
        assert_eq!(plucks(&g).len(), 2, "{g:?}");
        let mut i = interp();
        let g = run(&mut i, &[(0, on(top - 2, 0.8)), (2000, on(top, 0.1))], 4000);
        assert_eq!(plucks(&g).len(), 1, "{g:?}");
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
        assert_eq!(plucks(&g).len(), 1);
        // Two hammer-ons in a row on two fingers: the first finger is lifted and reused.
        assert_eq!(model_of(&g).note(), 44.0);
        assert_eq!(i.dropped(), 0);
    }

    #[test]
    fn note_over_held_key_otherwise_replucks() {
        // Too loud for legato.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(52, 0.8)), (2000, on(54, 0.75))], 4000);
        let after: Vec<_> = g.iter().filter(|(t, _)| *t >= 2000).map(|x| x.1).collect();
        assert!(
            matches!(after.last().unwrap(), Gesture::Pluck { string: 2, .. }),
            "{after:?}"
        );
        // No hammer impulse for a plucked note's finger.
        assert!(
            after
                .iter()
                .all(|g| !matches!(g, Gesture::Finger { impulse, .. } if *impulse != [0.0; 2]))
        );
        assert_eq!(model_of(&g).note(), 42.0);
        // Interval too wide.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(52, 0.8)), (2000, on(64, 0.3))], 4000);
        let after: Vec<_> = g.iter().filter(|(t, _)| *t >= 2000).map(|x| x.1).collect();
        assert!(
            matches!(after.last().unwrap(), Gesture::Pluck { string: 3, .. }),
            "{after:?}"
        );
        assert_eq!(model_of(&g).note(), 52.0);
    }

    /// Hammer-on then pull-off: the pull-off releases the upper finger with an impulse, lands
    /// nothing with an impulse, and the lower contact sounds again.
    #[test]
    fn hammer_on_pull_off_pair_returns_to_the_lower_pitch() {
        let mut i = interp();
        let ev = [(0, on(52, 0.8)), (1000, on(55, 0.5)), (3000, off(55, 0.5))];
        let g = run(&mut i, &ev, 5000);
        let at_off: Vec<_> = g.iter().filter(|x| x.0 == 3000).map(|x| x.1).collect();
        assert_eq!(at_off.len(), 1, "{at_off:?}");
        assert!(matches!(
            at_off[0],
            Gesture::Finger { string: 2, finger: 1, target: FingerTarget::Released, impulse, .. }
                if impulse == PULL_OFF_IMPULSE
        ));
        assert_eq!(model_of(&g).note(), 40.0);
        assert_eq!(plucks(&g).len(), 1);
        // Releasing a key that is not on top changes nothing that sounds.
        let mut i = interp();
        let ev = [(0, on(52, 0.8)), (1000, on(55, 0.5)), (3000, off(52, 0.5))];
        let g = run(&mut i, &ev, 5000);
        let before = model_of(&g[..g.iter().position(|x| x.0 >= 3000).unwrap_or(g.len())]);
        assert_eq!(model_of(&g).note(), before.note());
        assert_eq!(model_of(&g).note(), 43.0);
        assert_eq!(i.held_count(), 1);
    }

    /// A pull-off never lands a finger with an impulse, whichever way the note was reached.
    #[test]
    fn pull_off_has_no_landing_impulse() {
        for ev in [
            // After a slide up (no lower finger left: one lands silently first).
            vec![(0, on(52, 0.8)), (1000, on(55, 0.1)), (3000, off(55, 0.5))],
            // After a hammer-on.
            vec![(0, on(52, 0.8)), (1000, on(55, 0.5)), (3000, off(55, 0.5))],
            // Downward legato at hammer velocity is itself a pull-off.
            vec![(0, on(59, 0.8)), (3000, on(57, 0.5))],
            // Back to the open string.
            vec![(0, on(50, 0.8)), (1000, on(52, 0.5)), (3000, off(52, 0.5))],
        ] {
            let mut i = interp();
            let g = run(&mut i, &ev, 5000);
            let at: Vec<_> = g.iter().filter(|x| x.0 == 3000).map(|x| x.1).collect();
            let landings = at.iter().filter(|g| {
                matches!(g, Gesture::Finger { target: FingerTarget::Contact { .. }, impulse, .. } if *impulse != [0.0; 2])
            });
            assert_eq!(landings.count(), 0, "{at:?}");
            assert!(
                at.iter().any(|g| matches!(g, Gesture::Finger { target: FingerTarget::Released, impulse, .. } if *impulse == PULL_OFF_IMPULSE)),
                "{at:?}"
            );
            let want = match ev.last().unwrap().1 {
                MidiEvent::NoteOn { key, .. } => key,
                _ => match ev[0].1 {
                    MidiEvent::NoteOn { key, .. } => key,
                    _ => unreachable!(),
                },
            };
            assert_eq!(model_of(&g).note(), want as f32 - 12.0, "{g:?}");
        }
    }

    /// A key only moves or lifts its own fingers, on its own string.
    #[test]
    fn key_ownership_across_strings() {
        // Key 47 (B1) on the A string; key 52 (E2, loud) plucked on the D string.
        let base = [(0u64, on(47, 0.8)), (2000, on(52, 0.9))];
        // Releasing the lower key: nothing on the D string, nothing that sounds changes.
        let mut i = interp();
        let mut ev = base.to_vec();
        ev.push((4000, off(47, 0.5)));
        let g = run(&mut i, &ev, 6000);
        let at: Vec<_> = g.iter().filter(|x| x.0 == 4000).map(|x| x.1).collect();
        assert!(at.iter().all(|g| g.string() == 1 && !is_damp(g)), "{at:?}");
        assert_eq!(model_of(&g).note(), 40.0);
        // Then releasing the top key damps only its own string.
        let mut ev = ev.clone();
        ev.push((5000, off(52, 0.5)));
        let mut i = interp();
        let g = run(&mut i, &ev, 6000);
        let at: Vec<_> = g.iter().filter(|x| x.0 == 5000).map(|x| x.1).collect();
        assert!(
            matches!(at[..], [Gesture::Damp { string: 2, .. }]),
            "{at:?}"
        );
        // Releasing the top key first: back to B1, which the D string cannot reach, so the
        // left hand taps it on the A string and the D string stops.
        let mut ev = base.to_vec();
        ev.push((4000, off(52, 0.5)));
        let mut i = interp();
        let g = run(&mut i, &ev, 6000);
        let at: Vec<_> = g.iter().filter(|x| x.0 == 4000).map(|x| x.1).collect();
        assert!(
            at.iter().all(|g| g.string() == 1 || g.string() == 2),
            "{at:?}"
        );
        assert!(
            matches!(at[0], Gesture::Damp { string: 2, amount, .. } if amount == 1.0),
            "{at:?}"
        );
        assert!(at.iter().any(|g| matches!(g, Gesture::Finger { string: 1, target: FingerTarget::Contact { .. }, impulse, .. } if *impulse == HAMMER_IMPULSE)));
        let m = model_of(&g);
        assert_eq!((m.string, m.note()), (1, 35.0));
        assert_eq!(plucks(&g).len(), 2);
        // Then releasing B1 damps the A string.
        let mut ev = ev.clone();
        ev.push((5000, off(47, 0.5)));
        let mut i = interp();
        let g = run(&mut i, &ev, 6000);
        let at: Vec<_> = g.iter().filter(|x| x.0 == 5000).map(|x| x.1).collect();
        assert!(
            matches!(at[..], [Gesture::Damp { string: 1, .. }]),
            "{at:?}"
        );
    }

    /// The sounding pitch after every event equals the old single-string interpreter's:
    /// the most recent held key, or the last key when nothing is held.
    #[test]
    fn sounding_pitch_follows_the_old_rules() {
        let mut rng = 0x1234_5678u64;
        let mut next = || {
            rng ^= rng << 13;
            rng ^= rng >> 7;
            rng ^= rng << 17;
            rng
        };
        for _ in 0..200 {
            let mut i = interp();
            let mut held: Vec<u8> = Vec::new();
            let mut last = 0u8;
            let mut m = Model::default();
            let mut t = 0u64;
            for _ in 0..30 {
                t += 300;
                let key = 40 + (next() % 40) as u8;
                let ev = if next() % 3 == 0 && !held.is_empty() {
                    let k = held[(next() % held.len() as u64) as usize];
                    held.retain(|&h| h != k);
                    off(k, 0.5)
                } else {
                    held.retain(|&h| h != key);
                    held.push(key);
                    last = key;
                    on(key, (next() % 100) as f32 / 100.0 + 0.01)
                };
                for (_, g) in run_from(&mut i, t, ev) {
                    m.apply(&g);
                }
                let want = held.last().copied().unwrap_or(last);
                if let Some(&top) = held.last() {
                    last = top;
                }
                assert_eq!(m.note(), want as f32 - 12.0, "after {ev:?}, held {held:?}");
            }
            assert_eq!(i.dropped(), 0);
        }
    }

    /// One event at `t`, then everything it makes due up to `t + 2 delays`.
    fn run_from(i: &mut Interpreter, t: u64, ev: MidiEvent) -> Vec<(u64, Gesture)> {
        let mut out = Vec::new();
        while let Some(g) = i.pop_due(t) {
            out.push((t, g));
        }
        i.handle(t, ev);
        for now in t..t + 2 * delay() + 1 {
            while let Some(g) = i.pop_due(now) {
                out.push((now, g));
            }
        }
        out
    }

    #[test]
    fn note_off_nothing_held_damps_and_ignores_release_velocity_by_default() {
        let p = InterpParams::default();
        for rv in [0.0, 0.5, 1.0] {
            let mut i = interp();
            let g = run(&mut i, &[(0, on(52, 0.8)), (2000, off(52, rv))], 3000);
            assert!(
                matches!(g.last().unwrap(), (2000, Gesture::Damp { string: 2, amount, time_s }) if *amount == 1.0 && (*time_s - p.lift_s).abs() < 1e-6),
                "{g:?}"
            );
            // Damping keeps the finger where it is.
            assert_eq!(model_of(&g).note(), 40.0);
        }
        // Note-on with velocity 0 is a note-off.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(52, 0.8)), (2000, on(52, 0.0))], 3000);
        assert!(is_damp(&g.last().unwrap().1));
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
                Gesture::Damp { time_s, .. } => time_s,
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
        assert!(matches!(g.last().unwrap(), (2000, g) if is_damp(g)));
    }

    #[test]
    fn pedal_lets_ring_by_default_and_damps_on_pedal_up() {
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
            matches!(g.last().unwrap(), (4000, Gesture::Damp { string: 2, amount, time_s }) if *amount == 1.0 && *time_s == InterpParams::default().lift_s)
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
            let damped = g.iter().any(|(_, g)| is_damp(g));
            assert_eq!(damped, !rings, "value {v}: {g:?}");
        }
    }

    #[test]
    fn pedal_pressed_after_note_off_catches_the_note() {
        let mut i = interp();
        let ms = |t: u64| t * 48;
        let ev = [
            (0, on(47, 0.8)),
            (ms(500), off(47, 0.5)),
            (ms(530), cc(64, 1.0)),
            (ms(2030), cc(64, 0.0)),
        ];
        let g = run(&mut i, &ev, ms(2100));
        let after: Vec<_> = g.iter().filter(|(t, _)| *t >= ms(500)).collect();
        assert_eq!(after.len(), 3, "{after:?}");
        assert!(matches!(after[0], (t, g) if *t == ms(500) && is_damp(g)));
        // The finger presses again where it was: damping stops, the pitch is unchanged.
        assert!(
            matches!(after[1], (t, Gesture::Damp { string: 1, amount, time_s }) if *t == ms(530) && *amount == 0.0 && *time_s == CATCH_S)
        );
        assert!(matches!(after[2], (t, g) if *t == ms(2030) && is_damp(g)));
        assert_eq!(model_of(&g).note(), 35.0);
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
        assert!(matches!(after[0], (t, g) if *t == ms(1500) && is_damp(g)));
    }

    /// Under a held pedal every note is plucked and replaces the previous one: a note on
    /// another string damps the old string even though the pedal lets notes ring.
    #[test]
    fn notes_under_a_held_pedal_pluck_normally_and_replace() {
        let mut i = interp();
        let ms = |t: u64| t * 48;
        let mut ev = vec![(0, cc(64, 1.0))];
        let keys = [45u8, 47, 50, 52];
        for (k, key) in keys.into_iter().enumerate() {
            let t = ms(100 + 500 * k as u64);
            ev.push((t, on(key, 0.63)));
            ev.push((t + ms(450), off(key, 0.5)));
        }
        let g = run(&mut i, &ev, ms(2500));
        assert_eq!(plucks(&g).len(), 4, "{g:?}");
        // 45 and 47 share the A string; 50 moves to the D string (damping A), 52 stays on D.
        let damps: Vec<_> = g.iter().filter(|(_, g)| is_damp(g)).collect();
        assert_eq!(damps.len(), 1, "{damps:?}");
        assert!(matches!(damps[0], (t, Gesture::Damp { string: 1, .. }) if *t == ms(1100)));
        let mut m = Model::default();
        let mut notes = Vec::new();
        for (_, gg) in &g {
            m.apply(gg);
            if matches!(gg, Gesture::Pluck { .. }) {
                notes.push(m.note());
            }
        }
        assert_eq!(notes, [33.0, 35.0, 38.0, 40.0]);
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
        assert!(matches!(after[0].1, Gesture::Finger { .. }));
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
        for key in [52u8, 45] {
            // Stopped, and open (a finger rests at the nut).
            let mut i = interp();
            let g = run(&mut i, &[(0, on(key, 0.05))], 1000);
            let m = model_of(&g);
            assert!(m.pressure() < 0.5, "{g:?}");
            assert_eq!(m.note(), key as f32 - 12.0);
            assert!(matches!(g.last().unwrap().1, Gesture::Pluck { .. }));
        }
    }

    #[test]
    fn new_pluck_replaces_pending_pluck() {
        let mut i = interp();
        let g = run(&mut i, &[(0, on(52, 0.8)), (1, on(64, 0.8))], 1000);
        assert_eq!(plucks(&g), [1 + delay()]);
        assert_eq!(i.dropped(), 0);
    }

    /// A pluck that is still pending when its key goes up plays at the note-off, before the
    /// damping, never after it: for every note length and pluck delay.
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
                let li = g.iter().position(|x| is_damp(&x.1));
                assert!(pi < li, "pluck must come before the damping: {g:?}");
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
        assert_eq!(g.len(), 3, "{g:?}");
        assert_eq!(model_of(&g[..1]).semis(2), 2.0);
        assert!(matches!(g[1], (100, Gesture::Pluck { .. })), "{g:?}");
        assert!(matches!(g[2], (100, Gesture::Finger { .. })));
        assert_eq!(model_of(&g).note(), 42.0);
        // Pull-off inside the pluck delay.
        let mut i = interp_with(p);
        let ev = [(0, on(52, 0.8)), (2000, on(57, 0.9)), (2100, off(57, 0.5))];
        let g = run(&mut i, &ev, 5000);
        assert_eq!(plucks(&g), [960, 2100]);
        assert_eq!(model_of(&g).note(), 40.0);
    }

    #[test]
    fn all_notes_off_cancels_a_pending_pluck() {
        let mut i = interp_with(InterpParams {
            pluck_delay_s: 0.02,
            ..Default::default()
        });
        let g = run(&mut i, &[(0, on(52, 0.8)), (100, cc(123, 0.0))], 5000);
        assert!(plucks(&g).is_empty(), "{g:?}");
        let damps: Vec<_> = g.iter().filter(|(t, g)| *t == 100 && is_damp(g)).collect();
        assert_eq!(damps.len(), STRINGS);
    }

    #[test]
    fn same_time_gestures_come_out_in_order() {
        let mut i = interp();
        let mut i2 = interp();
        i.handle(5, on(52, 0.8));
        i.handle(5, off(52, 0.8));
        let got: Vec<_> = std::iter::from_fn(|| i.pop_due(5)).collect();
        assert!(matches!(got[0], Gesture::Finger { .. }));
        assert!(matches!(got[1], Gesture::Pluck { .. }));
        assert!(is_damp(&got[2]));
        assert_eq!(got.len(), 3);
        i2.handle(0, cc(120, 1.0));
        let mutes: Vec<_> = std::iter::from_fn(|| i2.pop_due(0)).collect();
        assert_eq!(mutes.len(), STRINGS);
        assert!(mutes.iter().all(|g| matches!(g, Gesture::Mute { .. })));
    }

    /// Without draining between events the queue can fill; it must still never lose the
    /// last damping.
    #[test]
    fn overflow_never_drops_a_release() {
        let mut i = interp();
        for k in 0..40u8 {
            i.handle(0, on(40 + k, 0.8));
            i.handle(0, off(40 + k, 0.5));
        }
        let got: Vec<_> = std::iter::from_fn(|| i.pop_due(1000)).collect();
        assert!(i.dropped() > 0);
        assert!(is_damp(got.last().unwrap()), "{got:?}");
    }
}
