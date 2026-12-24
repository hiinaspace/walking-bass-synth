//! Walking Bass: thin CLAP wrapper around `dsp::Engine`. Parameters, sample-accurate event
//! translation and the MIDI logger; no DSP of its own.

use std::num::NonZeroU32;
use std::sync::Arc;

use dsp::{Engine, MidiEvent, Param};
use nice_plug::midi::{Channel, Key};
use nice_plug::prelude::*;

pub mod logger;
use logger::{Kind, MidiLogger, Record};

/// Engine sub-block: parameters are re-read at most this often.
const SUB_BLOCK: usize = 64;

#[derive(Enum, Debug, PartialEq, Eq, Clone, Copy)]
pub enum PedalModeParam {
    #[name = "Off"]
    Off,
    #[name = "Let ring"]
    LetRing,
    #[name = "Force legato"]
    ForceLegato,
}

#[derive(Enum, Debug, PartialEq, Eq, Clone, Copy)]
pub enum CoreParam {
    #[name = "Waveguide"]
    Waveguide,
    #[name = "Finite difference"]
    FiniteDifference,
    #[name = "String and body"]
    Coupled,
}

#[derive(Params)]
pub struct WalkingBassParams {
    #[id = "gain"]
    pub gain: FloatParam,
    #[id = "body"]
    pub body: FloatParam,
    #[id = "decay"]
    pub decay: FloatParam,
    #[id = "bright"]
    pub brightness: FloatParam,
    #[id = "pluckpos"]
    pub pluck_pos: FloatParam,
    /// Firmest MIDI velocity of a second key that slides (SWAM: 51).
    #[id = "legvel"]
    pub legato_vel: IntParam,
    /// Scales every slide time (1 = SWAM's).
    #[id = "slidescale"]
    pub slide_scale: FloatParam,
    #[id = "reldepth"]
    pub release_depth: FloatParam,
    #[id = "velcurve"]
    pub velocity_curve: FloatParam,
    #[id = "ghost"]
    pub ghost_vel: FloatParam,
    #[id = "cc11"]
    pub cc11_depth: FloatParam,
    #[id = "pedal"]
    pub pedal_mode: EnumParam<PedalModeParam>,
    #[id = "transpose"]
    pub transpose: IntParam,
    #[id = "logmidi"]
    pub log_midi: BoolParam,
    /// String model for all four strings.
    #[id = "core"]
    pub core: EnumParam<CoreParam>,
    /// Fingerboard interference (finite-difference model only).
    #[id = "fbi"]
    pub fbi: FloatParam,
    /// Fraction of the pluck toward the fingerboard (finite-difference model only).
    #[id = "pluckdir"]
    pub pluck_dir: FloatParam,
    /// Tension modulation amount (finite-difference model only).
    #[id = "tmod"]
    pub tmod: FloatParam,
    /// How much one pluck's finger differs from the next (string-and-body model only, and only
    /// while Humanize is on).
    #[id = "pluckvar"]
    pub pluck_var: FloatParam,
    /// The player's unevenness in velocity and pluck position. 0 = off: the same notes and
    /// parameters always give the same sound.
    #[id = "humanize"]
    pub humanize: FloatParam,
}

fn pedal_param(m: dsp::PedalMode) -> PedalModeParam {
    match m {
        dsp::PedalMode::Off => PedalModeParam::Off,
        dsp::PedalMode::LetRing => PedalModeParam::LetRing,
        dsp::PedalMode::ForceLegato => PedalModeParam::ForceLegato,
    }
}

fn percent(p: FloatParam) -> FloatParam {
    p.with_unit(" %")
        .with_value_to_string(formatters::v2s_f32_percentage(0))
        .with_string_to_value(formatters::s2v_f32_percentage())
}

/// A 0..1 control shown as a percentage, smoothed.
fn unit_percent(name: &str, default: f64) -> FloatParam {
    percent(
        FloatParam::new(
            name,
            default as f32,
            FloatRange::Linear { min: 0.0, max: 1.0 },
        )
        .with_smoother(SmoothingStyle::Linear(30.0)),
    )
}

fn seconds(name: &str, default: f32, min: f32, max: f32) -> FloatParam {
    FloatParam::new(
        name,
        default,
        FloatRange::Skewed {
            min,
            max,
            factor: FloatRange::skew_factor(-1.5),
        },
    )
    .with_smoother(SmoothingStyle::Logarithmic(50.0))
    .with_unit(" s")
    .with_value_to_string(formatters::v2s_f32_rounded(2))
}

