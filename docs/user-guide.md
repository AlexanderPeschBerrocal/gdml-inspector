# User guide

[Documentation index](README.md) · [Installation](../README.md#installation)

## Export and serve a viewer

A standalone export embeds geometry and browser assets in one offline HTML file:

```bash
gdml-inspector examples/detector.gdml --backend python --out exports/detector.html
```

Open the HTML directly, or add `--serve` to start a local HTTP server and open
the browser. The server binds to localhost on port 8765 by default; use `--port`
to change it. On a remote/headless machine, use `--serve --no-browser` and forward
that port, then open it as `localhost`; requests for any other host name are refused.
The server only offers the exported page and its assets, but every user logged in to
the same machine can open those while it runs.
Without `--out`, every export goes to a new folder in the system temporary directory
that only you can open. The full path is printed on completion. The folder stays
until you or the system delete it. `python -m gdml_inspector` provides the same CLI.

Exporting to the same path again replaces the previous export. No mode writes over
a file that it reads, including files that the GDML file refers to, or uses one path
for two outputs, such as `--out` and `--report`, or for a file and a folder. It stops
with exit code 2 before anything is written. An existing `.gdml` file is never replaced,
even if the input does not refer to it. Files of other types are not recognised if only
an external file that cannot be read refers to them.

For larger geometries, export independently loadable layers:

```bash
gdml-inspector examples/detector.gdml --lazy --backend python \
  --out exports/detector.html --serve
```

Lazy exports require HTTP and the **entire `detector.assets/` directory** beside
the HTML: it contains binary geometry and JSON placement metadata. `file://`
cannot fetch those assets; a page opened that way shows a command that serves its
folder. `gdml-inspector-lazy` is an equivalent entry point.
Exporting to the same `--out` again removes the files of the previous export that
are no longer used; other files in the directory stay.
The viewer initially loads no geometry, unless the file holds only a world
volume; choose layers or use **Load all**, in the panel or in the message over the
empty scene.
`--default-load Tracker` loads a named subsystem initially; `--default-load all`
loads everything. A supplied `--view-state FILE` takes precedence.

Volumes that contain other volumes are not drawn, because they would hide their
contents. Neither are volumes of `Galactic` material. `--include-containers` draws
both, except the world, and `--include-world` draws the world. To see inside, lower
their [opacity](#materials-and-opacity) or [cut them away](#cut-away-surfaces).

Both modes offer the controls below. Older exports can lack newer controls or
metadata; see [export compatibility](limitations.md#export-compatibility).

## Navigate and frame a detector

Drag to rotate, scroll to zoom, and Shift-drag to pan. On a touch screen, drag
with one finger to rotate; use two fingers to pan and pinch to zoom. With the
keyboard, move the focus to the 3D view: the arrow keys rotate, Shift and arrow
keys pan, and `+` and `-` zoom. **Hide panel** gives the view the whole window.
Rotating keeps the axis that points up on the screen upright: z after an XZ or YZ
view, otherwise y.
Panning moves the picture with the pointer in every view direction. In perspective,
this is exact at the depth of the camera target; nearer parts move faster and
farther ones slower.

Six axis-view buttons
provide consistent orientations. Choose perspective or orthographic projection;
switching projection keeps the camera orientation and target.

- **Fit all** frames the shown geometry after filters and hierarchy visibility;
  lazy mode includes only loaded geometry. With nothing shown it uses scene bounds.
- **Fit selection**, or **Focus** in the hierarchy/inspector, frames a selected subtree.
  Both show the whole target from every direction, also in narrow windows. A window
  or screenshot of another shape still shows it.
- **Reset Camera**, called **Reset view** in the lazy viewer, restores the initial orientation, centre and distance.
- In perspective you can zoom into the detector, past its outer parts. An
  orthographic view always shows the outermost parts; [cut them
  away](#cut-away-surfaces) to look inside.
- The scale bar is exact throughout an orthographic view. In perspective it is
  labelled **at the target** because nearer and farther surfaces have different scales.

### Read pseudorapidity

**η lines**, next to **Coordinate axes**, draws lines of constant pseudorapidity
η = 0, ±1, ±2, ±3 and ±4 from the origin, at polar angle θ = 2·atan(e^−η) from
+z. They lie in the r–z plane facing the camera: the plane through the z axis
and whichever screen direction lies more across the beam. Each η is drawn on
both sides of the beam line and labelled on the side towards screen right or up.
Use an XZ or YZ view for a flat r–z picture.

Lines end on the detector envelope: the cylinder around z with the largest |x|
or |y| and the largest |z| of the scene's bounding box. They start at the global
origin, because GDML records no interaction point, and measure η from the GDML
z axis. Clipping does not cut them. Saved views store the setting, and screenshots
include the lines and their labels whenever they are on.

## Find and inspect a component

<picture>
  <source media="(prefers-color-scheme: light)" srcset="assets/screenshots/overview-light.png">
  <img src="assets/screenshots/overview-dark.png" alt="The hierarchy with a search for ecal, and the material, solid and transforms of the selected part">
</picture>

Click a visible surface or select a hierarchy row. The placement inspector shows
its path, logical volume, material name, solid type, declared numeric parameters,
tessellated bounds, and local/global transforms where available. Lengths are in
mm and angles in radians. Declared parameters and mesh bounds are different
quantities. Approximation notes identify diagnosed solid limitations.

The hierarchy includes containers and assemblies. Expand branches, search for a
volume, path or solid reference, then use the row's checkbox, **Isolate**, or
**Focus**. **Clear isolation** restores the broader view. On the keyboard, the
arrow keys move through the rows and expand or collapse them, Enter selects a
row, and Space switches its checkbox. Copy actions copy the selected path or name.

In lazy mode, **Load hierarchy** or the first pick loads the placement index,
including placements in unloaded layers. Selecting a row can fetch its metadata
without loading its mesh. Bounds/transforms arrive from detail shards as needed;
**loading…** indicates that request is pending. Unloading a layer preserves its
selection, but hides its geometry. A filter or hierarchy action that hides the
selected object clears the selection.

Picking chooses the frontmost eligible surface, even if transparent or shown
only as wireframe. Hide an outer shell or use the hierarchy to select behind it.
[Inspection limits](limitations.md#inspection-and-rendering) describe precision
and placement-identity caveats.

## Filter and isolate geometry

<picture>
  <source media="(prefers-color-scheme: light)" srcset="assets/screenshots/filter-light.png">
  <img src="assets/screenshots/filter-dark.png" alt="The filter panel with a search for tracker; only the silicon tracker is shown">
</picture>

Search is literal, case-insensitive substring matching on original identifiers
and names with Geant4 address suffixes removed. Scope a term with:

| Prefix | Example | Matches |
| --- | --- | --- |
| `material:` | `material:G4_Si` | Material reference name |
| `volume:` | `volume:pixel` | Logical volume, including repeated placements |
| `name:` | `name:pixel_endcap_plus` | Placement name |
| `path:` | `path:world/pixel` | Placement path |
| `solid:` | `solid:pixel_disk` | Solid reference |
| `type:` | `type:tube` | Solid type |

Unknown prefixes and regex characters are ordinary text; there is no regex mode.
Material toggles match exact names, while `material:G4_Fe` also matches `G4_Fe2`.
Search, exclude, solid type and material toggles combine with AND; exclude takes
precedence. **Invert selection** complements that result, then hierarchy
hide/isolate applies on top. **Reset all** clears the object filters.

The panel distinguishes **matched** from **shown**. In lazy mode, filters use
metadata without fetching geometry, so a matching object may still be unloaded.
Saved views retain filters; separate named filter collections are not implemented.

## Cut away surfaces

<picture>
  <source media="(prefers-color-scheme: light)" srcset="assets/screenshots/clipping-light.png">
  <img src="assets/screenshots/clipping-dark.png" alt="The clipping panel with the plane x ≤ 0; the detector is cut in half along the beam axis">
</picture>

The **Clipping** panel has a phi wedge, x/y/z planes, paired planes for slabs,
and an arbitrary plane. Presets provide transverse, longitudinal and slab views.
Sliders and numeric inputs stay synchronized; positions use global mm.

- Phi is the global azimuth about +z, counter-clockwise from +x. Start and width
  are in degrees; wedges wrap across ±180°. A start outside that range is the same
  direction within it: 270 becomes -90. The width is 1° to 359°. Choose **Remove
  wedge** or **Keep wedge only**.
- An axis minimum keeps coordinates above its value; a maximum keeps those below.
- The arbitrary plane keeps `n · p >= offset` with a normalized normal.
  A zero normal is ignored.
- All enabled conditions intersect. Reset clears clipping.

Cuts are **open and uncapped**. They remove surface fragments without filling
cross-sections. Clipping affects surfaces, wireframe, highlight and picking,
but not coordinate axes or η lines. Saved views retain the full clipping state.

## Change appearance

### Materials and opacity

Under **Material appearance**, select a material and edit its colour or opacity.
Backend colours are the default. The optional seven-colour palette is designed
for common colour vision deficiencies; colours repeat after seven materials.
Explicit material colours override the palette. **Reset this material** clears
its overrides; **Reset all appearance** restores backend colours and alpha.

Select a placement to override its opacity. Placement opacity wins over material
opacity, which wins over backend alpha; global opacity multiplies the result.
Overrides stay attached to placement paths when selection changes or a filter
hides them. Later-loaded lazy layers receive the same settings. Per-placement
colour overrides are not implemented.

### Presentation and wireframe

| Preset | Filled surfaces | Wireframe | Global opacity | Transparency blending |
| --- | --- | --- | --- | --- |
| Opaque | On | Off | 100% | Off |
| Translucent | On | Off | 45% | On when available |
| Wireframe | Off | On | 100% | Off |

Presets set material opacity to 100% and clear placement opacity overrides.
They preserve colours, background, camera, clipping, filters and selection.
Manual display/appearance edits mark the preset **Custom**. Filled surfaces and
wireframe can also be toggled independently.

**Shaded surfaces** is on by default: faces turned away from a light near the
camera are darker, so the faces of an opaque solid can be told apart. Faces
turned towards the light keep the chosen colour. Switch it off for exact material
colours, for example to match a legend. Presets leave it as it is. In a comparison,
the status colours are never shaded.

**Feature edges** keeps mesh boundaries and creases of at least 30°, omitting
flat-face diagonals and shallow seams. **All triangle edges** shows triangulation.
Order-independent transparency improves overlapping translucent surfaces, with
a fallback where the required GPU capabilities are unavailable.

### Background

Light/dark mode changes the panel theme. Under **Presentation**, choose
**Custom colour** to change the canvas independently. Wireframe and highlight
colours adapt to that background. **Reset background** returns to the theme.
Appearance, backgrounds and presets are saved across both viewer modes.

## Save a screenshot

**Save PNG** captures the rendered scene without UI panels. Set width and height
(default 1920 × 1080), then choose the current background, white, black or
transparent. Optional annotations include axes, scale bar, a source/provenance
caption and a legend of shown materials (up to 14 entries, then a remainder count).

The image follows the output aspect ratio, so changing it changes horizontal
framing. Lazy screenshots capture only loaded, visible geometry. Transparent
backgrounds require two renders. Each dimension is capped at 8192 pixels or the
GPU limit, whichever is smaller; large captures need substantial memory.

To print the whole page or save it as PDF, use the browser's print command. The 3D
view keeps the shape and resolution of the window. **Hide panel** makes it larger.

If the 3D area shows a message that WebGL is not available, turn on hardware
acceleration in the browser settings and restart the browser.

## Control large exports

Use `--quality fast|medium|high` to choose curve tessellation. Lazy defaults to
`fast`; standalone defaults to `medium`. Set the same quality for comparable
meshes. `--max-objects` and `--max-vertices` stop before the first whole object
that would exceed the cap, with a diagnostic. They do not bound total process
memory; see [resource limits](limitations.md#rendering-and-size-limits).

Browsers cannot open a single-file viewer with more than about 537 MB of data; the
page stays empty. The export warns when this happens. The default vertex limit of
5,000,000 can already come close (533 MB for a full CMS detector), so use `--lazy`
for larger geometries instead of raising the limits.

Lazy-specific options include:

| Option | Purpose |
| --- | --- |
| `--chunk-vertices N` | Target vertices per part; one oversized solid stays whole |
| `--memory-budget MIB` | Budget for open chunk arrays; default 512, 0 unlimited |
| `--instancing auto\|off\|always` | Share repeated meshes within chunks; default auto |
| `--grouping cocoa\|hierarchy\|material\|spatial\|none` | Choose subsystem/layer grouping |

Instancing `auto` selects a shared-mesh layout when repetition makes it at most
75% of the baked size. Python still parses and builds the selected geometry
before serving; lazy loading primarily reduces browser transfer and GPU work.

### Group layers

The default `cocoa` strategy uses detector-specific name/shape heuristics.
`hierarchy` uses the first path segment below world as subsystem and the next
`--group-depth - 1` segments as layer. `material` groups by material and logical
volume. `spatial` uses a grid over bounding-box centres (`--grid-cell MM`, default
500); `none` produces one layer.

`--grouping-rules FILE.json` applies ordered rules before the strategy:

```json
{"version": 1, "rules": [
  {"match": {"path": "world/calo/*"}, "subsystem": "Calo", "layer": "inner"},
  {"match": {"material": "G4_Fe", "volume": "hcal*"}, "subsystem": "Iron"}
]}
```

All supplied match fields must match; the first matching rule wins. Supported
fields are `path`, `name`, `volume`, `material` and `solid`. Patterns use `fnmatch`
wildcards (`*`, `?`, `[seq]`) against original or address-stripped names;
`"exact": true` makes matching literal. Omitting `layer` retains the strategy's
layer. Invalid rules stop export with exit code 2. Fine grouping can reduce mesh
sharing because instancing does not share meshes across chunks.

### Manage browser loading

**Parallel downloads** defaults to 6 (range 1–32). Switching a layer off cancels
queued/in-flight requests; late results are discarded. Failed layers have a
**Retry** button, and **Retry failed chunks** retries all failures without using
the HTTP cache. Other layers remain usable.

While layers load, the view updates at most four times per second, and less often
when drawing is slow. Moving the camera always redraws at once.

**Unload hidden layers** is on by default. **GPU budget (MiB)** (0 = unlimited)
evicts hidden loaded layers, least recently shown first. It never evicts visible
layers and reports when those alone exceed the budget. The buffer estimate does
not include all browser/GPU overhead.

## Backends and fidelity

The default `--backend python` is the bundled mesher; `auto` means the same. With
the optional extra installed, `--backend pyg4ometry` meshes solids with pyg4ometry
(1.2.2 or newer) instead, for example to compare the two or to draw a solid type
the Python mesher does not support. It is never selected automatically. Both use
`--quality` and share placement traversal limits; see the
[solid support table](limitations.md#solid-support-and-fidelity) and parser caveats.

## Diagnostics and validation

Both viewers offer severity/category filters and **Download report (JSON)**.
Standalone diagnostics link to the hierarchy where a volume/solid can be located;
not every diagnostic has a placement target. Lazy diagnostics do not offer that link.

```bash
gdml-inspector examples/detector.gdml --backend python \
  --validate-only --strict --fail-on budget --report diagnostics.json --report-format full
```

`--validate-only` builds and reports without writing a viewer. `--strict` returns
5 for error-severity diagnostics; repeatable `--fail-on` adds severities or
categories to fail on, and errors always count. A strict export without `--validate-only` still writes
its viewer for inspection. These controls belong to standalone/lazy exports;
`--diff` has separate exit semantics and, of these, `--gltf` exposes `--report` only.

With `--report-format full`, the JSON object contains `completeness`,
`provenance` and `diagnostics`. By default the file contains only the diagnostics
array. Each diagnostic includes code, severity, category, construct, identifier, backend, message
and occurrence count. Categories distinguish unsupported constructs, references,
budgets, numeric fallbacks, backend issues and degenerate geometry. Counts
aggregate diagnostics, not detector completeness. See
[diagnostic limits](limitations.md#diagnostics).

Every export also prints a completeness summary, which the viewers show too: how many placements
it drew, drew with an approximated solid, could not mesh, left out by choice
(containers and the world) or cut at the object/vertex budget, out of the known
total. For example, `gdml-inspector examples/detector.gdml --max-objects 2` prints
`Completeness: drew 2 of 6 placements`, followed by one placement left out by
choice (the world) and three cut at the budget. Use a lazy export to draw more, or raise `--max-objects`/`--max-vertices`
if the file stays [small enough for a browser](#control-large-exports). See
[completeness](limitations.md#completeness) for what the counts mean.

## Saved views and sharing

**Save view** writes a `.view.json`; **Load view** restores it. It includes camera,
projection, appearance, clipping, filters, selected/hidden/isolated placements,
hierarchy expansion/search, and lazy layer selections. Diagnostics filters and
hierarchy scroll position are not saved. Use `--view-state FILE` to embed a view.
Entries that the viewer does not know, such as your own notes, are left out of the
export with a warning. The names in the view stay, also with `--redact-paths`.

A camera whose `up` is zero or along the line of sight, for example after editing the
file, keeps its direction and distance; the viewer uses another `up` and says so.

Unknown placements/materials/layers are skipped and reported. A different input
digest produces a stale-view warning. Invalid or newer-version files are rejected
before applying any settings; unknown keys are ignored with a warning. A view
replaces the current hide, isolate and filter settings, also when it has none. A section
that is missing from the file leaves the current settings alone. Views can
cross between viewer modes, with unsupported sections reported as ignored.

For portable lazy output:

```bash
gdml-inspector examples/detector.gdml --lazy --backend python \
  --out exports/detector.html --redact-paths --bundle exports/detector.zip
```

`--redact-paths` removes the absolute source path while retaining filename and
digest; geometry identifiers remain. Reproducible bytes require identical input
bytes/name, explicit options, tool/backend versions and output filename, plus
path redaction. ZIP entries use fixed ordering, timestamps and permissions.
Keep all bundled files together and serve the extracted lazy export over HTTP.

`--reuse-assets` refreshes a lazy viewer's HTML around existing assets. It rejects
changed input digests, changed explicit build options, incompatible schemas or
missing/corrupt assets with exit code 4. Options not explicitly supplied retain
the recorded build settings. It does not rerun parsing or strict diagnostics,
so `--strict`, `--report` and `--validate-only` have no effect with it.
It needs `--out`; for an export made without `--out`, pass the printed path.
[Export formats](export-formats.md) describes provenance and compatibility.

## Compare two geometries

```bash
gdml-inspector --diff examples/detector.gdml examples/detector-modified.gdml \
  --report exports/diff.json
```

The command parses both files without meshing, so every placement is compared
whatever its solid, and nothing depends on a backend, mesh quality or budget. It
prints and writes a summary of additions and removals and of changes to:

- the solid: its type and every parameter, including nested sections such as
  `zplane[1].rmax`, and the solids and transforms that it is made of, such as
  `second.x` or `position.x`;
- the material: density, state, Z/atom, composition through elements and
  isotopes, and the numbers in its property tables (`properties`), and its name when
  the content also differs. Of a changed table, the report has the size, the number of
  changed values and the first three of them;
- translation and orientation;
- the copy number (`copynumber`, 0 if the file gives none) and the auxiliary entries
  of the volume, such as `SensDet` (`auxiliary`);
- the optical surfaces: the `skinsurface` of the volume (`skinSurface`) and each
  `bordersurface` between the placement and another one (`borderSurfaces`), with the
  model, finish, type, value and properties of the `opticalsurface`. A changed border
  surface is a change of both placements. Between volumes that are placed several
  times, the [closest copies](limitations.md#geometry-comparison) are listed. Surfaces that nothing in the geometry uses
  are ignored;
- declared parameters of unexpanded replica/division/parameterised/file daughters.

Named definitions are inlined and compared by content: renaming a solid, material,
optical surface, matrix or position, reordering definitions, composition or auxiliary entries, or
writing lengths, angles and material quantities in other units does not create a
difference. A missing attribute equals its default if Geant4 always uses the same one:
`rmin` and `startphi` are 0, a Boolean without a position has a zero one, and a material
has 293.15 K and 1 atm. The rows of a property table can have any order. The vertices
of a `tet` or `tessellated` solid are compared where Geant4 places them, so the
`lunit` and `type="RELATIVE"` of a facet are part of its vertices. The text of
auxiliary entries is compared exactly, so `1` and `1.0` differ.

Placements are matched by their path, without the addresses that Geant4 adds to names,
such as `layer0x3a10f0` or `cell0x3a10f0[2]`. An unnamed placement is called like its
volume, and also matches the name that Geant4 writes for it, such as `leaf_PV`. Several
placements can have the same path then. If both files have the same short indices, as in
`px0x0` and `px0x1`, those with the same one pair first
([details](limitations.md#geometry-comparison)). The others pair when their volume,
content and transform are identical on both sides, and otherwise when exactly one
remaining copy of the volume has the same transform on each side, so a changed solid or
material is reported as a change. Copies that moved pair if they have the same address
in both files. Others that cannot be told apart are reported as ambiguous rather than
guessed.

A matched placement is *uncomparable* when something it depends on cannot be
described, such as a dangling Boolean operand, a material component that is not
defined or an unexpanded daughter. Geant4's own materials, such as `G4_Si`,
are compared by name and listed under `coverage`.

**Check `complete` before you take two files for equal.** It is false, with the
reasons in `incompleteReasons` and at the end of the text summary, when

- a group is ambiguous or a placement is uncomparable;
- something had to be guessed or left out in either file, even if it is the same in
  both: an external file that cannot be read, an unknown unit, an expression that
  cannot be evaluated, a loop that cannot run, a misplaced `define`, a missing volume, an undefined
  material, a skin or border surface of an unknown volume or placement, no world in `<setup>` or several setups without one named `Default`,
  or a scale whose effect in Geant4 is [not certain](limitations.md#geometry-comparison). Most of these also
  count in definitions that no placed volume uses. Of an unused material, solid or
  volume, the comparison does not check the values that only it reads: densities and
  other quantities, components and property tables, twist angles, the names of placed
  volumes, and copy numbers;
- the auxiliary entries in `<userinfo>`, such as regions, differ. They belong to the
  file and not to a placement, so they are not counted as a change.

A solid that Geant4 cannot load, a name defined twice and a loop that never runs do
not matter here, because their content is compared as Geant4 reads it. Of a file with
several worlds in `<setup>`, only the one that Geant4 uses by default is compared, and
the limitations of the report name the others.

Tolerances: `--tolerance` (default `1e-6` mm) for lengths; `--angle-tolerance`
(rad, default: the length tolerance) for angles, normalized orientation entries
and the components of `cutTube` normals; `--relative-tolerance` (default `1e-9`)
for dimensionless and material quantities, including property tables. `--backend`, `--max-objects` and `--max-vertices` are
accepted for compatibility and ignored. Exit codes: 0 no classified differences
(check `complete`), 1 added, removed, changed or ambiguous placements, 2 missing
or unreadable file, a wrong option or a `--report` path that is one of the inputs.

### View two geometries side by side

<picture>
  <source media="(prefers-color-scheme: light)" srcset="assets/screenshots/compare-light.png">
  <img src="assets/screenshots/compare-dark.png" alt="Two versions of a detector side by side, with changed parts in orange and a removed part in red">
</picture>

```bash
gdml-inspector --compare examples/detector.gdml examples/detector-modified.gdml \
  --out exports/compare.html
```

Writes one self-contained page with a full viewer for each file. The viewers'
control panels start hidden to give the views room; **Show controls** brings them
back. Every viewer control works in each pane on its own; build options (`--backend`, `--quality`,
`--include-containers`, `--include-world`, the budgets, `--redact-paths` and
`--serve`) apply to both files.

**Link cameras** (on by default) keeps the two cameras identical: orbiting,
panning, zooming, axis views, *Fit* and the projection setting in either pane
move both. Cameras are copied whole, including the target, so both panes look at
the same region of the shared detector frame and a moved placement appears
displaced between them. Turning the link on aligns the other pane to the pane you
navigated last (outlined); turning it off leaves both where they are. Filters,
appearance and selection stay independent.

**Link clipping** (on by default) does the same for the clipping panel: a wedge,
plane, preset or reset in either pane applies to both. Clipping positions are
global coordinates in mm, so the same cut removes the same region of the
detector frame in both files. Turning the link on copies the clipping of the
pane edited last to the other; turning it off keeps both cuts as they are. The
clipping link is independent of the camera link. Clipping is edited in a pane's
control panel (**Show controls**).

The page also runs the `--diff` comparison of the two files (it accepts the same
`--tolerance`, `--angle-tolerance` and `--relative-tolerance`) and shows:

- **Sources and result:** both file names and sha256 digests, the counts by status,
  the tolerances, and a warning listing the reasons and limitations whenever the
  comparison is incomplete or limited. "No differences in the compared fields" is
  only shown for a complete comparison.
- **Changes:** every added, removed, changed, ambiguous and uncomparable placement,
  with a path search and status filters (the first 500 matches are listed).
- **Status colours** in both views (legend in the header): added green (B only),
  removed red (A only), changed amber, ambiguous pink, uncomparable violet, and
  unchanged as translucent grey. Uncomparable placements are never shown as
  unchanged. **Highlight changes** switches back to material colours, and
  **Hide unchanged** hides every unchanged placement (also for picking and
  *Fit all*), which helps when thousands of unchanged volumes surround a change.
- **Selection:** clicking a change highlights its placement(s) in each view,
  frames both on the old and new positions together, and shows the before/after
  values with units (mm, rad, g/cm3, g/mole). A view with no counterpart says
  *not in this geometry*; one where the placement is a container or beyond the
  export budget says *not drawn in this export*. An ambiguous group highlights all
  its candidates on both sides without pairing them. Clicking a placement in a view
  selects its change in the list. Clicking the background or an unchanged
  placement clears the selection in the list and in the other views.

**View: Overlay** draws both geometries in one viewer instead of side by side.
The overlay is built the first time it is shown, from the scenes the page already
carries, so it adds nothing to the page size. In it:

- Each placement is in the tree under a root per file, **A** and **B**, with
  its path prefixed `A/` or `B/`.
- Removed placements are red, added green. A changed placement is drawn twice:
  its A version faint amber, its B version full amber. Ambiguous and
  uncomparable placements are drawn from both files.
- An unchanged placement is drawn once, as A's copy, so coinciding surfaces do
  not flicker. **Show A** and **Show B** hide one file; with A hidden, B's own
  unchanged placements are drawn instead.
- **Highlight changes** and **Hide unchanged** work as in the panes. Without
  highlighting both copies of a changed placement use material colours.
- Selecting a change highlights both versions; clicking either selects it.
- A solid name that the two files define differently appears as `name [B]` for
  B's placements, so the inspector shows each file's own parameters.

Switching views carries the camera of the view you leave to the views you switch
to. Linked cameras and clipping include the overlay. When it is shown for the first
time, it takes over the light or dark mode of the view used last.

## Export to glTF/GLB

```bash
gdml-inspector --gltf examples/detector.gdml --backend python --out exports/detector.glb
```

GLB is self-contained; a `.gltf` extension writes JSON plus a sibling `.bin`. Other
extensions are refused. An existing `.bin` file of that name is replaced only if the
existing `.gltf` file gives its name and size, as after a previous export; otherwise the
export stops with exit code 2. If nothing is drawn, no `.bin` is written, and that of
the previous export stays without being used.
Placements retain hierarchy and repeated volumes share meshes. Standard backend,
quality, container/world and object/vertex options apply; `--report FILE` exports
diagnostics. The files and the report never contain the path of the GDML file, so
`--redact-paths` is accepted but changes nothing. Coordinates convert from mm to metres without an axis remap.
See [glTF limitations](limitations.md#geometry-export-gltfglb) before using the
result in another application.
