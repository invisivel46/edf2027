"""Read collision payload counts from embedded XMAP model resources.

The retail model resource can contain multiple SSC v0x102 payloads. This reads
only their headers and does not interpret or change the collision geometry.
"""

from __future__ import annotations

import struct

from xmap import entries


def ssc_entry_counts(resource: bytes) -> tuple[int, ...]:
    counts = []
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
        counts.append(count)
    return tuple(counts)


def map_collision_groups(data: bytes) -> dict[str, tuple[int, ...]]:
    """Return recognized SSC entry counts for each embedded model name."""
    return {entry.name.casefold():
            ssc_entry_counts(data[entry.offset:entry.offset + entry.size])
            for entry in entries(data) if entry.name.casefold().endswith(".dxm")}
