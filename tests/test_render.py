"""Isometric AVIF preview renderer and CLI caching."""

from pathlib import Path

import numpy as np
import pytest
from build123d import Box, Color, Pos
from PIL import Image

from gridfinity.colors import NEGATIVE
from gridfinity.render import main, render_isometric


def test_render_writes_low_quality_avif(tmp_path: Path):
    box = Box(20, 10, 5)
    box.color = NEGATIVE

    output = tmp_path / "box.avif"
    assert render_isometric(box, output, width=96, quality=35) == output

    assert output.exists()
    assert output.stat().st_size > 0
    with Image.open(output) as image:
        assert image.format == "AVIF"
        assert image.size == (96, 96)
        colours = image.convert("RGB").getcolors(maxcolors=1_000_000)
        assert colours is not None
        assert len(colours) > 3  # background + several shaded faces


def test_f3d_preserves_per_shape_colours(tmp_path: Path):
    pytest.importorskip("f3d")

    red = Box(10, 10, 10).moved(Pos(-8, 0, 0))
    red.color = NEGATIVE
    blue = Box(10, 10, 10).moved(Pos(8, 0, 0))
    blue.color = Color(0.25, 0.45, 0.85)

    output = tmp_path / "two-colours.avif"
    render_isometric([red, blue], output, width=128, quality=40)

    pixels = np.asarray(Image.open(output).convert("RGB")).astype(int)
    red_pixels = (
        (pixels[:, :, 0] > pixels[:, :, 1] + 15)
        & (pixels[:, :, 0] > pixels[:, :, 2] + 15)
    ).sum()
    blue_pixels = (
        (pixels[:, :, 2] > pixels[:, :, 0] + 15)
        & (pixels[:, :, 2] > pixels[:, :, 1] + 15)
    ).sum()
    assert red_pixels > 100
    assert blue_pixels > 100


def test_render_caches_by_output_path(tmp_path: Path):
    output = tmp_path / "cached.avif"
    render_isometric([Box(1, 1, 1)], output, width=64)
    before = output.stat().st_mtime_ns

    # An empty scene would raise if the renderer touched the geometry; getting
    # the path back untouched proves the existing file short-circuits.
    assert render_isometric([], output, width=64) == output
    assert output.stat().st_mtime_ns == before


def test_cli_short_circuits_before_importing_the_target(tmp_path: Path):
    output = tmp_path / "already-there.avif"
    output.write_bytes(b"not really an image")

    # The target module does not exist, so this only succeeds because the CLI
    # sees the output file and returns before importing.
    assert main(["no.such.module:demo", "--output", str(output)]) == 0
