//! The interpreter: MIDI keys and velocities in, bass-player [`Gesture`]s out.
//!
//! It plays overlapping keys the way SWAM Double Bass does (measured from outside,
//! `docs/swam-measurements.md`, "Proposed interpreter rule"). Rule table (the gestures each
//! rule sends are in `docs/architecture.md`):
//!
//! | Situation | What the bass player does |
//! |---|---|
//! | Note on, nothing held (or the held key went up more than `legato_grace_s` earlier) | Stop the note on its home string ([`pluck_string`]), pluck after `pluck_delay_s` |
//! | Note on over a held key that is younger than `near_simult_s` | The same: a new pluck |
//! | Note on over a held key, inside the held string's window ([`SLIDE_WINDOW_SEMIS`]), velocity <= `legato_max_vel` | Slide the sounding finger, no pluck, over the slide time law ([`slide_time`]); from [`WIDE_SEMIS`] up and above `wide_slide_max_vel`: a jump ([`JUMP_S`]) |
//! | Note on over a held key, firm (velocity > `legato_max_vel`) | A new pluck on its home string |
//! | Note on over a held key, outside the window, soft | A new note on its home string: a pluck at its own velocity (never a ghost note) |
//! | A plucked note on another string over a held key, at a [`layers`] interval (4th, 5th, minor 7th, octave, 11 below, 14 and more) | The held string rings on (a double stop) until its key is released; at other intervals it is damped |
//! | Note off of the sounding key, the key below still held on the same string | The finger slides back over the return time ([`return_time`]) |
//! | Note off of the sounding key, the key below still ringing on its own string (a double stop) | `Damp` the released note's string; the line is back on the held one |
//! | Note off of the sounding key, the key below on another string, damped | Nothing: the released note rings on while a key is held (SWAM) |
//! | Note off of a double stop's lower key | `Damp` its string |
//! | Note off, nothing held | `Damp` the sounding string (release velocity only with `release_vel_depth` > 0) |
//! | CC64 | per [`PedalMode`] (default let ring, as SWAM does; it never changes a legato decision) |
//! | CC11 | scales pluck force of following notes (`cc11_depth`, default 0) |
//!
//! Pitch: the sounding note is the MIDI key plus `transpose` (default -12, SWAM's convention:
//! key 40 is the open E string, E1). Keys below E1 are ignored (SWAM is silent there and they
//! do not count as held).
//!
//! String choice: a plucked note goes on its home string ([`pluck_string`]): the highest
//! string on which it is at least [`HOME_MIN_SEMIS`] above the open note, else the E string
//! (SWAM: written 40..49 on E, 50..54 on A, 55..59 on D, 60 and up on G). A slide stays on the
//! string the held note is on, inside that string's window, so the decision and the fingering
//! agree. The line is monophonic: when a plucked note lands on another string, the previous
//! string is damped (`string_change_damp`), with the pedal down too, except for a double stop
//! over a still-held key (`layer_double_stops`, [`layers`]).
//!
//! Fingers: each string has [`FINGERS`] persistent finger slots. Every contact is owned by the
//! key that put it there; a key only ever moves or lifts its own fingers, on its own string, so
//! releasing one key can never silence or retarget another string.
//!
//! Interpretation choices that the measurements leave open (all are parameters or named
//! constants):
//! - The window is the one of the string the held note is actually on (for a plucked note
//!   that is its home string, as in SWAM's rule; a slid note keeps its string).
//! - A key that comes back on top after the key above it was released on another string is
//!   silent (the released note rings instead); a note over it is decided as with nothing held.
//! - A plucked note below `ghost_vel` (default 0: off, as SWAM) is a ghost note (finger
//!   pressure < 0.5), except a soft new note over a held key, which is an ordinary pluck at
//!   its velocity.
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

use crate::gesture::{FINGERS, FingerTarget, Gesture, OPEN_NOTE, STRINGS, travel_for};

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
    /// While down, every note played over a held key slides (or jumps) when it is inside the
    /// held string's window, whatever its velocity.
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

/// Full scale of a MIDI velocity: normalised velocities are multiplied by this.
pub const MIDI_VEL_MAX: f32 = 127.0;

/// A plucked note goes on the highest string on which it is at least this many semitones
/// above the open note (else the E string). SWAM: held notes 45..49 written belong to E,
/// 50 to A, 55 to D, 60 to G.
pub const HOME_MIN_SEMIS: i32 = 5;

/// Per string (E, A, D, G): the lowest and highest stop, in semitones above the open string,
/// that a slide from a note on that string may reach. SWAM, in written pitch: E 40..51,
/// A 49..56, D 54..61, G 59..78 (the top of G was not found; 74 was reached).
pub const SLIDE_WINDOW_SEMIS: [(i32, i32); STRINGS] = [(0, 11), (4, 11), (4, 11), (4, 23)];

/// In-window intervals of at least this many semitones slide only when the second key is at
/// or below `wide_slide_max_vel`; firmer (up to `legato_max_vel`) they jump.
pub const WIDE_SEMIS: i32 = 5;

/// Time of a jump: the pitch steps in about this long, with no new attack (SWAM: 40 to 80 ms).
pub const JUMP_S: f32 = 0.045;

/// Shortest slide (SWAM: never under 40 to 50 ms near the velocity line).
pub const SLIDE_FLOOR_S: f32 = 0.045;

/// Slide time at an interval of 2 semitones, by second-key MIDI velocity: (velocity, seconds),
/// interpolated in log velocity and held flat outside (SWAM, held note 52 at velocity 100).
pub const SLIDE_T2: [(f32, f32); 6] = [
    (1.0, 0.534),
    (5.0, 0.347),
    (10.0, 0.228),
    (20.0, 0.113),
    (30.0, 0.072),
    (45.0, 0.047),
];

/// Slide time relative to an interval of 2, for |interval| 1..=8 semitones.
pub const SLIDE_INTERVAL_FACTOR: [f32; 8] = [0.66, 1.0, 1.22, 1.40, 1.55, 1.60, 1.67, 1.76];

/// Growth of the interval factor per semitone beyond 8.
pub const SLIDE_INTERVAL_STEP: f32 = 0.05;

/// Downward slides take this fraction of the upward time at the same interval.
pub const SLIDE_DOWN_FACTOR: f32 = 0.93;

/// Release velocities (MIDI) at which the return times below were measured (SWAM,
/// `grid_ls_reloff`, `grid_ls_rel`, held note 52, second note +-2). Interpolated linearly.
pub const RETURN_RV: [f32; 4] = [1.0, 20.0, 64.0, 127.0];

/// Return to the held key after the second key's release, when the second note was above it
/// (the pitch comes down), seconds. The value at release velocity 1 is estimated from the
/// half-way time (0.27 s); the whole return was not seen inside the window.
pub const RETURN_FROM_ABOVE_S: [f32; 4] = [0.5, 0.112, 0.046, 0.115];

/// The same when the second note was below the held key (the pitch goes up).
pub const RETURN_FROM_BELOW_S: [f32; 4] = [0.5, 0.116, 0.013, 0.012];

/// How long a finger takes to leave the string.
pub const FINGER_LIFT_S: f32 = 0.005;

/// How long a pedal press (or a key caught inside the legato grace) takes to cancel the
/// note-off damping (the finger presses again).
pub const CATCH_S: f32 = 0.005;

/// Right-hand mute time for CC120 (all sound off).
pub const PANIC_MUTE_S: f32 = 0.01;

/// Intervals (semitones, absolute) at which a note plucked on another string over a held key
/// leaves the held string ringing (a double stop) instead of damping it. SWAM: the held note
/// keeps its natural decay at 4ths, 5ths, minor 7ths and octaves in both directions and at
/// every second velocity (`grid_ls_adv` column L, and the old-string level 150 ms after the
/// second key in 75 random pairs: -3 to -6 dB at these intervals, -8 to -24 dB at 2, 3, 4, 6,
/// 8, 9, 11 and 13).
pub const LAYER_INTERVALS: [i32; 4] = [5, 7, 10, 12];

/// The same for downward intervals only: 11 below layers, 11 above damps (SWAM, both grids).
pub const LAYER_INTERVALS_DOWN: [i32; 1] = [11];

/// From this many semitones apart (two strings or more) the held string always rings on.
pub const LAYER_WIDE_SEMIS: i32 = 14;

/// Whether a note plucked on another string `iv` semitones from a held key leaves the held
/// string ringing (see [`LAYER_INTERVALS`]).
pub fn layers(iv: i32) -> bool {
    let n = iv.abs();
    n >= LAYER_WIDE_SEMIS
        || LAYER_INTERVALS.contains(&n)
        || (iv < 0 && LAYER_INTERVALS_DOWN.contains(&n))
}

