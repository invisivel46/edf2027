"""Read collision headers, bounds and triangles from embedded XMAP models.

The retail model resource can contain multiple SSC v0x102 payloads. This reads
their geometry for previews without changing the collision resource.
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


@dataclass(frozen=True)
class CollisionTriangle:
    vertices: tuple[tuple[float, float, float], ...]
    part: int


@dataclass(frozen=True)
class CollisionMesh:
    triangles: tuple[CollisionTriangle, ...]
    total: int
    parts: int


def _ssc_headers(resource: bytes):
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
        yield offset, count, table


def ssc_entry_counts(resource: bytes) -> tuple[int, ...]:
    return tuple(count for _, count, _ in _ssc_headers(resource))


def ssc_bounds(resource: bytes) -> tuple[tuple[CollisionBounds, ...], ...]:
    """Read validated root bounding boxes, grouped by SSC payload.

    These are broad-phase envelopes. The collision tree's leaf geometry is not
    decoded here, so a point inside an envelope need not collide.
    """
    groups = []
    for offset, count, table in _ssc_headers(resource):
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


def ssc_triangles(resource: bytes, group_index: int = 0,
                  max_triangles: int = 3000) -> CollisionMesh:
    """Sample triangle vertices from one SSC payload for a read-only preview."""
    headers = tuple(_ssc_headers(resource))
    if type(group_index) is not int or not 0 <= group_index < len(headers):
        raise ValueError("SSC payload group is unavailable")
    if type(max_triangles) is not int or not 1 <= max_triangles <= 10000:
        raise ValueError("triangle preview limit must be 1..10000")
    offset, count, table = headers[group_index]
    records = [offset + table + index * 12 for index in range(count)]
    expected = [struct.unpack_from("<I", resource, record + 8)[0] for record in records]
    total = sum(expected)
    if total > 2_000_000:
        raise ValueError("SSC triangle count exceeds preview limit")
    stride = max(1, math.ceil(total / max_triangles))
    triangles = []
    visited_triangles = 0
    for part, record in enumerate(records):
        tree_ref = struct.unpack_from("<I", resource, record + 4)[0]
        stack = [record + tree_ref]
        seen_nodes = set()
        part_triangles = 0
        while stack:
            node = stack.pop()
            if node in seen_nodes or len(seen_nodes) > 100000 or node > len(resource) - 52:
                raise ValueError("SSC collision tree has an invalid node")
            seen_nodes.add(node)
            primitive_count, primitive_ref, left_ref, right_ref = struct.unpack_from(
                "<4I", resource, node + 36)
            if primitive_count:
                primitive_table = node + primitive_ref
                if (primitive_count > expected[part] or primitive_table > len(resource) or
                        primitive_count > (len(resource) - primitive_table) // 20):
                    raise ValueError("SSC collision triangle table is outside the resource")
                for index in range(primitive_count):
                    primitive = primitive_table + index * 20
                    refs = struct.unpack_from("<4i", resource, primitive)
                    targets = [primitive + ref for ref in refs]
                    if any(target < 0 or target > len(resource) - 16 for target in targets):
                        raise ValueError("SSC collision triangle points outside the resource")
                    if visited_triangles % stride == 0:
                        points = [struct.unpack_from("<4f", resource, target) for target in targets[:3]]
                        if any(not all(math.isfinite(value) and abs(value) <= 100000
                                       for value in point) or abs(point[3] - 1) > 0.01
                               for point in points):
                            raise ValueError("SSC collision triangle has invalid vertices")
                        triangles.append(CollisionTriangle(tuple(point[:3] for point in points), part))
                    visited_triangles += 1
                    part_triangles += 1
            else:
                if left_ref == 0 or right_ref == 0:
                    raise ValueError("SSC collision tree has empty child pointers")
                stack.extend((node + left_ref, node + right_ref))
        if part_triangles != expected[part]:
            raise ValueError("SSC collision triangle count disagrees with its header")
    return CollisionMesh(tuple(triangles), total, count)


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


def model_collision_mesh(data: bytes, name: str, group_index: int = 0,
                         max_triangles: int = 3000) -> CollisionMesh:
    matches = [entry for entry in entries(data) if entry.name.casefold() == name.casefold()]
    if len(matches) != 1:
        raise ValueError(f"XMAP model {name!r} is missing or ambiguous")
    entry = matches[0]
    return ssc_triangles(data[entry.offset:entry.offset + entry.size], group_index, max_triangles)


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


def transform_collision_vertex(vertex: tuple[float, float, float],
                               transform: tuple[float, ...]) -> tuple[float, float, float]:
    x, y, z, _, yaw, _ = transform
    px, py, pz = vertex
    angle = math.radians(yaw)
    co, si = math.cos(angle), math.sin(angle)
    return x + px * co - pz * si, y + py, z + px * si + pz * co
