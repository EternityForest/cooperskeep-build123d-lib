"""Gridfinity shelf for holding PCBs (5 x 3 x 10U by default).

This is the worked example for the library and a starting point for variants:
copy :class:`PcbShelfParams`, change the values, and call
:func:`build_pcb_shelf`.

Render:
    uv run pcb-shelf --out build/pcb_shelf.stl
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from build123d import Part, Pos, Rot, export_step, export_stl

from gridfinity import (
    GF_BASE_H,
    GF_GAP,
    GF_GRID,
    GF_LIP_DEPTH,
    GF_R_CORNER,
    GF_WALL,
    bin_inner_space,
    carcass_height,
    grip_groove,
    lip_base,
    outer_shape,
    stacking_lip_tool,
    tiled_feet,
    trough,
    weight_saving_punch_squeezed_hexagon,
)


@dataclass
class PcbShelfParams:
    """Dimensions for one PCB shelf.  Change these to make a variant."""

    w_units: int = 5
    d_units: int = 3
    h_units: int = 10

    base_h: float = 31.2  # solid base the troughs are cut into
    floor_t: float = 0.6  # material left under a trough

    # Walls are (left, back, right, front).  Side walls can go up to 2.4 mm
    # (just under GF_LIP_DEPTH); the negative front wall opens the front above
    # base_h.  Extra rib thickness helps top items not fall onto bottom items
    side_wall: float = 2.4
    back_wall: float = GF_WALL
    front_open: float = -20.0
    rib_height: float = 3.0
    extra_rib_thickness: float = 3.2
    rib_fillet: float = 6  # rounds the rib's inner corners (extra rib only)

    n_troughs: int = 5
    trough_y: float = 22.0  # trough width (front-to-back) at the top
    ridge: float = 2.5  # ridge width left between troughs
    trough_draft: float = 4.0  # degrees, narrower toward the bottom
    trough_round: float = 3.0  # trough floor fillet

    punch: bool = True
    ridge_z0: float = 2.0  # solid floor kept under the divider punches

    # Grip flutes on the outside of the side and back walls.
    grip_count: int = 2
    grip_height: float = 3.0
    grip_gap: float = 2.0
    grip_top: float = 3.0  # top of the top flute, below the lip top
    grip_depth: float = 0.8
    grip_inset: float = 12.0  # from each sharp envelope corner
    grip_chamfer: float = 0.6  # on the flute's inset (floor) face


def build_pcb_shelf(params: PcbShelfParams | None = None) -> Part:
    """Build the shelf in the library frame (feet hang below ``z = 0``)."""
    p = params or PcbShelfParams()

    w, d, h = p.w_units, p.d_units, p.h_units
    walls = (p.side_wall, p.back_wall, p.side_wall, p.front_open)

    env_w = w * GF_GRID - GF_GAP
    env_d = d * GF_GRID - GF_GAP
    in_w = env_w - 2 * p.side_wall
    back_face = env_d / 2 - p.back_wall

    # Troughs are packed against the back (+Y) wall; their corner radius matches
    # the cavity's inner radius (set by the thicker side walls) so they align
    # with the back wall.
    trough_r = GF_R_CORNER - p.side_wall
    spacing = p.trough_y + p.ridge
    cy_back = back_face - p.trough_y / 2

    body = outer_shape(h, w, d) + tiled_feet(w, d)

    # One cavity: the negative front wall extends it through the front face,
    # opening the front above base_h without a second cutter copy.
    body -= bin_inner_space(
        p.base_h,
        carcass_height(h),
        w,
        d,
        wall=walls,
        rib_height=p.rib_height,
        extra_rib_thickness=p.extra_rib_thickness,
        rib_fillet=p.rib_fillet,
    )

    for k in range(p.n_troughs):
        cy = cy_back - (p.n_troughs - 1 - k) * spacing
        body -= trough(
            0,
            cy,
            in_w,
            p.trough_y,
            p.floor_t,
            p.base_h,
            draft=p.trough_draft,
            r=trough_r,
            floor_fillet=p.trough_round,
        )

    if p.punch:
        wall_z0 = p.base_h

        # Highest z where the thinnest straight cavity wall ends; the automatic
        # 45-degree taper starts above it, so keep the upper perforation below.
        rib_bottom = lip_base(h) - p.rib_height
        thinnest_wall = min(wall for wall in walls if wall >= 0)
        max_taper = max(0.0, GF_LIP_DEPTH + p.extra_rib_thickness - thinnest_wall)
        wall_h = rib_bottom - max_taper - p.base_h
        punch_len = max(p.side_wall, p.back_wall) + 4

        body -= Pos(0, env_d / 2, wall_z0) * weight_saving_punch_squeezed_hexagon(
            env_w,
            wall_h,
            punch_len,
        )
        for sx in (-1, 1):
            body -= (
                Pos(sx * env_w / 2, 0, wall_z0)
                * Rot(0, 0, 90)
                * weight_saving_punch_squeezed_hexagon(
                    env_d,
                    wall_h,
                    punch_len,
                    margin=6,
                )
            )

        # Lower side walls: perforate the base region in each gap between
        # dividers.  The punch is bounded to the trough's straight opening at the
        # side-wall face (not its full width) so the hex bounding box stays clear
        # of the divider walls and the trough corner / floor fillets, and it only
        # pierces the wall rather than gouging toward those fillets.
        side_open_w = p.trough_y - 2 * trough_r
        side_low_punch = max(p.side_wall, p.back_wall) + 15
        for sx in (-1, 1):
            for k in range(p.n_troughs):
                cy = cy_back - (p.n_troughs - 1 - k) * spacing
                body -= (
                    Pos(sx * env_w / 2, cy, 0)
                    * Rot(0, 0, 90)
                    * weight_saving_punch_squeezed_hexagon(
                        side_open_w,
                        p.base_h,
                        side_low_punch,
                        margin=1.2,
                    )
                )

        # Front and back bottom walls: perforate the base region of the front
        # (above it the front is already open) and back walls to match the side
        # walls.  Kept to the inner width with the usual margin so the hexes stay
        # clear of the rounded outer corners.
        for sy in (-1, 1):
            body -= Pos(0, sy * env_d / 2, 0) * weight_saving_punch_squeezed_hexagon(
                env_w,
                p.base_h,
                side_low_punch,
                margin=4,
            )

        for k in range(p.n_troughs - 1):
            cy = cy_back - (p.n_troughs - 1 - k) * spacing + spacing / 2
            body -= Pos(0, cy, p.ridge_z0) * weight_saving_punch_squeezed_hexagon(
                in_w,
                p.base_h - p.ridge_z0,
                p.ridge + 8,
                margin=4,
            )

    # Grip flutes: two rounded-end grooves on each side and the back, starting
    # below the lip top.  Groove lengths stop 12 mm short of the sharp envelope
    # corners, so both ends land on the flat part of each wall.
    side_len = env_d - 2 * p.grip_inset
    back_len = env_w - 2 * p.grip_inset
    for k in range(p.grip_count):
        cz = (
            carcass_height(h)
            - p.grip_top
            - p.grip_height / 2
            - k * (p.grip_height + p.grip_gap)
        )
        flute = grip_groove(
            back_len,
            p.grip_height,
            p.grip_depth,
            chamfer=p.grip_chamfer,
        )
        body -= Pos(0, env_d / 2, cz) * flute

        side_flute = grip_groove(
            side_len,
            p.grip_height,
            p.grip_depth,
            chamfer=p.grip_chamfer,
        )
        for sx in (-1, 1):
            body -= Pos(sx * env_w / 2, 0, cz) * Rot(0, 0, -sx * 90) * side_flute

    body -= stacking_lip_tool(h, w, d)
    return body


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="build/pcb_shelf.stl", help="STL output path")
    parser.add_argument("--step", default=None, help="optional STEP output path")
    parser.add_argument(
        "--tolerance", type=float, default=0.05, help="STL linear tolerance (mm)"
    )
    parser.add_argument(
        "--angular-tolerance",
        type=float,
        default=0.2,
        help="STL angular tolerance (rad)",
    )
    args = parser.parse_args(argv)

    # Lift so the feet sit on the print bed.
    part = Pos(0, 0, GF_BASE_H) * build_pcb_shelf()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    export_stl(
        part,
        str(out),
        tolerance=args.tolerance,
        angular_tolerance=args.angular_tolerance,
    )

    if args.step:
        step_out = Path(args.step)
        step_out.parent.mkdir(parents=True, exist_ok=True)
        export_step(part, str(step_out))

    bb = part.bounding_box()
    print(f"wrote {out}")
    print(f"size {bb.size.X:.2f} x {bb.size.Y:.2f} x {bb.size.Z:.2f} mm")


if __name__ == "__main__":
    main()
