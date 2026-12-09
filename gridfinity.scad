// =============================================================================
// gridfinity.scad  -  Reusable Gridfinity authoring library (BOSL2)
// =============================================================================
// Mechanical dimensions follow the Gridfinity specification
// (https://gridfinity.xyz/specification/) as summarised in the v5 design
// reference.  Everything here is built from lofts of rounded rectangles so the
// inner and outer profiles are exact and easy to reason about.
//
// Coordinate convention used by the reusable parts:
//   * A base FOOT is generated with its big 41.5 x 41.5 face on z = 0 and its
//     body hanging DOWN to z = -GF_BASE_H.  It also pokes `overlap` mm above
//     z = 0 so it fuses cleanly to a body whose bottom sits on z = 0.
//   * gridfinity_outer_shape() sits ON z = 0 (its bottom at z = 0) and is ready
//     to have the tiled feet added below it and the stacking lip carved out of
//     its top.
//
// Requires BOSL2 (include <BOSL2/std.scad>).
// =============================================================================

include <BOSL2/std.scad>

// ----------------------------------------------------------------------------
// Standard constants (mm)
// ----------------------------------------------------------------------------
GF_GRID      = 42;        // grid pitch
GF_TOP       = 41.5;      // envelope of one cell (top of base / stacking lip)
GF_GAP       = GF_GRID - GF_TOP;          // 0.5 gap between cells
GF_R_CORNER  = 7.5 / 2;   // 3.75 corner radius of the base top / envelope
GF_BASE_H    = 4.75;      // height of the base (foot) profile
GF_UNIT      = 7;         // one height unit
GF_LIP_H     = 4.4;       // stacking lip height
GF_LIP_DEPTH = 2.6;       // stacking lip horizontal depth (wall grows to this)
GF_WALL      = 1.2;       // nominal wall / rib thickness

// Base profile from the spec.  Each entry is [x, z]:
//   x = horizontal distance OUTWARD from the bottom (small) edge, measured at
//       height z above the bottom of the foot.
//   The foot is 35.6 wide at the bottom and 41.5 at the top (z = 4.75).
GF_BASE_PROFILE = [
    [0.0, 0.0],   // bottom edge
    [0.8, 0.8],   // 45 deg up & out
    [0.8, 2.6],   // vertical
    [2.95, 4.75], // 45 deg up & out -> 41.5 top
];

// ----------------------------------------------------------------------------
// Small geometry helpers
// ----------------------------------------------------------------------------

// A closed rounded-rectangle path with a FIXED number of points per corner
// (seg).  Using a fixed seg keeps every profile index-compatible so they can be
// lofted with skin() even when their size / radius differ.
function rrpath(w, d, r, seg = 8, cx = 0, cy = 0) =
    let(hw = w / 2, hd = d / 2, ccx = hw - r, ccy = hd - r)
    [ for (c = [[ccx, -ccy, -90], [ccx, ccy, 0], [-ccx, ccy, 90], [-ccx, -ccy, 180]])
        for (k = [0 : seg - 1])
            let(a = c[2] + k * 90 / seg)
                [ cx + c[0] + r * cos(a), cy + c[1] + r * sin(a) ]
    ];

// Loft a list of 2D rounded-rect paths located at the matching list of z values.
module loft(profs, zs) {
    skin(profs, z = zs, slices = 0);
}

// Overall height of the *carcass* (foot-top plane up to the lip top) for a bin
// of `h` height units.  Measured from the big face of the feet (z = 0).
function gf_carcass_height(h) = h * GF_UNIT - GF_BASE_H + GF_LIP_H;

// z (local, big face = 0) where the stacking lip begins.
function gf_lip_base(h) = gf_carcass_height(h) - GF_LIP_H;

// Foot half-profile: given height h above the foot bottom (0..4.75) return
// [half_size, corner_radius] using the linear base profile.
function _foot_lerp(h) =
    let(p = GF_BASE_PROFILE)
    h <= p[1][1] ? [ (p[0][0] + (p[1][0]-p[0][0]) * h / p[1][1]),
                     (p[0][1] + (p[1][1]-p[0][1]) * h / p[1][1]) ]
  : h <= p[2][1] ? [ (p[1][0] + (p[2][0]-p[1][0]) * (h-p[1][1]) / (p[2][1]-p[1][1])),
                     p[1][1] ]
  :                 [ (p[2][0] + (p[3][0]-p[2][0]) * (h-p[2][1]) / (p[3][1]-p[2][1])),
                      (p[2][1] + (p[3][1]-p[2][1]) * (h-p[2][1]) / (p[3][1]-p[2][1])) ];

