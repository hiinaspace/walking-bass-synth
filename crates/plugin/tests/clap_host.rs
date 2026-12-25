//! A minimal CLAP host that drives the plugin through its real C ABI: factory, descriptor,
//! params/ports/remote-controls/state extensions, activate, process with note and MIDI
//! events, and teardown. It also checks the audio against `dsp::Engine` directly (event
//! translation is sample-accurate) and that the MIDI logger wrote the events.
//!
//! `linked_plugin_through_clap_abi` uses the plugin linked into this test binary.
//! `bundle_through_clap_abi` (ignored by default) dlopens a built bundle:
//! `WBS_CLAP_PATH=~/.clap/walking-bass.clap cargo test -p walking-bass --test clap_host -- --ignored`

use std::ffi::{CStr, CString, c_char, c_void};
use std::path::{Path, PathBuf};
use std::ptr;

use clap_sys::audio_buffer::clap_audio_buffer;
use clap_sys::entry::clap_plugin_entry;
use clap_sys::events::*;
use clap_sys::ext::audio_ports::{
    CLAP_EXT_AUDIO_PORTS, clap_audio_port_info, clap_plugin_audio_ports,
};
use clap_sys::ext::note_ports::{
    CLAP_EXT_NOTE_PORTS, CLAP_NOTE_DIALECT_MIDI, clap_note_port_info, clap_plugin_note_ports,
};
use clap_sys::ext::params::{CLAP_EXT_PARAMS, clap_param_info, clap_plugin_params};
use clap_sys::ext::remote_controls::{
    CLAP_EXT_REMOTE_CONTROLS, clap_plugin_remote_controls, clap_remote_controls_page,
};
use clap_sys::ext::state::{CLAP_EXT_STATE, clap_plugin_state};
use clap_sys::factory::plugin_factory::{CLAP_PLUGIN_FACTORY_ID, clap_plugin_factory};
use clap_sys::host::clap_host;
use clap_sys::plugin::clap_plugin;
use clap_sys::process::clap_process;
use clap_sys::stream::{clap_istream, clap_ostream};
use clap_sys::version::CLAP_VERSION;

use walking_bass as _; // link the plugin (and its `clap_entry`) into this test

unsafe extern "C" {
    static clap_entry: clap_plugin_entry;
}

const SR: f64 = 48_000.0;
const BLOCK: u32 = 256;

unsafe extern "C" fn host_get_extension(_: *const clap_host, _: *const c_char) -> *const c_void {
    ptr::null()
}
unsafe extern "C" fn host_noop(_: *const clap_host) {}

fn host() -> clap_host {
    clap_host {
        clap_version: CLAP_VERSION,
        host_data: ptr::null_mut(),
        name: c"wbs-test-host".as_ptr(),
        vendor: c"test".as_ptr(),
        url: c"".as_ptr(),
        version: c"0".as_ptr(),
        get_extension: Some(host_get_extension),
        request_restart: Some(host_noop),
        request_process: Some(host_noop),
        request_callback: Some(host_noop),
    }
}

#[derive(Clone, Copy)]
enum Ev {
    Note(clap_event_note),
    Midi(clap_event_midi),
    Value(clap_event_param_value),
    Mod(clap_event_param_mod),
}

impl Ev {
    fn header(&self) -> *const clap_event_header {
        match self {
            Ev::Note(n) => &n.header,
            Ev::Midi(m) => &m.header,
            Ev::Value(p) => &p.header,
            Ev::Mod(p) => &p.header,
        }
    }
    fn time(&self) -> u32 {
        unsafe { (*self.header()).time }
    }
}

fn note(on: bool, time: u32, key: i16, vel: f64) -> Ev {
    Ev::Note(clap_event_note {
        header: clap_event_header {
            size: size_of::<clap_event_note>() as u32,
            time,
            space_id: CLAP_CORE_EVENT_SPACE_ID,
            type_: if on {
                CLAP_EVENT_NOTE_ON
            } else {
                CLAP_EVENT_NOTE_OFF
            },
            flags: 0,
        },
        note_id: -1,
        port_index: 0,
        channel: 0,
        key,
        velocity: vel,
    })
}

