# Crates

| crate | package | what |
|---|---|---|
| `dsp` | `walking-bass-dsp` (lib `dsp`) | Engine: MIDI interpreter, waveguide string, resonator body. No allocation after `prepare`. |
| `render` | `walking-bass-render` (bin `render`) | Offline MIDI-to-WAV renderer using the same `dsp::Engine` as the plugin. |
| `plugin` | `walking-bass` | CLAP plugin (nice-plug 0.4.2) plus the real-time-safe MIDI logger. |
| `../xtask` | `xtask` | nice-plug bundler (`cargo xtask ...`). |

## Build, bundle, install

```sh
cargo xtask bundle walking-bass --release        # -> target/bundled/walking-bass.clap
mkdir -p ~/.clap && cp target/bundled/walking-bass.clap ~/.clap/
readelf -d ~/.clap/walking-bass.clap | grep -E 'NEEDED|RPATH|RUNPATH'   # expect libc/libm/libgcc_s/ld-linux only
```

Validator (pinned commit; install it once):

```sh
cargo install --locked --git https://github.com/free-audio/clap-validator \
  --rev b2f1d9b79b1d264a5747f46707d72b1aa40a02ef clap-validator
clap-validator validate ~/.clap/walking-bass.clap
```

## Render

```sh
cargo run --release -p walking-bass-render -- --demo cache/demo.wav          # built-in 2-bar walking line
cargo run --release -p walking-bass-render -- --demo-mid cache/demo.mid      # same line as a .mid
cargo run --release -p walking-bass-render -- in.mid out.wav --sr 48000 --tail 3 \
    --set body=0.5 --set decay=6
cargo run --release -p walking-bass-render -- --list-params
```

Output is mono 32-bit float WAV. All tracks of the SMF are merged and the tempo map is
applied. Put renders in `cache/` (it carries a `CACHEDIR.TAG`, so backups skip it).

## Plugin

- Input: MIDI note on/off with velocity, CC11 (expression scales pluck force), CC64
  (only with `Pedal (CC64) mode` set: let-ring or force-legato), CC120 (mute), CC123 (release all).
- Output: one stereo port (mono signal on both channels).
- Playing rules: a softer note while a key is held, within `Legato max interval` semitones, is a
  hammer-on (velocity at or above `Hammer-on velocity`) or a slide (below it); releasing the top
  key with another held is a pull-off; very soft notes are ghost notes; release velocity
  sets how fast the finger lifts.
- Remote-control pages: "Sound" and "Playing".

### MIDI log

With `Log MIDI` on (default), every received note and CC is appended as one JSON line to
`$XDG_STATE_HOME/walking-bass-synth/midi-<UTC start>.jsonl`, or
`~/.local/state/walking-bass-synth/` without that variable. The file is created on the first
event, so scanning the plugin writes nothing. Lines:

```json
{"type":"session","plugin":"walking-bass","version":"0.1.0","start_unix_s":...,"sample_rate":48000}
{"type":"note_on","channel":0,"key":29,"velocity":0.8,"sample":37,"mono_ns":...}
{"type":"cc","channel":0,"cc":64,"value":1,"sample":...,"mono_ns":...}
{"type":"dropped","total":3}
```

`sample` is counted from plugin activation. The audio thread only pushes into an `rtrb`
ring (4096 entries); a background thread writes the file every 20 ms.

## Tests

```sh
cargo fmt --all --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace
cargo test -p walking-bass --features assert_process_allocs --test clap_host   # nice-plug alloc checker
WBS_CLAP_PATH=$HOME/.clap/walking-bass.clap \
  cargo test -p walking-bass --test clap_host -- --ignored                     # the installed bundle via the C ABI
```

`crates/dsp/tests/engine.rs` covers pitch (within 3 cents, E1 to G3 at 44.1, 48 and 96
kHz), clean release, clicks, slides, ghost notes, determinism and event storms.
`crates/dsp/tests/no_alloc.rs` checks that the engine never allocates after `prepare`.
`crates/plugin/tests/clap_host.rs` is a minimal CLAP host. It checks the descriptor,
params, ports, remote controls, state round-trip and the MIDI log, and checks the audio
against `dsp::Engine`.
