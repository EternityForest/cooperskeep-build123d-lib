"""Rounded-rectangle primitives and lofts shared by every part.

All reusable parts are built by lofting rounded rectangles.  Keeping the
sections as real ``RectangleRounded`` faces means the inner and outer surfaces
are exact and easy to reason about, with no hand-written polyhedra.
"""

from functools import reduce
from operator import add
from typing import Iterable, Sequence

from build123d import Part, Pos, RectangleRounded, Sketch, loft


def rounded_rect(
    width: float,
    depth: float,
    radius: float,
    z: float = 0.0,
    cx: float = 0.0,
    cy: float = 0.0,
) -> Sketch:
    """A centred rounded rectangle on the XY plane at height ``z``."""
    radius = max(1e-4, min(radius, min(width, depth) / 2 - 1e-4))
    return Pos(cx, cy, z) * RectangleRounded(width, depth, radius)


# A loft profile is (width, depth, radius, z, cx, cy).
Profile = Sequence[float]


def loft_profiles(profiles: Iterable[Profile]) -> Part:
    """Loft rounded rectangles located at the supplied z heights.

    ``ruled=True`` joins consecutive sections with straight surfaces, matching
    the OpenSCAD ``skin(..., slices=0)`` behaviour and keeping the spec profile
    exact (a smooth B-spline loft can overshoot the envelope by a few microns).
    """
    sections = [rounded_rect(*profile) for profile in profiles]
    return loft(sections, ruled=True)


def union(parts: Iterable[Part]) -> Part:
    """Boolean-union a group of parts."""
    parts = list(parts)
    if not parts:
        raise ValueError("union() needs at least one part")
    return reduce(add, parts)
