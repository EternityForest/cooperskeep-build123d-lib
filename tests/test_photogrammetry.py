"""Tests for gridfinity.photogrammetry (synthetic, no network/heavy deps)."""

import importlib.util
from pathlib import Path

import numpy as np
import pytest

from gridfinity.photogrammetry import (
    align_point_clouds,
    assumed_camera,
    backproject,
    faceted_relief_mesh,
    poisson_mesh,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
_HAS_O3D = importlib.util.find_spec("open3d") is not None
_HAS_PYMSHLAB = importlib.util.find_spec("pymeshlab") is not None
_HAS_FACETED = _HAS_O3D and _HAS_PYMSHLAB


def _dome_points(width_mm=90.0, peak_mm=18.0, n=(90, 70), noise=0.02, seed=0):
    rng = np.random.default_rng(seed)
    xs = np.linspace(-width_mm / 2, width_mm / 2, n[0])
    ys = np.linspace(-width_mm / 2.7, width_mm / 2.7, n[1])
    X, Y = np.meshgrid(xs, ys)
    R = np.sqrt((X / (width_mm / 2)) ** 2 + (Y / (width_mm / 2.7)) ** 2)
    Z = peak_mm * np.exp(-2.8 * R**2)
    pts = np.stack([X.ravel(), Y.ravel(), Z.ravel()], axis=1)
    pts += rng.normal(scale=noise, size=pts.shape)
    pts[:, 2] = np.maximum(pts[:, 2], 0.0)
    return pts


# -- camera / back-projection ------------------------------------------------

def test_assumed_camera_and_backproject():
    cam = assumed_camera(200, 160, fov_deg=50.0)
    assert cam.fx == pytest.approx(cam.fy)
    assert cam.cx == pytest.approx(99.5, abs=1e-9)
    depth_inv = np.full((160, 200), 0.2)  # constant => metric depth 5
    pts = backproject(depth_inv, cam)
    assert pts.shape == (160, 200, 3)
    assert np.allclose(pts[:, :, 2], 5.0)
    # centre pixel projects near the optical axis
    assert abs(pts[80, 100, 0]) < 0.1
    assert abs(pts[80, 100, 1]) < 0.1
    with pytest.raises(ValueError):
        assumed_camera(10, 10, fov_deg=190.0)


# -- alignment ---------------------------------------------------------------

def test_align_puts_background_on_z0_and_scales():
    rng = np.random.default_rng(1)
    # table plane in camera space: normal tilted, points at distance ~5
    n = np.array([0.25, -0.35, 0.9])
    n = n / np.linalg.norm(n)
    seed = np.array([1.0, 0.0, 0.0])
    u = seed - n * float(seed @ n)
    u /= np.linalg.norm(u)
    v = np.cross(n, u)
    origin = n * 5.0
    bg = (
        origin
        + np.outer(rng.uniform(-3, 3, 4000), u)
        + np.outer(rng.uniform(-2.5, 2.5, 4000), v)
        + rng.normal(scale=0.002, size=(4000, 3))
    )
    # dome sitting on the plane, rising toward the camera (origin side):
    # n points away from the camera, so height is along -n
    dome_local = _dome_points(width_mm=2.0, peak_mm=0.35, n=(50, 40), noise=0.001)
    fg = (
        origin
        + dome_local[:, 0:1] * u
        + dome_local[:, 1:2] * v
        - dome_local[:, 2:3] * n
    )
    aligned = align_point_clouds(fg, bg, object_width_mm=80.0, rng_seed=0)
    width = aligned.foreground_mm[:, 0].max() - aligned.foreground_mm[:, 0].min()
    assert width == pytest.approx(80.0, rel=0.02)
    bg_resid = np.percentile(np.abs(aligned.background_mm[:, 2]), 95)
    assert bg_resid < 0.5  # mm; plane recovered
    assert aligned.foreground_mm[:, 2].max() == pytest.approx(
        0.35 * (80.0 / 2.0), rel=0.15
    )
    assert aligned.foreground_mm[:, 2].min() > -1.0


def test_align_foreground_trims_apron_tail():
    rng = np.random.default_rng(3)
    xs = np.linspace(-1, 1, 45)
    ys = np.linspace(-0.7, 0.7, 32)
    X, Y = np.meshgrid(xs, ys)
    face = np.stack([X.ravel(), Y.ravel(), np.zeros(X.size)], axis=1)
    face += rng.normal(scale=0.001, size=face.shape)
    # 10% apron: silhouette-transition points far behind the front plane
    n_apron = 160
    apron = np.column_stack(
        [
            rng.uniform(-1, 1, n_apron),
            rng.uniform(-0.7, 0.7, n_apron),
            rng.uniform(-1.2, -0.8, n_apron),
        ]
    )
    fg = np.vstack([face, apron])
    bg = np.column_stack(
        [
            rng.uniform(-2, 2, 800),
            rng.uniform(-2, 2, 800),
            np.full(800, -1.3) + rng.normal(scale=0.001, size=800),
        ]
    )
    aligned = align_point_clouds(
        fg, bg, object_width_mm=100.0, reference="foreground", rng_seed=0
    )
    assert aligned.apron_trim_mm is not None and aligned.apron_trim_mm < 0
    # apron points (z=-40..-60mm anchored) are gone; face points remain
    assert len(aligned.foreground_mm) < 0.95 * len(fg)
    assert len(aligned.foreground_mm) >= 0.85 * len(face)
    assert float(aligned.foreground_mm[:, 2].max()) < 10.0


# -- faceted meshing -----------------------------------------------------------

@pytest.mark.skipif(not _HAS_O3D, reason="open3d (.[relief] extra) not available")
def test_poisson_mesh_dome():
    pts = _dome_points()
    mesh = poisson_mesh(pts, depth=8)
    assert len(mesh.faces) > 1000
    assert np.isfinite(mesh.vertices).all()
    lo, hi = mesh.bounds
    assert hi[2] == pytest.approx(18.0, abs=3.0)


@pytest.mark.skipif(not _HAS_FACETED, reason="open3d+pymeshlab (.[relief] extra) not available")
def test_faceted_relief_mesh_dome():
    pts = _dome_points()
    mesh = faceted_relief_mesh(
        pts, target_edge_mm=2.5, base_thickness_mm=2.0
    )
    tm = mesh.to_trimesh()
    assert tm.is_watertight
    assert tm.volume > 0
    lo, hi = mesh.bounds
    assert hi[2] == pytest.approx(18.0, abs=4.0)
    assert lo[2] == pytest.approx(-2.0, abs=1.5)  # flat base below the relief
    assert 500 < len(mesh.faces) < 50000


@pytest.mark.skipif(not _HAS_FACETED, reason="open3d+pymeshlab (.[relief] extra) not available")
def test_faceted_relief_mesh_hole_is_through():
    xs = np.arange(-30, 30.1, 1.5)
    ys = np.arange(-20, 20.1, 1.5)
    X, Y = np.meshgrid(xs, ys)
    in_slot = (np.abs(X) <= 3.0) & (np.abs(Y) <= 10.0)
    pts = np.stack(
        [X[~in_slot], Y[~in_slot], np.full(int((~in_slot).sum()), 5.0)], axis=1
    )
    hole = np.array([[-3.0, -10.0], [3.0, -10.0], [3.0, 10.0], [-3.0, 10.0]])
    mesh = faceted_relief_mesh(
        pts,
        hole_polygons_mm=[hole],
        target_edge_mm=1.5,
        base_thickness_mm=2.0,
    )
    tm = mesh.to_trimesh()
    assert tm.is_watertight
    inside_plate = tm.contains([[20.0, 0.0, 4.0]])
    inside_slot = tm.contains([[0.0, 0.0, 4.0]])
    assert bool(inside_plate[0])
    assert not bool(inside_slot[0])


def test_trace_boundary_rectangle_area():
    from gridfinity.photogrammetry import _polygon_area, _trace_boundary

    m = np.zeros((60, 80), dtype=bool)
    m[10:31, 15:46] = True  # 21 rows x 31 cols of pixels
    contour = _trace_boundary(m)
    assert len(contour) >= 90
    poly = np.array(contour, dtype=float)  # (row, col) lattice corners
    area = _polygon_area(poly[:, ::-1])
    assert area == pytest.approx(21 * 31, rel=0.15)


# -- demo + optional real-image smoke --------------------------------------------

@pytest.mark.skipif(
    not _HAS_FACETED, reason="open3d+pymeshlab (.[relief] extra) not available"
)
def test_demo_builds_valid_relief():
    from gridfinity.photogrammetry import demo
    from gridfinity.render import Scene

    scene = demo()
    assert isinstance(scene, Scene)
    solid = scene.shapes[0]
    assert solid.is_valid
    assert float(solid.volume) > 0
    bb = solid.bounding_box()
    assert float(bb.max.Z) > 5.0


@pytest.mark.skipif(
    importlib.util.find_spec("onnxruntime") is None
    or not _HAS_FACETED
    or importlib.util.find_spec("trimesh") is None
    or not (REPO_ROOT / "escutcheon.png").exists(),
    reason="onnxruntime/open3d/pymeshlab (.[relief] extra) or escutcheon.png not available",
)
def test_escutcheon_end_to_end():
    from gridfinity.photogrammetry import image_to_relief

    result = image_to_relief(
        [REPO_ROOT / "escutcheon.png"],
        object_width_mm=120.0,
        relief_depth_mm=12.0,
        target_edge_mm=1.0,
        rng_seed=0,
    )
    mesh = result.mesh
    tm = mesh.to_trimesh()
    assert tm.is_watertight
    lo, hi = mesh.bounds
    fg = result.aligned.foreground_mm
    # rectangular plaque outline = kept-cloud bbox (within a few %)
    assert float(hi[0] - lo[0]) == pytest.approx(
        float(fg[:, 0].max() - fg[:, 0].min()), rel=0.12
    )
    assert float(hi[1] - lo[1]) == pytest.approx(
        float(fg[:, 1].max() - fg[:, 1].min()), rel=0.12
    )
    assert float(hi[2]) > 3.0
    assert float(lo[2]) < 0.5  # flat base at/below z=0
    areas = sorted(
        (float(np.abs(np.dot(p[:, 0], np.roll(p[:, 1], -1)) - np.dot(np.roll(p[:, 0], -1), p[:, 1])) / 2.0)
         for p in result.hole_polygons),
        reverse=True,
    )
    assert len(areas) >= 1
    assert areas[0] > 50.0  # keyhole (possibly split into lobes by depth)
