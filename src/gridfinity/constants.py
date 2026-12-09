"""Gridfinity specification constants and derived heights (millimetres)."""

# Grid / envelope
GF_GRID = 42.0
GF_TOP = 41.5
GF_GAP = GF_GRID - GF_TOP
GF_R_CORNER = 7.5 / 2

# Base (foot) and height units
GF_BASE_H = 4.75
GF_UNIT = 7.0

# Stacking lip
GF_LIP_H = 4.4
GF_LIP_DEPTH = 2.6
GF_WALL = 1.2

# Spec base profile as [distance outward from the bottom edge, height].
GF_BASE_PROFILE = (
    (0.0, 0.0),
    (0.8, 0.8),
    (0.8, 2.6),
    (2.95, 4.75),
)


def carcass_height(h_units: float) -> float:
    """Height of the carcass (foot-top plane to lip top) in mm."""
    return h_units * GF_UNIT - GF_BASE_H + GF_LIP_H


def lip_base(h_units: float) -> float:
    """Local z (foot-top plane = 0) where the stacking lip begins."""
    return carcass_height(h_units) - GF_LIP_H
