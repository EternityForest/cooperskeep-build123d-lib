"""Fastener holes: captive hex nuts, screw shafts and side-entry slots."""

import math
from pathlib import Path

import pytest
from build123d import (
    Box,
    Cylinder,
    Plane,
    Pos,
    RegularPolygon,
    extrude,
    section,
)
from PIL import Image

from gridfinity.colors import NEGATIVE, POSITIVE
from gridfinity.fasteners import (
    NutInfo,
    demo,
    nut_hole,
    nuts,
    side_entry_captive_nut,
)
from gridfinity.render import Scene

IMG_DIR = Path(__file__).parents[1] / "src" / "gridfinity" / "img"


def _size(part):
    box = part.bounding_box()
    return (box.size.X, box.size.Y, box.size.Z)


def _model_nut(nut):
    """An independent sharp-cornered nut model for fit checks."""
    circumradius = nut.across_flats / math.sqrt(3.0)
    prism = extrude(
        RegularPolygon(radius=circumradius, side_count=6),
        amount=nut.thickness,
    )
    bore = Pos(0, 0, nut.thickness / 2.0) * Cylinder(
        radius=nut.thread_diameter / 2.0, height=nut.thickness + 2.0
    )
    return prism - bore


@pytest.mark.parametrize(
    "nut,thread,flats,thickness",
    [
        (nuts.M3, 3.0, 5.5, 2.4),
        (nuts.M4, 4.0, 7.0, 3.2),
        (nuts.M5, 5.0, 8.0, 4.7),
        (nuts.M6, 6.0, 10.0, 5.0),
        (nuts.M8, 8.0, 13.0, 6.8),
    ],
)
def test_nuts_catalogue(nut, thread, flats, thickness):
    assert nut.thread_diameter == pytest.approx(thread)
    assert nut.across_flats == pytest.approx(flats)
    assert nut.thickness == pytest.approx(thickness)
    assert nut.label == f"M{thread:g}"
    assert nut.across_corners == pytest.approx(
        2.0 * flats / math.sqrt(3.0), abs=1e-9
    )


def test_nut_info_validation():
    with pytest.raises(ValueError, match="positive"):
        NutInfo(thread_diameter=0.0, across_flats=5.5, thickness=2.4)
    with pytest.raises(ValueError, match="positive"):
        NutInfo(thread_diameter=3.0, across_flats=-5.5, thickness=2.4)


def test_nut_hole_dimensions_and_colour():
    hole = nut_hole()  # M3, clearance 0.15, height 20

    assert hole.is_valid
    assert tuple(hole.color)[:3] == pytest.approx(tuple(NEGATIVE)[:3])

    pocket_flats = 5.5 + 2.0 * 0.15
    box = hole.bounding_box()
    assert box.min.Z == pytest.approx(0.0, abs=1e-9)
    assert _size(hole) == pytest.approx(
        (pocket_flats * 2.0 / math.sqrt(3.0), pocket_flats, 20.0), abs=1e-6
    )

    slice_ = section(hole, section_by=Plane.XY, height=10.0)
    assert slice_.area == pytest.approx(
        math.sqrt(3.0) / 2.0 * pocket_flats**2, rel=1e-6
    )


def test_nut_hole_clearance_is_per_side():
    default = nut_hole(clearance=0.15).bounding_box().size.Y
    roomy = nut_hole(clearance=0.5).bounding_box().size.Y

    assert roomy - default == pytest.approx(2.0 * (0.5 - 0.15), abs=1e-9)


def test_nut_hole_custom_nut():
    custom = NutInfo(thread_diameter=3.0, across_flats=5.5, thickness=2.4)

    assert _size(nut_hole(nut=custom)) == pytest.approx(
        _size(nut_hole(nut=nuts.M3)), abs=1e-9
    )


def test_nut_hole_validation():
    with pytest.raises(ValueError, match="clearance"):
        nut_hole(clearance=-0.1)
    with pytest.raises(ValueError, match="height"):
        nut_hole(height=0.0)


def test_nut_sits_in_nut_hole_with_clearance():
    host = Pos(0, 0, 10) * Box(30, 30, 20) - nut_hole(height=30.0)
    nut = _model_nut(nuts.M3)

    assert (nut & host).volume == pytest.approx(0.0, abs=1e-6)
    assert nut.distance_to(host) > 0.05


def test_side_entry_dimensions_asymmetric():
    cutter = side_entry_captive_nut()  # M3 defaults

    assert cutter.is_valid
    assert tuple(cutter.color)[:3] == pytest.approx(tuple(NEGATIVE)[:3])

    half_corners = nuts.M3.across_corners / 2.0
    box = cutter.bounding_box()
    assert box.min.X == pytest.approx(-(half_corners + 0.15), abs=1e-9)
    assert box.max.X == pytest.approx(nuts.M3.across_corners + 5.0, abs=1e-9)
    assert box.size.Y == pytest.approx(5.5 + 2.0 * 0.15, abs=1e-9)
    assert box.min.Z == pytest.approx(0.0, abs=1e-9)
    assert box.max.Z == pytest.approx(20.0, abs=1e-9)


