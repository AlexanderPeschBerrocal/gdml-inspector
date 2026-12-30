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

### Check before upgrading

- `Geometry.load()` raises `ValueError` for an unknown `quality`, which was a
  `KeyError`, and for an unknown `backend` or a negative `max_objects` or
  `max_vertices`, which it accepted before (#128):

  ```python
  Geometry.load(path, backend="foo")  # before: used the Python backend
  Geometry.load(path, backend="python")  # now: name the backend you want
  ```

- `--include-world` and `Geometry.load(include_world=True)` draw the world on their
  own. Before, they had no effect without `--include-containers` if the world had
  daughters. Leave the option out to get the previous result (#113):

  ```python
  Geometry.load(path, include_world=True)  # before: without the world
  Geometry.load(path)  # now: the same placements as before
  ```

- Wrong option values stop the export with exit code 2: negative limits and
  tolerances, `--chunk-vertices` below 3, a `--port` outside 0 to 65535, and a
  `--gltf --out` name that does not end in `.glb` or `.gltf`, which got a GLB file
  before (#114).
- Solids that Geant4 cannot load give an `invalid-solid` error, so `--strict` fails,
  and are no longer drawn. Correct the solid, or export the rest without `--strict`
  (#196).
- `--diff` returns 2 instead of 1 for a file it cannot read. 1 now only means that
  it found differences (#114).
- Without `--out`, every export goes to a new private folder in the temporary
  directory and prints the full path, as `--serve` did already. The path was the same
  each time, other users could read the page, and a link placed there made the export
  overwrite another file. Scripts that used the old path, and `--reuse-assets`, now
  need `--out` (#200).
- `--gltf --out g.gltf` stops with exit code 2 if there is a `g.bin` that is not from
  the previous export to `g.gltf`, or has another size now. It was replaced without a
  message before. Remove the file or choose another name (#193).
- An existing `.gdml` file is never replaced by an output, whether it is an input or
  not. The export stops with exit code 2 (#193).
- A placement `scale` with components other than 1 and -1 gives an error, so
  `--strict` fails, and volumes keep their size, as in Geant4. Before, they were
  stretched without a message. `--diff` no longer reports such a scale as a change,
  but lists it under the limitations of the comparison (#197).
- `--diff` returns 1 instead of 0 for two files that differ in the `lunit` of a `tet`
  or of a facet of a `tessellated` solid (#194).
- `--view-state` stops the export with exit code 2 if the viewer could not load the
  view. Before, only the exported page reported this (#206).
- `--diff` finds more changes, so it can return 1 for two files that gave 0 before:
  changed copy numbers, auxiliary entries, property tables, materials in external
  files, and more solid parameters (#195).
- A file with several `<setup>` elements can show another world than before, because
  the setup named `Default` is used and no longer the first one. If the world of
  `Default` does not exist, the export fails. Export such files again:
  `--reuse-assets` keeps the old world. Such files can also give a new warning, which
  fails `--strict` with `--fail-on warning` or `--fail-on reference` (#198).
- The report of `--diff` has `complete: false` in more cases, also when both files
  have the same problem, such as a missing external file, an unknown unit or a scale
  of -2. The exit code does not show this: a script that takes 0 as
  "equal" must also check `complete`. The new field `incompleteReasons` says why
  (#195).
- In windows, and for screenshots, that are taller than wide, the viewers show more of
  the scene at the same distance, so saved views look smaller there. Other shapes look
  the same as before (#203).
- A saved view edited by hand whose wedge starts outside -180 to 180 degrees is cut at
  that angle. It was cut at -180 or 180 degrees before. Views saved by the viewers are
  not affected (#204).

### Command line

- An output path that is also an input no longer replaces the GDML file: the export
  stops with exit code 2 and writes nothing. This covers `--out`, `--report`,
  `--bundle` and the files written beside them, and as inputs also the files that the
  GDML file refers to, `--view-state` and `--grouping-rules`. Two outputs with the same
  path are refused too, and so is an output in a folder whose path is that of another
  output (#193).
- Options that have no effect give a warning, such as `--port` without `--serve`,
  `--fail-on` without `--strict` or a `--default-load` name that does not exist
  (#114).
- Exporting a lazy viewer to the same place again removes the files of the previous
  export that are no longer used. Files left behind by earlier versions stay: delete
  the `.assets` folder once and export again to get rid of them (#115).
- An export without `--out` that fails or is stopped with Ctrl+C no longer leaves an
  empty folder in the temporary directory. If it has already written files, it says
  in which folder they are (#232).
- `--view-state` embeds only the entries that the viewer knows. Notes and paths added
  to the file stayed in the page before, also with `--redact-paths` (#206).
- With `--backend pyg4ometry`, an export could contain text from other local files.
  pyg4ometry now gets a checked temporary copy of the GDML file and opens no other
  files (#206).
- Warnings show only the start of long values and no local paths, also for a failure
  of pyg4ometry. `--reuse-assets --redact-paths` removes the reason of such a failure
  from an existing export (#206).
- `--gltf` accepts `--redact-paths`. Its files never contain local paths (#206).
- Every option has a help text, and `--help` shows the defaults in all modes.
  Combining two modes, such as `--diff --gltf`, says that this is not possible (#114).

### Python API

- `Geometry.load()` accepts the file name as a string (#128).
- The package has a `py.typed` marker, so type checkers such as mypy use the types of
  `gdml_inspector.api`. They can now report errors in code that uses it (#111).

### Installation

- The `pyg4ometry` extra asks for pyg4ometry 1.2.2 or newer. With older versions,
  every solid was drawn by the Python mesher, with a warning (#111).
- The package metadata lists the supported Python versions and links to the
  documentation and this changelog (#111).

### GDML support

- A file that holds only a world volume, such as a single part, is now drawn. It
  gave an empty page before. This applies to every export and to `Geometry.load()`
  (#145).
- Geant4's units, such as `mrad`, `km` and `Ang`, are all supported, also inside
  expressions (`x="2*cm"`) and for quantities such as energies and densities. New
  in expressions are `min`, `max`, `sinh`, `cosh`, `tanh`, `log10` and the
  constants `e` and `gamma`. Before, such values gave wrong dimensions with an
  error or a warning (#118).
- A `deltaphi` above 360 degrees is drawn as one full turn, as in Geant4, and no
  longer as an overlapping mesh. A `polycone` or `polyhedra` with a zero or negative
  `deltaphi` is also a full turn. Such angles and theta ranges that go beyond 180
  degrees give a warning. Sweeps just below 360 degrees now have end faces (#121).
- Solids are checked like in Geant4, which cannot load a file with, for example, a
  zero or negative length, `rmin` above `rmax`, or a `tube` without `deltaphi`. They
  were drawn without a message before. Now they give an `invalid-solid` error and
  count as not drawn, also if no volume uses them. The same holds for a drawn solid
  without volume, such as a flat box because of an unknown number (#196).
- A volume with an undefined material and a file without a world in `<setup>` give
  a warning, because Geant4 does not accept them. With `--strict --fail-on
  reference` the export fails (#169).
- With several `<setup>` elements, the world is that of the setup named `Default`, as
  in Geant4, also in external files and comparisons. It was that of the first one. A
  warning names the setup that is used and the others if their worlds differ, or if
  none is named `Default`, because Geant4 then finds no world by default. If the
  world does not exist, the error names its setup and the others, also with `--gltf`,
  which gave a traceback before (#198).
- If an external file cannot be used, the error names it by its path below the input
  directory, so files with the same name in different folders can be told apart (#198).
- Files that include parts of themselves from other files as XML entities
  (`<!ENTITY materials SYSTEM "materials.xml">`) can now be read. Only `.xml` and
  `.gdml` files in the input directory are opened, and no hidden ones, so that an
  export cannot show text from private files (#119, #206).

### Comparing geometries

- When the solid or material of repeated, same-named placements changes, `--diff`
  and `--compare` report each copy that stayed in place as changed. They were
  ambiguous before (#129).
- `lunit` of a `tet` or of a facet is compared. Before, a tenfold change of size gave
  "no difference". Facets with `type="RELATIVE"` are compared by their resulting
  vertices, so they equal absolute facets in the same place (#194).
- Units are applied to the same values as in Geant4. Angles of `twistedtrap`,
  `twistedtubs` (`totphi`) and `reflectedSolid` were compared as lengths, and numbers
  without a unit, such as `cutTube` normals and `dx` and `dy` of an `elcone`, changed
  with `lunit`. Of a `cutTube` normal, only the direction is compared (#194).
- `--diff` and `--compare` no longer miss these changes (#195):
  - materials in external files, which were compared by name only;
  - the numbers in the property tables of a material, and densities given by name
    (`Dref`);
  - the solid that a `reflectedSolid` refers to;
  - values such as `PhiTwist` or a density that use the variable of a `<loop>`, in the
    loop or before it: all of them had the value of its last step;
  - the definition that Geant4 reads first, when several files or Geant4 itself have a
    material, element or isotope of the same name;
  - copy numbers and auxiliary entries such as `SensDet`.
- When something could not be compared, the summary ends with `COMPARISON INCOMPLETE`
  and the reasons, and neither it nor the comparison page says "No differences in the
  compared fields" (#195).

### Releases

- A release is only made from a commit of `main` for which all CI workflows passed,
  also if the tag is pushed by hand. The packages are built in a job that cannot
  write to the repository (#219).

### Viewers

- Surfaces are shaded, so the faces of an opaque solid can be told apart. Untick
  **Shaded surfaces** for flat material colours; saved views remember the choice.
  The status colours of a comparison stay flat (#133).
- Small parts far from the origin are drawn and selected in the right depth order.
  A part of 0.3 mm at 14 m showed patches of what is behind it. Selection and
  translucent views also use a more precise depth buffer, which matters for thin
  gaps in large detectors (#172).
- The viewers work without a mouse. On a touch screen, one finger rotates and two
  fingers pan and zoom. With the 3D view focused, the arrow keys rotate, Shift and
  arrow keys pan, and `+` and `-` zoom. The change list of a comparison can be used
  with the keyboard, and all controls have names for screen readers (#132).
- In the hierarchy, Enter now selects a row. Use Space to show or hide it (#132).
- **Hide panel** gives the 3D view the whole window, and the panel is narrower in
  small windows (#132).
- Volumes, solids and materials may have names such as `constructor` or
  `__proto__`. The lazy viewer stayed empty for such a volume, and a material
  called `__proto__` was missing from the material list (#131).
- Rotating or panning no longer changes the selection in the standalone viewer and
  in comparisons. In the lazy viewer this still happened when a drag ended where it
  began (#199).
- **Fit all**, **Fit selection**, **Focus**, **Reset Camera** and the axis views show
  the whole target in narrow windows and in side-by-side comparisons, and so do
  screenshots of another shape. The sides were cut off (#203).
- The detector no longer disappears when zooming out, or in linked views when one
  geometry is much larger. Zooming in an orthographic view no longer cuts off the
  nearest parts (#203).
- The first drag after an XZ or YZ view continues that view, with z upright. It turned
  the picture by 90 degrees or more before (#203).
- Panning moves the picture with the pointer in every view direction and window size.
  Before, it was reversed in some axis views, and vertical drags did nothing or moved
  the picture sideways in the XZ and YZ views (#201).
- The lazy viewer draws what its controls show, in whatever order the data arrives
  (#202):
  - **Hide all**, or unticking a layer, while a subsystem loads keeps those layers
    off. They were loaded and drawn with their boxes unticked;
  - unticking a layer that failed to load also removes it from **Retry failed
    chunks**;
  - loading a view resets hide and isolate, as in the standalone viewer, also if the
    view was saved before the hierarchy was opened;
  - **Focus**, **Fit all** and **Load view** end on the last one clicked, also if the
    data for an earlier one arrives later, and do not undo moving the view by hand
    in the meantime. A view without some sections, such as one with only a camera,
    leaves those of the view before it alone;
  - if the placement metadata cannot be loaded, **Load view** names the parts of the
    view that were not applied. Filters and colours chosen before are drawn as soon
    as the metadata is there;
  - a memory budget no longer unloads a part of a layer that is just being shown.
- The layers of a subsystem or a saved view load in parallel, as with **Load all**
  (#202).
- Many translucent surfaces behind each other keep their colour. Close to or inside a
  detector with hundreds of them, the picture turned white, black or a wrong colour,
  and further away the colours were a little off (#253).
- The standalone viewer and comparisons draw only when something changes, so an idle
  page no longer keeps the graphics card busy. The hidden views of a comparison draw
  nothing; they filled the console with errors before (#204).
- In the standalone viewer, wireframe lines show a custom background, the selection
  and opacity overrides that were set before the wireframe was switched on or its kind
  of edges changed. They could be nearly black on black. In a comparison, the lines of
  all selected placements are highlighted, not only those of the first (#204).
- Typing 270 for the start of the clipping wedge cuts at 270 degrees and shows the same
  angle as -90; it cut at 180 before. The number boxes of the clipping panel show the
  applied value once you leave them or press Enter (#204).
- The navigation hint no longer covers the scale bar in narrow windows and comparisons,
  and the bar is shorter in very narrow views, where it was cut off (#204).

### Project

- Between releases, the version is a development version, such as `2026.12.1.dev0`
  after `2026.12.0`. A checkout reported the version of the last release before, and
  so did its exports (#217).
- The commands in the README and the user guide run as written in a checkout, and
  `examples/detector-modified.gdml` is an example for `--diff` and `--compare` (#217).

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
