"""Export same-layout DDS replacements into an EDF2017 map .xRes archive."""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
import struct

from dxm import dds_header, dxb_entries, dxm_profile
from sgsl import decode, encode_literals
from xmap_collision import scale_axes


def texture_member(data: bytes, name: str) -> bytes:
    matches = [entry for entry in dxb_entries(data)
               if entry.kind.casefold() == "texture" and entry.name.casefold() == name.casefold()]
    if len(matches) != 1:
        raise ValueError(f"texture {name!r} is missing or ambiguous")
    entry = matches[0]
    return data[entry.offset:entry.offset + entry.size]


def replace_textures(data: bytes, replacements: dict[str, bytes]) -> bytes:
    """Patch DDS payloads in place so every DXB offset and member size stays valid."""
    entries = {entry.name.casefold(): entry for entry in dxb_entries(data)
               if entry.kind.casefold() == "texture"}
    if len(entries) != sum(entry.kind.casefold() == "texture" for entry in dxb_entries(data)):
        raise ValueError("duplicate texture names in DXB archive")
    patched = bytearray(data)
    seen = set()
    for name, replacement in replacements.items():
        key = name.casefold()
        if key in seen:
            raise ValueError(f"duplicate texture replacement: {name}")
        seen.add(key)
        entry = entries.get(key)
        if entry is None:
            raise ValueError(f"texture {name!r} is not in this archive")
        original = data[entry.offset:entry.offset + entry.size]
        if len(replacement) != entry.size or dds_header(replacement) != dds_header(original):
            raise ValueError(f"{entry.name}: DDS size or header differs from the original")
        patched[entry.offset:entry.offset + entry.size] = replacement
    return bytes(patched)


def scale_dxm_model(data: bytes, factor: float | list[float] | tuple[float, ...]) -> bytes:
    """Scale static DXM positions and transform normal and tangent streams."""
    axes = scale_axes(factor)
    before = dxm_profile(data)
    if before is None:
        raise ValueError("DXM has no readable POSITION stream")
    if axes == (1, 1, 1):
        return data
    patched = bytearray(data)
    attributes: dict[int, int] = {}
    object_count, object_table = struct.unpack_from("<II", data, 24)
    for object_index in range(object_count):
        obj = object_table + object_index * 40
        mesh_count, mesh_ref = struct.unpack_from("<II", data, obj + 4)
        for mesh_index in range(mesh_count):
            mesh = obj + mesh_ref + mesh_index * 44
            layout_count, layout_ref = struct.unpack_from("<II", data, mesh + 8)
            vertex_count, vertex_ref, stride = struct.unpack_from("<III", data, mesh + 16)
            for layout_index in range(layout_count):
                item = mesh + layout_ref + layout_index * 12
                attribute_offset, format_, semantic = struct.unpack_from("<III", data, item)
                if semantic in (0, 1, 3) and format_ == 2:
                    if stride < attribute_offset + 12 or vertex_count > 2_000_000 or \
                            mesh + vertex_ref + attribute_offset + (vertex_count - 1) * stride + 12 > len(data):
                        raise ValueError("DXM attribute stream outside model")
                    first = mesh + vertex_ref + attribute_offset
                    for index in range(vertex_count):
                        position = first + index * stride
                        if position in attributes and attributes[position] != semantic:
                            raise ValueError("DXM attributes overlap")
                        attributes[position] = semantic
    for position, semantic in attributes.items():
        point = struct.unpack_from("<3f", data, position)
        scaled = tuple(value * multiplier if semantic != 1 else value / multiplier
                       for value, multiplier in zip(point, axes))
        if semantic != 0:
            length = math.sqrt(sum(value * value for value in scaled))
            if length > 1e-12:
                scaled = tuple(value / length for value in scaled)
        if not all(math.isfinite(value) and abs(value) <= 100000 for value in scaled):
            raise ValueError("scaled DXM coordinate exceeds +/-100000")
        struct.pack_into("<3f", patched, position, *scaled)
    result = bytes(patched)
    after = dxm_profile(result)
    if after is None or any(abs(old * axes[index % 3] - new) >
                            max(0.01, abs(old * axes[index % 3]) * 1e-5)
                            for index, (old, new) in enumerate(zip(before.bounds, after.bounds))):
        raise ValueError("scaled DXM bounds failed validation")
    return result


def replace_models(data: bytes, scales: dict[str, float]) -> bytes:
    directory = dxb_entries(data)
    models = {entry.name.casefold(): entry for entry in directory if entry.kind.casefold() == "model"}
    if len(models) != sum(entry.kind.casefold() == "model" for entry in directory):
        raise ValueError("duplicate model names in DXB archive")
    patched = bytearray(data)
    seen = set()
    for name, factor in scales.items():
        key = name.casefold()
        if key in seen:
            raise ValueError(f"duplicate model scale: {name}")
        seen.add(key)
        entry = models.get(key)
        if entry is None:
            raise ValueError(f"model {name!r} is not in this archive")
        original = data[entry.offset:entry.offset + entry.size]
        patched[entry.offset:entry.offset + entry.size] = scale_dxm_model(original, factor)
    return bytes(patched)


def replace_resources(data: bytes, textures: dict[str, bytes],
                      model_scales: dict[str, float]) -> bytes:
    patched = replace_textures(data, textures) if textures else data
    return replace_models(patched, model_scales) if model_scales else patched


def export_texture_overrides(source: Path, output: Path, replacements: dict[str, Path],
                             expected_sha256: str | None = None) -> None:
    export_resource_overrides(source, output, replacements, {}, expected_sha256)


def export_resource_overrides(source: Path, output: Path, replacements: dict[str, Path],
                              model_scales: dict[str, float],
                              expected_sha256: str | None = None) -> None:
    source, output = Path(source).resolve(), Path(output).resolve()
    if source == output:
        raise ValueError("cannot overwrite the original .xRes")
    compressed = source.read_bytes()
    if expected_sha256 and hashlib.sha256(compressed).hexdigest() != expected_sha256:
        raise ValueError("the source .xRes changed since this project was saved")
    assets = {name: Path(path).read_bytes() for name, path in replacements.items()}
    patched = replace_resources(decode(compressed), assets, model_scales)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.stem + ".tmp" + output.suffix)
    try:
        temporary.write_bytes(encode_literals(patched))
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)


def extract_texture(source: Path, name: str, output: Path) -> None:
    output = Path(output)
    if output.exists():
        raise ValueError("texture output already exists")
    member = texture_member(decode(Path(source).read_bytes()), name)
    dds_header(member)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(member)
