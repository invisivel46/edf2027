"""Read EDF2017 DXB model archives and DXM mesh profiles for map previews.

The format layout is documented at:
https://github.com/KCreator/Earth-Defence-Force-Documentation/wiki/EDF3(EDF2017)-DXM(model)-Format
Only vertex positions are read. No game asset bytes are written to the cache.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import struct
from dataclasses import dataclass

from sgsl import decode


@dataclass(frozen=True)
class DxbEntry:
    kind: str
    name: str
    offset: int
    size: int


@dataclass(frozen=True)
class ModelProfile:
    bounds: tuple[float, float, float, float, float, float]
    outline: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class TextureInfo:
    name: str
    size: int
    header: bytes


@dataclass(frozen=True)
class ResourceCatalog:
    source_sha256: str
    models: dict[str, ModelProfile]
    textures: dict[str, TextureInfo]


def _hull(points: set[tuple[float, float]]) -> tuple[tuple[float, float], ...]:
    """Convex hull of a small set of extreme X/Z mesh points."""
    ordered = sorted(points)
    if len(ordered) < 3:
        return tuple(ordered)

    def cross(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    lower: list[tuple[float, float]] = []
    upper: list[tuple[float, float]] = []
    for point in ordered:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    for point in reversed(ordered):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    return tuple(lower[:-1] + upper[:-1])


def _u32(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 4 > len(data):
        raise ValueError("DXB/DXM offset outside file")
    return struct.unpack_from("<I", data, offset)[0]


def _text(data: bytes, offset: int) -> str:
    if offset < 0 or offset >= len(data) or offset % 2:
        raise ValueError("DXB text offset outside file")
    for end in range(offset, min(offset + 1024, len(data) - 1), 2):
        if data[end:end + 2] == b"\0\0":
            return data[offset:end].decode("utf-16-le")
    raise ValueError("unterminated DXB text")


def dxb_entries(data: bytes) -> list[DxbEntry]:
    if len(data) < 16 or data[:4] != b"DXB\0":
        raise ValueError("missing DXB signature")
    count = _u32(data, 4)
    if count > 100_000 or count > (len(data) - 16) // 32:
        raise ValueError("DXB directory outside file")
    result = []
    for index in range(count):
        record = 16 + index * 32
        kind = _text(data, record + _u32(data, record))
        name = _text(data, record + _u32(data, record + 4))
        size = _u32(data, record + 16)
        offset = record + _u32(data, record + 20)
        if offset > len(data) or size > len(data) - offset:
            raise ValueError(f"DXB member {index} outside file")
        result.append(DxbEntry(kind, name, offset, size))
    return result


def dxm_profile(data: bytes) -> ModelProfile | None:
    """Return local bounds and a compact top-down hull from POSITION streams."""
    if len(data) < 32 or data[:4] != b"DXM\0":
        raise ValueError("missing DXM model signature")
    count, table = _u32(data, 24), _u32(data, 28)
    if count > 100_000 or table > len(data) or count > (len(data) - table) // 40:
        raise ValueError("DXM object table outside model")
    minima = [math.inf, math.inf, math.inf]
    maxima = [-math.inf, -math.inf, -math.inf]
    directions = ((1, 0), (0, 1), (-1, 0), (0, -1),
                  (1, 1), (-1, 1), (-1, -1), (1, -1),
                  (2, 1), (1, 2), (-1, 2), (-2, 1),
                  (-2, -1), (-1, -2), (1, -2), (2, -1))
    extreme: list[tuple[float, tuple[float, float]] | None] = [None] * len(directions)
    for object_index in range(count):
        obj = table + object_index * 40
        mesh_count, mesh_offset = _u32(data, obj + 4), _u32(data, obj + 8)
        mesh_table = obj + mesh_offset
        if mesh_count > 100_000 or mesh_table > len(data) or mesh_count > (len(data) - mesh_table) // 44:
            raise ValueError("DXM mesh table outside model")
        for mesh_index in range(mesh_count):
            mesh = mesh_table + mesh_index * 44
            layout_count, layout_offset = _u32(data, mesh + 8), _u32(data, mesh + 12)
            vertex_count = _u32(data, mesh + 16)
            vertex_offset, stride = _u32(data, mesh + 20), _u32(data, mesh + 24)
            layout = mesh + layout_offset
            if layout_count > 100 or layout > len(data) or layout_count > (len(data) - layout) // 12:
                raise ValueError("DXM vertex layout outside model")
            position_offset = None
            for layout_index in range(layout_count):
                item = layout + layout_index * 12
                if _u32(data, item + 8) == 0 and _u32(data, item + 4) == 2:
                    position_offset = _u32(data, item)
                    break
            if position_offset is None or vertex_count == 0:
                continue
            vertices = mesh + vertex_offset
            if stride < position_offset + 12 or vertex_count > 2_000_000 or vertices > len(data) or \
                    vertex_count > (len(data) - vertices - position_offset - 12) // stride + 1:
                raise ValueError("DXM vertex stream outside model")
            for index in range(vertex_count):
                point = struct.unpack_from("<3f", data, vertices + index * stride + position_offset)
                if not all(math.isfinite(value) for value in point):
                    raise ValueError("DXM vertex has non-finite position")
                for axis, value in enumerate(point):
                    minima[axis] = min(minima[axis], value)
                    maxima[axis] = max(maxima[axis], value)
                px, pz = point[0], point[2]
                for direction_index, (dx, dz) in enumerate(directions):
                    score = px * dx + pz * dz
                    if extreme[direction_index] is None or score > extreme[direction_index][0]:
                        extreme[direction_index] = (score, (px, pz))
    if minima[0] == math.inf:
        return None
    outline = _hull({candidate[1] for candidate in extreme if candidate is not None})
    return ModelProfile((*minima, *maxima), outline)


def dxm_bounds(data: bytes) -> tuple[float, float, float, float, float, float] | None:
    profile = dxm_profile(data)
    return profile.bounds if profile else None


def model_profiles(data: bytes) -> dict[str, ModelProfile]:
    result = {}
    for entry in dxb_entries(data):
        if entry.kind.casefold() != "model" or not entry.name.casefold().endswith(".dxm"):
            continue
        profile = dxm_profile(data[entry.offset:entry.offset + entry.size])
        if profile is not None:
            result[entry.name.casefold()] = profile
    return result


def model_bounds(data: bytes) -> dict[str, tuple[float, float, float, float, float, float]]:
    return {name: profile.bounds for name, profile in model_profiles(data).items()}


def dds_header(data: bytes) -> bytes:
    """Return the complete DDS header, including an optional DX10 extension."""
    if len(data) < 128 or data[:4] != b"DDS " or _u32(data, 4) != 124 or _u32(data, 76) != 32:
        raise ValueError("invalid DDS header")
    size = 148 if data[84:88] == b"DX10" else 128
    if len(data) < size:
        raise ValueError("truncated DDS header")
    return data[:size]


def footprint_corners(bounds: tuple[float, ...], transform: tuple[float, ...]) -> tuple[tuple[float, float], ...]:
    """Project a model's local X/Z bounds through an XMAP yaw in degrees."""
    x, _, z, _, yaw, _ = transform
    low_x, _, low_z, high_x, _, high_z = bounds
    angle = math.radians(yaw)
    co, si = math.cos(angle), math.sin(angle)
    return tuple((x + lx * co - lz * si, z + lx * si + lz * co)
                 for lx, lz in ((low_x, low_z), (high_x, low_z),
                                (high_x, high_z), (low_x, high_z)))


