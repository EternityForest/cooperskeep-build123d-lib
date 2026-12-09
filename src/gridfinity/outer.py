"""Reusable outer carcass volume."""

from build123d import Part, extrude

from .constants import GF_GAP, GF_GRID, GF_R_CORNER, carcass_height
from .profiles import rounded_rect


def outer_shape(h: int, w: int, d: int, r: float = GF_R_CORNER) -> Part:
    """Rounded-corner carcass sitting on ``z = 0``.

    Width is ``w*42 - 0.5``, depth ``d*42 - 0.5`` and height spans the foot-top
    plane up to the lip top, ready for the lip tool to be subtracted.
    """
    width = w * GF_GRID - GF_GAP
    depth = d * GF_GRID - GF_GAP
    return extrude(rounded_rect(width, depth, r), amount=carcass_height(h))
