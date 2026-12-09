# User guide

For installation and a first example, start with the [README](../README.md#quick-start).
This guide covers viewer controls, export options, diagnostics and sharing.

## Export and serve a viewer

Export a portable single file:

```bash
gdml-inspector detector.gdml --backend python --out exports/detector.html
```

Open that HTML directly in a WebGL-capable browser; it needs no CDN or network
connection. To serve it locally, add `--serve`. On a remote/headless machine,
add `--no-browser` and forward the selected localhost port (default: 8765).
The local server serves the output directory, so choose a dedicated export
directory when sharing its contents.

For a larger geometry:

```bash
gdml-inspector detector.gdml --lazy --backend python \
  --out exports/detector.html --default-load Tracker --serve
```

This writes `exports/detector.html` and an `exports/detector.assets/` directory
containing binary geometry chunks and JSON placement metadata. Keep the HTML
and the entire assets directory together and open through HTTP; browsers cannot fetch those chunks from
`file://`. `gdml-inspector-lazy` is an equivalent dedicated entry point.
Use `--default-load all` to load every subsystem initially. The lazy viewer
otherwise starts with no geometry loaded.

Omitting `--out` writes into the system temporary directory and prints the
destination. `python -m gdml_inspector` supports the same options as the main CLI.

## Existing capabilities

| | Single HTML | Lazy export |
| --- | --- | --- |
| Orbit, pan, zoom, six axis views, coordinate axes | Yes | Yes |
| Opacity | Yes | Yes |
| Custom view background, saved across viewers and used in screenshots | Yes | Yes |
| Editable material colours, optional colour vision friendly palette, material/placement opacity | Yes | Yes (needs placement metadata) |
| Clipping: shader-based phi wedge (keep/remove) plus x/y/z planes, slabs and an arbitrary plane; open (uncapped) cuts | Yes | Yes |
| Material toggles, scoped literal search, exclude, solid-type filter, invert | Yes | Yes (from metadata, no chunk fetch; needs a v2 export) |
| Depth-correct click picking, highlight and placement inspector | Yes | Yes (needs a v2 export) |
| Feature-edge or all-triangle wireframe and light/dark theme | Yes | Yes (lazy feature edges need a v4/v5 export; older exports show all edges) |
| Perspective/orthographic projection, scale bar, fit all/selection | Yes | Yes |
| PNG screenshot at an explicit size (scale bar, caption, legend, transparent background) | Yes | Yes |
| Order-independent transparency for overlapping translucent surfaces | Yes | Yes |
| Physical-volume hierarchy tree with search and focus | Yes (hide/isolate too) | Yes, hide/isolate too (needs a v2 export) |
| Subsystem/layer toggles and unloading hidden geometry | Not applicable | Yes |
| Structured diagnostics (code, severity, category, construct, backend) | Yes | Yes |

By default the lazy subsystem grouping uses COCOA-inspired name and shape heuristics
(`--grouping cocoa`). Other groupings are one option away: by placement path
(`--grouping hierarchy --group-depth N`), by material, on a spatial grid
(`--grid-cell MM`), or your own rules in a JSON file (`--grouping-rules`); see
[limitations](limitations.md). Lazy loading reduces browser transfer/GPU work;
Python still builds all selected chunks before serving them.

## Material appearance

Use **Material appearance** to choose a material and edit its colour or opacity.
The palette selector offers backend colours or a seven-colour palette designed
for common colour vision deficiencies. Colours repeat after seven materials;
material names remain visible. **Reset this material** clears its overrides;
**Reset all appearance** also restores the backend palette.

Select a placement in the viewport or hierarchy to override just its opacity.
Placement opacity takes precedence over material opacity; both replace the
backend alpha before the global opacity slider multiplies it. An override stays
with its placement when selection changes. Save/load view retains these settings
across both viewers, and screenshot legends use the edited material colours.
Lazy layers loaded later receive the same settings.

## View backgrounds

Under **Presentation**, choose **Custom colour** to change the canvas independently
of the panel theme. Highlight and wireframe colours adapt to the chosen
background. Save/load view retains the setting across both viewers. Screenshots
use **Current view** by default; white, black and transparent remain explicit
options. **Reset background** returns to the panel theme.

## Presentation presets

**Opaque**, **Translucent**, and **Wireframe** set fill visibility, wireframe,
opacity and transparency drawing together. Opaque uses 100% opacity; Translucent
uses 45% and enables order-independent transparency when available; Wireframe
hides filled surfaces. All three clear placement opacity overrides and set
material opacity to 100%, while preserving material colours, background, camera,
clipping, filters and selection. Manual display/appearance edits mark the preset
as **Custom**. Save/load view retains the result across viewers.

The **Filled surfaces** checkbox also works independently. Picking still uses
the solid's full surface in wireframe-only mode.

## Backends and fidelity

`--backend python` uses the bundled parser and approximate mesher.
`--backend auto` (the default) selects pyg4ometry when importable and
otherwise uses Python. Select a backend explicitly for reproducible exports.
Install the optional backend with:

```bash
python -m pip install '.[pyg4ometry]'
gdml-inspector detector.gdml --backend pyg4ometry --serve
```

The pure Python backend meshes `box`, `tube`, `cutTube`, `cone`, `trd`, `trap`,
`polycone`, `polyhedra`, and `torus`. Boolean
`union`/`subtraction`/`intersection` apply an optional `firstposition`/
`firstrotation` to their first operand; union combines meshes without
removing interior faces, and subtraction/intersection approximate the result
by their (transformed) first operand with warnings. Unsupported solids are
skipped with warnings. These tessellations are visual approximations, not a
claim of full Geant4 solid fidelity; Boolean clipping is only available when
the selected backend succeeds. Placement traversal handles nested `physvol` volumes
and `assembly` groups, with positions, rotations, and scales given inline or
resolved by name through `positionref`/`rotationref`/`scaleref`. A cyclic
volume/assembly reference, or nesting beyond 256 levels, raises an actionable
error, and a duplicate solid/volume/assembly/`<define>` name is reported with
a warning. `replicavol`/`paramvol`/`divisionvol`/`file` daughters are
reported with a warning but not expanded. A numeric attribute that is not a
plain literal is evaluated as a GDML expression (named constants/variables,
basic arithmetic, and a few math functions, without Python's `eval`); one
that still fails to evaluate is reported with a warning and falls back to
its default. `<quantity>`/`<matrix>` defines and several other GDML
constructs are not fully supported.

The optional backend improves solid tessellation but uses the same local XML
placement traversal. It does not make the entire GDML reader complete. Physvol
placement rotation matches Geant4's inverse convention used by ROOT Explorer,
an optional scale is applied before it, and angles without an aunit/unit
default to radians per the GDML schema. See
[limitations](limitations.md) before interpreting a geometry. These
rendered meshes are not quantitative material maps or authoritative geometry
validation.

Use `--quality fast|medium|high`, `--max-objects`, and `--max-vertices` to control
export size; lazy mode also provides `--chunk-vertices`. See
`gdml-inspector --help` and `gdml-inspector --lazy --help` for mode-specific
options, asset reuse, and optional backend debugging.

## Diagnostics and validation

Every warning above is also a structured diagnostic: a stable `code`,
`severity` (`error`/`warning`), `category` (`unsupported`/`reference`/
`budget`/`numeric`/`backend`), the GDML `construct` involved, an `identifier`
where one applies, the `backend` that produced it, and an occurrence `count`.
`--report path.json` writes that list; it is also embedded in every export as
`meta.diagnostics`, alongside `meta.diagnosticSummary`'s per-severity and
per-category totals. `--validate-only` parses and reports without writing a
viewer. `--strict` exits 5 if any diagnostic is `error` severity;
`--fail-on` (repeatable) extends that to specific severities or categories,
e.g. `--fail-on budget` to also fail on a truncated export. A `--strict`
export without `--validate-only` still writes its output for inspection; it
just does not exit 0.

## Saved views and sharing

"Save view" in either viewer writes a `.view.json` (camera, filters, selection,
clipping, theme, keyed by placement path rather than numeric id); "Load view"
restores it and reports any entries that no longer exist, and `--view-state
FILE` embeds one as the initial view. See [limitations](limitations.md).

Exports record their provenance (tool/backend versions, input name and sha256,
resolved settings, units). Add `--redact-paths` before sharing an artifact to
drop the absolute source path while keeping the filename and digest; with
explicit options it makes the output byte-for-byte reproducible. For lazy
exports, `--bundle out.zip` also writes a deterministic archive, and
`--reuse-assets` verifies the source digest, build options and every chunk's
sha256 before refreshing the HTML.

## Comparing two geometries

```bash
gdml-inspector --diff nominal.gdml modified.gdml --report diff.json
```

Matches placements by path, ignoring Geant4's regenerated `0x...` address
suffixes on every path segment and tolerant of reordered `<solids>`/
`<structure>` definitions, then classifies each matched pair's **material**,
**solid type**, **dimensions** (the solid's own numeric parameters, matched
by name), **translation**, **orientation** (rotation and/or reflection,
reported together by comparing normalized transform columns;
see [limitations](limitations.md)), and **scale magnitude** independently,
plus **added**/**removed** placements. Solids are compared by their own resolved numeric
parameters, not by name, so differently-named-but-identical definitions in
each file still compare equal. Repeated anonymous placements that cannot be
matched one-to-one are reported as **ambiguous** rather than paired by
guesswork.
`--tolerance` (default `1e-6`) sets the numeric comparison threshold.
Lengths are normalized to mm and solid angles to radians; scale and normalized
orientation-matrix entries are dimensionless. This is not a rotation-angle
tolerance. The exit code follows the Unix `diff`
convention (not `--strict`'s severity model, a different question): `0` no
differences, `1` differences found, `2` a file is missing, `3` the
requested backend is unavailable. `--report PATH` writes the full
comparison as JSON; a human-readable summary always prints to stdout.
Synchronised side-by-side viewing of both geometries is not implemented —
this is a reporting tool, not a viewer feature. Comparison is limited to
successfully meshed placements and recognized top-level solid attributes;
nested solid sections, Boolean operand definitions, and material
density/composition are not compared. Read the report's limitations alongside
its change counts; no reported differences is not a full equivalence check.

## Exporting to glTF/GLB

```bash
gdml-inspector --gltf detector.gdml --backend python --out exports/detector.glb
```

Writes a self-contained binary glTF (`.glb`); use `--out model.gltf` instead
for the plain-text `.gltf` + sibling `.bin` form. Unlike the single-file and
lazy exporters, this builds a true node hierarchy: each GDML placement is a
glTF node nested under its parent, so a repeated logical volume shares one
glTF mesh by reference instead of being baked into world space once per
placement. `--include-containers`, `--include-world`, `--quality`,
`--max-objects`, `--max-vertices`, `--backend`, and `--report` work the same
as the other export modes; see [limitations](limitations.md) for the
unit/axis/normal choices made by this exporter (millimetre-to-metre
conversion only, no Y-up axis remap, no per-vertex normals) and for how its
correctness is checked without an installed glTF validator.