/// Every threshold and mapping the interpreter uses.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct InterpParams {
    /// Semitones from the MIDI key to the sounding note (integer, -24..=12). Default -12:
    /// key 40 sounds E1, as SWAM Double Bass.
    pub transpose: i32,
    /// Highest MIDI velocity (0..127) of a second key that slides; above it the key plucks.
    /// SWAM: 51 on every string, whatever the held velocity. 0 = never legato.
    pub legato_max_vel: f32,
    /// Highest MIDI velocity at which an in-window interval of [`WIDE_SEMIS`] or more still
    /// slides; between this and `legato_max_vel` it jumps. SWAM: about 24.
    pub wide_slide_max_vel: f32,
    /// Scales every slide time (not the jump, not the floor). 1 = SWAM at its defaults.
    pub slide_scale: f32,
    /// A key released at most this long before the next key-down still counts as held
    /// (SWAM: 5 ms slides, 7 ms plucks).
    pub legato_grace_s: f32,
    /// A held key younger than this when the next key goes down does not slide: the new key
    /// plucks (SWAM: 12 of 12 take pairs under 25 ms plucked; 60 ms slides).
    pub near_simult_s: f32,
    /// `Damp` amount on the string a plucked note leaves (1 = the note-off rate).
    pub string_change_damp: f32,
    /// A note plucked on another string at a [`layers`] interval while the held key is still
    /// down leaves the held string ringing until that key is released (SWAM). False: every
    /// string change damps the old string.
    pub layer_double_stops: bool,
    /// Onset time of that damping.
    pub string_change_s: f32,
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
    /// Plucked notes below this velocity (normalised 0..1) are ghost notes. Default 0 (off):
    /// SWAM has none; its velocity-1 to -9 notes ring with the normal decay (held-out set:
    /// -57 dBFS 0.27 s after a velocity-1 key, and they slide like any other held note).
    /// 0.12 was the default before.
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
    /// The player's own unevenness, 0..2: random spread of each pluck's velocity and pluck
    /// position (1 = [`HUMAN_VEL`] and [`HUMAN_POS`], 0 = none, every pluck exactly as played).
    pub humanize: f32,
}

/// Spread (standard deviation) at humanize 1: MIDI velocity steps, and pluck position relative to
/// where it is set. Half of the position's variance drifts over about eight plucks, as a hand does.
pub const HUMAN_VEL: f32 = 9.0;
pub const HUMAN_POS: f32 = 0.15;
const HUMAN_DRIFT: f32 = 0.875;
/// Notes softer than this (MIDI velocity) keep their velocity, and no other is moved below
/// [`HUMAN_VEL_MIN`]: the soft ones are played soft on purpose.
const HUMAN_VEL_FROM: f32 = 52.0;
const HUMAN_VEL_MIN: f32 = 54.0;
const HUMAN_SEED: u64 = 0x5bd1_e995_9d1b_54a5;

impl Default for InterpParams {
    fn default() -> Self {
        Self {
            transpose: -12,
            legato_max_vel: 51.0,
            wide_slide_max_vel: 24.0,
            slide_scale: 1.0,
            legato_grace_s: 0.006,
            near_simult_s: 0.040,
            string_change_damp: 1.0,
            layer_double_stops: true,
            string_change_s: 0.03,
            lift_s: 0.03,
            release_vel_depth: 0.0,
            velocity_curve: 1.7,
            min_force: 0.01,
            ghost_vel: 0.0,
            cc11_depth: 0.0,
            pluck_delay_s: 0.002,
            pluck_pos: 0.22,
            pluck_angle: 0.3,
            pluck_load_s: 0.003,
            pedal_mode: PedalMode::LetRing,
            humanize: 0.0,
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
        self.legato_max_vel = fix(self.legato_max_vel, 0.0, MIDI_VEL_MAX, d.legato_max_vel);
        self.wide_slide_max_vel = fix(
            self.wide_slide_max_vel,
            0.0,
            MIDI_VEL_MAX,
            d.wide_slide_max_vel,
        );
        self.slide_scale = fix(self.slide_scale, 0.1, 10.0, d.slide_scale);
        self.legato_grace_s = fix(self.legato_grace_s, 0.0, 0.1, d.legato_grace_s);
        self.near_simult_s = fix(self.near_simult_s, 0.0, 0.5, d.near_simult_s);
        self.string_change_damp = fix(
            self.string_change_damp,
            0.0,
            crate::gesture::MAX_DAMP_AMOUNT,
            d.string_change_damp,
        );
        self.string_change_s = fix(self.string_change_s, 0.0, 2.0, d.string_change_s);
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
        self.humanize = fix(self.humanize, 0.0, 2.0, d.humanize);
        self
    }
}

/// The home string of a plucked note and its stop in semitones above that open string
/// (`note` is the MIDI number of the sounding pitch): the highest string on which it is at
/// least [`HOME_MIN_SEMIS`] above the open note, else the E string. Notes below the open E
/// string play it open.
pub fn pluck_string(note: i32) -> (u8, f32) {
    for s in (1..STRINGS).rev() {
        let semis = note - OPEN_NOTE[s] as i32;
        if semis >= HOME_MIN_SEMIS {
            return (s as u8, semis as f32);
        }
    }
    (0, (note - OPEN_NOTE[0] as i32).max(0) as f32)
}

/// Stop for `note` on string `s` when it is inside that string's slide window.
pub fn in_window(s: u8, note: i32) -> Option<f32> {
    let semis = note - OPEN_NOTE[s as usize] as i32;
    let (lo, hi) = SLIDE_WINDOW_SEMIS[s as usize];
    (lo..=hi).contains(&semis).then_some(semis as f32)
}

/// Piecewise-linear interpolation in a table of (x, y), flat outside.
fn interp_table(t: &[(f32, f32)], x: f32) -> f32 {
    let (first, last) = (t[0], t[t.len() - 1]);
    if x <= first.0 {
        return first.1;
    }
    if x >= last.0 {
        return last.1;
    }
    for w in t.windows(2) {
        let ((x0, y0), (x1, y1)) = (w[0], w[1]);
        if x <= x1 {
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0);
        }
    }
    last.1
}

/// Slide time (seconds, as SWAM's were measured) for an interval of `interval` semitones
/// played at MIDI velocity `vs`, before `slide_scale` and the floor: the time at an interval
/// of 2 for that velocity ([`SLIDE_T2`], in log velocity) times the interval factor, times
/// [`SLIDE_DOWN_FACTOR`] going down.
pub fn slide_time_raw(interval: i32, vs: f32) -> f32 {
    let lv = vs.max(1.0).ln();
    let mut log_t2 = [(0.0f32, 0.0f32); SLIDE_T2.len()];
    for (o, &(v, t)) in log_t2.iter_mut().zip(SLIDE_T2.iter()) {
        *o = (v.ln(), t);
    }
    let t2 = interp_table(&log_t2, lv);
    let n = interval.unsigned_abs() as usize;
    let g = match n {
        0 => 0.0,
        1..=8 => SLIDE_INTERVAL_FACTOR[n - 1],
        _ => SLIDE_INTERVAL_FACTOR[7] + SLIDE_INTERVAL_STEP * (n - 8) as f32,
    };
    let down = if interval < 0 { SLIDE_DOWN_FACTOR } else { 1.0 };
    t2 * g * down
}

/// Slide time with the scale and the floor applied.
pub fn slide_time(interval: i32, vs: f32, scale: f32) -> f32 {
    (slide_time_raw(interval, vs) * scale).max(SLIDE_FLOOR_S)
}

/// Return time after the second key's release at MIDI release velocity `rv`; `from_above`
/// when the released note was above the held key.
pub fn return_time(rv: f32, from_above: bool) -> f32 {
    let ys = if from_above {
        &RETURN_FROM_ABOVE_S
    } else {
        &RETURN_FROM_BELOW_S
    };
    let mut t = [(0.0f32, 0.0f32); RETURN_RV.len()];
    for (o, (&x, &y)) in t.iter_mut().zip(RETURN_RV.iter().zip(ys.iter())) {
        *o = (x, y);
    }
    interp_table(&t, rv)
}

/// What a note-on over a held key becomes.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Legato {
    /// Slide the sounding finger; the time is as SWAM's were measured (pass it through
    /// [`travel_for`] for the gesture).
    Slide(f32),
    /// The same motion, fast: a pitch step with no attack.
    Jump(f32),
    /// A new pluck on the note's home string, as with nothing held.
    Pluck,
    /// A soft new note on another string: a pluck at its own velocity, never a ghost note.
    NewNote,
}

