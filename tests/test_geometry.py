"""Geometry sanity tests for the reusable parts and the worked example."""

import pytest
from build123d import Pos

from gridfinity import (
    GF_BASE_H,
    GF_WALL,
    bin_inner_space,
    base_foot,
    carcass_height,
    grip_groove,
    lip_base,
    outer_shape,
    stacking_lip_cutter_1x1,
    tiled_feet,
    trough,
    weight_saving_punch_squeezed_hexagon,
)
from gridfinity.examples.pcb_shelf import PcbShelfParams, build_pcb_shelf


def size(part):
    bb = part.bounding_box()
    return (bb.size.X, bb.size.Y, bb.size.Z)


def test_heights():
    assert carcass_height(10) == pytest.approx(69.65)
    assert lip_base(10) == pytest.approx(65.25)


def test_base_foot_is_valid_and_sits_below_zero():
    foot = base_foot()
    assert foot.is_valid
    bb = foot.bounding_box()
    assert bb.min.Z == pytest.approx(-GF_BASE_H, abs=1e-6)
    assert bb.max.Z == pytest.approx(0.1, abs=1e-6)
    assert (bb.size.X, bb.size.Y) == pytest.approx((41.5, 41.5), abs=1e-6)


def test_tiled_feet_envelope():
    feet = tiled_feet(5, 3)
    assert feet.is_valid
    assert size(feet) == pytest.approx((5 * 42 - 0.5, 3 * 42 - 0.5, 4.85), abs=1e-6)


def test_outer_shape_dimensions():
    body = outer_shape(10, 5, 3)
    assert body.is_valid
    assert size(body) == pytest.approx((209.5, 125.5, 69.65), abs=1e-6)


def test_cutters_are_valid_solids():
    cutters = [
        bin_inner_space(31.2, carcass_height(10), 5, 3),
        bin_inner_space(
            31.2,
            carcass_height(10),
            5,
            3,
            wall=(2.4, GF_WALL, 2.4, -20.0),
            rib_height=3.0,
        ),
        stacking_lip_cutter_1x1(),
        trough(0, 50.55, 207.1, 22, 1.2, 31.2, r=2.55),
        weight_saving_punch_squeezed_hexagon(
            100, 30, 8, 8, 12.8, 2.4, margin=4
        ),
    ]
    for cutter in cutters:
        assert cutter.is_valid
        assert cutter.volume > 0


def test_rib_fillet_ignored_without_extra_rib_thickness():
    base = bin_inner_space(31.2, carcass_height(10), 5, 3, rib_fillet=0.0)
    default = bin_inner_space(31.2, carcass_height(10), 5, 3, rib_fillet=2.4)
    assert default.volume == pytest.approx(base.volume, abs=1e-6)


def test_grip_groove_geometry():
    cutter = grip_groove(100.0, 3.0, 0.8, chamfer=0.6)
    assert cutter.is_valid
    assert cutter.volume > 0
    bb = cutter.bounding_box()
    assert (bb.size.X, bb.size.Y, bb.size.Z) == pytest.approx(
        (100.0, 1.0, 3.0), abs=1e-6
    )

    # The chamfer removes the sharp floor corners, so it cuts less material
    # than the plain stadium prism.
    plain = grip_groove(100.0, 3.0, 0.8, chamfer=0.0)
    assert cutter.volume < plain.volume


def test_rib_fillet_adds_material_to_the_rib():
    sharp = bin_inner_space(
        31.2, carcass_height(10), 5, 3, extra_rib_thickness=2.0, rib_fillet=0.0
    )
    rounded = bin_inner_space(
        31.2, carcass_height(10), 5, 3, extra_rib_thickness=2.0, rib_fillet=2.4
    )
    assert rounded.is_valid
    assert rounded.volume < sharp.volume



def test_pcb_shelf_grip_flutes_cut_material():
    with_grips = build_pcb_shelf()
    no_grips = build_pcb_shelf(PcbShelfParams(grip_count=0))
    assert with_grips.volume < no_grips.volume


def test_pcb_shelf_dimensions():
    part = build_pcb_shelf()
    assert part.is_valid
    assert size(part) == pytest.approx((209.5, 125.5, 74.4), abs=0.05)

    bed_ready = Pos(0, 0, GF_BASE_H) * part
    bb = bed_ready.bounding_box()
    assert bb.min.Z == pytest.approx(0.0, abs=1e-3)
    assert bb.max.Z == pytest.approx(74.4, abs=0.05)
