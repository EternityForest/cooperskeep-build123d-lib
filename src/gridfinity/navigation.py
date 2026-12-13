"""Joint navigation: aim frames at points instead of juggling angles.

The escape-room prop work is built from parts placed in frames defined by
where they sit and what they point at, not by hand-computed Euler angles.
:func:`aim_joint_z` is the one entry point: give it a location and an aim
point and it returns a free :class:`~build123d.RigidJoint` whose ``+Z`` axis
points from the location at the aim point.  Place a part with
``joint.location * part``, or attach a part's own bound joint to it.

.. image:: img/aim_joint_z.avif
   :alt: A block and its axes aimed from an origin at a target point
"""

from __future__ import annotations

from build123d import (
    Box,
    Color,
    Cylinder,
    Plane,
    Pos,
    RigidJoint,
    Rot,
    Sphere,
    Vector,
    VectorLike,
)

from .colors import NEGATIVE, POSITIVE, paint
from .render import Scene

__all__ = ["aim_joint_z", "demo"]

_EPSILON = 1e-9

_AXIS_COLOR = Color(0.55, 0.57, 0.61)
"""Neutral grey used for the demo axis rods."""

_X_AIM_COLOR = Color(0.92, 0.75, 0.25)
"""Yellow used for the demo x-aim marker."""


def _point(value: VectorLike, name: str) -> Vector:
    """Coerce a 3D point (tuple/list/Vector) to a Vector, with validation."""
    if isinstance(value, Vector):
        return value
    components = tuple(value)
    if len(components) != 3:
        raise ValueError(f"{name} must be a 3D point, got {value!r}")
    return Vector(*components)


def aim_joint_z(
    location: VectorLike,
    aim: VectorLike,
    x_aim: VectorLike | None = None,
) -> RigidJoint:
    """A rigid joint at ``location`` with its ``+Z`` axis aimed at ``aim``.

    The returned free joint's ``location`` is the aimed frame: its origin is
    ``location`` and its ``+Z`` direction is
    ``normalize(aim - location)``, so ``joint.location * part`` places the
    part at the location, pointing at the aim point, with no angle maths.

    Roll about ``+Z`` is fixed by ``x_aim``: when given, the frame is rolled
    so the ``+X`` half of the local XZ plane intersects the ``x_aim`` point
    (the projection of ``x_aim - location`` perpendicular to ``+Z`` becomes
    ``+X``).  When ``x_aim`` is ``None`` the roll is chosen relative to the
    world axis least aligned with ``+Z`` — deterministic, with no pole
    flipping; aiming along world ``+Z`` yields the identity orientation.

    Raises:
        ValueError: if ``aim`` coincides with ``location``, or if ``x_aim``
            lies on the aim axis through ``location`` (its roll direction is
            then undefined).

    .. image:: img/aim_joint_z.avif
       :alt: A block and its axes aimed from an origin at a target point
    """
    origin = _point(location, "location")
    aim_vector = _point(aim, "aim") - origin
    if aim_vector.length <= _EPSILON:
        raise ValueError("aim must differ from location")
    z_dir = aim_vector.normalized()

    if x_aim is None:
        world_axes = (Vector(1, 0, 0), Vector(0, 1, 0), Vector(0, 0, 1))
        reference = min(world_axes, key=lambda axis: abs(axis.dot(z_dir)))
        x_raw = reference - z_dir * reference.dot(z_dir)
    else:
        offset = _point(x_aim, "x_aim") - origin
        x_raw = offset - z_dir * offset.dot(z_dir)
        if x_raw.length <= _EPSILON:
            raise ValueError(
                "x_aim must not lie on the aim axis through location"
            )
    x_dir = x_raw.normalized()

    plane = Plane(origin=origin, x_dir=x_dir, z_dir=z_dir)
    return RigidJoint(joint_location=plane.location)


def demo() -> Scene:
    """Return the preview scene for :func:`aim_joint_z`.

    A block is placed at the origin pointing along local ``+Z`` at the aim
    marker (red), with axis rods showing the rolled frame: the ``+X`` rod
    points into the half-plane that intersects the x-aim marker (yellow).
    """
    origin = (0.0, 0.0, 0.0)
    aim = (22.0, 12.0, 16.0)
    x_aim = (-6.0, 20.0, 2.0)

    joint = aim_joint_z(origin, aim, x_aim)
    frame = joint.location
    aim_distance = float(Vector(*aim).length)

    block = paint(frame * Pos(0, 0, 7) * Box(16, 11, 14), POSITIVE)
    z_rod = paint(
        frame
        * Pos(0, 0, aim_distance / 2.0)
        * Cylinder(radius=0.8, height=aim_distance),
        _AXIS_COLOR,
    )
    x_rod = paint(
        frame * Pos(6, 0, 0) * Rot(0, 90, 0) * Cylinder(radius=0.8, height=12),
        _AXIS_COLOR,
    )
    y_rod = paint(
        frame * Pos(0, 4, 0) * Rot(-90, 0, 0) * Cylinder(radius=0.8, height=8),
        _AXIS_COLOR,
    )
    aim_marker = paint(Pos(*aim) * Sphere(radius=2.2), NEGATIVE)
    x_aim_marker = paint(Pos(*x_aim) * Sphere(radius=2.2), _X_AIM_COLOR)

    return Scene([block, z_rod, x_rod, y_rod, aim_marker, x_aim_marker])
