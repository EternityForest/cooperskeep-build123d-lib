"""Orthographic isometric previews for library shapes.

Render a shape (or a :class:`Scene`) to a small AVIF image.  Shape functions
carry their colour in ``shape.color`` (see :mod:`gridfinity.colors`); shapes
without a colour are drawn in a neutral grey.

Rendering uses `F3D <https://f3d.app/>`_ through its Python bindings.  Build123d
exports the scene as a binary glTF assembly (which preserves per-node colours),
and F3D renders it headlessly with ambient occlusion, tone mapping and
anti-aliasing.  This replaces the hand-rolled rasteriser with far better output
and much less code.

Images are cached by output path - if the file already exists the renderer (and
the CLI) leave it alone, so checked-in images under ``src/gridfinity/img/`` are
not regenerated during normal builds.  Pass ``force=True`` / ``--force`` to
overwrite.

CLI::

    uv run iso-render gridfinity.cherry_mx:demo \\
        --output src/gridfinity/img/cherry_mx_back_load_cutout.avif

Any ``name=value`` arguments after the target are parsed with
:func:`ast.literal_eval` where possible and passed to the target function.
"""

from __future__ import annotations

import argparse
import ast
import importlib
import io
import math
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from build123d import Compound, Color, Shape, export_gltf
from PIL import Image

__all__ = ["Scene", "render_isometric", "main"]

DEFAULT_COLOR = Color(0.72, 0.74, 0.76)
"""Neutral grey used for shapes that do not set ``shape.color``."""


@dataclass
class Scene:
    """A collection of coloured shapes rendered together."""

    shapes: list[Shape]

    def __iter__(self):
        return iter(self.shapes)

    def __len__(self) -> int:
        return len(self.shapes)


def _as_shapes(scene: Shape | Scene | Iterable[Shape]) -> list[Shape]:
    if isinstance(scene, Scene):
        shapes = list(scene.shapes)
    elif isinstance(scene, Shape):
        shapes = [scene]
    else:
        shapes = list(scene)
    if not shapes:
        raise ValueError("nothing to render")
    for shape in shapes:
        if not isinstance(shape, Shape):
            raise TypeError(f"expected a build123d Shape, got {type(shape)!r}")
    return shapes


def _background_rgb(value: str | tuple[float, float, float]) -> tuple[int, int, int]:
    if isinstance(value, str):
        value = value.lstrip("#")
        if len(value) != 6:
            raise ValueError("background must be a #rrggbb string or an RGB tuple")
        return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    return tuple(int(round(255 * c)) for c in value)  # type: ignore[return-value]


def _f3d_engine():
    """Create an offscreen F3D engine, or raise if no backend is available."""
    import f3d

    f3d.Log.set_verbose_level(f3d.Log.QUIET)
    for factory in (
        f3d.Engine.create_egl,
        f3d.Engine.create_osmesa,
        lambda: f3d.Engine.create(offscreen=True),
    ):
        try:
            return factory()
        except Exception:  # pragma: no cover - depends on host GL/EGL
            continue
    raise RuntimeError("no F3D offscreen rendering backend is available")


