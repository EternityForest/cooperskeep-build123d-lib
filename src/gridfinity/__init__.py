"""Spec-accurate, reusable Gridfinity parts built with build123d."""

from .cherry_mx import (
    CherryMxSwitch,
    cherry_mx_back_load_cutout,
    measure_cherry_mx,
    place_cherry_mx_switch,
)
from .colors import NEGATIVE, POSITIVE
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
from .fasteners import NutInfo, nut_hole, nuts, side_entry_captive_nut
from .foot import base_foot, tiled_feet
from .grips import grip_groove
from .inner_space import bin_inner_space
from .lip import lip_offset, stacking_lip_cutter_1x1, stacking_lip_tool
from .navigation import aim_joint_z
from .outer import outer_shape
from .perforation import squeezed_hex, weight_saving_punch_squeezed_hexagon
from .photogrammetry import (
    align_point_clouds,
    assumed_camera,
    backproject,
    faceted_relief_mesh,
    image_to_relief,
    poisson_mesh,
)
from .profiles import loft_profiles, rounded_rect, union
from .trough import trough

__all__ = [
    "CherryMxSwitch",
    "NEGATIVE",
    "POSITIVE",
    "NutInfo",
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
    "aim_joint_z",
    "align_point_clouds",
    "assumed_camera",
    "backproject",
    "base_foot",
    "bin_inner_space",
    "carcass_height",
    "cherry_mx_back_load_cutout",
    "faceted_relief_mesh",
    "grip_groove",
    "image_to_relief",
    "lip_base",
    "lip_offset",
    "loft_profiles",
    "measure_cherry_mx",
    "nut_hole",
    "nuts",
    "outer_shape",
    "place_cherry_mx_switch",
    "poisson_mesh",
    "rounded_rect",
    "side_entry_captive_nut",
    "squeezed_hex",
    "stacking_lip_cutter_1x1",
    "stacking_lip_tool",
    "tiled_feet",
    "trough",
    "union",
    "weight_saving_punch_squeezed_hexagon",
]
