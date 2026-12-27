"""Decode the game's SGSL compression wrapper (sub_821D5548 in EDF2027)."""

from __future__ import annotations

import struct


class SgslError(ValueError):
    pass


def decode(data: bytes, max_output: int = 512 * 1024 * 1024) -> bytes:
    if not data.startswith(b"SGSL"):
        return data
    if len(data) < 8:
        raise SgslError("truncated SGSL header")
    size = struct.unpack_from("<I", data, 4)[0]
    if size > max_output:
        raise SgslError(f"decoded size {size} exceeds limit {max_output}")
    output = bytearray()
    ring = bytearray(4096)
    write = 4078
    cursor = 8
    while len(output) < size:
        if cursor >= len(data):
            raise SgslError("truncated SGSL flags")
        flags = data[cursor]
        cursor += 1
        for bit in range(8):
            if len(output) >= size:
                break
            if flags & (1 << bit):
                if cursor >= len(data):
                    raise SgslError("truncated SGSL literal")
                value = data[cursor]
                cursor += 1
                output.append(value)
                ring[write] = value
                write = (write + 1) & 4095
            else:
                if cursor + 2 > len(data):
                    raise SgslError("truncated SGSL match")
                lo, hi = data[cursor:cursor + 2]
                cursor += 2
                offset = lo | ((hi & 0xF0) << 4)
                length = (hi & 15) + 3
                if length > size - len(output):
                    raise SgslError("SGSL match exceeds declared output size")
                for i in range(length):
                    value = ring[(offset + i) & 4095]
                    output.append(value)
                    ring[write] = value
                    write = (write + 1) & 4095
    return bytes(output)


def encode_literals(data: bytes) -> bytes:
    """Make a valid SGSL stream using only literal tokens.

    The output is larger than the original, but has no match search heuristics
    and round-trips through the same decoder used by the game.
    """
    if len(data) > 0xFFFFFFFF:
        raise SgslError("data exceeds SGSL size field")
    encoded = bytearray(b"SGSL")
    encoded.extend(struct.pack("<I", len(data)))
    for position in range(0, len(data), 8):
        chunk = data[position:position + 8]
        encoded.append((1 << len(chunk)) - 1)
        encoded.extend(chunk)
    return bytes(encoded)
