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
- A breaking change gets its own entry below under **Check before upgrading**
  showing the old access pattern next to the new one, not just a one-line
  mention.

The command line is not covered by these rules: any release can change options,
defaults, exit codes and reports. Changes that can break scripts are listed under
**Check before upgrading** too. What works with older exports and saved views is
described in [export compatibility](docs/limitations.md#export-compatibility).

Release tooling is documented in [docs/releasing.md](docs/releasing.md).
Changelog entries are maintained by hand; development changes belong under
`Unreleased` until a release is prepared.

## Package version

Distinct from the `gdml_inspector.api` policy above, this is the package's
own version (`pyproject.toml`'s `version` field, what `--version` reports,
what `pip show gdml-inspector` shows): **CalVer, `YYYY.M.PATCH`** — the
year and month of the release, then a counter that restarts at 0 each month
(`2026.12.0`, `2026.12.1`, `2027.1.0`). Between releases, `main` has a
development version, such as `2026.12.1.dev0` after `2026.12.0`. Releases up
to 0.3.0 used Semantic Versioning. `pyproject.toml`'s `version` field is the one authoritative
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

## [2027.1.0] - 2027-01-02

This release makes the results more reliable: units, angles, solids and setups follow
Geant4 more closely, `--diff` finds changes that it missed and says when a comparison
is incomplete, and exports no longer overwrite input files. The viewers shade surfaces,
work with keyboard and touch, and have many display errors fixed.

### Check before upgrading

Exports:

- **Without `--out`, every export goes to a new private folder** in the temporary
  directory and prints the full path, as `--serve` did already. The path was the same
  each time and other users could read the page. Scripts that used the old path, and
  `--reuse-assets`, now need `--out` (#200).
- **`--strict` can fail for files that passed before.** These are now errors: solids
  that Geant4 cannot load, which are also no longer drawn (#196), and a placement
  `scale` with components other than 1 and -1, which no longer stretches the volume
  (#197). The `unit` of an inline `scale` counts too, as in Geant4: `-1` with
  `unit="cm"` is -10 (#230). So is a solid with a number that cannot be evaluated: it
  is no longer drawn with a default value (#208). A placement whose position, rotation
  or scale cannot be evaluated is still drawn with the default value, but this is an
  error and no longer a warning (#271). With `--fail-on warning` or
  `--fail-on reference`, undefined materials (#169), materials that are defined after
  their use (#209), unclear `<setup>` elements (#198) and ignored units (#243) can fail
  too.
- **Expressions follow Geant4, so some results change.** `2^3^2` is now 64 and not 512.
  `7%4` and `1_0` are rejected, and so are two indices for a matrix with one row or one
  column: write `M[2]` and not `M[1,2]` (#208).
- **`--backend pyg4ometry` uses the Python mesher for more files.** pyg4ometry calculates
  some expressions differently from Geant4: comparisons, `**`, hexadecimal numbers,
  a sign in front of a power (`-2^2`) and two matrix indices (`M[2,1]`). A file with
  them gives a `pyg4ometry-fallback` warning, and solids that only pyg4ometry can mesh
  are not drawn (#208, #272).
- **A file with several `<setup>` elements can show another world.** The setup named
  `Default` is used, as in Geant4, and no longer the first one. If its world does not
  exist, the export fails. Export such files again: `--reuse-assets` keeps the old
  world (#198).
- **Outputs no longer replace input files.** The export stops with exit code 2 if an
  output path is an input or an existing `.gdml` file, if two outputs share a path, or
  if `--gltf --out g.gltf` finds a `g.bin` that is not from the previous export
  (#193).
- **Wrong option values stop the export** with exit code 2: negative limits and
  tolerances, `--chunk-vertices` below 3, a `--port` outside 0 to 65535, a `--gltf`
  output that does not end in `.glb` or `.gltf` (#114), and a `--view-state` file that
  the viewer could not load (#206).

`--diff`:

- **`--diff` finds more changes**, so it can return 1 for two files that gave 0 before
  (#194, #195, #245). See "Comparing two files" below.
- **Exit code 0 does not mean that everything was compared.** Also check `complete` in
  the report: it is `false` in more cases than before, and the new field
  `incompleteReasons` says why (#195).
- **`--diff` finds fewer false changes**, so it can return 0 for two files that gave 1
  before (#248, #214). In the report, `T`, `P` and `MEE` are in K, pascal and eV, without an
  entry for their unit. One given by name has the same key, for example `T` and not
  `Tref`.
- **`--diff` returns 2 instead of 1 for a file it cannot read.** 1 now only means that
  it found differences (#114).

Python API and `--include-world`:

- **`Geometry.load()` raises `ValueError` for wrong arguments:** an unknown `quality`,
  which was a `KeyError`, and an unknown `backend` or a negative `max_objects` or
  `max_vertices`, which it accepted before (#128):

  ```python
  Geometry.load(path, backend="foo")  # before: used the Python backend
  Geometry.load(path, backend="python")  # now: name the backend you want
  ```

- **`--include-world` and `include_world=True` draw the world on their own.** Before,
  they had no effect without `--include-containers` if the world had daughters. Leave
  the option out to get the previous result (#113):

  ```python
  Geometry.load(path, include_world=True)  # before: without the world
  Geometry.load(path)  # now: the same placements as before
  ```

Saved views:

- **Saved views look smaller in windows and screenshots that are taller than wide.**
  Other shapes look the same as before (#203).
- A view edited by hand whose clipping wedge starts outside -180 to 180 degrees is now
  cut at that angle, and no longer at -180 or 180 degrees (#204).

### GDML support

- A file that holds only a world volume, such as a single part, is drawn. It gave an
  empty page before (#145).
- All units of Geant4, such as `mrad`, `km` and `Ang`, also inside expressions
  (`x="2*cm"`). New in expressions are `min`, `max`, `sinh`, `cosh`, `tanh`, `log10`
  and the constants `e` and `gamma` (#118).
- Expressions are read as in Geant4: spaces and zeros in front (`" 20"`, `010*2`),
  hexadecimal numbers, constants named like Python keywords (`lambda`), comparisons
  and logic (`(a>2)*5`, `&&`, `||`), and one index for a matrix with one row. Very long
  expressions no longer fail (#208).
- The sections of an `xtru` are used in the order of the file, as in Geant4. A solid with
  a missing or descending `zOrder` was not drawn (#208).
- Files that include parts of themselves as XML entities
  (`<!ENTITY materials SYSTEM "materials.xml">`) can be read. The included files must
  be `.xml` or `.gdml` files in the input directory, and not hidden (#119, #206).
- All `<define>`, `<materials>`, `<solids>`, `<structure>` and `<userinfo>` sections of
  a file are read, in their order. Only the first of each kind was used before, so
  solids and volumes were missing. This includes a `<define>` inside `<materials>` or
  `<solids>`. If a later `<define>` repeats the name of a position, rotation or scale,
  each reference uses the last definition before it (#209).
- Solids are checked as in Geant4, for example for zero or negative lengths, `rmin`
  above `rmax`, or a `tube` without `deltaphi`. A solid that fails gives an
  `invalid-solid` error, also if no volume uses it (#196).
- A `deltaphi` above 360 degrees is drawn as one full turn, and so is a zero or
  negative one of a `polycone` or `polyhedra`. These cases, and theta ranges beyond
  180 degrees, give a warning. Sweeps just below 360 degrees have end faces (#121).
- A `lunit` on a `zplane` no longer changes the size of a `polycone` or `polyhedra`:
  Geant4 uses the unit of the solid. A unit on a `zplane`, `rzpoint`, `twoDimVertex` or
  `section` that differs from it gives a warning (#243).
- With `--backend pyg4ometry`, `tessellated` solids whose facets have a `lunit` have the
  right size (#243).
- Spaces in the brackets of a name, such as `box[i, 2]`, and an empty index are read
  as in Geant4. A `<loop>` with such a name was left out (#245).
- An undefined material and a missing world in `<setup>` give a warning (#169).
- Error messages name the setup whose world is missing, and external files by their
  path below the input directory (#198).

### Viewers

New:

- Surfaces are shaded, so the faces of an opaque solid can be told apart. Untick
  **Shaded surfaces** for flat material colours (#133).
- The viewers work without a mouse. On a touch screen, one finger rotates and two
  fingers pan and zoom. With the 3D view focused, the arrow keys rotate, Shift and
  arrow keys pan, and `+` and `-` zoom. All controls have names for screen readers.
  In the hierarchy, Enter now selects a row and Space shows or hides it (#132).
- **Hide panel** gives the 3D view the whole window (#132).

Fixed in all viewers:

- **Fit all**, **Fit selection**, **Focus**, **Reset Camera** and the axis views show
  the whole target in narrow windows, side-by-side comparisons and screenshots. The
  sides were cut off (#203).
- The detector no longer disappears when zooming out, nearest parts are no longer cut
  off when zooming in an orthographic view, and the first drag after an XZ or YZ view
  no longer turns the picture by 90 degrees (#203).
- Panning moves the picture with the pointer in every view direction (#201).
- A saved view whose up direction is zero or along the line of sight shows the
  geometry, with another up direction and a warning. The picture was empty until the
  first rotation (#268).
- Rotating or panning no longer changes the selection (#199).
- Small parts far from the origin are drawn and selected in the right depth order
  (#172).
- Hundreds of translucent surfaces behind each other keep their colour. The picture
  could turn white, black or a wrong colour (#253).
- Volumes, solids and materials may have names such as `constructor` or `__proto__`
  (#131).
- Printing the page or saving it as PDF shows the 3D view. It was black, and the axis
  labels were in the wrong places (#260).
- The number boxes of the clipping panel show the applied value. A wedge start of 270
  degrees was cut at 180 (#204).

Fixed in the single-file viewer and in comparisons:

- An idle page no longer keeps the graphics card busy (#204).
- Wireframe lines follow the background, selection and opacity that were set before
  the wireframe was switched on. They could be nearly black on black (#204).
- The navigation hint no longer covers the scale bar in narrow windows (#204).
- **Filled surfaces** and **Invert selection** are aligned with their labels, and hints
  in the panel have a smaller font, as in the lazy viewer.

Fixed in the lazy viewer (#202, #205):

- Instead of an empty scene, the viewer says that no layer is loaded and offers **Load
  all**. A page opened as `file://` shows how to serve it, and one whose data is
  missing says so.
- Layers that were hidden while they loaded stay hidden, and are not loaded again by
  **Retry failed chunks**.
- **Load view** resets hide and isolate, and names the parts of the view that could
  not be applied if the placement metadata is missing.
- If **Focus**, **Fit all** and **Load view** follow each other quickly, the last one
  counts. None of them undoes moving the view by hand in the meantime.
- A memory budget no longer unloads part of a layer that is just being shown.
- The layers of a subsystem or a saved view load in parallel.

### Comparing two files

- `--diff` and `--compare` no longer miss changes of:
  - the `lunit` of a `tet` or of a facet, where a tenfold change of size gave "no
    difference" (#194);
  - copy numbers and auxiliary entries such as `SensDet` (#195);
  - materials in external files, numbers in property tables, and densities given by
    name (#195);
  - optical surfaces: the skin surface of a volume and the border surfaces between
    placements, with all properties of the `opticalsurface` (#245);
  - the solid that a `reflectedSolid` refers to, and values that use the variable of a
    `<loop>` (#195).
- Units are applied to the same values as in Geant4. Some angles and numbers without a
  unit were compared as lengths, for example of `twistedtrap`, `cutTube` and `elcone`.
  Relative and absolute facets in the same place are equal (#194).
- If several files, or a file and Geant4 itself, define a material, element or isotope
  of the same name, the definition that Geant4 reads first is compared (#195).
- When something could not be compared, the summary ends with `COMPARISON INCOMPLETE`
  and the reasons (#195). A `scale` that Geant4 does not support is listed there, and
  no longer as a change (#197).
- When the solid or material of repeated placements with the same name changes, each
  copy that stayed in place is reported as changed. They were ambiguous before (#129).
- Placements with equal geometry are no longer reported as added, removed or moved:
  - copies of replicas, divisions and parameterised volumes whose volume has a new
    address, such as `Cube0x78f900[0]` (#248);
  - unnamed placements that have the name `<volume>_PV` in the other file, as Geant4
    writes it (#248);
  - copies with new addresses if some of these also occur in the other file (#214).
- Two copies such as `px0x0` and `px0x1` that exchange their places are also found if
  the address of their mother changed (#214).
- If border surfaces lead to another copy of a placement and only the address in its name
  tells them apart, the comparison is incomplete and says so. It did not notice this
  before (#248).
- The semantic path of copies of a replica, a division or a parameterised volume has no
  address any more: it ends with `Cube[0]` and not `Cube0x78f900[0]`, as for other
  placements. This changes the details of a selected part, `Placement.semantic_path` of
  the API and the layers grouped by hierarchy, where `Cube0x1[0]` and `Cube0x2[0]` in one
  mother now share a layer (#248).
- Equal values are no longer reported as changes: a default that only one file writes
  out, such as `rmin="0"` of a `tube`, a zero position in a Boolean or `T` of 293.15 K;
  `T`, `P` and `MEE` in other units; and the rows of a property table in another order
  (#214).
- On a comparison page, clicking the background or an unchanged part in one view also
  clears the selection in the other views. It stayed highlighted there (#239).
- Names such as `cell10x10` and `cell10x20` are shown in full in the results of `--diff`
  and `--compare`, in the details of a part and in `Placement.semantic_path` of the API.
  All of them were shown as `cell1`, because Geant4 takes the end for an address (#294).

### Exports

- With `--backend pyg4ometry`, an export could contain text from other local files.
  pyg4ometry now gets a checked temporary copy of the GDML file and opens no other
  files (#206).
- `--view-state` embeds only the entries that the viewer knows. Notes and paths added
  to the file stayed in the page, also with `--redact-paths` (#206).
- Warnings show only the start of long values and no local paths. To clean an existing
  lazy export, use `--reuse-assets --redact-paths` (#206).
- `--gltf` accepts `--redact-paths`. Its files never contain local paths (#206).
- Exporting a lazy viewer to the same place again removes files of the previous export
  that are no longer used. Files left by earlier versions stay: delete the `.assets`
  folder once and export again (#115).
- Options that have no effect give a warning, such as `--port` without `--serve`.
  `--help` explains every option and shows the defaults (#114).
- A failed `--serve` export without `--out` no longer leaves an empty folder in the
  temporary directory (#232).

### Python API and installation

- `Geometry.load()` accepts the file name as a string (#128).
- The package has a `py.typed` marker, so type checkers such as mypy use its types.
  They can now report errors in code that uses `gdml_inspector.api` (#111).
- The `pyg4ometry` extra needs pyg4ometry 1.2.2 or newer. With older versions, every
  solid was drawn by the Python mesher, with a warning (#111).

### Project

- The documentation is now a searchable site: <https://gdml-inspector.readthedocs.io/>
  (#19).
- Between releases, the version is a development version such as `2026.12.1.dev0`. A
  checkout, and its exports, reported the version of the last release before (#217).
- The commands in the README and the user guide run as written in a checkout. The new
  `examples/detector-modified.gdml` is an example for `--diff` and `--compare` (#217).
- Releases are only made from commits of `main` that passed all checks (#219).

## [2026.12.0] - 2026-12-23

Since 0.3.0 the lazy viewer has caught up with the single-file viewer, many more
GDML features are supported, and two geometries can be compared side by side.

### Check before upgrading

- **The built-in Python mesher is now the default**, even when pyg4ometry is
  installed, on the command line and in `Geometry.load()`. `auto` means `python`.
  To keep using pyg4ometry, pass `--backend pyg4ometry` or `backend="pyg4ometry"`
  (#120).
- **`--diff` compares the GDML structure instead of meshes** (#88). It covers
  solids, Boolean operands and materials by content. Definitions that were only
  renamed, reordered or written in other units no longer count as changes. The
  JSON report has `schema` 2: `summary` gains `uncomparable`, `material` changes
  gain `properties`, changed values gain `unit`, `backendA` and `backendB` are
  `"structure"`, and `complete` and `coverage` are new. `--backend`,
  `--max-objects` and `--max-vertices` are accepted but ignored, and exit code 3
  no longer occurs. `--angle-tolerance` and `--relative-tolerance` are new.
- **`--max-objects` and `--max-vertices` are hard caps** in every export mode. The
  first object that does not fit ends the export. Some modes went over the limit
  by one object before.
- **`--strict --fail-on X` also fails on errors.** `--fail-on` replaced the default
  instead of adding to it, so a check could pass despite errors (#112).
- **`--strict` can fail for files that passed before.** Unknown length and angle
  units, and Booleans that name a missing solid, are now errors.
- **`--serve` offers only the exported page and its assets**, to `localhost` and
  `127.0.0.1`. It served the whole output folder, which other users of the machine
  could read. Without `--out`, it now writes to a new private folder and prints
  the path (#127).
- **`--reuse-assets` needs an export made with this version or later.** Rebuild
  older lazy exports once.
- **Versions are now `YYYY.M.PATCH`** (CalVer) and no longer say how compatible a
  release is. Breaking changes are listed here; see the
  [versioning policy](https://github.com/AlexanderPeschBerrocal/gdml-inspector/blob/main/CHANGELOG.md#versioning-policy).

### GDML support

- More solids without pyg4ometry: `trd`, `trap`, `polycone`, `polyhedra`, `torus`,
  `eltube`, `xtru`, `sphere`, `orb`, `ellipsoid`, `para`, `tet` and `tessellated`
  (#83, #87, #104).
- Exact Boolean solids. `union`, `subtraction` and `intersection` are computed from
  both operands; before, the result was only approximated (#83).
- Replicas, divisions, parameterised volumes, `<loop>` elements and external files
  are expanded, following Geant4 (#87, #116).
- `quantity`, `matrix` and `expression` definitions (#87).
- When a solid, volume or assembly is defined twice, the first definition is used,
  as in Geant4, with a warning. The last one was used before (#117).
- A Boolean solid that refers to itself gives a clear error (#44).

See the [limitations](https://github.com/AlexanderPeschBerrocal/gdml-inspector/blob/main/docs/limitations.md)
for what is not supported.

### Viewers

New in the single-file and the lazy viewer:

- A searchable tree of all placements, with hide, isolate and focus.
- Exact picking: a click selects what is visible at that pixel, highlights it, and
  shows its path, material, solid parameters and transforms.
- Filters by text, material and solid type now work in both viewers, with exclude,
  invert and searches limited to one field such as `material:`.
- Clipping planes along x, y and z or at any angle, in addition to the phi wedge.
- Editable material colours, opacity per material or placement, custom backgrounds
  and presentation presets.
- Order-independent transparency, and a wireframe of feature edges or all edges.
- Orthographic projection, a scale bar, fit buttons, and lines of constant
  pseudorapidity η (#98).
- Screenshots at a chosen size, with optional transparent background, axes, scale
  bar, caption and legend.
- **Save view** and **Load view**. `--view-state FILE` embeds a saved view in an
  export.
- A diagnostics panel, and a summary of how many placements were drawn, left out or
  cut off by the limits.
- A message in the page when WebGL is missing or the browser stops the 3D graphics
  (#130).

New in the lazy viewer:

- A light theme and the wireframe, as in the single-file viewer.
- Repeated shapes are stored and drawn as instances, which makes exports with many
  copies much smaller. See `--instancing`.
- Limited parallel downloads, **Retry** for failed layers, and an optional GPU
  budget. **Load all** loads layers in parallel and redraws less often (#140).
- `--grouping`, `--group-depth`, `--grid-cell` and `--grouping-rules` choose how
  objects are sorted into layers.

### Comparing two files

- `--compare A.gdml B.gdml` writes one page with both geometries, side by side or as
  a coloured overlay, with linked cameras and clipping and a searchable list of
  changes (#85, #86).

### Exports

- Exports record their origin: tool version, input digests (external files
  included) and settings. The same input and explicit options give identical files;
  `--redact-paths` leaves out the absolute source path.
- `--bundle ARCHIVE.zip` packs a lazy export into one archive.
- Large lazy exports need less memory; `--memory-budget` limits the geometry held
  while exporting.
- `--report-format full` adds completeness and provenance to the JSON report.
- HTML exports warn when the page is too large for a browser (about 537 MB) and
  would open empty (#123).

### Fixed

- Names from the GDML could insert HTML into the single-file viewer. They are now
  escaped.
- Pages stayed blank when a name contained `<!--` and `<script` (#124), and names
  that look like a template placeholder, such as `__SCENE__`, were replaced.
- Boxes were drawn inside out, and tube and cone segments had open sides.
- glTF exports lost placements when siblings shared a name or had none (#125). An
  export with nothing to draw is now valid glTF, and large exports need less time
  and memory (#126).
- `--backend pyg4ometry` follows `--quality`, and handles Booleans that move their
  first operand (#120).
- A layer switched off while loading no longer stays in memory.

### Project

- The project is licensed under the BSD 3-Clause License.
- The source distribution contains everything its tests need (#109).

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
