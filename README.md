<h1 align="center">
  <img src="https://raw.githubusercontent.com/AlexanderPeschBerrocal/gdml-inspector/main/docs/assets/logo-wordmark.svg" alt="GDML Inspector" width="480">
</h1>

<p align="center">
  <a href="https://github.com/AlexanderPeschBerrocal/gdml-inspector/actions/workflows/ci.yml"><img src="https://github.com/AlexanderPeschBerrocal/gdml-inspector/actions/workflows/ci.yml/badge.svg?branch=main" alt="Tests"></a>
  <a href="https://github.com/AlexanderPeschBerrocal/gdml-inspector/releases/latest"><img src="https://img.shields.io/github/v/release/AlexanderPeschBerrocal/gdml-inspector" alt="Latest release"></a>
  <a href="https://github.com/AlexanderPeschBerrocal/gdml-inspector/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-BSD--3--Clause-green" alt="BSD-3-Clause license"></a>
</p>

Interactive 3D viewer for Geant4 GDML detector geometries, running offline in
any web browser.

GDML Inspector turns a GDML file into a WebGL viewer you can explore and share.
It needs only **Python 3.10+**, with **no runtime dependencies**: ROOT, Geant4
and a JavaScript build toolchain are not required.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/AlexanderPeschBerrocal/gdml-inspector/main/docs/assets/screenshots/overview-light.png">
  <img src="https://raw.githubusercontent.com/AlexanderPeschBerrocal/gdml-inspector/main/docs/assets/screenshots/overview-dark.png" alt="A collider detector cut open in the viewer, with its hierarchy and the details of a selected part">
</picture>

*A synthetic detector, cut open with a phi wedge in the standalone viewer.*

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

The package is not yet published to PyPI. To try it with the bundled example, or to
use the development version, install it from a checkout:

```bash
git clone https://github.com/AlexanderPeschBerrocal/gdml-inspector.git
cd gdml-inspector
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install .
```

The optional `--backend pyg4ometry` needs
`python -m pip install '.[pyg4ometry]'`.

To install a release without a checkout, download the `.whl` file from the
[latest release](https://github.com/AlexanderPeschBerrocal/gdml-inspector/releases/latest)
and run `python -m pip install` with the path of that file, in a virtual
environment as above.

## Quick start

```bash
gdml-inspector examples/detector.gdml --serve
```

This exports the bundled example, starts a local server and opens the viewer.
Replace `examples/detector.gdml` with your own file to explore another geometry.

## Usage

The commands use the files in `examples/` and run in the checkout. With `--serve`,
press Ctrl+C to stop the server.

```bash
# Portable single HTML file (opens from file://, no network needed)
gdml-inspector examples/detector.gdml --out exports/detector.html

# Large detector: lazy export that loads subsystems on demand (needs HTTP).
# Choose layers or click Load all in the viewer, or add --default-load all.
gdml-inspector examples/detector.gdml --lazy --out exports/detector-lazy.html --serve

# Compare two geometries: a report of the changes (exit code 1: there are some)
gdml-inspector --diff examples/detector.gdml examples/detector-modified.gdml --report exports/diff.json

# The same as a page with both geometries side by side or overlaid
gdml-inspector --compare examples/detector.gdml examples/detector-modified.gdml --out exports/compare.html

# Export to glTF/GLB for other 3D tools
gdml-inspector --gltf examples/detector.gdml --out exports/detector.glb
```

```python
from pathlib import Path
from gdml_inspector.api import Geometry

geometry = Geometry.load(Path("examples/detector.gdml"), backend="python")
print(len(geometry.placements), geometry.bounds, geometry.diagnostics)
```

Every export reports what it drew, approximated or left out. The meshes are for
visual inspection, not authoritative geometry validation; see
[fidelity and limitations](https://github.com/AlexanderPeschBerrocal/gdml-inspector/blob/main/docs/limitations.md) before relying on a result.

## Documentation

The [documentation index](https://github.com/AlexanderPeschBerrocal/gdml-inspector/blob/main/docs/README.md) links all guides, including:

- [User guide](https://github.com/AlexanderPeschBerrocal/gdml-inspector/blob/main/docs/user-guide.md): viewer controls, export options, comparison and sharing.
- [Fidelity and limitations](https://github.com/AlexanderPeschBerrocal/gdml-inspector/blob/main/docs/limitations.md): supported GDML constructs and caveats.
- [Python API](https://github.com/AlexanderPeschBerrocal/gdml-inspector/blob/main/docs/api.md): placements, meshes, transforms and diagnostics.
- [Changelog](https://github.com/AlexanderPeschBerrocal/gdml-inspector/blob/main/CHANGELOG.md) and [roadmap](https://github.com/AlexanderPeschBerrocal/gdml-inspector/blob/main/docs/roadmap/README.md).

## Contributing

Bug reports and pull requests are welcome. See [contributing](https://github.com/AlexanderPeschBerrocal/gdml-inspector/blob/main/docs/contributing.md)
for the development setup and checks.

## License and acknowledgements

GDML Inspector is released under the [BSD 3-Clause License](https://github.com/AlexanderPeschBerrocal/gdml-inspector/blob/main/LICENSE).

It originated from COCOA's two GDML viewers and now runs as an independent package.
