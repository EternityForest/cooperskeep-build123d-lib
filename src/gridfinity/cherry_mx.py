"""Reusable Cherry MX switch integration.

The centrepiece is :func:`cherry_mx_back_load_cutout`: a negative-space solid
that is subtracted from a plate to make a back-load socket.  A Cherry MX switch
is pushed up into the socket from below, twisted 10 degrees clockwise, and then
held by a 3 mm undercut that catches the switch's 15.6 mm lip (a shim stops it
rotating back).

.. image:: img/cherry_mx_back_load_cutout.avif
   :alt: Exploded view of the back-load plate with a Cherry MX switch below it

Coordinate frame
----------------
``z = 0`` is the undercut floor - the *bottom* of the face the switch lip seats
against.  The switch lip face sits ``lip_clearance`` (0.2 mm) above it, the
switch top sits ``top_clearance`` below the main square hole's ceiling, and the
whole cutout is centred on the ``x = y = 0`` axis.

The reference STEP switch in ``tests/resources/cherry-mx-switch`` has slightly
non-nominal dimensions (a 4.75 mm lip face and 11.12 mm body height).  The
defaults below are the nominal Cherry MX figures; :func:`measure_cherry_mx` and
:func:`place_cherry_mx_switch` read the real dimensions from the STEP file so
demo/test clearances are exact.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from build123d import (
    Box,
    Color,
    Part,
    Pos,
    RectangleRounded,
    Rot,
    extrude,
    import_step,
)

from .colors import NEGATIVE, POSITIVE, paint
from .render import Scene

__all__ = [
    "CherryMxSwitch",
    "cherry_mx_back_load_cutout",
    "demo",
    "measure_cherry_mx",
    "place_cherry_mx_switch",
    "render_demo",
]

# Nominal Cherry MX / cutout dimensions (mm).
SWITCH_SIZE = 15.6
LIP_HEIGHT = 5.0
SWITCH_HEIGHT = 11.1
LIP_CLEARANCE = 0.2
TOP_CLEARANCE = 0.2
UNDERCUT_HEIGHT = 3.0
UNDERCUT_ANGLE = 10.0
CORNER_FILLET = 0.25
MOUND_SIZE = (7.2, 5.56)
MOUND_CLEARANCE = 0.4
ENTRY_DEPTH = 8.0
SLOT_DEPTH = 4.0

SWITCH_COLOR = Color(0.55, 0.57, 0.61)
"""Neutral grey used for the reference switch in previews."""

CLIP_TRIM = 15.7
"""The STEP switch's rigid side clips span 16.33 mm; trim them to this width.

