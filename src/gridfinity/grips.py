"""Reusable subtractive grip grooves (flutes)."""

from build123d import Part, Pos, Rot

from .profiles import loft_profiles


def grip_groove(
    length: float,
    height: float,
    depth: float,
    chamfer: float = 0.6,
    end_radius: float | None = None,
    overshoot: float = 0.2,
) -> Part:
    """Rounded-end grip groove with a chamfered inset (floor) face.

    Local frame: ``length`` runs along X, ``height`` along Z, and the cut goes
    ``depth`` into -Y from the outer face at ``y = 0``.  A small ``overshoot``
    skirt pokes back out at +Y so the groove opens cleanly through the wall
    surface.

    The inset face at ``y = -depth`` is chamfered by ``chamfer`` mm (45 degrees)
    all round; the chamfer runs up the side walls, leaving a small flat floor.
    That removes the sharp internal corner so the groove is easier to print and
    clean.  ``end_radius`` defaults to ``height / 2`` (fully rounded, stadium
    ends).
    """
    if chamfer < 0 or chamfer >= depth:
        raise ValueError("chamfer must be non-negative and smaller than depth")
    if chamfer > 0 and (2 * chamfer >= height or 2 * chamfer >= length):
        raise ValueError("chamfer leaves no flat floor")

    radius = height / 2 if end_radius is None else float(end_radius)
    full = (length, height, radius)

    if chamfer > 0:
        floor_h = height - 2 * chamfer
        floor_r = max(0.2, min(radius - chamfer, floor_h / 2 - 1e-4))
        floor = (length - 2 * chamfer, floor_h, floor_r)
        profiles = [
            (*floor, 0.0, 0.0, 0.0),
            (*full, chamfer, 0.0, 0.0),
            (*full, depth, 0.0, 0.0),
            (*full, depth + overshoot, 0.0, 0.0),
        ]
    else:
        profiles = [
            (*full, 0.0, 0.0, 0.0),
            (*full, depth + overshoot, 0.0, 0.0),
        ]

    # Loft is built along +Z, then rotated so +Z becomes +Y (depth direction)
    # and shifted so the wall face sits at y = 0.
    return Pos(0, -depth, 0) * Rot(-90, 0, 0) * loft_profiles(profiles)