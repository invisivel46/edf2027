"""Parse completed in-game groundscan blocks for Map Lab previews."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re


@dataclass(frozen=True)
class CollisionSample:
    x: float
    z: float
    hit: bool
    y: float


@dataclass(frozen=True)
class CollisionScan:
    x: float
    z: float
    radius: float
    base_y: float
    samples: tuple[CollisionSample, ...]


@dataclass(frozen=True)
class CollisionChange:
    x: float
    z: float
    kind: str
    delta_y: float | None


def compare_collision_scans(baseline: CollisionScan, edited: CollisionScan,
                            tolerance: float = 0.05) -> tuple[CollisionChange, ...]:
    """Compare two scans made with the same grid and sweep origin."""
    if (len(baseline.samples) != 49 or len(edited.samples) != 49 or
            any(abs(a - b) > 0.01 for a, b in zip(
                (baseline.x, baseline.z, baseline.radius, baseline.base_y),
                (edited.x, edited.z, edited.radius, edited.base_y))) or
            not math.isfinite(tolerance) or tolerance < 0):
        raise ValueError("collision scans need the same 7×7 center, radius, and base Y")
    result = []
    for before, after in zip(baseline.samples, edited.samples):
        if abs(before.x - after.x) > 0.03 or abs(before.z - after.z) > 0.03:
            raise ValueError("collision scans have different sample positions")
        delta = after.y - before.y if before.hit and after.hit else None
        kind = ("added" if after.hit else "same") if not before.hit else (
            "removed" if not after.hit else
            "raised" if delta > tolerance else
            "lowered" if delta < -tolerance else "same")
        result.append(CollisionChange(after.x, after.z, kind, delta))
    return tuple(result)


_NUMBER = r"([-+]?(?:\d+(?:\.\d*)?|\.\d+))"
_BEGIN = re.compile(r"groundscan: begin x=" + _NUMBER + r" z=" + _NUMBER +
                    r" radius=" + _NUMBER + r" base_y=" + _NUMBER + r" n=7\b")
_SAMPLE = re.compile(r"groundscan: sample x=" + _NUMBER + r" z=" + _NUMBER +
                     r" hit=(yes|no) y=" + _NUMBER + r"\b")
_END = re.compile(r"groundscan: end samples=(\d+) hits=(\d+)\b")


def collision_scans(log: str) -> tuple[CollisionScan, ...]:
    """Return every complete 7×7 scan, ignoring interrupted or invalid blocks."""
    complete = []
    header = None
    samples: list[CollisionSample] = []
    for line in log.splitlines():
        if match := _BEGIN.search(line):
            values = tuple(map(float, match.groups()))
            header = values if (all(math.isfinite(value) for value in values) and
                                -100000 <= values[0] <= 100000 and
                                -100000 <= values[1] <= 100000 and
                                1 <= values[2] <= 300) else None
            samples = []
        elif header is not None and (match := _SAMPLE.search(line)):
            x, z, word, y = match.groups()
            values = (float(x), float(z), float(y))
            if len(samples) < 49 and all(math.isfinite(value) for value in values):
                samples.append(CollisionSample(values[0], values[1], word == "yes", values[2]))
        elif header is not None and (match := _END.search(line)):
            count, hits = map(int, match.groups())
            if (count == 49 and len(samples) == 49 and
                    hits == sum(sample.hit for sample in samples) and
                    all(abs(sample.x - (header[0] + header[2] * ((index % 7) - 3) / 3)) < 0.03 and
                        abs(sample.z - (header[1] + header[2] * ((index // 7) - 3) / 3)) < 0.03
                        for index, sample in enumerate(samples))):
                complete.append(CollisionScan(*header, tuple(samples)))
            header = None
            samples = []
    return tuple(complete)


def latest_collision_scan(log: str) -> CollisionScan | None:
    """Return the last complete 7×7 scan, ignoring interrupted later scans."""
    scans = collision_scans(log)
    return scans[-1] if scans else None
