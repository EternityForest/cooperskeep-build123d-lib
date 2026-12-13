"""Cherry MX back-load twist-lock cutout and reference-switch fit."""

import math
from pathlib import Path

import numpy as np
import pytest
from build123d import Box, Plane, Pos, RectangleRounded, Rot, extrude, section
from PIL import Image

from gridfinity.cherry_mx import (
    LIP_CLEARANCE,
    TOP_CLEARANCE,
    UNDERCUT_ANGLE,
    cherry_mx_back_load_cutout,
    demo,
    measure_cherry_mx,
    place_cherry_mx_switch,
)
from gridfinity.colors import NEGATIVE, POSITIVE
from gridfinity.render import Scene

SWITCH_STEP = (
    Path(__file__).parent / "resources" / "cherry-mx-switch" / "switch.step"
)


def _size(part):
    box = part.bounding_box()
    return (box.size.X, box.size.Y, box.size.Z)


def test_cutout_dimensions_and_colour():
    cutout = cherry_mx_back_load_cutout()

    assert cutout.is_valid
    assert tuple(cutout.color)[:3] == pytest.approx(tuple(NEGATIVE)[:3])

    # Default ceiling: lip_clearance - lip_height + switch_height + top_clearance
    ceiling = LIP_CLEARANCE - 5.0 + 11.1 + TOP_CLEARANCE
    assert ceiling == pytest.approx(6.5)

    # Plain 15.8 mm square above the 3 mm undercut band.
    plain = section(cutout, section_by=Plane.XY, height=5.0)
    assert _size(plain)[:2] == pytest.approx((15.8, 15.8), abs=1e-6)
    expected_area = 15.8**2 - (4.0 - math.pi) * 0.25**2
    assert plain.area == pytest.approx(expected_area, abs=1e-4)

    # The undercut is the same square rotated 10 degrees clockwise.  A rounded
    # square is the Minkowski sum of an inner square and a disk, so its rotated
    # bounding extent uses the shortened flats plus the corner radius.
    band = section(cutout, section_by=Plane.XY, height=1.5)
    angle = math.radians(UNDERCUT_ANGLE)
    rotated_extent = (15.8 - 2 * 0.25) * (math.cos(angle) + math.sin(angle)) + 2 * 0.25
    assert _size(band)[:2] == pytest.approx((rotated_extent, rotated_extent), abs=1e-4)
    assert band.area > plain.area

    # The plunger slot clears the 7.2 x 5.56 mound by 0.4 mm and runs the full
    # width of the square along x.
    slot = section(cutout, section_by=Plane.XY, height=ceiling + 1.0)
    assert _size(slot)[:2] == pytest.approx((15.8, 5.56 + 2 * 0.4), abs=1e-6)

    assert _size(cutout) == pytest.approx(
        (rotated_extent, rotated_extent, 8.0 + ceiling + 4.0), abs=1e-4
    )


def test_reference_switch_measures_as_expected():
    measured = measure_cherry_mx(SWITCH_STEP)

    assert measured.lip_height == pytest.approx(4.73, abs=0.05)
    assert measured.height == pytest.approx(11.115, abs=0.01)
    assert measured.mound == pytest.approx((7.2, 5.56), abs=0.01)


def test_switch_inserts_twists_and_stays_clear():
    measured = measure_cherry_mx(SWITCH_STEP)
    cutout = cherry_mx_back_load_cutout(
        lip_height=measured.lip_height,
        switch_height=measured.height,
        mound_size=measured.mound,
    )
    ceiling = (
        LIP_CLEARANCE - measured.lip_height + measured.height + TOP_CLEARANCE
    )

    # A plate from the undercut floor upwards.  The switch's lower housing hangs
    # below z = 0, so only the part inside the plate is checked for clearance.
    plate = Pos(0, 0, ceiling / 2.0) * Box(40, 40, ceiling)
    material = plate - cutout
    assert material.is_valid

    switch = place_cherry_mx_switch(SWITCH_STEP)
    assert (switch & material).volume == pytest.approx(0.0, abs=1e-6)

    # The lip is the locking feature: isolate the flange-height slice.
    lip = switch & Pos(0, 0, 0.6) * Box(30, 30, 1.0)
    assert lip.volume > 0
    assert lip.distance_to(material) > 0.03

    # A clockwise 10 degree twist lines the lip up with the rotated undercut.
    twisted = Rot(0, 0, -UNDERCUT_ANGLE) * lip
    assert (twisted & material).volume == pytest.approx(0.0, abs=1e-6)
    assert twisted.distance_to(material) > 0.03

    # The opposite twist collides with the ledge; only the clockwise direction
    # engages the undercut.
    wrong_way = Rot(0, 0, UNDERCUT_ANGLE) * lip
    assert (wrong_way & material).volume > 0.01

    # Twist-lock: an untwisted lip drops through a 15.8 mm floor opening, while
    # the twisted lip catches on the ledge after a 0.3 mm drop.
    floor_hole = Pos(0, 0, -0.5) * extrude(
        RectangleRounded(15.8, 15.8, 0.25), amount=1.0
    )
    floor = Pos(0, 0, -0.5) * Box(30, 30, 1.0) - floor_hole
    assert ((Pos(0, 0, -0.3) * lip) & floor).volume == pytest.approx(0.0, abs=1e-6)
    assert ((Pos(0, 0, -0.3) * twisted) & floor).volume > 0.01

    # The top face sits 0.2 mm below the square hole's ceiling.
    top_face = LIP_CLEARANCE - measured.lip_height + measured.height
    assert ceiling - top_face == pytest.approx(TOP_CLEARANCE)


def test_demo_scene_contains_whole_plate_and_switch():
    scene = demo(SWITCH_STEP)

    assert isinstance(scene, Scene)
    assert len(scene) == 2
    plate, switch = list(scene)
    assert plate.volume > 0
    assert switch.volume > 0
    assert tuple(plate.color)[:3] == pytest.approx(tuple(POSITIVE)[:3])
    assert switch.color is not None

    # The whole switch is exploded below the whole plate with a 3 mm gap.
    assert plate.bounding_box().min.Z - switch.bounding_box().max.Z == pytest.approx(
        3.0, abs=1e-6
    )
    assert plate.bounding_box().size.Z < 10.0
    assert switch.bounding_box().size.Z > 17.0


def test_docstring_preview_image_includes_plate_and_switch():
    image = (
        Path(__file__).parents[1]
        / "src"
        / "gridfinity"
        / "img"
        / "cherry_mx_back_load_cutout.avif"
    )
    assert image.exists()
    assert image.stat().st_size > 0

    pixels = np.asarray(Image.open(image).convert("RGB")).astype(int)
    background = pixels[0, 0]
    foreground = pixels[np.abs(pixels - background).sum(axis=2) > 40]
    assert len(foreground) > 0

    teal = (
        (foreground[:, 1] > foreground[:, 0] + 10)
        & (foreground[:, 2] > foreground[:, 0] + 10)
    ).mean()
    grey = (
        (np.abs(foreground[:, 0] - foreground[:, 1]) < 18)
        & (np.abs(foreground[:, 1] - foreground[:, 2]) < 22)
    ).mean()
    assert teal > 0.3  # the whole positive plate
    assert grey > 0.05  # the whole switch below it
