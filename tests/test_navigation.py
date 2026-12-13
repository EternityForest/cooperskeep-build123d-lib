"""Joint navigation: aiming rigid joints at points."""

from pathlib import Path

import pytest
from build123d import Box, Pos, RigidJoint, Vector
from PIL import Image

from gridfinity.colors import NEGATIVE, POSITIVE
from gridfinity.navigation import aim_joint_z, demo
from gridfinity.render import Scene

IMAGE = (
    Path(__file__).parents[1]
    / "src"
    / "gridfinity"
    / "img"
    / "aim_joint_z.avif"
)


def _components(vector):
    return (vector.X, vector.Y, vector.Z)


def _axes(joint):
    """World directions of the joint frame's local +X/+Y/+Z axes."""
    origin = joint.location.position
    axes = {}
    for name, local in (("x", (1, 0, 0)), ("y", (0, 1, 0)), ("z", (0, 0, 1))):
        moved = joint.location * Pos(*local)
        axes[name] = moved.position - origin
    return axes


def test_returns_free_rigid_joint_at_location():
    joint = aim_joint_z((1, 2, 3), (1, 2, 13))

    assert isinstance(joint, RigidJoint)
    assert _components(joint.location.position) == pytest.approx((1, 2, 3))


def test_aim_along_world_z_is_identity():
    axes = _axes(aim_joint_z((0, 0, 0), (0, 0, 10)))

    assert _components(axes["x"]) == pytest.approx((1, 0, 0), abs=1e-9)
    assert _components(axes["y"]) == pytest.approx((0, 1, 0), abs=1e-9)
    assert _components(axes["z"]) == pytest.approx((0, 0, 1), abs=1e-9)


def test_aim_along_world_y_keeps_world_x():
    axes = _axes(aim_joint_z((1, 2, 3), (1, 12, 3)))

    assert _components(axes["x"]) == pytest.approx((1, 0, 0), abs=1e-9)
    assert _components(axes["y"]) == pytest.approx((0, 0, -1), abs=1e-9)
    assert _components(axes["z"]) == pytest.approx((0, 1, 0), abs=1e-9)


def test_aim_diagonal_is_normalised_and_right_handed():
    axes = _axes(aim_joint_z((0, 0, 0), (10, 0, 10)))
    half = 2**-0.5

    assert _components(axes["z"]) == pytest.approx((half, 0, half), abs=1e-9)
    # No x_aim: roll is relative to world Y, the least-aligned axis.
    assert _components(axes["x"]) == pytest.approx((0, 1, 0), abs=1e-9)
    assert _components(axes["y"]) == pytest.approx((-half, 0, half), abs=1e-9)
    assert axes["x"].cross(axes["y"]).dot(axes["z"]) == pytest.approx(1.0)


def test_x_aim_rolls_frame_about_z():
    axes = _axes(aim_joint_z((0, 0, 0), (0, 0, 10), x_aim=(0, 5, 0)))

    assert _components(axes["x"]) == pytest.approx((0, 1, 0), abs=1e-9)
    assert _components(axes["y"]) == pytest.approx((-1, 0, 0), abs=1e-9)
    assert _components(axes["z"]) == pytest.approx((0, 0, 1), abs=1e-9)


@pytest.mark.parametrize(
    "location,aim,x_aim",
    [
        ((0, 0, 0), (10, 0, 0), (0, 0, 5)),
        ((1, 1, 1), (11, 4, 7), (1, 9, 1)),
        ((0, 0, 0), (0, 0, 10), (-3, 4, 2)),
    ],
)
def test_x_aim_lies_in_positive_x_half_of_xz_plane(location, aim, x_aim):
    axes = _axes(aim_joint_z(location, aim, x_aim))
    offset = Vector(*x_aim) - Vector(*location)

    # In the XZ plane (no Y component) and on its +X side.
    assert offset.dot(axes["y"]) == pytest.approx(0.0, abs=1e-9)
    assert offset.dot(axes["x"]) > 0


def test_aimed_part_extends_toward_aim():
    joint = aim_joint_z((5, 0, 0), (25, 0, 0))
    placed = joint.location * Pos(0, 0, 5) * Box(4, 4, 10)

    box = placed.bounding_box()
    assert box.min.X == pytest.approx(5.0, abs=1e-9)
    assert box.max.X == pytest.approx(15.0, abs=1e-9)


def test_degenerate_inputs_raise():
    with pytest.raises(ValueError, match="aim must differ"):
        aim_joint_z((1, 2, 3), (1, 2, 3))

    with pytest.raises(ValueError, match="x_aim"):
        aim_joint_z((0, 0, 0), (0, 0, 10), x_aim=(0, 0, 0))

    with pytest.raises(ValueError, match="x_aim"):
        aim_joint_z((0, 0, 0), (10, 0, 0), x_aim=(20, 0, 0))

    with pytest.raises(ValueError, match="3D point"):
        aim_joint_z((0, 0), (0, 0, 10))


def test_vector_inputs_accepted():
    axes = _axes(aim_joint_z(Vector(0, 0, 0), Vector(0, 0, 1)))

    assert _components(axes["z"]) == pytest.approx((0, 0, 1), abs=1e-9)


def test_demo_scene_and_preview_image():
    scene = demo()

    assert isinstance(scene, Scene)
    assert len(scene) == 6
    assert all(shape.volume > 0 for shape in scene)
    shapes = list(scene)
    assert tuple(shapes[0].color)[:3] == pytest.approx(tuple(POSITIVE)[:3])
    assert tuple(shapes[4].color)[:3] == pytest.approx(tuple(NEGATIVE)[:3])

    assert IMAGE.exists()
    assert IMAGE.stat().st_size > 0
    assert Image.open(IMAGE).size == (512, 512)
