<h1 align="center">
  <img src="docs/assets/logo-wordmark.svg" alt="GDML Inspector" width="480">
</h1>

Inspect and share Geant4 GDML detector geometries in an interactive, offline
browser viewer.

GDML Inspector turns a GDML file into a WebGL viewer you can explore and share.
The default installation needs only **Python 3.10+**, with **no runtime
dependencies**. ROOT, Geant4 and a JavaScript build toolchain are not required.

![The bundled example detector with a cutaway and its physical-volume hierarchy](docs/assets/viewer-preview.png)

*The bundled example, shown with a phi cutaway in the standalone viewer.*

## Features

- **Explore:** orbit, pan, zoom, axis views, orthographic projection and a scale bar.
- **Inspect:** click a component to see its material, solid parameters and transforms;
  search the volume hierarchy and hide, isolate or focus a subtree.
- **Look inside:** clipping planes and phi wedges, transparency and feature-edge wireframes.
- **Present:** editable material colours and opacity, display presets and PNG screenshots.
- **Share:** offline exports, saved views and reproducible bundles with source provenance.
- **Compare and reuse:** JSON/text geometry diffs, glTF/GLB export and a Python API.

Use a **single HTML file** for small geometries, or a **lazy export** that loads
subsystems on demand for larger detectors. Both offer the same core inspection
controls; lazy exports also support unloading geometry to free memory.

## Quick start

From a terminal on Linux or macOS:

```bash
git clone https://github.com/AlexanderPeschBerrocal/gdml-inspector.git
cd gdml-inspector
python -m venv .venv
source .venv/bin/activate
python -m pip install .
gdml-inspector examples/detector.gdml --backend python --serve
```

On Windows PowerShell, activate the environment with `.venv\Scripts\Activate.ps1`
instead. The package is not yet published to PyPI; install from this checkout.

The command exports the example, starts a local server and opens the viewer.
Drag to rotate, scroll to zoom, Shift-drag to pan and click a surface to inspect it.
Replace `examples/detector.gdml` with your own file to explore another geometry.

## Common workflows

### Export a portable HTML file

```bash
gdml-inspector detector.gdml --backend python --out exports/detector.html
```

Open the HTML directly in a WebGL-capable browser. It needs no network connection
or external assets. Add `--serve` to open it through a local server instead.
On a remote machine, add `--serve --no-browser` and forward localhost port 8765.

### Explore a larger detector

```bash
gdml-inspector detector.gdml --lazy --backend python \
  --out exports/detector.html --serve
```

Choose subsystems in the viewer to load them, or add `--default-load all` to load
everything initially. Keep the HTML and the **entire `detector.assets/` directory**
together, including binary chunks and JSON metadata. Lazy exports require HTTP;
they cannot fetch their assets from `file://`.

Grouping, quality and memory controls are described in the [user guide](docs/user-guide.md).
Lazy loading reduces browser work; Python still builds the export before serving it.

### Compare two geometries

```bash
gdml-inspector --diff nominal.gdml modified.gdml --report diff.json
```

Reports added, removed, changed, ambiguous and uncomparable placements, from the
parsed structure rather than from meshes: solid parameters including nested
sections and Boolean operands, material density and composition, and transforms.
Read the [comparison limits](docs/limitations.md#geometry-comparison)
before interpreting a result with no differences.

```bash
gdml-inspector --compare nominal.gdml modified.gdml --out compare.html
```

Shows the two geometries side by side in one HTML page. With **Link cameras**
on, orbiting, panning or zooming either view moves both; with **Link clipping**
on, a cut made in either view applies to both. **View: Overlay** draws both files
in one viewer, with each change's before and after visible together. The page also runs the
comparison above: a searchable change list with before/after values, status
colours in both views, and selection that highlights and frames a change on each
side.

### Export to glTF/GLB

```bash
gdml-inspector --gltf detector.gdml --backend python --out exports/detector.glb
```

Exports a hierarchical model with shared meshes for repeated volumes. Use a
`.gltf` extension for JSON plus a sibling binary file. See the
[export conventions](docs/limitations.md#geometry-export-gltfglb) for units and axes.

## Backends and fidelity

The bundled Python backend meshes eleven primitive solid types, including `xtru`, and computes
Boolean unions, subtractions and intersections from their meshes. Both backends expand
[common replicas, divisions, parameterised boxes and local file references](docs/limitations.md#repeated-placements-and-dependencies).
Every export reports how many placements it drew, approximated, could not mesh,
left out by choice or cut at a size budget; unsupported or approximated geometry
is also reported in diagnostics. An exported viewer does not guarantee complete
geometry fidelity.

For additional solid meshing, install the optional pyg4ometry backend:

```bash
python -m pip install '.[pyg4ometry]'
gdml-inspector detector.gdml --backend pyg4ometry --serve
```

The optional backend shares the same placement traversal limits. Without an
explicit `--backend`, the default `auto` selects pyg4ometry when available.
These meshes are intended for visual inspection, not authoritative geometry
validation or quantitative material maps.

See the [support and fidelity guide](docs/limitations.md#solid-support-and-fidelity)
and [diagnostic options](docs/user-guide.md#diagnostics-and-validation), including
`--report`, `--validate-only`, `--strict` and `--fail-on`.

## Saved views and sharing

**Save view** and **Load view** preserve camera, clipping, filters, selection and
appearance. Use `--view-state FILE` to embed a saved view in a new export.

Exports record their source digest and build settings. Add `--redact-paths` to
remove the absolute source path, and `--bundle out.zip` to package a lazy export.
See [sharing and reproducibility](docs/user-guide.md#saved-views-and-sharing)
for details.

## Python API

```python
from pathlib import Path
from gdml_inspector.api import Geometry

geometry = Geometry.load(Path("detector.gdml"), backend="python")
for placement in geometry.placements:
    mesh = geometry.solids[placement.solid]
    print(placement.path, placement.material, len(mesh.triangles))
print(geometry.bounds, geometry.diagnostics)
```

The public API exposes placements, shared meshes, bounds and diagnostics.
See the [API contract](docs/limitations.md#public-api-gdml_inspectorapi) for units,
world-space transforms and resource limits, and the [versioning policy](CHANGELOG.md).

## Documentation and contributing

- [User guide](docs/user-guide.md): viewer controls, export options and sharing.
- [Limitations](docs/limitations.md): supported constructs and fidelity caveats.
- [Architecture](docs/architecture.md) and [benchmarks](docs/benchmarks.md).
- [Roadmap](docs/roadmap/README.md) and [changelog](CHANGELOG.md).

For development, install [uv](https://docs.astral.sh/uv/getting-started/installation/)
0.13.6, then use the committed lockfile:

```bash
uv sync --locked
uv run --no-sync playwright install chromium
uv run --no-sync pytest
```

The default development environment includes testing, browser tests, linting,
typing, release, build and hook tools. See [contributing](docs/contributing.md)
for setup and checks, [testing](docs/testing.md) for browser prerequisites and
coverage, and [releasing](docs/releasing.md) for the release process.

## Acknowledgements

GDML Inspector originated from COCOA's two GDML viewers and now runs as an
independent package.