// ----------------------------------------------------------------------------
// gridfinity_base_foot()  -  one reusable 1x1 foot
//   Big 41.5 x 41.5 face on z = 0, body hangs down to z = -GF_BASE_H,
//   plus `overlap` mm of straight material above z = 0 for a clean union.
// ----------------------------------------------------------------------------
module gridfinity_base_foot(overlap = 0.1, seg = 16) {
    // profile samples as [size, radius, z_local]  (going bottom -> top)
    let(
        top = GF_TOP,
        bottom_size = top - 2 * (GF_BASE_PROFILE[3][0] - GF_BASE_PROFILE[0][0]),
        samples = [
            // bottom of foot  (z = -BASE_H)
            [ bottom_size,                          GF_R_CORNER - (GF_BASE_PROFILE[3][0]-GF_BASE_PROFILE[0][0]), -GF_BASE_H ],
            [ top - 2 * (GF_BASE_PROFILE[3][0] - GF_BASE_PROFILE[1][0]), GF_R_CORNER - (GF_BASE_PROFILE[3][0]-GF_BASE_PROFILE[1][0]), -(GF_BASE_H - GF_BASE_PROFILE[1][1]) ],
            [ top - 2 * (GF_BASE_PROFILE[3][0] - GF_BASE_PROFILE[2][0]), GF_R_CORNER - (GF_BASE_PROFILE[3][0]-GF_BASE_PROFILE[2][0]), -(GF_BASE_H - GF_BASE_PROFILE[2][1]) ],
            [ top,                                  GF_R_CORNER, 0 ],
            [ top,                                  GF_R_CORNER, overlap ],
        ]
    )
    loft([ for (s = samples) rrpath(s[0], s[0], s[1], seg) ],
         [ for (s = samples) s[2] ]);
}

// ----------------------------------------------------------------------------
// gridfinity_tiled_feet()  -  tile the 1x1 foot on a 42 mm grid
//   Centered on the origin.  w x d cells.  Big faces on z = 0.
// ----------------------------------------------------------------------------
module gridfinity_tiled_feet(w, d, overlap = 0.1, seg = 16) {
    for (i = [0 : w - 1], j = [0 : d - 1])
        translate([ (i - (w - 1) / 2) * GF_GRID, (j - (d - 1) / 2) * GF_GRID, 0 ])
            gridfinity_base_foot(overlap = overlap, seg = seg);
}

// ----------------------------------------------------------------------------
// gridfinity_outer_shape()  -  rounded-corner carcass sitting on z = 0
//   Height spans big-face plane (0) up to the lip top, so that subtracting the
//   stacking lip tool carves the lip into the top LIP_H.
// ----------------------------------------------------------------------------
module gridfinity_outer_shape(h, w, d, r = GF_R_CORNER) {
    W = w * GF_GRID - GF_GAP;
    D = d * GF_GRID - GF_GAP;
    H = gf_carcass_height(h);
    cuboid([ W, D, H ], rounding = r, edges = "Z", anchor = BOT);
}

// ----------------------------------------------------------------------------
// gridfinity_bin_inner_space()  -  cavity cutter
//   * Straight cavity with `wall` thick walls from z = bottom_thickness up to
//     z = height.
//   * 45 deg taper inward (wall grows from `wall` to GF_LIP_DEPTH) forming the
//     ring that supports the stacking lip.
//   * a `rib` tall straight rib at GF_LIP_DEPTH (the lip support).
//   * a further `open` tall section so the top is always cut fully open.
//   The footprint is the inner envelope of a w x d bin, centered on origin.
// ----------------------------------------------------------------------------
module gridfinity_bin_inner_space(bottom_thickness, height, w, d,
                                  wall = GF_WALL, rib = 3, taper = 1.4,
                                  open = 10, floor_fillet = 2, seg = 16) {
    W  = w * GF_GRID - GF_GAP - 2 * wall;
    D  = d * GF_GRID - GF_GAP - 2 * wall;
    r  = GF_R_CORNER - wall;
    ff = floor_fillet;
    zs = concat(
        [ for (t = [0, .3, .6, .85, 1]) bottom_thickness + ff * t ],
        [ height, height + taper, height + taper + rib, height + taper + rib + open ]);
    profs = [ for (z = zs) let(
        dz    = z - bottom_thickness,
        fin   = dz < ff
                    ? ff - sqrt(max(0, ff * ff - dz * dz))
                    : 0,
        narrow = z <= height ? 0
                 : z <= height + taper ? (z - height)
                 : taper,
        sW = W - 2 * fin - 2 * narrow,
        sD = D - 2 * fin - 2 * narrow,
        sr = max(0.2, r - fin - narrow))
        rrpath(sW, sD, sr, seg) ];
    loft(profs, zs);
}

