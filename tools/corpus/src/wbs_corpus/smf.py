"""Minimal Standard MIDI File (format 0) writer and reader. Single track, 480 PPQ."""

from __future__ import annotations

from dataclasses import dataclass

PPQ = 480


@dataclass(frozen=True)
class Ev:
    """A channel or meta event at an absolute tick. `prio` orders events on the same tick."""

    tick: int
    prio: int
    data: bytes


# Same-tick ordering: note-offs, then controllers, then note-ons.
P_OFF, P_CC, P_ON = 0, 1, 2


def note_on(tick: int, note: int, vel: int, ch: int = 0) -> Ev:
    assert 0 <= note < 128 and 1 <= vel < 128
    return Ev(tick, P_ON, bytes([0x90 | ch, note, vel]))


def note_off(tick: int, note: int, vel: int, ch: int = 0) -> Ev:
    assert 0 <= note < 128 and 0 <= vel < 128
    return Ev(tick, P_OFF, bytes([0x80 | ch, note, vel]))


def cc(tick: int, num: int, val: int, ch: int = 0) -> Ev:
    assert 0 <= num < 128 and 0 <= val < 128
    return Ev(tick, P_CC, bytes([0xB0 | ch, num, val]))


def vlq(n: int) -> bytes:
    assert n >= 0
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def meta(kind: int, payload: bytes) -> bytes:
    return bytes([0xFF, kind]) + vlq(len(payload)) + payload


def write_smf(name: str, tempo_us: int, events: list[Ev]) -> bytes:
    """Serialise events (any order) to a format-0 SMF with a name, tempo and 4/4 header."""
    head = [
        meta(0x03, name.encode("ascii")),
        meta(0x51, tempo_us.to_bytes(3, "big")),
        meta(0x58, bytes([4, 2, 24, 8])),
    ]
    body = b"".join(b"\x00" + h for h in head)
    last = 0
    for e in sorted(events, key=lambda e: (e.tick, e.prio, e.data)):
        body += vlq(e.tick - last) + e.data
        last = e.tick
    body += b"\x00" + meta(0x2F, b"")
    return (
        b"MThd"
        + (6).to_bytes(4, "big")
        + (0).to_bytes(2, "big")
        + (1).to_bytes(2, "big")
        + PPQ.to_bytes(2, "big")
        + b"MTrk"
        + len(body).to_bytes(4, "big")
        + body
    )


@dataclass
class Parsed:
    ppq: int
    ntrks: int
    tempo_us: int | None
    events: list[tuple[int, bytes]]  # (absolute tick, raw channel-message bytes)


def read_smf(data: bytes) -> Parsed:
    """Parse the subset this project writes (running status is not used)."""
    assert data[:4] == b"MThd" and int.from_bytes(data[4:8], "big") == 6
    fmt = int.from_bytes(data[8:10], "big")
    ntrks = int.from_bytes(data[10:12], "big")
    ppq = int.from_bytes(data[12:14], "big")
    assert fmt == 0 and data[14:18] == b"MTrk"
    length = int.from_bytes(data[18:22], "big")
    p, end, tick = 22, 22 + length, 0
    tempo = None
    evs: list[tuple[int, bytes]] = []
    while p < end:
        d = 0
        while True:
            b = data[p]
            p += 1
            d = (d << 7) | (b & 0x7F)
            if not b & 0x80:
                break
        tick += d
        st = data[p]
        if st == 0xFF:
            kind = data[p + 1]
            ln = data[p + 2]
            assert ln < 0x80
            payload = data[p + 3 : p + 3 + ln]
            if kind == 0x51:
                tempo = int.from_bytes(payload, "big")
            p += 3 + ln
        else:
            n = 2
            assert st & 0x80 and (st & 0xF0) in (0x80, 0x90, 0xB0), hex(st)
            evs.append((tick, data[p : p + 1 + n]))
            p += 1 + n
    assert p == end
    return Parsed(ppq, ntrks, tempo, evs)