fn midi(time: u32, data: [u8; 3]) -> Ev {
    Ev::Midi(clap_event_midi {
        header: clap_event_header {
            size: size_of::<clap_event_midi>() as u32,
            time,
            space_id: CLAP_CORE_EVENT_SPACE_ID,
            type_: CLAP_EVENT_MIDI,
            flags: 0,
        },
        port_index: 0,
        data,
    })
}

fn param_header(type_: u16, size: usize) -> clap_event_header {
    clap_event_header {
        size: size as u32,
        time: 0,
        space_id: CLAP_CORE_EVENT_SPACE_ID,
        type_,
        flags: 0,
    }
}

fn set(param_id: u32, value: f64) -> Ev {
    Ev::Value(clap_event_param_value {
        header: param_header(CLAP_EVENT_PARAM_VALUE, size_of::<clap_event_param_value>()),
        param_id,
        cookie: ptr::null_mut(),
        note_id: -1,
        port_index: -1,
        channel: -1,
        key: -1,
        value,
    })
}

fn modulate(param_id: u32, amount: f64) -> Ev {
    Ev::Mod(clap_event_param_mod {
        header: param_header(CLAP_EVENT_PARAM_MOD, size_of::<clap_event_param_mod>()),
        param_id,
        cookie: ptr::null_mut(),
        note_id: -1,
        port_index: -1,
        channel: -1,
        key: -1,
        amount,
    })
}

unsafe extern "C" fn in_size(list: *const clap_input_events) -> u32 {
    unsafe { (*((*list).ctx as *const Vec<Ev>)).len() as u32 }
}
unsafe extern "C" fn in_get(list: *const clap_input_events, i: u32) -> *const clap_event_header {
    unsafe {
        let v = &*((*list).ctx as *const Vec<Ev>);
        v.get(i as usize).map_or(ptr::null(), |e| e.header())
    }
}
unsafe extern "C" fn out_push(_: *const clap_output_events, _: *const clap_event_header) -> bool {
    true
}

unsafe extern "C" fn ostream_write(s: *const clap_ostream, buf: *const c_void, size: u64) -> i64 {
    unsafe {
        let v = &mut *((*s).ctx as *mut Vec<u8>);
        v.extend_from_slice(std::slice::from_raw_parts(buf as *const u8, size as usize));
    }
    size as i64
}
struct Reader {
    data: Vec<u8>,
    pos: usize,
}
unsafe extern "C" fn istream_read(s: *const clap_istream, buf: *mut c_void, size: u64) -> i64 {
    unsafe {
        let r = &mut *((*s).ctx as *mut Reader);
        let n = (size as usize).min(r.data.len() - r.pos);
        ptr::copy_nonoverlapping(r.data.as_ptr().add(r.pos), buf as *mut u8, n);
        r.pos += n;
        n as i64
    }
}

fn cstr(a: &[c_char]) -> String {
    unsafe { CStr::from_ptr(a.as_ptr()) }
        .to_string_lossy()
        .into_owned()
}

/// The scripted performance: (absolute sample, event). Keys in the default convention
/// (40 = E1). Includes a slide, a CC11 (ignored by default) and the sustain pedal
/// (let ring by default: down, a note released under it, up), sample-accurate offsets
/// inside blocks.
fn script() -> Vec<(u64, Ev)> {
    let s = |t: f64| (t * SR) as u64 + 37; // deliberately not block-aligned
    vec![
        (s(0.0), note(true, 0, 41, 0.8)),
        (s(0.45), note(false, 0, 41, 0.5)),
        (s(0.5), midi(0, [0xB0, 11, 100])),
        (s(0.5), midi(0, [0xB0, 64, 127])),
        (s(0.5), note(true, 0, 45, 0.75)),
        (s(0.75), note(true, 0, 47, 0.3)), // a soft key over held A1: a slide
        (s(0.95), note(false, 0, 45, 0.5)),
        (s(0.96), note(false, 0, 47, 1.0)),
        (s(1.0), midi(0, [0x90, 52, 90])), // raw MIDI note-on
        (s(1.2), midi(0, [0xB0, 64, 0])),
        (s(1.4), midi(0, [0x80, 52, 64])),
    ]
}

