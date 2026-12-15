# Fidelity and limitations

[Documentation index](README.md) · [User guide](user-guide.md)

GDML Inspector provides visual inspection, not full GDML conformance,
authoritative overlap checking or quantitative material maps. A successful export
or a clean diagnostic report does not prove that every source construct was
represented. See [testing](testing.md) and [independent reference validation](reference-validation.md)
for the checks performed and their scope.

## Parsing and placements

Ordinary nested `volume`/`physvol` placements and `assembly` groups are traversed.
Positions, rotations and scales can be inline or resolved through named
`positionref`/`rotationref`/`scaleref` definitions. Broken transform references
raise rather than silently using identity transforms.

| Construct | Current behaviour |
| --- | --- |
| `replicavol`, `divisionvol` | Diagnosed without expansion; the mother is still drawn as an approximation |
| `paramvol`, external `file` daughters | Diagnosed without expansion; the mother is treated as an unrendered container |
| Constants, variables and numeric expressions | Basic arithmetic, parentheses and selected math functions are evaluated without Python `eval`; unresolved expressions warn and use the attribute's default |
| `quantity`, `matrix` definitions | Not supported |
| Unknown length/angle units | `unknown-unit` error diagnostic and mm/rad fallback; strict export returns failure |
| Duplicate solid/volume/assembly/define names | Warning; the later definition wins |
| Cyclic references or nesting beyond 256 levels | Actionable error, including cyclic Boolean operand references |

Geometry lengths normalize to mm. Unitless angles default to radians. Physical
placement rotations use Geant4's inverse convention, with scale applied before
rotation. Boolean operand rotations are used as supplied, not inverted. The
[reference comparison](reference-validation.md) checks a subset of these conventions.

Both backends share this traversal. Installing pyg4ometry can improve a mesh but
cannot expand daughter constructs the local parser does not traverse.

### Solid support and fidelity

| GDML solid or operation | Python backend | pyg4ometry backend |
| --- | --- | --- |
| `box`, `trd`, `trap`, `polyhedra` | Exact planar boundaries | Tessellated when the reader/mesher supports the input and succeeds |
| `tube`, `cutTube`, `eltube`, `cone`, `polycone`, `torus` | Faceted curves, including partial sweeps and stepped polycones | Tessellated when supported and meshing succeeds |
| `union`, `subtraction`, `intersection` | Exact Boolean of the operand meshes, with both operand transforms | pyg4ometry's Boolean mesh; a failed mesh falls back to the Python result with a `pyg4ometry-fallback` diagnostic |
| Other solid tags | Omitted with `unsupported-solid-type` | Support depends on the installed backend and input; unsupported/fallback results are diagnosed |

All curved shapes are tessellations. `--quality` controls polygon resolution,
not a physical error tolerance. No pyg4ometry version is a guarantee of complete
support.

Lengths follow Geant4's GDML reader: `trd` and `trap` give full lengths (`z`,
`y1`, `x1`, ...), `eltube` gives its semi-axes `dx`, `dy` and half-length `dz`, and `polyhedra` radii are distances from the axis to the side
faces, with `numsides` counting the sides within `deltaphi`. Every primitive is a
closed surface wound outwards, which the Boolean mesher relies on.

### Boolean solids

The Python backend computes each Boolean from its operands' meshes with a
binary-space-partitioning mesher (`csg.py`). The result is exact for the meshes:
Booleans of planar solids are exact, and curved operands carry their own
tessellation error into the result. Split faces are re-joined so the surface
stays watertight and the feature-edge wireframe shows only real creases. A result
can have several times the triangles of its operands, which counts against
`--max-vertices`.

A Boolean is approximated, with a `boolean-approximated` warning, only when an
operand has no mesh (an unsupported solid type or a dangling reference): a union
then shows the operand surfaces that exist and a subtraction or intersection its
first operand. A Boolean over an approximated operand is itself counted as
approximated. An operand reference naming no solid is an error diagnostic,
reported even when traversal never reaches the Boolean. A Boolean whose result is
empty (for example, an intersection of disjoint operands) is a `boolean-empty`
warning in the `geometry` category, and its volumes are not drawn.

## Diagnostics

Diagnostics aggregate by code/construct/identifier; an occurrence count is not
a count or percentage of represented detector placements. Identifiers may be
raw solid/volume names, attribute keys or unknown-unit descriptions, rather than
resolved paths. Missing targets cannot always be linked into the hierarchy.
Standalone supports links for identifiable affected volumes/solids; lazy does not.

