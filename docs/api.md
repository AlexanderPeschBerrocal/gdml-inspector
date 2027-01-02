# Python API

[Documentation index](README.md) · [Source](../src/gdml_inspector/api.py)

`gdml_inspector.api` is the supported entry point for reading geometry without
browser export, ROOT, Streamlit or Plotly. Importing it does not load pyg4ometry.
Select `backend="python"` to avoid optional dependencies during loading too.

## Load and inspect

```python
from pathlib import Path
from gdml_inspector.api import Geometry, world_triangles

geometry = Geometry.load(Path("examples/detector.gdml"), backend="python")
for placement in geometry.placements:
    mesh = geometry.solids[placement.solid]  # local-space mesh, shared by solid ref
    triangles = world_triangles(geometry, placement)  # transformed copy in mm
    print(placement.path, placement.material, len(triangles))
print(geometry.bounds, geometry.backend)
for diagnostic in geometry.diagnostics:
    print(diagnostic.code, diagnostic.message)
```

`Geometry.load(gdml, ...)` takes the file as a string or path object and these
keyword arguments:

| Argument | Default | Meaning |
| --- | --- | --- |
| `backend` | `"python"` | `python` or `pyg4ometry`; `auto` means `python` |
| `quality` | `"medium"` | `fast`, `medium`, `high` curve tessellation |
| `include_containers` | `False` | Include container volumes, except the world |
| `include_world` | `False` | Include the world volume, with or without `include_containers`. A world without any daughters is always included |
| `max_objects` | `100_000` | Whole-placement cap, 0 or more |
| `max_vertices` | `5_000_000` | Whole-object vertex cap, 0 or more |

`backend="pyg4ometry"` raises `ModuleNotFoundError` when it is not installed.

## Objects and units

| Type | Fields |
| --- | --- |
| `Geometry` | `placements`, `solids`, `diagnostics`, `bounds`, `source`, `backend` |
| `Placement` | `path`, `semantic_path`, `volume`, `material`, `solid`, `matrix` |
| `Mesh` | `triangles`, `solid_type` |
| `Bounds` | `min`, `max` coordinate triples |

All lengths are normalized to **millimetres**, including local mesh vertices,
placement translations, world triangles and bounds. `matrix` is a row-major 4×4
world transform with translation at `matrix[row][3]`. `world_triangles()` applies
it to the placement's shared local-space mesh. It does not mutate that mesh.

Without any placement, for example when nothing could be meshed, `bounds` is a
placeholder of -1 to 1 mm on each axis. Check that `geometry.placements` is not
empty before using it.

`path` identifies a physical placement; `semantic_path` strips regenerated
Geant4 address suffixes, but not an index such as in `cell10x20`. `volume` identifies a logical volume, `solid` a GDML
solid reference, and `material` a material name rather than a density/composition
record. See [placement-identity caveats](limitations.md#placement-identity-and-hierarchy).

Two placements with the same solid reference share the same `Mesh` object by
identity within a load. That reference is not a cache key across loads: backend
and quality can differ. The dataclasses are frozen, but nested dictionaries and
matrix lists are not deeply immutable; consumers should treat results as read-only.

The package is typed (`py.typed`), so mypy and other type checkers check calls of
this API and know the types of its results.

## Coverage and diagnostics

This API represents successfully meshed placements admitted by the build,
not every definition in the source XML. `solids` contains only references used
by those placements; unused definitions and operand-only Boolean refs need not
appear. Container/world flags affect that set. There is no full hierarchy API.

Budget rejection returns a truncated `Geometry` with a `limit-reached` diagnostic;
it does not raise. Check `geometry.diagnostics` before assuming completeness.
The [whole-object budget rules](limitations.md#rendering-and-size-limits) and
[GDML fidelity limits](limitations.md#parsing-and-placements) apply here too.
Diagnostic records include code, severity, category, construct, identifier,
backend, message and count.

## Errors and compatibility

The API uses ordinary exceptions rather than a custom hierarchy:

- `FileNotFoundError` / `OSError` for file access failures.
- `xml.etree.ElementTree.ParseError` for malformed XML.
- `ValueError` for an unknown `backend` or `quality` or a negative limit, and for
  invalid structures/references, cycles or excessive nesting.
- `ModuleNotFoundError` for a missing explicitly requested pyg4ometry backend.

Backend failures can also propagate; diagnostic fallback does not make every
invalid input recoverable. The library does not translate exceptions to CLI exit
codes or print a CLI report.

Python 3.10+ is supported. The [changelog](../CHANGELOG.md) defines the public API
compatibility policy and records migrations. Import from `gdml_inspector.api`;
HTML scene dictionaries, manifests and exporter mixins are internal interfaces.
