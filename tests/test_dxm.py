import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from dxm import (dxb_entries, dxm_bounds, dxm_profile, footprint_corners,
                 load_map_model_bounds, load_map_model_profiles, model_bounds,
                 point_in_footprint, point_in_profile, profile_footprint)
from sgsl import encode_literals


def sample_dxm() -> bytes:
    data = bytearray(152)
    struct.pack_into("<4sI", data, 0, b"DXM\0", 0x101)
    struct.pack_into("<II", data, 24, 1, 32)
    struct.pack_into("<II", data, 36, 1, 40)
    mesh = 72
    struct.pack_into("<IIIII", data, mesh + 8, 1, 44, 2, 56, 12)
    struct.pack_into("<III", data, mesh + 44, 0, 2, 0)
    struct.pack_into("<3f", data, mesh + 56, -5, 0, -10)
    struct.pack_into("<3f", data, mesh + 68, 5, 20, 10)
    return bytes(data)


def sample_dxb() -> bytes:
    data = bytearray(48)
    kind = "model".encode("utf-16-le") + b"\0\0"
    name = "House.Dxm".encode("utf-16-le") + b"\0\0"
    model = sample_dxm()
    kind_at = len(data); data.extend(kind)
    name_at = len(data); data.extend(name)
    model_at = len(data); data.extend(model)
    struct.pack_into("<4sI", data, 0, b"DXB\0", 1)
    struct.pack_into("<I", data, 16, kind_at - 16)
    struct.pack_into("<I", data, 20, name_at - 16)
    struct.pack_into("<II", data, 32, len(model), model_at - 16)
    return bytes(data)


class DxmTests(unittest.TestCase):
    def test_archive_and_mesh_bounds(self):
        archive = sample_dxb()
        self.assertEqual(dxb_entries(archive)[0].name, "House.Dxm")
        self.assertEqual(dxm_bounds(sample_dxm()), (-5, 0, -10, 5, 20, 10))
        self.assertEqual(model_bounds(archive)["house.dxm"], (-5, 0, -10, 5, 20, 10))

    def test_footprint_rotation_and_hit(self):
        bounds = (-5, 0, -10, 5, 20, 10)
        transform = (100, 0, 200, 0, 90, 0)
        corners = footprint_corners(bounds, transform)
        self.assertAlmostEqual(min(x for x, _ in corners), 90)
        self.assertAlmostEqual(max(x for x, _ in corners), 110)
        self.assertTrue(point_in_footprint(bounds, transform, 108, 200))
        self.assertFalse(point_in_footprint(bounds, transform, 115, 200))

    def test_mesh_outline_excludes_empty_bounds_corner(self):
        model = bytearray(sample_dxm())
        model.extend(b"\0" * 12)
        struct.pack_into("<I", model, 72 + 16, 3)
        for index, point in enumerate(((0, 0, 0), (10, 0, 0), (0, 10, 10))):
            struct.pack_into("<3f", model, 72 + 56 + index * 12, *point)
        profile = dxm_profile(model)
        self.assertIsNotNone(profile)
        self.assertEqual(len(profile.outline), 3)
        transform = (100, 0, 200, 0, 90, 0)
        self.assertEqual(len(profile_footprint(profile, transform)), 3)
        self.assertTrue(point_in_profile(profile, transform, 97, 203))
        self.assertFalse(point_in_profile(profile, transform, 91, 209))

    def test_cached_bounds_from_compressed_companion(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / "Map01.xRes"
            source.write_bytes(encode_literals(sample_dxb()))
            expected = {"house.dxm": (-5, 0, -10, 5, 20, 10)}
            self.assertEqual(load_map_model_bounds(source, folder / "cache"), expected)
            self.assertEqual(load_map_model_bounds(source, folder / "cache"), expected)
            self.assertEqual(load_map_model_profiles(source, folder / "cache")["house.dxm"].bounds,
                             expected["house.dxm"])

    def test_rejects_broken_offsets(self):
        archive = bytearray(sample_dxb())
        struct.pack_into("<I", archive, 36, 0xFFFFFFFF)
        with self.assertRaises(ValueError):
            dxb_entries(archive)
        model = bytearray(sample_dxm())
        struct.pack_into("<I", model, 96, 0xFFFFFFFF)
        with self.assertRaises(ValueError):
            dxm_bounds(model)


if __name__ == "__main__":
    unittest.main()