fn dsp_reference(n: usize) -> Vec<f32> {
    let mut e = dsp::Engine::default();
    e.prepare(SR);
    e.set_param(dsp::Param::Humanize, dsp::engine::HUMANIZE_LIVE); // the plugin's default
    e.set_param(dsp::Param::Core, 2.0); // and its default model, "String and body"
    let to_dsp = |ev: &Ev| -> dsp::MidiEvent {
        match ev {
            Ev::Note(n) if n.header.type_ == CLAP_EVENT_NOTE_ON => dsp::MidiEvent::NoteOn {
                channel: 0,
                key: n.key as u8,
                velocity: n.velocity as f32,
            },
            Ev::Note(n) => dsp::MidiEvent::NoteOff {
                channel: 0,
                key: n.key as u8,
                velocity: n.velocity as f32,
            },
            Ev::Value(_) | Ev::Mod(_) => unreachable!("not in the script"),
            Ev::Midi(m) => match m.data[0] & 0xF0 {
                0x90 => dsp::MidiEvent::NoteOn {
                    channel: 0,
                    key: m.data[1],
                    velocity: m.data[2] as f32 / 127.0,
                },
                0x80 => dsp::MidiEvent::NoteOff {
                    channel: 0,
                    key: m.data[1],
                    velocity: m.data[2] as f32 / 127.0,
                },
                _ => dsp::MidiEvent::Cc {
                    channel: 0,
                    cc: m.data[1],
                    value: m.data[2] as f32 / 127.0,
                },
            },
        }
    };
    let ev = script();
    let mut out = vec![0.0f32; n];
    let mut k = 0;
    let mut pos = 0;
    while pos < n {
        let len = 64.min(n - pos);
        while k < ev.len() && (ev[k].0 as usize) < pos + len {
            e.handle_event((ev[k].0 as usize - pos) as u32, to_dsp(&ev[k].1));
            k += 1;
        }
        e.process(&mut out[pos..pos + len]);
        pos += len;
    }
    out
}

unsafe fn ext<T>(plugin: *const clap_plugin, id: &CStr) -> *const T {
    unsafe { ((*plugin).get_extension.unwrap())(plugin, id.as_ptr()) as *const T }
}

fn state_dir() -> PathBuf {
    std::env::temp_dir().join(format!("wbs-clap-host-test-{}", std::process::id()))
}

/// Process `total` samples of `script` (its times count from the first of them).
unsafe fn play(
    plugin: *const clap_plugin,
    script: &[(u64, Ev)],
    total: usize,
) -> (Vec<f32>, Vec<f32>) {
    unsafe {
        let mut left = vec![0.0f32; total];
        let mut right = vec![0.0f32; total];
        let mut k = 0;
        let mut pos = 0usize;
        while pos < total {
            let len = (BLOCK as usize).min(total - pos);
            let mut evs: Vec<Ev> = Vec::new();
            while k < script.len() && (script[k].0 as usize) < pos + len {
                let mut e = script[k].1;
                let t = (script[k].0 as usize - pos) as u32;
                match &mut e {
                    Ev::Note(n) => n.header.time = t,
                    Ev::Midi(m) => m.header.time = t,
                    Ev::Value(p) => p.header.time = t,
                    Ev::Mod(p) => p.header.time = t,
                }
                evs.push(e);
                k += 1;
            }
            assert!(evs.windows(2).all(|w| w[0].time() <= w[1].time()));
            let in_events = clap_input_events {
                ctx: &evs as *const Vec<Ev> as *mut c_void,
                size: Some(in_size),
                get: Some(in_get),
            };
            let out_events = clap_output_events {
                ctx: ptr::null_mut(),
                try_push: Some(out_push),
            };
            let mut l = left[pos..pos + len].to_vec();
            let mut r = right[pos..pos + len].to_vec();
            let mut chans = [l.as_mut_ptr(), r.as_mut_ptr()];
            let mut out_buf = clap_audio_buffer {
                data32: chans.as_mut_ptr(),
                data64: ptr::null_mut(),
                channel_count: 2,
                latency: 0,
                constant_mask: 0,
            };
            let process = clap_process {
                steady_time: pos as i64,
                frames_count: len as u32,
                transport: ptr::null(),
                audio_inputs: ptr::null(),
                audio_outputs: &mut out_buf,
                audio_inputs_count: 0,
                audio_outputs_count: 1,
                in_events: &in_events,
                out_events: &out_events,
            };
            let status = ((*plugin).process.unwrap())(plugin, &process);
            assert!(status != clap_sys::process::CLAP_PROCESS_ERROR);
            left[pos..pos + len].copy_from_slice(&l);
            right[pos..pos + len].copy_from_slice(&r);
            pos += len;
        }
        (left, right)
    }
}