// ----------------------------------------------------------------------------
// Stacking lip
// ----------------------------------------------------------------------------
// Kept-lip cross section in (x = radial outward from the rib inner face,
// z = height above lip base).  Inner surface is the spec funnel
// (0,0)->(0.7,0.7)->(0.7,2.5)->(2.6,4.4); outer face straight; small top land
// so the rim is printable rather than a knife edge.
GF_LIP_KEPT = [
    [0.00, 0.00],
    [GF_LIP_DEPTH, 0.00],
    [GF_LIP_DEPTH, GF_LIP_H],
    [GF_LIP_DEPTH - 0.25, GF_LIP_H],
    [0.70, 2.50],
    [0.70, 0.70],
];

// One reusable 1x1 inverse-lip cutter, centered on a cell, z = 0 at the lip
// base.  When tiled at the 42 mm grid and subtracted from the carcass it forms
// the stacking lip; the plastic left in the 0.5 mm gaps between tiles becomes
// the locking bumps/frets along the rim.
module gridfinity_stacking_lip_cutter_1x1(seg = 16) {
    // NB: use BOSL2 rect() for the sweep path (its winding makes the profile
    // extend outward from the path, which is what we want).
    ring_path = rect([ GF_TOP - 2 * GF_LIP_DEPTH, GF_TOP - 2 * GF_LIP_DEPTH ],
                     rounding = GF_R_CORNER - GF_LIP_DEPTH);
    difference() {
        // Border frame of width GF_LIP_DEPTH around the cell (what the lip lives in)
        difference() {
            cuboid([ GF_TOP, GF_TOP, GF_LIP_H + 0.02 ], anchor = BOT);
            // inner overlap of 0.3 mm into the cavity on each side so the cut
            // never leaves a zero-thickness (coincident) face behind
            up(-0.5) cuboid([ GF_TOP - 2 * GF_LIP_DEPTH - 0.6,
                              GF_TOP - 2 * GF_LIP_DEPTH - 0.6,
                              GF_LIP_H + 2 ], anchor = BOT);
        }
        // Remove the part we KEEP (the real lip), leaving the funnel to carve.
        path_sweep(GF_LIP_KEPT, ring_path, closed = true, normal = UP);
    }
}

// Tiled stacking-lip tool, pre-positioned for a w x d bin of h height units.
module gridfinity_stacking_lip_tool(h, w, d, seg = 16) {
    translate([ 0, 0, gf_lip_base(h) ])
        for (i = [0 : w - 1], j = [0 : d - 1])
            translate([ (i - (w - 1) / 2) * GF_GRID,
                        (j - (d - 1) / 2) * GF_GRID, 0 ])
                gridfinity_stacking_lip_cutter_1x1(seg = seg);
}

// ----------------------------------------------------------------------------
// gridfinity_trough()  -  reusable subtractive trough (for bays)
//   A box-section channel with draft (narrower toward the bottom), rounded
//   vertical corners and a filleted floor.  Centered at (cx, cy) in XY.
//   z_bot .. z_top is the vertical span that is removed.
// ----------------------------------------------------------------------------
module gridfinity_trough(cx, cy, x, y, z_bot, z_top,
                         draft = 4, r = 3, floor_fillet = 3, seg = 16) {
    tdz = tan(draft);
    // sample the floor fillet then continue up straight
    fzs = [ for (t = [0, .2, .4, .6, .8, .95, 1]) z_bot + floor_fillet * t ];
    uzs = [ for (t = [0.25, 0.5, 0.75, 1]) lerp(z_bot + floor_fillet, z_top, t) ];
    zs  = concat(fzs, uzs);
    n   = len(zs);
    profs = [ for (k = [0 : n - 1]) let(
                  z = zs[k],
                  inset = (z - z_bot) < floor_fillet
                              ? floor_fillet - sqrt(max(0, floor_fillet*floor_fillet
                                                        - (z - z_bot)*(z - z_bot)))
                              : 0,
                  sx = x - 2 * inset - 2 * tdz * (z_top - z),
                  sy = y - 2 * inset - 2 * tdz * (z_top - z),
                  rr = min(r, sx/2 - 0.01, sy/2 - 0.01))
                  rrpath(sx, sy, max(rr, 0.2), seg, cx, cy) ];
    loft(profs, zs);
}
