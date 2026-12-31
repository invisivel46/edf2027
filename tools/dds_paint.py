"""Paint DDS colors and 8-bit alpha masks without changing their layout."""

from __future__ import annotations

from dataclasses import dataclass
import math
import struct

from dds_preview import _block_pixels, _palette
from dxm import dds_header


@dataclass(frozen=True)
class BrushStroke:
    x: float  # 0..1 across the texture
    y: float  # 0..1 down the texture
    radius: float  # fraction of the texture's longer edge
    color: tuple[int, int, int]  # averaged to opacity for 8-bit alpha masks
    opacity: float = 1.0


def _rgb565(color: tuple[int, int, int]) -> int:
    r, g, b = color
    return ((r * 31 + 127) // 255 << 11) | ((g * 63 + 127) // 255 << 5) | ((b * 31 + 127) // 255)


def _encode_color(pixels: list[tuple[int, int, int, int]], transparent: bool) -> bytes:
    opaque = [pixel[:3] for pixel in pixels if pixel[3] >= 128] if transparent else [pixel[:3] for pixel in pixels]
    if not opaque:
        return struct.pack("<HHI", 0, 0, 0xFFFFFFFF)
    high = _rgb565(tuple(max(color[axis] for color in opaque) for axis in range(3)))
    low = _rgb565(tuple(min(color[axis] for color in opaque) for axis in range(3)))
    if transparent:
        first, second = min(high, low), max(high, low)
    else:
        first, second = max(high, low), min(high, low)
        if first == second:
            if first < 65535:
                first += 1
            else:
                second -= 1
    palette = _palette(struct.pack("<HHI", first, second, 0), 0, transparent)
    packed = 0
    for index, pixel in enumerate(pixels):
        if transparent and pixel[3] < 128:
            choice = 3
        else:
            choices = range(3 if transparent else 4)
            choice = min(choices, key=lambda i: sum((palette[i][axis] - pixel[axis]) ** 2
                                                       for axis in range(3)))
        packed |= choice << (2 * index)
    return struct.pack("<HHI", first, second, packed)


def paint_dds(data: bytes, strokes: list[BrushStroke]) -> bytes:
    """Paint RGB, or opacity for an 8-bit alpha-only DDS, across every mip."""
    header = dds_header(data)
    height, width = struct.unpack_from("<II", header, 12)
    levels = max(1, struct.unpack_from("<I", header, 28)[0])
    fourcc = header[84:88]
    masks = struct.unpack_from("<IIIII", header, 88)
    alpha_only = fourcc == bytes(4) and masks == (8, 0, 0, 0, 255)
    if fourcc not in (b"DXT1", b"DXT3", b"DXT5") and not alpha_only:
        raise ValueError("Painting supports DXT1/3/5 colors and 8-bit alpha-only DDS textures")
    if not 0 < width <= 16384 or not 0 < height <= 16384 or levels > 16:
        raise ValueError("Invalid DDS dimensions or mip count")
    if not strokes:
        return data
    for stroke in strokes:
        if (not all(math.isfinite(value) for value in (stroke.x, stroke.y, stroke.radius, stroke.opacity)) or
                not 0 <= stroke.x <= 1 or not 0 <= stroke.y <= 1 or
                not 0 < stroke.radius <= 1 or not 0 <= stroke.opacity <= 1 or
                len(stroke.color) != 3 or any(type(channel) is not int or not 0 <= channel <= 255
                                              for channel in stroke.color)):
            raise ValueError("Invalid brush stroke")
    output = bytearray(data)
    if alpha_only:
        offset = len(header)
        for level in range(levels):
            level_width, level_height = max(1, width >> level), max(1, height >> level)
            level_size = level_width * level_height
            if offset + level_size > len(data):
                raise ValueError("DDS mip data is truncated")
            for stroke in strokes:
                radius = max(1.0, stroke.radius * max(level_width, level_height))
                target = sum(stroke.color) / 3
                for y in range(max(0, int(stroke.y * level_height - radius)),
                               min(level_height, math.ceil(stroke.y * level_height + radius))):
                    for x in range(max(0, int(stroke.x * level_width - radius)),
                                   min(level_width, math.ceil(stroke.x * level_width + radius))):
                        distance = math.hypot(x + .5 - stroke.x * level_width,
                                              y + .5 - stroke.y * level_height)
                        if distance >= radius:
                            continue
                        blend = stroke.opacity * min(1.0, (radius - distance) / max(1.0, radius * .2))
                        at = offset + y * level_width + x
                        output[at] = round(output[at] * (1 - blend) + target * blend)
            offset += level_size
        return bytes(output)
    block_size = 8 if fourcc == b"DXT1" else 16
    offset = len(header)
    for level in range(levels):
        level_width, level_height = max(1, width >> level), max(1, height >> level)
        block_columns, block_rows = (level_width + 3) // 4, (level_height + 3) // 4
        level_size = block_columns * block_rows * block_size
        if offset + level_size > len(data):
            raise ValueError("DDS mip data is truncated")
        touched = set()
        for stroke in strokes:
            cx, cy = stroke.x * level_width, stroke.y * level_height
            radius = max(1.0, stroke.radius * max(level_width, level_height))
            left = max(0, int((cx - radius) // 4))
            right = min(block_columns - 1, int((cx + radius) // 4))
            top = max(0, int((cy - radius) // 4))
            bottom = min(block_rows - 1, int((cy + radius) // 4))
            touched.update((bx, by) for by in range(top, bottom + 1)
                           for bx in range(left, right + 1))
        for bx, by in touched:
            position = offset + (by * block_columns + bx) * block_size
            block = bytes(output[position:position + block_size])
            pixels = _block_pixels(block, fourcc)
            changed = False
            for py in range(4):
                for px in range(4):
                    x, y = bx * 4 + px, by * 4 + py
                    if x >= level_width or y >= level_height:
                        continue
                    index = py * 4 + px
                    red, green, blue, alpha = pixels[index]
                    if fourcc == b"DXT1" and alpha < 128:
                        continue
                    for stroke in strokes:
                        radius = max(1.0, stroke.radius * max(level_width, level_height))
                        distance = math.hypot(x + 0.5 - stroke.x * level_width,
                                              y + 0.5 - stroke.y * level_height)
                        if distance >= radius:
                            continue
                        blend = stroke.opacity * min(1.0, (radius - distance) / max(1.0, radius * 0.2))
                        red = round(red * (1 - blend) + stroke.color[0] * blend)
                        green = round(green * (1 - blend) + stroke.color[1] * blend)
                        blue = round(blue * (1 - blend) + stroke.color[2] * blend)
                        changed = True
                    pixels[index] = red, green, blue, alpha
            if changed:
                color = _encode_color(pixels, fourcc == b"DXT1" and any(pixel[3] < 128 for pixel in pixels))
                if fourcc == b"DXT1":
                    output[position:position + 8] = color
                else:
                    output[position + 8:position + 16] = color
        offset += level_size
    return bytes(output)
