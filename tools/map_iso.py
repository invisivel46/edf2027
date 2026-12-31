"""Lightweight isometric projections for Map Lab's model-bound previews."""

from __future__ import annotations

import math

from dxm import ModelProfile, footprint_corners


def camera_axes(x: float, z: float, turn: int) -> tuple[float, float]:
    """Rotate world X/Z by quarter turns before projecting the view."""
    if turn % 4 == 0:
        return x, z
    if turn % 4 == 1:
        return -z, x
    if turn % 4 == 2:
        return -x, -z
    return z, -x


def iso_point(x: float, y: float, z: float, camera: tuple[float, float, float],
              origin: tuple[float, float], scale: float, turn: int = 0) -> tuple[float, float]:
    dx, dz = camera_axes(x - camera[0], z - camera[2], turn)
    return (origin[0] + (dx - dz) * scale / math.sqrt(2),
            origin[1] + (dx + dz) * scale / (2 * math.sqrt(2)) -
            (y - camera[1]) * scale * .9)


def pan_camera(camera: tuple[float, float, float], screen_dx: float, screen_dy: float,
               scale: float, turn: int = 0) -> tuple[float, float, float]:
    """Move the camera so a ground point follows a screen-space drag."""
    if scale <= 0:
        raise ValueError("isometric scale must be positive")
    rotated_x = (screen_dx + 2 * screen_dy) / (math.sqrt(2) * scale)
    rotated_z = (2 * screen_dy - screen_dx) / (math.sqrt(2) * scale)
    world_x, world_z = camera_axes(rotated_x, rotated_z, -turn)
    return camera[0] - world_x, camera[1], camera[2] - world_z


def box_faces(profile: ModelProfile, transform: tuple[float, float, float, float, float, float],
              camera: tuple[float, float, float], origin: tuple[float, float],
              scale: float, turn: int = 0) -> tuple[list[tuple[float, tuple[float, ...]]], tuple[float, ...]]:
    """Return back-to-front side polygons and the top polygon of an object bound."""
    corners = footprint_corners(profile.bounds, transform)
    bottom_y, top_y = transform[1] + profile.bounds[1], transform[1] + profile.bounds[4]
    bottom = [iso_point(x, bottom_y, z, camera, origin, scale, turn) for x, z in corners]
    top = [iso_point(x, top_y, z, camera, origin, scale, turn) for x, z in corners]
    sides = []
    for index in range(4):
        nxt = (index + 1) % 4
        polygon = (*bottom[index], *bottom[nxt], *top[nxt], *top[index])
        x, z = (corners[index][0] + corners[nxt][0]) / 2, (corners[index][1] + corners[nxt][1]) / 2
        depth = sum(camera_axes(x - camera[0], z - camera[2], turn))
        sides.append((depth, polygon))
    top_polygon = tuple(value for point in top for value in point)
    return sorted(sides, key=lambda item: item[0]), top_polygon