def point_in_footprint(bounds: tuple[float, ...], transform: tuple[float, ...],
                       x: float, z: float) -> bool:
    cx, _, cz, _, yaw, _ = transform
    co, si = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    dx, dz = x - cx, z - cz
    local_x, local_z = dx * co + dz * si, -dx * si + dz * co
    return bounds[0] <= local_x <= bounds[3] and bounds[2] <= local_z <= bounds[5]


def profile_footprint(profile: ModelProfile, transform: tuple[float, ...]) -> tuple[tuple[float, float], ...]:
    if len(profile.outline) < 3:
        return footprint_corners(profile.bounds, transform)
    x, _, z, _, yaw, _ = transform
    co, si = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    return tuple((x + px * co - pz * si, z + px * si + pz * co)
                 for px, pz in profile.outline)


def point_in_profile(profile: ModelProfile, transform: tuple[float, ...], x: float, z: float) -> bool:
    if not point_in_footprint(profile.bounds, transform, x, z):
        return False
    if len(profile.outline) < 3:
        return True
    cx, _, cz, _, yaw, _ = transform
    co, si = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    dx, dz = x - cx, z - cz
    px, pz = dx * co + dz * si, -dx * si + dz * co
    hull = profile.outline
    return all((hull[(i+1) % len(hull)][0] - hull[i][0]) * (pz - hull[i][1]) -
               (hull[(i+1) % len(hull)][1] - hull[i][1]) * (px - hull[i][0]) >= -1e-5
               for i in range(len(hull)))


def load_map_resource_catalog(source: Path, cache_dir: Path | None = None) -> ResourceCatalog:
    """Cache model outlines and DDS metadata without storing game asset payloads."""
    source = Path(source)
    if cache_dir is None:
        cache_dir = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "EDF2027" / "map-cache"
    compressed = source.read_bytes()
    digest = hashlib.sha256(compressed).hexdigest()
    cache = cache_dir / (digest + ".json")
    if cache.is_file():
        try:
            stored = json.loads(cache.read_text(encoding="utf-8"))
            if stored.get("format") == "edf2027-map-resources-v3":
                models = {name: ModelProfile(tuple(item["bounds"]),
                                             tuple(tuple(point) for point in item["outline"]))
                          for name, item in stored["models"].items()}
                textures = {name: TextureInfo(item["name"], item["size"], bytes.fromhex(item["header"]))
                            for name, item in stored["textures"].items()}
                return ResourceCatalog(digest, models, textures)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    data = decode(compressed)
    profiles = model_profiles(data)
    textures = {}
    for entry in dxb_entries(data):
        if entry.kind.casefold() != "texture" or not entry.name.casefold().endswith(".dds"):
            continue
        member = data[entry.offset:entry.offset + entry.size]
        textures[entry.name.casefold()] = TextureInfo(entry.name, entry.size, dds_header(member))
    cache_dir.mkdir(parents=True, exist_ok=True)
    temporary = cache.with_suffix(".tmp")
    temporary.write_text(json.dumps({"format": "edf2027-map-resources-v3",
                                     "models": {name: {"bounds": item.bounds, "outline": item.outline}
                                                for name, item in profiles.items()},
                                     "textures": {name: {"name": item.name, "size": item.size,
                                                         "header": item.header.hex()}
                                                  for name, item in textures.items()}}), encoding="utf-8")
    temporary.replace(cache)
    return ResourceCatalog(digest, profiles, textures)


def load_map_model_profiles(source: Path, cache_dir: Path | None = None) -> dict[str, ModelProfile]:
    return load_map_resource_catalog(source, cache_dir).models


def load_map_model_bounds(source: Path, cache_dir: Path | None = None) -> dict[str, tuple[float, ...]]:
    return {name: profile.bounds for name, profile in load_map_model_profiles(source, cache_dir).items()}
