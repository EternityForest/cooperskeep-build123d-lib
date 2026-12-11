# Gridfinity parts with build123d

Spec-accurate, reusable Gridfinity parts built with
[build123d](https://build123d.readthedocs.io/) / OpenCASCADE, managed by
[uv](https://docs.astral.sh/uv/). This is a port of the original OpenSCAD +
BOSL2 library (`gridfinity.scad`, kept for reference) to a faster, exact solid
modeler.

Every part is assembled from rounded-rectangle lofts and reusable cutters:

| Piece | Module | Role |
|---|---|---|
| Base foot | `gridfinity.foot` | reusable 1×1 foot, big face on `z = 0`, body below |
| Outer volume | `gridfinity.outer` | rounded carcass from foot-top plane up to lip top |
| Inner space | `gridfinity.inner_space` | cavity cutter with floor fillet, taper and lip-support rib |
| Stacking lip | `gridfinity.lip` | negative funnel cutter, tiled on the 42 mm grid |
| Trough | `gridfinity.trough` | subtractive bay cutter with draft and filleted floor |
| Grip flute | `gridfinity.grips` | subtractive rounded-end groove with a chamfered floor |
| Weight saving | `gridfinity.perforation` | staggered squeezed-hex punch |

## Quickstart

```bash
uv sync
uv run pytest
uv run pcb-shelf --out build/pcb_shelf.stl
```

The worked example is `src/gridfinity/examples/pcb_shelf.py`; its
`PcbShelfParams` dataclass is the place to start for a variant (change cell
counts, base height, trough count, perforation sizes, ...).

## Coordinate convention

* `base_foot()` / `tiled_feet()`: big 41.5 × 41.5 face on `z = 0`, body hangs
  DOWN to `z = -4.75`, plus a small overlap above `z = 0`.
* `outer_shape()`, `bin_inner_space()`, `stacking_lip_tool()`: sit ON the
  foot-top plane (`z = 0`) and grow upward.

```python
from build123d import Pos
from gridfinity import (
    GF_BASE_H, bin_inner_space, carcass_height, outer_shape,
    stacking_lip_tool, tiled_feet,
)

part = outer_shape(10, 5, 3) + tiled_feet(5, 3)
# height is the total up to the lip top (carcass_height); wall is one thickness
# or a (left, back, right, front) tuple.  A negative front wall opens the front.
part -= bin_inner_space(
    bottom_thickness=1.2,
    height=carcass_height(10),
    w=5,
    d=3,
    wall=(1.6, 1.6, 1.6, -20.0),
)
part -= stacking_lip_tool(10, 5, 3)
bed_ready = Pos(0, 0, GF_BASE_H) * part   # feet on the print bed
```

See `SKILL.md` for the full authoring guide and API reference.
