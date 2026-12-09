# Current capabilities and limitations

GDML Inspector provides standalone and lazy browser viewers derived from COCOA,
with shared inspection controls. It does not establish full GDML conformance.
Inspect the warnings and compare important geometry against a trusted source before drawing conclusions from a rendered alignment; see
[reference-validation.md](reference-validation.md) for one such comparison,
run once against ROOT's TGeo GDML importer.

The [testing guide](testing.md) describes independently verified operations
and regressions for previously tracked gaps. A passing suite is not a claim
of general GDML conformance.

## Parsing and placements

- Pure Python tessellates numeric `box`, `tube`, `cutTube`, `cone`, `trd`,
  `trap`, `polycone`, `polyhedra`, and `torus` solids. These are surface
  approximations; partial/degenerate configurations may need additional
  validation against Geant4. `union` concatenates operand surfaces without
  clipping, while `subtraction` and `intersection` show the transformed first
  operand. All three are explicitly reported as approximations. Other solid
  types are skipped with warnings. The optional pyg4ometry backend can mesh
  additional solids and perform Boolean operations, but failures may fall back
  to the Python approximation and are reported in diagnostics.
- Ordinary nested `volume`/`physvol` placements and `assembly` groups are
  traversed, with an assembly's physvols placed relative to its own placement.
  `replicavol`/`paramvol`/`divisionvol`/`file` daughters are reported with a
  warning but not expanded; a replica or division still draws its mother as
  an approximation of the whole, while a parameterised or external daughter
  hides its mother as an unrendered container, like any other container
  volume.
- Positions, rotations, and scales are read inline or resolved by name through
  `positionref`/`rotationref`/`scaleref` against `<define>`; a broken
  reference raises rather than silently using the identity transform. A
  numeric attribute that is not a plain literal is evaluated as a GDML
  expression (named `<constant>`/`<variable>` references, `+ - * / % ^`,
  parentheses, and a small set of math functions, including the predefined
  `pi`) without using Python's `eval`; one that still cannot be evaluated is
  reported with a warning and falls back to its default like any other
  unparseable value. `<quantity>`/`<matrix>` defines are not supported.
  Unknown geometry length/angle units emit an `unknown-unit` error diagnostic
  with the assumed mm/rad fallback. Ordinary inspection exports retain that
  fallback; `--strict` rejects the input. Material density units are not
  interpreted as geometry units.
- Physvol placement rotation uses Geant4's inverse convention, reconciled with
  ROOT Explorer and independently confirmed against ROOT's own GDML importer
  (see [reference-validation.md](reference-validation.md)); an optional
  scale, typically a reflection, is applied before it. Angles without an
  aunit/unit default to radians, per the GDML schema, for both rotations and
  solid-angle parameters. A Boolean solid's optional `firstposition`/
  `firstrotation` and its second operand's `position`/`rotation` both use the
  rotation as given, not inverted.
- A duplicate solid/volume/assembly/`<define>` name is reported with a
  warning, but the later definition still wins; there is no multi-definition
  indexing like ROOT Explorer's segmented-detector lookup. A cyclic
  volume/assembly reference, excessive nesting, or a cyclic Boolean solid
  `first`/`second` operand reference, each bounded at 256 levels, raises an
  actionable error instead of exhausting the Python call stack.
- The optional pyg4ometry backend can improve solid meshes while still using
  these local placement rules. A successful export is not a fidelity guarantee.

### Solid support and fidelity

| GDML solid or operation | Python backend | pyg4ometry backend |
| --- | --- | --- |
| `box`, `trd`, `trap`, `polyhedra` | Planar boundaries are represented directly by triangles | Tessellated by pyg4ometry when supported and meshing succeeds |
| `tube`, `cutTube`, `cone`, `polycone`, `torus` | Curved surfaces are faceted; `polycone` steps and partial sections are approximations | Tessellated by pyg4ometry when supported and meshing succeeds |
| `union` | Both transformed operand surfaces are shown without clipping overlapping faces | Boolean mesh is attempted; a failure falls back with diagnostics |
| `subtraction`, `intersection` | Only the transformed first operand is shown, with an approximation diagnostic | Boolean mesh is attempted; a failure falls back with diagnostics |
| Other solid tags | Omitted with an `unsupported-solid-type` diagnostic | Reader/mesher support varies; fallback or unsupported results are diagnosed |

All curved-surface rows are tessellations, not analytic surfaces. The optional
backend's support is determined by the installed pyg4ometry version and each
solid's meshing result; it is not a guarantee that every Geant4 solid or
Boolean will succeed.

## Diagnostics

- Every warning is also a structured diagnostic (code, severity, category,
  construct, identifier, backend, occurrence count) in `meta.diagnostics`,
  with per-severity/per-category totals in `meta.diagnosticSummary`.
  `meta.warnings` keeps its original human-readable strings for
  compatibility. `--strict` (optionally widened with `--fail-on`),
  `--report`, and `--validate-only` read this from the CLI. Both browser
  viewers now render this structured list directly (filterable by severity
  and category, with a JSON download button), instead of only the older
  flattened `meta.warnings` strings.
- "Show in hierarchy" (standalone viewer only; the lazy diagnostics panel has
  no such link yet) is derived purely client-side from a diagnostic's `code`
  and (for `duplicate-definition`) `construct` -- not every diagnostic
  names something that still exists as a placement or solid (an
  unresolvable numeric expression's identifier is an attribute key, and a
  missing-reference diagnostic names something that was never placed), so
  only `unsupported-daughter` (a volume name) and
  `missing-solid-reference`/`boolean-approximated`/
  `unsupported-solid-type`/`pyg4ometry-fallback`/`duplicate-definition`
  with `construct=="solid"` (a solid ref) offer a link.
- `--strict`/`--fail-on`/`--report` are not applied by `--reuse-assets`,
  which only rewrites the HTML shell around existing binary chunks without
  re-parsing the source GDML.
- A diagnostic's `identifier` is the raw GDML name/ref/attribute key (for
  `unknown-unit`, a combination of name, unit attribute, value and assumed unit), not a
  resolved placement path; several physvols sharing one broken reference
  aggregate into a single diagnostic with a count, not one per placement.

