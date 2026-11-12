# wbs-corpus

Generates the committed test MIDI files in `corpus/midi/`.

    uv run --project tools/corpus gen            # write the files and corpus/midi/README.txt
    uv run --project tools/corpus gen --check    # regenerate in memory, fail if the files on disk differ
    uv run --project tools/corpus gen --verify   # parse the files back and check structure and musical rules

Pitches are written in SWAM Double Bass's convention, one octave above sounding pitch: written
40 sounds E1 (41.2 Hz). The synth's default `transpose` (-12) plays them that way, and
`--verify` rejects any note below written E1.

Output is deterministic: all "humanisation" comes from a small seeded PRNG implemented in
`rng.py` (not the `random` module), so the bytes do not depend on the Python version.
