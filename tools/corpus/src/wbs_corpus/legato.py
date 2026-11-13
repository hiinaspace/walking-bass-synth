"""Legato probe grids: overlapping note pairs, chains and trills for measuring how SWAM Double
Bass turns overlaps into slides, bends, hammer-ons and re-plucks.

Every grid is a list of `Case`s laid end to end (tempo 480000 us/quarter, so 1 tick = 1 ms).
`tools/swam/legato.py` rebuilds the same case list to know where each case sits in the render,
so a case's `meta` is the analysis key and must be deterministic.

Pitches are written (SWAM convention): 40 sounds E1.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .smf import Ev, cc, note_off, note_on

LEAD_IN = 1000
OFF_VEL = 64
INTERVALS = tuple(i for i in range(-12, 13) if i)
VELS = (1, 5, 10, 20, 30, 45, 60, 80, 100, 127)
H_DEFAULT = 52  # E2 written (sounds E2), room for -12


@dataclass
class Note:
    pitch: int
    on: int  # ms from case start
    off: int
    vel: int
    off_vel: int = OFF_VEL


@dataclass
class Case:
    id: str
    meta: dict
    notes: list[Note]
    length: int  # ms, including the tail
    ccs: list[tuple[int, int, int]] = field(default_factory=list)  # (ms, controller, value)


def pair(
    cid: str,
    ph: int,
    vh: int,
    ps: int,
    vs: int,
    dt: int = 400,
    s_hold: int = 1600,
    h_end: int | None = None,
    length: int = 3000,
    s_off_vel: int = OFF_VEL,
    h_off_vel: int = OFF_VEL,
    ccs: list[tuple[int, int, int]] | None = None,
    **extra,
) -> Case:
    """Held note H at 0, second note S at `dt`, S released `s_hold` ms later; H released at
    `h_end` (default 400 ms after S's release; may be before S's, which makes it a release test)."""
    s_off = dt + s_hold
    h_off = s_off + 400 if h_end is None else h_end
    meta = dict(ph=ph, vh=vh, ps=ps, vs=vs, dt=dt, s_off=s_off, h_off=h_off, iv=ps - ph, **extra)
    return Case(
        cid,
        meta,
        [Note(ph, 0, h_off, vh, h_off_vel), Note(ps, dt, s_off, vs, s_off_vel)],
        max(length, h_off + 600, s_off + 600),
        ccs or [],
    )


def vel_up() -> list[Case]:
    return [
        pair(f"iv{iv:+d}_vs{vs}", H_DEFAULT, 100, H_DEFAULT + iv, vs)
        for iv in INTERVALS
        if iv > 0
        for vs in VELS
    ]


def vel_down() -> list[Case]:
    return [
        pair(f"iv{iv:+d}_vs{vs}", H_DEFAULT, 100, H_DEFAULT + iv, vs)
        for iv in INTERVALS
        if iv < 0
        for vs in VELS
    ]


# Shorter cases for the later grids: S held 1000 ms, 2400 ms per case.
SHORT = dict(s_hold=1000, length=2400)
VS_FINE = (1, 5, 10, 20, 30, 40, 50, 60, 70, 80, 100, 127)


def vel_held() -> list[Case]:
    """Relative or absolute velocity threshold: held velocity x second velocity, +2 and -2."""
    return [
        pair(f"iv{iv:+d}_vh{vh}_vs{vs}", H_DEFAULT, vh, H_DEFAULT + iv, vs, **SHORT)
        for iv in (2, -2)
        for vh in (20, 50, 80, 110, 127)
        for vs in VS_FINE
    ]


REG_H = (40, 42, 44, 45, 46, 47, 48, 49, 50, 52, 53, 54, 55, 56, 57, 58, 60, 62, 64, 66)
REG_IV = (-12, -7, -5, -4, -3, -2, -1, 1, 2, 3, 4, 5, 7, 12)


def register(vs: int = 10, hs=REG_H) -> list[Case]:
    """Held pitch x interval at one second velocity: which targets share the held note's string."""
    return [
        pair(f"h{ph}_iv{iv:+d}_vs{vs}", ph, 100, ph + iv, vs, **SHORT)
        for ph in hs
        for iv in REG_IV
        if ph + iv >= 40
    ]


