# takes

`log2mid.py` turns a MIDI log written by the plugin (`~/.local/state/walking-bass-synth/midi-*.jsonl`) into a MIDI file, whole or as an excerpt:

    uv run tools/takes/log2mid.py LOG.jsonl corpus/takes/NAME.mid --start 60 --end 100

Takes of the owner's playing live in `corpus/takes/`, in SWAM's convention (40 = E1), with the sustain pedal as CC64. Render them with `target/release/render` and `tools/swam/render.py` into `cache/takes/<version>/` and build an A/B page with `tools/listen`.
