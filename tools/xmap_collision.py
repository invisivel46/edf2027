"""Read collision header counts and root bounds from embedded XMAP models.

The retail model resource can contain multiple SSC v0x102 payloads. This reads
their headers and root bounding boxes without changing collision geometry.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import struct

from xmap import entries


@dataclass(frozen=True)
class CollisionBounds:
    center: tuple[float, float, float]
    half: tuple[float, float, float]


def ssc_entry_counts(resource: bytes) -> tuple[int, ...]:
    counts = []
    cursor = 0
    while (offset := resource.find(b"SSC\0", cursor)) >= 0:
        cursor = offset + 4
        if offset + 16 > len(resource):
            continue
        _, version, count, table = struct.unpack_from("<4I", resource, offset)
        if version != 0x102 or not 1 <= count <= 10000 or table != 24:
            continue
        if offset + table > len(resource) or count > (len(resource) - offset - table) // 12:
            continue
        counts.append(count)
    return tuple(counts)


def ssc_bounds(resource: bytes) -> tuple[tuple[CollisionBounds, ...], ...]:
    """Read validated root bounding boxes, grouped by SSC payload.

    These are broad-phase envelopes. The collision tree's leaf geometry is not
    decoded here, so a point inside an envelope need not collide.
    """
    groups = []
    cursor = 0
    while (offset := resource.find(b"SSC\0", cursor)) >= 0:
        cursor = offset + 4
        if offset + 16 > len(resource):
            continue
        _, version, count, table = struct.unpack_from("<4I", resource, offset)
        if version != 0x102 or not 1 <= count <= 10000 or table != 24:
            continue
        if offset + table > len(resource) or count > (len(resource) - offset - table) // 12:
            continue
        bounds = []
        for index in range(count):
            record = offset + table + index * 12
            tree_ref = struct.unpack_from("<I", resource, record + 4)[0]
            tree = record + tree_ref
            if tree < offset + table + count * 12 or tree > len(resource) - 36:
                break
            center = struct.unpack_from("<3f", resource, tree)
            half = struct.unpack_from("<3f", resource, tree + 16)
            radius = struct.unpack_from("<f", resource, tree + 32)[0]
            expected_radius = math.sqrt(sum(value * value for value in half))
            if (not all(math.isfinite(value) and abs(value) <= 100000
                        for value in center + half + (radius,)) or
                    any(value < 0 for value in half) or
                    abs(radius - expected_radius) >= 0.05):
                break
            bounds.append(CollisionBounds(center, half))
        if len(bounds) == count:
            groups.append(tuple(bounds))
    return tuple(groups)


def map_collision_groups(data: bytes) -> dict[str, tuple[int, ...]]:
    """Return recognized SSC entry counts for each embedded model name."""
    return {entry.name.casefold():
            ssc_entry_counts(data[entry.offset:entry.offset + entry.size])
            for entry in entries(data) if entry.name.casefold().endswith(".dxm")}


def map_collision_bounds(data: bytes) -> dict[str, tuple[tuple[CollisionBounds, ...], ...]]:
    """Return validated broad-phase envelopes for each embedded model name."""
    return {entry.name.casefold():
            ssc_bounds(data[entry.offset:entry.offset + entry.size])
            for entry in entries(data) if entry.name.casefold().endswith(".dxm")}


def collision_footprint(bounds: CollisionBounds, transform: tuple[float, ...]) -> tuple[tuple[float, float], ...]:
    """Project a local envelope through an XMAP instance's yaw."""
    x, _, z, _, yaw, _ = transform
    cx, _, cz = bounds.center
    hx, _, hz = bounds.half
    angle = math.radians(yaw)
    co, si = math.cos(angle), math.sin(angle)
    return tuple((x + px * co - pz * si, z + px * si + pz * co)
                 for px, pz in ((cx - hx, cz - hz), (cx + hx, cz - hz),
                                (cx + hx, cz + hz), (cx - hx, cz + hz)))