## Geometry comparison

- `--diff` is a CLI/JSON reporting tool only; there is no synchronised
  side-by-side viewer, camera sync, or overlay rendering (the UI half of
  issue #9). It always compares the entire structure
  (`include_containers`/`include_world` are not exposed as flags for this
  mode, unlike the viewer exports) since hiding containers would hide real
  structural differences.
- A placement's rotation and reflection are reported together as a single
  `orientation` change. The implementation compares the normalized columns of
  the composed world transform; `scale` reports column-length changes only.
  It does not separately report handedness or recover the original signed
  scale axes. A determinant can distinguish a handedness change, but this is
  not exposed as a separate comparison category.
- Dimension comparison reads the recognized numeric attributes on each solid
  element via `solid_params()`, normalized to mm/radians (with `numsides`
  dimensionless). This includes attributes of the additional supported
  primitives, not just boxes, tubes and cones. It does not recursively compare
  child elements such as polycone/polyhedra `zplane` sections, or referenced
  solid definitions. Boolean operands and their transforms are not compared;
  matched Boolean solids are reported as a comparison limitation. Material
  comparison checks the material reference name, not density or composition.
  A zero-difference result therefore does not establish semantic equivalence
  of every GDML construct.
- A placement that failed to mesh at all (missing solid reference,
  unsupported solid type) is invisible to the comparison the same way it is
  invisible to a normal export; it surfaces only indirectly, through each
  source's own diagnostics folded into the report's `limitations`.
- Matching is by placement path with address suffixes stripped from every
  segment, falling back to the sole remaining candidate when exactly one is
  left unmatched on each side; anything less certain is reported ambiguous,
  never guessed. It cannot tell two placements apart that are identical in
  every GDML-visible respect (same semantic path, same raw path, same
  properties) beyond reporting them as such.

## Geometry export (glTF/GLB)

- `--gltf` builds a true node hierarchy (each GDML placement is a glTF node
  nested under its parent) rather than the flat world-space scene the other
  two exporters produce, so a repeated logical volume shares one glTF mesh
  by reference instead of being baked into world space once per placement.
- There is no `gltf-validator`/`pygltflib` dependency available in this
  project's offline, dependency-free environment. Correctness is instead
  covered by an independent test-side GLB/glTF decoder (`tests/test_gltf.py`,
  mirroring `tests/test_chunks.py`'s own precedent for this project's custom
  binary chunk format) plus a hand-written check of the specific
  required-field subset this exporter emits. Neither is a substitute for
  running the output through the official Khronos validator or a real
  viewer (Blender, three.js) before relying on it downstream.
- GDML's conventional Z-up axes are exported as-is; there is no axis remap
  to glTF's typical Y-up convention. glTF does not strictly mandate Y-up,
  and remapping risks a handedness bug for comparatively little benefit, so
  this is a deliberate choice, not an oversight. A consumer expecting Y-up
  must rotate the scene itself.
- No per-vertex normals are emitted; every mesh is non-indexed triangle
  soup (`mode: TRIANGLES`, no `indices` accessor), matching how every other
  exporter here already produces flat triangle data. Viewers are expected
  to flat-shade or auto-generate normals, consistent with this project's
  already-faceted meshes.
- Every material is marked `doubleSided: true` unconditionally, since a
  GDML `<scale>` reflection flips triangle winding with no compensating
  normal and most viewers would otherwise back-face-cull or badly light a
  mirrored mesh; this trades a small render-cost increase for correctness
  on every mesh, not just reflected ones.
- A solid that fails to mesh (unsupported type, missing reference) gets no
  glTF mesh at all, same as the other exporters; the diagnostic is still
  recorded and reachable through `--report`, `--strict`/`--fail-on` are not
  exposed for this mode.
- Nodes are keyed by placement path. Two anonymous `<physvol>` elements (no
  `name` attribute) referencing the same volume under the same mother fall
  back to an identical path (the referenced volume's own name) and collide
  into a single node, silently merging what should be two placements. Real
  Geant4-generated GDML always auto-names placements uniquely (a pointer-
  suffixed name per placement), so this only affects hand-written fixtures
  with deliberately anonymous, repeated siblings.

## Physical-volume hierarchy

- Both viewers share one tree component (`tree.js`). The lazy viewer builds it
  from `placements.json`, on demand ("Load hierarchy", or automatically on the
  first pick), so it lists every placement including those whose layer is not
  loaded; its paths and order equal the standalone tree's for the same input.
  Row click selects (with the inspector, and a highlight when the geometry is
  shown), Focus frames the subtree, and search covers names, paths and solid
  refs.
- **Hide and isolate work in lazy too**, per placement or subtree, through a
  per-vertex visibility buffer built from the chunk ids. It applies to drawing
  and picking alike, survives unloading and reloading a layer, applies to a
  layer loaded later, and hiding the selection clears it. Costs: a private copy
  of each loaded chunk's ids (4 B/vertex of browser memory) plus 1 B/vertex on
  the GPU; recomputing after a change took about 30 ms for 4.4 million
  vertices. Chunks from a v1 export have no ids, so nothing in them can be
  hidden (the hierarchy is unavailable for such exports anyway). Hidden and
  isolated placements save by path and carry across viewers.
- A flat world is a flat tree: the real COCOA geometry has about 7,200
  placements directly under the world, so expanding it renders that many rows
  (about 0.7 s here). There is no virtualised scrolling.
- Shares the glTF exporter's path-keying limitation above: two anonymous,
  identically-unnamed placements of the same volume under the same mother
  collide into one tree node.
- The tree expands incrementally (an unexpanded subtree adds no rows to the
  DOM) rather than using virtualised/windowed scrolling, which the
  underlying roadmap issue allows as an alternative for large trees.
- Hide/isolate combine with the object filters below (AND): an object is
  shown only if the filter selects it and the hierarchy does not hide it.

## Object filters (both viewers)

One filter model (`filters.js`) and panel serve both viewers, so the same
filter selects the same placements in each (tested on the same scene).

- **Composition:** search, exclude, solid type and materials combine with AND.
  A placement is included unless its material is switched off; `exclude` beats
  everything else; "Invert selection" complements the final result. Hide/isolate
  from the hierarchy then apply on top.
- **Matching is literal**, case-insensitive substring matching, on original
  identifiers (Geant4 address suffixes kept) and their suffix-stripped forms.
  A term may be scoped with `material:`, `volume:`, `name:`, `path:`, `solid:`
  or `type:`; any other text, including an unknown `prefix:` and regex
  characters, is a plain substring. `path:` and `name:` tell two placements of
  one logical volume apart; `volume:` matches both. There is no regex or
  wildcard mode yet; one would have to be an explicit opt-in.
- **Materials are matched by name**, never by rendering colour; the toggles are
  exact, the search is substring (so `material:G4_Fe` also matches `G4_Fe2`).
- **No geometry needed.** The lazy viewer evaluates filters from
  `placements.json` (fetched and digest-checked on first use) and never
  fetches a chunk to do so; a filter can match placements whose layers are not
  loaded. The panel reports "matched of total" and "shown" separately and
  explains an empty result (nothing matches, or matches are hidden/not loaded).
- Changing or resetting a filter clears a selection that it filters away.
- The standalone text search is now a defined set of fields (path, name,
  volume, material, solid, solid type) instead of any substring of the object's
  JSON, so numbers such as bounding-box values no longer match.
- Lazy exports made before this change have no `solidTypes` in the manifest,
  so the solid-type menu is empty until re-exported (other filters work).
- Not done: optional user-defined subsystem groups or a sidecar configuration
  (the lazy layer heuristics are unchanged), and saved selections other than
  as part of a saved view.

## Clipping (both viewers)

- One shared definition (`assets/clipping.js`) drives both viewers, so the same
  settings keep the same region in standalone and lazy exports. Positions are
  global coordinates in mm, the normalised geometry unit.
- Phi wedge: global azimuth `atan2(y, x)` in `[start, start + width]`,
  counter-clockwise about +z, bounds inclusive, wrapping across +-180 degrees;
  `remove` drops the wedge, `keep` keeps only it. Width is 1-359 degrees.
- Planes: `x/y/z >=` keeps the coordinate above the value and `x/y/z <=` below
  it (a pair is a slab); the arbitrary plane keeps `n.p >= offset` with `n`
  normalised (a zero normal is ignored). **The kept region is the intersection
  of the phi condition and every enabled plane.**
- **Cuts are open, not capped.** Clipping discards fragments of the surface
  mesh; nothing fills the cut, so a cut view shows surfaces only and is not a
  quantitative solid section. The panel says so.
- Clipping applies to filled surfaces, the wireframe overlay, selection
  highlighting and picking alike in both viewers.
  The coordinate axes are never clipped.
- There is no visible plane gizmo. Both viewers save and restore the full
  clipping state through Save view / Load view and `--view-state FILE`.
- Fragment precision is `highp` where the GPU provides it; on a GPU that only
  has 16-bit `mediump`, plane edges can wobble by a fraction of a millimetre at
  detector scale.
- The two exporters still default to different tessellation quality (`--lazy`
  to `fast`, standalone to `medium`), so the same circles are drawn as
  different polygons; pass the same `--quality` to compare them exactly.

## Saved view state (both viewers)

"Save view" writes a `<name>.view.json` sidecar; "Load view" reads one; and
`--view-state FILE` (both modes) embeds one as the initial view (in lazy mode
it wins over `--default-load`). The file is versioned (`format`, `version: 1`)
and records: camera (yaw, pitch, distance, pan, up, view centre), the
projection (perspective or orthographic, fixed 45 degree field of view), opacity,
axes, the full clipping state, and the geometry it was saved for (schema
version, input sha256, filename). Both save the object filters (search,
exclude, solid type, materials, invert), hidden and isolated placements, the
selected placement and the hierarchy tree's expansion and search. Both save the wireframe
overlay, feature/all-edge mode, theme, custom background, filled-surface
visibility, order-independent transparency toggle and presentation preset;
lazy adds the selected subsystem/layers and "unload hidden". Both save the palette, material colour/opacity overrides and placement
opacity overrides in an optional `appearance` section.

- **Stable identifiers:** placements are stored by path and layers by
  subsystem/layer name, never by numeric id, so a view survives a re-export.
  Entries that no longer exist (placement, material, solid type, layer) are
  skipped and listed by name in the viewer, and a view saved for a different
  input digest is flagged as possibly stale; everything that still exists is
  restored. `--view-state` also prints that warning at export time.
- **Deterministic and never half-applied:** a file is validated completely
  first; any error (not JSON, wrong format, newer or invalid version, bad
  camera/projection/display/appearance/clipping/filters) rejects it with the reason and
  changes nothing. Applying resets every section the file covers before
  setting it, so loading the same file always produces the same view (a saved
  view loaded into a fresh page re-saves to an identical file). Unknown keys are
  ignored with a warning.
- **Versions:** only version 1 exists, so there is nothing to migrate yet; the
  validator has a migration table, and a newer file is refused with guidance to
  update gdml-inspector or re-save.
- **Across viewers:** a view loaded in the other viewer applies what both
  share (camera, projection, opacity, appearance, axes, clipping, filters, hierarchy) and
  says what it ignored (layers in standalone).
- **Not saved:** the diagnostics filters and the scroll
  position of the hierarchy tree. Lazy layer names come from this
  tool's heuristic classification, so a changed classification can make a layer
  unknown; it is reported as such.

## Object picking and the placement inspector

- Both viewers share one picker (`picking.js`) and one inspector panel
  (`inspector.js`). The standalone viewer reads placement data from the
  embedded metadata; the lazy viewer loads the compact `placements.json` index
  on demand for picking, hierarchy, filters, appearance edits or saved state.
  Bounds and transforms are fetched separately from the selected placement's
  detail shard; older exports with a single metadata file remain readable.
  Digests are checked when the browser provides `crypto.subtle`. Index failures
  leave geometry rendering available and a later attempt retries; shard
  failures affect the details that need that shard.
- Lazy picking sees only loaded, visible chunks, under the active clipping:
  an unloaded layer neither can be picked nor hides what is behind it.
  Selection is by object id, so it survives unloading and reloading the
  object's layer; while the layer is unloaded the inspector still shows the
  placement's metadata (fetching its detail shard when needed) and marks the
  geometry as not shown.
- A lazy export made before chunk format v2 (v1 chunks, no `placements.json`)
  still renders; picking is reported as unavailable and asks for a re-export.
- Lazy clicks that move more than a few pixels count as a drag, not a pick.
- Both viewers synchronize selection with the hierarchy and provide Focus and
  Isolate actions. The lazy hierarchy loads on demand and reveals the selected
  placement; focus fetches the bounds it needs. Diagnostic-to-hierarchy links
  remain standalone-only, as described under Diagnostics.
- Translucency: opacity is display-only. A click selects the frontmost
  surface under the cursor even when it is drawn translucent; there is no
  click-through for translucent shells (hide or isolate the shell instead).
- Measured on the real COCOA export (4.4 million vertices, all layers loaded)
  in headless Chromium with *software* WebGL: one pick (a full id-buffer pass
  plus readback) took about 0.2 s, and the first selection (placement fetch
  excluded, tree built, inspector filled) about 0.7 s. Hardware GPU performance
  has not been established by this measurement; the cost scales with the loaded vertex count, not the placement count.
- Placement ids are encoded in 24 bits in the picking pass (about 16.7 million
  objects), far above the vertex budgets this tool accepts.
- Highlighting is a colour tint on the selected object's own surface, not
  a drawn outline -- WebGL1 has no single inexpensive pass for true
  silhouette outlining without a stencil buffer or extra geometry, and a
  tint is sufficient to show what is selected.
- A solid's declared parameters come from its own numeric GDML attributes
  (`solid_params()`); a Boolean solid (`union`/`subtraction`/
  `intersection`) has none of its own and shows an explicit "no
  parameters" note in the inspector rather than inventing dimensions for
  it, consistent with how Boolean solids are already approximated
  elsewhere (see "Geometry export" above and the parser section).

## Public API (`gdml_inspector.api`)

- All lengths are millimetres, this project's native/unconverted GDML
  unit; `Mat4` is row-major with translation at `matrix[row][3]`, the same
  convention `geometry.py` already uses internally.
- `Geometry.placements` contains only placements that actually rendered;
  `include_containers`/`include_world` control which, exactly as for every
  other export mode. `Geometry.solids` is not a 1:1 reflection of every
  `<solid>` in the source GDML, only of solids actually used by a rendered
  placement; a Boolean solid's operand-only refs and solids behind a
  hidden container never appear. Two placements sharing a GDML solid ref
  share the same `Mesh` object by identity, but only meaningfully within
  one `Geometry.load()` call — quality and backend are fixed per load, so
  it is not a cross-call cache key.
- `max_objects`/`max_vertices` truncate silently with a `"limit-reached"`
  diagnostic, like every other export mode; they do not raise.
  `Geometry.load()` otherwise raises the same `ValueError` cases
  `parse()`/`traverse()`/`place_physvols()`/`solid_mesh()` already raise
  elsewhere (cyclic references, excessive nesting, missing
  `<solids>`/`<structure>`), plus the natural `FileNotFoundError`/`ParseError`
  for a bad path, and `ModuleNotFoundError` for an explicitly-requested but
  missing pyg4ometry
  backend. There is no custom exception hierarchy.
- This module is the repo-local half of issue #12 only. It does not
  include a ROOT Explorer adapter, shared fixtures proving parity between
  Inspector exports and such an adapter, or any cross-repository release/
  dependency policy — those are explicitly deferred to a separate change
  in ROOT Explorer's own repository, per the issue's own text.

## Static type checking

- mypy's scope is `src/gdml_inspector`, not `tests/`. It covers the core
  scene model precisely (`geometry.py`'s `Scene.objects`/`to_dict()`,
  typed via `ObjectDict`/`SceneDict`/`DiagnosticDict`) and `diff.py`'s own
  consumption of that same shape, but not every dict this project produces:
  `lazy.py`'s manifest/chunk-entry dict and `diff.py`'s own comparison-
  report dict (`build_report()`'s return value) are a different, separate
  shape from `scene.objects` and remain `dict`/`dict[str, object]` — a
  deliberately deferred next slice of issue #16, not an oversight.
- The three exporter mixins (`DiffMixin`, `ApiMixin`, `LazyBuilderMixin`)
  rely on the final multiply-inherited class to supply `GDMLSceneBuilder`'s
  members; see [architecture.md](architecture.md) for how each is typed
  without a runtime behavior change. A fully structural fix (a `Protocol`-
  based common base for all exporter mixins) would be more "correct" but is
  real design work spanning every exporter module — out of scope here.
- pyg4ometry ships no inline types or stubs; the one `[[tool.mypy.
  overrides]]` entry for `pyg4ometry.*` is the only suppression in the
  config, and installing the `typing` dependency group never installs
  pyg4ometry itself.

## Presentation (both viewers)

- **Presets** share one definition in both viewers: Opaque = fill on, wireframe
  off, 100% opacity and OIT off; Translucent = fill on, wireframe off, 45% opacity
  and OIT on when available; Wireframe = fill off, wireframe on, 100% opacity
  and OIT off. Each sets material opacity to 100% and removes placement opacity
  overrides while retaining colour overrides and the palette. Camera, clipping,
  filters, hierarchy visibility, selection and background are unchanged.
- Fill visibility and the OIT checkbox are now saved with the preset name in
  view-state version 1. Manual changes to opacity, fill, wireframe, OIT or
  appearance mark the preset Custom. Older saved views leave new fields alone;
  earlier viewer exports need to be regenerated to support wireframe-only views.
  Picking still tests full solid surfaces even when only their lines are drawn.
- Lazy wireframe-only mode needs `OES_standard_derivatives`; its preset is
  disabled without that extension. A saved wireframe-only view loaded without
  the extension falls back to fill with a warning. Presets need placement
  metadata to reset material opacity; older v1 lazy exports disable them.

- **Background** can follow the panel theme (the default) or use a custom hex
  colour, independently of the theme. It round-trips through the optional
  `display.background` field in view-state version 1. Older views leave it
  unchanged; invalid modes/colours reject the entire view before applying it.
- Custom backgrounds use whichever of black/white has the greater luminance
  contrast for highlight and wireframe ink (at least 4.5:1 before user opacity
  and antialiasing). Theme backgrounds retain the existing gold highlight and
  light/dark wireframe colours. Explicit white/black screenshots adapt the ink
  to their output background; transparent screenshots retain the view's ink
  identically in both alpha-recovery passes. User opacity still affects the
  final contrast of translucent geometry.
- Screenshot **Current view** uses the actual canvas background by default.
  Background edits do not fetch lazy metadata or geometry chunks.

- **Material appearance**: backend colours remain the initial palette. The
  optional seven-colour Okabe–Ito palette helps distinguish common colour vision
  deficiencies; it repeats after seven materials and is not a guarantee of
  contrast against every background. Explicit material colour edits take
  precedence over the palette. Resetting a material returns it to that palette;
  resetting all appearance restores backend colours and alpha.
- Material and selected-placement opacity overrides are fractions in [0,1].
  A placement override wins over the material override, which wins over backend
  alpha; the result is multiplied by global opacity. Overrides remain attached
  to placement paths when selection changes or a filter hides the placement.
  Picking continues to select the frontmost eligible surface, even at zero
  opacity. Material colours in filter swatches and screenshot legends follow
  edits; legends show material colours rather than individual placement alpha.
- Appearance is saved as an optional section of view-state version 1. Older
  saved views without it leave appearance unchanged. Earlier viewer exports
  ignore the new section with a warning; re-export to obtain the controls.
  Unknown materials/paths are reported and skipped. Lazy v1 chunks without
  placement IDs cannot be restyled and the controls are disabled. Editing lazy
  appearance fetches the compact index, not detail shards or unloaded chunks.
  Instanced chunks add a 4-byte colour attribute per instance while overrides
  are active, included in the GPU estimate/budget; resetting releases it.

- **Wireframe overlay and light/dark theme** are in both viewers with the same
  controls, and both are saved in and restored from view-state files. The lazy
  viewer starts dark (its original look) and the standalone viewer light.
- The wireframe control offers **Feature edges** and **All triangle edges**.
  Feature mode keeps boundary edges and shared edges whose face-normal angle is
  at least 30 degrees; coplanar triangulation diagonals and shallow facet seams
  are omitted. The threshold is fixed, not user-configurable. The viewer can
  switch modes and saves the choice in view-state files.
- The standalone exporter embeds one packed 3-bit mask per triangle. Lazy chunk
  formats v4 (baked) and v5 (instanced) carry one packed mask per vertex; the
  three vertices of a triangle repeat the mask. Lazy v1-v3 exports remain
  readable and show all triangle edges, with a notice that feature data needs a
  re-export. Their saved feature-mode preference also falls back to all edges.
- The two viewers still draw lines differently: standalone builds line buffers
  for selected edges, while lazy draws them in the fill shader from barycentric
  coordinates and screen-space derivatives (`OES_standard_derivatives`). The
  checkbox remains disabled where that extension is unavailable. Lazy feature
  masks add one byte per unique mesh vertex in instanced chunks or one byte per
  drawn vertex in baked chunks. Hiding, clipping, instancing and highlight
  continue to affect the overlay through the normal draw path.
- **Projection** (both viewers, `camera.js`): perspective (45 degree field of
  view) or orthographic. Switching never moves the eye: the orthographic view is
  sized so the plane through the camera target shows exactly what the perspective
  one does there, so axis views keep their orientation (looking down -z, +x is to
  the right and +y up, in both projections), picking uses the same matrix, and a
  point on the target plane stays on the same pixel. Saved views record the
  projection (`perspective` or `orthographic`), also across viewers.
- **Scale bar** (bottom right of the canvas): a 1-2-5 length in mm, um or m,
  roughly 70 to 180 pixels wide, recomputed every frame from the camera and
  the canvas height (CSS pixels). In an orthographic view it is exact everywhere;
  in a perspective view it is exact only on the plane through the target and is
  labelled "(at the target)", since nearer and farther geometry has another scale.
- **Fit all / Fit selection / Reset.** *Fit all* frames the bounds of what is
  currently shown (filters, hide and isolate applied; in the lazy viewer, loaded
  layers) and, with nothing shown, the whole scene so the view is never empty.
  *Fit selection* (disabled until something is selected) frames the selected
  placement's subtree; the hierarchy's Focus and the inspector's Focus use the same
  rule (1.6 times the box diagonal). *Reset camera* returns to the default
  orientation, centre and distance whatever pan or zoom came before; wheel zoom is
  limited to 0.01 to 50 times the scene radius in both viewers. In the lazy viewer
  fit-all after narrowing fetches the bounding-box shards it needs.
- **Screenshot export** (both viewers, `screenshot.js`): *Save PNG* renders the
  current view again at an explicit size (default 1920 x 1080; each side at most
  8192 px or the GPU's limit, whichever is smaller, stated in the panel) with the
  viewer's own draw path, so hiding, clipping, filters, wireframe, instancing,
  projection and the selection highlight are exactly as shown. The page's panels
  and buttons are never in the image. The framing follows the *output's* aspect
  ratio (the vertical field of view is fixed), so a size with another aspect ratio
  than the window shows more or less to the sides; at the canvas's own size and
  theme background the PNG equals the screen pixel for pixel (tested).
  - Options: background (current theme, white, black, or transparent), scale bar,
    axes (lines and X/Y/Z labels), caption and a material legend. Annotations are
    drawn as text on a 2D canvas, so they are sharp at any size.
  - The caption lists the source *file name* (never a path), the units (mm), the
    projection, how many placements (standalone) or chunks (lazy) are shown, the
    first 12 characters of the input's sha256, and the tool name and version. The
    legend lists only the materials of what is shown (the lazy viewer needs the
    placement metadata for that and fetches it; up to 14 entries, then "+ N more").
  - **Transparent background** is recovered exactly, not keyed: the view is rendered
    on black and on white and alpha is `1 - (white - black)`, colour `black / alpha`
    (source-over blending is linear in the background). It costs two renders and
    is slower at large sizes; it assumes the picture is a plain blend, which holds
    for both viewers' drawing.
  - The lazy viewer captures what is loaded and visible, and the caption says how
    much that is. The drawing buffer is borrowed for the render and restored
    afterwards; the page layout never follows it (the canvas is positioned to fill
    its container, which also fixed the canvas's CSS height following a buffer of
    another aspect ratio). Memory use grows with the output size (8192 x 8192 needs
    well over 250 MB of drawing buffer).
- **Transparency** uses weighted blended order-independent transparency in both
  viewers (a checkbox, on by default), so nested translucent tubes, thin disks and
  overlapping meshes look the same whatever order they were exported in. Opaque
  surfaces are drawn first into an offscreen target with depth; translucent ones are
  accumulated (colour weighted by opacity and depth) and their revealage multiplied
  in two further passes that test against the opaque depth without writing it; a
  final pass composites. Known limits:
  - It is an approximation: the weight depends on distance, not on exact layer
    order, so strongly different colours in deep stacks can blend slightly
    differently from an exact sorted result.
  - The offscreen targets are not multisampled, so silhouettes are not antialiased
    in scenes that use it; wireframe and axes are drawn afterwards on the normal
    (antialiased) buffer.
  - It costs three passes over the translucent geometry instead of one, and needs
    half-float (or float) render targets. Without them, or with the checkbox off,
    the old order-dependent drawing is used and the panel says so. It is only used
    when something is translucent (opacity below 100 % or a colour alpha below 255).
  - The checkbox is saved with the other display preferences.
  - Picking is unaffected (it still selects the frontmost surface).
- Per-placement colour overrides are not implemented (per-placement opacity
  is supported). Feature-edge wireframes are implemented in both viewers;
  they classify tessellated mesh edges rather than recover analytic CAD edges.

## Rendering and size limits

**Caps (`--max-objects`, `--max-vertices`; `max_objects`/`max_vertices` in the
API) are hard caps with one rule in every mode (standalone, lazy, diff, glTF,
API):**

- An object is admitted only if it fits *whole*: the object count must be below
  the cap and the object's vertices must fit in the vertices still free.
  Objects are never truncated, so the exported vertex count never exceeds
  `--max-vertices`.
- The first object that does not fit ends the export. It, and everything after
  it in traversal order, is not exported, **even if a later, smaller object
  would have fit**. Traversal order is the GDML placement order, depth first.
- Exactly reaching a cap with nothing left to place is not an error and reports
  nothing. A rejection adds one `limit-reached` warning naming the limit that
  stopped it, how many objects/vertices were exported, the placement it stopped
  before (also its `identifier`) and how many vertices that placement needed
  against how many were left.
- A single object larger than `--max-vertices` is therefore never exported; with
  `--max-objects 0` nothing is.
- The caps bound the work spent on geometry: at most one rejected solid is
  meshed past the cap. They do not bound parsing the GDML itself.

**Grouping (`--lazy --grouping`, `--group-depth`, `--grid-cell`, `--grouping-rules`).**

The layer tree and the chunk files follow a *grouping*: a `(subsystem, layer)` per
object.

- `cocoa` (the default, unchanged): the original name and shape heuristics that
  recognise `ecal`, `hcal`, `irongap` and tracker names and build layer names from
  radius and z. It is detector-specific by design and is now just one preset.
- `hierarchy`: the subsystem is the first path segment below the world and the
  layer the next `--group-depth - 1` segments (`(direct)` when there are none);
  Geant4 address suffixes are stripped so repeated copies share a layer.
- `material`: the subsystem is the material, the layer the logical volume.
- `spatial`: a regular grid of `--grid-cell` mm (default 500) over each object's
  bounding-box centre, layers named `x2 y-1 z0` (floor division, so negative
  cells are consistent).
- `none`: a single layer.
- **Rules file** (`--grouping-rules FILE.json`): tried before the strategy, in
  order, first match wins; an object no rule matches falls through to
  `--grouping`.

  ```json
  {"version": 1, "rules": [
    {"match": {"path": "world/calo/*"}, "subsystem": "Calo", "layer": "inner"},
    {"match": {"material": "G4_Fe", "volume": "hcal*"}, "subsystem": "Iron"}
  ]}
  ```

  `match` fields (all must match): `path`, `name` (last path segment), `volume`,
  `material`, `solid`. Patterns are literal text or `fnmatch` wildcards (`*`, `?`,
  `[seq]`), never regular expressions, so no pattern can run away or fail; a
  pattern matches either the original name or the one without its Geant4 address.
  `"exact": true` compares literally instead. A rule without `layer` keeps the
  strategy's layer. Every problem in a file is reported at once and the export
  stops with exit code 2.
- The strategy, its options and the rules file's name, count and sha256 are
  recorded in the provenance, so `--reuse-assets` refuses a different explicit
  `--grouping`, `--group-depth`, `--grid-cell` or rules file.
- Subsystems sort with the known ones first (Tracker, ECAL, Calo support, HCAL,
  Other), then every other by name, each with its layers kept together.
- A grouping changes only which chunk an object lands in: the same objects,
  ids, vertices and metadata are exported (tested for every strategy). A fine
  grouping (a grid of small cells, one layer per path) makes many small chunks;
  `--chunk-vertices` still caps each, and instancing is decided per chunk, so a
  fine grouping shares fewer meshes.
- Not done: regular expressions in rules, per-object colours or ordering in
  rules, and a graphical way to edit rules.

**Export memory (`--lazy --memory-budget MIB`, default 512).**

- A chunk part that cannot grow any more (the next object would take it over
  `--chunk-vertices`) is written to disk at once and its arrays released, so
  memory holds only the parts still being filled, one per layer. This changes
  nothing in the output: the same bytes are produced as when everything stays in
  memory (tested byte for byte, including with instancing), and the chunks are
  moved into place at the end.
- A layer smaller than `--chunk-vertices` is never "full", so a scene made of
  many small layers still holds all of its geometry. `--memory-budget` bounds
  that: past the budget the largest open parts are written early and their layer
  continues in a new part. Hitting the budget therefore changes where parts split
  (never what is drawn, the ids, or the metadata), so it is recorded in the
  provenance and checked by `--reuse-assets`. `0` means unlimited.
- The budget counts only chunk geometry arrays, at 20 bytes per vertex plus
  56 per object. Per-placement bookkeeping is outside it: the placement tree and
  the object records are held in columns (about 0.3 KB per placement in all, where
  a dict per node and per object cost about 2.3 KB), and the parsed GDML tree is
  the largest remaining cost (about 1.4 KB per placement, see
  `docs/benchmarks.md`). Memory therefore still grows linearly with placements,
  just at roughly a third of the earlier rate.
- `HierarchyMixin.hierarchy_nodes()` (the standalone viewer's embed and the tests)
  builds the per-node dicts on demand from the columns; the lazy exporter reads the
  columns directly and never builds them. Matrices are stored as floats, so a
  transform that used to print as `1` (only the world volume's global matrix
  with `--include-world`) now prints as `1.0`; the values are equal.
- Spill files live in `<stem>.assets/.spill/` and are removed when the export
  ends, whether it succeeds or fails; `--validate-only` writes nothing.

**Instancing (`--lazy --instancing auto|off|always`, default `auto`).**

- A chunk can be stored two ways. *Baked* (format v1/v2): every placement's
  triangles in world space. *Instanced* (format v3): each distinct mesh once, in
  local coordinates with one colour, plus per placement a 3x4 matrix and its
  object id (53 bytes per placement on the GPU); the viewer draws each mesh with
  one instanced call per chunk.
- Two placements share a mesh only if they use the same GDML solid ref **and**
  the same colour (material) inside the same chunk. Meshes are not shared across
  chunks, so every chunk stays independently loadable.
- `auto` writes a chunk instanced only when its meshes repeat and it is at most
  75% of the baked size; chunks of one-off shapes stay baked, so a scene without
  repetition is unchanged. `always` instances every chunk; `off` never does.
  The choice is recorded in the provenance, is part of `--reuse-assets`'
  explicit-option check, and the export is still byte-for-byte reproducible.
- Object ids, `placements.json` and every viewer feature (picking, highlight,
  hide/isolate, filters, clipping) are layout-independent: tests compare the
  decoded geometry, rendered pixels and picks of both layouts. Highlight,
  hide/isolate and filtering work per instance through a per-instance
  visibility byte.
- The manifest's `vertices`/`triangles` describe what a chunk *draws*, not what
  it stores; `layout`, `meshes` and `bytes` describe the file, and
  `chunkFormat` is 3 when any chunk is instanced. A viewer older than this
  feature refuses an instanced chunk with "Unsupported chunk version 3"; baked
  exports still open everywhere.
- Needs WebGL1's `ANGLE_instanced_arrays`. Without it the viewer expands each
  instanced chunk into the baked layout on load (same pictures, baked memory
  cost), so nothing depends on the extension.
- Matrices are stored as float32 and applied on the GPU, so world positions can
  differ from the baked layout by float32 rounding (about 1e-7 relative; the
  tests allow 1e-3 mm). Placement bounding boxes in `placements.json` are
  computed in double precision either way.
- Single-file (standalone) exports are not instanced: they stay one simple
  offline file.
- Not done: sharing meshes across chunks, instancing the glTF export, and
  automatic levels of detail.

**Lazy loading (browser).**

- At most 6 chunk requests are in flight (the "Parallel downloads" control,
  1 to 32); the rest wait in a first-in-first-out queue, with a "N downloading,
  M queued, K failed" line. On the real COCOA export (134 chunks, all loaded
  at once) the browser never had more than 6 requests open.
- Switching a layer off drops its queued requests and aborts the ones in
  flight; a late response is discarded, so a hidden layer is never brought back
  and no buffer is kept for it. Switching it on again simply requests it again.
- A missing, truncated or corrupt chunk (HTTP error, bad header, sha256
  mismatch) fails only its own layer: the row shows "failed (n)" with the URL and
  reason on hover and a **Retry** button, "Retry failed chunks" retries all, and
  other layers carry on. A retry bypasses the HTTP cache so a bad cached
  response is not served again.
- Memory accounting: the "GPU buffers (est.)" tile counts 22 bytes per vertex
  of a baked chunk (position 12, colour 4, object id 4, visibility 1,
  feature-edge mask 1) and the
  meshes plus 53 bytes per placement of an instanced one; the browser also
  keeps a private copy of each loaded chunk's ids (4 bytes per vertex).
- "GPU budget (MiB)" (0 = unlimited) evicts hidden-but-loaded layers, least
  recently shown first, to stay under the budget. Visible layers are never
  evicted: if they alone exceed it, the status line says so. With "Unload
  hidden layers" on (the default) hidden layers are unloaded immediately anyway.
- Not done: cancelling a request that has already finished downloading but is
  still being parsed (the result is discarded afterwards), and automatic
  retry with back-off (retry is manual).

**Chunk size (`--lazy --chunk-vertices`) is nominal for one object only:**

- Objects of one subsystem/layer are packed into parts in traversal order; a
  part is closed when the next object would take it over `--chunk-vertices`.
- Every part is therefore at most `--chunk-vertices`, except a part holding a
  single object that is itself larger: that object gets its own part, whole
  (never split mid-solid), and the part is as large as the object. Splitting
  one solid across parts would need triangle-boundary splitting and per-part
  object ranges and is not done.

- Union meshes can contain interior surfaces. Subtraction/intersection can look
  like the first operand in the Python backend or after backend fallback.
- Mesh quality is polygonal approximation of curves, not a physical tolerance.
- Picking is depth-correct in both viewers (see "Object picking" above).
  Opacity is for display
  only, so a click always selects the frontmost surface under the cursor, even
  when it is drawn translucent; there is no click-through for translucent shells.
- By default the lazy viewer groups objects by heuristics, not
  detector-provided hierarchy (see Grouping).
- Lazy mode precomputes the complete selected mesh in Python before writing it.
  It is lazy in browser transfer/rendering, not in Python preprocessing.
- Object/vertex limits stop traversal, but the inherited single-file vertex
  limit can be exceeded by the last whole object. A single large object can
  also exceed the nominal lazy chunk size. Do not treat these as hard memory
  budgets. Performance and diagnostics issues track improvements.
- `--reuse-assets` refreshes the HTML/UI around existing chunks and refuses,
  exit code 4 with the reason, when that could show stale or damaged geometry:
  the source file's sha256 differs from the one recorded (a same-named file
  edited in place), an explicitly passed build option differs from the
  recorded setting, a chunk is missing, has the wrong size or fails its sha256,
  or the viewer predates schema 2 (no digests recorded) or comes from a newer
  gdml-inspector. Options you do not pass are not compared, so a plain
  `--reuse-assets --default-load X` keeps working.

## Distribution and provenance

Exports have no remote CDN dependencies (a test asserts every request stays
on the local origin). Single HTML exports can be opened offline, whereas
chunked exports must be served over HTTP with their asset directory alongside
them.

**Lazy chunk format v2 and `placements.json`.** Chunks carry one little-endian
`uint32` per vertex (`objectId + 1`, 0 = none), costing +4 bytes/vertex (20% of
chunk bytes). The viewer reads baked v1/v2/v4 and instanced v3/v5 chunks; v4/v5
add feature-edge masks. The per-vertex cost here describes v2, not the
instanced layout. `placements.json` (digest and
size in the manifest, covered by `--reuse-assets` and `--bundle`) holds the
placement metadata so it exists for objects whose chunk is not loaded.

**Placements index and detail shards (`placements` format 2).** The metadata is
split by who needs it:

- The *index* (`placements.json`, columnar, with a shared string table) holds the
  placement tree and, per object, the identifying fields the hierarchy tree,
  filters and the inspector's text need: names, logical volume, material,
  solid, solid type and owning chunk. Paths are stored as the segment below the
  parent. It is what the tree, filters and picking load.
- *Detail shards* (`placements.shard-NNNN.json`, one per chunk, plus
  `placements.containers.json` for non-rendered containers) hold bounding boxes
  and local/global transforms. The viewer fetches one only when the inspector
  shows a placement of that chunk (it says "loading…" meanwhile) or a Focus
  needs its boxes; the tree and filters never fetch a shard.
- Every shard has its own digest and size in the manifest (and so in
  `--reuse-assets` and `--bundle` checks); a corrupt shard fails only the
  details that need it, reports itself in the status line, and a later attempt
  bypasses the HTTP cache. The viewer still reads the earlier single-file form.
- Measured (`--quality fast`): the real COCOA geometry (7,405 placements) has a
  0.96 MiB index and 2.6 MiB of shards where the single file was 7.9 MiB; a
  first pick transfers about 1 MiB (the index plus one 90 KiB shard). At 100,000
  placements the index is 4.9 MiB (it was 58 MiB as one file).
- Not done: splitting the *index* itself (the tree and filters need every
  placement, so it is loaded whole), delta or binary encoding of the index, and
  fetching shards ahead of need. The index still costs about 50 to 140 bytes
  per placement (long Geant4 names cost most).
- A name containing `/` is stored as the path suffix below its parent, so paths
  and the "name is the last path segment" rule round-trip unchanged.

`--reuse-assets` refuses output from before v2 and asks for a rebuild.

**Provenance.** Every export carries `schemaVersion: 2` and a `provenance`
block: tool and backend names/versions, the input file's name and sha256, the
resolved build settings, and the units (mm, rad). Lazy chunks additionally
record a sha256 and size each; the viewer verifies a fetched chunk against it
when the browser offers `crypto.subtle` (https or localhost) and reports a
mismatch as a chunk error. Output exported before schema 2 still displays, with
a notice; one from a newer gdml-inspector is refused with guidance.

**Path redaction.** By default the absolute source path is still embedded
(`source`, `provenance.input.path`) for local convenience. `--redact-paths`
(both modes, also on `--reuse-assets`) replaces it with the bare filename and
drops `input.path`; the filename and sha256 remain, so provenance is not lost.
Review artifacts before sharing them: names of volumes, materials and
placements come from the GDML and are embedded as-is.

**Reproducibility.** No timestamp or machine-specific value is ever written to
geometry content. With the same tool version, backend and backend version,
input bytes *and filename*, identical explicit options, the same *output*
filename (lazy chunk URLs contain `<stem>.assets`) and `--redact-paths`, the
standalone HTML, and the lazy HTML and every chunk, are **byte-for-byte
identical**, whatever the directory or working directory. Without
`--redact-paths` they differ only in the embedded path. Different tool or
backend versions differ by design, since they are recorded. Note that `--lazy`
defaults to `--quality fast` and standalone to `medium`: pass the options
explicitly when comparing builds.

**Bundles.** Lazy chunk URLs are percent-encoded, so a bundle moved to any path
or URL (spaces, Unicode, `%`, `#`) still loads. `--bundle ARCHIVE.zip` also
writes the HTML and exactly the chunks its manifest lists as a deterministic zip
(sorted entries, fixed timestamps and permissions); the directory itself is
equally portable. Single-file standalone output is unchanged.
Use `--backend python` or `--backend pyg4ometry` to avoid the environment-dependent
choice of `auto`. Standalone and lazy exports include source digests and support the
reproducibility and redaction controls above. `--diff` reports also include
the sha256 digest of each input. Export schema versions support compatibility
checks; the internal scene/manifest Python dictionaries remain provisional.

The dependency-free backend and packaged HTML are covered by automated tests.
The optional pyg4ometry dependency is not required for that test suite and has
not been certified against every pyg4ometry version or GDML dialect.
