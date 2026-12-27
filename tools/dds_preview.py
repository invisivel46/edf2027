"""Small standard-library DDS thumbnail decoder for Map Lab's texture browser."""

from __future__ import annotations

import struct

from dxm import dds_header


def _rgb565(value: int) -> tuple[int, int, int]:
    return ((value >> 11) * 255 // 31, ((value >> 5) & 63) * 255 // 63,
            (value & 31) * 255 // 31)


def _palette(block: bytes, offset: int, transparent: bool) -> list[tuple[int, int, int, int]]:
    first, second = struct.unpack_from("<HH", block, offset)
    a, b = _rgb565(first), _rgb565(second)
    colors = [(*a, 255), (*b, 255)]
    if transparent and first <= second:
        colors.extend([tuple((x + y) // 2 for x, y in zip(a, b)) + (255,), (0, 0, 0, 0)])
    else:
        colors.extend([tuple((2 * x + y) // 3 for x, y in zip(a, b)) + (255,),
                       tuple((x + 2 * y) // 3 for x, y in zip(a, b)) + (255,)])
    return colors


def _block_pixels(block: bytes, fourcc: bytes) -> list[tuple[int, int, int, int]]:
    color_offset = 0 if fourcc == b"DXT1" else 8
    colors = _palette(block, color_offset, fourcc == b"DXT1")
    indexes = int.from_bytes(block[color_offset + 4:color_offset + 8], "little")
    result = [colors[(indexes >> (2 * i)) & 3] for i in range(16)]
    if fourcc == b"DXT3":
        alpha = int.from_bytes(block[:8], "little")
        result = [(*pixel[:3], ((alpha >> (4 * i)) & 15) * 17)
                  for i, pixel in enumerate(result)]
    elif fourcc == b"DXT5":
        a, b = block[:2]
        levels = [a, b]
        if a > b:
            levels.extend(((a * (7 - i) + b * i) // 7 for i in range(1, 7)))
        else:
            levels.extend(((a * (5 - i) + b * i) // 5 for i in range(1, 5)))
            levels.extend((0, 255))
        indexes = int.from_bytes(block[2:8], "little")
        result = [(*pixel[:3], levels[(indexes >> (3 * i)) & 7])
                  for i, pixel in enumerate(result)]
    return result


def _channel(pixel: int, mask: int) -> int:
    if not mask:
        return 255
    shift = (mask & -mask).bit_length() - 1
    value = (pixel & mask) >> shift
    maximum = mask >> shift
    return value * 255 // maximum


def preview_ppm(data: bytes, limit: int = 320) -> tuple[int, int, bytes]:
    """Return (width, height, P6 PPM) for the first mip, on a checkerboard."""
    header = dds_header(data)
    height, width = struct.unpack_from("<II", header, 12)
    if not 0 < width <= 16384 or not 0 < height <= 16384 or not 0 < limit <= 1024:
        raise ValueError("DDS preview dimensions are invalid")
    scale = min(1.0, limit / max(width, height))
    out_width, out_height = max(1, int(width * scale)), max(1, int(height * scale))
    fourcc = header[84:88]
    start = len(header)
    if fourcc in (b"DXT1", b"DXT3", b"DXT5"):
        block_size = 8 if fourcc == b"DXT1" else 16
        blocks_per_row = (width + 3) // 4
        size = blocks_per_row * ((height + 3) // 4) * block_size
        if len(data) - start < size:
            raise ValueError("DDS first mip is truncated")
        cache: dict[int, list[tuple[int, int, int, int]]] = {}

        def pixel(x: int, y: int) -> tuple[int, int, int, int]:
            block_index = (y // 4) * blocks_per_row + x // 4
            if block_index not in cache:
                offset = start + block_index * block_size
                cache[block_index] = _block_pixels(data[offset:offset + block_size], fourcc)
            return cache[block_index][(y % 4) * 4 + x % 4]
    elif fourcc == b"\0\0\0\0":
        bits = struct.unpack_from("<I", header, 88)[0]
        if bits not in (8, 24, 32):
            raise ValueError(f"Unsupported uncompressed DDS bit depth: {bits}")
        red, green, blue, alpha = struct.unpack_from("<IIII", header, 92)
        row_bytes = width * (bits // 8)
        pitch = struct.unpack_from("<I", header, 20)[0]
        # DDS uses this header field for either row pitch or the whole first mip.
        stride = pitch if row_bytes <= pitch <= row_bytes + 256 else row_bytes
        if len(data) - start < stride * height:
            raise ValueError("DDS first mip is truncated")

        def pixel(x: int, y: int) -> tuple[int, int, int, int]:
            offset = start + y * stride + x * (bits // 8)
            value = int.from_bytes(data[offset:offset + bits // 8], "little")
            if bits == 8 and not (red or green or blue):
                intensity = _channel(value, alpha)
                return intensity, intensity, intensity, 255
            return (_channel(value, red), _channel(value, green),
                    _channel(value, blue), _channel(value, alpha))
    else:
        raise ValueError(f"Unsupported DDS preview format: {fourcc!r}")

    output = bytearray(f"P6\n{out_width} {out_height}\n255\n".encode("ascii"))
    for oy in range(out_height):
        y = min(height - 1, (oy * height + out_height // 2) // out_height)
        for ox in range(out_width):
            x = min(width - 1, (ox * width + out_width // 2) // out_width)
            r, g, b, alpha = pixel(x, y)
            background = 70 if ((x // 8) + (y // 8)) % 2 else 120
            output.extend(((r * alpha + background * (255 - alpha)) // 255,
                           (g * alpha + background * (255 - alpha)) // 255,
                           (b * alpha + background * (255 - alpha)) // 255))
    return out_width, out_height, bytes(output)
