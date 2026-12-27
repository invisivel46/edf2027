"""Read and move existing EDF 2017 XPTH points without changing path links."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
from pathlib import Path
import struct

from sgsl import decode, encode_literals


@dataclass(frozen=True)
class PathPoint:
    index: int
    group: int
    offset: int
    x: float
    y: float
    z: float


def points(data: bytes) -> tuple[PathPoint, ...]:
    """Read the contiguous 24-byte point records in a decoded XPTH file."""
    if len(data) < 20 or data[:4] != b"XPTH":
        raise ValueError("missing XPTH signature")
    groups, table = struct.unpack_from("<II", data, 4)
    if not 1 <= groups <= 10000 or table < 20 or table + groups * 12 + 4 > len(data):
        raise ValueError("XPTH group table outside file")
    counts = []
    for group in range(groups):
        count = struct.unpack_from("<I", data, table + group * 12 + 4)[0]
        if count > 100000:
            raise ValueError("XPTH group has too many points")
        counts.append(count)
    start = table + groups * 12 + 4
    total = sum(counts)
    if total > 100000 or total > (len(data) - start) // 24:
        raise ValueError("XPTH point table outside file")
    result = []
    index = 0
    for group, count in enumerate(counts):
        for _ in range(count):
            offset = start + index * 24
            x, y, z = struct.unpack_from("<3f", data, offset)
            if not all(math.isfinite(value) and abs(value) <= 100000 for value in (x, y, z)):
                raise ValueError(f"XPTH point {index} has invalid coordinates")
            result.append(PathPoint(index, group, offset, x, y, z))
            index += 1
    return tuple(result)


def move_points(source: Path, changes: dict[int, tuple[float, float, float]],
                expected_sha256: str) -> bytes:
    """Return an XPTH override with only selected X/Y/Z float32 fields changed."""
    compressed = source.read_bytes()
    if hashlib.sha256(compressed).hexdigest() != expected_sha256:
        raise ValueError("source XPTH SHA-256 changed; reopen it before building")
    data = bytearray(decode(compressed))
    entries = points(data)
    if not changes:
        return compressed
    if any(type(index) is not int or not 0 <= index < len(entries) for index in changes):
        raise ValueError("XPTH point index is outside the source file")
    for index, position in changes.items():
        if not isinstance(position, (tuple, list)) or len(position) != 3 or not all(type(value) in (int, float) and
                                         math.isfinite(value) and abs(value) <= 100000 for value in position):
            raise ValueError(f"XPTH point {index} needs finite X/Y/Z within +/-100000")
        struct.pack_into("<3f", data, entries[index].offset, *position)
    patched = bytes(data)
    if len(patched) != len(decode(compressed)) or len(points(patched)) != len(entries):
        raise ValueError("XPTH patch changed the point table")
    return encode_literals(patched) if compressed[:4] == b"SGSL" else patched