Unknown numeric values can still produce approximate geometry via defaults.
Inspect error, unsupported, backend, geometry and budget diagnostics together,
alongside the [completeness summary](#completeness). The
[CLI controls](user-guide.md#diagnostics-and-validation) allow stricter failure
policies, but `--reuse-assets` does not apply `--strict`, `--fail-on` or `--report`:
it refreshes the shell without rerunning the parser.

## Completeness

Standalone and lazy exports record a completeness summary (`meta.completeness`,
or `completeness` in the lazy manifest), print it on the command line and show it
above the diagnostics in both viewers. Each placement of a logical volume is
counted once, as:

| Status | Meaning |
| --- | --- |
| `represented` | Drawn with an exactly meshed solid (curved solids are still tessellated) |
| `approximated` | Drawn with an approximated solid, such as a Boolean missing an operand |
| `notMeshed` | Not drawn: unsupported solid, missing solid or empty Boolean result |
| `excluded` | Not drawn by choice: containers and the world, per `--include-containers` and `--include-world` |
| `truncated` | Not drawn because the object or vertex budget was reached |

Placements that traversal never reached after a budget stop count as
truncated: the known total comes from expanding the volume tree without meshing
it. Replica, division, parameterised and external-file daughters are listed by
tag instead, because their contents are unknown; with any of them, the known
total is a lower bound. Counts are placements, not volume or material: a yoke
and a sensor each count once. The summary describes the export, not what a
viewer has hidden or has not yet loaded. `--report` still writes the diagnostics
list alone.

## Geometry comparison

`--compare` shows the comparison in two standalone viewers side by side. It does
not use lazy exports, so each file must fit a standalone viewer's budget; the
change list lists placements beyond the budget but cannot draw them. The change
list shows at most 500 matches at a time. The overlay draws a placement whose
geometry is identical in both files once, as A's copy; an ambiguous or
uncomparable placement is drawn from both files and may flicker where the two
copies coincide.
It compares the parsed structure, so unsupported or unmeshable solids, world and
containers are all included and no budget applies. Remaining limits:

- Replica, division, parameterised and file daughters are not expanded: their
  declared parameters are compared as written (numbers evaluated, units kept as
  text), and the placements they would create are not. Affected pairs are
  uncomparable unless a parameter changed.
- Materials not defined in the file are compared by name only. A material
  defined in one file and external in the other is uncomparable.
- Solid attributes are classified by name as lengths, angles or dimensionless
  numbers. An attribute of a solid type the classifier does not know is treated
  as a length; this only matters when the two files use different units.
- Angle values are compared as numbers: `startphi="0"` and `startphi="360"` with
  `aunit="deg"` differ even when they describe the same solid.
- Orientation compares normalized columns of the world transform; scale compares
  column lengths. Rotation and reflection share one orientation category. The
  implementation does not report determinant/handedness changes separately or
  recover signed scale axes; general affine shear is not fully decomposed.
- Paths ignore regenerated address suffixes. Raw-path matches, identical
  content-and-transform matches and sole remaining candidates pair; anything
  else is reported ambiguous.
- Large geometries take time: two CMS files with 2.3 million placements each
  compare in about 2.5 minutes and 4 GB of memory.

A zero-difference result is proof of equivalence only for the compared fields and
only when the report is `complete`. Tolerances and exit codes are in the
[user guide](user-guide.md#compare-two-geometries).

## Geometry export (glTF/GLB)

glTF preserves a node hierarchy and shares meshes, but remains a visual mesh
interchange rather than a lossless GDML representation.

- Lengths convert from mm to metres; source axes are preserved without a Y-up
  remap. A consumer expecting a different up axis must rotate the scene.
- Meshes are non-indexed triangles without per-vertex normals. Consumers need
  flat shading or generated normals.
- Materials are double-sided, including for reflected placements. Triangle
  winding is not corrected per reflected placement.
- A failed solid has no mesh. Diagnostics remain available through `--report`;
  this mode does not expose `--strict` or `--fail-on`.
- Tests independently decode GLB/glTF and check the emitted structure. They do
  not replace validation in an external glTF validator or target application.

## Placement identity and hierarchy

The hierarchy and glTF nodes are keyed by placement path. Two anonymous sibling
`physvol` elements referencing the same logical volume can produce the same path
and collapse into one node. Give repeated siblings unique placement names.
Saved views also use paths; renaming placements can make entries stale.

Trees expand incrementally but do not use virtualized scrolling. A flat detector
with thousands of children still creates thousands of rows when expanded.
Metadata can describe unloaded layers, but cannot recover unexpanded GDML daughters.

## Inspection and rendering

- Picking always selects the frontmost eligible surface, including transparent
  or zero-opacity surfaces and wireframe-only geometry. There is no click-through
  cycling; use hierarchy selection or hide the obstructing shell.
- Declared solid parameters come from recognized top-level attributes, not a
  complete analytic solid description. Displayed values are rounded to three
  decimal places. Bounds describe tessellated geometry.
- Clipping removes fragments without caps or a plane-manipulation gizmo. On
  limited-precision GPUs, cut boundaries may wobble at detector scale.
- Feature edges classify mesh boundaries and creases at a fixed 30° threshold;
  they do not recover exact analytic/CAD edges.
- Weighted blended transparency is approximate, needs suitable float render
  targets, and has non-multisampled offscreen silhouettes. Unsupported hardware
  falls back to order-dependent drawing. User opacity affects final contrast.
- Lazy wireframe needs `OES_standard_derivatives`; without it, the control is
  disabled and saved wireframe-only views fall back to filled surfaces.
- Without `ANGLE_instanced_arrays`, lazy instanced chunks expand to baked data
  on load, preserving the picture at higher memory cost. Float32 transforms can
  introduce small position differences from baked double-precision preprocessing.
- The seven-colour palette repeats beyond seven materials. Per-placement colour
  overrides, interactive measurements and separate named filter collections are
  not implemented. Material names remain the primary identifiers.
- PNG dimensions are limited to 8192 per side or the GPU limit. A different
  output aspect ratio changes framing, and a lazy capture includes only loaded,
  visible geometry. The perspective scale bar applies at the camera target.

## Rendering and size limits

`--max-objects` and `--max-vertices` (API: `max_objects`, `max_vertices`) are hard
geometry caps in standalone, lazy, diff, glTF and API builds:

1. An object is admitted only if it fits whole; objects are never truncated.
2. The first object that does not fit ends depth-first placement traversal.
   Later smaller objects are not tried.
3. Rejection produces a `limit-reached` diagnostic naming the limit and placement.
   Exactly filling a cap without rejecting anything does not warn.

A solid larger than the total vertex budget is omitted; an object cap of zero
exports none. These caps do not bound XML parsing or total process memory.

Lazy `--chunk-vertices` is a target per part: a single oversized solid gets one
larger part rather than being split. `--memory-budget` counts open geometry
arrays (20 bytes per vertex plus 56 per object in its accounting), not the parsed
XML, hierarchy, metadata, or all Python overhead. Completed parts spill to disk;
metadata still grows with placement count. Lazy means browser loading on demand,
not server-side meshing on demand.

Instancing shares meshes only within a chunk, for matching solid reference and
colour. Standalone HTML is not instanced. Automatic levels of detail and mesh
sharing across lazy chunks are not implemented. Fine grouping reduces sharing.

The browser's GPU budget is an estimate of buffers. It evicts hidden layers only;
visible geometry can exceed it. Requests already downloaded cannot be interrupted
mid-parse, although unwanted results are discarded. Retries are manual.
See [large-export controls](user-guide.md#control-large-exports) and
[measured performance](benchmarks.md) for practical tradeoffs.

## Export compatibility

Regenerate old exports to obtain new capabilities:

| Export data | Compatibility limits |
| --- | --- |
| Lazy chunk v1, no placement IDs | Geometry can render, but hierarchy, picking, placement visibility and appearance controls are unavailable |
| Lazy v1–v3 | No feature-edge masks; wireframe uses all triangle edges |
| Older manifests without `solidTypes` | Solid-type filter list is unavailable until re-export |
| Metadata before sharding | Current viewers can read the original single-file placement metadata |
| Saved view version 1 | Supported; missing optional fields leave those settings unchanged; unsupported newer versions are rejected |
| HTML schema before 2 | Displays with a compatibility notice; asset reuse requires a rebuild |
| Newer unsupported HTML schema | Refused with guidance to update |

Lazy assets require HTTP, and browser digest checking requires `crypto.subtle`
(normally HTTPS or localhost). Reuse verifies assets on the Python side too.
Saved views skip unknown paths/materials/layers and report them; layer grouping
changes can invalidate saved layer names. Binary layout and metadata details
belong to [export formats](export-formats.md). The public Python contract is in
[the API guide](api.md); internal scene dictionaries are provisional.
