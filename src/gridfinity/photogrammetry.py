"""Image-to-BRep relief reconstruction (CPU-only, fully local).

Turns photographs of bas-relief objects (wood carvings, escutcheons,
plaques, ...) into a watertight faceted triangle mesh in millimetres:

1. :func:`estimate_depth` / :func:`estimate_mask` - Depth-Anything-V2 and
   U2Net ONNX inference (``onnxruntime``, CPU). Multiple images are run
   through the same sessions ("awesome-depth-anything-3-style" batching
   without dragging torch/xformers into this project).
2. :func:`backproject` - DA-V2 predicts *inverse* depth and no intrinsics,
   so pixels are unprojected with an assumed-FOV pinhole model. Note this
   is the honest single-image substitute for the original DA3 design, whose
   predicted intrinsics/poses would require torch.
3. :func:`align_point_clouds` - a robust plane fit to the background points
   (the table/wall the object sits on) defines the XY frame at ``z = 0``;
   the cloud is scaled so the foreground spans ``object_width_mm``.
   Foreground points far behind the reference plane (the depth model's
   silhouette "apron" and table seen through holes) are trimmed, and
   ``relief_depth_mm`` anchors the robust height range of the *kept*
   points.
4. :func:`faceted_relief_mesh` - signed-distance marching cubes over
   the cleaned cloud plus synthetic closure points
   (flat bottom, silhouette skirt, hole walls from the depth void),
   followed by isotropic remeshing to a target edge length (PyMeshLab)
   and planar-patch flattening.  No curve fitting is involved: the
   output is a manifold triangle mesh (STL) ready for slicing or
   later stl2step conversion.
5. Through-holes (keyhole, screw holes) are formed in the Poisson
   input itself — bottom points are excluded inside their rim
   polygons and wall points line the hole — so no mesh booleans are
   needed.

.. image:: img/relief_demo.avif
   :alt: Synthetic relief solid from a dome-plus-boss heightfield

Only :mod:`numpy`, :mod:`scipy`, :mod:`PIL` and :mod:`build123d` are needed
for the alignment core; ``onnxruntime``/``trimesh`` are imported lazily, as
are :mod:`open3d` and :mod:`pymeshlab` (``.[relief]`` extra) for meshing
and remeshing.
"""

from __future__ import annotations

import argparse
import math
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np
from PIL import Image

__all__ = [
    "PlaneFit",
    "CameraModel",
    "assumed_camera",
    "estimate_depth",
    "estimate_mask",
    "backproject",
    "align_point_clouds",
    "Mesh",
    "poisson_mesh",
    "faceted_relief_mesh",
    "image_to_relief",
    "ReliefResult",
    "demo",
    "main",
]

Vec3 = np.ndarray  # shape (..., 3), float64


# --------------------------------------------------------------------------
# small numeric helpers
# --------------------------------------------------------------------------

def _norm(v: np.ndarray) -> np.ndarray:
    return v / max(float(np.linalg.norm(v)), 1e-300)