impl Default for WalkingBassParams {
    fn default() -> Self {
        let ip = dsp::InterpParams::default();
        Self {
            gain: FloatParam::new(
                "Output gain",
                0.0,
                FloatRange::Linear {
                    min: -36.0,
                    max: 12.0,
                },
            )
            .with_smoother(SmoothingStyle::Linear(30.0))
            .with_step_size(0.1)
            .with_unit(" dB"),
            body: percent(
                FloatParam::new(
                    "Body amount",
                    dsp::engine::DEFAULT_BODY as f32,
                    FloatRange::Linear { min: 0.0, max: 1.0 },
                )
                .with_smoother(SmoothingStyle::Linear(30.0)),
            ),
            decay: seconds("Decay", dsp::engine::DEFAULT_DECAY_S as f32, 0.3, 12.0),
            brightness: seconds(
                "Brightness (HF decay)",
                dsp::engine::DEFAULT_BRIGHTNESS_S as f32,
                0.03,
                3.0,
            ),
            // Read once per pluck, so not smoothed: a modulator that moves with the note must
            // reach that note's own pluck.
            pluck_pos: percent(FloatParam::new(
                "Pluck position",
                ip.pluck_pos,
                FloatRange::Linear {
                    min: 0.05,
                    max: 0.5,
                },
            )),
            legato_vel: IntParam::new(
                "Legato max velocity",
                ip.legato_max_vel.round() as i32,
                IntRange::Linear { min: 0, max: 127 },
            ),
            slide_scale: FloatParam::new(
                "Slide time scale",
                ip.slide_scale,
                FloatRange::Skewed {
                    min: 0.25,
                    max: 4.0,
                    factor: FloatRange::skew_factor(-1.5),
                },
            )
            .with_value_to_string(formatters::v2s_f32_rounded(2)),
            release_depth: percent(FloatParam::new(
                "Release velocity depth",
                ip.release_vel_depth,
                FloatRange::Linear { min: 0.0, max: 1.0 },
            )),
            velocity_curve: FloatParam::new(
                "Velocity curve",
                ip.velocity_curve,
                FloatRange::Skewed {
                    min: 0.25,
                    max: 4.0,
                    factor: FloatRange::skew_factor(-1.5),
                },
            )
            .with_value_to_string(formatters::v2s_f32_rounded(2)),
            ghost_vel: percent(FloatParam::new(
                "Ghost-note velocity",
                ip.ghost_vel,
                FloatRange::Linear { min: 0.0, max: 0.5 },
            )),
            cc11_depth: percent(FloatParam::new(
                "CC11 depth",
                ip.cc11_depth,
                FloatRange::Linear { min: 0.0, max: 1.0 },
            )),
            pedal_mode: EnumParam::new("Pedal (CC64) mode", pedal_param(ip.pedal_mode)),
            transpose: IntParam::new(
                "Transpose",
                ip.transpose,
                IntRange::Linear { min: -24, max: 12 },
            )
            .with_unit(" st"),
            log_midi: BoolParam::new("Log MIDI", true),
            core: EnumParam::new(
                "String model",
                if dsp::engine::DEFAULT_CORE == 1 {
                    CoreParam::FiniteDifference
                } else {
                    CoreParam::Waveguide
                },
            ),
            fbi: unit_percent("Fingerboard interference", dsp::engine::DEFAULT_FBI),
            pluck_dir: unit_percent("Pluck direction (to board)", dsp::engine::DEFAULT_PLUCK_DIR),
            tmod: unit_percent("Tension modulation", dsp::engine::DEFAULT_TMOD),
            pluck_var: percent(FloatParam::new(
                "Pluck variation",
                dsp::engine::DEFAULT_PLUCK_VAR as f32,
                FloatRange::Linear { min: 0.0, max: 1.0 },
            )),
            // Not smoothed, as pluck position.
            humanize: percent(FloatParam::new(
                "Humanize",
                dsp::engine::HUMANIZE_LIVE as f32,
                FloatRange::Linear { min: 0.0, max: 2.0 },
            )),
        }
    }
}

pub struct WalkingBass {
    params: Arc<WalkingBassParams>,
    engine: Engine,
    /// Last value sent to the engine per `Param::ALL` index (NaN = never sent).
    sent: [f64; Param::ALL.len()],
    logger: Option<MidiLogger>,
    sample_time: u64,
}

impl Default for WalkingBass {
    fn default() -> Self {
        Self {
            params: Arc::new(WalkingBassParams::default()),
            engine: Engine::default(),
            sent: [f64::NAN; Param::ALL.len()],
            logger: None,
            sample_time: 0,
        }
    }
}

fn param_index(p: Param) -> usize {
    Param::ALL.iter().position(|&q| q == p).unwrap_or(0)
}

