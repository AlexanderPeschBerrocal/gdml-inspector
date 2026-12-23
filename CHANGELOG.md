# Changelog

All notable changes to this project are documented here. The format is
loosely based on [Keep a Changelog](https://keepachangelog.com/).

## Versioning policy

The package version is CalVer and says when a release was made, not how
compatible it is (see "Package version" below). The public programmatic
surface — `gdml_inspector.api`'s `Geometry`, `Placement`, `Mesh`, `Bounds`
dataclasses, `Geometry.load()`, and `world_triangles()` — is treated as a
real compatibility boundary, not an afterthought:

- **Breaking** (always called out in the release's entry): removing or
  renaming a field on `Geometry`/`Placement`/`Mesh`/`Bounds`; changing the
  unit convention (currently millimetres) or the `Mat4` layout (currently
  row-major, translation at `matrix[row][3]`); changing mesh-identity
  semantics (currently: placements sharing a GDML solid ref share the same
  `Mesh` object by identity within one `Geometry.load()` call); changing
  which exceptions `Geometry.load()` raises for a given failure.
- **Non-breaking**: adding a new field, dataclass, or keyword argument with
  a default that preserves existing call sites; adding a new diagnostic
  `code`.
- A breaking change gets its own entry below under a **Migration** heading
  showing the old access pattern next to the new one, not just a one-line
  mention. The command-line interface (`--lazy`/`--diff`/`--gltf`/plain
  export flags) is versioned independently and is not covered by this
  policy; it has its own backward-compatibility expectations documented in
  `docs/limitations.md`.

Release tooling is documented in [docs/releasing.md](docs/releasing.md).
Changelog entries are maintained by hand; development changes belong under
`Unreleased` until a release is prepared.

## Package version

Distinct from the `gdml_inspector.api` policy above, this is the package's
own version (`pyproject.toml`'s `version` field, what `--version` reports,
what `pip show gdml-inspector` shows): **CalVer, `YYYY.M.PATCH`** — the
year and month of the release, then a counter that restarts at 0 each month
(`2026.12.0`, `2026.12.1`, `2027.1.0`). Releases up to 0.3.0 used Semantic
Versioning. `pyproject.toml`'s `version` field is the one authoritative
value in the repo; `gdml_inspector.__version__` is always derived from the
installed distribution's metadata
(`importlib.metadata.version("gdml-inspector")`), never a second literal
to keep in sync by hand. `tests/test_version.py`'s
`test_declared_installed_and_runtime_versions_agree` exists specifically
to catch a stale editable install, and the CI isolated-wheel check
verifies the same equality from an installed wheel outside the source
checkout. The version is bumped exclusively via `scripts/release.py`
(never by hand-editing `pyproject.toml`); see
[docs/releasing.md](docs/releasing.md) for the full, reviewed release
process.

## [Unreleased]

### Changed

- The built-in Python mesher is the default even when pyg4ometry is installed,
  on the command line and in `Geometry.load()` (#120). `auto` now means
  `python`. Migration: pass `--backend pyg4ometry` or `backend="pyg4ometry"` to
  keep using pyg4ometry.
- Releases use CalVer, `YYYY.M.PATCH`, instead of SemVer; the first one
  follows 0.3.0. `scripts/release.py` takes no version part any more: it
  derives the version from the date, `--next` prints it, and it refuses to
  run without a matching `CHANGELOG.md` section. The **Release** workflow
  has no inputs. See [docs/releasing.md](docs/releasing.md).
- `--diff` compares the parsed structure instead of meshed scenes (#88).
  Unsupported or unmeshable placements are now compared too. Solids are
  compared by content, including nested sections (`zplane[1].rmax`), Boolean
  operands and their transforms (`second.x`, `position.x`). Materials are
  compared by density, state and composition through elements and isotopes.
  Renamed, reordered or unit-rewritten but equivalent definitions produce no
  difference. Repeated same-named placements pair when volume, content and
  transform are identical. New `--angle-tolerance` and
  `--relative-tolerance` options; a report `complete` flag, `uncomparable`
  entries and a `coverage` block. Migration: `summary` gains `uncomparable`,
  `material` changes add `properties`, `backendA`/`backendB` are
  `"structure"`, and `--backend`, `--max-objects` and `--max-vertices` are
  accepted but ignored, so exit code 3 no longer occurs.
- Traversal finds each volume's daughter lists once, however often the
  volume is placed.
- The `--compare` page carries each file's scene once, as JSON that the
  viewers read from the page, instead of a complete viewer page per pane; the
  overlay is assembled from the same data in the browser. The viewer's
  hierarchy tree accepts several roots, and the comparison colour message
  accepts `others: null` (material colours) and a `hidden` path list.

### Fixed

- **Load all** in the lazy viewer is much faster for exports with many layers. It
  redrew the scene after every layer; it now loads layers in parallel and
  redraws a few times per second. **Hide all** also stops a running **Load
  all**, which used to continue (#140).
- The viewers say so in the page when WebGL is missing, and when the browser
  drops the 3D graphics while a viewer is open, then with a **Reload** button.
  The lazy viewer stayed empty without a message, and geometry disappeared
  without one (#130).
- Viewer pages open when a name in the GDML contains `<!--` and `<script`; they
  were blank (#124).
- The **Release** workflow can start **Publish release**, which had no manual
  trigger. A release made that way pushed its tag and then failed without
  publishing anything (#136).
- `--serve` only offers the exported page and its assets, and refuses requests
  for host names other than `localhost` and `127.0.0.1`. It served the whole
  output folder, so other users of the machine could read every file in it.
  Without `--out`, that was the system temporary directory; `--serve` now
  writes to a new private folder there. `--reuse-assets` needs `--out` with the
  printed path to find such an export (#127).
- HTML exports warn when the page is too large for a browser (about 537 MB of
  data) and would open empty. They reported success before (#123).
- The hierarchy panel works for branches with more than about 124,000 drawn
  objects. Its checkboxes were wrong, and hiding or isolating such a branch
  failed, for example in a default lazy export of a full CMS detector (#122).
- `--backend pyg4ometry` follows `--quality`, and meshes Booleans that move
  their first operand with the Python mesher, since pyg4ometry ignores that
  transform (#120).
- The source distribution includes the benchmark and release scripts that its
  tests need, the changelog and the README images. The release-script tests are
  skipped outside a git checkout (#109).
- `--strict --fail-on X` still fails on errors. `--fail-on` replaced the default
  instead of adding to it, so such a check could pass with errors (#112).
- Solid and volume names are shared between a main file and its external files,
  as in Geant4: the first definition read is used everywhere, with a warning.
  Each file used its own before, so the viewer could show another shape than the
  simulation uses (#153).
- `<tet>` and `<tessellated>` solids in external files are drawn. Their vertices
  were not found, or were taken from positions of the same name in the main
  file (#148).
- glTF exports respect `--max-objects` and `--max-vertices` exactly; they held
  one object too many. An export with nothing to draw is now valid glTF, and
  `--gltf` prints the completeness summary. Large exports also need less time
  and memory (#126).
- glTF exports keep every placement when siblings share a name or have none.
  Only the last one was written (#125). Node names that contain `/` are no
  longer cut.
- A solid, volume or assembly name defined twice now resolves to the first
  definition, as in Geant4; the last one was drawn (#117). `--diff` does the
  same for materials, elements and isotopes. Repeated positions, rotations and
  scales keep using the last definition, which is what Geant4 does. The warning
  now says which definition is used.
- `<loop>` elements are expanded like in Geant4's reader. They were silently
  skipped, so everything they place was missing from exports that were still
  reported as complete, and from `--diff` (#116). Loops that cannot run are
  reported as an `unsupported-loop` error.
- Lazy viewer: instanced chunks whose vertex count is not a multiple of 4 failed
  to load, so whole layers were missing (#144). Existing exports are repaired by
  exporting again with `--reuse-assets`.
- `trap` read a nonexistent `dz` attribute and half-lengths, so traps written
  with GDML's `z` (all of CMS's) were drawn flat; it now reads full lengths
  like Geant4's reader. `trd` faces were twisted by a vertex-order mismatch.
- `polyhedra` treated its radii as corner radii and spread `numsides` over the
  full circle; radii are now distances to the side faces and `numsides` counts
  the sides within `deltaphi`, as in Geant4.
- Primitive meshes are closed and wound outwards: boxes and tori were inside
  out, polycone/polyhedra caps and phi faces and torus inner walls had mixed
  winding, and solid tube/cone segments had open phi faces.
- A Boolean operand naming no solid is reported as a `missing-solid-reference`
  error naming the Boolean, even when a budget stops traversal before it; when
  this makes pyg4ometry unable to read the file, its fallback warning says so.
- The pyg4ometry backend remembers a solid's fallback mesh instead of asking
  pyg4ometry again for every placement of a solid it cannot mesh.

### Added

- The Python backend meshes `sphere`, `orb`, `ellipsoid`, `para`, `tet` and
  `tessellated` solids (#104), following Geant4's GDML reader conventions; they
  were previously omitted with `unsupported-solid-type` unless pyg4ometry was
  installed. Volumes and extents were checked against Geant4 11.4.
- The project is licensed under the BSD 3-Clause License (`LICENSE`); the
  package metadata declares `BSD-3-Clause`.
- An **η lines** toggle in both viewers draws lines of constant pseudorapidity
  (η = 0, ±1, …, ±4) from the origin to the detector envelope, in the r–z plane
  facing the camera, with labels (#98). Saved views store it as
  `display.etaLines`, and screenshots include the lines and labels.
- `--compare A.gdml B.gdml` writes one page with a standalone viewer for each
  file side by side (#85). A **Link cameras** toggle, on by default, keeps the
  cameras identical whichever pane is navigated; enabling it aligns the other
  pane to the last navigated one. Filters, appearance and selection stay
  independent per pane. The viewers' control panels start hidden behind
  a **Show controls** toggle.
- The `--compare` page shows the semantic comparison of its two files (#86):
  sources and digests, counts, tolerances and limitations; a searchable,
  filterable change list with before/after values and units; status colours
  in both panes (added, removed, changed, ambiguous, uncomparable, unchanged)
  with a legend and a **Hide unchanged** toggle; and selection that
  highlights a change's placements on each
  side, frames old and new positions together, and marks a side without a
  counterpart. Clicking a placement selects its change. Changed values in the
  `--diff` report now carry their `unit`.
- A **Link clipping** toggle on the `--compare` page, on by default (#86):
  a clipping edit in either pane (wedge, planes, presets, reset) applies to
  both, since both share the global detector frame. Turning it on copies the
  clipping of the pane edited last to the other. It is independent of
  **Link cameras**.
- An overlay view on the `--compare` page (#86): **View: Overlay** shows
  both files in one viewer, under tree roots `A` and `B`. Removed placements
  are red, added green, a changed placement's A version faint amber and its B
  version full amber; unchanged placements are drawn once. **Show A** and
  **Show B** hide one side. Camera and clipping links, selection and picking
  include the overlay, and switching views keeps the camera.

- `eltube` (elliptical tube) in the Python backend, as used by COCOA's pixel
  support tube; `dx`, `dy` and `dz` are read unhalved like Geant4's reader.

- Exact Boolean solids in the Python backend (#83): `union`, `subtraction` and
  `intersection` are computed from the operand meshes by a new dependency-free
  BSP mesher (`csg.py`) with T-junction repair, so results are watertight and
  the feature-edge wireframe shows only real creases. It honours both operands'
  transforms, including named
  `positionref`/`rotationref`. All 553 Booleans of a CMS 2018 geometry mesh in
  under 4 seconds. The first-operand approximation remains only as a diagnosed
  fallback when an operand has no mesh. A new `boolean-empty` warning in a new
  `geometry` diagnostic category reports Booleans with an empty result.
- Completeness reporting (#87): standalone and lazy exports record, print and
  show in both viewers how many placements were drawn, drawn approximately, not
  meshed, excluded by the export options or truncated by the object/vertex
  budget, out of the known total, plus unexpanded daughter constructs. Budget
  truncation now counts the placements traversal never reached.

- Both viewers: a saved wireframe mode for feature edges or all triangle edges.
  The feature mode keeps boundaries and creases of at least 30 degrees, while
  omitting flat-face diagonals and shallow seams. Lazy formats v4/v5 store the
  masks; older exports remain readable and fall back to all edges.

- Both viewers: Opaque, Translucent and Wireframe presentation presets, a filled
  surfaces toggle, and saved fill/OIT/preset state. Presets reset opacity
  overrides while preserving colours and inspection state. Wireframe-only
  drawing keeps full-surface picking and clipping.

- Both viewers: custom canvas backgrounds independent of panel theme, saved in
  view state and used by default in screenshots. Highlight and wireframe ink
  adapts to custom/capture backgrounds. Transparent PNG recovery keeps ink
  identical between its two render passes.

- Both viewers: editable material colours, an optional seven-colour palette,
  material and per-placement opacity overrides, reset controls and cross-viewer
  saved-state support. Overrides follow placement paths across selection/filter
  changes and lazy chunk reloads. Filter swatches and screenshot legends use
  edited material colours. Instanced lazy rendering adds a colour attribute only
  while needed and accounts for it in the GPU budget.

- Both viewers: the GDML Inspector icon as the browser-tab favicon, embedded as an
  inline SVG data URI so exports stay single-file and offline. The README shows the
  logo, and the icon sources are in `docs/assets/`.
- Both viewers: weighted blended order-independent transparency (checkbox, on by
  default), so overlapping translucent surfaces no longer depend on draw order.
  Falls back to the previous drawing when half-float targets are unavailable.
- Both viewers: a Screenshot panel that saves a PNG at an explicit pixel size
  (up to 8192 per side or the GPU limit) without the page's panels, with a choice
  of theme, white, black or exactly-recovered transparent background, and optional
  scale bar, axes, caption (source name, units, projection, input sha256, tool
  version) and a legend of the materials currently shown. The canvas is now
  positioned to fill its container so its CSS size never follows its drawing buffer.
- Both viewers: a perspective/orthographic projection switch (saved in view-state
  files), a length scale bar, *Fit all* and *Fit selection* buttons, and wheel zoom
  limits in the lazy viewer. The camera maths moved into a shared `camera.js`
  (the lazy viewer used to have its own copy). Axis views keep their orientation
  across projections, and picking, clipping and highlight work in both.
- Lazy viewer: a wireframe overlay and a light/dark theme (dark by default, as
  before), matching the standalone viewer's controls and saved in view-state
  files, so a standalone view no longer reports them as ignored. The overlay is
  drawn in the fill shader from barycentric coordinates, so hiding, clipping,
  instancing and highlight apply to it. The lazy page's colours are now theme
  variables.
- Configurable grouping for lazy exports: `--grouping cocoa|hierarchy|material|spatial|none`
  (default `cocoa`, unchanged), `--group-depth`, `--grid-cell` and
  `--grouping-rules FILE.json` (ordered rules matching path, name, volume, material
  or solid by literal or `fnmatch` pattern, never regular expressions). The choice
  is recorded in the provenance and checked by `--reuse-assets`; the viewer's layer
  tree follows it. Chunks now sort known subsystems first and every other subsystem
  by name with its layers together (they used to interleave); the `cocoa` default is
  unaffected.
- Export memory: the placement tree and the per-object records are held in
  columns instead of a dict per node and per object, and the lazy exporter writes
  the placements index from them directly. Peak export memory at 100,000
  placements fell from 482 to 279 MiB (one layer) and from 708 to 415 MiB (many
  layers); export time and the output bytes are unchanged (except that
  integer-valued matrix entries now print as floats, e.g. `1.0`, in the world
  volume's global matrix with `--include-world`).
- Fixed: exports were not reproducible across processes: a solid's declared
  parameters were listed in set-iteration order, which depends on the process's
  hash seed, so the same input could produce different bytes in two runs. They now
  follow the GDML file's attribute order, and a test runs the export under
  different `PYTHONHASHSEED` values.
- Lazy export memory: chunk parts that are full are written to disk while the
  scene is still being built and their arrays released, so memory holds only the
  parts still being filled; the output is byte-for-byte unchanged. New
  `--memory-budget MIB` (default 512) also releases the largest open parts early
  for scenes of many small layers (it changes where parts split, so it is
  recorded in the provenance). Measured at 100,000 placements: peak export RSS
  679 to 482 MiB (one layer) and 708 to 555 MiB (many layers, budget 64).
  Per-placement metadata is not bounded by this.
- Placements metadata is split into a compact columnar index plus per-chunk
  detail shards (bounding boxes and transforms). The tree, filters and picking
  use the index only; the inspector and Focus fetch just the shard of the chunk
  they need (digest-checked, with a local error and retry). On the real COCOA
  geometry the index is 0.96 MiB against the 7.9 MiB single file, and a first
  pick transfers about 1 MiB; at 100,000 placements the index is 4.9 MiB
  against 58 MiB. Older exports with the single file still open.
- Instanced lazy chunks (format v3, `--instancing auto|off|always`, default
  `auto`): each distinct mesh is stored once per chunk with a matrix and object
  id per placement, and the viewer draws it with instanced calls (with a CPU
  fallback). On the real COCOA geometry with pyg4ometry this cut chunk bytes
  from 83.6 to 3.3 MiB and GPU buffers from 87.6 to 3.2 MiB. Picking, highlight,
  hide/isolate, filters, clipping and saved views behave identically in both
  layouts. Also fixes a rare INVALID_OPERATION on a frame drawn right after an
  instanced chunk was unloaded.
- Lazy viewer loading is bounded and recoverable: at most 6 chunk downloads at
  once (adjustable) with a queue and progress line; switching a layer off drops
  its queued request or aborts the one in flight and discards a late response;
  a missing or corrupt chunk fails only its layer, with a Retry button (and
  "Retry failed chunks") that bypasses the HTTP cache; a GPU estimate tile and
  an optional GPU budget that evicts hidden loaded layers least recently shown
  first. Fixes a hidden layer that finished loading after being switched off
  staying in memory.
- Benchmarks: `benchmarks/stress_gdml.py` (a deterministic synthetic scene
  generator with repetition, flat/nested layouts and several lazy layers) and
  `benchmarks/run_benchmarks.py` (preprocessing time, peak RSS, output bytes,
  initial transfer and, with `--browser`, load time, frame rate, JS heap and
  estimated GPU bytes), with a measured baseline in `docs/benchmarks.md`.

- Changed: `--max-objects` and `--max-vertices` are hard caps with one rule in every
  export mode: an object is admitted only if it fits whole, the first object
  that does not fit ends the export (later smaller ones are not tried), and the
  warning now says how much was exported and which placement it stopped before.
  The standalone export no longer overshoots `--max-vertices` by its last
  object. Reaching a cap exactly, with nothing left to place, no longer warns.
  Chunk-size semantics (one oversized object gets its own part) are documented.
- Lazy inspector: an Isolate button next to Focus. Lazy picking now has
  browser coverage for resize, high-DPI, zoom/pan, large-face centres,
  phi-clipped geometry and translucent surfaces; the docs state how
  translucent surfaces are picked and no longer describe picking as
  vertex-sampling or absent in lazy mode.
- Unified object filters in both viewers (`filters.js`): literal search with
  optional `material:`/`volume:`/`name:`/`path:`/`solid:`/`type:` scopes,
  exclude, solid type, material toggles and invert, combined with AND, with an
  active-filter summary, matched-versus-shown counts, an explanation of an
  empty selection and Reset all. The lazy viewer evaluates them from
  `placements.json`, so they work on unloaded layers without fetching chunks;
  the lazy manifest gains `solidTypes`. Filters are saved in and restored from
  view-state files in both viewers. The standalone text search now matches a
  defined set of identifier fields rather than any text in the object's JSON.
- Lazy viewer: hide and isolate (row checkboxes, Isolate, Clear isolation)
  through a per-vertex visibility buffer built from the chunk ids. It affects
  drawing and picking, survives unloading a layer, and hidden/isolated
  placements are saved in and restored from view-state files, including ones
  saved from the standalone viewer.
- Lazy viewer: a hierarchy tree built on demand from `placements.json`, with
  selection, Focus (also from the inspector), search, keyboard navigation and
  saved-view support for expansion and camera centre. The tree component
  (`tree.js`) is now shared with the standalone viewer.
- Lazy viewer: depth-correct click picking, selection highlight and the
  placement inspector, sharing `picking.js` and `inspector.js` with the
  standalone viewer. Placement details come from `placements.json` (fetched
  and digest-checked on first use), so they are available for objects whose
  layer is unloaded; selection survives unloading and reloading a layer, and
  saved lazy views record `selectedPath`. Exports made before chunk format v2
  still render, with picking reported as unavailable.
- Lazy chunk format v2: each chunk stores a per-vertex object id, and a new
  `<stem>.assets/placements.json` asset (hierarchy nodes, object table,
  solids) is recorded in the manifest with its digest, verified by
  `--reuse-assets` and included in `--bundle`. Foundation for lazy picking
  (below), hierarchy and filters; the viewer reads both v1 and v2 chunks.
  `--reuse-assets` on older output requires a rebuild.
- Saved view state in both viewers. "Save view" writes a versioned
  `.view.json` (camera, projection, opacity, axes, clipping and, per viewer:
  filters, hidden/isolated/selected placements and tree state, or the selected
  layers; theme and wireframe in the standalone viewer); "Load view" restores
  it deterministically and lists any placement, material, solid type or layer
  that no longer exists, plus a warning if it was saved for different geometry.
  Files are validated completely first, so an invalid or newer-version file is
  rejected with the reason and changes nothing. `--view-state FILE` embeds a
  view as the initial state at export time. Completes issue #10.
- Export provenance and reproducibility. Every export now records
  `schemaVersion: 2` and a `provenance` block (tool and backend versions, the
  input's name and sha256, the resolved settings, units); lazy chunks record a
  sha256 and the viewer verifies them. `--redact-paths` drops the absolute
  source path while keeping filename and digest, and with explicit options
  makes standalone and lazy output byte-for-byte reproducible across
  directories (guarantee in `docs/limitations.md`). `--reuse-assets` now
  refuses an edited same-named source, a changed explicit option, and missing,
  truncated or corrupt chunks, instead of reusing them silently. Lazy chunk
  URLs are percent-encoded so bundles load from any path, `--bundle` writes a
  deterministic zip, and viewers give clear guidance for old or newer schema
  versions. A first part of issue #10; saved view state follows separately.
- Clipping in both viewers: x/y/z clipping planes (a min and a max on one axis
  make a slab), an arbitrary plane given by normal and offset, transverse/
  longitudinal/slab presets and reset, alongside the phi wedge. The two
  viewers now share one definition of the controls, state, kept-region
  semantics and shader code (`assets/clipping.js`), so identical settings keep
  the same region; the standalone viewer gains keep/remove wedge mode and the
  lazy viewer gains numeric entry. Slider and numeric entry stay in sync,
  positions are in mm, and the state is serialisable for saved views. Clipping
  applies identically to surfaces, wireframe, highlighting and picking. Cuts
  are open (not capped) and the UI says so; see `docs/limitations.md`.
- A structured, filterable diagnostics panel in both viewers, replacing
  the older flat warnings-text dump: filter by severity and category, and
  download the full structured report as JSON directly from the viewer.
  In the standalone viewer, a diagnostic that names a still-existing
  volume or solid (not every one does -- see `docs/limitations.md`) gets
  a "Show in hierarchy" button that reveals the affected node(s) using the
  existing hierarchy search. Finishes the browser-UI half of issue #8;
  the backend/CLI half (`meta.diagnostics`, `--strict`, `--report`, etc.)
  already shipped in an earlier release.
- Depth-correct object picking and a detailed placement inspector in the
  standalone viewer (`gdml-inspector`, not yet `--lazy`): clicking now
  renders an offscreen, depth-tested WebGL ID buffer and reads back the
  exact pixel instead of sampling nearby vertices, so occluded, hidden,
  filtered, and phi-clipped surfaces are never selected and a click in the
  middle of a large face always works. The picked object is highlighted in
  the viewport and kept in sync with the hierarchy panel in both
  directions. The inspector now shows physical and semantic paths, the
  logical volume, material, the solid's own declared parameters (labelled
  separately from its tessellated bounding box), local and global
  transforms, an approximated-geometry note, and copy-path/copy-name/
  focus/isolate actions. Selection clears automatically if the selected
  object becomes hidden by a filter. A first, scoped slice of issue #4;
  lazy-mode picking is tracked separately, for the same reason lazy-mode
  hierarchy support is (see `docs/limitations.md`).
- A searchable physical-volume hierarchy panel in the standalone viewer
  (`gdml-inspector`, not yet `--lazy`): the actual world-to-placement tree,
  including non-rendered container/assembly nodes, with expand/collapse,
  per-node hide/isolate, camera focus on a subtree's bounds, and keyboard
  navigation. Hide/isolate cooperate with the existing material/solid-type/
  search filters. A first, scoped slice of issue #2; lazy-mode support is
  tracked separately, since the lazy manifest has no per-placement data to
  build a tree from today (see `docs/limitations.md`).

### Fixed

- Unknown geometry length and angle units now emit an `unknown-unit` error
  diagnostic, including the construct, attribute and assumed mm/rad fallback.
  Inspection exports remain available; `--strict` rejects these inputs.
- HTML templates were filled by sequential string replacement, so GDML-derived
  JSON inserted for one placeholder was then scanned for the next: a material
  or placement named like a placeholder (for example `__SCENE__`) was replaced
  inside the embedded data. Templates are now filled in a single pass.
- The standalone viewer injected GDML-controlled names (material names,
  the warnings list, and the hierarchy tree's placement/volume labels)
  into the page as unescaped HTML. A material, volume, or placement name
  containing HTML-special characters could inject markup into the
  generated viewer; the lazy viewer already escaped its own equivalents
  correctly. Fixed by applying the same escaping standalone-wide.

## [0.3.0] - 2026-11-08

### Added

- `--version` on `--diff` and `--gltf` (previously only `standalone`/
  `--lazy` had it; `--diff`/`--gltf --version` used to fail with a
  confusing "required arguments" error instead of reporting a version).

### Fixed

- `python -m gdml_inspector --version` used to print `__main__.py
  <version>` (argparse's default `prog` is `sys.argv[0]`'s basename, which
  for `-m` invocation is `__main__.py`); every CLI mode now sets an
  explicit `prog`, so `--version` output is stable and consistent
  (`gdml-inspector <version>`, `gdml-inspector-lazy <version>`,
  `gdml-inspector --diff <version>`, `gdml-inspector --gltf <version>`)
  regardless of invocation method.
- `gdml_inspector.__version__` no longer duplicates `pyproject.toml`'s
  version as a second hand-maintained literal; see "Package version" above.

## [0.2.0] - 2026-11-08

### Added

- `gdml_inspector.api`: a small, documented, stable Python API for reading
  a GDML scene — `Geometry.load()` returns an immutable `Geometry` with
  typed `placements` (world-space matrix, material, solid identity),
  `solids` (shared local-space meshes, deduplicated by GDML solid ref),
  `bounds`, and `diagnostics`. Importing this module requires no
  Streamlit/Plotly/ROOT/pyg4ometry; see its module docstring for the full
  unit/identity/resource-budget/error-behaviour contract. This is the
  repo-local slice of issue #12 — the ROOT Explorer adapter and
  shared-fixture parity work are a separate, cross-repository change, not
  included here.

## [0.1.0] - unreleased prior to this changelog

Initial extraction from COCOA: single-file and lazy-loading WebGL viewers,
the optional pyg4ometry backend, structured diagnostics, `--diff` geometry
comparison, and `--gltf` export. See `git log` for the detailed history
predating this file.
