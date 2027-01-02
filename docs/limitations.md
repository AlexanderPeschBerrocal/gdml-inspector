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
| Several `define`, `materials`, `solids`, `structure` or `userinfo` sections | All are read in document order, as in Geant4; see [sections](#sections) |
| `replicavol`, `divisionvol` | Box along x/y/z and tube along z/rho/phi, with a matching daughter solid type |
| `paramvol` | Consecutive `parameters` entries with `box_dimensions` under `parameterised_position_size` |
| `loop` | Expanded in `solids`, `structure` and `volume`, as in Geant4; see [loops](#loops) |
| `physvol/file` | Local relative paths, optional `volname`, nested files and named transforms |
| `<!ENTITY ... SYSTEM "file">` | Local files; see [below](#repeated-placements-and-dependencies) |
| Constants, variables and numeric expressions | The same as in Geant4: arithmetic, comparisons, `&&` and `\|\|`, functions, units (`2*cm`) and constants; see [below](#expressions) |
| `quantity`, `matrix`, `expression` | Quantities in any Geant4 unit, numeric matrices and scalar expressions in definition order |
| Unknown units | The units in Geant4's table are known; others give an `unknown-unit` error diagnostic and mm/rad fallback (for a `scale`, no unit); strict export returns failure |
| `lunit` or `unit` on a `zplane`, `rzpoint`, `twoDimVertex` or `section` | Ignored, as in Geant4: the `lunit` of the solid counts. An `ignored-unit` warning if the two differ |
| Duplicate solid, volume or assembly names | Warning; the first definition is used, as in Geant4 |
| Duplicate `position`, `rotation` or `scale` names in `define` | Warning; the last definition is used, as in Geant4. If the definitions are in different `define` sections, each reference uses the last one before it |
| Duplicate constant, variable, quantity, expression or matrix names | Warning; the last definition is used. Geant4 normally rejects such files |
| `scale` of a placement | Reflections (components of 1 and -1). Other values give an `invalid-scale` error; see [below](#placement-scales) |
| Undefined material, or one that is defined after a volume that uses it | Warning; Geant4 cannot load the file. All volumes are checked, also unused ones. Names starting with `G4_` are taken to be in Geant4's database, and the parts of a mixture are not checked |
| No `<setup>` with a world | Warning; the last volume is used as the world. Geant4 finds no world in such a file. An external file only needs one if it is placed without `volname` |
| Several `<setup>` elements | The one named `Default` is used, as in Geant4, or the only one that names a world. If they name different worlds, a `several-worlds` warning names the one used and the others. If several names are given and none is `Default`, Geant4 finds no world by default: a `missing-setup` warning, and the first is used. The last world of a repeated name counts. The same holds for external files without `volname`. If the world used does not exist, the export stops; an external file gives an `external-file` error and is left out |
| Cyclic references or nesting beyond 256 levels | Actionable error, including cyclic Boolean operand references |

Geometry lengths normalize to mm. Unitless angles default to radians. Physical
placement rotations use Geant4's inverse convention, with scale applied before
rotation. Boolean operand rotations are used as supplied, not inverted. The
[reference comparison](reference-validation.md) checks a subset of these conventions.

### Sections

A file can have several sections of each kind, in any order, and `define` can also
be inside `materials` and `solids`. Geant4 reads them from top to bottom, and
something must be defined before it is used. The inspector follows the same order.
Some files that Geant4 cannot load because of the order are still drawn:

- The first `define` is read before everything else. An expression that needs a
  constant from a later one gives an `unevaluable-expression` diagnostic.
- Solids, volumes and named transforms are found wherever they are defined, without
  a warning.
- A `define` in another place, such as inside `structure`, is ignored with an
  `ignored-define` warning.

With `--backend pyg4ometry`, pyg4ometry gets one section of each kind with the
contents of all. If a name is defined twice, or a `define` comes after a `loop`, the
Python mesher is used, with a `pyg4ometry-fallback` warning.

### Placement scales

Geant4 uses the scale of a `physvol` for reflections only and never resizes a
volume. For components other than 1 and -1 (sum of the deviations above 1e-8), the
inspector reports an `invalid-scale` error, which fails `--strict`, and uses only
the signs. In Geant4 11.4, the result depends on what is placed:

- A volume placed in a volume: with an even number of negative components, Geant4
  places it in its own size, without a message, and the inspector draws the same.
  With an odd number, Geant4 cannot load the file, and the inspector draws the
  reflection.
- Anything placed in an `assembly`: Geant4 uses only the signs, without a message,
  and the inspector draws the same.
- An `assembly` placed in a volume: Geant4 multiplies the positions inside the
  assembly by the scale, but does not resize the volumes, and the inspector draws
  the same, except for some rotated parts (see below). The reflections inside the
  assembly count too: Geant4 cannot load the file if a volume in it is reflected an
  odd number of times in total. A scale of `-2` can therefore load, and a scale of
  `2` can fail.
- A component of 0: Geant4 places the volumes with an invalid rotation. The
  inspector takes 0 as 1.

In a scaled `assembly`, Geant4 loses the rotation of a volume if the scale differs
along the axes that a rotation in the assembly mixes, for example a scale of
`(2, 1, 1)` with a rotation of 30 degrees about z. It then places the volume without
any rotation and prints `rotateAxes: bad axis vectors`, so everything inside the
volume is in another place too. The inspector uses the given rotation. Rotations by
multiples of 90 degrees about the axes are not affected, nor is a scale of
`(2, 2, 1)` with any rotation about z.

Geant4 multiplies the components of an inline `scale` by its `unit`, which can be of
any kind, and the inspector does the same: `-1` with `unit="cm"` is a scale of `-10`,
with an `invalid-scale` error, while `unit="mm"` changes nothing. An unknown unit gives
an `unknown-unit` error, and Geant4 cannot load the file. Both ignore the unit of a
`scale` in `<define>` and of a `scaleref`.

`paramvol` parameters, replicas and divisions have no scale, and `scaledSolid` and
`reflectedSolid` are [unsupported solids](#solid-support-and-fidelity). With
`--backend pyg4ometry`, a `scaledSolid` is drawn, but not if its scale has a unit such
as `cm`, which pyg4ometry ignores.

### Repeated placements and dependencies

Both backends use the same expansion. Copy names end in `[0]`, `[1]`, etc.
Replicas require a single axis and a width that fills the mother across all
copies. Cartesian copies use the supplied daughter shape and zero offset.
Radial replicas use the offset as the initial radius. Phi replicas rotate a
wedge to the centre of each interval starting at the angular offset.
Divisions derive the slice dimensions from the mother, measured from its
lower boundary plus offset. Specify a count, width or both. Use GDML axis
names `kXAxis`, `kYAxis`, `kZAxis`, `kRho` or `kPhi`. Widths and offsets
use length units except for phi, which takes angle units.

Parameterised boxes use full x/y/z lengths in `lunit` and optional position
and rotation transforms. Each declaration must have between 1 and 100,000
copies. Unsupported forms remain unexpanded and produce an
`unsupported-daughter` warning on the containing volume. Use
`--strict --fail-on unsupported` to reject these warnings. Object and vertex
budgets limit rendering after expansion.

A file name is relative to the declaring file. Resolved files must stay
inside the top-level input directory. Without `volname` the referenced
world is placed. Each file has its own `define` names and assemblies. A file can
use the materials of every file read before it. Solid
and volume names are shared by all files, as in Geant4: a name defined more than
once means the first definition read, in every file. That gives a
`duplicate-definition` warning, unless the solids are identical. If a file would
place a volume inside a volume of the same name from another file, which Geant4
cannot load, both are drawn with an `external-file` error. Missing files,
cycles, references deeper than 64 files and invalid targets produce
`external-file` errors that fail default `--strict` validation. Successful
dependencies appear in `provenance.input.dependencies` with SHA-256 digests.
Rebuild multi-file exports when dependencies change. The optional backend
uses the Python mesher for generated solids and falls back to the shared
reader and mesher for external files.

XML entities can also bring in files: after `<!ENTITY materials SYSTEM
"materials.xml">`, `&materials;` stands for the contents of that file. The same
rules apply: the file name is relative to the GDML file that declares it, the file
must be inside the input directory, and it is listed as a dependency. Because an
export can show text of these files, only `.xml` and `.gdml` files are read, and no
hidden files or folders (names starting with a dot) inside the input directory. For a
symbolic link, this applies to the link and to its target. A file that
cannot be used gives an `external-file` error and its contents are left out. URLs
are never opened. Entities declared in an external DTD are not known. pyg4ometry's
own reader does not check which files it opens, so it only gets a temporary copy of the
GDML file without entities, comments and external files.

A quantity becomes a scalar in Geant4's internal units, so lengths are in mm,
angles in radians and energies in MeV. The same holds for units in expressions.
A consuming attribute applies its own unit multiplier, so use base units on that
attribute to avoid scaling twice. Matrices use whitespace-separated expressions in row-major order,
with one-based `M[row,column]` indexing.
No dimensional analysis is performed. Unknown quantity units are errors.
A definition with the name of a predefined unit or constant, such as `m` or `e`,
replaces it with a warning; Geant4 rejects such files.

### Expressions

Expressions are read like in Geant4 11.4, without Python's `eval`. Some rules are
unusual: `2^3^2` is 8^2, `010` is ten, an empty value is 0, and a name must start with
a letter. A matrix with one row or one column takes one index, `M[2]`, and never two.
Geant4 rejects `%`, numbers such as `1_0`, and results outside the range of a number,
such as `exp(1000)`. Two cases differ on purpose: an infinite result, which
Geant4 accepts, and a matrix index without its closing bracket.

A solid with a number that cannot be evaluated, also in a position, rotation or scale
that it names, is an [invalid solid](#invalid-solids). Numbers that Geant4 does not read,
such as `r` of a `box`, only give a warning; for solid types that only pyg4ometry can
mesh, all numbers count.

A position, rotation or scale that cannot be evaluated is an `unevaluable-expression`
error, which fails `--strict`, also if nothing uses it. A placement with it is drawn
with the default value, so in the wrong place or orientation. Invalid constants,
matrices and other definitions only give a warning, and what uses them cannot be
evaluated.

pyg4ometry's reader calculates some expressions differently: comparisons, `&&`, `||`,
`**`, hexadecimal numbers, a sign in front of a power (`-2^2`) and two matrix indices
(`M[2,1]`). If a file has them in its definitions, solids or placements, all its solids
are meshed by the Python backend, with a `pyg4ometry-fallback` diagnostic. Solids that
only pyg4ometry can mesh are then not drawn.

### Loops

A `<loop>` repeats its contents for each value of a `<variable>`, following
Geant4's reader. `name[i]` in a name or reference inside the loop becomes
`name_{i-1}`, so `box[i]` gives `box_0` for `i = 1`. The variable keeps its last
value after the loop. Placements whose names still repeat within one volume are
numbered `[0]`, `[1]`, and so on.

`from`, `to` and `step` must be integers. Loops only count upwards: a loop that
counts down never runs, with an `empty-loop` warning. A loop that Geant4 would
reject (an undeclared variable, a loop that never ends, a loop in `define`,
`materials` or an `assembly`) or that needs more than 1,000,000 copies is left
out with an `unsupported-loop` error, which fails `--strict`.

### Solid support and fidelity

| GDML solid or operation | Python backend | pyg4ometry backend |
| --- | --- | --- |
| `box`, `trd`, `trap`, `para`, `polyhedra`, `xtru` (simple polygon, increasing section heights and positive scales), `tet`, `tessellated` (`triangular` and `quadrangular` facets, `ABSOLUTE` or `RELATIVE`) | Exact planar boundaries | Tessellated when the reader/mesher supports the input and succeeds |
| `tube`, `cutTube`, `eltube`, `cone`, `polycone`, `torus`, `sphere`, `orb`, `ellipsoid` | Faceted curves, including partial phi and theta sweeps, shells, z cuts and stepped polycones | Tessellated when supported and meshing succeeds |
| `union`, `subtraction`, `intersection` | Exact Boolean of the operand meshes, with both operand transforms | pyg4ometry's Boolean mesh; a failed mesh, or a `firstposition`/`firstrotation`, which its reader ignores, falls back to the Python result with a `pyg4ometry-fallback` diagnostic |
| Other solid tags | Omitted with `unsupported-solid-type` | Support depends on the installed backend and input; unsupported/fallback results are diagnosed |

All curved shapes are tessellations. `--quality` controls polygon resolution,
not a physical error tolerance. It sets the segments per full turn; pyg4ometry
also uses that number of stacks. No pyg4ometry version is a guarantee of complete
support. Its reader ignores the `lunit` of the facets of a `tessellated` solid, which
is then taken from the Python mesher, with a `pyg4ometry-fallback` diagnostic.

Lengths follow Geant4's GDML reader: `trd`, `trap` and `para` give full lengths (`z`,
`y1`, `x1`, ...), `eltube` gives its semi-axes `dx`, `dy` and half-length `dz`, and `polyhedra` radii are distances from the axis to the side
faces, with `numsides` counting the sides within `deltaphi`. `sphere` measures
theta from +z and clips its theta range to [0, π]. A `deltaphi` above 360° is
drawn as a full turn, and so is a zero, negative or missing one of a `polycone` or
`polyhedra`, as in Geant4. These angles, unless missing, give an `invalid-solid`
warning, as does a theta range that is clipped. `ellipsoid` takes semi-axes
`ax`, `by`, `cz`; `zcut1` and `zcut2` cut it below and above, both zero means
uncut, but a single zero is a cut at z = 0. `tet` and `tessellated` vertices name
`<define>` positions, which keep their own unit and are then scaled by the
element's `lunit`, as in Geant4. Every primitive is a closed surface wound
outwards, which the Boolean mesher relies on. A `tessellated` solid is only as
closed and consistently wound as its facets; an open one is still drawn, unless all
its facets are in one plane, but should not be used as a Boolean operand.

### Invalid solids

A solid of the first two rows above that Geant4 11.4 cannot load is not drawn. It
gives an `invalid-solid` error, which fails `--strict`, and its placements count as
`notMeshed`. Examples are a zero or negative length, `rmin` not below `rmax`,
a `torus` with `rtor` not above `rmax`, side faces of a `trap` that are not flat,
cuts of a `cutTube` that cross, and an r-z outline of a `polycone` or `polyhedra`
that crosses itself. As in Geant4's GDML reader, a missing number is 0, also
`deltaphi` and `deltatheta`. All solids of a file are checked, also unused ones,
those of undrawn volumes and further definitions of a name, because Geant4 creates
them all. A solid is also invalid if one of its numbers cannot be
[evaluated](#expressions).

The limits are those of Geant4's constructors with its default tolerance of
1e-9 mm. What Geant4 loads is drawn, even if it makes little sense, such as a `cone`
with `rmin` above `rmax` at one end. The exception is a solid without volume, which
is not drawn: a flat one, such as a `cone` with `z="0"` or a `tessellated` solid with
all facets in one plane, and a `cone` with `rmin` equal to `rmax` at both ends. That
is also an `invalid-solid` error, reported when the solid would be drawn. So is a
valid solid smaller than about 0.1 µm, because triangles up to 5e-9 mm² are left out.

The dimensions of solid types that only pyg4ometry can mesh are not checked, only
whether their numbers can be evaluated. The sections of an `xtru` are used in the order
of the file: Geant4 does not read `zOrder`. An `xtru`
outline that crosses itself is only found if it cannot be meshed or has four corners. Replicas and
divisions are not expanded if the solid of the mother or the daughter is invalid, and
a `paramvol` if that of the daughter is.

### Boolean solids

The Python backend computes each Boolean from its operands' meshes with a
binary-space-partitioning mesher (`csg.py`). The result is exact for the meshes:
Booleans of planar solids are exact, and curved operands carry their own
tessellation error into the result. Split faces are re-joined so the surface
stays watertight and the feature-edge wireframe shows only real creases. A result
can have several times the triangles of its operands, which counts against
`--max-vertices`.

A Boolean is approximated, with a `boolean-approximated` warning, only when an
operand has no mesh (an unsupported or invalid solid, or a dangling reference): a union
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
above the diagnostics in both viewers. `--gltf` only prints it. Each placement of a logical volume is
counted once, as:

| Status | Meaning |
| --- | --- |
| `represented` | Drawn with an exactly meshed solid (curved solids are still tessellated) |
| `approximated` | Drawn with an approximated solid, such as a Boolean missing an operand |
| `notMeshed` | Not drawn: unsupported, invalid or missing solid, or empty Boolean result |
| `excluded` | Not drawn by choice: containers and the world, per `--include-containers` and `--include-world`. A world without any daughters is always included |
| `truncated` | Not drawn because the object or vertex budget was reached |

Placements that traversal never reached after a budget stop count as
truncated: the known total comes from expanding the volume tree without meshing
it. Unresolved daughters are listed by tag, including those beyond a
budget stop. Their presence makes the known total a lower bound. Counts are placements, not volume or material: a yoke
and a sensor each count once. The summary describes the export, not what a
viewer has hidden or has not yet loaded. Use `--report report.json --report-format full` to save
`diagnostics`, `completeness` and `provenance` together. The default report
format remains the diagnostics list.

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

- Daughters that cannot be expanded, such as an unsupported replica or division,
  are compared by their declared parameters as written (numbers evaluated, units
  kept as text), and the placements they would create are not. Affected pairs are
  uncomparable unless a parameter changed.
- Geant4's own materials (`G4_...`) and elements are compared by name only, and so are
  undefined ones, which make the comparison incomplete. A material defined in one file and not
  in the other is uncomparable.
- Geant4 uses the first material, element or isotope of a name that it reads, for the
  main file and all its external files. Its own material or element of that name, such
  as `G4_Si` or `Si`, is the first one if it was needed before the file defines one.
  The comparison follows this reading order. It describes a material by the definition
  in its own file. Where the first one differs, it is compared too, as
  `firstDefinition`. Something that is only defined after its use cannot be loaded and
  makes the comparison incomplete.
- Whether Geant4's own element is the first one is not reported if the definition in
  the file has the usual `Z` and, within 1 %, the usual molar mass.
- Copy numbers in an `assembly`, and of an assembly, are not compared: Geant4 ignores
  them and numbers the volumes of an assembly by their order.
- Optical surfaces are compared as Geant4 reads them without validation, which is its
  default. An unknown `model`, `finish` or `type` equals the one that Geant4 takes
  instead (`dichroic`, `Detector_LUT` or `x_ray`). An attribute that is left out
  differs from one that is written, because its default depends on the validation.
- A border surface of a placement that Geant4 creates for an `assembly`
  (`av_1_impr_1_...`) is not compared and makes the comparison incomplete.
- After an `assembly` has been placed, the list in which Geant4 11.4 looks up the names
  of placements can be out of date. A border surface that is read then can stop Geant4
  with `Referenced physvol ... was not found`, or get another placement than the one
  with this name. The comparison does not imitate this and uses the first placement of
  the name.
- In Geant4, the border surface of a volume that is placed several times also applies
  between its different copies, such as from `m0/crystal` to `m1/wrapping`. All these
  pairs are compared, but only changes between a placement and its closest partners are
  listed. If the whole comparison finds no other difference, a change between different
  copies is listed too, with one example for each placement. Otherwise the
  `limitations` of the report give the number of placements that only have such
  changes. For a placement that is listed for another change of its border surfaces,
  they are not mentioned.
- The partner of a border surface is identified by its path. If none of its paths exists
  in the other file, only its name is compared.
- Placements whose paths are equal except for the addresses in the names, such as
  `wrap0x3` and `wrap0x4` in the same volume, cannot be told apart as the partner of a
  border surface. If a surface leads to another one of them, this is not listed as a
  change, but the comparison is incomplete and the reason names the placement.
- Geant4 mirrors a volume by making another one without its skin surface and without
  the border surfaces inside it. Such copies have no surfaces in the comparison.
- Solid attributes are classified by name as lengths, angles or dimensionless
  numbers. An attribute of a solid type the classifier does not know is treated
  as a length; this only matters when the two files use different units.
- Missing attributes of a solid equal their default only where Geant4 uses the same one
  with and without validation. The cuts of an `ellipsoid` are an exception: one that is
  left out differs from each value.
- A missing `MEE` of a material differs from each value, because Geant4 calculates it.
  Geant4 always writes `MEE`, `state` and the isotopes of its elements, so the materials
  of a file written by hand differ from those that Geant4 writes for it.
- The rows of a property table are compared in the order in which Geant4 keeps them, which
  is that of the first column. Rows with the same first value keep an order of their own,
  so a table that has them in another order is different.
- Angle values are compared as numbers: `startphi="0"` and `startphi="360"` with
  `aunit="deg"` differ even when they describe the same solid.
- Placement scales are compared [as they are drawn](#placement-scales): a scale of 2
  equals no scale, and is listed under the limitations of the report. The comparison
  is incomplete if the effect in Geant4 is not certain: for a negative scale other than
  -1, a scale of 0, and any scale of an assembly other than 1 and -1.
- Orientation compares normalized columns of the world transform; scale compares
  column lengths, which are always 1 for a placement. Rotation and reflection
  share one orientation category. The implementation does not report
  determinant/handedness changes separately or recover signed scale axes; general
  affine shear is not fully decomposed.
- Paths ignore regenerated addresses. An index at the end of a name, such as in `px0x0`
  or `cell10x20`, looks like an address to Geant4, which reads `px` and `cell1`. Up to
  four hexadecimal digits after `0x` count as an index, more as an address. If both
  files have the same indices, placements with the same one pair first. If not, the
  index is ignored: ROOT numbers copies like `cell_10x1`, and gives others a new number
  when one is added or removed. Then, of several placements with the same path, those
  with equal names without an address pair first, then those with identical content and
  transform, copies of a volume at the same transform, equal names with an address, and
  sole remaining candidates; anything else is reported ambiguous. So if copies that
  differ only in their address exchange their places, this is no difference, unless they
  have such an index, or their daughters or border surfaces show it.
- Geant4 makes up new names for an `assembly` and what it places, and does not write the
  name of a `divisionvol`. Such placements are added and removed if one of the files was
  written by Geant4 and the other by hand.
- Large geometries take time: two CMS files with 2.3 million placements each
  compare in about 2.5 minutes and 4 GB of memory, or about 3 minutes when
  300,000 of them changed.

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
- If nothing is drawn, the file holds only the node tree, and a `.gltf` export
  writes no `.bin`. If one is left from the previous export, `asset.extras.unusedBuffer`
  gives its name and size, so that a later export may replace it.
- Tests independently decode GLB/glTF and check the emitted structure. They do
  not replace validation in an external glTF validator or target application.

## Placement identity and hierarchy

The viewers' hierarchy is keyed by placement path. Sibling `physvol` elements
with the same name, or unnamed ones placing the same volume, have the same path:
all of them are drawn, but the tree shows one row for them. Give repeated
siblings unique placement names. glTF exports have one node per placement, which
may share a name.
Saved views also use paths; renaming placements can make entries stale.

Names are shown without the address that Geant4 appends. Up to four hexadecimal digits
after `0x`, as in `cell10x20`, are an index and stay, although Geant4 cuts them off too.
Two places do not show the index: the layers of a lazy viewer, so that the copies of a
cell share one, and `semanticPath` in the report of `--diff`.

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
  Browsers that cannot blend 32-bit float targets, mostly on phones and tablets, show
  a slight grain where hundreds of translucent surfaces overlap.
- Lazy wireframe needs `OES_standard_derivatives`; without it, the control is
  disabled and saved wireframe-only views fall back to filled surfaces. Shaded
  surfaces need it in both viewers and are drawn flat without it.
- Shading gives each mesh triangle one brightness, so curved solids look faceted.
  There are no shadows.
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
geometry caps in standalone, lazy, glTF and API builds (`--diff` builds no meshes
and ignores them):

1. An object is admitted only if it fits whole; objects are never truncated.
2. The first object that does not fit ends depth-first placement traversal.
   Later smaller objects are not tried.
3. Rejection produces a `limit-reached` diagnostic naming the limit and placement.
   Exactly filling a cap without rejecting anything does not warn.

A solid larger than the total vertex budget is omitted; an object cap of zero
exports none. These caps do not bound XML parsing or total process memory.

A script in an HTML page can hold at most 536,870,888 characters in Chromium, and
only slightly more in Firefox. A page beyond that opens empty without an error, so
every HTML export prints a warning when it writes one; the exit code stays 0. The
limit applies to the whole data of a single-file viewer, to each of the two files
in a `--compare` page, and to the chunk list of a lazy viewer, but not to its
binary chunks.

Lazy `--chunk-vertices` is a target per part: a single oversized solid gets one
larger part rather than being split. `--memory-budget` counts open geometry
arrays (20 bytes per vertex plus 56 per object in its accounting), not the parsed
XML, hierarchy, metadata, or all Python overhead. Completed parts spill to disk;
metadata still grows with placement count. Lazy means browser loading on demand,
not server-side meshing on demand.

Instancing shares meshes only within a chunk, for matching solid reference and
colour. Standalone HTML is not instanced. Automatic levels of detail and mesh
sharing across lazy chunks are not implemented. Fine grouping reduces sharing.

When the browser drops the graphics context (driver reset, sleep mode, too little
graphics memory), a viewer does not rebuild the scene by itself. It shows a message
with a **Reload** button; **Save view** still works at that point.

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
