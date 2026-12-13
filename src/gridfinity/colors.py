"""Semantic colours for rendered shapes.

Library shape tools set their colour directly on the returned shape so the
:mod:`gridfinity.render` previews (and Sphinx docstring images) read at a
glance:

* :data:`POSITIVE` - pale blue-teal, for material / solid shapes.
* :data:`NEGATIVE` - pale red, for negative-space cutters.

Example::

    from gridfinity.colors import NEGATIVE, paint

    def my_cutter() -> Part:
        cutter = ...
        return paint(cutter, NEGATIVE)
"""

from __future__ import annotations

from build123d import Color, Shape

POSITIVE = Color(0.56, 0.83, 0.80)
"""Pale blue-teal used for positive (material) shapes."""

NEGATIVE = Color(0.90, 0.64, 0.64)
"""Pale red used for negative-space (cutter) shapes."""


def paint(shape: Shape, color: Color) -> Shape:
    """Set ``shape.color`` and return the shape (a fluent helper)."""
    shape.color = color
    return shape