def register_vel() -> list[Case]:
    """The same map at second velocities 30 and 60, for a few held pitches."""
    return [c for vs in (30, 60) for c in register(vs, hs=(45, 50, 52, 57))]


def register_dense() -> list[Case]:
    """Every held pitch E1..F#3 against every target from -8 to +9 semitones (velocity 20):
    the full same-string window per held pitch."""
    return [
        pair(f"h{ph}_iv{iv:+d}_vs20", ph, 100, ph + iv, 20, dt=400, s_hold=800, length=2200)
        for ph in range(40, 67)
        for iv in range(-8, 10)
        if iv and ph + iv >= 40
    ]


def threshold() -> list[Case]:
    """Fine velocity steps around the slide/pluck boundary, for held velocities 40, 70, 100,
    127, +2 and -2 (written 52)."""
    return [
        pair(f"iv{iv:+d}_vh{vh}_vs{vs}", H_DEFAULT, vh, H_DEFAULT + iv, vs, **SHORT)
        for iv in (2, -2)
        for vh in (40, 70, 100, 127)
        for vs in range(40, 72, 2)
    ]


def threshold_reg() -> list[Case]:
    """The slide/pluck velocity boundary by held pitch (+2, held velocity 100, velocity 36..92)."""
    return [
        pair(f"h{ph}_iv+2_vs{vs}", ph, 100, ph + 2, vs, **SHORT)
        for ph in (41, 45, 48, 50, 52, 55, 57, 60, 64)
        for vs in range(36, 94, 4)
    ]


def shape() -> list[Case]:
    """Slow slides over larger spans for the pitch-curve shape (velocity 1, 5, 10)."""
    spans = ((40, 4), (40, 7), (44, 7), (47, -7), (52, 4), (52, -3), (60, 4), (60, -4))
    return [
        pair(f"h{ph}_iv{iv:+d}_vs{vs}", ph, 100, ph + iv, vs, dt=400, s_hold=1800, length=3200)
        for ph, iv in spans
        for vs in (1, 5, 10)
    ]


def timing_long() -> list[Case]:
    """Long held notes: when does the slide stop being offered (held at 100 and at 40)."""
    return [
        pair(
            f"dt{dt}_vh{vh}_vs{vs}",
            H_DEFAULT,
            vh,
            H_DEFAULT + 2,
            vs,
            dt=dt,
            s_hold=900,
            length=dt + 1800,
        )
        for dt in (1200, 1500, 1800, 2100, 2500, 3000, 4000)
        for vh in (100, 40)
        for vs in (5, 10, 20, 40)
    ]


def timing() -> list[Case]:
    """Time since the held note started."""
    return [
        pair(f"dt{dt}_iv{iv:+d}_vs{vs}", H_DEFAULT, 100, H_DEFAULT + iv, vs, dt=dt, **SHORT)
        for dt in (50, 100, 200, 400, 800, 1200, 2000)
        for iv in (2, -2, 7)
        for vs in (5, 20, 40)
    ]


def gap_overlap() -> list[Case]:
    """Held key released `ov` ms after the second key goes down (negative = before it)."""
    cs = []
    for iv in (2, 7):
        for vs in (10, 40, 100):
            for ov in (-300, -150, -80, -40, -20, -5, 0, 5, 20, 50, 150, 600):
                dt = 400
                cs.append(
                    pair(
                        f"ov{ov:+d}_iv{iv:+d}_vs{vs}",
                        H_DEFAULT,
                        100,
                        H_DEFAULT + iv,
                        vs,
                        dt=dt,
                        s_hold=1000,
                        h_end=dt + ov,
                        length=2400,
                    )
                )
    return cs


