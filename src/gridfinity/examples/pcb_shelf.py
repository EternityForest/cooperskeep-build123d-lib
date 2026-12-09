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
    GF_R_CORNER,
    GF_WALL,
    bin_inner_space,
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
    floor_t: float = 1.2  # material left under a trough

    n_troughs: int = 5
    trough_y: float = 22.0  # trough width (front-to-back) at the top
    ridge: float = 2.5  # ridge width left between troughs
    trough_draft: float = 4.0  # degrees, narrower toward the bottom
    trough_round: float = 3.0  # trough floor fillet

    punch: bool = True
    hex_w: float = 8.0
    hex_h: float = 12.8  # 8 x 1.6, "squeezed"
    hex_gap: float = 2.4
    hex_margin: float = 4.0
    ridge_z0: float = 2.0  # solid floor kept under the divider punches


def build_pcb_shelf(params: PcbShelfParams | None = None) -> Part:
    """Build the shelf in the library frame (feet hang below ``z = 0``)."""
    p = params or PcbShelfParams()

    w, d, h = p.w_units, p.d_units, p.h_units
    inner_height = lip_base(h) - 3 - 1.4  # straight cavity top below lip support

    env_w = w * GF_GRID - GF_GAP
    env_d = d * GF_GRID - GF_GAP
    in_w = env_w - 2 * GF_WALL
    in_d = env_d - 2 * GF_WALL

    # Troughs are packed against the back (+Y) wall; their corner radius matches
    # the cavity's inner radius so they align with the back wall.
    trough_r = GF_R_CORNER - GF_WALL
    spacing = p.trough_y + p.ridge
    cy_back = in_d / 2 - p.trough_y / 2

    body = outer_shape(h, w, d) + tiled_feet(w, d)

    cavity = bin_inner_space(p.base_h, inner_height, w, d)
    body -= cavity
    # A copy of the cavity brought forward removes the front wall only.
    body -= Pos(0, -20, 0) * cavity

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
        wall_h = inner_height - p.base_h
        punch_len = GF_WALL + 4

        body -= Pos(0, env_d / 2, wall_z0) * weight_saving_punch_squeezed_hexagon(
            env_w,
            wall_h,
            punch_len,
            p.hex_w,
            p.hex_h,
            p.hex_gap,
            margin=p.hex_margin,
        )
        for sx in (-1, 1):
            body -= (
                Pos(sx * env_w / 2, 0, wall_z0)
                * Rot(0, 0, 90)
                * weight_saving_punch_squeezed_hexagon(
                    env_d,
                    wall_h,
                    punch_len,
                    p.hex_w,
                    p.hex_h,
                    p.hex_gap,
                    margin=p.hex_margin,
                )
            )

        # Lower side walls: perforate the base region in each gap between
        # dividers.  The punch is bounded to the trough's straight opening at the
        # side-wall face (not its full width) so the hex bounding box stays clear
        # of the divider walls and the trough corner / floor fillets, and it only
        # pierces the 1.2 mm wall rather than gouging toward those fillets.
        side_open_w = p.trough_y - 2 * trough_r
        side_low_punch = GF_WALL + 5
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
                        p.hex_w,
                        p.hex_h,
                        p.hex_gap,
                        margin=p.hex_margin,
                    )
                )

        for k in range(p.n_troughs - 1):
            cy = cy_back - (p.n_troughs - 1 - k) * spacing + spacing / 2
            body -= Pos(0, cy, p.ridge_z0) * weight_saving_punch_squeezed_hexagon(
                in_w,
                p.base_h - p.ridge_z0,
                p.ridge + 8,
                p.hex_w,
                p.hex_h,
                p.hex_gap,
                margin=p.hex_margin,
            )

    body -= stacking_lip_tool(h, w, d)
    return body


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="build/pcb_shelf.stl", help="STL output path")
    parser.add_argument("--step", default=None, help="optional STEP output path")
    parser.add_argument("--tolerance", type=float, default=0.05, help="STL linear tolerance (mm)")
    parser.add_argument(
        "--angular-tolerance", type=float, default=0.2, help="STL angular tolerance (rad)"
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