def _rotation_from_z(normal: np.ndarray, up_hint: np.ndarray | None = None) -> np.ndarray:
    """Rotation matrix (rows = new axes) mapping ``normal`` to +Z.

    ``up_hint`` (in the *input* frame) fixes the yaw so the result is not
    rotated arbitrarily about the normal: its projection onto the plane
    becomes +Y. The default hints image-up for camera-frame clouds.
    """
    z = _norm(np.asarray(normal, dtype=float))
    hint = None if up_hint is None else _norm(np.asarray(up_hint, dtype=float))
    if hint is not None:
        x = np.cross(hint, z)
        if float(np.linalg.norm(x)) > 1e-6:
            x = _norm(x)
            y = np.cross(z, x)
            if float(y @ hint) < 0:  # keep +Y on the hint side
                x, y = -x, np.cross(z, -x)
            return np.stack([x, y, z], axis=0)
    seed = np.array([1.0, 0.0, 0.0]) if abs(z[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    x = _norm(seed - z * float(seed @ z))
    y = np.cross(z, x)
    return np.stack([x, y, z], axis=0)


def _downsample(points: np.ndarray, max_points: int, rng: np.random.Generator) -> np.ndarray:
    if len(points) <= max_points:
        return points
    idx = rng.choice(len(points), size=max_points, replace=False)
    return points[np.sort(idx)]


# --------------------------------------------------------------------------
# camera + back-projection
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class CameraModel:
    """Pinhole intrinsics for back-projection (pixels)."""

    fx: float
    fy: float
    cx: float
    cy: float


def assumed_camera(width: int, height: int, fov_deg: float = 50.0) -> CameraModel:
    """Centre-principal-point camera from a horizontal FOV (degrees)."""
    if not (0.0 < fov_deg < 179.0):
        raise ValueError(f"fov_deg must be in (0, 179), got {fov_deg}")
    fx = (width / 2.0) / math.tan(math.radians(fov_deg) / 2.0)
    return CameraModel(fx=fx, fy=fx, cx=(width - 1) / 2.0, cy=(height - 1) / 2.0)


def backproject(depth_inv: np.ndarray, camera: CameraModel) -> np.ndarray:
    """Unproject a DA-V2 map to camera-space points, shape ``(H, W, 3)``.

    ``depth_inv`` is the raw network output, which is **inverse depth**
    (``predicted_depth`` in the transformers modelling code is a disparity-
    like quantity scaled by ``max_depth``; large = near). Metric depth is
    recovered as ``1 / depth_inv`` up to an unknown global scale, which
    :func:`align_point_clouds` removes via ``object_width_mm``.
    """
    d = np.asarray(depth_inv, dtype=float)
    if d.ndim != 2:
        raise ValueError(f"depth map must be 2D, got shape {d.shape}")
    h, w = d.shape
    z = 1.0 / np.maximum(d, 1e-6)
    ys, xs = np.mgrid[0:h, 0:w]
    x = (xs - camera.cx) / camera.fx * z
    y = (ys - camera.cy) / camera.fy * z
    return np.stack([x, y, z], axis=-1)


# --------------------------------------------------------------------------
# background plane + alignment / scaling
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class PlaneFit:
    """A plane ``normal . p + offset = 0`` with inlier diagnostics."""

    normal: np.ndarray  # unit, pointing toward the camera side
    offset: float
    inlier_fraction: float
    residual_median: float


def _fit_plane(points: np.ndarray, rng: np.random.Generator,
               n_iter: int = 400, tol_factor: float = 3.0) -> PlaneFit:
    """Robust plane fit: RANSAC consensus + bounded least-squares refinement.

    Statistics are always reported against the *full* input set so a
    degenerate slice cannot masquerade as a good fit. Refinement is
    limited and keeps the largest consensus set, which avoids the
    runaway-shrinking failure mode of naive iterated trimming.
    """
    pts = np.asarray(points, dtype=float)
    if len(pts) < 3:
        raise ValueError("need at least 3 background points to fit a plane")
    scale = max(float(np.median(np.linalg.norm(pts, axis=1))), 1e-12)
    tol = max(0.01 * scale, 1e-9)
    best_inl: np.ndarray | None = None
    best_n: np.ndarray | None = None
    best_off = 0.0
    n_best = -1
    for _ in range(n_iter):
        idx = rng.choice(len(pts), size=3, replace=False)
        a, b, c = pts[idx]
        n = np.cross(b - a, c - a)
        nn = float(np.linalg.norm(n))
        if nn < 1e-12:
            continue
        n = n / nn
        off = -float(n @ a)
        inl = np.abs(pts @ n + off) < tol
        count = int(inl.sum())
        if count > n_best:
            n_best, best_inl, best_n, best_off = count, inl, n, off
    if best_inl is None or best_n is None:
        raise ValueError("plane RANSAC found no usable triple")

    def tls(subset: np.ndarray) -> tuple[np.ndarray, float]:
        centroid = subset.mean(axis=0)
        _, _, vt = np.linalg.svd(subset - centroid, full_matrices=False)
        normal = vt[-1]
        offset = -float(normal @ centroid)
        return normal, offset

    n, off = tls(pts[best_inl])
    # at most two bounded refinement passes; never let the set collapse
    inl = best_inl
    for _ in range(2):
        dist = np.abs(pts @ n + off)
        new_inl = dist < tol
        if int(new_inl.sum()) < max(6, int(0.1 * len(pts))) or int(new_inl.sum()) == int(inl.sum()):
            break
        inl = new_inl
        n, off = tls(pts[inl])

    # orient toward the camera at the origin
    centroid = pts.mean(axis=0)
    if float(n @ (-centroid)) < 0:
        n, off = -n, -off
    dist = pts @ n + off
    return PlaneFit(
        normal=n,
        offset=off,
        inlier_fraction=float(np.mean(np.abs(dist) < tol)),
        residual_median=float(np.median(np.abs(dist))),
    )


@dataclass(frozen=True)
class AlignedCloud:
    foreground_mm: np.ndarray  # (N, 3) in the relief frame, mm
    background_mm: np.ndarray
    plane: PlaneFit
    rotation: np.ndarray  # rows x', y', z' (pre-scale)
    origin: np.ndarray  # plane point used as origin (pre-scale)
    scale: float  # pre-scale units -> mm
    z_scale: float = 1.0  # extra Z-only factor (relief_depth_mm anchor)
    z_shift: float = 0.0  # subtracted from scaled z before z_scale (foreground reference)
    plane_source: str = "background"
    background_plane: PlaneFit | None = None
    # signed plane distance (pre-shift, width-anchored mm) below which
    # foreground points were trimmed as silhouette apron, or None
    apron_trim_mm: float | None = None

    def transform(self, points_camera: np.ndarray) -> np.ndarray:
        """Map camera-frame points into the relief frame (mm), any shape (..., 3)."""
        pts = np.asarray(points_camera, dtype=float)
        out = (pts - self.origin) @ self.rotation.T * self.scale
        out = out.copy()
        out[..., 2] = (out[..., 2] - self.z_shift) * self.z_scale
        return out


def align_point_clouds(
    foreground: np.ndarray,
    background: np.ndarray,
    *,
    object_width_mm: float,
    relief_depth_mm: float | None = None,
    up_hint: np.ndarray | tuple[float, float, float] = (0.0, -1.0, 0.0),
    reference: str = "auto",
    min_plane_inliers: float = 0.6,
    apron_trim_sigma: float | None = 8.0,
    rng_seed: int = 0,
) -> AlignedCloud:
    """Put the relief on the XY plane at ``z = 0`` and scale to millimetres.

    ``object_width_mm`` anchors X/Y.  Monocular *relative* depth does not
    fix the depth/width ratio, so ``relief_depth_mm`` (the object's real
    relief thickness, e.g. measured with calipers) rescales Z so the
    robust (p99.5-p0.5) height range of the kept foreground matches it;
    leave ``None`` to keep the model's arbitrary ratio.  ``up_hint`` fixes
    the yaw to the image up direction (the default suits camera-frame
    clouds where +Y points down the image).

    ``reference`` selects the base plane:

    * ``"background"`` — the table/wall plane (the original design).
    * ``"foreground"`` — the object's dominant front face; the carving is
      then measured about that face, which is what a relief actually is.
    * ``"auto"`` (default) — background when its fit is trustworthy
      (``inlier_fraction >= min_plane_inliers``), else foreground.  Depth
      models can invent gradients on non-planar backdrops, which would
      otherwise tilt the whole reconstruction.

    With a foreground reference, points far *behind* the front-face plane
    are trimmed (``apron_trim_sigma`` × the inlier residual MAD, capped at
    35 % of ``object_width_mm``): depth models smear depth across the
    silhouette and through holes, and those apron/table points otherwise
    occupy the whole relief height range and crush the real carving when
    ``relief_depth_mm`` anchors Z.  Pass ``None`` to disable the trim.
    """
    if object_width_mm <= 0:
        raise ValueError(f"object_width_mm must be positive, got {object_width_mm}")
    if reference not in {"auto", "background", "foreground"}:
        raise ValueError(f"reference must be auto/background/foreground, got {reference!r}")
    fg = np.asarray(foreground, dtype=float).reshape(-1, 3)
    bg = np.asarray(background, dtype=float).reshape(-1, 3)
    if len(fg) < 10 or len(bg) < 10:
        raise ValueError(f"need >=10 fg/bg points, got {len(fg)}/{len(bg)}")
    rng = np.random.default_rng(rng_seed)
    bg_plane = _fit_plane(bg, rng)
    if reference == "background":
        plane, plane_source = bg_plane, "background"
    elif reference == "foreground":
        plane, plane_source = _fit_plane(fg, np.random.default_rng(rng_seed + 1)), "foreground"
    else:
        if bg_plane.inlier_fraction >= min_plane_inliers:
            plane, plane_source = bg_plane, "background"
        else:
            plane, plane_source = _fit_plane(fg, np.random.default_rng(rng_seed + 1)), "foreground"
    rot = _rotation_from_z(plane.normal, up_hint=np.asarray(up_hint, dtype=float))
    # origin: the reference centroid projected onto its plane
    ref_pts = bg if plane_source == "background" else fg
    origin = ref_pts.mean(axis=0)
    origin = origin - plane.normal * float(origin @ plane.normal + plane.offset)

    def transform(pts: np.ndarray) -> np.ndarray:
        return (pts - origin) @ rot.T

    fg_t, bg_t = transform(fg), transform(bg)
    width_axis0 = float(fg_t[:, 0].max() - fg_t[:, 0].min())
    if width_axis0 <= 0:
        raise ValueError("foreground has zero extent along X after alignment")
    scale = object_width_mm / width_axis0
    fg_mm = fg_t * scale
    bg_mm = bg_t * scale
    z_shift = 0.0
    apron_trim_mm: float | None = None
    if plane_source == "foreground":
        # Trim silhouette-apron / through-hole table points far behind the
        # front-face plane (z here is the signed plane distance, mm).
        if apron_trim_sigma is not None:
            dist = fg_mm[:, 2]
            tol_mm = 0.01 * float(np.median(np.linalg.norm(fg, axis=1))) * scale
            inl = np.abs(dist) <= max(tol_mm, 1e-9)
            if int(inl.sum()) >= 10:
                sigma = 1.4826 * float(
                    np.median(np.abs(dist[inl] - np.median(dist[inl])))
                )
            else:
                sigma = tol_mm
            thr = max(float(apron_trim_sigma) * sigma, 2.5 * tol_mm)
            thr = min(thr, 0.35 * float(object_width_mm))
            apron_trim_mm = -float(thr)
            kept = dist >= apron_trim_mm
            if int(kept.sum()) >= 10:
                fg_mm = fg_mm[kept]
        # measure carving above the lowest part of the front face so the
        # whole relief sits above the base plane
        z_shift = float(np.percentile(fg_mm[:, 2], 0.5))
        fg_mm = fg_mm.copy()
        bg_mm = bg_mm.copy()
        fg_mm[:, 2] -= z_shift
        bg_mm[:, 2] -= z_shift
    z_scale = 1.0
    if relief_depth_mm is not None:
        if relief_depth_mm <= 0:
            raise ValueError(f"relief_depth_mm must be positive, got {relief_depth_mm}")
        reference_height = float(
            np.percentile(fg_mm[:, 2], 99.5) - np.percentile(fg_mm[:, 2], 0.5)
        )
        if reference_height > 1e-9:
            z_scale = relief_depth_mm / reference_height
            fg_mm = fg_mm.copy()
            bg_mm = bg_mm.copy()
            fg_mm[:, 2] *= z_scale
            bg_mm[:, 2] *= z_scale
    return AlignedCloud(
        foreground_mm=fg_mm,
        background_mm=bg_mm,
        plane=plane,
        rotation=rot,
        origin=origin,
        scale=scale,
        z_scale=z_scale,
        z_shift=z_shift,
        plane_source=plane_source,
        background_plane=bg_plane,
        apron_trim_mm=apron_trim_mm,
    )


# --------------------------------------------------------------------------
# triangle mesh container
# --------------------------------------------------------------------------

@dataclass
class Mesh:
    """A simple triangle mesh: ``vertices`` (N,3), ``faces`` (M,3) indices."""

    vertices: np.ndarray
    faces: np.ndarray
    vertex_normals: np.ndarray | None = None

    def __post_init__(self) -> None:
        self.vertices = np.asarray(self.vertices, dtype=float).reshape(-1, 3)
        self.faces = np.asarray(self.faces, dtype=int).reshape(-1, 3)
        if self.vertex_normals is None:
            self.vertex_normals = self._compute_normals()

    @property
    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        return self.vertices.min(axis=0), self.vertices.max(axis=0)

    @property
    def volume(self) -> float:
        """Signed enclosed volume (divergence theorem; watertight meshes)."""
        a = self.vertices[self.faces[:, 0]]
        b = self.vertices[self.faces[:, 1]]
        c = self.vertices[self.faces[:, 2]]
        return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)

    def _compute_normals(self) -> np.ndarray:
        a = self.vertices[self.faces[:, 0]]
        b = self.vertices[self.faces[:, 1]]
        c = self.vertices[self.faces[:, 2]]
        fn = np.cross(b - a, c - a)
        vn = np.zeros_like(self.vertices)
        np.add.at(vn, self.faces[:, 0], fn)
        np.add.at(vn, self.faces[:, 1], fn)
        np.add.at(vn, self.faces[:, 2], fn)
        ln = np.linalg.norm(vn, axis=1, keepdims=True)
        ln[ln == 0] = 1.0
        return vn / ln

    def to_trimesh(self):
        """Optional trimesh view (raises ImportError without trimesh)."""
        import trimesh  # local import: optional dependency

        return trimesh.Trimesh(vertices=self.vertices, faces=self.faces, process=False)


# --------------------------------------------------------------------------
# Screened Poisson mesh (Open3D) — faceted route
# --------------------------------------------------------------------------

def poisson_mesh(
    points_mm: np.ndarray,
    *,
    depth: int = 10,
    scale: float = 1.1,
    knn: int = 30,
    point_weight: float = 4.0,
    extra_points_mm: np.ndarray | None = None,
    extra_normals: np.ndarray | None = None,
    crop: bool = True,
) -> Mesh:
    """Screened Poisson reconstruction of an oriented relief point cloud.

    Real points get kNN-estimated normals oriented toward +Z (the
    relief frame's outward direction) after statistical outlier
    removal.  Optional ``extra_points_mm``/``extra_normals`` synthetic
    closure points (flat bottom, silhouette skirt, hole walls) are
    appended with their given normals so the implicit surface closes
    into a watertight plate instead of a floating top sheet.  Open3D's
    solver is Kazhdan's screened Poisson (C++); ``point_weight`` is the
    screening weight (higher = surface passes closer through points).
    ``depth`` is the octree depth: leaf ≈ bbox-diagonal / 2**depth.
    The mesh is cropped to the combined input bounding box.
    """
    try:
        import open3d as o3d
    except ImportError as exc:  # pragma: no cover - exercised via skipif
        raise ImportError(
            "poisson_mesh needs Open3D (the .[relief] extra), e.g. "
            "`uv sync --extra relief`"
        ) from exc
    pts = np.asarray(points_mm, dtype=float).reshape(-1, 3)
    if len(pts) < 50:
        raise ValueError(f"poisson_mesh needs >=50 points, got {len(pts)}")
    if (extra_points_mm is None) != (extra_normals is None):
        raise ValueError("extra_points_mm and extra_normals must be given together")
    pcd = o3d.geometry.PointCloud()
    pcd.points = o3d.utility.Vector3dVector(pts)
    # drop isolated speckle outliers (single-pixel depth glitches would
    # otherwise dimple the Poisson surface); keep the original cloud if
    # filtering would remove too much
    try:
        filtered = pcd.remove_statistical_outlier(nb_neighbors=20, std_ratio=2.5)[0]
        if len(filtered.points) >= max(50, int(0.8 * len(pts))):
            pcd = filtered
    except Exception:
        pass
    pcd.estimate_normals(
        search_param=o3d.geometry.KDTreeSearchParamKNN(knn=int(knn))
    )
    pcd.orient_normals_to_align_with_direction(np.array([0.0, 0.0, 1.0]))
    all_pts = np.asarray(pcd.points)
    if extra_points_mm is not None:
        extras = np.asarray(extra_points_mm, dtype=float).reshape(-1, 3)
        extra_n = np.asarray(extra_normals, dtype=float).reshape(-1, 3)
        if len(extras) != len(extra_n):
            raise ValueError("extra_points_mm / extra_normals length mismatch")
        all_pts = np.vstack([all_pts, extras])
        combined = o3d.geometry.PointCloud()
        combined.points = o3d.utility.Vector3dVector(all_pts)
        combined.normals = o3d.utility.Vector3dVector(
            np.vstack([np.asarray(pcd.normals), extra_n])
        )
        pcd = combined
    mesh, _densities = o3d.geometry.TriangleMesh.create_from_point_cloud_poisson(
        pcd,
        depth=int(depth),
        scale=float(scale),
        linear_fit=False,
        point_weight=float(point_weight),
    )
    if crop:
        lo = all_pts.min(axis=0)
        hi = all_pts.max(axis=0)
        margin = max(2.0, 0.02 * float(np.linalg.norm(hi - lo)))
        bbox = o3d.geometry.AxisAlignedBoundingBox(
            (lo - margin).tolist(), (hi + margin).tolist()
        )
        mesh = mesh.crop(bbox)
    return Mesh(
        vertices=np.asarray(mesh.vertices),
        faces=np.asarray(mesh.triangles),
    )


# --------------------------------------------------------------------------
# mask-hole detection (keyhole / screw holes) in the cleaned depth image
# --------------------------------------------------------------------------

def _build_face_field(mapped: np.ndarray, fg_raw: np.ndarray, z_img: np.ndarray, height: float):
    """Smooth image->aligned-XY interpolators from face-depth pixels only.

    Returns ``(linear, nearest)`` interpolators over image coordinates
    (col, row) -> aligned XY, or ``(None, None)`` if too few face pixels.
    Interpolating through the hole/outline region from surrounding face
    pixels avoids the ray-displacement distortion of transition pixels'
    own aligned XY.
    """
    face_core = fg_raw & (z_img > 0.5 * height)
    if int(face_core.sum()) < 50:
        return None, None
    from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator

    fr, fc = np.where(face_core)
    img_pts = np.column_stack([fc, fr]).astype(float)
    img_vals = mapped[face_core][:, :2]
    return (
        LinearNDInterpolator(img_pts, img_vals),
        NearestNDInterpolator(img_pts, img_vals),
    )


def _map_contour_corners(contour, interp, mapped, good_mask):
    """Map traced lattice corners (row, col) to aligned XY.

    Uses the face-field interpolators when available (corner (i, j) is
    at continuous image coords (j-0.5, i-0.5)); falls back to rim-corner
    means of adjacent good pixels.
    """
    lin, near = interp
    rows = np.array([c[0] for c in contour])
    cols = np.array([c[1] for c in contour])
    if lin is not None:
        q = np.column_stack([cols - 0.5, rows - 0.5]).astype(float)
        poly = np.asarray(lin(q), dtype=float)
        bad_q = ~np.isfinite(poly).all(axis=1)
        if bad_q.any():
            poly[bad_q] = near(q[bad_q])
        return poly
    corners = _rim_corner_xy(mapped[:, :, :2], good_mask)
    return corners[rows, cols]


def _points_in_polygon(points_xy: np.ndarray, polygon_xy: np.ndarray) -> np.ndarray:
    """Ray-casting point-in-polygon test (vectorized over points)."""
    pts = np.asarray(points_xy, dtype=float).reshape(-1, 2)
    poly = np.asarray(polygon_xy, dtype=float).reshape(-1, 2)
    x, y = pts[:, 0], pts[:, 1]
    inside = np.zeros(len(pts), dtype=bool)
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        crosses = (y1 > y) != (y2 > y)
        if not crosses.any():
            continue
        xinters = np.divide(
            (x2 - x1) * (y - y1), (y2 - y1), out=np.full_like(y, np.inf), where=(y2 != y1)
        ) + x1
        inside ^= crosses & (x < xinters)
    return inside


def _resample_polygon(polygon_xy: np.ndarray, step_mm: float):
    """Resample a closed polygon at arc-length steps; returns (points, unit tangents)."""
    poly = np.asarray(polygon_xy, dtype=float).reshape(-1, 2)
    if len(poly) < 3:
        raise ValueError("polygon needs >=3 points")
    seg = np.roll(poly, -1, axis=0) - poly
    seg_len = np.linalg.norm(seg, axis=1)
    total = float(seg_len.sum())
    if total <= 0:
        raise ValueError("degenerate polygon")
    n_target = max(3, int(round(total / float(step_mm))))
    s_targets = np.linspace(0.0, total, n_target, endpoint=False)
    cum = np.concatenate([[0.0], np.cumsum(seg_len)])
    edge_idx = np.clip(np.searchsorted(cum, s_targets, side="right") - 1, 0, len(poly) - 1)
    frac = np.where(
        seg_len[edge_idx] > 0,
        (s_targets - cum[edge_idx]) / np.maximum(seg_len[edge_idx], 1e-300),
        0.0,
    )
    pts = poly[edge_idx] + seg[edge_idx] * frac[:, None]
    tang = seg[edge_idx] / np.maximum(seg_len[edge_idx], 1e-300)[:, None]
    return pts, tang


def _mesh_watertight(mesh: Mesh) -> bool:
    """True if every undirected edge is shared by exactly two faces."""
    faces = np.asarray(mesh.faces)
    if len(faces) == 0:
        return False
    edges = np.vstack([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    edges = np.sort(edges, axis=1)
    _uniq, counts = np.unique(edges, axis=0, return_counts=True)
    return bool(np.all(counts == 2))


def _trace_boundary(component: np.ndarray) -> list[tuple[int, int]]:
    """Ordered boundary corners of a binary component (crack following).

    Walks the lattice edges between foreground and background cells,
    keeping foreground on the right and preferring right turns, from
    the north-west corner of the topmost-leftmost foreground pixel.
    Returns (row, col) corner coordinates ((0..H, 0..W) lattice) in
    traversal order, without repeating the start corner.  The polygon
    through these corners has the component's pixel area (up to pinch
    points where the component touches itself diagonally).
    """
    rows = np.where(component.any(axis=1))[0]
    if len(rows) == 0:
        return []
    r0 = int(rows[0])
    c0 = int(np.where(component[r0])[0][0])
    h, w = component.shape

    def fg(r: int, c: int) -> bool:
        return 0 <= r < h and 0 <= c < w and bool(component[r, c])

    # directions clockwise in image coords (y down): E, S, W, N
    steps = [(0, 1), (1, 0), (0, -1), (-1, 0)]

    def right_cell(i: int, j: int, d: int) -> bool:
        # cell on the right of travel direction d from corner (i, j)
        return {
            0: fg(i, j),        # E: south-east cell
            1: fg(i, j - 1),    # S: south-west cell
            2: fg(i - 1, j - 1),  # W: north-west cell
            3: fg(i - 1, j),    # N: north-east cell
        }[d]

    def left_cell(i: int, j: int, d: int) -> bool:
        return {
            0: fg(i - 1, j),    # E: north-east cell
            1: fg(i, j),        # S: south-east cell
            2: fg(i, j - 1),    # W: south-west cell
            3: fg(i - 1, j - 1),  # N: north-west cell
        }[d]

    contour: list[tuple[int, int]] = []
    i, j, d = r0, c0, 0  # start corner, heading east along the top edge
    max_steps = 8 * int(component.sum()) + 16
    for _ in range(max_steps):
        contour.append((i, j))
        # try right, straight, left, back (relative turns, clockwise)
        nd = None
        for turn in (1, 0, 3, 2):
            cand = (d + turn) % 4
            if right_cell(i, j, cand) and not left_cell(i, j, cand):
                nd = cand
                break
        if nd is None:
            break
        d = nd
        i += steps[d][0]
        j += steps[d][1]
        if (i, j) == (r0, c0) and len(contour) > 2:
            break
    return contour


def _simplify_polygon(points: np.ndarray, tol_mm: float) -> np.ndarray:
    """Ramer–Douglas–Peucker simplification of a closed polygon (keeps closure)."""
    pts = np.asarray(points, dtype=float)
    if len(pts) < 4 or tol_mm <= 0:
        return pts
    keep = np.zeros(len(pts), dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        pa, pb = pts[a], pts[b]
        seg = pb - pa
        seg_len = float(np.linalg.norm(seg))
        mids = pts[a + 1 : b]
        if seg_len < 1e-12:
            dists = np.linalg.norm(mids - pa, axis=1)
        else:
            dists = np.abs(
                seg[0] * (mids[:, 1] - pa[1]) - seg[1] * (mids[:, 0] - pa[0])
            ) / seg_len
        j = int(np.argmax(dists))
        if dists[j] > tol_mm:
            keep[a + 1 + j] = True
            stack.append((a, a + 1 + j))
            stack.append((a + 1 + j, b))
    out = pts[keep]
    return out if len(out) >= 3 else pts


def _polygon_area(points_xy: np.ndarray) -> float:
    x, y = points_xy[:, 0], points_xy[:, 1]
    return float(abs(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y)) / 2.0)


def _polygon_self_intersects(points_xy: np.ndarray) -> bool:
    """True if any non-adjacent polygon edges properly intersect (O(n²))."""
    pts = np.asarray(points_xy, dtype=float)
    n = len(pts)
    if n < 4:
        return False

    def orient(a, b, c) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c, d = pts[j], pts[(j + 1) % n]
            o1, o2 = orient(a, b, c), orient(a, b, d)
            o3, o4 = orient(c, d, a), orient(c, d, b)
            if o1 == 0 or o2 == 0 or o3 == 0 or o4 == 0:
                continue
            if (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0):
                return True
    return False


def _corner_xy(pixel_xy: np.ndarray) -> np.ndarray:
    """Lattice-corner coordinates from per-pixel centre coordinates.

    ``pixel_xy`` is (H, W, 2); returns (H+1, W+1, 2) where corner (i, j)
    is the mean of the (up to) four surrounding pixel centres.
    """
    padded = np.pad(pixel_xy, ((1, 1), (1, 1), (0, 0)), mode="edge")
    return (
        padded[:-1, :-1] + padded[:-1, 1:] + padded[1:, :-1] + padded[1:, 1:]
    ) * 0.25


def _rim_corner_xy(pixel_xy: np.ndarray, good: np.ndarray) -> np.ndarray:
    """Lattice corners from the *good* (face) pixels adjacent to each corner.

    Hole-boundary corners get the mean aligned XY of adjacent good fg
    pixels.  Using the bad (table-through-hole) pixels instead would
    distort the polygon grotesquely: those points sit far behind the
    front plane along the camera ray, so their aligned XY is displaced
    by tens of mm from the rim.
    """
    h, w = good.shape
    padded_xy = np.pad(pixel_xy, ((1, 1), (1, 1), (0, 0)), mode="edge")
    padded_g = np.pad(good, ((1, 1), (1, 1)), mode="constant")
    sums = np.zeros((h + 1, w + 1, 2))
    counts = np.zeros((h + 1, w + 1, 1))
    for di in (0, 1):
        for dj in (0, 1):
            g = padded_g[di : di + h + 1, dj : dj + w + 1].astype(float)
            sums += padded_xy[di : di + h + 1, dj : dj + w + 1] * g[:, :, None]
            counts += g[:, :, None]
    fallback = _corner_xy(pixel_xy)
    return np.where(counts > 0, sums / np.maximum(counts, 1.0), fallback)


# --------------------------------------------------------------------------
# debug instrumentation (per-stage images + numeric report)
# --------------------------------------------------------------------------

def _robust_norm(values, lo_pct: float = 1.0, hi_pct: float = 99.0):
    v = np.asarray(values, dtype=float)
    finite = v[np.isfinite(v)]
    if finite.size == 0:
        return np.zeros_like(v), 0.0, 1.0
    lo, hi = np.percentile(finite, [lo_pct, hi_pct])
    if not np.isfinite(lo) or not np.isfinite(hi) or hi - lo < 1e-12:
        hi = lo + 1e-12
    return (v - lo) / (hi - lo), float(lo), float(hi)


def _colorise(norm, cmap: str = "gray"):
    """Map ``norm`` in [0, 1] to an RGB uint8 image."""
    n = np.clip(np.nan_to_num(norm), 0.0, 1.0)
    if cmap == "gray":
        g = (n * 255.0).astype(np.uint8)
        return np.stack([g, g, g], axis=-1)
    if cmap == "height":  # dark blue (low) -> teal -> yellow -> red (high)
        stops = np.array(
            [[15, 25, 70], [0, 110, 140], [30, 190, 130], [245, 210, 60], [220, 70, 40]],
            dtype=float,
        )
        xs = np.linspace(0.0, 1.0, len(stops))
        out = np.empty(n.shape + (3,), dtype=np.uint8)
        for ch in range(3):
            out[..., ch] = np.interp(n, xs, stops[:, ch]).astype(np.uint8)
        return out
    raise ValueError(f"unknown cmap {cmap!r}")


def _hillshade(z, mask=None):
    gy, gx = np.gradient(np.nan_to_num(z))
    slope = np.arctan(np.hypot(gx, gy))
    az, alt = np.deg2rad(315.0), np.deg2rad(45.0)
    aspect = np.arctan2(-gy, gx)
    shade = np.cos(alt) * np.cos(slope) + np.sin(alt) * np.sin(slope) * np.cos(az - aspect)
    shade = np.clip(shade, 0.0, 1.0)
    if mask is not None:
        shade = np.where(mask, shade, 0.0)
    return shade


class DebugSink:
    """Writes per-stage PNGs and a ``report.txt`` for pipeline diagnosis."""

    def __init__(self, directory, *, width: int = 640):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.width = int(width)
        self.lines = []
        self._n = 0

    # ---- reporting -------------------------------------------------------
    def log(self, message: str) -> None:
        self.lines.append(message)
        print(message)

    def write_report(self):
        out = self.dir / "report.txt"
        out.write_text("\n".join(self.lines) + "\n", encoding="utf-8")
        return out

    # ---- saving ----------------------------------------------------------
    def _save(self, name: str, rgb):
        self._n += 1
        img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), mode="RGB")
        if img.width > self.width:
            scale = self.width / img.width
            img = img.resize(
                (self.width, max(1, int(img.height * scale))), Image.Resampling.BILINEAR
            )
        path = self.dir / f"{self._n:02d}_{name}.png"
        img.save(path, format="PNG")
        return path

    def scalar(self, name: str, values, *, cmap: str = "gray",
               mask=None, lo_pct: float = 1.0, hi_pct: float = 99.0) -> None:
        norm, lo, hi = _robust_norm(values, lo_pct, hi_pct)
        rgb = _colorise(norm, cmap)
        if mask is not None:
            m = ~np.asarray(mask, dtype=bool)
            rgb[m] = rgb[m] // 6
        self._save(name, rgb)
        self.log(f"[img] {name}: range p{lo_pct:g}..p{hi_pct:g} = {lo:.4g}..{hi:.4g}")

    def boolean(self, name: str, mask) -> None:
        m = np.asarray(mask, dtype=bool)
        rgb = np.zeros(m.shape + (3,), dtype=np.uint8)
        rgb[m] = (90, 220, 130)
        self._save(name, rgb)
        self.log(f"[img] {name}: {int(m.sum())}/{m.size} true ({100.0 * m.mean():.1f}%)")

    def overlay(self, name: str, image, mask, color=(255, 70, 70)) -> None:
        rgb = np.asarray(image, dtype=float).copy()
        if rgb.ndim == 2:
            rgb = np.stack([rgb] * 3, axis=-1)
        if rgb.max() <= 1.0001:
            rgb *= 255.0
        m = np.asarray(mask, dtype=bool)
        rgb[m] = 0.45 * rgb[m] + 0.55 * np.asarray(color, dtype=float)
        self._save(name, rgb)
        self.log(f"[img] {name}: mask overlay")

    # ---- point clouds ----------------------------------------------------
    def points(self, name: str, pts, *, color_axis: int = 2,
               axes=(0, 1), resolution: int = 512, cmap: str = "height",
               title: str = "") -> None:
        pts = np.asarray(pts, dtype=float).reshape(-1, 3)
        if len(pts) == 0:
            return
        ax, ay = axes
        u, v = pts[:, ax], pts[:, ay]
        res = int(min(max(resolution, 128), 1024))
        u_min, u_max = float(u.min()), float(u.max())
        v_min, v_max = float(v.min()), float(v.max())
        dup = max(u_max - u_min, 1e-9)
        dvp = max(v_max - v_min, 1e-9)
        cols = np.clip(((u - u_min) / dup * (res - 1)).round().astype(int), 0, res - 1)
        rows = np.clip(((v - v_min) / dvp * (res - 1)).round().astype(int), 0, res - 1)
        order = np.argsort(pts[:, color_axis])
        grid = np.full((res, res), np.nan)
        grid[rows[order], cols[order]] = pts[order, color_axis]
        norm_vals, lo, hi = _robust_norm(grid[np.isfinite(grid)], 1.0, 99.0)
        filled = np.clip(np.nan_to_num((grid - lo) / max(hi - lo, 1e-12)), 0.0, 1.0)
        rgb = _colorise(filled, cmap)
        rgb[~np.isfinite(grid)] = (18, 18, 22)
        self._save(name, rgb)
        label = title or f"axes {ax},{ay} vs {color_axis}"
        self.log(
            f"[img] {name}: {len(pts)} pts, {label} "
            f"colour axis p1..p99 = {lo:.4g}..{hi:.4g}"
        )

    # ---- meshes ----------------------------------------------------------
    def mesh(self, name: str, mesh, *, resolution: int = 512) -> None:
        from scipy.ndimage import distance_transform_edt

        verts = mesh.vertices
        res = int(min(max(resolution, 128), 1024))
        u, v = verts[:, 0], verts[:, 1]
        u_min, u_max = float(u.min()), float(u.max())
        v_min, v_max = float(v.min()), float(v.max())
        cols = np.clip(((u - u_min) / max(u_max - u_min, 1e-9) * (res - 1)).round().astype(int), 0, res - 1)
        rows = np.clip(((v - v_min) / max(v_max - v_min, 1e-9) * (res - 1)).round().astype(int), 0, res - 1)
        z = np.full((res, res), -np.inf)
        np.maximum.at(z, (rows, cols), verts[:, 2])
        filled = np.isfinite(z)
        _, (ri, ci) = distance_transform_edt(~filled, return_indices=True)
        zz = np.where(filled, z, 0.0)[ri, ci]
        _, lo, hi = _robust_norm(zz[filled], 1.0, 99.0)
        norm = np.clip((zz - lo) / max(hi - lo, 1e-12), 0.0, 1.0)
        shade = _hillshade(norm * 0.9 + 0.1)
        rgb = (0.55 * _colorise(shade, "gray") + 0.45 * _colorise(np.clip(norm, 0, 1), "height")).astype(np.uint8)
        self._save(name, rgb)
        self.log(
            f"[img] {name}: mesh {len(mesh.vertices)} verts / {len(mesh.faces)} faces, "
            f"z p1..p99 = {lo:.4g}..{hi:.4g}, volume = {mesh.volume:.4g}"
        )

    def histogram(self, name: str, values, *, bins: int = 120,
                  lo=None, hi=None) -> None:
        v = np.asarray(values, dtype=float)
        v = v[np.isfinite(v)]
        if v.size == 0:
            return
        lo = float(np.percentile(v, 0.5)) if lo is None else lo
        hi = float(np.percentile(v, 99.5)) if hi is None else hi
        counts, _edges = np.histogram(np.clip(v, lo, hi), bins=bins)
        h, w = 240, 480
        img = np.full((h, w, 3), 18, dtype=np.uint8)
        counts_n = counts / max(counts.max(), 1)
        for i, c in enumerate(counts_n):
            x0 = int(i / bins * (w - 1))
            x1 = max(x0 + 1, int((i + 1) / bins * (w - 1)))
            top = int(h - 20 - c * (h - 40))
            img[top:h - 20, x0:x1] = (150, 200, 240)
        self._save(name, img)
        self.log(
            f"[img] {name}: hist {lo:.4g}..{hi:.4g} median={np.median(v):.4g} "
            f"p1={np.percentile(v, 1):.4g} p99={np.percentile(v, 99):.4g}"
        )

    # ---- 3D shapes -------------------------------------------------------
    def shape(self, name: str, shape, *, azimuth: float = 45.0,
              elevation: float = 35.264, width=None, deflection: float = 0.6) -> None:
        from .render import render_isometric

        self._n += 1
        path = self.dir / f"{self._n:02d}_{name}.png"
        try:
            render_isometric(
                shape, path, width=int(width or self.width), force=True,
                azimuth=azimuth, elevation=elevation, deflection=deflection,
            )
            self.log(f"[img] {name}: 3D render of {type(shape).__name__}")
        except Exception as exc:  # rendering is best-effort
            self.log(f"[img] {name}: 3D render failed: {exc!r}")


# --------------------------------------------------------------------------
# ONNX front-end (depth + foreground mask), CPU-only
# --------------------------------------------------------------------------

_DEPTH_REPO = "onnx-community/depth-anything-v2-small"
_SEG_REPO_FILE = "u2netp.onnx"  # rembg's lightweight U2Net (4.6 MB)
_MODEL_CACHE = Path.home() / ".cache" / "gridfinity-relief"


def _download(url: str, dest: Path) -> Path:
    import urllib.request

    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    tmp = dest.with_suffix(dest.suffix + ".part")
    urllib.request.urlretrieve(url, tmp)
    tmp.replace(dest)
    return dest


def _ort_session(path: Path):
    import onnxruntime as ort  # local import: optional dependency

    so = ort.SessionOptions()
    so.intra_op_num_threads = max(1, min(8, (os.cpu_count() or 4)))
    return ort.InferenceSession(str(path), sess_options=so, providers=["CPUExecutionProvider"])


def _ensure_depth_model(model: str) -> Path:
    name = {"small": "model_quantized.onnx", "base": "model_quantized.onnx"}
    if model not in name:
        raise ValueError(f"depth model must be one of {sorted(name)}, got {model!r}")
    repo = _DEPTH_REPO if model == "small" else "onnx-community/depth-anything-v2-base"
    fname = name[model]
    return _download(
        f"https://huggingface.co/{repo}/resolve/main/onnx/{fname}",
        _MODEL_CACHE / f"dav2-{model}.onnx",
    )


def _ensure_seg_model() -> Path:
    return _download(
        f"https://github.com/danielgatis/rembg/releases/download/v0.0.0/{_SEG_REPO_FILE}",
        _MODEL_CACHE / _SEG_REPO_FILE,
    )


_IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def _normalise(rgb_float: np.ndarray) -> np.ndarray:
    x = (rgb_float.astype(np.float32) - _IMAGENET_MEAN) / _IMAGENET_STD
    return np.ascontiguousarray(x.transpose(2, 0, 1)[None], dtype=np.float32)


def _depth_preprocess(pil_rgb, size: int = 518) -> np.ndarray:
    w, h = pil_rgb.size
    s = size / max(w, h)
    nw = max(14, int(round(w * s / 14.0)) * 14)
    nh = max(14, int(round(h * s / 14.0)) * 14)
    resized = pil_rgb.resize((nw, nh), Image.BILINEAR)
    arr = np.asarray(resized).astype(np.float32) / 255.0
    return _normalise(arr)


def estimate_depth(
    images: Sequence[str | Path],
    *,
    model: str = "small",
    process_size: int = 518,
) -> list[np.ndarray]:
    """Inverse-depth maps (CPU ONNX) for all images in one session run.

    Returns one ``(H_i, W_i)`` float array per input image, at native
    resolution. Feed each through :func:`backproject`.
    """
    from PIL import Image

    if not images:
        raise ValueError("estimate_depth needs at least one image")
    session = _ort_session(_ensure_depth_model(model))
    inp = session.get_inputs()[0].name
    out_parts: list[np.ndarray] = []
    for path in images:
        pil = Image.open(path).convert("RGB")
        x = _depth_preprocess(pil, size=process_size)
        pred = session.run(None, {inp: x})[0][0].astype(np.float32)
        # resize back to native resolution (float mode)
        f_img = Image.fromarray(pred, mode="F").resize(pil.size, Image.BILINEAR)
        out_parts.append(np.asarray(f_img, dtype=float))
    return out_parts


def estimate_mask(
    images: Sequence[str | Path],
    *,
    threshold: float = 0.5,
) -> list[np.ndarray]:
    """Foreground probability maps in [0, 1] at native resolution (U2Net)."""
    from PIL import Image

    if not images:
        raise ValueError("estimate_mask needs at least one image")
    session = _ort_session(_ensure_seg_model())
    inp = session.get_inputs()[0].name
    masks: list[np.ndarray] = []
    for path in images:
        pil = Image.open(path).convert("RGB")
        small = pil.resize((320, 320), Image.BILINEAR)
        arr = np.asarray(small).astype(np.float32) / 255.0
        pred = session.run(None, {inp: _normalise(arr)})
        saliency = np.clip(pred[0][0, 0], 0.0, 1.0)
        m_img = Image.fromarray((saliency * 255).astype(np.uint8)).resize(
            pil.size, Image.BILINEAR
        )
        masks.append(np.asarray(m_img, dtype=float) / 255.0)
    return masks


# --------------------------------------------------------------------------
# end-to-end pipeline
# --------------------------------------------------------------------------

@dataclass
class ReliefResult:
    mesh: Mesh  # watertight faceted triangle mesh (primary output)
    aligned: AlignedCloud
    hole_polygons: list[np.ndarray]  # through-hole rim polygons (aligned XY)
    outline_polygon: np.ndarray | None  # silhouette outline (aligned XY)


def _load_rgb(path: str | Path):
    from PIL import Image

    return Image.open(path).convert("RGB")


def _remesh_isotropic(mesh: Mesh, target_edge_mm: float, iterations: int) -> Mesh:
    """Isotropic remesh to a target edge length (PyMeshLab).

    Uses MeshLab's explicit isotropic remeshing (split/collapse/swap +
    tangential smoothing + reprojection to the input surface, with a
    max-surface-distance guard so vertices cannot drift far from the
    Poisson surface).  Feature edges sharper than 30° are preserved.
    """
    try:
        import pymeshlab
    except ImportError as exc:  # pragma: no cover - exercised via skipif
        raise ImportError(
            "faceted remeshing needs PyMeshLab (the .[relief] extra), e.g. "
            "`uv sync --extra relief`"
        ) from exc
    verts = np.asarray(mesh.vertices, dtype=float)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    if len(faces) == 0:
        raise ValueError("cannot remesh an empty mesh")
    ms = pymeshlab.MeshSet()
    ms.add_mesh(pymeshlab.Mesh(verts, faces))
    ms.meshing_isotropic_explicit_remeshing(
        iterations=int(iterations),
        adaptive=False,
        targetlen=pymeshlab.PureValue(float(target_edge_mm)),
        featuredeg=30.0,
        checksurfdist=True,
        maxsurfdist=pymeshlab.PureValue(max(2.0 * float(target_edge_mm), 0.2)),
        splitflag=True,
        collapseflag=True,
        swapflag=True,
        smoothflag=True,
        reprojectflag=True,
    )
    m = ms.current_mesh()
    return Mesh(
        vertices=np.asarray(m.vertex_matrix(), dtype=float),
        faces=np.asarray(m.face_matrix(), dtype=np.int64),
    )


def _flatten_planar_patches(
    mesh: Mesh,
    *,
    angle_tol_deg: float = 20.0,
    plane_tol_mm: float = 0.12,
    min_area_mm2: float = 25.0,
    bottom_z: float | None = None,
) -> Mesh:
    """Snap planar regions of a mesh exactly onto their fitted planes.

    Face-connected patches are grown against a seed plane, refit by
    PCA, and accepted when their vertices lie within ``plane_tol_mm``
    (RMS) of the plane.  Interior vertices of accepted patches are
    projected onto the plane (patch-boundary vertices stay, preserving
    feature edges); a bottom patch near ``bottom_z`` is flattened onto
    the exact horizontal plane including its boundary.  This is the
    practical analogue of CGAL's ``remesh_planar_patches`` applied
    after isotropic remeshing.
    """
    verts = np.asarray(mesh.vertices, dtype=float)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    if len(faces) == 0:
        return mesh
    tri = verts[faces]
    fn_vec = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    fn_len = np.linalg.norm(fn_vec, axis=1)
    areas = 0.5 * fn_len
    fn = np.divide(fn_vec, fn_len[:, None], out=np.zeros_like(fn_vec), where=fn_len[:, None] > 0)
    centroids = tri.mean(axis=1)

    # face adjacency through shared edges
    edge_to_faces: dict[tuple[int, int], list[int]] = {}
    for fi, f in enumerate(faces):
        for a, b in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
            key = (int(a), int(b)) if a < b else (int(b), int(a))
            edge_to_faces.setdefault(key, []).append(fi)
    neighbours: list[list[int]] = [[] for _ in range(len(faces))]
    for fl in edge_to_faces.values():
        if len(fl) == 2:
            neighbours[fl[0]].append(fl[1])
            neighbours[fl[1]].append(fl[0])
    # vertex -> incident faces
    vert_faces: list[list[int]] = [[] for _ in range(len(verts))]
    for fi, f in enumerate(faces):
        for v in f:
            vert_faces[int(v)].append(fi)

    cos_lim = float(np.cos(np.radians(angle_tol_deg)))
    grow_tol = max(4.0 * plane_tol_mm, 0.75)
    face_patch = np.full(len(faces), -1, dtype=int)
    patches: list[dict] = []
    visited = np.zeros(len(faces), dtype=bool)
    for seed in range(len(faces)):
        if visited[seed] or areas[seed] <= 0:
            continue
        n0 = fn[seed]
        c0 = centroids[seed]
        stack = [seed]
        visited[seed] = True
        members: list[int] = []
        while stack:
            f = stack.pop()
            members.append(f)
            for nb in neighbours[f]:
                if visited[nb] or areas[nb] <= 0:
                    continue
                if float(fn[nb] @ n0) < cos_lim:
                    continue
                if abs(float((centroids[nb] - c0) @ n0)) > grow_tol:
                    continue
                visited[nb] = True
                stack.append(nb)
        if not members:
            continue
        mv = np.unique(faces[members].ravel())
        pts_m = verts[mv]
        cent = pts_m.mean(axis=0)
        try:
            _u, _s, vt = np.linalg.svd(pts_m - cent, full_matrices=False)
        except np.linalg.LinAlgError:
            continue
        normal = vt[-1]
        if float(normal @ n0) < 0:
            normal = -normal
        resid = np.abs((pts_m - cent) @ normal)
        area = float(areas[members].sum())
        is_bottom = (
            bottom_z is not None
            and abs(float(normal[2])) > 0.9
            and abs(float(cent[2]) - float(bottom_z)) < 1.5
        )
        rms = float(np.sqrt(np.mean(resid**2))) if len(resid) else np.inf
        p95 = float(np.percentile(resid, 95)) if len(resid) else np.inf
        if area < min_area_mm2:
            continue
        if not is_bottom and (rms > plane_tol_mm or p95 > 3.0 * plane_tol_mm):
            continue
        pid = len(patches)
        patches.append(
            {"normal": normal, "centroid": cent, "is_bottom": bool(is_bottom), "verts": mv}
        )
        face_patch[members] = pid

    if not patches:
        return mesh
    new_verts = verts.copy()
    for pid, patch in enumerate(patches):
        normal = patch["normal"]
        cent = patch["centroid"]
        for v in patch["verts"]:
            if patch["is_bottom"]:
                new_verts[v, 2] = float(bottom_z)
                continue
            if all(face_patch[f] == pid for f in vert_faces[int(v)]):
                new_verts[v] = verts[v] - normal * float((verts[v] - cent) @ normal)
    return Mesh(vertices=new_verts, faces=faces)


def _fan_fill_loops(mesh: Mesh) -> Mesh:
    """Fan-fill boundary loops of a cropped Poisson mesh (topological closure).

    Cropping cuts the iso-surface where skirt tunnels cross the crop
    box, leaving open loops.  Each loop (walked along directed boundary
    edges, straightest-continuation at pinch vertices) is closed with a
    centroid fan whose orientation matches the boundary edges.  Fan
    geometry may stray outside the footprint - harmless because the
    outline-prism intersection afterwards discards everything outside
    the prism, and remeshing retriangulates the caps.
    """
    verts = np.asarray(mesh.vertices, dtype=float)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    directed = np.vstack([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    undirected = np.sort(directed, axis=1)
    uniq, counts = np.unique(undirected, axis=0, return_counts=True)
    boundary_keys = set(map(tuple, uniq[counts == 1].tolist()))
    if not boundary_keys:
        return mesh
    nxt: dict[int, list[int]] = {}
    for a, b in directed.tolist():
        if tuple(sorted((a, b))) in boundary_keys:
            nxt.setdefault(int(a), []).append(int(b))

    loops: list[np.ndarray] = []
    failed_starts: set[int] = set()
    while nxt:
        a0 = next((k for k in nxt if k not in failed_starts), None)
        if a0 is None:
            break
        loop: list[int] = []
        consumed: list[tuple[int, int]] = []
        cur = a0
        prev = -1
        closed = False
        while True:
            loop.append(cur)
            cands = nxt.get(cur)
            if not cands:
                break
            if len(cands) == 1 or prev < 0:
                nxt_v = cands[0]
            else:
                # straightest continuation at pinch vertices
                in_dir = verts[cur] - verts[prev]
                in_len = float(np.linalg.norm(in_dir)) or 1.0
                in_dir = in_dir / in_len
                best_i, best_dot = 0, -2.0
                for ci_, cand in enumerate(cands):
                    d = verts[cand] - verts[cur]
                    dn = float(np.linalg.norm(d)) or 1.0
                    dot = float(in_dir @ (d / dn))
                    if dot > best_dot:
                        best_dot, best_i = dot, ci_
                nxt_v = cands[best_i]
            cands.remove(nxt_v)
            if not cands:
                del nxt[cur]
            consumed.append((cur, nxt_v))
            prev, cur = cur, nxt_v
            if cur == a0:
                closed = True
                break
            if len(loop) > 1000000:
                break
        if closed and len(loop) >= 3:
            loops.append(np.array(loop, dtype=np.int64))
        elif closed:
            failed_starts.add(a0)
        else:
            # dead end: put edges back and blacklist this start vertex
            for a_, b_ in consumed:
                nxt.setdefault(a_, []).append(b_)
            failed_starts.add(a0)
    if not loops:
        return mesh
    new_verts = [verts]
    out_faces = [faces]
    ci = len(verts)
    for loop_arr in loops:
        cent = verts[loop_arr].mean(axis=0)
        new_verts.append(cent[None, :])
        idx = np.arange(len(loop_arr))
        fan = np.column_stack(
            [
                np.full(len(loop_arr), ci),
                loop_arr[(idx + 1) % len(loop_arr)],
                loop_arr[idx],
            ]
        )
        out_faces.append(fan)
        ci += 1
    return Mesh(vertices=np.vstack(new_verts), faces=np.vstack(out_faces))


def _close_mesh(mesh: Mesh) -> Mesh:
    """Repair + close boundary loops of a cropped/constructed mesh (PyMeshLab).

    Sequence: merge coincident vertices (crop duplicates), repair
    non-manifold edges/vertices (pinch splits), then close holes with
    advancing-front fill (self-intersection checking off: caps are
    trimmed by later steps and the checker rejects legitimate large
    fills).  Any residual tiny loops are fan-filled topologically.
    """
    try:
        import pymeshlab
    except ImportError as exc:  # pragma: no cover - exercised via skipif
        raise ImportError(
            "mesh closing needs PyMeshLab (the .[relief] extra), e.g. "
            "`uv sync --extra relief`"
        ) from exc
    if _mesh_watertight(mesh):
        return mesh
    ms = pymeshlab.MeshSet()
    ms.add_mesh(
        pymeshlab.Mesh(
            np.asarray(mesh.vertices, dtype=float),
            np.asarray(mesh.faces, dtype=np.int64),
        )
    )
    ms.meshing_merge_close_vertices(
        threshold=pymeshlab.pmeshlab.PercentageValue(0.01)
    )
    ms.meshing_repair_non_manifold_edges()
    ms.meshing_repair_non_manifold_vertices()
    ms.meshing_close_holes(maxholesize=1000000, selfintersection=False)
    m = ms.current_mesh()
    closed = Mesh(
        vertices=np.asarray(m.vertex_matrix(), dtype=float),
        faces=np.asarray(m.face_matrix(), dtype=np.int64),
    )
    if not _mesh_watertight(closed):
        ms.meshing_close_holes(maxholesize=1000000, selfintersection=False)
        m = ms.current_mesh()
        closed = Mesh(
            vertices=np.asarray(m.vertex_matrix(), dtype=float),
            faces=np.asarray(m.face_matrix(), dtype=np.int64),
        )
    if not _mesh_watertight(closed):
        closed = _fan_fill_loops(closed)
    return closed


def _repair_manifold_pymeshlab(mesh: Mesh) -> Mesh:
    """Split non-manifold vertices/edges (pinch points from stitching)."""
    try:
        import pymeshlab
    except ImportError as exc:  # pragma: no cover - exercised via skipif
        raise ImportError(
            "mesh repair needs PyMeshLab (the .[relief] extra), e.g. "
            "`uv sync --extra relief`"
        ) from exc
    ms = pymeshlab.MeshSet()
    ms.add_mesh(
        pymeshlab.Mesh(
            np.asarray(mesh.vertices, dtype=float),
            np.asarray(mesh.faces, dtype=np.int64),
        )
    )
    ms.meshing_repair_non_manifold_edges()
    ms.meshing_repair_non_manifold_vertices()
    m = ms.current_mesh()
    return Mesh(
        vertices=np.asarray(m.vertex_matrix(), dtype=float),
        faces=np.asarray(m.face_matrix(), dtype=np.int64),
    )


def faceted_relief_mesh(
    points_mm: np.ndarray,
    *,
    outline_polygon_mm: np.ndarray | None = None,
    hole_polygons_mm: Sequence[np.ndarray] = (),
    target_edge_mm: float = 0.35,
    base_thickness_mm: float = 2.0,
    planar_tol_mm: float = 0.12,
    planar_min_area_mm2: float = 25.0,
    remesh_iterations: int = 12,
) -> Mesh:
    """Watertight faceted relief mesh from a cleaned aligned point cloud.

    Constructive plate, no implicit field: constrained Delaunay
    triangulation (Triangle) of the real points with the outline and
    hole polygons as constrained segments gives the top sheet (real
    points keep their measured z; Steiner points are interpolated);
    the bottom sheet reuses the same triangulation at the flat base
    ``z_bottom`` (robust base minus ``base_thickness_mm``); vertical
    quad strips along the outline and hole boundaries close the sides.
    The stitched mesh is then isotropically remeshed to
    ``target_edge_mm`` (PyMeshLab) and planar patches are flattened
    (bottom snapped exactly to ``z_bottom``).  Manifold by
    construction; no curve fitting anywhere.
    """
    try:
        import triangle as _tri
    except ImportError as exc:  # pragma: no cover - exercised via skipif
        raise ImportError(
            "faceted meshing needs the `triangle` package (the .[relief] "
            "extra), e.g. `uv sync --extra relief`"
        ) from exc
    from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator
    from scipy.spatial import cKDTree

    pts = np.asarray(points_mm, dtype=float).reshape(-1, 3)
    if len(pts) < 50:
        raise ValueError(f"need >=50 points, got {len(pts)}")
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    z_ref = float(np.percentile(pts[:, 2], 0.5))
    z_bottom = z_ref - float(base_thickness_mm)

    def _repair_poly(poly):
        try:
            from shapely.geometry import Polygon as _SP

            sp = _SP(np.asarray(poly, dtype=float).reshape(-1, 2))
            if not sp.is_valid:
                sp = sp.buffer(0)
            if sp.geom_type == "MultiPolygon":
                sp = max(sp.geoms, key=lambda g: g.area)
            if sp.geom_type == "Polygon" and not sp.is_empty:
                return np.asarray(sp.exterior.coords, dtype=float)[:-1]
        except Exception:
            pass
        return np.asarray(poly, dtype=float).reshape(-1, 2)

    holes = [
        _repair_poly(poly)
        for poly in hole_polygons_mm
        if len(np.asarray(poly).reshape(-1, 2)) >= 3
    ]
    if outline_polygon_mm is None:
        outline = np.array(
            [[lo[0], lo[1]], [hi[0], lo[1]], [hi[0], hi[1]], [lo[0], hi[1]]],
            dtype=float,
        )
    else:
        outline = _repair_poly(outline_polygon_mm)

    # real points inside hole polygons are transition/table points: drop
    real = pts
    for poly in holes:
        if len(real):
            real = real[~_points_in_polygon(real[:, :2], poly)]
    if len(real) < 50:
        raise ValueError("hole polygons excluded almost all points")

    def _dedupe_consecutive(ring: np.ndarray) -> np.ndarray:
        if len(ring) < 2:
            return ring
        keep = [0]
        for i in range(1, len(ring)):
            if float(np.linalg.norm(ring[i] - ring[keep[-1]])) > 1e-9:
                keep.append(i)
        if len(keep) > 1 and float(np.linalg.norm(ring[keep[-1]] - ring[keep[0]])) <= 1e-9:
            keep.pop()
        return ring[keep]

    outline = _dedupe_consecutive(outline)
    holes = [_dedupe_consecutive(poly) for poly in holes]
    # drop real points coincident (within 1e-3 mm) with ring points or
    # each other: near-duplicate input points crash the Triangle C library
    ring_step = float(np.clip(2.5 * target_edge_mm, 0.8, 2.5))
    outline_rs, _ = _resample_polygon(outline, ring_step)
    hole_rs = [_resample_polygon(poly, ring_step)[0] for poly in holes]
    outline_rs = _dedupe_consecutive(outline_rs)
    hole_rs = [_dedupe_consecutive(r) for r in hole_rs]
    rings_all = np.vstack([outline_rs] + hole_rs) if hole_rs else outline_rs
    d_ring, _ = cKDTree(rings_all).query(real[:, :2])
    real = real[d_ring > 1e-3]
    # merge real-real near duplicates (keep first of each close cluster)
    pairs = cKDTree(real[:, :2]).query_pairs(r=1e-3)
    if pairs:
        parent = list(range(len(real)))

        def _find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for a, b in pairs:
            ra, rb = _find(a), _find(b)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
        keep_idx = np.array(sorted({ _find(i) for i in range(len(real)) }))
        real = real[keep_idx]
    if len(real) < 50:
        raise ValueError("point deduplication excluded almost all points")

    tree = cKDTree(real[:, :2])

    def ring_top_z(ring_xy):
        _d, idx = tree.query(ring_xy)
        return np.clip(real[idx, 2], z_bottom + 0.3, float(hi[2]))

    rings = [outline_rs] + hole_rs
    in_xy = np.vstack([real[:, :2]] + rings)
    in_z = np.concatenate([real[:, 2]] + [ring_top_z(r) for r in rings])
    segments: list[list[int]] = []
    off = len(real)
    for ring in rings:
        n = len(ring)
        segments.extend([[off + i, off + (i + 1) % n] for i in range(n)])
        off += n
    max_area = 0.433 * float(target_edge_mm) ** 2
    tri = _tri.triangulate(
        {"vertices": in_xy, "segments": np.asarray(segments, dtype=float)},
        f"pq28a{max_area:.6g}",
    )
    verts2d = np.asarray(tri["vertices"], dtype=float)
    tris_all = np.asarray(tri["triangles"], dtype=np.int64)
    # z for every triangulation vertex: input points known, Steiner interpolated
    z_all = np.empty(len(verts2d))
    z_all[: len(in_z)] = in_z
    if len(verts2d) > len(in_z):
        lin = LinearNDInterpolator(in_xy, in_z)
        near = NearestNDInterpolator(in_xy, in_z)
        z_extra = np.asarray(lin(verts2d[len(in_z) :]), dtype=float)
        bad = ~np.isfinite(z_extra)
        if bad.any():
            z_extra[bad] = near(verts2d[len(in_z) :][bad])
        z_all[len(in_z) :] = z_extra
    # keep triangles inside the outline and outside holes
    cents2d = verts2d[tris_all].mean(axis=1)
    keep = _points_in_polygon(cents2d, outline)
    for poly in holes:
        keep &= ~_points_in_polygon(cents2d, poly)
    tris = tris_all[keep]
    if len(tris) < 10:
        raise ValueError("constrained triangulation produced no usable top sheet")
    used, inverse = np.unique(tris.ravel(), return_inverse=True)
    tris = inverse.reshape(-1, 3)
    top_verts = np.column_stack([verts2d[used], z_all[used]])
    n_top = len(top_verts)

    # boundary loops of the top sheet from directed single-use edges;
    # angle-guided walk handles pinch vertices (multiple outgoing edges)
    directed = np.vstack([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    undirected = np.sort(directed, axis=1)
    uniq_e, counts_e = np.unique(undirected, axis=0, return_counts=True)
    bnd_keys = set(map(tuple, uniq_e[counts_e == 1].tolist()))
    nxt_map: dict[int, list[int]] = {}
    for a, b in directed.tolist():
        if tuple(sorted((a, b))) in bnd_keys:
            nxt_map.setdefault(int(a), []).append(int(b))
    loops: list[np.ndarray] = []
    failed_starts: set[int] = set()
    while nxt_map:
        a0 = next((k for k in nxt_map if k not in failed_starts), None)
        if a0 is None:
            break
        loop: list[int] = []
        consumed: list[tuple[int, int]] = []
        cur = a0
        prev = -1
        closed = False
        while True:
            loop.append(cur)
            cands = nxt_map.get(cur)
            if not cands:
                break
            if len(cands) == 1 or prev < 0:
                nxt_v = cands[0]
            else:
                in_dir = top_verts[cur] - top_verts[prev]
                in_len = float(np.linalg.norm(in_dir)) or 1.0
                in_dir = in_dir / in_len
                best_i, best_dot = 0, -2.0
                for ci_, cand in enumerate(cands):
                    d = top_verts[cand] - top_verts[cur]
                    dn = float(np.linalg.norm(d)) or 1.0
                    dot = float(in_dir @ (d / dn))
                    if dot > best_dot:
                        best_dot, best_i = dot, ci_
                nxt_v = cands[best_i]
            cands.remove(nxt_v)
            if not cands:
                del nxt_map[cur]
            consumed.append((cur, nxt_v))
            prev, cur = cur, nxt_v
            if cur == a0:
                closed = True
                break
            if len(loop) > 1000000:
                break
        if closed and len(loop) >= 3:
            loops.append(np.array(loop, dtype=np.int64))
        elif closed:
            failed_starts.add(a0)
        else:
            for a_, b_ in consumed:
                nxt_map.setdefault(a_, []).append(b_)
            failed_starts.add(a0)
    if not loops:
        raise ValueError("top sheet has no boundary loops (closed surface?)")

    def loop_signed_area(loop_idx):
        xy = top_verts[loop_idx][:, :2]
        return 0.5 * float(
            np.dot(xy[:, 0], np.roll(xy[:, 1], -1)) - np.dot(np.roll(xy[:, 0], -1), xy[:, 1])
        )

    # bottom sheet: same triangulation at z_bottom, reversed winding
    bottom_verts = top_verts.copy()
    bottom_verts[:, 2] = z_bottom
    wall_faces: list[np.ndarray] = []
    outline_centroid = outline.mean(axis=0)
    for loop_idx in loops:
        is_hole = loop_signed_area(loop_idx) < 0
        n = len(loop_idx)
        b_idx = loop_idx + n_top
        quad_a = np.column_stack(
            [loop_idx, np.roll(loop_idx, -1), np.roll(b_idx, -1)]
        )
        quad_b = np.column_stack(
            [loop_idx, np.roll(b_idx, -1), b_idx]
        )
        quads = np.vstack([quad_a, quad_b])
        # orient: outer walls point away from outline centroid,
        # hole walls point toward the hole centroid (into the void)
        qverts = np.vstack([top_verts, bottom_verts])
        tri_q = qverts[quads]
        fn_q = np.cross(tri_q[:, 1] - tri_q[:, 0], tri_q[:, 2] - tri_q[:, 0])
        mid = tri_q.mean(axis=1)
        if is_hole:
            # hole centroid: mean of loop xy is inside the hole for
            # star-shaped loops; use nearest hole polygon centroid
            desired = np.mean(top_verts[loop_idx][:, :2], axis=0) - mid[:, :2]
        else:
            desired = mid[:, :2] - outline_centroid[None, :]
        if float(np.einsum("ij,ij->i", fn_q[:, :2], desired).sum()) < 0:
            quads = quads[:, [0, 2, 1]]
        wall_faces.append(quads)
    verts_all = np.vstack([top_verts, bottom_verts])
    faces_all = np.vstack([tris, tris[:, [0, 2, 1]] + n_top] + wall_faces)
    mesh0 = Mesh(vertices=verts_all, faces=faces_all)
    if mesh0.volume < 0:
        mesh0 = Mesh(vertices=verts_all, faces=faces_all[:, [0, 2, 1]])
    # split any pinch vertices left by wall stitching (two boundary
    # loops touching at a point would share vertical wall edges);
    # remeshing a pinched mesh tears holes at the pinch, so repair first
    mesh0 = _repair_manifold_pymeshlab(mesh0)
    mesh1 = _remesh_isotropic(mesh0, float(target_edge_mm), int(remesh_iterations))
    mesh2 = _flatten_planar_patches(
        mesh1,
        plane_tol_mm=float(planar_tol_mm),
        min_area_mm2=float(planar_min_area_mm2),
        bottom_z=z_bottom,
    )
    if not _mesh_watertight(mesh2):
        mesh2 = _close_mesh(mesh2)
    verts = np.asarray(mesh2.vertices, dtype=float).copy()
    if np.any(verts[:, 2] < z_bottom):
        verts[:, 2] = np.maximum(verts[:, 2], z_bottom)
        mesh2 = Mesh(vertices=verts, faces=np.asarray(mesh2.faces))
    return mesh2


def _map_corners_local_affine(contour, mapped, face_core):
    """Map lattice corners via per-corner local affine fits from face pixels.

    Each corner takes the k nearest face-core pixels (image space) and
    extrapolates their local image->aligned affine map to the corner.
    Unlike global linear interpolation across a hole (long triangles
    whose images fold over), local fits stay injective near the rim.
    Falls back to nearest face pixel XY when the fit is degenerate.
    """
    from scipy.spatial import cKDTree

    fr, fc = np.where(face_core)
    img_pts = np.column_stack([fc, fr]).astype(float)
    img_vals = mapped[face_core][:, :2]
    tree = cKDTree(img_pts)
    q = np.column_stack(
        [np.array([c[1] for c in contour]) - 0.5, np.array([c[0] for c in contour]) - 0.5]
    ).astype(float)
    k = int(min(10, len(img_pts)))
    _d, nbrs = tree.query(q, k=k)
    out = np.empty((len(q), 2))
    for qi in range(len(q)):
        nb = nbrs[qi] if nbrs.ndim > 1 else np.array([nbrs[qi]])
        A = np.column_stack([img_pts[nb], np.ones(len(nb))])
        try:
            coef, *_ = np.linalg.lstsq(A, img_vals[nb], rcond=None)
            out[qi] = np.array([q[qi, 0], q[qi, 1], 1.0]) @ coef
        except np.linalg.LinAlgError:
            out[qi] = img_vals[nb[0]]
    return out


def _detect_hole_polygons(
    aligned: AlignedCloud,
    depth_inv: np.ndarray,
    mask_prob: np.ndarray,
    *,
    fov_deg: float,
    mask_threshold: float,
    min_area_mm2: float,
    min_area_px: int = 30,
) -> list[np.ndarray]:
    """Through-hole polygons (keyhole, screw holes) for one image, aligned XY.

    Segmentation models fill through-holes semantically, so the mask
    alone cannot find them.  In the cleaned depth image they stand out
    as fg pixels at table depth: far below the base plane in the
    foreground-reference frame (median z << 0), fully surrounded by
    face pixels.  Silhouette apron also sits deep, but it touches the
    mask boundary and is rejected; deep surface recesses sit near the
    base, not at table depth, and fail the median-depth test.
    """
    if aligned.plane_source != "foreground":
        return []
    fg_raw = np.asarray(mask_prob) > float(mask_threshold)
    h, w = fg_raw.shape
    if not fg_raw.any():
        return []
    mapped = aligned.transform(backproject(np.asarray(depth_inv, dtype=float), assumed_camera(w, h, fov_deg=fov_deg)))
    z_img = mapped[:, :, 2]
    fg_z = aligned.foreground_mm[:, 2]
    height = float(np.percentile(fg_z, 99.5) - np.percentile(fg_z, 0.5))
    if height <= 0:
        return []
    from scipy.ndimage import (
        binary_closing,
        binary_dilation,
        binary_fill_holes,
        binary_opening,
        label,
    )

    bad = fg_raw & (z_img < -0.15 * height)
    # group bad components that nearly touch (e.g. keyhole circle and
    # slot separated by a narrow transition bridge) via dilation;
    # gates below still use the original bad pixels within each group
    group_dil = int(np.clip(round(0.02 * max(h, w)), 2, 10))
    lab, n = label(binary_dilation(bad, iterations=group_dil))
    # median aligned pixel pitch (mm per pixel), for polygon simplification,
    # and median pixel area from the local Jacobian (steps are anisotropic
    # after the assumed-FOV back-projection + rotation)
    step = mapped[:, 1:, :2] - mapped[:, :-1, :2]
    sel = fg_raw[:, :-1]
    pitch = float(np.median(np.linalg.norm(step[sel], axis=-1))) if sel.any() else 1.0
    if not np.isfinite(pitch) or pitch <= 0:
        pitch = 1.0
    sx = mapped[:, 1:, :2] - mapped[:, :-1, :2]
    sy = mapped[1:, :, :2] - mapped[:-1, :, :2]
    det = sx[:-1, :, 0] * sy[:, :-1, 1] - sx[:-1, :, 1] * sy[:, :-1, 0]
    sel2 = fg_raw[:-1, :-1] & fg_raw[:-1, 1:] & fg_raw[1:, :-1] & fg_raw[1:, 1:]
    pitch_area = float(np.median(np.abs(det[sel2]))) if sel2.any() else pitch * pitch
    if not np.isfinite(pitch_area) or pitch_area <= 0:
        pitch_area = pitch * pitch
    # smooth image->aligned-XY field from face-depth pixels only, for
    # mapping hole rim contours without transition-pixel distortion
    face_core = fg_raw & (z_img > 0.5 * height)
    interp_lin, interp_near = _build_face_field(mapped, fg_raw, z_img, height)
    polygons: list[np.ndarray] = []
    for idx in range(1, n + 1):
        comp = bad & (lab == idx)
        area_px = int(comp.sum())
        if area_px < int(min_area_px):
            continue
        if bool((binary_dilation(comp) & ~fg_raw).any()):
            continue  # silhouette apron / touches the outside
        if float(np.median(z_img[comp])) >= -0.5 * height:
            continue  # deep recess, not table seen through a hole
        # Deep table-depth core of the hole.  The z<-0.15H component
        # includes the depth-transition band, whose pixels' aligned XY
        # is displaced along the camera ray — rim polygons built from
        # those pixels inflate and asymmetrize the cutter.
        deep = comp & (z_img < -0.5 * height)
        if int(deep.sum()) < max(9, int(0.3 * area_px)):
            deep = comp
        # clean 1px tendrils/pinches and fill interior islands so the
        # traced boundary is a single simple loop
        comp_clean = binary_fill_holes(
            binary_closing(binary_opening(deep, iterations=1), iterations=1)
        )
        if int(comp_clean.sum()) < max(9, int(0.25 * area_px)):
            continue
        # Rim contour at the mid-inverse-depth crossing between face and
        # table: the depth model smooths inverse depth across the rim
        # (asymmetrically — sharp on lit sides, smeared on shadowed
        # sides), so the 50% crossing in inverse-depth space is the
        # unbiased rim position.  Take the connected below-threshold
        # region containing the deep core; if it leaks into adjacent
        # recesses, fall back to dilating the deep core in image space.
        rim_mask = None
        d_face = (
            float(np.median(np.asarray(depth_inv, dtype=float)[face_core]))
            if int(face_core.sum()) >= 50
            else None
        )
        d_table = (
            float(np.median(np.asarray(depth_inv, dtype=float)[comp_clean]))
            if int(comp_clean.sum()) >= 9
            else None
        )
        if d_face is not None and d_table is not None and d_face > d_table:
            thr_inv = 0.5 * (d_face + d_table)
            cand_lab, _nc = label(
                fg_raw & (np.asarray(depth_inv, dtype=float) < thr_inv)
            )
            ids = np.unique(cand_lab[comp_clean])
            ids = ids[ids > 0]
            if len(ids):
                cand_comp = np.isin(cand_lab, ids)
                cand_clean = binary_fill_holes(
                    binary_closing(binary_opening(cand_comp, iterations=1), iterations=1)
                )
                deep_px = int(comp_clean.sum())
                if 0.6 * deep_px <= int(cand_clean.sum()) <= 2.2 * deep_px:
                    rim_mask = cand_clean
        if rim_mask is None:
            r_px = int(np.clip(round(0.011 * max(h, w)), 1, 6))
            rim_mask = binary_fill_holes(binary_dilation(comp_clean, iterations=r_px))
        # Widen narrow necks (keyhole circle-slot junction) so the traced
        # loop is simple rather than pinched/self-touching: try a few
        # dilations in order and accept the first valid polygon.
        accepted = None
        for extra_dil in (0, 2, 5, 8):
            rim_try = (
                binary_fill_holes(binary_dilation(rim_mask, iterations=extra_dil))
                if extra_dil
                else rim_mask
            )
            contour = _trace_boundary(rim_try)
            if len(contour) < 4:
                continue
            poly_raw = (
                _map_corners_local_affine(contour, mapped, face_core)
                if int(face_core.sum()) >= 50
                else _map_contour_corners(
                    contour, (interp_lin, interp_near), mapped, fg_raw & ~comp_clean
                )
            )
            poly = _simplify_polygon(poly_raw, tol_mm=0.3 * pitch)
            # cap vertex count (mesh booleans/remeshing prefer fewer-gon prisms)
            tol_cap = 0.3 * pitch
            while len(poly) > 48 and tol_cap < 2.0:
                tol_cap *= 1.6
                poly = _simplify_polygon(poly_raw, tol_mm=tol_cap)
            if len(poly) < 3:
                poly = poly_raw
            area_mm2 = _polygon_area(poly)
            expected_mm2 = float(comp_clean.sum()) * pitch_area
            # reject traced/simplified garbage (the dilated rim legitimately
            # exceeds the deep-core pixel area, especially for small holes)
            if not (0.5 * expected_mm2 <= area_mm2 <= 2.6 * expected_mm2):
                continue
            if _polygon_self_intersects(poly):
                poly = poly_raw
                if _polygon_self_intersects(poly):
                    continue
            if len(poly) < 3 or _polygon_area(poly) < float(min_area_mm2):
                continue
            accepted = poly
            break
        if accepted is None:
            continue
        poly = accepted
        if len(poly) > 1:
            dup = np.all(np.isclose(poly, np.roll(poly, 1, axis=0)), axis=1)
            poly = poly[~dup]
        if len(poly) < 3:
            continue
        polygons.append(poly)
    return polygons


def image_to_relief(
    images: Sequence[str | Path],
    *,
    object_width_mm: float,
    depth_model: str = "small",
    fov_deg: float = 50.0,
    target_edge_mm: float = 0.35,
    base_thickness_mm: float = 2.0,
    hole_min_area_mm2: float = 12.0,
    apron_gradient_factor: float | None = 6.0,
    rng_seed: int = 0,
    mask_threshold: float = 0.5,
    mask_erode_px: int | None = None,
    relief_depth_mm: float | None = None,
    reference: str = "auto",
    debug_dir: str | Path | None = None,
    debug_width: int = 640,
) -> ReliefResult:
    """Full pipeline: images -> watertight faceted relief mesh (mm).

    All images are processed through the same depth/mask sessions and
    their back-projected clouds merged before alignment (multi-view
    fusion in the shared, uncalibrated camera frame — each view uses the
    same assumed intrinsics, which is exact only for a static camera;
    moving-camera sets are handled approximately, see module docstring).

    The cleaned cloud is meshed faceted-style (signed-distance marching
    cubes with closure points → isotropic remesh → planar flattening, see
    :func:`faceted_relief_mesh`); no curve fitting is involved.  Export
    the mesh as STL for slicing or later stl2step conversion.

    Pass ``debug_dir`` to write a PNG per pipeline stage (depth, mask,
    clouds, plane, aligned cloud, faceted mesh) plus a numeric
    ``report.txt``.
    """
    if not images:
        raise ValueError("image_to_relief needs at least one image")
    sinks: list[DebugSink] = [DebugSink(debug_dir, width=debug_width)] if debug_dir else []

    def dbg():
        return sinks[0] if sinks else None

    def log(message: str) -> None:
        sink = dbg()
        if sink is not None:
            sink.log(message)

    t_start = time.time()

    def mark(label: str) -> None:
        log(f"[time] {label}: {time.time() - t_start:.1f}s elapsed")

    depths = estimate_depth(images, model=depth_model)
    masks = estimate_mask(images)
    mark("depth+mask inference")
    fg_chunks: list[np.ndarray] = []
    bg_chunks: list[np.ndarray] = []
    for index, (path, depth_inv, mask) in enumerate(zip(images, depths, masks)):
        pil = _load_rgb(path)
        w, h = pil.size
        cam = assumed_camera(w, h, fov_deg=fov_deg)
        cloud = backproject(depth_inv, cam).reshape(-1, 3)
        fg_raw = (mask > mask_threshold).reshape(h, w)
        # Depth models smooth depth across the silhouette, so a few pixels
        # inside the mask are a low apron rather than a cliff. Erode the
        # foreground so the silhouette starts where the depth is stable, and
        # exclude the transition band from the *background* too (it would
        # otherwise bias the plane fit).
        erode = mask_erode_px
        if erode is None:
            erode = max(2, int(round(0.02 * max(w, h))))
        from scipy.ndimage import binary_dilation, binary_erosion

        if erode > 0:
            fg_mask = binary_erosion(fg_raw, iterations=int(erode), border_value=0)
            bg_mask = ~binary_dilation(fg_raw, iterations=int(erode), border_value=0)
            log(f"mask eroded/dilated by {erode}px (silhouette apron excluded from both clouds)")
        else:
            fg_mask = fg_raw
            bg_mask = ~fg_raw
        if apron_gradient_factor is not None:
            # The depth transition across the silhouette spans many pixels
            # at a shallow per-pixel gradient, so fixed erosion leaves a
            # wide apron of intermediate-depth pixels in the foreground.
            # Exclude fg pixels whose inverse-depth gradient is extreme
            # relative to the face median (transition core).
            gy_g, gx_g = np.gradient(np.asarray(depth_inv, dtype=float))
            grad = np.hypot(gx_g, gy_g)
            fg_grad = grad[fg_raw]
            if fg_grad.size:
                thr_g = float(apron_gradient_factor) * float(np.median(fg_grad))
                if thr_g > 0:
                    before_g = int(fg_mask.sum())
                    fg_mask = fg_mask & (grad <= thr_g)
                    log(
                        f"apron gradient exclusion: thr={thr_g:.4f} "
                        f"dropped {before_g - int(fg_mask.sum())} fg px"
                    )
        fg_sel = fg_mask.ravel()
        bg_sel = bg_mask.ravel()
        if int(fg_sel.sum()) < 10 or int(bg_sel.sum()) < 10:
            raise ValueError(
                f"{path}: degenerate mask (fg={int(fg_sel.sum())}, "
                f"bg={int(bg_sel.sum())}); try --mask-threshold, --mask-erode-px "
                "or a cleaner photo"
            )
        sink = dbg()
        if sink is not None and index == 0:
            tag = f"view{index}"
            sink.log(f"=== {Path(path).name} ({w}x{h}), camera fx={cam.fx:.1f} fov={fov_deg} deg")
            sink.scalar(f"{tag}_depth_inverse", depth_inv, cmap="gray")
            metric = 1.0 / np.maximum(depth_inv, 1e-6)
            sink.scalar(f"{tag}_depth_metric", metric, cmap="gray", lo_pct=1, hi_pct=99)
            sink.scalar(f"{tag}_mask_probability", mask, cmap="gray", lo_pct=0, hi_pct=100)
            sink.boolean(f"{tag}_mask_eroded", fg_sel.reshape(h, w))
            sink.boolean(f"{tag}_background_used", bg_sel.reshape(h, w))
            sink.overlay(f"{tag}_mask_on_image", np.asarray(pil), fg_sel.reshape(h, w))
            sink.histogram(
                f"{tag}_depth_fg_hist", metric.reshape(-1)[fg_sel.ravel()]
            )
            sink.histogram(
                f"{tag}_depth_bg_hist", metric.reshape(-1)[bg_sel]
            )
            fg_depth = metric.reshape(-1)[fg_sel.ravel()]
            bg_depth = metric.reshape(-1)[bg_sel]
            log(
                f"depth: fg median={np.median(fg_depth):.3f} "
                f"bg median={np.median(bg_depth):.3f} "
                f"(nearer object must have SMALLER metric depth)"
            )
        if sink is not None and index == 0:
            sink.points(f"view{index}_cloud_fg_camera", cloud[fg_sel], title="camera frame, colour=Z")
            sink.points(f"view{index}_cloud_bg_camera", cloud[bg_sel], title="camera frame, colour=Z")
        fg_chunks.append(cloud[fg_sel])
        bg_chunks.append(cloud[bg_sel])
    fg = np.vstack(fg_chunks)
    bg = np.vstack(bg_chunks)
    log(f"clouds: fg={len(fg)} bg={len(bg)} points")

    aligned = align_point_clouds(
        fg,
        bg,
        object_width_mm=float(object_width_mm),
        relief_depth_mm=relief_depth_mm,
        reference=reference,
        rng_seed=rng_seed,
    )
    log(
        f"background plane fit: normal={np.round(aligned.background_plane.normal, 4)} "
        f"inlier_fraction={aligned.background_plane.inlier_fraction:.3f} "
        f"residual_median={aligned.background_plane.residual_median:.5f}"
    )
    log(
        f"plane fit ({aligned.plane_source}): normal={np.round(aligned.plane.normal, 4)} "
        f"offset={aligned.plane.offset:.4f} "
        f"inlier_fraction={aligned.plane.inlier_fraction:.3f} "
        f"residual_median={aligned.plane.residual_median:.5f}"
    )
    log(f"scale: {aligned.scale:.4f} pre-units/mm (object_width_mm={object_width_mm})")
    fg_mm = aligned.foreground_mm
    log(
        f"aligned fg: x[{fg_mm[:, 0].min():.2f},{fg_mm[:, 0].max():.2f}] "
        f"y[{fg_mm[:, 1].min():.2f},{fg_mm[:, 1].max():.2f}] "
        f"z[{fg_mm[:, 2].min():.2f},{fg_mm[:, 2].max():.2f}] mm"
    )
    z = fg_mm[:, 2]
    log(
        f"aligned fg z: median={np.median(z):.2f} p1={np.percentile(z, 1):.2f} "
        f"p99={np.percentile(z, 99):.2f} max={z.max():.2f} "
        f"frac_below_0={float((z < 0).mean()):.3f}"
    )
    height_span = float(np.percentile(fg_mm[:, 2], 99) - np.percentile(fg_mm[:, 2], 1))
    width_span = float(fg_mm[:, 0].max() - fg_mm[:, 0].min()) or 1.0
    log(f"relief height/width = {height_span / width_span:.2f}")
    if relief_depth_mm is None and height_span / width_span > 0.5:
        log(
            "WARNING: monocular relative depth does not fix the depth/width ratio; "
            f"this relief is {height_span / width_span:.2f}x wider than tall in Z. "
            "Pass --relief-depth-mm (the object's measured relief thickness) to "
            "rescale Z to real millimetres."
        )
    sink = dbg()
    if sink is not None:
        sink.points("aligned_fg_top", fg_mm, axes=(0, 1), color_axis=2,
                    title="top view (XY), colour=height")
        sink.points("aligned_fg_side_xz", fg_mm, axes=(0, 2), color_axis=2,
                    title="side view (XZ), colour=height")
        sink.points("aligned_bg_top", aligned.background_mm, axes=(0, 1),
                    color_axis=2, title="background top view")
        sink.histogram("aligned_fg_height_hist", z)

    mark("alignment")
    if aligned.apron_trim_mm is not None:
        log(
            f"apron trim (foreground reference): dropped fg points behind "
            f"plane distance {aligned.apron_trim_mm:.2f} mm; kept {len(fg_mm)} pts"
        )

    # --- faceted meshing -------------------------------------------------
    # Through-hole rim polygons from the table-depth void in each view
    # (deduplicated across views by centroid).
    hole_polys: list[np.ndarray] = []
    for depth_i, mask_i in zip(depths, masks):
        hole_polys.extend(
            _detect_hole_polygons(
                aligned,
                depth_i,
                mask_i,
                fov_deg=fov_deg,
                mask_threshold=mask_threshold,
                min_area_mm2=hole_min_area_mm2,
            )
        )
    uniq_polys: list[np.ndarray] = []
    cents: list[np.ndarray] = []
    for poly in hole_polys:
        cen = poly.mean(axis=0)
        if any(float(np.linalg.norm(cen - cc)) < 3.0 for cc in cents):
            continue
        cents.append(cen)
        uniq_polys.append(poly)
    log(
        f"holes: {len(uniq_polys)} through-hole(s) "
        + ", ".join(f"{_polygon_area(p):.0f}mm2" for p in uniq_polys)
    )
    # Outline: rectangular plaque (bbox of the kept cloud, handled inside
    # faceted_relief_mesh).  A silhouette-fitted outline from the depth
    # transition band is too ill-conditioned to trust (ray-displaced
    # transition pixels, wide shadow-side smearing); the bbox rectangle
    # keeps the constructive stitching exact and the relief cliff sits
    # inside the slab top where the cloud ends.
    outline_polygon = None
    log("outline: bbox rectangle of kept cloud")

    mesh = faceted_relief_mesh(
        fg_mm,
        outline_polygon_mm=outline_polygon,
        hole_polygons_mm=uniq_polys,
        target_edge_mm=float(target_edge_mm),
        base_thickness_mm=float(base_thickness_mm),
    )
    mark("faceted meshing (triangulation + remesh + planar flatten)")
    sink = dbg()
    if sink is not None:
        sink.mesh("faceted_mesh", mesh)
        mlo, mhi = mesh.bounds
        log(
            f"faceted mesh: {len(mesh.vertices)} verts / {len(mesh.faces)} faces, "
            f"volume={mesh.volume:.4g} watertight={_mesh_watertight(mesh)} "
            f"bbox x[{mlo[0]:.1f},{mhi[0]:.1f}] y[{mlo[1]:.1f},{mhi[1]:.1f}] "
            f"z[{mlo[2]:.2f},{mhi[2]:.2f}]"
        )
        sink.write_report()
    return ReliefResult(
        mesh=mesh,
        aligned=aligned,
        hole_polygons=uniq_polys,
        outline_polygon=outline_polygon,
    )


# --------------------------------------------------------------------------
# synthetic demo (no downloads needed)
# --------------------------------------------------------------------------

def _solid_from_mesh(mesh: Mesh):
    """Sew a per-triangle planar-face solid from a watertight mesh (demo use)."""
    from OCP.BRepBuilderAPI import (
        BRepBuilderAPI_MakeFace,
        BRepBuilderAPI_MakePolygon,
        BRepBuilderAPI_MakeSolid,
        BRepBuilderAPI_Sewing,
    )
    from OCP.gp import gp_Pnt
    from build123d import Shape

    verts = np.asarray(mesh.vertices, dtype=float)
    sew = BRepBuilderAPI_Sewing(1e-4)
    for f in np.asarray(mesh.faces):
        poly = BRepBuilderAPI_MakePolygon()
        for vi in f:
            poly.Add(gp_Pnt(float(verts[vi, 0]), float(verts[vi, 1]), float(verts[vi, 2])))
        poly.Close()
        sew.Add(BRepBuilderAPI_MakeFace(poly.Wire(), True).Face())
    sew.Perform()
    if int(sew.NbFreeEdges()):
        raise ValueError(f"mesh sewing left {int(sew.NbFreeEdges())} free edges")
    sh = Shape.cast(sew.SewedShape())
    solids = []
    for shell in sh.shells():
        s = Shape.cast(BRepBuilderAPI_MakeSolid(shell.wrapped).Solid())
        if not s.is_valid or float(s.volume) < 0:
            # shell orientation inherited from sewing can be inside-out
            from OCP.BRepLib import BRepLib

            BRepLib.OrientClosedSolid_s(s.wrapped)
            s = Shape.cast(s.wrapped)
        if not s.is_valid:
            s = s.fix()
        solids.append(s)
    if len(solids) == 1:
        return solids[0]
    from build123d import Compound

    return Compound.make_compound(solids)


def demo() -> "object":
    """Representative relief: domed plaque with a cylindrical boss and a
    spherical dimple, reconstructed as a faceted mesh (signed-distance
    marching cubes + isotropic remesh + planar flattening; needs the
    .[relief] extra)
    and sewn into a shape for ``iso-render``.
    """
    from .colors import POSITIVE, paint
    from .render import Scene

    rng = np.random.default_rng(0)
    # analytic heightfield: dome + boss + dimple, sampled as a point cloud
    xs = np.linspace(-50, 50, 140)
    ys = np.linspace(-38, 38, 110)
    X, Y = np.meshgrid(xs, ys)
    R = np.sqrt((X / 50.0) ** 2 + (Y / 38.0) ** 2)
    Z = 9.0 * np.exp(-2.8 * R ** 2)
    # cylindrical boss (flat top) centred at (14, -10), radius 11, top z=13.5
    dist_cyl = np.sqrt((X - 14.0) ** 2 + (Y + 10.0) ** 2)
    Z = np.where(dist_cyl < 11.0, 13.5, Z)
    # spherical dimple centred at (-18, 12): sphere r=14, dimple radius 8,
    # bowl surface z = cz - sqrt(r^2 - d^2) meeting the dome at its rim
    d2 = (X + 18.0) ** 2 + (Y - 12.0) ** 2
    dome_at_dimple = 9.0 * math.exp(-2.8 * ((18.0 / 50.0) ** 2 + (12.0 / 38.0) ** 2))
    cz = dome_at_dimple + math.sqrt(14.0**2 - 8.0**2)
    bowl = cz - np.sqrt(np.maximum(14.0**2 - d2, 0.0))
    Z = np.where(d2 < 64.0, np.minimum(Z, bowl), Z)
    Z[0, :] = Z[-1, :] = Z[:, 0] = Z[:, -1] = 0.0
    pts = np.stack([X.ravel(), Y.ravel(), Z.ravel()], axis=1)
    pts += rng.normal(scale=0.03, size=pts.shape)
    pts[:, 2] = np.maximum(pts[:, 2], 0.0)

    mesh = faceted_relief_mesh(
        pts, target_edge_mm=3.0, base_thickness_mm=2.0
    )
    solid = _solid_from_mesh(mesh)
    solid = paint(solid, POSITIVE)
    return Scene([solid])


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="relief-from-images",
        description="Reconstruct a watertight faceted relief mesh (STL) from photos.",
    )
    parser.add_argument("images", nargs="+", help="input photos (bas relief on a table/wall)")
    parser.add_argument("--object-width-mm", type=float, required=True,
                        help="foreground width in mm (the only metric anchor)")
    parser.add_argument("--out", default="build/relief.stl", help="output .stl path")
    parser.add_argument("--depth-model", choices=["small", "base"], default="small")
    parser.add_argument("--fov-deg", type=float, default=50.0)
    parser.add_argument("--target-edge-mm", type=float, default=0.35,
                        help="isotropic remesh target edge length in mm")
    parser.add_argument("--base-thickness-mm", type=float, default=2.0,
                        help="flat base thickness below the lowest relief point")
    parser.add_argument("--mask-threshold", type=float, default=0.5)
    parser.add_argument("--reference", choices=["auto", "background", "foreground"],
                        default="auto",
                        help="base plane: background table/wall, foreground front face, "
                             "or auto (background only when its fit is trustworthy)")
    parser.add_argument("--relief-depth-mm", type=float, default=None,
                        help="real relief thickness/height in mm; fixes the Z scale "
                             "(monocular depth's depth/width ratio is arbitrary)")
    parser.add_argument("--mask-erode-px", type=int, default=None,
                        help="erode the foreground mask (default: 2%% of the image size)")
    parser.add_argument("--debug-dir", default=None,
                        help="write per-stage PNGs and report.txt for diagnosis")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args(argv)

    if Path(args.out).suffix.lower() == ".step":
        print(
            "error: the faceted pipeline writes STL, not STEP — convert the "
            "STL with an stl2step tool (e.g. TrueForm) if you need B-rep",
            file=sys.stderr,
        )
        return 2
    result = image_to_relief(
        [Path(p) for p in args.images],
        object_width_mm=args.object_width_mm,
        depth_model=args.depth_model,
        fov_deg=args.fov_deg,
        target_edge_mm=args.target_edge_mm,
        base_thickness_mm=args.base_thickness_mm,
        mask_threshold=args.mask_threshold,
        mask_erode_px=args.mask_erode_px,
        relief_depth_mm=args.relief_depth_mm,
        reference=args.reference,
        rng_seed=args.seed,
        debug_dir=args.debug_dir,
    )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    result.mesh.to_trimesh().export(str(out))
    lo, hi = result.mesh.bounds
    print(f"wrote {out}")
    print(
        f"bbox mm: {hi[0]-lo[0]:.1f} x {hi[1]-lo[1]:.1f} x {hi[2]-lo[2]:.1f} "
        f"(zmin={lo[2]:.2f})"
    )
    print(
        f"mesh: {len(result.mesh.vertices)} verts / {len(result.mesh.faces)} faces, "
        f"watertight={_mesh_watertight(result.mesh)}, volume={result.mesh.volume:.4g} mm3"
    )
    print(f"holes: {len(result.hole_polygons)} through-hole(s)")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
