"""Reusable fastener holes: captive hex nuts and their screws.

Two negative-space cutters, both centred on the local Z axis and painted
:data:`gridfinity.colors.NEGATIVE`:

* :func:`nut_hole` — a hex shaft a nut slides down into, sitting on
  ``z = 0``.
* :func:`side_entry_captive_nut` — a vertical screw shaft crossed at its
  base by a horizontal rectangular slot pointing in ``+X``; the nut slides
  in sideways along the slot and is captured by the screw.

Sizes are described by :class:`NutInfo`; :class:`nuts` holds the common
ISO 4032 sizes.  ``clearance`` is per side everywhere (the same convention
as ``switch_size + 2 * clearance`` in :mod:`gridfinity.cherry_mx`): a hex
pocket's across-flats grows by ``2 * clearance``, as does a screw shaft's
diameter over the nominal thread diameter.

.. image:: img/nut_hole.avif
   :alt: A block with a hex nut hole and an M6 nut above it

.. image:: img/side_entry_captive_nut.avif
   :alt: A block with a side-entry captive nut slot, nut and screw beside it
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from build123d import (
    Box,
    Color,
    Cylinder,
    Part,
    Pos,
    RegularPolygon,
    extrude,
)

from .colors import NEGATIVE, POSITIVE, paint
from .render import Scene

__all__ = [
    "NutInfo",
    "demo",
    "nut_hole",
    "nuts",
    "side_entry_captive_nut",
]

_NUT_COLOR = Color(0.55, 0.57, 0.61)
"""Neutral grey used for the modelled nut/screw in previews."""


@dataclass(frozen=True)
class NutInfo:
    """Nominal hex-nut dimensions (mm): thread, across-flats, thickness.

    ``across_flats`` is the wrench size and ``thickness`` the nut height,
    taken as the ISO 4032 maximum values in :class:`nuts`.
    """

    thread_diameter: float
    across_flats: float
    thickness: float

    def __post_init__(self) -> None:
        for field_name in ("thread_diameter", "across_flats", "thickness"):
            if getattr(self, field_name) <= 0:
                raise ValueError(f"{field_name} must be positive")

    @property
    def label(self) -> str:
        """Thread designation, e.g. ``"M3"``."""
        return f"M{self.thread_diameter:g}"

    @property
    def across_corners(self) -> float:
        """Corner-to-corner size of the hex, from the across-flats size."""
        return 2.0 * self.across_flats / math.sqrt(3.0)


class nuts:
    """Common ISO 4032 hex nuts, as :class:`NutInfo` class attributes."""

    M3 = NutInfo(thread_diameter=3.0, across_flats=5.5, thickness=2.4)
    M4 = NutInfo(thread_diameter=4.0, across_flats=7.0, thickness=3.2)
    M5 = NutInfo(thread_diameter=5.0, across_flats=8.0, thickness=4.7)
    M6 = NutInfo(thread_diameter=6.0, across_flats=10.0, thickness=5.0)
    M8 = NutInfo(thread_diameter=8.0, across_flats=13.0, thickness=6.8)


def _hex_prism(across_flats: float, z_bottom: float, z_top: float) -> Part:
    """A regular hex prism with the given across-flats size, along Z.

    Vertices lie on ±X and flats face ±Y (``RegularPolygon``'s default), so
    the across-corners extent is along X.
    """
    circumradius = across_flats / math.sqrt(3.0)
    profile = RegularPolygon(radius=circumradius, side_count=6)
    prism = extrude(profile, amount=z_top - z_bottom)
    return Pos(0, 0, z_bottom) * prism


def _model_nut(nut: NutInfo) -> Part:
    """A plain hex nut (sharp corners, plain bore) for demos and tests."""
    prism = _hex_prism(nut.across_flats, 0.0, nut.thickness)
    bore = Pos(0, 0, nut.thickness / 2.0) * Cylinder(
        radius=nut.thread_diameter / 2.0,
        height=nut.thickness + 2.0,
    )
    return prism - bore


def _model_screw(thread_diameter: float, shaft_length: float) -> Part:
    """A plain socket-less screw: shaft plus a round head, for demos."""
    head_radius = thread_diameter * 0.85
    head_height = thread_diameter * 0.55
    shaft = Pos(0, 0, shaft_length / 2.0) * Cylinder(
        radius=thread_diameter / 2.0, height=shaft_length
    )
    head = Pos(0, 0, shaft_length + head_height / 2.0) * Cylinder(
        radius=head_radius, height=head_height
    )
    return shaft + head


def nut_hole(
    nut: NutInfo = nuts.M3,
    clearance: float = 0.15,
    height: float = 20.0,
) -> Part:
    """Negative hex shaft that a nut slides down into, sitting at ``z = 0``.

    The pocket is a regular hex prism centred on the Z axis from ``z = 0``
    to ``z = height``, with across-flats ``nut.across_flats + 2 * clearance``
    (vertices on ±X, flats facing ±Y).  Place it with its ``z = 0`` floor
    where the nut should sit and let ``height`` run to (or past) the host's
    top face; the nut is dropped in from above and trapped by the mating
    part.  The returned part is painted ``NEGATIVE``.

    .. image:: img/nut_hole.avif
       :alt: A block with a hex nut hole and an M6 nut above it
    """
    if clearance < 0:
        raise ValueError("clearance must be non-negative")
    if height <= 0:
        raise ValueError("height must be positive")

    pocket_flats = nut.across_flats + 2.0 * clearance
    cutter = _hex_prism(pocket_flats, 0.0, height)
    return paint(cutter, NEGATIVE)  # type: ignore[return-value]


def side_entry_captive_nut(
    nut: NutInfo = nuts.M3,
    clearance: float = 0.15,
    height: float = 20.0,
    slot_length: float | None = None,
    symmetric: bool = False,
) -> Part:
    """Captive-nut hole entered from the side, screwed from above.

    The cutter is the union of two tools, centred on the Z axis:

    * a vertical screw shaft of diameter
      ``nut.thread_diameter + 2 * clearance``, running the full ``height``;
    * a horizontal rectangular slot pointing in ``+X`` — both the entry
      channel and the nut pocket.  Its width in Y is
      ``nut.across_flats + 2 * clearance`` (the nut slides along X with its
      flats guided by the slot walls) and its height in Z is
      ``nut.thickness + 2 * clearance``.  It extends from just past the
      centred nut's ``-X`` corner out to ``slot_length`` from the axis;
      set ``slot_length`` so the slot pierces the host's ``+X`` side wall
      (``None`` defaults to ``nut.across_corners + 5``).

    With ``symmetric=False`` the shaft runs ``z = 0 … height`` and the slot
    sits on ``z = 0`` (the nut rests on the same floor plane).  With
    ``symmetric=True`` both are centred on ``z = 0`` instead: the shaft
    runs ``-height/2 … height/2`` (same total height) and the slot is
    centred vertically.  The returned part is painted ``NEGATIVE``.

    .. image:: img/side_entry_captive_nut.avif
       :alt: A block with a side-entry captive nut slot, nut and screw beside it
    """
    if clearance < 0:
        raise ValueError("clearance must be non-negative")
    if height <= 0:
        raise ValueError("height must be positive")

    if slot_length is None:
        slot_length = nut.across_corners + 5.0
    nut_half_corners = nut.across_corners / 2.0
    if slot_length < nut_half_corners + clearance:
        raise ValueError(
            "slot_length must at least clear the centred nut's +X corner "
            f"({nut_half_corners + clearance:.3f} mm)"
        )

    screw_radius = (nut.thread_diameter + 2.0 * clearance) / 2.0
    shaft_z = -height / 2.0 if symmetric else 0.0
    shaft = Pos(0, 0, shaft_z + height / 2.0) * Cylinder(
        radius=screw_radius, height=height
    )

    slot_width = nut.across_flats + 2.0 * clearance
    slot_height = nut.thickness + 2.0 * clearance
    slot_z = -slot_height / 2.0 if symmetric else 0.0
    slot_x_min = -(nut_half_corners + clearance)
    slot = Pos(
        (slot_x_min + slot_length) / 2.0,
        0,
        slot_z + slot_height / 2.0,
    ) * Box(slot_length - slot_x_min, slot_width, slot_height)

    return paint(shaft + slot, NEGATIVE)  # type: ignore[return-value]


def _demo_nut_hole() -> Scene:
    """Block with a nut hole (M6, for visibility) and its nut above it."""
    nut = nuts.M6
    block = Pos(0, 0, 12) * Box(26, 26, 24)
    # Pocket floor 4 mm above the block's floor; the shaft pokes past the top.
    cutter = Pos(0, 0, 4) * nut_hole(nut=nut, height=28.0)
    plate = paint(block - cutter, POSITIVE)

    nut_part = paint(_model_nut(nut), _NUT_COLOR)
    nut_part = Pos(0, 0, 28.0 + 4.0) * nut_part
    return Scene([plate, nut_part])


def _demo_side_entry() -> Scene:
    """Side-entry block (M6) with its nut beside and its screw above."""
    nut = nuts.M6
    block = Box(30, 26, 28)
    cutter = side_entry_captive_nut(
        nut=nut, height=34.0, slot_length=19.0, symmetric=True
    )
    plate = paint(block - cutter, POSITIVE)

    nut_part = paint(_model_nut(nut), _NUT_COLOR)
    nut_x = 15.0 + 4.0 + nut.across_corners / 2.0
    nut_part = Pos(nut_x, 0, -nut.thickness / 2.0) * nut_part

    screw = paint(_model_screw(nut.thread_diameter, 16.0), _NUT_COLOR)
    screw = Pos(0, 0, 18.0) * screw
    return Scene([plate, nut_part, screw])


def demo(tool: str = "nut_hole") -> Scene:
    """Return a preview scene for one of the two tools in this module."""
    if tool == "nut_hole":
        return _demo_nut_hole()
    if tool == "side_entry_captive_nut":
        return _demo_side_entry()
    raise ValueError(
        f"unknown tool {tool!r}; expected 'nut_hole' or "
        "'side_entry_captive_nut'"
    )