def test_side_entry_sections_slot_and_shaft():
    cutter = side_entry_captive_nut(height=20.0)
    slot_height = nuts.M3.thickness + 2.0 * 0.15

    # Within the slot: the rectangular slot profile (the screw circle lies
    # inside it).
    slot_slice = section(cutter, section_by=Plane.XY, height=slot_height / 2.0)
    assert _size(slot_slice)[:2] == pytest.approx(
        (
            nuts.M3.across_corners + 5.0 + nuts.M3.across_corners / 2.0 + 0.15,
            nuts.M3.across_flats + 2.0 * 0.15,
        ),
        abs=1e-6,
    )

    # Above the slot: only the screw shaft remains.
    shaft_slice = section(cutter, section_by=Plane.XY, height=slot_height + 1.0)
    screw_diameter = nuts.M3.thread_diameter + 2.0 * 0.15
    assert _size(shaft_slice)[:2] == pytest.approx(
        (screw_diameter, screw_diameter), abs=1e-6
    )


def test_side_entry_symmetric_centres_on_zero():
    cutter = side_entry_captive_nut(height=20.0, symmetric=True)
    slot_height = nuts.M3.thickness + 2.0 * 0.15

    box = cutter.bounding_box()
    assert box.min.Z == pytest.approx(-10.0, abs=1e-9)
    assert box.max.Z == pytest.approx(10.0, abs=1e-9)

    # The slot is centred on z = 0 and gone above its top face.
    at_zero = section(cutter, section_by=Plane.XY, height=0.0)
    assert at_zero.bounding_box().size.Y == pytest.approx(
        nuts.M3.across_flats + 0.3, abs=1e-6
    )
    above = section(
        cutter, section_by=Plane.XY, height=slot_height / 2.0 + 0.5
    )
    assert above.bounding_box().size.Y == pytest.approx(
        nuts.M3.thread_diameter + 0.3, abs=1e-6
    )


def test_side_entry_slot_length_and_validation():
    cutter = side_entry_captive_nut(slot_length=25.0)

    assert cutter.bounding_box().max.X == pytest.approx(25.0, abs=1e-9)

    with pytest.raises(ValueError, match="slot_length"):
        side_entry_captive_nut(slot_length=1.0)
    with pytest.raises(ValueError, match="clearance"):
        side_entry_captive_nut(clearance=-0.1)
    with pytest.raises(ValueError, match="height"):
        side_entry_captive_nut(height=0.0)


def test_nut_slides_in_from_side_and_screw_fits_shaft():
    host = Pos(0, 0, 10) * Box(40, 30, 20) - side_entry_captive_nut(
        height=30.0, slot_length=25.0
    )

    # The nut travels along the slot from the +X face to the shaft centre.
    for x_position in (0.0, 5.0, 12.0):
        nut = Pos(x_position, 0, 0) * _model_nut(nuts.M3)
        assert (nut & host).volume == pytest.approx(0.0, abs=1e-6)

    centred_nut = _model_nut(nuts.M3)
    assert centred_nut.distance_to(host) > 0.05

    # A plain screw shaft (no head) fits up the vertical shaft.
    screw = Pos(0, 0, 7.5) * Cylinder(
        radius=nuts.M3.thread_diameter / 2.0, height=15.0
    )
    assert (screw & host).volume == pytest.approx(0.0, abs=1e-6)


def test_demos_and_preview_images():
    nut_scene = demo("nut_hole")
    assert isinstance(nut_scene, Scene)
    assert len(nut_scene) == 2
    assert all(shape.volume > 0 for shape in nut_scene)
    nut_shapes = list(nut_scene)
    assert tuple(nut_shapes[0].color)[:3] == pytest.approx(
        tuple(POSITIVE)[:3]
    )

    side_scene = demo("side_entry_captive_nut")
    assert isinstance(side_scene, Scene)
    assert len(side_scene) == 3
    assert all(shape.volume > 0 for shape in side_scene)
    side_shapes = list(side_scene)
    assert tuple(side_shapes[0].color)[:3] == pytest.approx(
        tuple(POSITIVE)[:3]
    )

    with pytest.raises(ValueError, match="unknown tool"):
        demo("bogus")

    for image_name in ("nut_hole.avif", "side_entry_captive_nut.avif"):
        image = IMG_DIR / image_name
        assert image.exists()
        assert image.stat().st_size > 0
        assert Image.open(image).size == (512, 512)
