"""Negative stacking-lip cutter.

The lip is produced by carving a funnel-shaped mouth out of the top of the
wall.  The funnel follows the spec profile and is built from lofted rounded
rectangles (never a swept ring, whose miters produce lens artifacts at the
rounded cell corners).
"""

from build123d import Part, Pos

from .constants import (
    GF_GRID,
    GF_LIP_DEPTH,
    GF_LIP_H,
    GF_R_CORNER,
    GF_TOP,
    lip_base,
)
from .profiles import loft_profiles, union


def lip_offset(z: float) -> float:
    """Funnel offset outward from the rib's inner face at height ``z``."""
    if z <= 0.7:
        return z
    if z <= 2.5:
        return 0.7
    return z - 1.8


def stacking_lip_cutter_1x1(land: float = 0.25, overlap: float = 0.2) -> Part:
    """One reusable 1x1 inverse-lip funnel, ``z = 0`` at the lip base."""
    inner = GF_TOP - 2 * GF_LIP_DEPTH
    inner_radius = GF_R_CORNER - GF_LIP_DEPTH
    depth_max = GF_LIP_DEPTH - land
    z_cap = depth_max + 1.8

    profiles = []
    for z in sorted((0.0, 0.7, 2.5, z_cap, GF_LIP_H + 0.5)):
        # Push the very bottom into the wall so the cut never leaves a
        # zero-thickness (coincident) face.
        base = overlap * max(0.0, 1 - z / 0.7)
        d = min(lip_offset(min(z, GF_LIP_H)) + base, depth_max)
        size = inner + 2 * d
        profiles.append((size, size, inner_radius + d, z, 0.0, 0.0))
    return loft_profiles(profiles)


def stacking_lip_tool(h: int, w: int, d: int) -> Part:
    """Tile the 1x1 lip cutter on the 42 mm grid at the lip base of an h-unit bin."""
    cutter = stacking_lip_cutter_1x1()
    z = lip_base(h)
    return union(
        Pos((i - (w - 1) / 2) * GF_GRID, (j - (d - 1) / 2) * GF_GRID, z) * cutter
        for i in range(w)
        for j in range(d)
    )
