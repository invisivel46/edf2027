"""Distance-spaced samples for painting map object clones along a drag path."""

from __future__ import annotations

import math


def stroke_samples(start: tuple[float, float], end: tuple[float, float],
                   spacing: float, carry: float = 0) -> tuple[list[tuple[float, float]], float]:
    """Return new stamp locations and distance since the last stamp."""
    if not math.isfinite(spacing) or spacing <= 0 or not 0 <= carry < spacing:
        raise ValueError("invalid brush spacing or carry")
    length = math.dist(start, end)
    if not math.isfinite(length):
        raise ValueError("non-finite brush path")
    if length == 0:
        return [], carry
    points = []
    distance = spacing - carry
    while distance <= length + 1e-8:
        fraction = min(1.0, distance / length)
        points.append((start[0] + (end[0] - start[0]) * fraction,
                       start[1] + (end[1] - start[1]) * fraction))
        distance += spacing
    remainder = (carry + length) - len(points) * spacing
    return points, max(0.0, min(remainder, spacing - 1e-9))
