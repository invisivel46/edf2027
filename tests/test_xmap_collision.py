from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from xmap_collision import map_collision_groups, ssc_entry_counts


def _ssc(count: int) -> bytes:
    data = bytearray(24 + count * 12)
    struct.pack_into("<4sIII", data, 0, b"SSC\0", 0x102, count, 24)
    return bytes(data)


def test_recognizes_multiple_collision_payloads_and_rejects_partial_headers():
    assert ssc_entry_counts(b"SGO\0" + _ssc(1) + b"padding" + _ssc(26)) == (1, 26)
    assert ssc_entry_counts(b"SSC\0\x02\x01") == ()
    invalid = bytearray(_ssc(1))
    struct.pack_into("<I", invalid, 12, 1000)
    assert ssc_entry_counts(bytes(invalid)) == ()


def test_xmap_model_names_resolve_to_collision_counts():
    data = bytearray(0x180)
    data[:4] = b"XMAP"
    struct.pack_into("<III", data, 4, 0x102, 1, 0x30)
    struct.pack_into("<III", data, 0x30, 0x40, 0xD0, 0x60)
    data[0x70:0x70 + len("Tree.Dxm\0".encode("utf-16le"))] = "Tree.Dxm\0".encode("utf-16le")
    data[0x100:0x104] = b"SGO\0"
    data[0x108:0x108 + len(_ssc(1))] = _ssc(1)
    assert map_collision_groups(bytes(data)) == {"tree.dxm": (1,)}
