"""Coordinate operations shared by Map Lab's rectangular selection and group drag."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ScriptMarker:
    line: int
    kind: str
    label: str
    x: float
    z: float
    radius: float = 0.0


def script_markers(script: str) -> list[ScriptMarker]:
    """Find standalone script commands that can be placed on the map canvas."""
    markers = []
    for number, line in enumerate(script.splitlines(), 1):
        words = line.split()
        if not words:
            continue
        kind = words[0].casefold()
        if (kind == "waitnear" and len(words) in (4, 5)) or \
                (kind == "whennear" and len(words) >= 5):
            try:
                x, z, radius = map(float, words[1:4])
            except ValueError:
                continue
            if all(math.isfinite(value) for value in (x, z, radius)) and radius > 0:
                label = "zone" if kind == "waitnear" else f"event: {words[4]}"
                markers.append(ScriptMarker(number, kind, label, x, z, radius))
        elif kind == "place" and len(words) in (5, 6):
            try:
                x, y, z = map(float, words[2:5])
                yaw = float(words[5]) if len(words) == 6 else 0.0
            except ValueError:
                continue
            if all(math.isfinite(value) for value in (x, y, z, yaw)):
                markers.append(ScriptMarker(number, kind, words[1], x, z))
        elif kind == "spawn" and len(words) in (6, 7):
            try:
                count = int(words[2])
                x, y, z = map(float, words[3:6])
            except ValueError:
                continue
            if 1 <= count <= 2000 and all(math.isfinite(value) and abs(value) <= 100000
                                           for value in (x, y, z)) and (len(words) == 6 or
                                             _valid_spacing(words[6])):
                markers.append(ScriptMarker(number, kind, f"{words[1]} ×{count}", x, z))
    return markers


def _valid_spacing(text: str) -> bool:
    try:
        return 0.5 <= float(text) <= 100
    except ValueError:
        return False


def move_script_marker(line: str, marker: ScriptMarker, x: float, z: float) -> str:
    """Replace only the X/Z words; retain indentation, spacing and other values."""
    if not all(math.isfinite(value) and abs(value) <= 100000 for value in (x, z)):
        raise ValueError("script position must be finite and within +/-100000")
    words = list(re.finditer(r"\S+", line))
    indices = {"waitnear": (1, 2), "whennear": (1, 2), "place": (2, 4), "spawn": (3, 5)}
    if marker.kind not in indices:
        raise ValueError("unsupported script map marker")
    x_index, z_index = indices[marker.kind]
    if len(words) <= z_index or words[0].group().casefold() != marker.kind:
        raise ValueError("script command changed while dragging")
    for index, value in sorted(((x_index, x), (z_index, z)), reverse=True):
        word = words[index]
        line = line[:word.start()] + f"{value:g}" + line[word.end():]
    return line


def script_zones(script: str) -> list[tuple[float, float, float]]:
    """Find simple waitnear commands for the editor's map preview."""
    return [(marker.x, marker.z, marker.radius) for marker in script_markers(script)
            if marker.kind in ("waitnear", "whennear")]


def script_objects(script: str) -> list[tuple[str, float, float]]:
    """Find fixed object placements for the editor's map preview."""
    return [(marker.label, marker.x, marker.z) for marker in script_markers(script)
            if marker.kind == "place"]


def select_rectangle(
    positions: list[tuple[float, float]],
    bounds: tuple[float, float, float, float],
) -> set[int]:
    x1, z1, x2, z2 = bounds
    lo_x, hi_x = sorted((x1, x2))
    lo_z, hi_z = sorted((z1, z2))
    return {index for index, (x, z) in enumerate(positions)
            if lo_x <= x <= hi_x and lo_z <= z <= hi_z}


def move_transforms(
    originals: dict[int, tuple[float, float, float, float, float, float]],
    dx: float,
    dz: float,
) -> dict[int, list[float]]:
    return {index: [round(x + dx, 4), y, round(z + dz, 4), rx, ry, rz]
            for index, (x, y, z, rx, ry, rz) in originals.items()}


def rotate_transforms(
    originals: dict[int, tuple[float, float, float, float, float, float]],
    degrees: int,
) -> dict[int, list[float]]:
    """Turn a selected layout around its X/Z bounding-box center."""
    if degrees not in (-90, 90):
        raise ValueError("group rotation must be -90 or 90 degrees")
    if not originals:
        return {}
    xs = [transform[0] for transform in originals.values()]
    zs = [transform[2] for transform in originals.values()]
    cx, cz = (min(xs) + max(xs)) / 2, (min(zs) + max(zs)) / 2
    direction = degrees // 90
    return {index: [round(cx - direction * (z - cz), 4), y,
                    round(cz + direction * (x - cx), 4), rx, ry + degrees, rz]
            for index, (x, y, z, rx, ry, rz) in originals.items()}
