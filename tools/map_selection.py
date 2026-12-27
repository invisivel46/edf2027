"""Coordinate operations shared by Map Lab's rectangular selection and group drag."""

from __future__ import annotations

import math


def script_zones(script: str) -> list[tuple[float, float, float]]:
    """Find simple waitnear commands for the editor's map preview."""
    zones = []
    for line in script.splitlines():
        words = line.strip().split()
        if len(words) < 4 or words[0].casefold() != "waitnear":
            continue
        try:
            x, z, radius = map(float, words[1:4])
        except ValueError:
            continue
        if all(math.isfinite(value) for value in (x, z, radius)) and radius > 0:
            zones.append((x, z, radius))
    return zones


def script_objects(script: str) -> list[tuple[str, float, float]]:
    """Find fixed object placements for the editor's map preview."""
    objects = []
    for line in script.splitlines():
        words = line.strip().split()
        if len(words) not in (5, 6) or words[0].casefold() != "place":
            continue
        try:
            x, y, z = map(float, words[2:5])
            yaw = float(words[5]) if len(words) == 6 else 0.0
        except ValueError:
            continue
        if all(math.isfinite(value) for value in (x, y, z, yaw)):
            objects.append((words[1], x, z))
    return objects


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