/// SWAM's pair rule. `held_string` is the string the held note is on, `iv` the interval in
/// semitones, `vs` the second key's MIDI velocity, `age_s` how long the held key has been
/// down, `force` = force-legato pedal.
pub fn choose(
    p: &InterpParams,
    held_string: u8,
    note: i32,
    iv: i32,
    vs: f32,
    age_s: f32,
    force: bool,
) -> Legato {
    if age_s < p.near_simult_s {
        return Legato::Pluck;
    }
    let soft = force || vs <= p.legato_max_vel;
    if in_window(held_string, note).is_none() {
        return if soft { Legato::NewNote } else { Legato::Pluck };
    }
    if !soft {
        return Legato::Pluck;
    }
    if iv.abs() >= WIDE_SEMIS && !force && vs > p.wide_slide_max_vel {
        return Legato::Jump(JUMP_S);
    }
    Legato::Slide(slide_time(iv, vs, p.slide_scale))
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
    /// String the note is on.
    string: u8,
    /// Sample at which the key went down.
    on_at: u64,
    /// Generation of the pluck that sounds while this key is the top key.
    gen_: u32,
    /// The key's note is part of the line: it sounds, or it comes back when the keys above
    /// it are released. False once a note released above it rang on instead.
    sounding: bool,
}