/// With Humanize off, the string-and-body model plays the same line the same way again without
/// a reset in between, and a host modulator still moves the pluck point of the note it comes with.
unsafe fn humanize_off_repeats(
    plugin: *const clap_plugin,
    params: *const clap_plugin_params,
    count: u32,
) {
    unsafe {
        let id = |name: &str| {
            (0..count)
                .find_map(|i| {
                    let mut info: clap_param_info = std::mem::zeroed();
                    ((*params).get_info.unwrap())(plugin, i, &mut info);
                    (cstr(&info.name) == name).then_some(info)
                })
                .unwrap_or_else(|| panic!("no parameter {name}"))
        };
        let (core, human, pos) = (id("String model"), id("Humanize"), id("Pluck position"));
        assert!(pos.flags & clap_sys::ext::params::CLAP_PARAM_IS_MODULATABLE != 0);
        let s = |t: f64| (t * SR) as u64 + 37;
        // Four plucks of one note at one velocity, then long enough to fall silent.
        let line = |amount: &[f64; 4]| {
            let mut v = Vec::new();
            for (i, &a) in amount.iter().enumerate() {
                let t = 0.5 * i as f64;
                v.push((s(t), modulate(pos.id, a)));
                v.push((s(t), note(true, 0, 45, 0.7)));
                v.push((s(t + 0.4), note(false, 0, 45, 0.5)));
            }
            v
        };
        let total = (27.0 * SR) as usize;
        let pass = |human_value: f64, amount: &[f64; 4]| {
            let mut v = vec![
                (0, set(core.id, core.max_value)),
                (0, set(human.id, human_value)),
            ];
            v.extend(line(amount));
            play(plugin, &v, total).0
        };
        let still = [0.0; 4];
        pass(1.0, &still); // a history the later passes must not depend on
        let (a, b) = (pass(0.0, &still), pass(0.0, &still));
        assert!(a.iter().any(|v| v.abs() > 0.01), "silent");
        assert_eq!(a[total - 1], 0.0, "still sounding");
        assert!(a == b, "humanize off: the second pass differs");
        // One unit of modulation is one unit of the normalised parameter.
        let moved = pass(0.0, &[0.0, 0.0, 0.2, 0.0]);
        let first = s(1.0) as usize;
        assert!(a[..first] == moved[..first], "modulation leaked backwards");
        let n = 2400;
        assert!(
            a[first..first + n] != moved[first..first + n],
            "modulation missed its own pluck"
        );
        let (c, d) = (pass(1.0, &still), pass(1.0, &still));
        assert!(c != d, "humanize on: the second pass is the same");
    }
}

