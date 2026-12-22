# Reference validation against ROOT's TGeo GDML importer

[Documentation index](README.md) · [Testing](testing.md) · [Fidelity limits](limitations.md)

This documents a one-time, manual comparison of gdml-inspector's placement
conventions against an independent GDML reader, as called for by
[#1](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/1)'s
acceptance criteria ("a documented subset is compared against trusted
Geant4/TGeo or pyg4ometry references"). It is not part of the automated test
suite: gdml-inspector is dependency-free by design (see [testing.md](testing.md)),
and ROOT/Geant4 are not installed in that environment.

## Method

[`reference_validation/validate_against_root.py`](reference_validation/validate_against_root.py)
builds five small GDML fixtures, each mirroring one analytic regression
already in gdml-inspector's own pytest suite (one per placement convention
resolved across #1: physvol rotation inversion, named transform references,
assembly expansion, scale/reflection, and Boolean first-operand transforms).
For each fixture it:

1. Builds the scene with `gdml_inspector.geometry.GDMLSceneBuilder` directly
   (imported from source; no package install needed, since the base backend
   has no runtime dependencies).
2. Imports the same file with ROOT's `TGeoManager::Import()` and reads the
   global transform ROOT itself computed for the placed node (translation
   and rotation matrix), independently of any gdml-inspector code.
3. Projects ROOT's transform onto the same box's analytic bounding box using
   the standard AABB-of-a-transformed-box formula, and compares it to
   gdml-inspector's reported bbox.

Run it inside any environment with PyROOT available, for example:

```bash
source /path/to/a/checkout/with/setup_cvmfs.sh   # or any ROOT/PyROOT setup
python3 docs/reference_validation/validate_against_root.py
```

## Results

Run against ROOT 6.38.00 / PyROOT (CVMFS `LCG_109` view, 2026-11-08):

```
[PASS] physvol rotation inversion (90deg): gdml-inspector=[8.0, 14.0, 27.0, 12.0, 16.0, 33.0] root=[8.0, 14.0, 27.0, 12.0, 16.0, 33.0]
[PASS] named positionref resolution: gdml-inspector=[9.0, 18.0, 27.0, 11.0, 22.0, 33.0] root=[9.0, 18.0, 27.0, 11.0, 22.0, 33.0]
[PASS] assembly expansion: gdml-inspector=[9.0, -2.0, -3.0, 11.0, 2.0, 3.0] root=[9.0, -2.0, -3.0, 11.0, 2.0, 3.0]
[PASS] scale/reflection composition: gdml-inspector=[4.0, 18.0, 27.0, 6.0, 22.0, 33.0] root=[4.0, 18.0, 27.0, 6.0, 22.0, 33.0]
[PASS] Boolean first-operand firstposition (as given, not inverted): gdml-inspector=[-5.0, 0.0, 0.0] root=[-5.0, 0.0, 0.0]

All 5 checks agree with ROOT's TGeo GDML importer.
```

All five conventions agree with ROOT's independent GDML reader to floating-point
precision. This specifically confirms:

- **Rotation inversion** (#30): ROOT's own rotation matrix for the 90-degree
  case is `[[0,1,0],[-1,0,0],[0,0,1]]`, exactly `Rz(-90°)` — the same inverse
  this codebase applies in `placement_matrix()`.
- **Named transform references** (#31): a `positionref` resolves to the exact
  translation ROOT reports for the referenced `<define>` entry.
- **Assembly expansion** (#31): ROOT expands an `<assembly>`'s physvols
  relative to the assembly's own placement in its mother, the same convention
  `place_physvols()` uses; a cross-check this codebase had no way to make
  before this validation, since assemblies have no analogue in a flat
  placement tree.
- **Scale/reflection** (#32): ROOT reports the combined matrix as a
  reflection (`refl=1`, determinant -1) with the same `diag(-1, 1, 1)`
  component gdml-inspector's `scale_matrix()` produces, composed in the same
  order (scale, then rotation, then translation).
- **Boolean first-operand transforms** (#32): ROOT's `TGeoCompositeShape`
  applies a `firstposition` to its first operand exactly as given, not
  inverted — the same convention `solid_mesh()` uses, and distinct from the
  physvol rotation convention above.

## A caveat found while validating

ROOT's `TGDMLParse` (as of ROOT 6.38) silently drops an inline
`<position>`/`<rotation>`/`<scale>` element inside a `<physvol>` unless it
has a `name` attribute, logging `Position  not defined` and treating the
transform as absent (zero translation, identity rotation/scale). GDML does
not require a name on inline elements, and Geant4's own
`G4GDMLReadStructure` has no such restriction — nor does gdml-inspector's own
parser, which treats named and unnamed inline transforms identically. Every
fixture in the validation script names its inline transforms purely to work
around this ROOT-side limitation.

## What this does not cover

- Boolean meshing is not compared against ROOT here. It is checked
  separately: exact volumes on analytic fixtures (`tests/test_booleans.py`),
  agreement with pyg4ometry's own Boolean mesher
  (`tests/test_pyg4ometry_backend.py`), and a one-off comparison of all 397
  Booleans in a CMS geometry against pyg4ometry, with Monte Carlo
  winding-number volumes deciding disagreements; that comparison needs the
  CMS file and is not part of the test suite.
- Named `rotationref`/`scaleref` resolution, duplicate-definition warnings,
  and cyclic-reference rejection are exercised by gdml-inspector's own test
  suite but not independently re-verified against ROOT here, since they are
  either pure lookups (no new geometric convention to cross-check) or
  gdml-inspector-side safety nets with no ROOT equivalent to compare against.
- pyg4ometry was not used for this round; `TGeoManager::Import()` was readily
  available in the same environment and already gave an independent reader
  from a different codebase.

## Placement and solid coverage for issue #87

The redistributable fixtures in [test_placements.py](../tests/test_placements.py)
exercise repeated and external placements, definitions and failure cases.
They compare copy transforms, radial intervals, bounds and signed volume
with analytic values. The optional [orientation tests](../tests/test_solid_orientation.py)
also compare a scaled, translated triangular extrusion with an independently
constructed pyg4ometry solid.

A separate local check used the 42 GDML files in COCOA's
`COCOA/geometry_examples`, including the CMSSW 16_1_4 snapshots. These files
used ordinary physical placements. Their solid tags comprised eleven of the
primitives in the [support table](limitations.md#solid-support-and-fidelity)
and all three Boolean operations. The two full Run 4 snapshots accounted
for 3,804 `xtru` definitions.

Using the Python backend at fast quality, the check built up to 50 objects
per file, then called `solid_mesh` for every registered solid independent of
the traversal budget. All 121,449 primitive definitions produced positive
signed mesh volume. All 19,876 Boolean definitions returned a mesh without
the approximation fallback. These checks do not establish dimensional
accuracy or verify every placement in the multi-million-placement scenes.

For `Geantino.geometry.gdml`, standalone validation at fast quality and lazy
validation at medium quality both reached all 7,477 placements, drawing
7,402 and excluding 75 containers or world placements. To repeat the lazy
check from a checkout alongside COCOA, run

```bash
gdml-inspector --lazy ../cocoa-hep/COCOA/geometry_examples/Geantino.geometry.gdml \
  --backend python --quality medium --max-objects 8000 --max-vertices 5000000 \
  --validate-only --strict --report-format full --report geantino.json
```
