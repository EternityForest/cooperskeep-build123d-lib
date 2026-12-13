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
| Cherry MX socket | `gridfinity.cherry_mx` | back-load twist-lock cutout for a Cherry MX switch |
| Photogrammetry | `gridfinity.photogrammetry` | photos of a bas relief → watertight B-spline solid |

## Colours and preview images

Shape tools set their colour on the returned shape (`gridfinity.colors.POSITIVE`
for material, `NEGATIVE` for cutters) and ship a low-quality AVIF preview in
`src/gridfinity/img/`.  Previews are rendered headlessly with
[F3D](https://f3d.app/) using a coloured glTF assembly, so each shape keeps its
own colour.  Render one with the isometric CLI (it skips the work if the output
already exists):

```bash
uv run iso-render gridfinity.cherry_mx:demo \
    --output src/gridfinity/img/cherry_mx_back_load_cutout.avif
```

Add `--force` to regenerate, `name=value` to pass parameters to the target
function, and see `AGENTS.md` for the conventions new shape tools follow.

## Quickstart

```bash
uv sync
uv run pytest
uv run pcb-shelf --out build/pcb_shelf.stl
```

The worked example is `src/gridfinity/examples/pcb_shelf.py`; its
`PcbShelfParams` dataclass is the place to start for a variant (change cell
counts, base height, trough count, perforation sizes, ...).

Reconstruct a relief from photos (CPU-only; needs the `relief` extra):

```bash
uv sync --extra relief
uv run relief-from-images escutcheon.png --object-width-mm 120 \
    --out build/escutcheon_relief.step
```

See `SKILL.md` §8 for the depth → mask → point cloud → mesh → B-spline →
primitive pipeline.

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