fn channel_number(c: Channel) -> u8 {
    match c {
        Channel::Number(n) => n,
        Channel::Wildcard => 0,
    }
}

impl WalkingBass {
    /// Push changed parameter values to the engine, advancing smoothers by `steps` samples.
    fn sync_params(&mut self, steps: u32) {
        let p = &self.params;
        let step = |f: &FloatParam| -> f64 {
            if f.smoothed.is_smoothing() {
                f.smoothed.next_step(steps) as f64
            } else {
                f.value() as f64
            }
        };
        let values = [
            (Param::GainDb, step(&p.gain)),
            (Param::BodyAmount, step(&p.body)),
            (Param::Decay, step(&p.decay)),
            (Param::Brightness, step(&p.brightness)),
            (Param::PluckPos, p.pluck_pos.value() as f64),
            (Param::LegatoVel, p.legato_vel.value() as f64),
            (Param::SlideScale, p.slide_scale.value() as f64),
            (Param::ReleaseVelDepth, p.release_depth.value() as f64),
            (Param::VelocityCurve, p.velocity_curve.value() as f64),
            (Param::GhostVel, p.ghost_vel.value() as f64),
            (Param::Cc11Depth, p.cc11_depth.value() as f64),
            (
                Param::PedalMode,
                match p.pedal_mode.value() {
                    PedalModeParam::Off => 0.0,
                    PedalModeParam::LetRing => 1.0,
                    PedalModeParam::ForceLegato => 2.0,
                },
            ),
            (Param::Transpose, p.transpose.value() as f64),
            (
                Param::Core,
                match p.core.value() {
                    CoreParam::Waveguide => 0.0,
                    CoreParam::FiniteDifference => 1.0,
                    CoreParam::Coupled => 2.0,
                },
            ),
            (Param::Interference, step(&p.fbi)),
            (Param::PluckDir, step(&p.pluck_dir)),
            (Param::TensionMod, step(&p.tmod)),
            (Param::PluckVariation, p.pluck_var.value() as f64),
            (Param::Humanize, p.humanize.value() as f64),
        ];
        for (param, v) in values {
            let i = param_index(param);
            if self.sent[i] != v {
                self.sent[i] = v;
                self.engine.set_param(param, v);
            }
        }
    }

    /// Engine event for a host event (and log it). `None` for events the engine ignores.
    fn translate(
        &mut self,
        ev: &PluginNoteEvent<Self>,
        block_start: u64,
        mono_ns: u64,
    ) -> Option<(u32, MidiEvent)> {
        let (timing, me, kind, number, value, channel) = match *ev {
            NoteEvent::NoteOn {
                timing,
                channel,
                key: Key::Number(key),
                velocity,
                ..
            } => {
                let ch = channel_number(channel);
                let me = MidiEvent::NoteOn {
                    channel: ch,
                    key,
                    velocity,
                };
                (timing, me, Kind::NoteOn, key, velocity, ch)
            }
            NoteEvent::NoteOff {
                timing,
                channel,
                key: Key::Number(key),
                velocity,
                ..
            } => {
                let ch = channel_number(channel);
                let me = MidiEvent::NoteOff {
                    channel: ch,
                    key,
                    velocity,
                };
                (timing, me, Kind::NoteOff, key, velocity, ch)
            }
            NoteEvent::Choke { timing, .. } => {
                // A host choke: stop every string fast (as CC120, all sound off).
                let me = MidiEvent::Cc {
                    channel: 0,
                    cc: 120,
                    value: 1.0,
                };
                return Some((timing, me));
            }
            NoteEvent::MidiCC {
                timing,
                channel,
                cc,
                value,
            } => (
                timing,
                MidiEvent::Cc { channel, cc, value },
                Kind::Cc,
                cc,
                value,
                channel,
            ),
            _ => return None,
        };
        if self.params.log_midi.value()
            && let Some(l) = self.logger.as_mut()
        {
            l.push(Record {
                kind,
                channel,
                number,
                value,
                sample: block_start + timing as u64,
                mono_ns,
            });
        }
        Some((timing, me))
    }
}

impl Plugin for WalkingBass {
    const NAME: &'static str = "Walking Bass";
    const VENDOR: &'static str = "Hiina";
    const URL: &'static str = "";
    const EMAIL: &'static str = "hiina@hiina.space";
    const VERSION: &'static str = env!("CARGO_PKG_VERSION");

