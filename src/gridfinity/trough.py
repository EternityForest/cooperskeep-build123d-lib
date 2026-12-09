"""Reusable subtractive trough (bay) cutter."""

import math

from build123d import Part

from .profiles import loft_profiles


def trough(
    cx: float,
    cy: float,
    x: float,
    y: float,
    z_bot: float,
    z_top: float,
    draft: float = 4.0,
    r: float = 3.0,
    floor_fillet: float = 3.0,
    overshoot: float = 10.0,
) -> Part:
    """Box-section channel with draft, rounded vertical corners and a filleted floor.

    ``x`` and ``y`` are the top footprint; the walls narrow toward the bottom by
    ``draft`` degrees.  Above ``z_top`` the cutter continues straight for
    ``overshoot`` mm so it punches cleanly through surrounding material.
    """
    draft_tan = math.tan(math.radians(draft))
    ff = floor_fillet

    if ff > 0:
        fillet_zs = [z_bot + ff * t for t in (0.0, 0.2, 0.4, 0.6, 0.8, 0.95, 1.0)]
    else:
        fillet_zs = [z_bot]
    straight_zs = [
        z_bot + ff + (z_top - (z_bot + ff)) * t for t in (0.25, 0.5, 0.75, 1.0)
    ]
    zs = fillet_zs + straight_zs + [z_top + overshoot]

    profiles = []
    for z in zs:
        z_clamped = min(z, z_top)
        dc = z_clamped - z_bot
        finish = (
            ff - math.sqrt(max(0.0, ff * ff - (ff - dc) ** 2)) if dc < ff else 0.0
        )
        shrink = 2 * draft_tan * (z_top - z_clamped)
        sx = x - 2 * finish - shrink
        sy = y - 2 * finish - shrink
        radius = max(0.2, min(r, sx / 2 - 0.01, sy / 2 - 0.01))
        profiles.append((sx, sy, radius, z, cx, cy))
    return loft_profiles(profiles)