def release_s() -> list[Case]:
    """Second key released first (while the held key stays down), after a slide or a pluck."""
    cs = []
    for iv in (2, -2, 7):
        for vs in (10, 40, 100):
            for hold in (60, 120, 250, 500, 1000):
                dt = 400
                cs.append(
                    pair(
                        f"hold{hold}_iv{iv:+d}_vs{vs}",
                        H_DEFAULT,
                        100,
                        H_DEFAULT + iv,
                        vs,
                        dt=dt,
                        s_hold=hold,
                        h_end=dt + hold + 1200,
                        length=dt + hold + 1900,
                    )
                )
    return cs


def release_vel() -> list[Case]:
    """How the second key's release velocity (and the sustain pedal) shape the return to the
    held note: second key held 500 ms, then released at velocity 1..127; held key stays down."""
    cs = []
    for iv in (2, -2):
        for vs in (10, 40):
            for ov in (1, 20, 64, 127):
                cs.append(
                    pair(
                        f"offv{ov}_iv{iv:+d}_vs{vs}",
                        H_DEFAULT,
                        100,
                        H_DEFAULT + iv,
                        vs,
                        dt=400,
                        s_hold=500,
                        h_end=2600,
                        length=3200,
                        s_off_vel=ov,
                    )
                )
            cs.append(
                pair(
                    f"pedal_iv{iv:+d}_vs{vs}",
                    H_DEFAULT,
                    100,
                    H_DEFAULT + iv,
                    vs,
                    dt=400,
                    s_hold=500,
                    h_end=2600,
                    length=3200,
                    ccs=[(100, 64, 127), (3000, 64, 0)],
                )
            )
    return cs


def gap_fine() -> list[Case]:
    """Gap/overlap tolerance in 5 ms steps (negative = the held key is already up)."""
    return [
        pair(
            f"ov{ov:+d}_iv{iv:+d}_vs{vs}",
            H_DEFAULT,
            100,
            H_DEFAULT + iv,
            vs,
            dt=400,
            s_hold=1000,
            h_end=400 + ov,
            length=2400,
        )
        for iv in (2, -2)
        for vs in (10, 30)
        for ov in (-30, -20, -15, -10, -7, -5, -3, -1, 0, 3, 5, 10)
    ]


def solo() -> list[Case]:
    """Single notes held 3 s, for the level a slide should be compared with."""
    return [
        _seq(f"solo_{p}_v{v}", [(p, 400, 3400, v)], 4400)
        for p, v in ((52, 100), (54, 100), (50, 100), (52, 40), (56, 100), (49, 100))
    ]


def adv() -> list[Case]:
    """Wider targets (+3..+9) from three held notes at velocity 20, for the parameter renders
    that change Advanced Legato and the pizzicato polyphony mode."""
    return [
        pair(f"h{ph}_iv{iv:+d}_vs20", ph, 100, ph + iv, 20, dt=400, s_hold=800, length=2200)
        for ph in (50, 52, 55)
        for iv in range(3, 10)
    ]


def params() -> list[Case]:
    """Small grid for the SWAM-parameter renders."""
    return [
        pair(f"iv{iv:+d}_vs{vs}", H_DEFAULT, 100, H_DEFAULT + iv, vs, **SHORT)
        for iv in (2, -2, 4)
        for vs in (1, 5, 10, 20, 30, 40)
    ]


def val_vel() -> list[Case]:
    """Slide/pluck velocity boundary per register: held 50..62 (velocity 100), +2 and -2 (+1
    at 55, 59), second velocity 30..90, held note 800 ms old. Plus young held notes."""
    cs = []
    for ph in (50, 55, 57, 59, 62):
        for iv in (2, -2, 1, -1):
            for vs in (35, 45, 50, 52, 55, 58, 62, 70, 85):
                cs.append(pair(f"h{ph}_iv{iv:+d}_vs{vs}", ph, 100, ph + iv, vs, dt=800, **SHORT))
    for ph in (52, 55, 59):
        for vs in (20, 40, 50, 60, 76):
            for dt in (60, 100, 150):
                cs.append(pair(f"y{ph}_dt{dt}_vs{vs}", ph, 80, ph + 2, vs, dt=dt, **SHORT))
    return cs


