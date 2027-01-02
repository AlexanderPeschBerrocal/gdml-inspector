# Export formats and compatibility

[Documentation index](README.md) · [Architecture](architecture.md)

These are implementation contracts for maintainers, not a replacement for the
[public Python API](api.md). Internal scene/manifest dictionaries remain
provisional. User-facing export and sharing instructions are in the
[user guide](user-guide.md#saved-views-and-sharing).

## Standalone and lazy HTML

Standalone embeds the world-space scene, hierarchy and solid metadata alongside
all JavaScript and shaders. It can open from `file://`. Lazy HTML embeds a manifest
of relative asset URLs and requires HTTP to fetch them. Assets include geometry
chunks, a placement index and detail shards; bundles must retain all of them.

HTML metadata uses `schemaVersion: 2`. Older schemas can display with a notice;
a newer unsupported schema is refused. This schema version is distinct from
chunk versions, placement-metadata versions and saved-view versions.

## Geometry chunks

The decoder accepts these little-endian layouts:

| Version | Geometry | Placement IDs | Feature-edge masks |
| --- | --- | --- | --- |
| v1 | Baked world-space triangles | No | No |
| v2 | Baked world-space triangles | Per vertex | No |
| v3 | Shared local meshes and per-placement transforms | Per instance | No |
| v4 | Baked world-space triangles | Per vertex | Per vertex |
| v5 | Shared local meshes and per-placement transforms | Per instance | Per unique mesh vertex |

Current exports write v4/v5. Baked headers use `<8s6I>`; instanced headers use
`<8s8I>` followed by a mesh table. Positions are float32 triples and colours RGBA
bytes. IDs use `objectId + 1`, reserving zero for no object. The three vertices of
a triangle repeat its edge mask. The standalone equivalent packs a 3-bit mask
per triangle. See [the encoder](../src/gdml_inspector/lazy.py) and
[independent decoder tests](../tests/test_chunks.py) before changing field order.

The one-byte edge masks are not padded, so in v5 the transforms can start at an
offset that is not a multiple of 4. Decoders must copy them before viewing them
as float32.

Instanced payloads store a mesh once per chunk for a matching solid reference and
colour, plus a 3×4 transform and ID per placement. `--instancing auto` uses them
when repetition makes the encoded size at most 75% of baked size. `always` and
`off` force the choice. The manifest's vertex/triangle counts describe drawn
geometry; layout, meshes and bytes describe storage. `chunkFormat` records v5
when an instanced chunk is present, otherwise v4.

Current GPU buffer estimates count 22 bytes per baked vertex (position, colour,
ID, visibility and edge mask), or 13 bytes per unique instanced mesh vertex plus
53 per instance. Active appearance overrides add 4 bytes per instance. These
are buffer estimates, not total browser/GPU allocation. Legacy layouts omit newer
fields. Old viewers cannot be assumed to read new chunk versions.

## Placement metadata

Placement format 2 separates identity from details:

- `placements.json` is a columnar index with shared strings, parent-relative
  paths, logical-volume/material/solid identifiers and owning chunk references.
  Hierarchy, filtering and picking use this index.
- `placements.shard-NNNN.json` holds bounds and local/global transforms per chunk.
  `placements.containers.json` covers non-rendered containers.
- Inspector and focus fetch the needed shards; tree/filter operations do not.
  A detail failure remains local and can be retried without losing geometry.

The manifest records sizes and digests for the index and shards. Reuse and ZIP
bundling include them. The viewer also reads the earlier monolithic metadata
form. Names containing `/` retain their full suffix below the parent, rather
than being reconstructed from only the last segment. The index is still loaded
whole; index streaming and prefetching are not implemented.

## Provenance and diagnostics

Standalone/lazy provenance records tool/backend names and versions, input name
and sha256, resolved build settings and units (mm/rad). By default source paths
are included. `--redact-paths` removes the absolute source path while retaining
name/digest; volume/material/placement names are not redacted. Messages about the
world of an external file, or that it cannot be used, name it by its path below the
input directory. glTF files never contain a source path; `--gltf` accepts the option
without effect. `--diff` reports always name both source paths.

Diagnostics quote only the first 80 characters of a longer value from the GDML file.

`meta.diagnostics` contains structured records and `meta.diagnosticSummary`
severity/category totals. `meta.warnings` retains human-readable strings for
compatibility. Identifiers and occurrence counts do not constitute a complete
placement coverage inventory; `meta.completeness` (the lazy manifest's
`completeness`) does. It holds `placements` (counts per status: `represented`,
`approximated`, `notMeshed`, `excluded`, `truncated`), `knownPlacements`,
`knownPlacementsIsLowerBound`, `unexpandedConstructs` (counts by tag) and
`complete`. See [completeness](limitations.md#completeness). Exports made before
it was added have no such key; the viewers then hide the summary.

Lazy asset fetches verify sha256 when `crypto.subtle` is available. Python reuse
checks input digest, explicitly supplied build options, asset sizes/digests and
schema compatibility. Omitting an option retains the recorded build choice;
reuse does not reparse or rerun strict diagnostics.

With the same tool/backend versions, input bytes and filename, explicit options,
output filename and path redaction, standalone/lazy output is byte-for-byte
reproducible across directories. The output stem affects lazy URLs. Bundles use
sorted entries and fixed timestamps/permissions. No build timestamp is inserted.
The source digest and settings are provenance, not proof of geometry fidelity.

## Saved views

`.view.json` uses a separate `format` discriminator and `version: 1`. It records:

- Input name/digest/schema, camera target/orientation/distance/up and projection. The
  camera looks at `viewCenter` plus `pan` (x and y only). The viewers save the whole
  target in `viewCenter` and a `pan` of zero, which older viewers read correctly too;
  files with another `pan` still load as before. An `up` that is zero or within 1e-9
  radians of the line of sight is replaced with a warning: by the y axis, or, if the
  camera looks along y, by the up direction that belongs to `yaw` (the opposite one if
  the y of `up` is negative). Dragging then rotates around the new `up`. An `up` with a
  length of about 1e100 or more, or 1e-100 or less, is used and saved with length 1.
- Display state: global opacity, axes, η lines, wireframe mode, theme/background, fill,
  transparency, shading and preset; appearance palettes and overrides.
- Clipping, filters, selected/hidden/isolated placement paths, hierarchy search
  and expansion; lazy layer selections and unload-hidden preference.

Paths and subsystem/layer names are used instead of numeric IDs. Diagnostics
filters and tree scroll position are not stored. A changed input digest warns;
missing identities are listed and skipped. Optional missing fields retain their
current settings. Unknown keys warn; malformed/newer-version files are rejected
before state mutation. Across viewers, unsupported sections are reported ignored.

The shared validator and capture/apply adapters live in `assets/viewstate.js` and
the templates; `viewstate.py` applies the same rules to initial files for CLI
embedding. It embeds only known entries, names the others in a warning and refuses
values that the viewer would refuse. The
migration table currently accepts version 1 only. Feature additions need round-trip
and cross-viewer checks, plus handling for older exports lacking the metadata.

## glTF and comparison reports

GLB is a self-contained glTF 2.0 container; text glTF has a sibling binary buffer.
Node transforms retain hierarchy and mesh references are shared. Export converts
mm to metres without remapping axes. Missing normals, double-sided materials and
identity limits are documented in [limitations](limitations.md#geometry-export-gltfglb).

Diff JSON (`schema` 2) records both input paths/digests, the tolerances by kind,
units, summary counts, classified changes (each changed value with its
`unit`; `T`, `P` and `MEE` of a material are in K, pascal and eV), ambiguous and
uncomparable placements, a per-file `coverage` block, limitations, a `complete` flag and the
`incompleteReasons`, a list of texts that is empty for a complete comparison. It
compares the parsed structure and definitions, not meshes. Compared with schema 1
(no `schema` key): `summary` gains `uncomparable`; `material` changes add
`properties` and may name the same material on both sides; nested solid keys use
dotted paths; `backendA`/`backendB` are always `"structure"`; and the
"Boolean ... not compared" limitation is gone.
Added later without a new schema number, because no existing field changed its form:
`incompleteReasons`, and in a changed placement `copynumber` (`from`, `to`) and
`auxiliary` (changed values by the path of their types, such as `Region.gamcut`).
Also `skinSurface` and `borderSurfaces` in a changed placement, and their numbers
`skinSurfaces` (placements with one) and `borderSurfaces` in `coverage`.
Readers should accept further fields of a change.

`skinSurface` names the `volume` that has the surface, and `borderSurfaces` is a list
with the paths of the `first` and `second` placement of each changed border surface, in
the order of the file. Both have the names of the optical surface in A and B (`from` and
`to`, `null` if that file has no surface here) and the changed `properties`:

```json
"borderSurfaces": [{
  "first": "world/crystal", "second": "world/wrapping", "from": "foil", "to": "foil",
  "properties": {"value": {"from": 0.8, "to": 0.1, "unit": ""}}
}]
```

The keys are `model`, `finish`, `type`, `value`, `property[NAME]` for a table and
`constantProperty[NAME]` for a matrix with one column. A skin or border surface without
an `opticalsurface` has only the key `opticalsurface`: `none` if it has no
`surfaceproperty`, or `missing` if that names an undefined one. If the volume that contains the other placement is
placed several times, only the closest copies are listed; see
[which changes are listed](limitations.md#geometry-comparison). If the same change
applies to several placements, such as equally close copies or placements with the same
path apart from their address, `first` or `second` is one of them and `count` is their
number.

A changed property table is one entry of the `properties` of a material or surface, however many
values it has. `from` and `to` are its numbers of rows and columns (`null` if the
material or surface has no such table), `changedValues` counts the values that differ or that only
one table has, and `firstChanges` has the first three of them. The rows are numbered in the
order of the first column, as in Geant4, and not in that of the file:

```json
"property[RINDEX]": {
  "from": [200, 2], "to": [200, 2], "unit": "", "changedValues": 1,
  "firstChanges": [{"row": 4, "column": 2, "from": 1.33, "to": 1.34}]
}
```

Everything else that changed is listed completely, once for every placement.

Changes to report fields or exit semantics require compatibility documentation
and fixture checks in [the comparison tests](../tests/test_diff.py).
