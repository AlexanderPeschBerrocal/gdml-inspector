<h1 align="center">
  <img src="docs/assets/logo-wordmark.svg" alt="GDML Inspector" width="480">
</h1>

<p align="center">
  <a href="https://github.com/AlexanderPeschBerrocal/gdml-inspector/actions/workflows/ci.yml"><img src="https://github.com/AlexanderPeschBerrocal/gdml-inspector/actions/workflows/ci.yml/badge.svg?branch=main" alt="Tests"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-blue" alt="Python 3.10+">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-BSD--3--Clause-green" alt="BSD-3-Clause license"></a>
</p>

Interactive 3D viewer for Geant4 GDML detector geometries, running offline in
any web browser.

GDML Inspector turns a GDML file into a WebGL viewer you can explore and share.
It needs only **Python 3.10+**, with **no runtime dependencies**: ROOT, Geant4
and a JavaScript build toolchain are not required.

![The bundled example detector with a cutaway and its physical-volume hierarchy](docs/assets/viewer-preview.png)

*The bundled example, shown with a phi cutaway in the standalone viewer.*

## Features

- **Explore:** orbit, pan, zoom, axis views, orthographic projection and a scale bar.
- **Inspect:** click a component to see its material, solid parameters and transforms;
  search the volume hierarchy and hide, isolate or focus a subtree.
- **Look inside:** clipping planes and phi wedges, transparency and feature-edge wireframes.
- **Present:** editable material colours and opacity, display presets and PNG screenshots.
- **Share:** offline exports, saved views and reproducible bundles with source provenance.
- **Compare and reuse:** structural geometry diffs, a side-by-side compare page,
  glTF/GLB export and a Python API.

## Installation

The package is not yet published to PyPI; install it from a checkout:

```bash
git clone https://github.com/AlexanderPeschBerrocal/gdml-inspector.git
cd gdml-inspector
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install .
```

For additional solid meshing, install the optional backend with
`python -m pip install '.[pyg4ometry]'`.

## Quick start

```bash
gdml-inspector examples/detector.gdml --backend python --serve
```

This exports the bundled example, starts a local server and opens the viewer.
Replace `examples/detector.gdml` with your own file to explore another geometry.

## Usage

```bash
# Portable single HTML file (opens from file://, no network needed)
gdml-inspector detector.gdml --out exports/detector.html

# Large detector: lazy export that loads subsystems on demand (needs HTTP)
gdml-inspector detector.gdml --lazy --out exports/detector.html --serve

# Compare two geometries: structural report, or side-by-side/overlay page
gdml-inspector --diff nominal.gdml modified.gdml --report diff.json
gdml-inspector --compare nominal.gdml modified.gdml --out compare.html

# Export to glTF/GLB for other 3D tools
gdml-inspector --gltf detector.gdml --out exports/detector.glb
```

```python
from pathlib import Path
from gdml_inspector.api import Geometry

geometry = Geometry.load(Path("detector.gdml"), backend="python")
print(len(geometry.placements), geometry.bounds, geometry.diagnostics)
```

Every export reports what it drew, approximated or left out. The meshes are for
visual inspection, not authoritative geometry validation; see
[fidelity and limitations](docs/limitations.md) before relying on a result.

## Documentation

The [documentation index](docs/README.md) links all guides, including:

- [User guide](docs/user-guide.md): viewer controls, export options, comparison and sharing.
- [Fidelity and limitations](docs/limitations.md): supported GDML constructs and caveats.
- [Python API](docs/api.md): placements, meshes, transforms and diagnostics.
- [Changelog](CHANGELOG.md) and [roadmap](docs/roadmap/README.md).

## Contributing

Bug reports and pull requests are welcome. See [contributing](docs/contributing.md)
for the development setup and checks.

## License and acknowledgements

GDML Inspector is released under the [BSD 3-Clause License](LICENSE).

It originated from COCOA's two GDML viewers and now runs as an independent package.
