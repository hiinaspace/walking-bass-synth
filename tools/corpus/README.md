# wbs-corpus

Generates the committed test MIDI files in `corpus/midi/`.

    uv run --project tools/corpus gen            # write the files and corpus/midi/README.txt
    uv run --project tools/corpus gen --check    # regenerate in memory, fail if the files on disk differ
    uv run --project tools/corpus gen --verify   # parse the files back and check structure and musical rules

Output is deterministic: all "humanisation" comes from a small seeded PRNG implemented in
`rng.py` (not the `random` module), so the bytes do not depend on the Python version.