def val_wide() -> list[Case]:
    """Soft keys at wider intervals inside the string window (G and D strings), and where the
    window ends: held 55, 60, 63 (velocity 90), intervals -7..+14, second velocity 2 and 12."""
    cs = []
    for ph, ivs in ((55, range(-7, 9)), (60, range(-7, 15)), (63, range(-8, 12))):
        for iv in ivs:
            if iv == 0:
                continue
            for vs in (2, 12):
                cs.append(
                    pair(f"h{ph}_iv{iv:+d}_vs{vs}", ph, 90, ph + iv, vs, dt=600, s_hold=1400,
                         length=2800)
                )
    return cs


def val_age() -> list[Case]:
    """Held-note age 1.5..6 s (key still down), soft second key, held velocity 100/40."""
    cs = []
    for ph in (52, 62):
        for vh in (100, 40):
            for vs in (10, 40):
                for dt in (1500, 2000, 2400, 2800, 3300, 4000, 6000):
                    cs.append(
                        pair(f"h{ph}_dt{dt}_vh{vh}_vs{vs}", ph, vh, ph + 2, vs, dt=dt,
                             s_hold=900, length=dt + 1800)
                    )
    return cs


def val_gap() -> list[Case]:
    """Held key released 5..120 ms before the second key; held note 340 ms or 1 s old; with
    and without the sustain pedal (pedal down from before H until after both)."""
    cs = []
    for dt in (340, 1000):
        for ped in (0, 1):
            for iv in (2, -2):
                for ov in (-120, -60, -45, -30, -20, -10, -5, 0):
                    cs.append(
                        pair(f"dt{dt}_p{ped}_iv{iv:+d}_ov{ov:+d}", 53, 81, 53 + iv, 28, dt=dt,
                             s_hold=900, h_end=dt + ov, length=dt + 1900,
                             ccs=[(0, 64, 127), (dt + 1000, 64, 0)] if ped else None)
                    )
    return cs


def val_age2() -> list[Case]:
    """Held-note age limit again, with the held key released shortly after the second key
    (as in random test pairs) against held until after it; several pitches and velocities."""
    cs = []
    for ph, vh, iv, vs, dt in ((47, 86, 2, 3, 2460), (67, 100, 3, 4, 2460), (50, 93, 2, 15, 2910),
                               (55, 62, -1, 22, 2630), (66, 99, 2, 39, 2550)):
        for tag, s_hold, h_after in (("short", 1100, 130), ("long", 1100, -1)):
            h_end = dt + h_after if h_after > 0 else None
            cs.append(
                pair(f"r{ph}_iv{iv:+d}_vs{vs}_dt{dt}_{tag}", ph, vh, ph + iv, vs, dt=dt,
                     s_hold=s_hold, h_end=h_end, length=dt + 2000)
            )
    for ph in (47, 50, 55, 62):
        for vs in (3, 15, 39):
            for dt in (2100, 2460, 3000):
                cs.append(
                    pair(f"q{ph}_vs{vs}_dt{dt}", ph, 90, ph + 2, vs, dt=dt, s_hold=1000,
                         length=dt + 1800)
                )
    return cs


def _seq(cid, notes, length, ccs=None, **meta):
    return Case(cid, dict(kind="seq", **meta), [Note(*n) for n in notes], length, ccs or [])