unsafe fn exercise(entry: &clap_plugin_entry, path: &Path) {
    unsafe {
        let cpath = CString::new(path.to_string_lossy().as_bytes()).unwrap();
        assert!((entry.init.unwrap())(cpath.as_ptr()), "entry.init failed");
        let factory = (entry.get_factory.unwrap())(CLAP_PLUGIN_FACTORY_ID.as_ptr())
            as *const clap_plugin_factory;
        assert!(!factory.is_null());
        assert_eq!(((*factory).get_plugin_count.unwrap())(factory), 1);
        let desc = ((*factory).get_plugin_descriptor.unwrap())(factory, 0);
        let id = CStr::from_ptr((*desc).id);
        assert_eq!(id.to_str().unwrap(), "space.hiina.walking-bass");
        assert_eq!(CStr::from_ptr((*desc).vendor).to_str().unwrap(), "Hiina");
        assert_eq!(
            CStr::from_ptr((*desc).name).to_str().unwrap(),
            "Walking Bass"
        );
        let mut features = Vec::new();
        let mut f = (*desc).features;
        while !(*f).is_null() {
            features.push(CStr::from_ptr(*f).to_string_lossy().into_owned());
            f = f.add(1);
        }
        assert!(features.iter().any(|f| f == "instrument"), "{features:?}");

        let h = host();
        let plugin = ((*factory).create_plugin.unwrap())(factory, &h, id.as_ptr());
        assert!(!plugin.is_null());
        assert!(((*plugin).init.unwrap())(plugin));

        // Parameters.
        let params: *const clap_plugin_params = ext(plugin, CLAP_EXT_PARAMS);
        assert!(!params.is_null());
        let count = ((*params).count.unwrap())(plugin);
        assert!((12..=20).contains(&count), "{count} params");
        let mut names = Vec::new();
        for i in 0..count {
            let mut info: clap_param_info = std::mem::zeroed();
            assert!(((*params).get_info.unwrap())(plugin, i, &mut info));
            assert!(info.min_value <= info.default_value && info.default_value <= info.max_value);
            let mut v = 0.0;
            assert!(((*params).get_value.unwrap())(plugin, info.id, &mut v));
            assert!(
                (v - info.default_value).abs() < 1e-6,
                "{} not at default",
                cstr(&info.name)
            );
            let mut text = [0 as c_char; 64];
            assert!(((*params).value_to_text.unwrap())(
                plugin,
                info.id,
                v,
                text.as_mut_ptr(),
                64
            ));
            names.push(format!("{} = {}", cstr(&info.name), cstr(&text)));
        }
        eprintln!("params:\n  {}", names.join("\n  "));

        // Ports.
        let np: *const clap_plugin_note_ports = ext(plugin, CLAP_EXT_NOTE_PORTS);
        assert_eq!(((*np).count.unwrap())(plugin, true), 1);
        let mut npi: clap_note_port_info = std::mem::zeroed();
        assert!(((*np).get.unwrap())(plugin, 0, true, &mut npi));
        assert!(npi.supported_dialects & CLAP_NOTE_DIALECT_MIDI != 0);
        let ap: *const clap_plugin_audio_ports = ext(plugin, CLAP_EXT_AUDIO_PORTS);
        assert_eq!(((*ap).count.unwrap())(plugin, true), 0);
        assert_eq!(((*ap).count.unwrap())(plugin, false), 1);
        let mut api: clap_audio_port_info = std::mem::zeroed();
        assert!(((*ap).get.unwrap())(plugin, 0, false, &mut api));
        assert_eq!(api.channel_count, 2);

        // Remote controls.
        let rc: *const clap_plugin_remote_controls = ext(plugin, CLAP_EXT_REMOTE_CONTROLS);
        assert!(!rc.is_null(), "no remote controls");
        let pages = ((*rc).count.unwrap())(plugin);
        assert!(pages >= 2);
        let mut page: clap_remote_controls_page = std::mem::zeroed();
        assert!(((*rc).get.unwrap())(plugin, 0, &mut page));
        assert_eq!(cstr(&page.page_name), "Sound");

        // Process.
        assert!(((*plugin).activate.unwrap())(plugin, SR, 1, BLOCK));
        assert!(((*plugin).start_processing.unwrap())(plugin));
        let total = (2.0 * SR) as usize;
        let (left, right) = play(plugin, &script(), total);
        assert!(left.iter().all(|v| v.is_finite() && v.abs() <= 1.0));
        assert_eq!(
            left, right,
            "mono output should be duplicated to both channels"
        );
        let peak = left.iter().fold(0.0f32, |m, v| m.max(v.abs()));
        assert!(peak > 0.05, "plugin is silent (peak {peak})");
        let reference = dsp_reference(total);
        let max_diff = left
            .iter()
            .zip(&reference)
            .map(|(a, b)| (a - b).abs())
            .fold(0.0f32, f32::max);
        eprintln!("peak {peak:.3}, max |plugin - dsp::Engine| = {max_diff:.2e}");
        assert!(
            max_diff < 1e-4,
            "plugin output differs from the engine: {max_diff}"
        );

        humanize_off_repeats(plugin, params, count);

        // State round trip.
        let st: *const clap_plugin_state = ext(plugin, CLAP_EXT_STATE);
        let mut bytes: Vec<u8> = Vec::new();
        let os = clap_ostream {
            ctx: &mut bytes as *mut Vec<u8> as *mut c_void,
            write: Some(ostream_write),
        };
        assert!(((*st).save.unwrap())(plugin, &os));
        assert!(!bytes.is_empty());
        let mut reader = Reader {
            data: bytes,
            pos: 0,
        };
        let is = clap_istream {
            ctx: &mut reader as *mut Reader as *mut c_void,
            read: Some(istream_read),
        };
        assert!(((*st).load.unwrap())(plugin, &is));

        ((*plugin).stop_processing.unwrap())(plugin);
        ((*plugin).deactivate.unwrap())(plugin);
        ((*plugin).destroy.unwrap())(plugin);
        (entry.deinit.unwrap())();
    }
}

