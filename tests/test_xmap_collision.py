from pathlib import Path
import math
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from xmap_collision import (CollisionBounds, collision_footprint, map_collision_bounds,
                            map_collision_groups, ssc_bounds, ssc_entry_counts,
                            scale_ssc_resource, ssc_triangles, transform_collision_vertex)


def _ssc(count: int) -> bytes:
    data = bytearray(24 + count * 12)
    struct.pack_into("<4sIII", data, 0, b"SSC\0", 0x102, count, 24)
    return bytes(data)


def _bounded_ssc(center=(2.0, 4.0, 3.0), half=(1.0, 2.0, 2.0)) -> bytes:
    data = bytearray(104)
    struct.pack_into("<4sIII", data, 0, b"SSC\0", 0x102, 1, 24)
    struct.pack_into("<III", data, 24, 0, 28, 1)
    struct.pack_into("<3f", data, 52, *center)
    struct.pack_into("<3f", data, 68, *half)
    struct.pack_into("<f", data, 84, math.sqrt(sum(value * value for value in half)))
    return bytes(data)


def _triangle_ssc() -> bytes:
    data = bytearray(188)
    data[:104] = _bounded_ssc((0.5, 0, 0.5), (0.5, 0, 0.5))
    struct.pack_into("<4I", data, 88, 1, 52, 0, 0)
    struct.pack_into("<4iI", data, 104, 20, 36, 52, 68, 0x10000)
    for offset, vertex in zip((124, 140, 156, 172),
                              ((0, 0, 0, 1), (1, 0, 0, 1),
                               (0, 0, 1, 1), (0, 1, 0, 0))):
        struct.pack_into("<4f", data, offset, *vertex)
    return bytes(data)


def test_recognizes_multiple_collision_payloads_and_rejects_partial_headers():
    assert ssc_entry_counts(b"SGO\0" + _ssc(1) + b"padding" + _ssc(26)) == (1, 26)
    assert ssc_entry_counts(b"SSC\0\x02\x01") == ()
    invalid = bytearray(_ssc(1))
    struct.pack_into("<I", invalid, 12, 1000)
    assert ssc_entry_counts(bytes(invalid)) == ()


def test_xmap_model_names_resolve_to_collision_counts():
    data = bytearray(0x200)
    data[:4] = b"XMAP"
    struct.pack_into("<III", data, 4, 0x102, 1, 0x30)
    struct.pack_into("<III", data, 0x30, 0x40, 0xD0, 0x80)
    data[0x70:0x70 + len("Tree.Dxm\0".encode("utf-16le"))] = "Tree.Dxm\0".encode("utf-16le")
    data[0x100:0x104] = b"SGO\0"
    data[0x108:0x108 + len(_bounded_ssc())] = _bounded_ssc()
    assert map_collision_groups(bytes(data)) == {"tree.dxm": (1,)}
    assert map_collision_bounds(bytes(data)) == {
        "tree.dxm": ((CollisionBounds((2.0, 4.0, 3.0), (1.0, 2.0, 2.0)),),)}


def test_root_bounds_and_rotated_footprint():
    payload = _bounded_ssc()
    assert ssc_bounds(payload) == ((CollisionBounds((2.0, 4.0, 3.0), (1.0, 2.0, 2.0)),),)
    footprint = collision_footprint(ssc_bounds(payload)[0][0], (10, 0, 20, 0, 90, 0))
    for actual, expected in zip(footprint, ((9, 21), (9, 23), (5, 23), (5, 21))):
        assert actual == pytest.approx(expected)
    invalid = bytearray(payload)
    struct.pack_into("<f", invalid, 84, 99)
    assert ssc_bounds(bytes(invalid)) == ()


def test_triangle_tree_and_world_transform():
    mesh = ssc_triangles(_triangle_ssc())
    assert (mesh.total, mesh.parts, len(mesh.triangles)) == (1, 1, 1)
    assert mesh.triangles[0].vertices == ((0, 0, 0), (1, 0, 0), (0, 0, 1))
    assert transform_collision_vertex((1, 2, 3), (10, 4, 20, 0, 90, 0)) == pytest.approx((7, 6, 21))
    invalid = bytearray(_triangle_ssc())
    struct.pack_into("<i", invalid, 104, 1000)
    with pytest.raises(ValueError, match="outside"):
        ssc_triangles(bytes(invalid))


def test_uniform_scale_changes_vertices_bounds_and_preserves_vertex_alias():
    original = _triangle_ssc()
    scaled = scale_ssc_resource(original, 1.5)
    assert len(scaled) == len(original)
    assert ssc_triangles(scaled).triangles[0].vertices == (
        (0, 0, 0), (1.5, 0, 0), (0, 0, 1.5))
    assert ssc_bounds(scaled)[0][0].half == pytest.approx((0.75, 0, 0.75))
    assert scale_ssc_resource(original, 1) == original
    aliased = bytearray(original)
    struct.pack_into("<i", aliased, 116, 20)  # fourth ref aliases the first vertex
    assert ssc_triangles(scale_ssc_resource(bytes(aliased), 1.5)).total == 1
    assert struct.unpack_from("<f", scale_ssc_resource(bytes(aliased), 1.5), 136)[0] == 1
    with pytest.raises(ValueError, match="scale"):
        scale_ssc_resource(original, 0)


def test_axis_scale_transforms_triangle_plane_and_bounds():
    original = bytearray(_triangle_ssc())
    struct.pack_into("<4f", original, 172, 0.6, 0.8, 0, -2)
    result = scale_ssc_resource(bytes(original), [2, 1, 0.5])
    assert ssc_triangles(result).triangles[0].vertices[1] == (2, 0, 0)
    assert ssc_bounds(result)[0][0].half == pytest.approx((1, 0, 0.25))
    plane = struct.unpack_from("<4f", result, 172)
    assert plane == pytest.approx((0.3 / math.hypot(0.3, 0.8),
                                   0.8 / math.hypot(0.3, 0.8), 0,
                                   -2 / math.hypot(0.3, 0.8)))
