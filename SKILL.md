# Gridfinity authoring library (OpenSCAD + BOSL2)

A small, readable library for building Gridfinity parts (bins, shelves,
inserts) out of a few reusable, spec-accurate pieces.  It favours **lofting
rounded rectangles** and **subtracting reusable cutters** over hand-written
polyhedra, so the inner/outer profiles stay exact and easy to reason about.

Files:

* `gridfinity.scad` – the reusable library (everything documented here).
* `pcb_shelf.scad`  – a complete worked example (the 5×3×10U PCB shelf).
* `SKILL.md`        – this guide.

---

## 1. Requirements

* OpenSCAD 2021.01 or newer (tested on 2021.01).
* [BOSL2](https://github.com/BelfrySCAD/BOSL2) on the library path
  (`~/.local/share/OpenSCAD/libraries/BOSL2`). The library does
  `include <BOSL2/std.scad>`.

Render:

```bash
openscad -o out.stl my_part.scad
```

---

## 2. Coordinate conventions (important)

There are two reference frames and the reusable parts are deliberate about
which one they live in:

| Part | Where `z = 0` is | Extent |
|------|------------------|--------|
| `gridfinity_base_foot()` | the **big 41.5 × 41.5 face** (top of the foot) | body hangs **down** to `z = -GF_BASE_H`, plus `overlap` mm **up** above 0 |
| `gridfinity_outer_shape()` | the **top-of-feet plane** (sits *on* `z = 0`) | body goes **up** |
| `gridfinity_bin_inner_space()` | same plane as the outer shape | cutter lives above/below its own z-range |
| `gridfinity_stacking_lip_tool()` | same plane as the outer shape | sits at the top of the carcass |

So the natural assembly is:

```openscad
difference() {
    union() {
        gridfinity_outer_shape(H, W, D);   // carcass on z = 0
        gridfinity_tiled_feet(W, D);       // feet hang below z = 0 (0.1 overlap up)
    }
    gridfinity_bin_inner_space(...);       // hollow it
    /* front opening, troughs, ... */
    gridfinity_stacking_lip_tool(H, W, D);// carve the lip
}
```

This assembly stands with the **foot bottoms at `z = -GF_BASE_H`**. To put it on
the print bed, wrap it: `translate([0,0,GF_BASE_H]) part();`.

---

## 3. Constants (mm)

| Name | Value | Meaning |
|------|------:|---------|
| `GF_GRID` | 42 | grid pitch |
| `GF_TOP` | 41.5 | one cell envelope (top of base / lip) |
| `GF_GAP` | 0.5 | clearance between cells |
| `GF_R_CORNER` | 3.75 | envelope corner radius (`7.5/2`) |
| `GF_BASE_H` | 4.75 | base/foot profile height |
| `GF_UNIT` | 7 | one height unit |
| `GF_LIP_H` | 4.4 | stacking-lip height |
| `GF_LIP_DEPTH` | 2.6 | stacking-lip horizontal depth (wall grows to this) |
| `GF_WALL` | 1.2 | nominal wall / rib thickness |

The base profile is taken straight from the spec (`GF_BASE_PROFILE`):
bottom flat **35.6**, then 45° for 0.8, vertical 1.8, then 45° for 2.15,
reaching the **41.5** top at **4.75** high. Corner radius shrinks with the
inward offset (3.75 at top → 0.8 at bottom).

Handy derived functions:

* `gf_carcass_height(h_units)` = `h*7 - GF_BASE_H + GF_LIP_H`
  → the carcass height for an `h`-unit bin (foot-top plane to lip top).
* `gf_lip_base(h_units)` = `gf_carcass_height(h) - GF_LIP_H`
  → z where the lip begins.

---

## 4. Module / function reference

### `rrpath(w, d, r, seg=8, cx=0, cy=0)` — function
Returns a **closed rounded-rectangle path** with a *fixed* `seg` samples per
corner.  Fixed sampling is what lets `skin()` loft profiles of different size
index-to-index.  Used internally by everything that lofts.

### `loft(profs, zs)` — module
Thin wrapper over `skin(profs, z=zs, slices=0)`: joins a list of 2D paths
located at the matching list of z values with straight sides.

### `gridfinity_base_foot(overlap=0.1, seg=16)` — module
One reusable 1×1 foot.  Big 41.5×41.5 (r 3.75) face on `z = 0`, body lofting
down to 35.6 (r 0.8) at `z = -4.75`, plus `overlap` mm of straight wall above
`z = 0` so it fuses cleanly to a body sitting on the plane.

### `gridfinity_tiled_feet(w, d, overlap=0.1, seg=16)` — module
Tiles `gridfinity_base_foot()` on the 42 mm grid, `w × d` cells, centred on the
origin, all big faces on `z = 0`.

### `gridfinity_outer_shape(h, w, d, r=GF_R_CORNER)` — module
Rounded-vertical-corner carcass.  Width = `w*42 - 0.5`, depth = `d*42 - 0.5`,
height = `gf_carcass_height(h)`, sitting on `z = 0` (`anchor=BOT`).  Only the 4
vertical edges are rounded (`edges="Z"`).

### `gridfinity_bin_inner_space(bottom_thickness, height, w, d, wall=1.2, rib=3, taper=1.4, open=10, floor_fillet=2, seg=16)` — module
The cavity cutter.  Footprint = inner envelope of a `w × d` bin (i.e.
`w*42-0.5 - 2*wall`), centred on the origin.  Going up it provides:

1. a small **floor fillet** (`floor_fillet`) so the bin floor-to-wall inside
   corner is rounded,
2. a **straight cavity** with `wall`-thick walls from `z = bottom_thickness`
   up to `z = height`,
3. a **45° taper** (`taper` tall) that thickens the wall from `wall` to
   `GF_LIP_DEPTH` — this forms the ring that supports the lip,
4. a straight **rib** (`rib` tall) at `GF_LIP_DEPTH`,
5. an extra `open` mm so the top is always cut fully open.

Parameters you tune per part:

* `bottom_thickness` – z of the cavity floor (this is the "floor" left behind;
  for the shelf it equals the solid base height).
* `height` – z where the straight cavity ends (just below the lip support).
  For a bin: `height = gf_lip_base(h) - rib - taper`.

> **Why the wall grows to `GF_LIP_DEPTH`:** the stacking lip is 2.6 mm deep.
> With a 1.2 mm wall the lip would overhang 1.4 mm.  The 45° taper + rib fills
> that space so the lip is supported and the walls can stay a clean 1.2 mm.

### Stacking lip — `gridfinity_stacking_lip_cutter_1x1()`, `gridfinity_stacking_lip_tool(h, w, d)`

The lip is produced by carving the **funnel-shaped mouth** out of the top of
the wall.  The funnel's inner surface follows the spec profile (offset measured
outward from the rib's inner face):

```
(0,0) -> (0.7,0.7) : 45°      z<=0.7 : x = z
(0.7,0.7)->(0.7,2.5): vertical z<=2.5 : x = 0.7
(0.7,2.5)->(2.6,4.4): 45°      else   : x = z - 1.8      ->  _lip_off(z)
```

`gridfinity_stacking_lip_cutter_1x1()` is a **solid lofted funnel mouth** for one
cell: a stack of rounded rectangles whose size follows `_lip_off(z)` (the rib
inner footprint `36.3` grown outward by the funnel offset, `r = 1.15 + offset`),
lofted with the same `loft()` used everywhere else.  It is **not** a swept ring,
which is what keeps the corners clean and exact (a `path_sweep` miter at the
rounded corners produces lens/triangle artifacts — avoid it here).

Two small safety margins:

* `overlap = 0.2` pushes the very bottom of the cutter into the wall so the cut
  never leaves a zero-thickness (coincident) face; the funnel is exact above it.
* `land = 0.25` stops the funnel just short of the outer face, leaving a
  printable rim instead of a knife edge.

`gridfinity_stacking_lip_tool(h, w, d)` **tiles that 1×1 cutter on the 42 mm
grid** and positions it at `gf_lip_base(h)`.  Subtracting it from the carcass:

* carves the funnel/lip around the **outer** walls (interior cell cutters only
  pass through already-open space, so they do nothing), and
* because the 1×1 cutters reach only `~41 mm` but are tiled at `42`, the **strips
  between tiles are never cut** — they remain full height and become the
  **locking bumps / frets** on the rim at every cell boundary.  No bumps are
  modelled explicitly; they are the leftover plastic.

### `gridfinity_trough(cx, cy, x, y, z_bot, z_top, draft=4, r=3, floor_fillet=3, overshoot=10, seg=16)` — module
A reusable **subtractive trough** (a bay).  Box-section channel centered at
`(cx, cy)`, `x × y` at `z_top`, smaller toward the bottom by `draft` degrees
(narrower toward the bottom), rounded vertical corners (`r`) and a filleted
floor (`floor_fillet`).  Above `z_top` it continues straight up by `overshoot`
mm (constant top footprint) so the cutter punches cleanly through the
inner-space floor fillet and any top material — without it you get thin slivers
where the trough meets a filleted wall/floor.  Intended to be **cut** out of
solid material — the ridges between troughs are simply what is left behind.

### `weight_saving_punch_squeezed_hexagon(x, z, punch_length, hex_w, hex_h, gap, chamfer, fillet)` — module
A **perforation tool** for lightening panels.  Fills an `x`-wide by `z`-tall
region with **staggered rows of squeezed hexagons** and extrudes them
`punch_length` deep (centred on `y = 0`), ready to **subtract** from a divider,
back wall or side wall.

The hexagon (the punched hole) is a vertically elongated hexagon with **flat top
and bottom, 45° corner cuts and vertical sides**, every corner filleted
(`_squeezed_hex(w, h, c, fr)`).

Packing rules:

* **even rows are flush to the left/right boundary** and the top row touches the
  top — "sides touching boundary, tips just touch the boundary";
* **odd rows are staggered** by half a pitch with one fewer hex — no vertical
  alignment between rows;
* **leftover width is spread evenly** as gaps between the hexes;
* rows run downward and are clipped to the region, so **the bottom is not
  aligned** to anything.

Parameters (all but `x, z, punch_length` optional):

| param | default | meaning |
|---|---|---|
| `hex_w`, `hex_h` | `z/3/1.6`, `z/3` | hexagon size (auto ≈ 3 rows tall) |
| `gap` | `0.15*hex_w` | gap between hexes |
| `chamfer` | `0.22*hex_w` | 45° corner cut size |
| `fillet` | `0.10*hex_w` | corner fillet radius |

Usage (punch through every divider / a wall, for example):

```openscad
difference() {
    // ... the panel / wall / divider ...
    translate([cx, cy, cz])                       // position + orient the region
        weight_saving_punch_squeezed_hexagon(x=length, z=height, punch_length=thickness+4);
}
```

The tool punches **along its local Y**. To punch through a wall whose thickness
is along X (e.g. a side wall), `zrot(90)` the tool; for a back wall (thickness
along Y) call it directly.

---

## 5. Worked example — `pcb_shelf.scad`

A 5 × 3 × 10U shelf (209.5 × 125.5 × 74.4 mm) for holding PCBs:

```openscad
$fn = 64;
include <gridfinity.scad>

W_UNITS=5; D_UNITS=3; H_UNITS=10;
BASE_H  = 31.2;   // solid base the troughs are cut into ("31.2 mm floor")
FLOOR_T = 1.2;    // material left under a trough
FRONT_H = BASE_H; // front wall height, open above

difference() {
    union() {
        gridfinity_outer_shape(H_UNITS, W_UNITS, D_UNITS);
        gridfinity_tiled_feet(W_UNITS, D_UNITS);
    }
    gridfinity_bin_inner_space(BASE_H, gf_lip_base(H_UNITS) - 3 - 1.4,
                               W_UNITS, D_UNITS);
    // open the front above FRONT_H
    translate([0, -(D_UNITS*42-0.5)/2 + 1.5, (FRONT_H + gf_carcass_height(H_UNITS))/2])
        cube([W_UNITS*42-0.5 - 2*GF_WALL, 5, gf_carcass_height(H_UNITS) - FRONT_H], center=true);
    // five drafting troughs, full interior width, front-to-back
    for (k=[0:4])
        gridfinity_trough(0, -((D_UNITS*42-0.5)-2*GF_WALL)/2 + (((D_UNITS*42-0.5)-2*GF_WALL)/5)*(k+0.5),
                          (W_UNITS*42-0.5)-2*GF_WALL, 22.1, FLOOR_T, BASE_H);
    gridfinity_stacking_lip_tool(H_UNITS, W_UNITS, D_UNITS);
}
```

Build order matches the mental model: **box + feet → hollow → open front →
cut troughs → carve lip.**

---

## 6. How the pieces fit together

```
gridfinity_outer_shape ─┬─ add ─ gridfinity_tiled_feet
                        └─ subtract ─ gridfinity_bin_inner_space   (cavity/walls/rib)
                                     front-opening cutter          (open front)
                                     gridfinity_trough × n         (bays)
                                     gridfinity_stacking_lip_tool  (lip + bumps)
```

* **Walls & floor:** `bin_inner_space` with `wall = 1.2`; its top taper+rib make
  the 2.6 mm support the lip needs.
* **Lip:** the tiled `stacking_lip_tool`; bumps emerge from the tile gaps.
* **Bays:** `trough` cutters into a solid base — never add walls, remove volumes.

Height accounting for `h` units (a 10U bin): foot bottom `0` → foot top `4.75`
→ wall top `h*7` (`70`) → lip top `h*7 + 4.4` (`74.4`).  In the library frame
(feet big face at `0`) the carcass is `h*7 - 4.75 + 4.4` tall and the printed
part is that plus `4.75` of feet = `74.4`.

---

## 7. Customising / tips

* **Taller bins:** just change `h_units`; everything scales off `gf_lip_base`.
* **Thicker walls:** pass `wall=` to `gridfinity_bin_inner_space` (rib depth is
  independent).
* **More/fewer bays:** loop `gridfinity_trough` over `n`, distributing across
  the interior depth `d*42-0.5-2*wall`.
* **Deeper draft:** raise `draft` on `gridfinity_trough`.
* **Different floor:** change `bottom_thickness` (the cavity floor z).
* **ttf/STL check:** the shelf measures 209.5 × 125.5 × 74.4 mm and renders as a
  single valid manifold.

### Common pitfalls

| Symptom | Cause / fix |
|---|---|
| Not a 2-manifold after lip | cutter inner face coincident with cavity wall — keep the 0.3 mm inner overlap in `gridfinity_stacking_lip_cutter_1x1` |
| Curved-triangle / lens artifacts in the lip cutter | `path_sweep` mitering a profile around the rounded cell corners; don't sweep — loft rounded rectangles (as `gridfinity_stacking_lip_cutter_1x1` does) |
| Feet don't sit on the bed | wrap the part in `translate([0,0,GF_BASE_H])` |
| `skin()` "slices must be specified" | call `loft()` / `skin(..., slices=0)` with equal-length profiles |
