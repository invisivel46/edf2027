"""Inspect decoded XMAP directories without interpreting opaque mesh payloads."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import math
import struct

from sgsl import decode, encode_literals


@dataclass(frozen=True)
class XmapEntry:
    name: str
    offset: int
    size: int


@dataclass(frozen=True)
class XmapInstance:
    index: int
    x: float
    y: float
    z: float
    rx: float
    ry: float
    rz: float
    object_ref: int
    extra: int


def _name(data: bytes, offset: int) -> str:
    if offset >= len(data) or offset & 1:
        raise ValueError("XMAP name offset out of range")
    chars = []
    for position in range(offset, min(len(data) - 1, offset + 1024), 2):
        codepoint = struct.unpack_from("<H", data, position)[0]
        if codepoint == 0:
            return "".join(chars)
        if codepoint < 32:
            raise ValueError("XMAP name contains control character")
        chars.append(chr(codepoint))
    raise ValueError("unterminated XMAP name")


def entries(data: bytes) -> list[XmapEntry]:
    if len(data) < 48 or data[:4] != b"XMAP":
        raise ValueError("missing XMAP signature")
    version, count, table = struct.unpack_from("<III", data, 4)
    if version != 0x102:
        raise ValueError(f"unsupported XMAP version {version:#x}")
    if count > 100000 or table > len(data) or count > (len(data) - table) // 12:
        raise ValueError("XMAP directory outside file")
    found = []
    for index in range(count):
        record = table + index * 12
        name_ref, data_ref, size = struct.unpack_from("<III", data, record)
        name_offset, offset = record + name_ref, record + data_ref
        if offset > len(data) or size > len(data) - offset:
            raise ValueError(f"XMAP entry {index} outside file")
        found.append(XmapEntry(_name(data, name_offset), offset, size))
    return found


def instances(data: bytes) -> list[XmapInstance]:
    if len(data) < 48 or data[:4] != b"XMAP":
        raise ValueError("missing XMAP signature")
    count, offset = struct.unpack_from("<II", data, 16)
    if count > 2_000_000 or offset > len(data) or count > (len(data) - offset) // 32:
        raise ValueError("XMAP instance table outside file")
    result = []
    for index in range(count):
        values = struct.unpack_from("<6fII", data, offset + index * 32)
        if not all(math.isfinite(value) for value in values[:6]):
            raise ValueError(f"XMAP instance {index} has invalid transform")
        result.append(XmapInstance(index, *values))
    return result


def instance_models(data: bytes) -> list[str]:
    """Resolve each instance's record-relative UTF-16 model name.

    The word at +24 is an offset from that record, not a model ID. Map01's
    11,471 records resolve to its 148 embedded Dxm names.
    """
    directory_names = {entry.name for entry in entries(data)}
    items = instances(data)
    table = struct.unpack_from("<I", data, 20)[0]
    cache: dict[int, str] = {}
    names = []
    for item in items:
        target = (table + item.index * 32 + item.object_ref) & 0xFFFFFFFF
        if target not in cache:
            name = _name(data, target)
            if name not in directory_names:
                raise ValueError(f"XMAP instance {item.index} refers to unknown model {name!r}")
            cache[target] = name
        names.append(cache[target])
    return names


def patch_instances(data: bytes, changes: dict[int, tuple[float, ...]]) -> bytes:
    existing = instances(data)
    offset = struct.unpack_from("<I", data, 20)[0]
    patched = bytearray(data)
    for index, position in changes.items():
        if type(index) is not int or not 0 <= index < len(existing):
            raise ValueError(f"invalid XMAP instance index {index}")
        if len(position) not in (3, 6) or not all(
            isinstance(value, (int, float)) and math.isfinite(value) and abs(value) <= 100000
            for value in position
        ):
            raise ValueError(f"invalid transform for XMAP instance {index}")
        struct.pack_into("<" + str(len(position)) + "f", patched, offset + index * 32, *position)
    return bytes(patched)


def edit_instances(data: bytes, clones: list[tuple[int, tuple[float, ...]]],
                   removed: set[int] | None = None) -> bytes:
    """Append a new instance table with rebased record-relative model names.

    The original table and following sections stay in place. The header points
    to the appended table, whose entries retain all source metadata except
    transforms and the recalculated UTF-16 model-name offsets.
    """
    removed = removed or set()
    if not clones and not removed:
        return data
    original = instances(data)
    names = instance_models(data)
    if any(type(index) is not int or not 0 <= index < len(original) for index in removed):
        raise ValueError("invalid XMAP removal index")
    if any(original[index].extra != 0xFFFFFFFF for index in removed):
        raise ValueError("cannot remove an XMAP instance with linked metadata yet")
    retained = [index for index in range(len(original)) if index not in removed]
    if not retained:
        raise ValueError("cannot remove every XMAP instance")
    if len(retained) + len(clones) > 2_000_000:
        raise ValueError("too many XMAP instances")
    for source_index, transform in clones:
        if type(source_index) is not int or not 0 <= source_index < len(original):
            raise ValueError(f"invalid clone source index {source_index}")
        if original[source_index].extra != 0xFFFFFFFF:
            raise ValueError(f"XMAP instance {source_index} has linked metadata and cannot be duplicated yet")
        if len(transform) != 6 or not all(
            type(value) in (int, float) and math.isfinite(value) and abs(value) <= 100000
            for value in transform
        ):
            raise ValueError(f"invalid clone transform for XMAP instance {source_index}")
    old_offset = struct.unpack_from("<I", data, 20)[0]
    new_offset = (len(data) + 15) & ~15
    patched = bytearray(data)
    patched.extend(b"\0" * (new_offset - len(patched)))
    for index in range(len(retained) + len(clones)):
        if index < len(retained):
            source_index = retained[index]
            transform = None
        else:
            source_index, transform = clones[index - len(retained)]
        old_record = old_offset + source_index * 32
        new_record = new_offset + index * 32
        record = bytearray(data[old_record:old_record + 32])
        if transform is not None:
            struct.pack_into("<6f", record, 0, *transform)
        target = (old_record + original[source_index].object_ref) & 0xFFFFFFFF
        # instance_models already checked that every target names a Dxm entry.
        if not names[source_index]:
            raise ValueError(f"XMAP instance {source_index} has no model")
        struct.pack_into("<I", record, 24, (target - new_record) & 0xFFFFFFFF)
        patched.extend(record)
    struct.pack_into("<II", patched, 16, len(retained) + len(clones), new_offset)
    return bytes(patched)


def clone_instances(data: bytes, clones: list[tuple[int, tuple[float, ...]]]) -> bytes:
    """Duplicate selected instances, retaining every original instance."""
    return edit_instances(data, clones)


def export_patch(source: Path, output: Path, changes: dict[int, tuple[float, ...]],
                 clones: list[tuple[int, tuple[float, ...]]] | None = None,
                 removed: set[int] | None = None,
                 model_scales: dict[str, float] | None = None) -> None:
    if source.resolve() == output.resolve():
        raise ValueError("cannot overwrite original XMAP")
    decoded = decode(source.read_bytes())
    entries(decoded)
    updated = patch_instances(decoded, changes)
    updated = edit_instances(updated, clones or [], removed)
    if model_scales:
        from xmap_collision import scale_model_collision
        for name, factor in model_scales.items():
            updated = scale_model_collision(updated, name, factor)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(encode_literals(updated))


def read(path: Path) -> tuple[bytes, list[XmapEntry]]:
    data = decode(path.read_bytes())
    return data, entries(data)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("xmap", type=Path)
    args = parser.parse_args()
    data, directory = read(args.xmap)
    print(f"{args.xmap}: {len(directory)} entries, {len(instances(data))} instances, {len(data)} decoded bytes")
    for entry in directory:
        print(f"{entry.offset:08x}  {entry.size:8d}  {entry.name}")