def chains() -> list[Case]:
    """Three- and four-note overlapping chains (each note-on 350 ms after the last, each held
    until 150 ms after the next note-on) and trills (two pitches alternating with 30 ms
    overlap), with and without the sustain pedal."""
    cs: list[Case] = []
    base = H_DEFAULT
    chain_defs = {
        "up2": (0, 2, 4),
        "upd": (0, 2, 1),
        "dn2": (0, -2, -3),
        "wide": (0, 2, 9),
        "up4": (0, 1, 2, 3),
    }
    for name, offs in chain_defs.items():
        for vels in ((100, 20, 20, 20), (100, 20, 90, 20), (100, 90, 20, 20), (60, 15, 15, 15)):
            v = vels[: len(offs)]
            if name == "up4" and v != vels[:4]:
                continue
            step = 350
            notes = []
            for i, (o, vv) in enumerate(zip(offs, v, strict=True)):
                on = 300 + i * step
                off = on + step + 150 if i < len(offs) - 1 else on + 900
                notes.append((base + o, on, off, vv))
            cs.append(
                _seq(
                    f"chain_{name}_v{'-'.join(map(str, v))}",
                    notes,
                    notes[-1][2] + 900,
                    step=step,
                )
            )
    for period in (80, 120, 200, 350):
        for vv in (20, 50, 90):
            for iv in (2, 1, 4):
                notes = []
                on = 300
                for i in range(8):
                    p = base + (iv if i % 2 else 0)
                    v = 100 if i == 0 else vv
                    notes.append((p, on, on + period + 30, v))
                    on += period
                cs.append(_seq(f"trill_p{period}_iv{iv}_v{vv}", notes, on + 900, period=period))
    for vv in (20, 90):
        notes = [(base, 300, 700, 100), (base + 2, 650, 1050, vv), (base + 4, 1000, 1400, vv)]
        cs.append(
            _seq(
                f"pedal_chain_v{vv}",
                notes,
                2600,
                ccs=[(100, 64, 127), (2000, 64, 0)],
            )
        )
        notes = []
        on = 300
        for i in range(8):
            notes.append((base + (2 if i % 2 else 0), on, on + 150, 100 if i == 0 else vv))
            on += 120
        cs.append(
            _seq(f"pedal_trill_v{vv}", notes, on + 1200, ccs=[(100, 64, 127), (on + 400, 64, 0)])
        )
    return cs


GRIDS = {
    "grid_ls_vel_up": (vel_up, "pairs"),
    "grid_ls_vel_down": (vel_down, "pairs"),
    "grid_ls_vel_held": (vel_held, "pairs"),
    "grid_ls_reg": (register, "pairs"),
    "grid_ls_reg_vel": (register_vel, "pairs"),
    "grid_ls_reg_dense": (register_dense, "pairs"),
    "grid_ls_time": (timing, "pairs"),
    "grid_ls_thresh": (threshold, "pairs"),
    "grid_ls_shape": (shape, "pairs"),
    "grid_ls_thresh_reg": (threshold_reg, "pairs"),
    "grid_ls_time_long": (timing_long, "pairs"),
    "grid_ls_gap": (gap_overlap, "pairs"),
    "grid_ls_rel": (release_s, "pairs"),
    "grid_ls_reloff": (release_vel, "pairs"),
    "grid_ls_params": (params, "pairs"),
    "grid_ls_adv": (adv, "pairs"),
    "grid_ls_gap_fine": (gap_fine, "pairs"),
    "grid_ls_val_vel": (val_vel, "pairs"),
    "grid_ls_val_wide": (val_wide, "pairs"),
    "grid_ls_val_age": (val_age, "pairs"),
    "grid_ls_val_gap": (val_gap, "pairs"),
    "grid_ls_val_age2": (val_age2, "pairs"),
    "grid_ls_solo": (solo, "seq"),
    "grid_ls_chain": (chains, "seq"),
}


def layout(cases: list[Case]) -> list[tuple[Case, int]]:
    """(case, start ms) pairs."""
    out, t = [], LEAD_IN
    for c in cases:
        out.append((c, t))
        t += c.length
    return out


def events(cases: list[Case]) -> list[Ev]:
    ev: list[Ev] = []
    for c, t0 in layout(cases):
        for n in c.notes:
            ev.append(note_on(t0 + n.on, n.pitch, n.vel))
            ev.append(note_off(t0 + n.off, n.pitch, n.off_vel))
        for t, num, val in c.ccs:
            ev.append(cc(t0 + t, num, val))
    return ev
