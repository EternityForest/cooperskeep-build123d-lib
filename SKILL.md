# Gridfinity authoring library (build123d)

A small, readable library for building Gridfinity parts (bins, shelves,
inserts) from a few reusable, spec-accurate pieces.  It favours **lofting
rounded rectangles** and **subtracting reusable cutters** over hand-written
polyhedra, so the inner and outer profiles stay exact and easy to reason about.
This is the build123d / OpenCASCADE port of the original OpenSCAD + BOSL2
library (`SKILL_openscad.md`, `gridfinity.scad`), which is kept for reference.

Files:

* `src/gridfinity/` – the reusable library (everything documented here).
* `src/gridfinity/examples/pcb_shelf.py` – a complete worked example (the
  5×3×10U PCB shelf).
* `SKILL.md` – this guide.

---

## 1. Requirements

* Python 3.11+ with [`build123d`](https://build123d.readthedocs.io/) (`>=0.14`),
  managed by [uv](https://docs.astral.sh/uv/).
* Model in the build123d **algebra** mode: combine `Part`s with `+`, `-`, `&`
  and place copies with `Pos(...) * part` / `Rot(...) * part`.

Set up and render:

```bash
uv sync
uv run pytest
uv run pcb-shelf --out build/pcb_shelf.stl            # STL
uv run pcb-shelf --step build/pcb_shelf.step          # STEP too
```

---

## 2. Coordinate conventions (important)

There are two reference frames and the reusable parts are deliberate about
which one they live in:

| Part | Where `z = 0` is | Extent |
|------|------------------|--------|
| `base_foot()` / `tiled_feet()` | the **big 41.5 × 41.5 face** (top of the foot) | body hangs **down** to `z = -GF_BASE_H`, plus a small `overlap` **up** above 0 |
| `outer_shape()` | the **top-of-feet plane** (sits *on* `z = 0`) | body goes **up** |
| `bin_inner_space()` | same plane as the outer shape | cutter lives above/below its own z-range |
| `stacking_lip_tool()` | same plane as the outer shape | sits at the top of the carcass |
| `trough()`, `weight_saving_punch_squeezed_hexagon()` | wherever you `Pos(...)` them | cutters, subtracted from solid material |

So the natural assembly is:

```python
body = outer_shape(h, w, d) + tiled_feet(w, d)   # carcass on z = 0, feet below
body -= bin_inner_space(...)                     # hollow it (walls/floor/rib)
# ... front opening, troughs, perforations ...
body -= stacking_lip_tool(h, w, d)               # carve the lip
```

This assembly stands with the **foot bottoms at `z = -GF_BASE_H`**. To put it on
the print bed, wrap it: `bed_ready = Pos(0, 0, GF_BASE_H) * body`.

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
| `GF_WALL` | 1.6 | nominal wall / rib thickness |

The base profile is taken straight from the spec (`GF_BASE_PROFILE`):
bottom flat **35.6**, then 45° for 0.8, vertical 1.8, then 45° for 2.15,
reaching the **41.5** top at **4.75** high.  The corner radius shrinks with the
inward offset (3.75 at top → 0.8 at bottom).

Handy derived functions:

* `carcass_height(h_units)` = `h*7 - GF_BASE_H + GF_LIP_H`
  → carcass height for an `h`-unit bin (foot-top plane to lip top). This is the
  **`height`** you pass to `bin_inner_space`.
* `lip_base(h_units)` = `carcass_height(h) - GF_LIP_H`
  → z where the stacking lip begins.

---

## 4. API reference

Everything is importable from the top-level package: `from gridfinity import ...`.
The building block under all of it is `loft_profiles`.

### `rounded_rect(width, depth, radius, z=0, cx=0, cy=0)` → `Sketch`
A centred rounded rectangle on the XY plane at height `z`.  `loft_profiles`
turns a stack of these into solids.

### `loft_profiles(profiles)` → `Part`
Loft a sequence of rounded rectangles located at increasing z.  Each profile is
`(width, depth, radius, z, cx, cy)`.  It uses `loft(..., ruled=True)`, which
joins sections with straight surfaces — matching the OpenSCAD
`skin(..., slices=0)` behaviour and keeping the spec profile exact (a smooth
B-spline loft can overshoot the envelope by a few microns).  `union(parts)`
boolean-unions an iterable.

### `base_foot(overlap=0.1)` / `tiled_feet(w, d, overlap=0.1)` → `Part`
One reusable 1×1 foot with the big 41.5×41.5 (r 3.75) face on `z = 0`, body
lofting down to 35.6 (r 0.8) at `z = -4.75`, plus `overlap` mm of straight wall
above `z = 0` so it fuses cleanly to a body on that plane.  `tiled_feet` tiles
it on the 42 mm grid, `w × d` cells, centred on the origin.

### `outer_shape(h, w, d, r=GF_R_CORNER)` → `Part`
Rounded-vertical-corner carcass.  Width `w*42 - 0.5`, depth `d*42 - 0.5`,
height `carcass_height(h)`, sitting on `z = 0`, ready for the inner-space and
lip cutters.

### `bin_inner_space(bottom_thickness, height, w, d, wall=GF_WALL, rib_height=3.0, extra_rib_thickness=0.0, rib_fillet=2.4, floor_fillet=2.0)` → `Part`
The cavity cutter — **the main API**, sized by the bin's *finished* height.

| param | meaning |
|---|---|
| `bottom_thickness` | local z of the cavity floor (the solid floor left behind) |
| `height` | local z of the bin's **very top including the stacking lip**. For an `h`-unit bin pass `carcass_height(h)` — **not** the old straight-cavity top |
| `w`, `d` | cell counts of the bin |
| `wall` | one thickness for all four sides, **or** a `(left, back, right, front)` tuple in clockwise / western-reading order: left = -X, back = +Y, right = +X, front = -Y |
| `rib_height` | straight lip-support rib height immediately below the lip (default 3.0) |
| `extra_rib_thickness` | adds to the rib thickness. Keep `0` for a stackable part — **any positive value makes the rib deeper than the 2.6 mm lip and breaks Gridfinity BRIX-extension stackability** |
| `rib_fillet` | minimum plan-view radius at the rib's inner corners (default 2.4). **Adds material** at the concave 90° corners where the rib's side walls meet, so the top opening is a rounded square hole instead of a sharp one. Ignored unless `extra_rib_thickness > 0` |
| `floor_fillet` | radius rounding the cavity floor-to-wall corner |

Going up, the cutter provides: a small floor fillet; a straight cavity with the
requested walls; a **45° taper** from each side's wall thickness out to the rib
thickness (per side, so a thicker wall gets a shorter taper and a thinner wall a
longer one); a straight rib of `GF_LIP_DEPTH + extra_rib_thickness`; and an extra
`~1 mm` above the top so the cavity is cut fully open.  Everything else — lip
base, rib bottom, cavity centre/radius, the taper starts — is derived from
`height`, `wall`, `rib_height` and `extra_rib_thickness`.

When `extra_rib_thickness > 0` the rib's natural plan-view corner radius shrinks
(near-sharp), so `rib_fillet` raises it — **adding material** on the concave
vertical corners where the rib's side walls meet.  The radius ramps in across
the 45° taper, so the lower cavity is untouched and the top opening is a rounded
square hole.  Set `rib_fillet=0` for sharp corners; it is ignored when
`extra_rib_thickness` is `0`.

**Negative walls open a side.**  A negative entry in `wall` extends the cavity
outward past that side's envelope face, removing the wall there (no taper, no
rib on that side).  This is the clean way to open a bin: pass a negative **front**
wall instead of subtracting a second shifted-cavity copy.  Example:

```python
part -= bin_inner_space(
    bottom_thickness=31.2,
    height=carcass_height(10),
    w=5,
    d=3,
    wall=(2.4, 1.6, 2.4, -20.0),   # thick sides, normal back, open front
    rib_height=3.0,
)
```

Side walls thicker than the rib are tapered down to the rib at the top; they can
go up to just under `GF_LIP_DEPTH` (2.6 mm) before they would need a non-zero
`extra_rib_thickness`.  2.4 mm is a safe practical maximum for stackable parts.

> **Why the wall grows to `GF_LIP_DEPTH`:** the lip is 2.6 mm deep.  A thinner
> wall would leave it overhanging, so the per-side 45° taper + rib fill the gap.
> A wall **thicker** than the rib instead tapers *inward* to the rib face at the
> top, keeping the lip supported with a clean rim.

### Stacking lip — `stacking_lip_cutter_1x1(land=0.25, overlap=0.2)`, `stacking_lip_tool(h, w, d)` → `Part`
The lip is produced by carving a **funnel-shaped mouth** out of the top of the
wall.  The funnel's inner surface follows the spec profile as a function of z
above the lip base:

```
z<=0.7        : offset = z
0.7 < z<=2.5  : offset = 0.7           (vertical)
z>2.5         : offset = z - 1.8       (45° out to 2.6 at 4.4)
```

`stacking_lip_cutter_1x1()` is a **solid lofted funnel mouth** for one cell: a
stack of rounded rectangles whose size follows that offset (rib inner footprint
`36.3` grown outward, `r = 1.15 + offset`), lofted with `loft_profiles`.  It is
**not** a swept ring — sweeping a profile around the rounded cell corners leaves
lens/triangle artifacts; lofting rounded rectangles keeps the corners exact.

Two safety margins: `overlap=0.2` pushes the very bottom of the cutter into the
wall so the cut never leaves a zero-thickness (coincident) face; `land=0.25`
stops the funnel just short of the outer face, leaving a printable rim instead of
a knife edge.

`stacking_lip_tool(h, w, d)` **tiles that 1×1 cutter on the 42 mm grid** at
`lip_base(h)`.  Subtracting it carves the funnel/lip around the **outer** walls
(interior cutters only pass through already-open space), and because the 1×1
cutters reach only ~41 mm but are tiled at 42, the **strips between tiles are
never cut** — they stay full height and become the **locking bumps / frets** on
the rim at every cell boundary.  No bumps are modelled explicitly; they are the
leftover plastic.

### `trough(cx, cy, x, y, z_bot, z_top, draft=4, r=3, floor_fillet=3, overshoot=10)` → `Part`
A reusable **subtractive trough** (a bay): a box-section channel centred at
`(cx, cy)`, `x × y` at `z_top`, narrower toward the bottom by `draft` degrees,
rounded vertical corners (`r`), and a filleted floor (`floor_fillet`).  Above
`z_top` it continues straight for `overshoot` mm so it punches cleanly through
the inner-space floor fillet and any top material — without it you get thin
slivers where the trough meets a filleted wall/floor.  Cut it out of solid
material; the ridges between troughs are simply what is left behind.

### `grip_groove(length, height, depth, chamfer=0.6, end_radius=None, overshoot=0.2)` → `Part`
A reusable **subtractive grip flute**: a rounded-end (stadium) prism, `length`
along X and `height` along Z, cutting `depth` into -Y from the wall face at
`y = 0` (local +Y overshoots by `overshoot` so the groove opens cleanly).  The
inset face at `y = -depth` is chamfered 45° by `chamfer` mm all round, so the
groove has no sharp internal corner and is easier to print and clean.
`end_radius` defaults to `height / 2` for fully rounded ends.

Place it on the back wall with `Pos(0, env_d / 2, z) * grip_groove(...)`; rotate
`Rot(0, 0, ∓90)` for the right/left side walls.  Cut it out of the outer wall.

### Joint navigation — `aim_joint_z(location, aim, x_aim=None)` → `RigidJoint`
A free joint at `location` whose `+Z` axis points at the `aim` point, so parts
are placed by intent (`joint.location * part`) instead of hand-computed Euler
angles. Roll about `+Z` comes from `x_aim`: the frame is rolled so the `+X`
half of the local XZ plane intersects the `x_aim` point. Without `x_aim` the
roll is relative to the world axis least aligned with `+Z` (aiming along
world `+Z` gives the identity orientation). Raises `ValueError` when
`aim == location` or `x_aim` lies on the aim axis.

### Fasteners — `NutInfo`, `nuts`, `nut_hole`, `side_entry_captive_nut` → `Part`
Negative-space fastener holes, centred on the local Z axis and painted
`NEGATIVE`. A `NutInfo(thread_diameter, across_flats, thickness)` describes a
hex nut; `nuts.M3`…`nuts.M8` are the ISO 4032 sizes. `clearance` is per side
everywhere.

* `nut_hole(nut=nuts.M3, clearance=0.15, height=20)` — a hex shaft the nut
  slides down into, sitting at `z = 0`: pocket across-flats is
  `nut.across_flats + 2 * clearance`, vertices on ±X, flats facing ±Y, from
  `z = 0` to `z = height`.
* `side_entry_captive_nut(nut=nuts.M3, clearance=0.15, height=20,
  slot_length=None, symmetric=False)` — a vertical screw shaft
  (Ø `thread + 2 * clearance`) crossed at its base by a horizontal
  rectangular slot pointing in `+X`. The slot is both entry channel and nut
  pocket: width `across_flats + 2 * clearance` in Y, height
  `thickness + 2 * clearance` in Z, running from just past the centred nut's
  `-X` corner out to `slot_length` from the axis (default
  `across_corners + 5`; set it to pierce the host's `+X` wall). Asymmetric
  (default) the shaft is `z = 0…height` with the slot on `z = 0`;
  `symmetric=True` centres shaft and slot on `z = 0` at the same total height.

### `weight_saving_punch_squeezed_hexagon(x, z, punch_length, hex_w=14, hex_h=8, gap=4, chamfer=0, corner_fillet=3, margin=3.2)` → `Compound`
A **perforation tool** for lightening panels.  Fills an `x`-wide by `z`-tall
region (centred on X, starting at local `z = 0`) with **staggered rows of
squeezed hexagons** and extrudes them `punch_length` deep along Y (centred on
Y), ready to **subtract** from a divider, back wall or side wall.  A solid frame
`margin` wide is left on every edge.

The hole is a vertically elongated hexagon with **flat top and bottom, 45°
corner cuts and vertical sides**, every corner filleted.  Packing rules: even
rows are flush to the left/right boundary and the top row touches the top; odd
rows are staggered by half a pitch with one fewer hex; leftover width is spread
evenly as gaps; rows run downward.  A row that would cross the floor is
vertically compressed so its filleted bottom just touches the floor (never flat-
clipped, which would cut off the fillets and leave 90° stress risers).

The tool punches along its **local Y**.  To punch through a wall whose thickness
is along X (a side wall), rotate it: `Rot(0, 0, 90) * weight_saving_punch_...`;
for a back wall (thickness along Y) use it directly.

---

## 5. Worked example — `pcb_shelf.py`

A 5 × 3 × 10U shelf (209.5 × 125.5 × 74.4 mm) for holding PCBs.  Copy
`PcbShelfParams`, change the values, and call `build_pcb_shelf`:

```python
from gridfinity import GF_WALL, bin_inner_space, carcass_height, ...

p = PcbShelfParams()
walls = (p.side_wall, p.back_wall, p.side_wall, p.front_open)

body = outer_shape(p.h_units, p.w_units, p.d_units) + tiled_feet(p.w_units, p.d_units)

# One cavity: the negative front wall extends it through the front face,
# opening the front above base_h without a second cutter copy.
body -= bin_inner_space(
    p.base_h,
    carcass_height(p.h_units),
    p.w_units,
    p.d_units,
    wall=walls,
    rib_height=p.rib_height,
    extra_rib_thickness=p.extra_rib_thickness,
    rib_fillet=p.rib_fillet,
)

# five drafting troughs, packed against the back wall
for k in range(p.n_troughs):
    ...
body -= stacking_lip_tool(p.h_units, p.w_units, p.d_units)
```

Key parameters on `PcbShelfParams`:

| param | default | meaning |
|---|---:|---|
| `w_units`, `d_units`, `h_units` | 5, 3, 10 | cell counts / height units |
| `base_h` | 31.2 | solid base the troughs are cut into; also the cavity `bottom_thickness` |
| `side_wall` | 2.4 | left & right wall thickness (thicker = stronger; up to ~2.4) |
| `back_wall` | `GF_WALL` | back wall thickness |
| `front_open` | -20.0 | negative front wall → open front above `base_h` |
| `rib_height` | 3.0 | lip-support rib height |
| `extra_rib_thickness` | 3.2 | deep rib for a non-stacking shelf; would break BRIX-extension stacking |
| `rib_fillet` | 2.4 | rounds the rib's inner corners when `extra_rib_thickness > 0` |
| `trough_y`, `ridge`, `n_troughs` | 22, 2.5, 5 | bay footprint, divider width, count |
| `grip_count`, `grip_height`, `grip_gap` | 2, 3, 2 | grip flutes per face and their vertical stack |
| `grip_top`, `grip_depth`, `grip_inset` | 3, 0.8, 12 | band offset below the lip top, cut depth, corner clearance |
| `grip_chamfer` | 0.6 | 45° chamfer on each flute's inset face |

Because the side walls are thicker than before, the troughs use
`trough_r = GF_R_CORNER - side_wall` so their corner radius matches the narrower
cavity radius at the base (the cavity radius is `GF_R_CORNER - max(walls)`), and
the lower-side-wall punches are bounded to each trough's straight opening
(`trough_y - 2*trough_r`) to clear the divider walls and fillets.

Build order matches the mental model: **carcass + feet → hollow → cut troughs →
perforate → cut grip flutes → carve lip.**

---

## 6. How the pieces fit together

```
outer_shape ─┬─ add ─ tiled_feet
             └─ subtract ─ bin_inner_space    (cavity / walls / rib / floor fillet,
                                               negative wall opens a side)
                          trough × n          (bays into a solid base)
                          weight_saving_...   (perforations)
                          grip_groove × n     (flutes into side/back walls)
                          stacking_lip_tool   (lip + bumps)
```

* **Walls & floor:** `bin_inner_space(bottom_thickness, height=carcass_height(h),
  w, d, wall=...)`; its per-side taper + rib make the 2.6 mm support the lip
  needs.  Thicker walls taper in to the rib; negative walls open a side.
* **Lip:** the tiled `stacking_lip_tool`; bumps emerge from the tile gaps.
* **Bays:** `trough` cutters into a solid base — never add walls, remove volumes.

Height accounting for `h` units (a 10U bin): foot bottom `0` → foot top `4.75`
→ wall top `h*7` (`70`) → lip top `h*7 + 4.4` (`74.4`).  In the library frame
(feet big face at `0`) the carcass is `carcass_height(h) = h*7 - 4.75 + 4.4`
tall, and the printed part is that plus `4.75` of feet = `74.4`.

---

## 7. Customising / tips

* **Taller bins:** change `h_units`; pass `carcass_height(h_units)` as `height`.
* **Thicker walls:** pass a scalar `wall=` or a `(left, back, right, front)`
  tuple; up to ~2.4 mm.  Thicker side walls shrink the cavity, so re-fit troughs
  and trough corner radius (`GF_R_CORNER - side_wall`) to match.
* **Open a side:** make that wall entry negative in the `wall` tuple.  Do **not**
  subtract a second shifted-cavity copy.
* **Non-stackable extra rib:** `extra_rib_thickness > 0` thickens the rib beyond
  the 2.6 mm lip — useful for a deep rib, but it **breaks BRIX-extension
  stackability** (stacked bins won't seat).  Leave it `0` for normal bins.
  Pair it with `rib_fillet` (default 2.4) so the rib's inner corners stay rounded
  instead of clamping to near-sharp.
* **More/fewer bays:** loop `trough` over `n`, distributing across the interior
  depth.
* **Deeper draft:** raise `draft` on `trough`.
* **Different floor:** change `bottom_thickness` (the cavity floor z).
* **Sanity check:** the shelf measures 209.5 × 125.5 × 74.4 mm and renders as a
  single valid manifold; `uv run pytest` asserts this.

### Common pitfalls

| Symptom | Cause / fix |
|---|---|
| Not a 2-manifold after lip | cutter inner face coincident with cavity wall — keep the 0.2 mm inner overlap in `stacking_lip_cutter_1x1` |
| Curved-triangle / lens artifacts in the lip cutter | sweeping a profile around the rounded cell corners; don't sweep — loft rounded rectangles (as `stacking_lip_cutter_1x1` does) |
| Thin slivers where a trough meets a wall/floor | the trough needs its `overshoot` above `z_top` so it punches cleanly through the floor fillet |
| Feet don't sit on the bed | wrap the part in `Pos(0, 0, GF_BASE_H)` |
| Stacked bins don't seat | `extra_rib_thickness > 0`, or a wall thicker than the lip with no taper — keep it `0` / let the taper reach the rib |
| Cavity nudges into the outer corner | cavity radius should be `GF_R_CORNER - max(wall offsets)`; the function derives this |

---

## 8. Photogrammetry — photos → watertight B-rep relief

`gridfinity.photogrammetry` turns photos of a bas-relief object (wood carving,
escutcheon, plaque, ...) into a watertight faceted triangle mesh (STL) in
millimetres.  It is **CPU-only and fully local**: no torch, no xformers.
Meshing/remeshing use Open3D (screened Poisson utility), PyMeshLab and
Triangle from the `[relief]` extra, all imported lazily.  No curve fitting
is involved anywhere: the output is a manifold mesh suitable as a CAD
drop-in/reference part (convert via an stl2step tool such as TrueForm if
you need B-rep).

```bash
uv sync --extra relief          # onnxruntime + open3d + pymeshlab + triangle (CPU wheels)
uv run relief-from-images escutcheon.png --object-width-mm 120 \
    --relief-depth-mm 12 --debug-dir build/debug \
    --out build/escutcheon_relief.stl
```

Pipeline (`image_to_relief` chains it end to end):

1. **Depth + mask** — `estimate_depth` runs Depth-Anything-V2 ONNX (quantized
   small by default, `base` for more detail) and `estimate_mask` runs rembg's
   U2Net (`u2netp`, 4.6 MB).  Weights are cached under
   `~/.cache/gridfinity-relief/`.  Multiple images go through the same sessions
   and their clouds are merged.  The mask is **eroded** (~2 % of the image) and
   the same band is **excluded from the background** before plane fitting:
   depth models smooth depth across the silhouette, so those pixels are a low
   apron, not object.  Foreground pixels whose inverse-depth gradient is
   extreme relative to the face median (the transition core) are also
   excluded — the apron band is wider than fixed erosion suggests.
2. **Back-project** — DA-V2 outputs **inverse depth** (large = near) and no
   camera intrinsics, so `backproject` uses an assumed-FOV pinhole
   (`assumed_camera`, default 50°).
3. **Align + scale** — `align_point_clouds` fits a robust plane (RANSAC
   consensus + bounded least-squares refinement; statistics are reported
   against the *whole* cloud so a degenerate slice cannot fake a good fit).
   `reference="auto"` uses the **background** plane only when its inlier
   fraction is trustworthy, otherwise the **object's dominant front face**:
   relative-depth models frequently invent gradients on plain backdrops, which
   would otherwise tilt the whole reconstruction.  The plane normal is mapped
   to +Z with the yaw fixed to image-up (no random rotation about the normal),
   and X/Y are scaled so the object spans `object_width_mm`.  With a
   foreground reference, points far behind the front-face plane (silhouette
   apron, table seen through holes) are **trimmed** at 8× the inlier residual
   MAD (capped at 35 % of the object width) — left in, they occupy the whole
   height range and crush the real carving under the Z anchor below.
   **Monocular relative depth does not fix the depth/width ratio** — pass
   `--relief-depth-mm` to rescale Z so the robust (p99.5−p0.5) height range
   of the *kept* points matches it; without it a warning is logged when the
   ratio looks implausible.
4. **Through-holes** — segmentation fills keyholes/screw holes semantically,
   so they are detected geometrically instead: fg pixels at table depth (far
   below the base in the foreground frame), fully surrounded by face pixels,
   form interior void components (nearby components are grouped); the rim is
   the mid-inverse-depth contour of the transition (mapped via local affine
   fits from face pixels — transition pixels' aligned XY is ray-displaced
   and their global interpolation folds).  Silhouette apron touches the mask
   boundary and deep recesses sit near the base, not at table depth; both
   are rejected.
5. **Faceted plate (`faceted_relief_mesh`)** — constrained Delaunay
   triangulation (Triangle, `pq28` + max-area) of the cleaned points with
   rectangle outline (kept-cloud bbox) and hole polygons as constrained
   segments gives the top sheet (measured z kept, Steiner points
   interpolated); the bottom sheet reuses the triangulation at the flat
   base (robust base minus `--base-thickness-mm`); vertical quad strips
   along outline/hole boundaries stitch the sides — watertight by
   construction.  Pinch vertices (boundary loops touching at a point) are
   split via PyMeshLab manifold repair *before* remeshing (remeshing a
   pinched mesh tears holes at the pinch).
6. **Remesh + flatten** — PyMeshLab isotropic explicit remeshing to
   `--target-edge-mm` (default 0.35 mm ⇒ ~450k triangles on a 120 mm
   escutcheon, ~3 min meshing), then planar-patch flattening: face-connected
   patches grown against a seed plane, PCA-refit, accepted when planar
   within tolerance, interior vertices projected onto the plane (bottom
   patch snapped exactly to the base plane).  Residual pinch/hole defects
   are closed via merge + manifold repair + hole closing + fan fill.

**Debug instrumentation** — `--debug-dir DIR` writes one PNG per stage
(`view0_depth_inverse`, `mask_eroded`, `background_used`, `cloud_fg_camera`,
`aligned_fg_top`, `aligned_fg_side_xz`, `faceted_mesh`, ...) plus
`report.txt` with plane fits, scale, height percentiles, per-stage timings,
hole areas and final mesh stats (volume, watertight).  Use it to see whether
a bad result comes from the depth map, the mask, the plane, or the meshing.

**Limitations:** single-view depth loses re-entrant detail (no undercuts);
through-holes are recovered only when the depth model sees the table
through them (keyhole/screw holes) and are formed as constrained segments
in the triangulation; the plate outline is the kept-cloud bbox rectangle
(a silhouette-fitted outline from the depth transition band is too
ill-conditioned to trust); on illustration-like inputs the model may see a
"scene" rather than a relief (non-planar background, strong depth gradient) —
`reference="auto"` then falls back to the front-face plane, but the depth
signal itself is the limiting factor.  `demo()` builds a synthetic relief
through the whole chain (no downloads) and is the preview at
`img/relief_demo.avif`.
