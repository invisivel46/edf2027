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


def scale_axes(factor: float | list[float] | tuple[float, ...]) -> tuple[float, float, float]:
    """Accept legacy uniform factors and independent positive XYZ factors."""
    axes = (factor,) * 3 if type(factor) in (int, float) else factor
    if not isinstance(axes, (tuple, list)) or len(axes) != 3 or any(
            type(value) not in (int, float) or not math.isfinite(value) or
            not 0.25 <= value <= 4 for value in axes):
        raise ValueError("model X, Y, and Z scales must each be between 0.25 and 4")
    return tuple(float(value) for value in axes)


def scale_ssc_resource(resource: bytes, factor: float | list[float] | tuple[float, ...]) -> bytes:
    """Scale SSC vertices, planes, and broad-phase nodes without changing layout."""
    axes = scale_axes(factor)
    headers = tuple(_ssc_headers(resource))
    if not headers or tuple(map(len, ssc_bounds(resource))) != tuple(
            count for _, count, _ in headers):
        raise ValueError("model has no complete SSC collision bounds")
    if axes == (1, 1, 1):
        return resource
    nodes: set[int] = set()
    vertices: set[int] = set()
    planes: set[int] = set()
    for group, (offset, count, table) in enumerate(headers):
        ssc_triangles(resource, group, max_triangles=1)
        for part in range(count):
            record = offset + table + part * 12
            tree_ref = struct.unpack_from("<I", resource, record + 4)[0]
            stack = [record + tree_ref]
            while stack:
                node = stack.pop()
                if node in nodes:
                    continue
                nodes.add(node)
                primitive_count, primitive_ref, left_ref, right_ref = struct.unpack_from(
                    "<4I", resource, node + 36)
                if primitive_count:
                    primitive_table = node + primitive_ref
                    for index in range(primitive_count):
                        primitive = primitive_table + index * 20
                        refs = struct.unpack_from("<4i", resource, primitive)
                        vertices.update(primitive + ref for ref in refs[:3])
                        planes.add(primitive + refs[3])
                else:
                    stack.extend((node + left_ref, node + right_ref))
    if nodes & vertices or nodes & planes:
        raise ValueError("SSC nodes overlap triangle data")
    planes -= vertices  # Some retail records use a vertex as their fourth reference.
    patched = bytearray(resource)

    def scale_word(position: int, multiplier: float) -> None:
        old = struct.unpack_from("<f", resource, position)[0]
        value = old * multiplier
        if not math.isfinite(value) or abs(value) > 100000:
            raise ValueError("scaled SSC coordinate exceeds +/-100000")
        struct.pack_into("<f", patched, position, value)

    for node in nodes:
        for axis, multiplier in enumerate(axes):
            scale_word(node + axis * 4, multiplier)
            scale_word(node + 16 + axis * 4, multiplier)
        half = struct.unpack_from("<3f", patched, node + 16)
        struct.pack_into("<f", patched, node + 32,
                         math.sqrt(sum(value * value for value in half)))
    for vertex in vertices:
        for axis, multiplier in enumerate(axes):
            scale_word(vertex + axis * 4, multiplier)
    for plane in planes:
        normal = struct.unpack_from("<3f", resource, plane)
        transformed = tuple(value / multiplier for value, multiplier in zip(normal, axes))
        length = math.sqrt(sum(value * value for value in transformed))
        original_length = math.sqrt(sum(value * value for value in normal))
        if not math.isfinite(length) or length <= 1e-12 or original_length <= 1e-12:
            raise ValueError("SSC plane has an invalid transformed normal")
        multiplier = original_length / length
        struct.pack_into("<3f", patched, plane, *(value * multiplier for value in transformed))
        # Plane n·x + d = 0 follows the inverse transpose of the scale.
        scale_word(plane + 12, multiplier)
    result = bytes(patched)
    if tuple(map(len, ssc_bounds(result))) != tuple(count for _, count, _ in headers):
        raise ValueError("scaled SSC bounds failed validation")
    for group in range(len(headers)):
        ssc_triangles(result, group, max_triangles=1)
    return result


def scale_model_collision(data: bytes, name: str,
                          factor: float | list[float] | tuple[float, ...]) -> bytes:
    """Scale one embedded XMAP model's SSC collision resources in place."""
    matches = [entry for entry in entries(data) if entry.name.casefold() == name.casefold()]
    if len(matches) != 1 or not name.casefold().endswith(".dxm"):
        raise ValueError(f"XMAP model {name!r} is missing or ambiguous")
    entry = matches[0]
    resource = scale_ssc_resource(data[entry.offset:entry.offset + entry.size], factor)
    patched = bytearray(data)
    patched[entry.offset:entry.offset + entry.size] = resource
    return bytes(patched)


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
