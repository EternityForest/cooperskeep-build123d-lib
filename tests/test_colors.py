"""Colour semantics for rendered shape previews."""

from build123d import Box

from gridfinity.colors import NEGATIVE, POSITIVE, paint


def test_positive_is_teal_and_negative_is_red():
    positive = tuple(POSITIVE)[:3]
    negative = tuple(NEGATIVE)[:3]

    assert positive != negative
    assert positive[1] > positive[0]  # green > red: teal
    assert positive[2] > positive[0]  # blue > red: teal
    assert negative[0] > negative[1]  # red > green: red
    assert negative[0] > negative[2]  # red > blue: red


def test_paint_sets_shape_colour_and_returns_shape():
    box = Box(1, 1, 1)
    assert box.color is None

    assert paint(box, POSITIVE) is box
    assert box.color == POSITIVE
