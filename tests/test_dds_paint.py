import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from dds_paint import BrushStroke, paint_dds
from dds_preview import _block_pixels


def dds(fourcc: bytes, width: int, height: int, mip_count: int = 1) -> bytes:
    header = bytearray(128)
    header[:4] = b"DDS "
    struct.pack_into("<I", header, 4, 124)
    struct.pack_into("<II", header, 12, height, width)
    struct.pack_into("<I", header, 28, mip_count)
    struct.pack_into("<I", header, 76, 32)
    header[84:88] = fourcc
    red = struct.pack("<HHI", 0xF800, 0x07E0, 0)
    block = red if fourcc == b"DXT1" else bytes(range(8)) + red
    payload = bytearray()
    for level in range(mip_count):
        payload.extend(block * (((max(1, width >> level) + 3) // 4) *
                                ((max(1, height >> level) + 3) // 4)))
    return bytes(header + payload)


@pytest.mark.parametrize("fourcc", [b"DXT1", b"DXT3", b"DXT5"])
def test_paint_changes_color_without_changing_layout_or_alpha(fourcc):
    original = dds(fourcc, 4, 4)
    painted = paint_dds(original, [BrushStroke(.5, .5, .8, (0, 0, 255))])
    assert len(painted) == len(original)
    assert painted[:128] == original[:128]
    if fourcc != b"DXT1":
        assert painted[128:136] == original[128:136]
    pixel = _block_pixels(painted[128:], fourcc)[5]
    assert pixel[2] > pixel[0]


def test_paint_updates_all_present_mips_and_preserves_extra_bytes():
    original = dds(b"DXT1", 8, 8, 4) + b"TAIL"
    painted = paint_dds(original, [BrushStroke(.5, .5, .4, (0, 0, 255))])
    assert len(painted) == len(original)
    assert painted[-4:] == b"TAIL"
    for start, end in ((128, 160), (160, 168), (168, 176), (176, 184)):
        assert painted[start:end] != original[start:end]


def test_transparent_dxt1_pixels_stay_transparent():
    original = bytearray(dds(b"DXT1", 4, 4))
    original[128:136] = struct.pack("<HHI", 0x0000, 0xF800, 0xFFFFFFFF)
    painted = paint_dds(bytes(original), [BrushStroke(.5, .5, .8, (0, 0, 255))])
    assert all(pixel[3] == 0 for pixel in _block_pixels(painted[128:], b"DXT1"))


def test_alpha_only_mask_paints_opacity_in_every_mip():
    original = bytearray(dds(bytes(4), 8, 8, 4))
    struct.pack_into("<IIIII", original, 88, 8, 0, 0, 0, 255)
    original = bytes(original[:128]) + bytes(64 + 16 + 4 + 1)
    painted = paint_dds(original, [BrushStroke(.5, .5, .4, (255, 255, 255))])
    assert len(painted) == len(original)
    assert painted[:128] == original[:128]
    for start, end in ((128, 192), (192, 208), (208, 212), (212, 213)):
        assert any(painted[start:end])


def test_rejects_invalid_stroke_and_unsupported_format():
    with pytest.raises(ValueError, match="Invalid brush"):
        paint_dds(dds(b"DXT1", 4, 4), [BrushStroke(2, .5, .1, (255, 0, 0))])
    with pytest.raises(ValueError, match="supports DXT"):
        paint_dds(dds(bytes(4), 4, 4), [BrushStroke(.5, .5, .1, (255, 0, 0))])
