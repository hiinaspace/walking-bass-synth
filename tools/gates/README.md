# gates

Measurements a string model must pass before the owner is asked to listen, run by the same code on
real plucked notes and on renders. Audio and results live in `cache/r6/gates/` (not committed).

1. `python -m gates.validate`: what each number reads on signals with a known answer.
2. `python -m gates.schedules`: the MIDI every synth is rendered through (`midi/`).
3. `render_old.sh`: cluster job that builds an earlier round and renders both schedules.
4. `python -m gates.run real` and `python -m gates.run synth <label> ...`: measure notes.
5. `python -m gates.summary <label> ...`: real against synthetic, side by side.
6. `python -m gates.identify real <label> ...`: every partial as one or two damped sinusoids.
7. `python -m gates.plots`: partial decay against frequency, and spectrograms of one hard note.

Run each with `uv run --project tools/gates` from the repository root.

What they showed on 2026-12-23: partial ripple on the real bass is there at every dynamic, open
E, A and D strings decay about half as fast as the notes just above them (open G does not), and
partials near 62 and 101 Hz decay 3 to 5 times faster than their neighbours on every string.
Rounds 1 to 4 show none of the three.
