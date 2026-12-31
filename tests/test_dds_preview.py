"""DDS thumbnails cover the formats found in the retail Map01 resource pack."""

import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from dds_preview import preview_ppm


def header(fourcc: bytes, width: int = 4, height: int = 4) -> bytes:
    data = bytearray(128)
    data[:4] = b"DDS "
    struct.pack_into("<I", data, 4, 124)
    struct.pack_into("<II", data, 12, height, width)
    struct.pack_into("<I", data, 76, 32)
    data[84:88] = fourcc
    return bytes(data)


def pixels(ppm: bytes) -> bytes:
    return ppm.split(b"\n", 3)[3]


class PreviewTests(unittest.TestCase):
    def test_dxt1_first_color_and_downsample(self):
        block = struct.pack("<HHI", 0xF800, 0x07E0, 0)
        width, height, ppm = preview_ppm(header(b"DXT1") + block, limit=2)
        self.assertEqual((width, height), (2, 2))
        self.assertEqual(pixels(ppm), bytes((255, 0, 0)) * 4)

    def test_dxt3_alpha_and_dxt5_alpha(self):
        color = struct.pack("<HHI", 0xF800, 0x07E0, 0)
        dxt3 = header(b"DXT3") + bytes(8) + color
        dxt5 = header(b"DXT5") + bytes((0, 255)) + bytes(6) + color
        self.assertEqual(pixels(preview_ppm(dxt3)[2])[:3], bytes((120, 120, 120)))
        self.assertEqual(pixels(preview_ppm(dxt5)[2])[:3], bytes((120, 120, 120)))

    def test_uncompressed_rgba(self):
        data = bytearray(header(bytes(4), 1, 1))
        struct.pack_into("<I", data, 20, 4)
        struct.pack_into("<IIIII", data, 88, 32, 0x00FF0000, 0x0000FF00,
                         0x000000FF, 0xFF000000)
        data.extend(bytes((0, 0, 255, 255)))
        self.assertEqual(pixels(preview_ppm(bytes(data))[2]), bytes((255, 0, 0)))

    def test_alpha_only_preview_uses_grayscale(self):
        data = bytearray(header(bytes(4), 1, 1))
        struct.pack_into("<I", data, 20, 1)
        struct.pack_into("<IIIII", data, 88, 8, 0, 0, 0, 255)
        data.append(63)
        self.assertEqual(pixels(preview_ppm(bytes(data))[2]), bytes((63, 63, 63)))

    def test_truncated_mip_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "truncated"):
            preview_ppm(header(b"DXT1"))