    const AUDIO_IO_LAYOUTS: &'static [AudioIOLayout] = &[
        AudioIOLayout {
            main_input_channels: None,
            main_output_channels: NonZeroU32::new(2),
            ..AudioIOLayout::const_default()
        },
        AudioIOLayout {
            main_input_channels: None,
            main_output_channels: NonZeroU32::new(1),
            ..AudioIOLayout::const_default()
        },
    ];

    const MIDI_INPUT: MidiConfig = MidiConfig::MidiCCs;
    const SAMPLE_ACCURATE_AUTOMATION: bool = false;

    type Editor = ();
    type SysExMessage = ();
    type BackgroundTask = ();

    fn params(&self) -> Arc<dyn Params> {
        self.params.clone()
    }

    fn activate(
        &mut self,
        _audio_io_layout: &AudioIOLayout,
        buffer_config: &BufferConfig,
        _context: &mut impl ActivateContext<Self>,
    ) -> bool {
        self.engine.prepare(buffer_config.sample_rate as f64);
        self.sent = [f64::NAN; Param::ALL.len()];
        self.sample_time = 0;
        if self.logger.is_none()
            && let Some(dir) = logger::default_dir()
        {
            self.logger = MidiLogger::start(dir).ok();
        }
        if let Some(l) = &self.logger {
            l.set_sample_rate(buffer_config.sample_rate);
        }
        true
    }

    fn reset(&mut self) {
        self.engine.reset();
    }

    fn process(
        &mut self,
        buffer: &mut Buffer,
        _aux: &mut AuxiliaryBuffers,
        context: &mut impl ProcessContext<Self>,
    ) -> ProcessStatus {
        let n = buffer.samples();
        let block_start = self.sample_time;
        let mono_ns = self.logger.as_ref().map_or(0, |l| l.now_ns());
        let channels = buffer.as_slice();
        if channels.is_empty() {
            return ProcessStatus::Normal;
        }
        let mut next = context.next_event();
        let mut pos = 0;
        while pos < n {
            let len = SUB_BLOCK.min(n - pos);
            while let Some(ev) = next {
                if ev.timing() as usize >= pos + len {
                    break;
                }
                if let Some((t, me)) = self.translate(&ev, block_start, mono_ns) {
                    let off = (t as usize).saturating_sub(pos) as u32;
                    self.engine.handle_event(off, me);
                }
                next = context.next_event();
            }
            self.sync_params(len as u32);
            self.engine.process(&mut channels[0][pos..pos + len]);
            pos += len;
        }
        // Events timed at or after the end of the block (should not happen): apply next block.
        while let Some(ev) = next {
            if let Some((_, me)) = self.translate(&ev, block_start, mono_ns) {
                self.engine.handle_event(0, me);
            }
            next = context.next_event();
        }
        let (first, rest) = channels.split_at_mut(1);
        for ch in rest.iter_mut() {
            ch.copy_from_slice(first[0]);
        }
        self.sample_time += n as u64;
        ProcessStatus::KeepAlive
    }
}

impl ClapPlugin for WalkingBass {
    const CLAP_ID: &'static str = "space.hiina.walking-bass";
    const CLAP_DESCRIPTION: Option<&'static str> =
        Some("Plucked double-bass physical model for walking bass lines");
    const CLAP_MANUAL_URL: Option<&'static str> = None;
    const CLAP_SUPPORT_URL: Option<&'static str> = None;
    const CLAP_FEATURES: &'static [ClapFeature] = &[
        ClapFeature::Instrument,
        ClapFeature::Synthesizer,
        ClapFeature::Mono,
        ClapFeature::Stereo,
    ];

    fn remote_controls(&self, context: &mut impl RemoteControlsContext) {
        let p = &self.params;
        context.add_section("Walking Bass", |section| {
            section.add_page("Sound", |page| {
                page.add_param(&p.gain);
                page.add_param(&p.body);
                page.add_param(&p.decay);
                page.add_param(&p.brightness);
                page.add_param(&p.pluck_pos);
                page.add_param(&p.velocity_curve);
                page.add_param(&p.slide_scale);
                page.add_param(&p.release_depth);
            });
            section.add_page("Playing", |page| {
                page.add_param(&p.humanize);
                page.add_param(&p.legato_vel);
                page.add_param(&p.ghost_vel);
                page.add_param(&p.cc11_depth);
                page.add_param(&p.pedal_mode);
                page.add_param(&p.transpose);
                page.add_param(&p.log_midi);
            });
            section.add_page("String model", |page| {
                page.add_param(&p.core);
                page.add_param(&p.fbi);
                page.add_param(&p.pluck_dir);
                page.add_param(&p.tmod);
                page.add_param(&p.pluck_var);
            });
        });
    }
}

nice_export_clap!(WalkingBass);
