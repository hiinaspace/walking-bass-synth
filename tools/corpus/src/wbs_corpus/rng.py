"""Tiny seeded PRNG (SplitMix64). Implemented here so output never depends on the Python version."""

from __future__ import annotations

MASK = (1 << 64) - 1


class Rng:
    def __init__(self, seed: int) -> None:
        self.state = seed & MASK

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
        return z ^ (z >> 31)

    def uniform(self, lo: float = 0.0, hi: float = 1.0) -> float:
        return lo + (hi - lo) * (self.next_u64() >> 11) / float(1 << 53)

    def normal(self) -> float:
        """Approximately N(0, 1): sum of six uniforms (Irwin-Hall), recentred and scaled."""
        return (sum(self.uniform() for _ in range(6)) - 3.0) / 0.7071067811865476

    def randint(self, lo: int, hi: int) -> int:
        """Integer in [lo, hi] inclusive."""
        return lo + int(self.uniform() * (hi - lo + 1))

    def chance(self, p: float) -> bool:
        return self.uniform() < p
