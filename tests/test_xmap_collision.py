from pathlib import Path
import math
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from xmap_collision import (CollisionBounds, collision_footprint, map_collision_bounds,
                            map_collision_groups, ssc_bounds, ssc_entry_counts)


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
