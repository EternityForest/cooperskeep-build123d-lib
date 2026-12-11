"""Reusable inner-space (cavity) cutter."""

import math
from numbers import Real

from build123d import Part

from .constants import (
    GF_GAP,
    GF_GRID,
    GF_LIP_DEPTH,
    GF_LIP_H,
    GF_R_CORNER,
    GF_WALL,
)
from .profiles import loft_profiles

# Wall thickness order matches clockwise (western reading) order:
# left = -X, back = +Y, right = +X, front = -Y.
WallSpec = float | tuple[float, float, float, float]


def _wall_tuple(wall: WallSpec) -> tuple[float, float, float, float]:
    """Normalise ``wall`` to ``(left, back, right, front)``."""
    if isinstance(wall, Real):
        return (float(wall),) * 4
    walls = tuple(float(value) for value in wall)
    if len(walls) != 4:
        raise ValueError("wall must be a number or a (left, back, right, front) tuple")
    return walls


def bin_inner_space(
    bottom_thickness: float,
    height: float,
    w: int,
    d: int,
    wall: WallSpec = GF_WALL,
    rib_height: float = 3.0,
    extra_rib_thickness: float = 0.0,
    floor_fillet: float = 2.0,
) -> Part:
    """Cavity cutter for a ``w x d`` bin.

    ``bottom_thickness`` is the local z of the cavity floor.  ``height`` is the
    local z of the bin's very top, **including the stacking lip**; for a
    standard ``h``-unit bin pass :func:`carcass_height` ``(h)``.

    ``wall`` is either one thickness for all four sides or a
    ``(left, back, right, front)`` tuple in clockwise order (left = -X,
    back = +Y, right = +X, front = -Y).  A negative value extends the cavity
    outward past that side's envelope face, removing the wall there -- use a
    negative front wall to open the front of a shelf.

    ``rib_height`` is the straight lip-support rib immediately below the lip.
    ``extra_rib_thickness`` adds to the rib's thickness; keep it ``0`` for a
    stackable Gridfinity part, because any positive value makes the rib deeper
    than the 2.6 mm lip and breaks BRIX-extension stackability.

    Everything else is derived: the lip base, a 45-degree taper from each
    side's wall to the rib thickness, the cavity centre/radius, and an open
    margin above the top so the cavity is cut fully open.
    """
    left, back, right, front = _wall_tuple(wall)
    walls = (left, back, right, front)

    half_w = (w * GF_GRID - GF_GAP) / 2
    half_d = (d * GF_GRID - GF_GAP) / 2

    ff = floor_fillet
    lip_base = height - GF_LIP_H
    rib_bottom = lip_base - rib_height
    rib_thickness = GF_LIP_DEPTH + extra_rib_thickness
    open_margin = 1.0

    if rib_bottom <= bottom_thickness:
        raise ValueError("height leaves no room for the cavity and rib")

    def taper_start(side_wall: float) -> float:
        """z where this side starts its 45-degree taper (``inf`` if negative)."""
        if side_wall < 0:
            return math.inf
        return rib_bottom - max(0.0, rib_thickness - side_wall)

    starts = [taper_start(side_wall) for side_wall in walls]

    def wall_offset(side_wall: float, start: float, z: float) -> float:
        """Inward offset of one side at height ``z``."""
        if side_wall < 0:
            return side_wall  # open side: no wall, taper or rib
        target = max(side_wall, rib_thickness)
        if z <= start:
            return side_wall
        if z < rib_bottom:
            return min(target, side_wall + (z - start))
        return target

    def finish_at(z: float) -> float:
        """Floor-fillet inset at height ``z``."""
        dz = z - bottom_thickness
        if dz >= ff:
            return 0.0
        return ff - math.sqrt(max(0.0, ff * ff - (ff - dz) ** 2))

    zs = [bottom_thickness + ff * t for t in (0.0, 0.3, 0.6, 0.85, 1.0)]
    zs += [start for start in starts if bottom_thickness < start < rib_bottom]
    zs += [rib_bottom, height, height + open_margin]

    profiles = []
    last_z = None
    for z in sorted(zs):
        if z < bottom_thickness or (last_z is not None and z - last_z < 1e-6):
            continue
        last_z = z

        finish = finish_at(z)
        offsets = [
            wall_offset(side_wall, start, z)
            for side_wall, start in zip(walls, starts)
        ]
        off_left, off_back, off_right, off_front = offsets

        width = 2 * half_w - off_left - off_right - 2 * finish
        depth = 2 * half_d - off_back - off_front - 2 * finish
        radius = GF_R_CORNER - max(0.0, max(offsets)) - finish
        cx = (off_left - off_right) / 2
        cy = (off_front - off_back) / 2
        profiles.append((width, depth, max(0.2, radius), z, cx, cy))
    return loft_profiles(profiles)
