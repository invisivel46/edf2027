"""Read and edit existing EDF 2017 XPTH points and validated path links."""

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
    label: str | None = None


@dataclass(frozen=True)
class PathLink:
    source: int
    target: int
    slot: int
    offset: int


def _label(data: bytes, site: int, payload_start: int) -> str | None:
    """Read a bounded UTF-16 label from a signed, site-relative XPTH pointer."""
    relative = struct.unpack_from("<i", data, site)[0]
    offset = site + relative
    if offset < payload_start or offset >= len(data) - 1 or offset % 2:
        return None
    chars = []
    for position in range(offset, min(len(data) - 1, offset + 128), 2):
        unit = struct.unpack_from("<H", data, position)[0]
        if unit == 0:
            return "".join(chars) or None
        if unit < 32 or 0xD800 <= unit <= 0xDFFF:
            return None
        chars.append(chr(unit))
    return None


def group_labels(data: bytes) -> tuple[str | None, ...]:
    """Return group names that point to readable text in the XPTH payload."""
    entries = points(data)
    groups, table = struct.unpack_from("<II", data, 4)
    payload_start = entries[-1].offset + 24 if entries else table + groups * 12 + 4
    return tuple(_label(data, table + group * 12, payload_start) for group in range(groups))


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
            result.append(PathPoint(index, group, offset, x, y, z,
                                    _label(data, offset + 20, start + total * 24)))
            index += 1
    return tuple(result)


def links(data: bytes) -> tuple[PathLink, ...]:
    """Read link slots whose relative pointer resolves to an XPTH point.

    Some slots lead to other record types, including text. They are deliberately
    omitted until their meaning is known.
    """
    entries = points(data)
    addresses = {point.offset: point.index for point in entries}
    end = entries[-1].offset + 24 if entries else 0
    groups, table = struct.unpack_from("<II", data, 4)
    names = []
    for group in range(groups):
        site = table + group * 12
        if _label(data, site, end):
            names.append(site + struct.unpack_from("<i", data, site)[0])
    for point in entries:
        if point.label:
            site = point.offset + 20
            names.append(site + struct.unpack_from("<i", data, site)[0])
    first_name = min(names) if names else len(data)
    result = []
    for point in entries:
        relative, count = struct.unpack_from("<II", data, point.offset + 12)
        start = point.offset + 12 + relative
        if count > 100 or start < end or start >= first_name or start + count * 4 > len(data):
            continue
        for slot_index in range(count):
            offset = start + slot_index * 4
            if offset + 4 > first_name:
                break
            delta = struct.unpack_from("<i", data, offset)[0]
            target = addresses.get(offset + 4 + delta)
            if target is not None:
                result.append(PathLink(point.index, target, slot_index, offset))
    return tuple(result)


def move_points(source: Path, changes: dict[int, tuple[float, float, float]],
                expected_sha256: str,
                link_changes: dict[tuple[int, int], int] | None = None) -> bytes:
    """Return an XPTH override with selected coordinates and resolved link slots changed."""
    compressed = source.read_bytes()
    if hashlib.sha256(compressed).hexdigest() != expected_sha256:
        raise ValueError("source XPTH SHA-256 changed; reopen it before building")
    data = bytearray(decode(compressed))
    entries = points(data)
    links_by_slot = {(link.source, link.slot): link for link in links(data)}
    link_changes = link_changes or {}
    if not changes and not link_changes:
        return compressed
    if any(type(index) is not int or not 0 <= index < len(entries) for index in changes):
        raise ValueError("XPTH point index is outside the source file")
    for index, position in changes.items():
        if not isinstance(position, (tuple, list)) or len(position) != 3 or not all(type(value) in (int, float) and
                                         math.isfinite(value) and abs(value) <= 100000 for value in position):
            raise ValueError(f"XPTH point {index} needs finite X/Y/Z within +/-100000")
        struct.pack_into("<3f", data, entries[index].offset, *position)
    for key, target in link_changes.items():
        if key not in links_by_slot or type(target) is not int or not 0 <= target < len(entries):
            raise ValueError("XPTH link change needs a resolved source slot and target point")
        link = links_by_slot[key]
        delta = entries[target].offset - (link.offset + 4)
        struct.pack_into("<i", data, link.offset, delta)
    patched = bytes(data)
    if len(patched) != len(decode(compressed)) or len(points(patched)) != len(entries):
        raise ValueError("XPTH patch changed the point table")
    patched_links = {(link.source, link.slot): link.target for link in links(patched)}
    if any(patched_links.get(key) != target for key, target in link_changes.items()):
        raise ValueError("XPTH patch did not preserve the edited link targets")
    return encode_literals(patched) if compressed[:4] == b"SGSL" else patched
