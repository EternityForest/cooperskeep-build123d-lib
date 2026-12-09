"""Weight-saving perforation tool.

A "squeezed hexagon" is a hexagon elongated in Z with flat top and bottom,
45-degree corner cuts and vertical sides, every corner filleted.  The tool fills
an X-Z region with staggered rows of those holes, extrudes them through a
punch length along Y, and clips to an inset region so a solid frame remains.
"""

import math

from build123d import Box, Compound, Plane, Polygon, Pos, Sketch, extrude, fillet


def squeezed_hex(w: float, h: float, chamfer: float, corner_fillet: float) -> Sketch:
    """A single squeezed-hexagon face centred on the origin."""
    cc = min(chamfer, 0.45 * min(w, h))
    points = (
        (w / 2, h / 2 - cc),
        (w / 2, -h / 2 + cc),
        (w / 2 - cc, -h / 2),
        (-w / 2 + cc, -h / 2),
        (-w / 2, -h / 2 + cc),
        (-w / 2, h / 2 - cc),
        (-w / 2 + cc, h / 2),
        (w / 2 - cc, h / 2),
    )
    poly = Polygon(*points, align=None)
    radius_max = 0.5 * min(min(w, h) - 2 * cc - 0.2, cc * 1.3)
    radius = max(0.0, min(corner_fillet, radius_max))
    return fillet(poly.vertices(), radius) if radius > 1e-9 else poly


def weight_saving_punch_squeezed_hexagon(
    x: float,
    z: float,
    punch_length: float,
    hex_w: float = 0.0,
    hex_h: float = 0.0,
    gap: float = 0.0,
    chamfer: float = 0.0,
    corner_fillet: float = 0.0,
    margin: float = 0.0,
) -> Compound:
    """Staggered squeezed-hex punch filling ``x`` (wide) by ``z`` (tall).

    The local region spans ``x`` and ``z`` centred on X and starting at local
    ``z = 0``, extruded ``punch_length`` along Y and centred on Y.  A solid
    frame ``margin`` wide is left on every edge.  Subtract it from a wall or
    divider to lighten it.
    """
    xr = max(0.1, x - 2 * margin)
    zr = max(0.1, z - 2 * margin)

    hh = hex_h if hex_h > 0 else zr / 3
    hw = hex_w if hex_w > 0 else hh / 1.6
    gp = gap if gap > 0 else hw * 0.15
    ch = chamfer if chamfer > 0 else hw * 0.22
    fr = corner_fillet if corner_fillet > 0 else hw * 0.10

    n_cols = max(1, int(math.floor((xr + gp) / (hw + gp))))
    gap_x = (xr - n_cols * hw) / (n_cols - 1) if n_cols > 1 else 0.0
    pitch_x = hw + gap_x
    pitch_z = hh + gp
    z_top = zr - hh / 2
    n_rows = int(math.ceil(zr / pitch_z)) + 1

    # Row Z-centres, laid out from the top down.  Rows stop once their top drops
    # to (or below) the region floor.
    row_centers = []
    for row in range(n_rows + 1):
        zc = z_top - row * pitch_z
        if zc + hh / 2 <= 0.001:
            break
        row_centers.append(zc)

    # Extrude one hex solid, then place copies.  Building the pattern from a
    # single solid is much faster than extruding a compound of 2D faces.
    def hex_solid(height: float):
        return extrude(
            Plane.XZ * squeezed_hex(hw, height, ch, fr),
            amount=punch_length / 2,
            both=True,
        )

    # If the bottom-most row would poke through the floor its bottom gets clipped
    # flat, cutting off the corner fillets and leaving 90-degree stress risers.
    # Instead, vertically compress that row so its top stays put and its (filleted)
    # bottom edge just touches the floor, preserving the rounded corners.
    bottom_center = None
    if row_centers and row_centers[-1] - hh / 2 < 0.0:
        bottom_height = row_centers[-1] + hh / 2
        if bottom_height > 0.001:
            row_centers[-1] = bottom_height / 2
            bottom_center = row_centers[-1]
        else:
            row_centers.pop()

    full_hex = hex_solid(hh)
    bottom_hex = hex_solid(2 * bottom_center) if bottom_center is not None else None

    solids = []
    for row, zc in enumerate(row_centers):
        # Stagger every other row, but a single column cannot stagger, so it
        # simply stacks - otherwise narrow regions would drop the odd rows
        # (including the bottom row) and leave large vertical gaps.
        if n_cols >= 2 and row % 2 == 1:
            columns = range(n_cols - 1)
            offset = pitch_x / 2
        else:
            columns = range(n_cols)
            offset = 0.0
        hex_face = (
            bottom_hex
            if (bottom_hex is not None and zc == bottom_center)
            else full_hex
        )
        for i in columns:
            px = -xr / 2 + hw / 2 + offset + i * pitch_x
            solids.append(Pos(px, 0, zc + margin) * hex_face)

    if not solids:
        raise ValueError("weight-saving region is too small for any hexagons")

    pattern = Compound(children=solids)
    clip = Pos(0, 0, margin + zr / 2) * Box(xr, punch_length + 2, zr)
    return pattern & clip
