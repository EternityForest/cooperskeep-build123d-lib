"""Reusable inner-space (cavity) cutter."""

import math

from build123d import Part

from .constants import GF_GAP, GF_GRID, GF_R_CORNER, GF_WALL
from .profiles import loft_profiles


def bin_inner_space(
    bottom_thickness: float,
    height: float,
    w: int,
    d: int,
    wall: float = GF_WALL,
    rib: float = 3.0,
    taper: float = 1.4,
    open_height: float = 10.0,
    floor_fillet: float = 2.0,
) -> Part:
    """Cavity cutter for a ``w x d`` bin.

    The cutter provides a floor fillet, a straight cavity with ``wall``-thick
    walls up to ``height``, a 45-degree taper that grows the wall to
    ``GF_LIP_DEPTH``, a straight ``rib`` at that depth, and an extra
    ``open_height`` so the top is always cut fully open.
    """
    width = w * GF_GRID - GF_GAP - 2 * wall
    depth = d * GF_GRID - GF_GAP - 2 * wall
    radius = GF_R_CORNER - wall
    ff = floor_fillet

    fillet_zs = [bottom_thickness + ff * t for t in (0.0, 0.3, 0.6, 0.85, 1.0)]
    zs = fillet_zs + [
        height,
        height + taper,
        height + taper + rib,
        height + taper + rib + open_height,
    ]

    profiles = []
    for z in zs:
        dz = z - bottom_thickness
        finish = (
            ff - math.sqrt(max(0.0, ff * ff - (ff - dz) ** 2)) if dz < ff else 0.0
        )
        if z <= height:
            narrow = 0.0
        elif z <= height + taper:
            narrow = z - height
        else:
            narrow = taper
        profiles.append(
            (
                width - 2 * finish - 2 * narrow,
                depth - 2 * finish - 2 * narrow,
                max(0.2, radius - finish - narrow),
                z,
                0.0,
                0.0,
            )
        )
    return loft_profiles(profiles)