/// The last key released with no other key held, for the legato grace.
#[derive(Clone, Copy, Debug)]
struct Recent {
    held: Held,
    off_at: u64,
    /// Its note-off sent a `Damp` (not caught by the pedal).
    damped: bool,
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
    recent: Option<Recent>,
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
    /// The string was plucked and not damped or muted since.
    live: [bool; STRINGS],
    /// The key whose note the string sounds (its last pluck or slide target).
    ringing: [Option<u8>; STRINGS],
    /// The sounding string (of the monophonic line).
    cur: u8,
    /// Last pluck generation handed out (0 = none; it is never [`NO_OWNER`] once used).
    generation: u32,
    /// Humanize: random numbers, and the plucking hand's slow drift (standard deviations).
    rng: u64,
    drift: f32,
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
            recent: None,
            queue: GestureQueue::new(),
            cc11: 1.0,
            pedal_down: false,
            sustained: false,
            damping: false,
            slots: [[Slot::default(); FINGERS]; STRINGS],
            damped: [false; STRINGS],
            live: [false; STRINGS],
            ringing: [None; STRINGS],
            cur: 0,
            generation: NO_OWNER,
            rng: HUMAN_SEED,
            drift: 0.0,
        }
    }

    pub fn prepare(&mut self, sample_rate: f64) {
        self.sample_rate = sample_rate;
        self.reset();
    }

    pub fn reset(&mut self) {
        self.n_held = 0;
        self.recent = None;
        self.queue.clear();
        self.cc11 = 1.0;
        self.pedal_down = false;
        self.sustained = false;
        self.damping = false;
        self.slots = [[Slot::default(); FINGERS]; STRINGS];
        self.damped = [false; STRINGS];
        self.live = [false; STRINGS];
        self.ringing = [None; STRINGS];
        self.cur = 0;
        self.rng = HUMAN_SEED;
        self.drift = 0.0;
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

    /// Sounding MIDI note for a key.
    fn note(&self, key: u8) -> i32 {
        key as i32 + self.params.transpose
    }

    /// The key's note is on the instrument (not below the open E string). SWAM is silent for
    /// lower keys and they do not count as held, so the interpreter ignores them.
    fn playable(&self, key: u8) -> bool {
        self.note(key) >= OPEN_NOTE[0] as i32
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

    /// A normally distributed random number (Box-Muller).
    fn normal(&mut self) -> f32 {
        let mut u = || 0.5 * (crate::fd::xorshift(&mut self.rng) + 1.0);
        let (a, b) = (u().max(1e-12), u());
        ((-2.0 * a.ln()).sqrt() * (std::f64::consts::TAU * b).cos()) as f32
    }

    /// Velocity and pluck position of a pluck played at `vel`, with the player's unevenness.
    fn humanized(&mut self, vel: f32) -> (f32, f32) {
        let (h, pos) = (self.params.humanize, self.params.pluck_pos);
        if h <= 0.0 {
            return (vel, pos);
        }
        let (dv, jump, step) = (self.normal(), self.normal(), self.normal());
        self.drift = HUMAN_DRIFT * self.drift + (1.0 - HUMAN_DRIFT * HUMAN_DRIFT).sqrt() * step;
        let vs = vel * MIDI_VEL_MAX;
        let vel = if vs < HUMAN_VEL_FROM {
            vel
        } else {
            let low = HUMAN_VEL_MIN.min(vs);
            (vs + h * HUMAN_VEL * dv).clamp(low, MIDI_VEL_MAX) / MIDI_VEL_MAX
        };
        let x = (self.drift + jump) * std::f32::consts::FRAC_1_SQRT_2;
        (vel, (pos * (h * HUMAN_POS * x).exp()).clamp(0.02, 0.5))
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

    fn lift_for(&self, release_vel: f32) -> f32 {
        let p = &self.params;
        p.lift_s * 4f32.powf(p.release_vel_depth * (1.0 - 2.0 * release_vel))
    }

    fn delay_samples(&self, s: f32) -> u64 {
        (s as f64 * self.sample_rate).round().max(0.0) as u64
    }

    fn seconds_since(&self, now: u64, then: u64) -> f32 {
        (now.saturating_sub(then) as f64 / self.sample_rate) as f32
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

    fn send_finger(&mut self, now: u64, s: u8, f: usize, target: FingerTarget, travel_s: f32) {
        self.queue.push(
            now,
            NO_OWNER,
            Gesture::Finger {
                string: s,
                finger: f as u8,
                target,
                travel_s,
                pressure_s: FINGER_LIFT_S,
                impulse: NO_IMPULSE,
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
        );
    }

    fn release(&mut self, now: u64, s: u8, f: usize) {
        self.slots[s as usize][f] = Slot::default();
        self.send_finger(now, s, f, FingerTarget::Released, 0.0);
    }

    /// Release every contact on `s` except `keep`, the sounding one last.
    fn release_others(&mut self, now: u64, s: u8, keep: Option<usize>) {
        let sounding = self.sounding_slot(s);
        for f in 0..FINGERS {
            if Some(f) != keep && Some(f) != sounding && self.slots[s as usize][f].contact {
                self.release(now, s, f);
            }
        }
        if let Some(f) = sounding
            && Some(f) != keep
        {
            self.release(now, s, f);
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
        self.release(now, s, f);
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
    /// With `layer` the previous string keeps ringing (a double stop over a held key; it is
    /// damped when its key is released).
    fn move_to_string(&mut self, now: u64, s: u8, layer: bool) {
        let prev = self.cur;
        if prev != s && self.live[prev as usize] && !layer {
            let (a, t) = (self.params.string_change_damp, self.params.string_change_s);
            self.damp(now, prev, a, t);
        }
        if self.damped[s as usize] {
            self.damp(now, s, 0.0, 0.0);
        }
        self.cur = s;
        self.live[s as usize] = true;
    }

    /// Stop a fresh note on `s` for a pluck: a new finger lands and every other finger on
    /// the string leaves. Open string = no finger, unless it is a ghost note.
    fn stop_for_pluck(&mut self, now: u64, s: u8, semis: f32, pressure: f32, key: u8) {
        if semis == 0.0 && pressure >= 1.0 {
            self.release_others(now, s, None);
        } else {
            let f = self.free_slot(now, s);
            self.contact(now, s, f, semis, pressure, 0.0, key);
            self.release_others(now, s, Some(f));
        }
    }

    /// Slide the sounding finger of string `s` to `semis` over `travel_s` (no pluck); from
    /// the open string a finger lands at the nut first. The finger is owned by `key`
    /// afterwards; fingers the slide would cross leave.
    fn legato_to(&mut self, now: u64, s: u8, semis: f32, travel_s: f32, key: u8) {
        let si = s as usize;
        self.ringing[si] = Some(key);
        let f = match self.sounding_slot(s) {
            Some(f) => f,
            None if semis == 0.0 => return,
            None => {
                let f = self.free_slot(now, s);
                self.contact(now, s, f, 0.0, 1.0, 0.0, key);
                f
            }
        };
        if self.slots[si][f].semis == semis && self.slots[si][f].pressure == 1.0 {
            self.slots[si][f].owner = Some(key);
            return;
        }
        for g in 0..FINGERS {
            if g != f && self.slots[si][g].contact && self.slots[si][g].semis >= semis {
                self.release(now, s, g);
            }
        }
        self.contact(now, s, f, semis, 1.0, travel_s, key);
    }

    // ---- Events ----------------------------------------------------------------------

    fn note_on(&mut self, now: u64, key: u8, vel: f32) {
        if !self.playable(key) {
            return;
        }
        self.remove_held(key);
        self.disown(key);
        let recent = self.recent.take();
        self.sustained = false;
        self.damping = false;
        let note = self.note(key);
        let vs = (vel * MIDI_VEL_MAX).round().max(1.0);
        let force = self.params.pedal_mode == PedalMode::ForceLegato && self.pedal_down;
        let grace = self.delay_samples(self.params.legato_grace_s);
        // The key this one is played over: the top held key, or one released inside the grace.
        let over = match self.top() {
            Some(h) => h.sounding.then_some((h, None)),
            None => recent
                .filter(|r| r.held.sounding && now.saturating_sub(r.off_at) <= grace)
                .map(|r| (r.held, Some(r))),
        };
        let decision = over.and_then(|(h, r)| {
            let iv = note - self.note(h.key);
            // A repeated pitch is a new pluck.
            (iv != 0).then(|| {
                let age = self.seconds_since(now, h.on_at);
                (
                    h,
                    r,
                    choose(&self.params, h.string, note, iv, vs, age, force),
                )
            })
        });
        match decision {
            Some((h, r, Legato::Slide(t) | Legato::Jump(t))) => {
                let s = h.string;
                // `choose` only slides inside the window.
                let semis = in_window(s, note).unwrap_or_default();
                // The finger moves: a pluck still pending for the note it leaves plays first.
                self.queue.promote(h.gen_, now);
                if r.is_some_and(|r| r.damped) {
                    // Caught inside the grace: the finger presses again as it slides.
                    self.damp(now, s, 0.0, CATCH_S);
                    self.live[s as usize] = true;
                }
                self.legato_to(now, s, semis, travel_for(t), key);
                self.push_held(Held {
                    key,
                    string: s,
                    on_at: now,
                    gen_: h.gen_,
                    sounding: true,
                });
            }
            Some((h, r, d)) => {
                // A held key (not one inside the grace) on a string the new note leaves, at a
                // double-stop interval: that string rings on.
                let layer = self.params.layer_double_stops
                    && r.is_none()
                    && h.string == self.cur
                    && pluck_string(note).0 != h.string
                    && layers(note - self.note(h.key));
                self.pluck_note(now, key, vel, note, d != Legato::NewNote, layer)
            }
            None => self.pluck_note(now, key, vel, note, true, false),
        }
    }

    /// A plucked note on its home string. `ghost_ok`: a soft one may be a ghost note.
    /// `layer`: the string it leaves keeps ringing.
    fn pluck_note(&mut self, now: u64, key: u8, vel: f32, note: i32, ghost_ok: bool, layer: bool) {
        let (s, semis) = pluck_string(note);
        self.move_to_string(now, s, layer);
        let pressure = if ghost_ok {
            self.pluck_pressure(vel)
        } else {
            1.0
        };
        self.stop_for_pluck(now, s, semis, pressure, key);
        self.ringing[s as usize] = Some(key);
        self.queue.cancel_plucks();
        let gen_ = self.next_generation();
        let due = now + self.delay_samples(self.params.pluck_delay_s);
        let (vel, pos) = self.humanized(vel);
        let g = Gesture::Pluck {
            string: s,
            force: self.pluck_force(vel),
            pos,
            angle: self.params.pluck_angle,
            load_s: self.params.pluck_load_s,
        };
        self.queue.push(due, gen_, g);
        self.push_held(Held {
            key,
            string: s,
            on_at: now,
            gen_,
            sounding: true,
        });
    }

    fn note_off(&mut self, now: u64, key: u8, release_vel: f32) {
        let Some(top) = self.top() else { return };
        let was_top = top.key == key;
        let Some(idx) = self.held[..self.n_held].iter().position(|h| h.key == key) else {
            return;
        };
        let gone = self.held[idx];
        self.remove_held(key);
        if !was_top {
            // A double stop's lower key: its string, still ringing with its note beside the
            // sounding one, gets the note-off damping.
            let hs = gone.string;
            if hs != self.cur && self.live[hs as usize] && self.ringing[hs as usize] == Some(key) {
                let t = self.lift_for(release_vel);
                self.damp(now, hs, 1.0, t);
            }
            // A key under the sounding one: lift its finger if it is still down behind the
            // sounding finger (on its own string; this never changes what sounds).
            if let Some((s, f)) = self.owned_slot(key)
                && self.sounding_slot(s) != Some(f)
            {
                self.release(now, s, f);
            }
            self.disown(key);
            return;
        }
        // The sounding note's key is up: its pluck, if still pending, plays now and not later.
        self.queue.promote(top.gen_, now);
        if let Some(back) = self.top() {
            let s = self.cur;
            let note = self.note(back.key);
            if back.sounding
                && back.string != s
                && self.live[back.string as usize]
                && self.ringing[back.string as usize] == Some(back.key)
            {
                // A double stop: the key below still rings on its own string. The released
                // note gets the note-off damping and the line is back on that string.
                let t = self.lift_for(release_vel);
                self.damp(now, s, 1.0, t);
                self.cur = back.string;
                self.disown(key);
                return;
            }
            match in_window(s, note).filter(|_| top.sounding && back.sounding) {
                Some(semis) => {
                    // The finger slides back to the key still held, over the return time.
                    let from_above = self.note(top.key) > note;
                    let t = return_time(release_vel * MIDI_VEL_MAX, from_above);
                    self.legato_to(now, s, semis, travel_for(t), back.key);
                    let h = &mut self.held[self.n_held - 1];
                    h.gen_ = top.gen_;
                    h.string = s;
                }
                None => {
                    // Not on the sounding string: the released note rings on while keys are
                    // held, and none of them comes back.
                    for h in self.held[..self.n_held].iter_mut() {
                        h.sounding = false;
                    }
                }
            }
            self.disown(key);
            return;
        }
        if self.params.pedal_mode == PedalMode::LetRing && self.pedal_down {
            self.sustained = true;
        } else {
            let t = self.lift_for(release_vel);
            self.damp(now, self.cur, 1.0, t);
            self.damping = true;
        }
        self.recent = top.sounding.then_some(Recent {
            held: Held {
                string: self.cur,
                ..top
            },
            off_at: now,
            damped: !self.sustained,
        });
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
                    if let Some(r) = self.recent.as_mut() {
                        r.damped = false;
                    }
                } else if !down && self.sustained {
                    self.sustained = false;
                    if self.n_held == 0 {
                        let t = self.lift_for(0.5);
                        self.damp(now, self.cur, 1.0, t);
                        self.damping = true;
                        if let Some(r) = self.recent.as_mut() {
                            r.damped = true;
                        }
                    }
                }
            }
            120 => {
                self.n_held = 0;
                self.recent = None;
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
                self.recent = None;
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

    const RATE: f64 = 48_000.0;

    fn ms(t: u64) -> u64 {
        t * 48
    }

    fn interp() -> Interpreter {
        let mut i = Interpreter::default();
        i.prepare(RATE);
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

    /// Normalised velocity for a MIDI velocity.
    fn v(midi: u8) -> f32 {
        midi as f32 / MIDI_VEL_MAX
    }

    fn interp_with(p: InterpParams) -> Interpreter {
        let mut i = Interpreter::new(p);
        i.prepare(RATE);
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

    fn at(g: &[(u64, Gesture)], t: u64) -> Vec<Gesture> {
        g.iter().filter(|x| x.0 == t).map(|x| x.1).collect()
    }

    fn delay() -> u64 {
        (InterpParams::default().pluck_delay_s as f64 * RATE).round() as u64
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
    /// was last plucked, and its sounding note.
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
                    ..
                } => {
                    self.fingers[string as usize][finger as usize] = match target {
                        FingerTarget::Released => None,
                        FingerTarget::Contact { semis, pressure } => Some((semis, pressure)),
                    };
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

        /// Sounding MIDI note of the last plucked string.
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

    /// The one legato move at `t`: (string, semis, travel_s), or panic.
    fn slide_at(g: &[(u64, Gesture)], t: u64) -> (u8, f32, f32) {
        let a = at(g, t);
        let moves: Vec<_> = a
            .iter()
            .filter_map(|g| match *g {
                Gesture::Finger {
                    string,
                    target: FingerTarget::Contact { semis, .. },
                    travel_s,
                    impulse,
                    ..
                } if travel_s > 0.0 => {
                    assert_eq!(impulse, [0.0; 2]);
                    Some((string, semis, travel_s))
                }
                _ => None,
            })
            .collect();
        assert_eq!(moves.len(), 1, "{a:?}");
        assert!(
            !a.iter().any(|g| matches!(g, Gesture::Pluck { .. })),
            "{a:?}"
        );
        moves[0]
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

    /// SWAM's home strings, in written pitch: 40..49 E, 50..54 A, 55..59 D, 60 and up G.
    #[test]
    fn string_choice_table() {
        // (written key, string, stop)
        let table: [(u8, u8, f32); 14] = [
            (32, 0, 0.0), // below E1: the open E string
            (40, 0, 0.0),
            (45, 0, 5.0),
            (49, 0, 9.0),
            (50, 1, 5.0),
            (54, 1, 9.0),
            (55, 2, 5.0),
            (59, 2, 9.0),
            (60, 3, 5.0),
            (64, 3, 9.0),
            (67, 3, 12.0),
            (72, 3, 17.0),
            (79, 3, 24.0),
            (90, 3, 35.0),
        ];
        for (key, s, semis) in table {
            assert_eq!(pluck_string(key as i32 - 12), (s, semis), "key {key}");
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

    /// Every class of SWAM's pair rule and every boundary of it, through [`choose`].
    #[test]
    fn decision_rule_table() {
        use Legato::*;
        let p = InterpParams::default();
        // (held written, second written, vs, held age s, force legato, expected class)
        // Classes: 'S' slide, 'J' jump, 'P' pluck, 'N' new note on another string.
        let table: &[(i32, i32, f32, f32, bool, char)] = &[
            // Velocity line, 51 / 52, on every string.
            (52, 54, 1.0, 1.0, false, 'S'),
            (52, 54, 51.0, 1.0, false, 'S'),
            (52, 54, 52.0, 1.0, false, 'P'),
            (52, 50, 51.0, 1.0, false, 'S'),
            (52, 50, 52.0, 1.0, false, 'P'),
            (45, 47, 51.0, 1.0, false, 'S'),
            (45, 47, 52.0, 1.0, false, 'P'),
            (57, 59, 51.0, 1.0, false, 'S'),
            (57, 59, 52.0, 1.0, false, 'P'),
            (62, 64, 51.0, 1.0, false, 'S'),
            (62, 64, 52.0, 1.0, false, 'P'),
            // Narrow intervals never jump.
            (52, 56, 45.0, 1.0, false, 'S'),
            (52, 48 + 1, 45.0, 1.0, false, 'S'),
            // Wide in-window intervals: slide up to vs 24, jump 25..51, pluck from 52.
            (45, 50, 24.0, 1.0, false, 'S'),
            (45, 50, 25.0, 1.0, false, 'J'),
            (45, 50, 51.0, 1.0, false, 'J'),
            (45, 50, 52.0, 1.0, false, 'P'),
            (45, 40, 25.0, 1.0, false, 'J'),
            (62, 74, 10.0, 1.0, false, 'S'),
            (62, 74, 30.0, 1.0, false, 'J'),
            // Window edges. E 40..51.
            (45, 40, 10.0, 1.0, false, 'S'),
            (45, 39, 10.0, 1.0, false, 'N'),
            (45, 51, 10.0, 1.0, false, 'S'),
            (45, 52, 10.0, 1.0, false, 'N'),
            // A 49..56.
            (52, 49, 10.0, 1.0, false, 'S'),
            (52, 48, 10.0, 1.0, false, 'N'),
            (52, 56, 10.0, 1.0, false, 'S'),
            (52, 57, 10.0, 1.0, false, 'N'),
            // D 54..61.
            (57, 54, 10.0, 1.0, false, 'S'),
            (57, 53, 10.0, 1.0, false, 'N'),
            (57, 61, 10.0, 1.0, false, 'S'),
            (57, 62, 10.0, 1.0, false, 'N'),
            // G 59..78.
            (62, 59, 10.0, 1.0, false, 'S'),
            (62, 58, 10.0, 1.0, false, 'N'),
            (62, 78, 10.0, 1.0, false, 'S'),
            (62, 79, 10.0, 1.0, false, 'N'),
            // Out of the window and firm: an ordinary pluck.
            (52, 59, 51.0, 1.0, false, 'N'),
            (52, 59, 52.0, 1.0, false, 'P'),
            // A held note younger than 40 ms: a new pluck.
            (52, 54, 10.0, 0.039, false, 'P'),
            (52, 54, 10.0, 0.040, false, 'S'),
            (52, 59, 10.0, 0.039, false, 'P'),
            // Old held notes still slide (no age limit).
            (52, 54, 10.0, 4.0, false, 'S'),
            // Force legato: velocity ignored, the window is not.
            (52, 54, 127.0, 1.0, true, 'S'),
            (45, 50, 100.0, 1.0, true, 'S'),
            (52, 59, 127.0, 1.0, true, 'N'),
        ];
        for &(h, s, vs, age, force, want) in table {
            let (hs, _) = pluck_string(h - 12);
            let got = choose(&p, hs, s - 12, s - h, vs, age, force);
            let class = match got {
                Slide(t) => {
                    assert!((t - slide_time(s - h, vs, p.slide_scale)).abs() < 1e-6);
                    'S'
                }
                Jump(t) => {
                    assert_eq!(t, JUMP_S);
                    'J'
                }
                Pluck => 'P',
                NewNote => 'N',
            };
            assert_eq!(
                class, want,
                "held {h} second {s} vs {vs} age {age} force {force}"
            );
        }
        // The legato limit is a parameter: 0 = never legato.
        let never = InterpParams {
            legato_max_vel: 0.0,
            ..p
        };
        assert_eq!(choose(&never, 1, 42, 2, 1.0, 1.0, false), Pluck);
    }

    /// Which string changes leave the held string ringing (SWAM's L against R).
    #[test]
    fn layer_interval_table() {
        let ring: &[i32] = &[
            5, 7, 10, 12, 14, 15, 19, 26, -5, -7, -10, -11, -12, -14, -26,
        ];
        let damp: &[i32] = &[1, 2, 3, 4, 6, 8, 9, 11, 13, -1, -2, -3, -4, -6, -8, -9, -13];
        for &iv in ring {
            assert!(layers(iv), "{iv} should ring");
        }
        for &iv in damp {
            assert!(!layers(iv), "{iv} should damp");
        }
    }

    fn damps_of(g: &[(u64, Gesture)], t: u64) -> Vec<(u8, f32)> {
        at(g, t)
            .iter()
            .filter_map(|g| match *g {
                Gesture::Damp { string, amount, .. } => Some((string, amount)),
                _ => None,
            })
            .collect()
    }

    /// A double stop: the held string rings on under a note plucked on another string, and
    /// each string is damped when its own key goes up, in either order.
    #[test]
    fn double_stop_keeps_the_held_string() {
        // 52 (A string) held, 57 (+5, D string) soft and firm on top.
        for second_vel in [0.05, 0.9] {
            let mut i = interp();
            let ev = [
                (0, on(52, 0.8)),
                (ms(500), on(57, second_vel)),
                (ms(800), off(52, 0.5)),
                (ms(1000), off(57, 0.5)),
            ];
            let g = run(&mut i, &ev, ms(1100));
            assert!(damps_of(&g, ms(500)).iter().all(|d| d.0 != 1), "{g:?}");
            assert_eq!(plucks(&g).len(), 2);
            assert_eq!(damps_of(&g, ms(800)), vec![(1, 1.0)], "{g:?}");
            assert_eq!(damps_of(&g, ms(1000)), vec![(2, 1.0)], "{g:?}");
        }
        // The reverse: the upper key goes up first, the line is back on the held string.
        let mut i = interp();
        let ev = [
            (0, on(52, 0.8)),
            (ms(500), on(45, 0.9)), // -7, E string
            (ms(800), off(45, 0.5)),
            (ms(1000), off(52, 0.5)),
        ];
        let g = run(&mut i, &ev, ms(1100));
        assert!(damps_of(&g, ms(500)).iter().all(|d| d.0 != 1), "{g:?}");
        assert_eq!(damps_of(&g, ms(800)), vec![(0, 1.0)], "{g:?}");
        assert_eq!(damps_of(&g, ms(1000)), vec![(1, 1.0)], "{g:?}");
        assert_eq!(i.sounding_string(), 1);
        // Other intervals (here +6) damp the held string at once, as before.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(52, 0.8)), (ms(500), on(58, 0.9))], ms(600));
        assert_eq!(damps_of(&g, ms(500))[0].0, 1, "{g:?}");
        // And so does every interval with the layering off.
        let mut i = interp_with(InterpParams {
            layer_double_stops: false,
            ..InterpParams::default()
        });
        let g = run(&mut i, &[(0, on(52, 0.8)), (ms(500), on(57, 0.9))], ms(600));
        assert_eq!(damps_of(&g, ms(500))[0].0, 1, "{g:?}");
        // A key released inside the legato grace is already damped: no layering.
        let mut i = interp();
        let ev = [
            (0, on(52, 0.8)),
            (ms(500), off(52, 0.5)),
            (ms(502), on(57, 0.9)),
        ];
        let g = run(&mut i, &ev, ms(600));
        assert_eq!(damps_of(&g, ms(500)), vec![(1, 1.0)], "{g:?}");
        assert!(
            damps_of(&g, ms(502)).iter().all(|d| d.0 != 1 || d.1 == 0.0),
            "{g:?}"
        );
    }

    #[test]
    fn slide_time_law() {
        // Interval 2 up reproduces the measured row, flat outside it.
        for (vs, t) in SLIDE_T2 {
            assert!((slide_time_raw(2, vs) - t).abs() < 1e-5, "vs {vs}");
        }
        assert!((slide_time_raw(2, 0.5) - 0.534).abs() < 1e-6);
        assert!((slide_time_raw(2, 100.0) - 0.047).abs() < 1e-6);
        // Interpolated in log velocity: half-way between 10 and 20 in log is about 14.1.
        let mid = slide_time_raw(2, 200f32.sqrt());
        assert!((mid - (0.228 + 0.113) / 2.0).abs() < 1e-4, "{mid}");
        // Interval factors, beyond 8 growing by 0.05 per semitone.
        for (n, g) in SLIDE_INTERVAL_FACTOR.iter().enumerate() {
            let iv = n as i32 + 1;
            assert!(
                (slide_time_raw(iv, 10.0) - 0.228 * g).abs() < 1e-5,
                "iv {iv}"
            );
        }
        assert!((slide_time_raw(12, 10.0) - 0.228 * (1.76 + 4.0 * 0.05)).abs() < 1e-5);
        // Down is 0.93 of up.
        for iv in 1..=12 {
            let up = slide_time_raw(iv, 5.0);
            assert!((slide_time_raw(-iv, 5.0) - up * SLIDE_DOWN_FACTOR).abs() < 1e-6);
        }
        // Softer = longer, wider = longer.
        for vs in 1..60 {
            assert!(slide_time_raw(3, vs as f32) >= slide_time_raw(3, vs as f32 + 1.0));
        }
        for iv in 1..20 {
            assert!(slide_time_raw(iv + 1, 7.0) > slide_time_raw(iv, 7.0));
        }
        // The floor and the scale.
        assert_eq!(slide_time(1, 45.0, 1.0), SLIDE_FLOOR_S);
        assert!((slide_time(2, 5.0, 2.0) - 0.694).abs() < 1e-5);
        assert_eq!(slide_time(2, 45.0, 0.25), SLIDE_FLOOR_S);
        // Measured cells of the table in docs/swam-measurements.md, within 25 percent.
        for (iv, vs, t) in [
            (1, 1.0, 0.334),
            (1, 20.0, 0.078),
            (3, 5.0, 0.428),
            (4, 10.0, 0.306),
            (-1, 10.0, 0.119),
            (-2, 5.0, 0.316),
            (-3, 20.0, 0.134),
        ] {
            let got = slide_time(iv, vs, 1.0);
            assert!(
                (got / t - 1.0).abs() < 0.25,
                "iv {iv} vs {vs}: {got} vs {t}"
            );
        }
    }

    #[test]
    fn return_time_law() {
        assert!((return_time(64.0, true) - 0.046).abs() < 1e-6);
        assert!((return_time(64.0, false) - 0.013).abs() < 1e-6);
        assert!((return_time(20.0, true) - 0.112).abs() < 1e-6);
        assert!((return_time(20.0, false) - 0.116).abs() < 1e-6);
        assert!((return_time(127.0, true) - 0.115).abs() < 1e-6);
        assert!((return_time(127.0, false) - 0.012).abs() < 1e-6);
        assert!((return_time(0.0, true) - 0.5).abs() < 1e-6);
        // Linear in between.
        let m = return_time(42.0, true);
        assert!((m - (0.112 + 0.046) / 2.0).abs() < 1e-5, "{m}");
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
                    string: 1,
                    finger: 0,
                    target: FingerTarget::Contact {
                        semis: 7.0,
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
                assert_eq!(string, 1);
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
    fn keys_below_e1_are_ignored() {
        // SWAM is silent for keys below E1 and they do not count as held: no gesture, a held
        // note under them is untouched, and a note after one is decided as with nothing held.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(39, 0.8)), (500, off(39, 0.5))], 1000);
        assert!(g.is_empty(), "{g:?}");
        assert_eq!(i.held_count(), 0);
        let mut i = interp();
        let ev = [
            (0, on(43, 0.8)),
            (ms(500), on(36, 0.9)),
            (ms(600), off(36, 0.5)),
        ];
        let g = run(&mut i, &ev, ms(700));
        assert!(g.iter().all(|(t, _)| *t < ms(500)), "{g:?}");
        let mut i = interp();
        let ev = [(0, on(39, 0.3)), (ms(500), on(43, 0.02))];
        let g = run(&mut i, &ev, ms(600));
        assert_eq!(
            plucks(&g).len(),
            1,
            "a plain pluck, no slide from the ignored key: {g:?}"
        );
        // The open E itself still plays.
        let mut i = interp();
        let g = run(&mut i, &[(0, on(40, 0.8))], 500);
        assert!(
            matches!(g[..], [(_, Gesture::Pluck { string: 0, .. })]),
            "{g:?}"
        );
    }

    /// A plucked note on another string damps the one that was sounding (monophonic), with
    /// the string-change damping, and a string that was damped is undamped before it plays.
    #[test]
    fn new_string_damps_the_previous_one() {
        let p = InterpParams::default();
        let mut i = interp();
        let ev = [
            (0, on(40, 0.8)),     // E1: string 0 open
            (2000, off(40, 0.5)), // damps string 0
            (4000, on(52, 0.8)),  // E2: string 1
            (6000, on(48, 0.8)),  // C2: string 0 again (52 still held, too firm for legato)
        ];
        let g = run(&mut i, &ev, 8000);
        assert!(
            matches!(at(&g, 2000)[..], [Gesture::Damp { string: 0, amount, .. }] if amount == 1.0)
        );
        // String 0 is already damped: nothing more for it at 4000.
        assert!(
            at(&g, 4000).iter().all(|g| g.string() == 1),
            "{:?}",
            at(&g, 4000)
        );
        let a = at(&g, 6000);
        assert!(
            matches!(a[0], Gesture::Damp { string: 1, amount, time_s }
                if amount == p.string_change_damp && time_s == p.string_change_s),
            "{a:?}"
        );
        assert!(
            matches!(a[1], Gesture::Damp { string: 0, amount, .. } if amount == 0.0),
            "{a:?}"
        );
        assert_eq!(model_of(&g).note(), 36.0);
        assert_eq!(model_of(&g).string, 0);
        // The string-change damping is a parameter, above 1 allowed.
        let mut i = interp_with(InterpParams {
            string_change_damp: 3.0,
            string_change_s: 0.01,
            ..p
        });
        let g = run(&mut i, &[(0, on(52, 0.8)), (4000, on(60, 0.8))], 5000);
        assert!(
            matches!(at(&g, 4000)[0], Gesture::Damp { string: 1, amount, time_s } if amount == 3.0 && time_s == 0.01)
        );
    }

    /// A soft key over a held one slides the sounding finger, with no pluck, over the slide
    /// time law; softer = longer.
    #[test]
    fn soft_note_over_held_key_slides() {
        let p = InterpParams::default();
        let slide = |key: u8, vs: u8| {
            let mut i = interp();
            let g = run(
                &mut i,
                &[(0, on(52, 0.8)), (ms(500), on(key, v(vs)))],
                ms(600),
            );
            assert_eq!(plucks(&g).len(), 1, "{g:?}");
            let (s, semis, travel) = slide_at(&g, ms(500));
            assert_eq!(s, 1);
            assert_eq!(semis, (key - 45) as f32);
            let iv = key as i32 - 52;
            let want = travel_for(slide_time(iv, vs as f32, p.slide_scale));
            assert!((travel - want).abs() < 1e-6, "{travel} vs {want}");
            travel
        };
        assert!(slide(54, 2) > slide(54, 10));
        assert!(slide(54, 10) > slide(54, 40));
        assert!(slide(56, 10) > slide(53, 10));
        assert!(slide(50, 10) < slide(54, 10)); // down is faster
        // A jump is the same motion, fast.
        let mut i = interp();
        let g = run(
            &mut i,
            &[(0, on(45, 0.8)), (ms(500), on(50, v(40)))],
            ms(600),
        );
        let (s, semis, travel) = slide_at(&g, ms(500));
        assert_eq!((s, semis), (0, 10.0));
        assert!((travel - travel_for(JUMP_S)).abs() < 1e-6);
        // Firm: a new pluck.
        let mut i = interp();
        let g = run(
            &mut i,
            &[(0, on(52, 0.8)), (ms(500), on(54, v(52)))],
            ms(600),
        );
        assert_eq!(plucks(&g).len(), 2);
        assert_eq!(model_of(&g).note(), 42.0);
    }

    /// A slide stays on the string the held note is on, inside that string's window, even
    /// where a plucked note would go on another string; outside it the key is a new note on
    /// its home string at its own velocity, never a ghost note (it used to be one).
    #[test]
    fn slides_stay_on_the_held_string_and_soft_new_notes_are_not_ghosts() {
        // B1 (E string), then a soft D#2 (written 51; plucked, it would be on the A string).
        let mut i = interp();
        let g = run(
            &mut i,
            &[(0, on(47, 0.8)), (ms(500), on(51, v(10)))],
            ms(600),
        );
        assert_eq!(plucks(&g).len(), 1);
        assert!(at(&g, ms(500)).iter().all(|x| x.string() == 0));
        let m = model_of(&g);
        assert_eq!((m.string, m.note()), (0, 39.0));
        // Beyond the window (+6, not a double-stop interval): a pluck on the home string,
        // fully stopped, at its own force, also with ghost notes on.
        for vs in [1u8, 5, 10, 30, 51] {
            let mut i = interp_with(InterpParams {
                ghost_vel: 0.12,
                ..InterpParams::default()
            });
            let g = run(
                &mut i,
                &[(0, on(46, 0.8)), (ms(500), on(52, v(vs)))],
                ms(600),
            );
            assert_eq!(plucks(&g).len(), 2, "{g:?}");
            let m = model_of(&g);
            assert_eq!((m.string, m.note()), (1, 40.0));
            assert_eq!(m.pressure(), 1.0, "vs {vs}");
            let force = g.iter().rev().find_map(|x| match x.1 {
                Gesture::Pluck { force, .. } => Some(force),
                _ => None,
            });
            let p = InterpParams::default();
            let want = v(vs).powf(p.velocity_curve).max(p.min_force);
            assert!((force.unwrap() - want).abs() < 1e-6);
            // The held note's string stops.
            assert!(
                at(&g, ms(500))
                    .iter()
                    .any(|g| matches!(g, Gesture::Damp { string: 0, .. }))
            );
        }
    }

    /// Each pair of a chain is decided on its own: soft notes slide with their own time, a
    /// firm note plucks, the next soft note slides again, a leap off the string is new.
    #[test]
    fn chains_decide_each_pair() {
        let p = InterpParams::default();
        let ev = [
            (0, on(52, 0.8)),
            (ms(350), on(53, v(19))),
            (ms(500), off(52, 0.5)),
            (ms(700), on(54, v(90))),
            (ms(850), off(53, 0.5)),
            (ms(1050), on(56, v(19))),
            (ms(1200), off(54, 0.5)),
            (ms(1400), on(64, v(19))),
            (ms(1550), off(56, 0.5)),
        ];
        let mut i = interp();
        let g = run(&mut i, &ev, ms(1600));
        assert_eq!(plucks(&g), [delay(), ms(700) + delay(), ms(1400) + delay()]);
        let (s, semis, t) = slide_at(&g, ms(350));
        assert_eq!((s, semis), (1, 8.0));
        assert!((t - travel_for(slide_time(1, 19.0, p.slide_scale))).abs() < 1e-6);
        let (s, semis, t) = slide_at(&g, ms(1050));
        assert_eq!((s, semis), (1, 11.0));
        assert!((t - travel_for(slide_time(2, 19.0, p.slide_scale))).abs() < 1e-6);
        // Releasing the key under the top changes nothing that sounds.
        for t in [ms(500), ms(850), ms(1200), ms(1550)] {
            assert!(at(&g, t).iter().all(|g| !is_damp(g)), "{:?}", at(&g, t));
        }
        let m = model_of(&g);
        assert_eq!((m.string, m.note()), (3, 52.0));
        assert_eq!(i.dropped(), 0);
    }

    /// The second key's release with the held key still down slides back over the return
    /// time, from where the finger is (no pluck, no impulse), at the release velocity.
    #[test]
    fn release_returns_to_the_held_key() {
        for (second, rv, from_above) in [
            (54u8, 64u8, true),
            (54, 20, true),
            (54, 127, true),
            (50, 64, false),
            (50, 127, false),
            (50, 1, false),
        ] {
            for vs in [10u8, 40, 100] {
                let mut i = interp();
                let ev = [
                    (0, on(52, 0.8)),
                    (ms(500), on(second, v(vs))),
                    (ms(1000), off(second, v(rv))),
                ];
                let g = run(&mut i, &ev, ms(1100));
                let (s, semis, t) = slide_at(&g, ms(1000));
                assert_eq!((s, semis), (1, 7.0));
                let want = travel_for(return_time(rv as f32, from_above));
                assert!((t - want).abs() < 1e-6, "{second} rv {rv}: {t} vs {want}");
                assert_eq!(model_of(&g).note(), 40.0);
                assert_eq!(plucks(&g).len(), if vs > 51 { 2 } else { 1 });
            }
        }
        // The pedal does not change it.
        let mut i = interp();
        let ev = [
            (0, cc(64, 1.0)),
            (10, on(52, 0.8)),
            (ms(500), on(54, v(10))),
            (ms(1000), off(54, 0.5)),
        ];
        let g = run(&mut i, &ev, ms(1100));
        let (_, semis, t) = slide_at(&g, ms(1000));
        assert_eq!(semis, 7.0);
        assert!((t - travel_for(return_time(63.5, true))).abs() < 1e-6);
    }

    /// A second note on another string, released while the held key is down, rings on; the
    /// held key does not come back, a note over it is decided as with nothing held, and its
    /// release ends the ringing note.
    #[test]
    fn released_note_on_another_string_rings_on() {
        let mut i = interp();
        let ev = [
            (0, on(52, 0.8)),
            (ms(500), on(58, v(100))),
            (ms(1000), off(58, 0.5)),
            (ms(1500), off(52, 0.5)),
        ];
        let g = run(&mut i, &ev, ms(1600));
        assert!(at(&g, ms(1000)).is_empty(), "{:?}", at(&g, ms(1000)));
        assert!(matches!(
            at(&g, ms(1500))[..],
            [Gesture::Damp { string: 2, .. }]
        ));
        assert_eq!(model_of(&g).note(), 46.0);
        // A soft note over the silent held key: a pluck.
        let mut i = interp();
        let ev = [
            (0, on(52, 0.8)),
            (ms(500), on(58, v(100))),
            (ms(1000), off(58, 0.5)),
            (ms(1500), on(54, v(30))),
        ];
        let g = run(&mut i, &ev, ms(1600));
        assert_eq!(plucks(&g).len(), 3);
        assert_eq!(model_of(&g).note(), 42.0);
    }

    /// A key released at most `legato_grace_s` before the next key-down still counts as
    /// held (the damping it started is cancelled); later, the next key plucks.
    #[test]
    fn legato_grace_after_key_up() {
        for (gap_ms, slides) in [(0u64, true), (5, true), (6, true), (7, false), (20, false)] {
            let mut i = interp();
            let t = ms(500);
            let ev = [
                (0, on(52, 0.8)),
                (t, off(52, 0.5)),
                (t + ms(gap_ms), on(54, v(20))),
            ];
            let g = run(&mut i, &ev, ms(700));
            assert_eq!(plucks(&g).len(), if slides { 1 } else { 2 }, "gap {gap_ms}");
            if slides {
                slide_at(&g, t + ms(gap_ms));
                if gap_ms > 0 {
                    assert!(
                        matches!(at(&g, t + ms(gap_ms))[0], Gesture::Damp { string: 1, amount, time_s } if amount == 0.0 && time_s == CATCH_S)
                    );
                }
            }
            assert_eq!(model_of(&g).note(), 42.0);
        }
        // Under the pedal no damping was sent, so none is cancelled; the grace is the same.
        let mut i = interp();
        let ev = [
            (0, cc(64, 1.0)),
            (10, on(52, 0.8)),
            (ms(500), off(52, 0.5)),
            (ms(505), on(54, v(20))),
        ];
        let g = run(&mut i, &ev, ms(700));
        assert!(at(&g, ms(500)).is_empty());
        assert_eq!(at(&g, ms(505)).len(), 1);
        slide_at(&g, ms(505));
    }

    /// A held key younger than `near_simult_s` does not slide: the next key plucks.
    #[test]
    fn young_held_note_plucks() {
        for (age_ms, slides) in [(5u64, false), (39, false), (40, true), (60, true)] {
            let mut i = interp();
            let g = run(
                &mut i,
                &[(0, on(52, 0.8)), (ms(age_ms), on(54, v(10)))],
                ms(200),
            );
            assert_eq!(plucks(&g).len(), if slides { 1 } else { 2 }, "age {age_ms}");
            assert_eq!(model_of(&g).note(), 42.0);
        }
    }

    /// A key only moves or lifts its own fingers, on its own string.
    #[test]
    fn key_ownership_across_strings() {
        // Key 45 (A1) on the E string; key 53 (F2, firm; +8 is not a double stop) plucked on
        // the A string.
        let base = [(0u64, on(45, 0.8)), (2000, on(53, 0.9))];
        // Releasing the lower key: nothing that sounds changes.
        let mut i = interp();
        let mut ev = base.to_vec();
        ev.push((4000, off(45, 0.5)));
        let g = run(&mut i, &ev, 6000);
        assert!(at(&g, 4000).iter().all(|g| g.string() == 0 && !is_damp(g)));
        assert_eq!(model_of(&g).note(), 41.0);
        // Then releasing the top key damps only its own string.
        let mut ev = ev.clone();
        ev.push((5000, off(53, 0.5)));
        let mut i = interp();
        let g = run(&mut i, &ev, 6000);
        assert!(matches!(
            at(&g, 5000)[..],
            [Gesture::Damp { string: 1, .. }]
        ));
        // Releasing the top key first: A1 is outside the A string's window, so F2 rings on.
        let mut ev = base.to_vec();
        ev.push((4000, off(53, 0.5)));
        let mut i = interp();
        let g = run(&mut i, &ev, 6000);
        assert!(at(&g, 4000).is_empty(), "{:?}", at(&g, 4000));
        let m = model_of(&g);
        assert_eq!((m.string, m.note()), (1, 41.0));
        // Then releasing A1 damps the A string, which is the one sounding.
        let mut ev = ev.clone();
        ev.push((5000, off(45, 0.5)));
        let mut i = interp();
        let g = run(&mut i, &ev, 6000);
        assert!(matches!(
            at(&g, 5000)[..],
            [Gesture::Damp { string: 1, .. }]
        ));
    }

    /// After every event the sounding pitch is the newest key after a note-on; after the top
    /// key's release it is the key now on top or what was sounding; otherwise unchanged.
    #[test]
    fn sounding_pitch_follows_the_keys() {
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
            let mut m = Model::default();
            let mut t = 0u64;
            let mut hist: Vec<String> = Vec::new();
            for _ in 0..30 {
                t += 300 + next() % 4000;
                let key = 40 + (next() % 40) as u8;
                let before = m.note();
                let (ev, top_off) = if next() % 3 == 0 && !held.is_empty() {
                    let k = held[(next() % held.len() as u64) as usize];
                    let was_top = held.last() == Some(&k);
                    held.retain(|&h| h != k);
                    (off(k, (next() % 128) as f32 / 127.0), was_top)
                } else {
                    held.retain(|&h| h != key);
                    held.push(key);
                    (on(key, (next() % 127 + 1) as f32 / 127.0), false)
                };
                let gs: Vec<Gesture> = run_from(&mut i, t, ev).into_iter().map(|x| x.1).collect();
                for g in &gs {
                    m.apply(g);
                }
                hist.push(format!("{ev:?} -> {gs:?}"));
                // The line's string: after a double stop's upper key goes up the line is back
                // on the held string without a new pluck.
                m.string = i.sounding_string();
                let after = m.note();
                match ev {
                    MidiEvent::NoteOn { key, .. } => {
                        assert_eq!(after, key as f32 - 12.0, "after {ev:?}, events {hist:#?}")
                    }
                    _ if top_off && !held.is_empty() => {
                        let back = *held.last().unwrap() as f32 - 12.0;
                        assert!(
                            after == back || after == before,
                            "after {ev:?}, held {held:?}: {after}, events {hist:#?}"
                        );
                    }
                    _ => assert_eq!(
                        after, before,
                        "after {ev:?}, held {held:?}, events {hist:#?}"
                    ),
                }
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
                matches!(g.last().unwrap(), (2000, Gesture::Damp { string: 1, amount, time_s }) if *amount == 1.0 && (*time_s - p.lift_s).abs() < 1e-6),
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
            matches!(g.last().unwrap(), (4000, Gesture::Damp { string: 1, amount, time_s }) if *amount == 1.0 && *time_s == InterpParams::default().lift_s)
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
            matches!(after[1], (t, Gesture::Damp { string: 0, amount, time_s }) if *t == ms(530) && *amount == 0.0 && *time_s == CATCH_S)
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
        let mut ev = vec![(0, cc(64, 1.0))];
        let keys = [45u8, 47, 50, 52];
        for (k, key) in keys.into_iter().enumerate() {
            let t = ms(100 + 500 * k as u64);
            ev.push((t, on(key, 0.63)));
            ev.push((t + ms(450), off(key, 0.5)));
        }
        let g = run(&mut i, &ev, ms(2500));
        assert_eq!(plucks(&g).len(), 4, "{g:?}");
        // 45 and 47 share the E string; 50 moves to the A string (damping E), 52 stays on A.
        let damps: Vec<_> = g.iter().filter(|(_, g)| is_damp(g)).collect();
        assert_eq!(damps.len(), 1, "{damps:?}");
        assert!(matches!(damps[0], (t, Gesture::Damp { string: 0, .. }) if *t == ms(1100)));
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
        let ev = [(0, cc(64, 1.0)), (10, on(52, 0.8)), (ms(500), on(54, 1.0))];
        let g = run(&mut i, &ev, ms(600));
        assert_eq!(at(&g, ms(500)).len(), 1);
        slide_at(&g, ms(500));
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
        let ghosts = InterpParams {
            ghost_vel: 0.12,
            ..InterpParams::default()
        };
        for key in [52u8, 40] {
            // Stopped, and open (a finger rests at the nut).
            let mut i = interp_with(ghosts);
            let g = run(&mut i, &[(0, on(key, 0.05))], 1000);
            let m = model_of(&g);
            assert!(m.pressure() < 0.5, "{g:?}");
            assert_eq!(m.note(), key as f32 - 12.0);
            assert!(matches!(g.last().unwrap().1, Gesture::Pluck { .. }));
            // Off by default, as SWAM: a soft key is an ordinary, fully stopped note.
            let mut i = interp();
            let g = run(&mut i, &[(0, on(key, 0.05))], 1000);
            assert_eq!(model_of(&g).pressure(), 1.0, "{g:?}");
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
    fn retargeted_or_returned_note_never_plucks_late() {
        let p = InterpParams {
            pluck_delay_s: 0.02,
            near_simult_s: 0.0,
            ..Default::default()
        };
        // Slide inside the pluck delay: the pluck comes first, at the old pitch.
        let mut i = interp_with(p);
        let g = run(&mut i, &[(0, on(52, 0.8)), (100, on(54, v(20)))], 5000);
        assert_eq!(g.len(), 3, "{g:?}");
        assert_eq!(model_of(&g[..1]).semis(1), 7.0);
        assert!(matches!(g[1], (100, Gesture::Pluck { .. })), "{g:?}");
        assert!(matches!(g[2], (100, Gesture::Finger { .. })));
        assert_eq!(model_of(&g).note(), 42.0);
        // Return inside the pluck delay.
        let mut i = interp_with(p);
        let ev = [(0, on(52, 0.8)), (2000, on(54, 0.9)), (2100, off(54, 0.5))];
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

    /// Velocity and position of `n` plucks of one note at MIDI velocity `vs`.
    fn human_plucks(humanize: f32, vs: f32, n: usize) -> Vec<(f32, f32)> {
        let mut it = Interpreter::new(InterpParams {
            humanize,
            velocity_curve: 1.0,
            ..Default::default()
        });
        it.prepare(48_000.0);
        (0..n)
            .map(|_| {
                let (vel, pos) = it.humanized(vs / MIDI_VEL_MAX);
                (vel * MIDI_VEL_MAX, pos)
            })
            .collect()
    }

    #[test]
    fn humanize_spreads_velocity_and_position_as_heard() {
        let sd = |x: &[f32]| {
            let m = x.iter().sum::<f32>() / x.len() as f32;
            (x.iter().map(|v| (v - m).powi(2)).sum::<f32>() / x.len() as f32).sqrt()
        };
        let p = InterpParams::default().pluck_pos;
        let off = human_plucks(0.0, 92.0, 50);
        assert!(off.iter().all(|&(v, x)| (v - 92.0).abs() < 1e-3 && x == p));
        for h in [0.5, 1.0] {
            let on = human_plucks(h, 90.0, 20_000);
            let v: Vec<f32> = on.iter().map(|a| a.0).collect();
            let x: Vec<f32> = on.iter().map(|a| (a.1 / p).ln()).collect();
            assert!((sd(&v) / (h * HUMAN_VEL) - 1.0).abs() < 0.05, "{}", sd(&v));
            assert!((sd(&x) / (h * HUMAN_POS) - 1.0).abs() < 0.05, "{}", sd(&x));
            assert!(v.iter().all(|&v| v >= HUMAN_VEL_MIN - 1e-3));
        }
        // A deliberately soft note keeps its velocity, not its position.
        let soft = human_plucks(2.0, 40.0, 200);
        assert!(soft.iter().all(|a| (a.0 - 40.0).abs() < 1e-3));
        assert!(soft.iter().any(|a| a.1 != p));
    }
}
