"""Spec-accurate, reusable Gridfinity parts built with build123d."""

from .constants import (
    GF_BASE_H,
    GF_BASE_PROFILE,
    GF_GAP,
    GF_GRID,
    GF_LIP_DEPTH,
    GF_LIP_H,
    GF_R_CORNER,
    GF_TOP,
    GF_UNIT,
    GF_WALL,
    carcass_height,
    lip_base,
)
from .foot import base_foot, tiled_feet
from .grips import grip_groove
from .inner_space import bin_inner_space
from .lip import lip_offset, stacking_lip_cutter_1x1, stacking_lip_tool
from .outer import outer_shape
from .perforation import squeezed_hex, weight_saving_punch_squeezed_hexagon
from .profiles import loft_profiles, rounded_rect, union
from .trough import trough

__all__ = [
    "GF_BASE_H",
    "GF_BASE_PROFILE",
    "GF_GAP",
    "GF_GRID",
    "GF_LIP_DEPTH",
    "GF_LIP_H",
    "GF_R_CORNER",
    "GF_TOP",
    "GF_UNIT",
    "GF_WALL",
    "base_foot",
    "bin_inner_space",
    "carcass_height",
    "grip_groove",
    "lip_base",
    "lip_offset",
    "loft_profiles",
    "outer_shape",
    "rounded_rect",
    "squeezed_hex",
    "stacking_lip_cutter_1x1",
    "stacking_lip_tool",
    "tiled_feet",
    "trough",
    "union",
    "weight_saving_punch_squeezed_hexagon",
]
