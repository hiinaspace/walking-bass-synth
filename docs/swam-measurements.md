# What SWAM Double Bass does (measured from outside)

SWAM Double Bass 3.0.1 in pizzicato mode is the owner's reference for sound and response. These are black-box measurements of its output on this repo's test MIDI (`corpus/midi/`), rendered with `tools/swam/render.py` at default settings with reverb and early reflections off. No SWAM audio is committed.

Not measured yet: legato, slide and hammer-on rules (`grid_legato`), string and position choice, the owner's own preset (these are factory defaults).

## Pitch

SWAM sounds one octave below the MIDI note: note 40 gives E1 (41.2 Hz). The owner's left hand is used to that mapping.

## Velocity (grid_single)

- Level follows roughly velocity^1.7: about 27 dB between velocity 20 and 127 on every string.
- Brightness barely moves with velocity. The spectral centroid of the first 100 ms stays within a few percent from velocity 20 to 127.
- CC11 (expression) has no effect on pizzicato level. SWAM needs to have seen one CC11 before it makes any sound after loading; that is all.

## Decay of a held note (grid_single, velocity 80)

| Note (sounding) | Level drop, 0.1 s to 0.9 s |
|---|---|
| E1 | 11 dB/s |
| G1 to E2 | 17 to 22 dB/s |
| G2 to C#3 | 15 to 21 dB/s |
| E3, G3 | 25 to 33 dB/s |

So a held low note is down 60 dB in roughly 3 to 5 seconds, and notes high on the neck die in about 2. Harder plucks on the low strings decay slightly slower.

## Note-off (grid_release)

- Release velocity is ignored: five release velocities from 1 to 127 give the same output to 0.1 dB.
- The note is damped, not cut. After note-off the level falls about 3 dB in the first 50 ms, then at roughly 70 dB/s on A1 and 100 dB/s on D2, so it is inaudible within about half a second.
- Very short notes (50 to 100 ms) still sound at full attack level and then damp at the same rate.

## Sustain pedal (grid_pedal)

The pedal means "let ring".

- Pedal down (value 64 or more; 63 counts as up) before note-off: the note keeps ringing with its natural held-note decay.
- Pedal pressed 30 ms after note-off: it catches what is left and the damping stops.
- Pedal up with no key held: damping starts then, at the note-off rate.
- With the pedal held through a walking line, each new note is plucked normally and replaces the previous one.

## Consequences for this synth

- `pedal_mode` defaults to let-ring.
- Release velocity and CC11 may still be used here, but SWAM's feel does not depend on them.
- The velocity curve default should be near exponent 1.7 with little or no brightness change.
- The plugin needs an octave setting whose default matches SWAM (MIDI 40 = E1).
