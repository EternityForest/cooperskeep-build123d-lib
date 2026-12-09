// =============================================================================
// pcb_shelf.scad  -  Gridfinity shelf for holding PCBs (5 x 3 x 10U)
// =============================================================================
//   * 5 cells wide (209.5 mm), 3 deep (125.5 mm), 10U tall (74.4 mm total).
//   * Front wall open above the front lip (~30 mm); back / left / right full.
//   * Stacking lip with natural locking bumps from the tiled lip tool.
//   * Five drafting troughs cut into a solid base, front closed by the lip wall.
//
// Render:
//   openscad -o pcb_shelf.stl pcb_shelf.scad
// =============================================================================

$fn = 64;
include <gridfinity.scad>

// ----------------------------- user parameters -------------------------------
W_UNITS   = 5;        // cells wide
D_UNITS   = 3;        // cells deep
H_UNITS   = 10;       // height units (10U -> 70 mm body + 4.4 mm lip)

BASE_H    = 31.2;     // solid base height the troughs are cut into ("31.2 mm floor")
FLOOR_T   = 1.2;      // material left under a trough
FRONT_H   = BASE_H;   // front wall height (open above)

N_TROUGHS = 5;        // number of front-to-back troughs
TROUGH_Y  = 22;       // trough width (front-to-back) at the top
RIDGE     = 2.5;      // ridge width left between troughs
T_DRAFT   = 4;        // trough draft (deg, narrower toward bottom)
T_ROUND   = 3;        // trough floor fillet

SEG       = 16;       // rounded-corner tessellation

// ----------------------------- derived ---------------------------------------
CARC_H    = gf_carcass_height(H_UNITS);          // foot-top plane -> lip top
LIP_BASE  = gf_lip_base(H_UNITS);
I_HEIGHT  = LIP_BASE - 3 - 1.4;                  // straight cavity top (rib+taper below lip)

ENV_W     = W_UNITS * GF_GRID - GF_GAP;          // 209.5
ENV_D     = D_UNITS * GF_GRID - GF_GAP;          // 125.5
IN_W      = ENV_W - 2 * GF_WALL;                 // interior width
IN_D      = ENV_D - 2 * GF_WALL;                 // interior depth

// Troughs are packed against the BACK wall (+Y): the back trough's back face
// sits on the back-wall inner face and its corners match the cavity's inner
// corner radius, so it aligns perfectly with the back wall and its curves.
// Whatever depth is left over becomes extra FRONT wall / ledge thickness.
T_R       = GF_R_CORNER - GF_WALL;            // match cavity inner corner radius
SPACING   = TROUGH_Y + RIDGE;                 // trough centre-to-centre spacing
CY_BACK   = IN_D / 2 - TROUGH_Y / 2;          // back face on the back-wall inner face
FRONT_EXTRA = (CY_BACK - (N_TROUGHS - 1) * SPACING - TROUGH_Y / 2) + IN_D / 2;
echo(str("Trough front ledge (extra front thickness) = ", FRONT_EXTRA, " mm"));

// ----------------------------- model -----------------------------------------
module pcb_shelf() {
    difference() {
        union() {
            gridfinity_outer_shape(H_UNITS, W_UNITS, D_UNITS);
            gridfinity_tiled_feet(W_UNITS, D_UNITS, seg = SEG);
        }

        // hollow interior (floor fillet, 45deg lip-support taper, 3 mm rib,
        // then +10 mm to guarantee a fully open top)
        gridfinity_bin_inner_space(BASE_H, I_HEIGHT, W_UNITS, D_UNITS, seg = SEG);

        // open the front wall above the front lip with copy of inner space brought forward: it removes the front wall only)
        translate([0,-20,0]){
           gridfinity_bin_inner_space(BASE_H, I_HEIGHT, W_UNITS, D_UNITS, seg = SEG);
        }

        // five drafting troughs packed against the back wall
        for (k = [0 : N_TROUGHS - 1])
            gridfinity_trough(cx = 0,
                              cy = CY_BACK - (N_TROUGHS - 1 - k) * SPACING,
                              x = IN_W, y = TROUGH_Y,
                              z_bot = FLOOR_T, z_top = BASE_H,
                              draft = T_DRAFT, r = T_R,
                              floor_fillet = T_ROUND, seg = SEG);

        // tiled stacking lip (leaves the natural bumps between tiles)
        gridfinity_stacking_lip_tool(H_UNITS, W_UNITS, D_UNITS, seg = SEG);
    }
}

// lift so the feet sit on the bed (big-face plane is at LOCAL z = 0)
translate([ 0, 0, GF_BASE_H ]) pcb_shelf();
