"""Reusable Gridfinity base feet.

Coordinate convention: the big 41.5 x 41.5 face is on ``z = 0`` and the body
hangs DOWN to ``z = -GF_BASE_H``.  A small ``overlap`` extends above ``z = 0``
so the foot fuses cleanly to a body sitting on that plane.
"""

from build123d import Part, Pos

from .constants import (
    GF_BASE_H,
    GF_BASE_PROFILE,
    GF_GRID,
    GF_R_CORNER,
    GF_TOP,
)
from .profiles import loft_profiles, union


def base_foot(overlap: float = 0.1) -> Part:
    """One 1x1 Gridfinity foot, big face on ``z = 0``."""
    top = GF_TOP
    span = GF_BASE_PROFILE[3][0] - GF_BASE_PROFILE[0][0]

    samples = (
        # (size, radius, z)
        (top - 2 * span, GF_R_CORNER - span, -GF_BASE_H),
        (
            top - 2 * (GF_BASE_PROFILE[3][0] - GF_BASE_PROFILE[1][0]),
            GF_R_CORNER - (GF_BASE_PROFILE[3][0] - GF_BASE_PROFILE[1][0]),
            -(GF_BASE_H - GF_BASE_PROFILE[1][1]),
        ),
        (
            top - 2 * (GF_BASE_PROFILE[3][0] - GF_BASE_PROFILE[2][0]),
            GF_R_CORNER - (GF_BASE_PROFILE[3][0] - GF_BASE_PROFILE[2][0]),
            -(GF_BASE_H - GF_BASE_PROFILE[2][1]),
        ),
        (top, GF_R_CORNER, 0.0),
        (top, GF_R_CORNER, overlap),
    )
    return loft_profiles([(w, w, r, z, 0.0, 0.0) for w, r, z in samples])


def tiled_feet(w: int, d: int, overlap: float = 0.1) -> Part:
    """``w x d`` feet on the 42 mm grid, centred on the origin."""
    foot = base_foot(overlap=overlap)
    return union(
        Pos((i - (w - 1) / 2) * GF_GRID, (j - (d - 1) / 2) * GF_GRID, 0) * foot
        for i in range(w)
        for j in range(d)
    )
