# AGENTS.md

Conventions for this repository.  Read this before adding a new shape tool.

## Library layout

* `src/gridfinity/` — the reusable build123d library.
* `src/gridfinity/examples/` — complete worked examples.
* `tests/test_<module>.py` — one test file per submodule.
* `SKILL.md` — the long-form authoring/API guide.

## New shape tools

Every new shape function (a reusable solid or a negative-space cutter) must:

1. **Return a coloured shape.**  Set `shape.color` directly in the function,
   using the semantic colours from `gridfinity.colors`:
   * `POSITIVE` — pale blue-teal, for solid/material shapes.
   * `NEGATIVE` — pale red, for negative-space cutters.

   `from gridfinity.colors import NEGATIVE, paint` … `return paint(cutter, NEGATIVE)`.

2. **Ship a preview image** in an `img/` directory next to the module, e.g.
   `src/gridfinity/img/<function_name>.avif`.  Images are checked in; do not
   regenerate them on every test run.

3. **Link the image in the docstring** with a Sphinx image directive:

   ```rst
   .. image:: img/<function_name>.avif
      :alt: One-line description
   ```

4. **Provide a `demo()` function** (usually returning a `gridfinity.render.Scene`)
   that builds a representative shape or scene, including the real mating part
   from `tests/resources/` where applicable.

5. **Render it with the CLI** (skips if the file already exists):

   ```bash
   uv run iso-render gridfinity.<module>:demo --output src/gridfinity/img/<name>.avif
   ```

   Use `--force` to re-render, `--width` / `--quality` to adjust the low-quality
   preview, and `name=value` arguments to pass parameters to the target
   function (parsed with `ast.literal_eval` where possible).

   Previews use F3D (via `build123d.export_gltf`, which preserves per-shape
   `shape.color`), so a shape's colour and its image stay in sync.

## Tests

* Add `tests/test_<module>.py` for each submodule; do not grow
  `tests/test_geometry.py` with unrelated submodule tests.
* Tests should exercise real geometry where the repository has a reference
  model (`tests/resources/`), and check both dimensions and clearances.