def render_isometric(
    scene: Shape | Scene | Iterable[Shape],
    output: str | Path,
    *,
    width: int = 512,
    quality: int = 50,
    force: bool = False,
    background: str | tuple[float, float, float] = "#f4f5f6",
    azimuth: float = 45.0,
    elevation: float = 35.264,
    deflection: float | None = None,
) -> Path:
    """Render ``scene`` to an AVIF (or PNG if ``output`` ends in ``.png``).

    The file is treated as a cache: if it exists and ``force`` is false, it is
    returned untouched without touching the geometry.  ``azimuth`` /
    ``elevation`` (degrees) position the camera for debug views, and
    ``deflection`` (mm) overrides the tessellation tolerance for fast,
    coarse debug renders of heavy B-spline solids.
    """
    import f3d

    output = Path(output)
    if output.exists() and not force:
        return output

    shapes = _as_shapes(scene)
    for shape in shapes:
        if getattr(shape, "color", None) is None:
            shape.color = DEFAULT_COLOR

    assembly = Compound(children=shapes)
    box = assembly.bounding_box()
    diagonal = math.sqrt(box.size.X**2 + box.size.Y**2 + box.size.Z**2)

    with tempfile.TemporaryDirectory(prefix="gridfinity-render-") as tmp:
        glb = Path(tmp) / "scene.glb"
        export_gltf(
            assembly,
            str(glb),
            binary=True,
            linear_deflection=(
                float(deflection) if deflection is not None else max(diagonal / 2000.0, 0.01)
            ),
            angular_deflection=0.2,
        )

        engine = _f3d_engine()
        engine.scene.add(str(glb))
        engine.options.update(
            {
                # export_gltf converts build123d's +Z up to glTF's +Y up.
                "scene.up_direction": "+Y",
                "scene.camera.orthographic": True,
                "render.effect.antialiasing.mode": "ssaa",
                "render.effect.ambient_occlusion": True,
                "render.effect.tone_mapping": True,
                "render.hdri.ambient": True,
                "render.light.intensity": 1.20,
                "model.material.metallic": 0.0,
                "model.material.roughness": 0.55,
                "render.show_edges": False,
                "render.background.color": ",".join(
                    f"{channel / 255.0:.4f}"
                    for channel in _background_rgb(background)
                ),
            }
        )
        engine.window.size = (int(width), int(width))
        camera = engine.window.camera
        camera.reset_to_bounds(0.95)
        camera.azimuth(float(azimuth))
        camera.elevation(float(elevation))
        rendered = engine.window.render_to_image(no_background=False)
        png_bytes = rendered.save_buffer(f3d.Image.PNG)

    image = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    if image.size != (int(width), int(width)):
        image = image.resize((int(width), int(width)), Image.Resampling.LANCZOS)
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.suffix.lower() == ".png":
        image.save(output, format="PNG")
        return output
    try:
        image.save(output, format="AVIF", quality=int(quality), speed=10)
    except TypeError:  # older Pillow AVIF plugin without ``speed``
        image.save(output, format="AVIF", quality=int(quality))
    return output


def _parse_value(text: str):
    try:
        return ast.literal_eval(text)
    except (ValueError, SyntaxError):
        return text


def main(argv: list[str] | None = None) -> int:
    """``iso-render module:function [name=value ...] --output path``."""
    parser = argparse.ArgumentParser(
        prog="iso-render",
        description="Render a library shape/scene to a low-quality AVIF preview.",
    )
    parser.add_argument("target", help="target as module.path:function")
    parser.add_argument(
        "params",
        nargs="*",
        metavar="name=value",
        help="keyword arguments passed to the target function",
    )
    parser.add_argument("-o", "--output", required=True, help="AVIF output path")
    parser.add_argument("--width", type=int, default=512, help="image width (px)")
    parser.add_argument("--quality", type=int, default=50, help="AVIF quality (0-100)")
    parser.add_argument(
        "--force",
        action="store_true",
        help="re-render even if the output already exists",
    )
    args = parser.parse_args(argv)

    output = Path(args.output)
    if output.exists() and not args.force:
        print(f"up to date: {output}")
        return 0

    module_name, sep, function_name = args.target.partition(":")
    if not sep or not module_name or not function_name:
        parser.error("target must look like module.path:function")

    kwargs = {}
    for item in args.params:
        key, sep, raw = item.partition("=")
        if not sep or not key:
            parser.error(f"expected name=value, got {item!r}")
        kwargs[key] = _parse_value(raw)

    module = importlib.import_module(module_name)
    function = getattr(module, function_name)
    scene = function(**kwargs)
    if isinstance(scene, (str, Path)):
        print(f"wrote {scene}")
        return 0

    render_isometric(
        scene,
        output,
        width=args.width,
        quality=args.quality,
        force=args.force,
    )
    print(f"wrote {output}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