Real Cherry MX clips flex when the switch is pushed through a 15.8 mm hole, but
the solid model does not.  Trimming keeps fit checks and previews honest.
"""

_SWITCH_STEP = (
    Path(__file__).resolve().parents[2]
    / "tests"
    / "resources"
    / "cherry-mx-switch"
    / "switch.step"
)
_DEMO_IMAGE = Path(__file__).resolve().parent / "img" / "cherry_mx_back_load_cutout.avif"


@dataclass(frozen=True)
class CherryMxSwitch:
    """Measured reference-switch dimensions in the STEP model frame (mm).

    The model frame is Y-up, so ``bottom``/``lip``/``top`` are Y coordinates.
    ``plan_center`` is ``(x, z)`` of the switch axis; ``mound`` is the
    ``(x, z)`` size of the rectangular stem base at the top face.
    """

    bottom: float
    lip: float
    top: float
    plan_center: tuple[float, float]
    mound: tuple[float, float]

    @property
    def lip_height(self) -> float:
        """Height of the switch lip face above the switch bottom."""
        return self.lip - self.bottom

    @property
    def height(self) -> float:
        """Height of the top face above the switch bottom."""
        return self.top - self.bottom


def _rounded_prism(
    width: float,
    depth: float,
    radius: float,
    z0: float,
    z1: float,
) -> Part:
    profile = RectangleRounded(width, depth, radius)
    return Pos(0, 0, z0) * extrude(profile, amount=z1 - z0)


def cherry_mx_back_load_cutout(
    clearance: float = 0.1,
    *,
    switch_size: float = SWITCH_SIZE,
    lip_height: float = LIP_HEIGHT,
    switch_height: float = SWITCH_HEIGHT,
    lip_clearance: float = LIP_CLEARANCE,
    top_clearance: float = TOP_CLEARANCE,
    undercut_height: float = UNDERCUT_HEIGHT,
    undercut_angle: float = UNDERCUT_ANGLE,
    corner_fillet: float = CORNER_FILLET,
    mound_size: tuple[float, float] = MOUND_SIZE,
    mound_clearance: float = MOUND_CLEARANCE,
    entry_depth: float = ENTRY_DEPTH,
    slot_depth: float = SLOT_DEPTH,
) -> Part:
    """Negative-space Cherry MX back-load twist-lock socket.

    The 15.8 mm square hole (``switch_size + 2 * clearance``) enters from below
    and rises to a ceiling ``top_clearance`` above the switch top.  A 3 mm tall
    square, rotated ``undercut_angle`` clockwise, is united with the hole at the
    lip level so the switch can be inserted, twisted, and caught under the
    ledge.  Above the ceiling a rounded-rectangle slot clears the plunger and
    its rectangular mound (``mound_clearance`` around it) and runs the full
    width of the square along the mound's long axis (x), leaving a bridge of
    ceiling rather than a closed ring.

    ``z = 0`` is the undercut floor; the switch lip seats ``lip_clearance``
    above it.  The square hole extends ``entry_depth`` below zero and the
    plunger slot extends ``slot_depth`` above the ceiling.  The returned part is
    painted :data:`gridfinity.colors.NEGATIVE`.

    .. image:: img/cherry_mx_back_load_cutout.avif
       :alt: Exploded view of the back-load plate with a Cherry MX switch below it
    """
    square = switch_size + 2.0 * clearance
    ceiling = lip_clearance - lip_height + switch_height + top_clearance

    cutter = _rounded_prism(square, square, corner_fillet, -entry_depth, ceiling)

    undercut = (
        Pos(0, 0, undercut_height / 2.0)
        * Rot(0, 0, -undercut_angle)
        * _rounded_prism(
            square,
            square,
            corner_fillet,
            -undercut_height / 2.0,
            undercut_height / 2.0,
        )
    )
    cutter += undercut

    slot_width = mound_size[1] + 2.0 * mound_clearance
    cutter += _rounded_prism(
        square,
        slot_width,
        mound_clearance,
        ceiling,
        ceiling + slot_depth,
    )

    return paint(cutter, NEGATIVE)  # type: ignore[return-value]


def measure_cherry_mx(step: str | Path | None = None) -> CherryMxSwitch:
    """Measure lip/top/axis/mound from the reference STEP switch.

    The model is a Compound of a bottom housing, a top housing, a stem and five
    pins.  The stem is the solid highest in +Y; the lip is the lowest vertex on
    the 15.6 mm flange of the bottom housing.
    """
    path = Path(step) if step is not None else _SWITCH_STEP
    part = import_step(str(path))
    solids = list(part.solids())
    if len(solids) < 2:
        raise ValueError(f"{path} does not look like the reference switch assembly")

    stem = max(solids, key=lambda solid: solid.bounding_box().min.Y)
    body = [solid for solid in solids if solid is not stem]

    housing = max(body, key=lambda solid: solid.bounding_box().size.X)
    housing_box = housing.bounding_box()
    half_width = housing_box.size.X / 2.0
    lip_vertices = [
        vertex.Y
        for vertex in housing.vertices()
        if abs(vertex.X) > 0.98 * half_width
    ]
    if not lip_vertices:
        raise ValueError("could not find the 15.6 mm lip on the reference switch")

    stem_box = stem.bounding_box()
    plan_center = (
        0.5 * (stem_box.min.X + stem_box.max.X),
        0.5 * (stem_box.min.Z + stem_box.max.Z),
    )
    return CherryMxSwitch(
        bottom=housing_box.min.Y,
        lip=min(lip_vertices),
        top=max(solid.bounding_box().max.Y for solid in body),
        plan_center=plan_center,
        mound=(stem_box.size.X, stem_box.size.Z),
    )


def place_cherry_mx_switch(
    step: str | Path | None = None,
    *,
    lip_clearance: float = LIP_CLEARANCE,
    trim_clips: bool = True,
) -> Part:
    """Load the STEP switch, orient it upright, and centre it on the cutout.

    The switch's lip face is placed ``lip_clearance`` above ``z = 0`` (the
    undercut floor) and its plan axis is aligned with x = y = 0.  With
    ``trim_clips`` the reference model's rigid 16.33 mm side clips are trimmed
    to :data:`CLIP_TRIM` so they clear the 15.8 mm square hole.
    """
    path = Path(step) if step is not None else _SWITCH_STEP
    measured = measure_cherry_mx(path)
    switch = import_step(str(path))

    # Model is Y-up: rotate +90 degrees about X so +Y becomes +Z, then centre
    # the plan axis and place the lip face at the requested height.
    placed = (
        Pos(0, measured.plan_center[1], lip_clearance - measured.lip)
        * Rot(90, 0, 0)
        * switch
    )

    if trim_clips:
        trim = Pos(0, 0, -15.0) * _rounded_prism(
            CLIP_TRIM, CLIP_TRIM, 0.3, 0.0, 40.0
        )
        placed = placed & trim

    return paint(placed, SWITCH_COLOR)  # type: ignore[return-value]


def demo(
    step: str | Path | None = None,
    *,
    gap: float = 3.0,
    wall: float = 5.0,
) -> Scene:
    """Return the preview scene: a whole back-load plate and a whole switch.

    A plate is built by subtracting the cutout from a block spanning
    ``z = 0`` to the ceiling, then the complete switch is placed ``gap`` below
    it.  Both parts are rendered whole and opaque - no section or transparency
    - so the plate silhouette, the plunger slot and the switch are all visible.
    ``wall`` is the material left around the cutout in the demo plate.
    """
    measured = measure_cherry_mx(step)
    cutout = cherry_mx_back_load_cutout(
        lip_height=measured.lip_height,
        switch_height=measured.height,
        mound_size=measured.mound,
    )
    ceiling = (
        LIP_CLEARANCE - measured.lip_height + measured.height + TOP_CLEARANCE
    )
    cutout_box = cutout.bounding_box()
    plate_size = max(cutout_box.size.X, cutout_box.size.Y) + 2.0 * wall
    plate = Pos(0, 0, ceiling / 2.0) * Box(plate_size, plate_size, ceiling)
    plate = paint(plate - cutout, POSITIVE)

    switch = place_cherry_mx_switch(step)
    switch_box = switch.bounding_box()
    switch = Pos(0, 0, -gap - switch_box.max.Z) * switch

    return Scene([plate, paint(switch, SWITCH_COLOR)])


def render_demo(*, force: bool = False, width: int = 512) -> Path:
    """Render :func:`demo` to the checked-in docstring image (cached)."""
    from .render import render_isometric

    return render_isometric(demo(), _DEMO_IMAGE, width=width, force=force)