fn check_log(dir: &Path) {
    let dir = dir.join("walking-bass-synth");
    let files: Vec<_> = std::fs::read_dir(&dir)
        .unwrap_or_else(|e| panic!("no log dir {}: {e}", dir.display()))
        .flatten()
        .collect();
    assert_eq!(files.len(), 1, "expected one log file");
    let text = std::fs::read_to_string(files[0].path()).unwrap();
    let ons = text.matches("\"type\":\"note_on\"").count();
    let offs = text.matches("\"type\":\"note_off\"").count();
    let ccs = text.matches("\"type\":\"cc\"").count();
    eprintln!(
        "log {}: {ons} note_on, {offs} note_off, {ccs} cc",
        files[0].path().display()
    );
    // The script's 4 notes, and 6 passes of 4 in `humanize_off_repeats`.
    assert_eq!((ons, offs, ccs), (28, 28, 3), "{text}");
    // Sample times are absolute and sample-accurate.
    assert!(
        text.contains("\"key\":41,\"velocity\":0.8,\"sample\":37,"),
        "{text}"
    );
}

#[test]
fn linked_plugin_through_clap_abi() {
    let dir = state_dir().join("linked");
    let _ = std::fs::remove_dir_all(&dir);
    // SAFETY: the only test in this binary that touches the environment before the plugin
    // reads it; the ignored bundle test uses the same variable and runs separately.
    unsafe { std::env::set_var("XDG_STATE_HOME", &dir) };
    unsafe { exercise(&*ptr::addr_of!(clap_entry), Path::new("linked")) };
    check_log(&dir);
    std::fs::remove_dir_all(&dir).ok();
}

#[test]
#[ignore = "needs WBS_CLAP_PATH pointing at a built .clap bundle"]
fn bundle_through_clap_abi() {
    let path = PathBuf::from(std::env::var_os("WBS_CLAP_PATH").expect("set WBS_CLAP_PATH"));
    let dir = state_dir().join("bundle");
    let _ = std::fs::remove_dir_all(&dir);
    unsafe { std::env::set_var("XDG_STATE_HOME", &dir) };
    unsafe {
        let lib = libloading::Library::new(&path).expect("dlopen failed");
        let entry: libloading::Symbol<*const clap_plugin_entry> =
            lib.get(b"clap_entry\0").expect("no clap_entry symbol");
        exercise(&**entry, &path);
        drop(lib);
    }
    check_log(&dir);
    std::fs::remove_dir_all(&dir).ok();
}
