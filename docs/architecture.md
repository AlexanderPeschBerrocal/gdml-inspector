# Architecture

The initial extraction preserves the rendering algorithms and modes from COCOA
while removing the dependency on colocated scripts or a particular working
directory. No COCOA installation, ROOT Explorer installation, or external asset
directory is required.

| Module | Responsibility |
| --- | --- |
| `geometry` | XML helpers, primitive meshes, volume definitions, scene metadata, traversal |
| `pyg4ometry_backend` | Optional tessellation, mesh adapters, backend diagnostics |
| `standalone` | Single-file scene export, the physical-volume hierarchy tree, and its argument parser |
| `lazy` | Layer classification, binary chunks, manifests, asset reuse and lazy CLI |
| `diff` | Compares two built scenes and reports semantic placement differences |
| `gltf` | Exports a hierarchical glTF 2.0 / GLB model for use outside this project |
| `api` | Small, documented public Python API: `Geometry.load()`, placements/meshes/bounds/diagnostics |
| `server` | Local HTTP server with explicit document root and resource cleanup |
| `cli` | Installed entry points, mode dispatch, concise error reporting |
| `assets/*.html` | Offline browser UI, WebGL shaders and interaction code |

`gdml-inspector --lazy` and `gdml-inspector-lazy` reach the same lazy exporter.
`python -m gdml_inspector` reaches the same dispatcher as `gdml-inspector`.
The single-file template embeds a JSON scene; the lazy template embeds a JSON
manifest with relative chunk URLs. JSON embedded in either script escapes `</`
so GDML names cannot close its script element.

Both exporters share one `traverse()`/`place_physvols()` placement-tree walk
(cycle detection, the nesting-depth limit, container/assembly expansion,
unsupported-daughter diagnostics) defined once on `GDMLSceneBuilder`. The
optional backend only overrides solid meshing, so it inherits the same
placement limitations and the same walk. The lazy builders specialise two
things through a small mixin: volume accumulation (`add_volume()`, into
binary chunks instead of the flat scene lists, with its own precise
pre-commit vertex-budget check) and the two small hooks
(`_budget_exceeded()`/`_record_budget_exceeded()`) the shared walk calls to
decide when to stop and how to report it, since lazy's vertices never touch
`self.scene` and so can't be counted the same way. `diff`'s builders
specialise only `add_volume()`/`to_dict()`, to additionally record each
object's placement matrix and a solids-by-ref parameter table; they inherit
the shared walk unchanged. Lazy chunks come in two layouts: baked (formats
v1/v2/v4, world-space triangles) and instanced (formats v3/v5: distinct meshes
plus per-placement matrices and ids; v4/v5 add feature-edge masks).
`encode_chunk()` picks one per chunk from the `--instancing` mode; the builder
keeps both descriptions of each chunk until the part is closed (full, or released
early by `--memory-budget`), when its bytes are written to a spill directory and
its arrays freed.

`screenshot.js` renders a frame at an explicit size through each viewer's own draw
path (the viewer lends its canvas through a small set of hooks) and annotates it.

`oit.js` is the weighted blended order-independent transparency shared by both
viewers: the GLSL that writes the accumulation and revealage passes, the offscreen
targets and the composite. Each viewer's draw loop runs opaque, accumulate, reveal
and composite, and falls back to its legacy single pass when unsupported or off.

`presentation.js` owns the shared background controls, colour conversion,
relative luminance, contrasting foreground colours and presentation presets.
Preset definitions reset opacity overrides while retaining colours; adapters
apply them to the shared appearance model. Fill is skipped in standalone and
selected by a fragment uniform in lazy rendering, which discards face interiors
while retaining barycentric edge fragments. Picking remains a separate surface
pass in both modes. The feature-edge classifier runs once per solid from shared
mesh edges and face-normal angles; both viewers also retain an all-triangle-edges
mode. Standalone embeds packed masks, while lazy chunk formats v4/v5 append one
mask byte per vertex. Older lazy formats remain readable and fall back to all
edges. Both fill shaders accept highlight ink as a uniform; wireframe ink reads
the same model. Screenshot clear
colour and foreground contrast are separate so transparent alpha recovery keeps
identical foreground colours on its black/white passes.

`appearance.js` owns the shared material palette, colour/opacity overrides,
placement-path opacity overrides, controls and saved-state validation. The
exported source colours remain unchanged. Standalone rewrites its colour buffer
on edits; lazy rewrites baked vertex colours or supplies a 4-byte-per-instance
colour attribute with the appropriate instancing divisor. Lazy styling needs
only the placement index, and is reapplied when chunks arrive. Resetting restores
backend colours and frees the extra instance colour buffer. Screenshot legends
and filter swatches read the same appearance model.

The camera maths shared by both viewers (matrices, perspective or orthographic
projection, the scale bar and the fit rule) is `camera.js`.

Which subsystem and layer (chunk) an object belongs to is decided by a
`Grouping` (`grouping.py`): a strategy (`cocoa`, `hierarchy`, `material`,
`spatial`, `none`) plus optional ordered rules from a JSON file. The builder asks
it once per object; nothing downstream knows how the answer was reached.

The hierarchy tree (`tree.js`), picker (`picking.js`) and inspector
(`inspector.js`) are shared browser assets injected into both viewers.
Lazy chunks (format v2) carry one `objectId + 1` per vertex, and the lazy
builders also use `HierarchyMixin` (`hierarchy.py`, fed by the
`_on_object_added()` hook) to write the placements metadata: a compact index (hierarchy
nodes and the per-object identifying fields, ids as positions) plus per-chunk
detail shards (bounding boxes and transforms) fetched only when needed. Standalone and lazy build
object records with the same `object_record()` helper, so both describe a
placement identically.

`gltf`'s builders specialise two further no-op hooks on the shared walk:
`_on_placement()` (each placement's own local matrix and tree position,
called from `place_physvols()`) and `_on_volume()` (a volume's render/
container decision, called from `traverse()`). Both exist because the other
three exporters only need the cumulative world-space matrix `add_volume()`
already receives, while a hierarchical glTF node tree needs each
placement's un-flattened local transform and needs an empty pivot node for
a hidden container even though `add_volume()` is never called for it. The
hooks are no-ops by default, so every existing consumer is unaffected; only
`gltf.GltfMixin` overrides them.

`standalone.HierarchyMixin` is the second consumer of those same two hooks:
it records one `HierarchyNodeDict` per path (parent path, logical-volume
identity, render/assembly flags, each placement's own local transform from
`_on_placement()`, and -- by also overriding `add_volume()`, the same way
`DiffMixin`/`ApiMixin` already do -- the composed global transform for
rendered nodes), including non-rendered container and assembly nodes, for
the single-file viewer's hierarchy and picking-inspector panels. It also
exposes `solids_table()`, each parsed solid's kind and own declared
parameters keyed by GDML ref (`SolidInfo`, promoted from `diff.py` to
`geometry.py` since it is just `tag_name()`/`solid_params()` combined --
not diff-specific logic). It is kept independent of `ObjectDict`/
`SceneDict` -- a node's own rendered mesh, if any, is cross-referenced by
`path` against `scene.objects` only after `build()` finishes -- and
embedded in the output HTML as separate, top-level JSON values
(`const HIERARCHY`, `const SOLIDS`) alongside `const SCENE`, rather than as
new keys on the existing scene dict, so that dict's shape stays unaffected.

Clipping (phi wedge plus x/y/z planes, slabs and an arbitrary plane) has a
single definition, `assets/clipping.js`, injected into both HTML templates at
build time through a `__CLIPPING_JS__` token (inside the existing single
script, so the manifest/scene markers other code searches for are unaffected,
and replaced before any GDML-derived JSON is inserted so a GDML name can never
be mistaken for a token). It owns the serialisable state schema and its
`sanitizeClipState()`, the kept-region semantics, the GLSL `clipDiscard()`
that every fragment shader calls (main, wireframe and highlight, and the
picking ID pass in standalone; the one surface shader in lazy), the packed
uniform data shared by the GPU path and a pure-JS reference `clipKeeps()`,
and the control panel itself, so both viewers show identical controls and
cannot drift apart. `getClipState()`/`setClipState()` are the hooks a future
saved-view feature (issue #10) can use.

Saved views follow the same pattern: `assets/viewstate.js` owns the file
schema (`format`/`version`, a migration table), complete validation before any
change is made, the Save/Load panel, and the report of stale entries, while each
template supplies only `capture()` and `apply()` for the controls it has.
`assets/common.js` holds the schema-compatibility guard and digest helper.
Templates are filled by `_assets.render_template()` in a single pass over the
placeholders, so GDML-derived JSON inserted for one token is never rescanned for
another (a material named `__SCENE__` used to be replaced in the standalone
export).

Both viewers use the shared `picking.js` depth-tested WebGL ID-buffer
picker. A click selects the frontmost eligible surface at its exact pixel;
hidden, filtered and clipped surfaces are excluded. Selection drives the
highlight, shared `inspector.js` panel and `tree.js` hierarchy in both directions.
Standalone metadata is embedded in the HTML. The lazy viewer fetches the compact
placements index on demand; the inspector and focus actions fetch the selected
chunk's detail shard for bounds and transforms. Lazy filters and hierarchy
visibility also apply to chunks loaded later. The colour rendering pass uses
weighted blended transparency when available, with a legacy drawing fallback;
picking keeps its independent depth-tested pass in either case.

`api`'s builders specialise only `add_volume()`, like `diff`, since its
public `Geometry` has no hierarchy concept: it records each rendered
placement's world matrix into a side table (rather than mutating
`scene.objects` in place, so it never depends on that dict's shape) and
caches one local-space `Mesh` per solid ref the first time a placement
uses it, reusing `solid_mesh()`'s own cache so repeated placements cost no
extra meshing. `Geometry`/`Placement`/`Mesh`/`Bounds` are the actual public
contract — not `scene.objects`'/`to_dict()`'s internal dict shapes, which
remain free to change. See `gdml_inspector.api`'s module docstring for the
full units/identities/resource-budget/error-behaviour contract and
`CHANGELOG.md` for its versioning policy.

Static type checking (mypy, `uv run --no-sync mypy` after `uv sync --group
typing`; see [testing.md](testing.md)) checks every mixin's own method
bodies against a real contract rather than reporting every `self.scene`/
`super().add_volume()` access as undefined: `DiffMixin`/`ApiMixin` declare
`GDMLSceneBuilder` as their base purely for mypy's benefit (the runtime MRO
is unchanged, since `DiffGDMLSceneBuilder(DiffMixin, GDMLSceneBuilder)`
already lists a `GDMLSceneBuilder` subtype as the other base, and C3
linearization collapses the duplicate), while `LazyBuilderMixin`, which
never calls `super().add_volume()`/`super().to_dict()`, only needs its
expected attributes declared, not a real base. `gltf.GltfMixin` needs
neither, since its two hook methods only touch dicts it owns itself.

HTML resources are loaded through `importlib.resources`, including when run from
an installed wheel. No browser package manager or remote JavaScript CDN is used.
The local server binds to `127.0.0.1`, serves the output directory without
changing process working directory, and closes its socket when interrupted.

The scene/manifest interfaces used by the HTML exporters remain provisional
and specific to those formats. `gdml_inspector.api` is the small public
geometry API the roadmap called for, covering the repo-local half of issue
#12: reading placements/materials/meshes/bounds/diagnostics from Python.
The separate ROOT Explorer adapter that would consume it, and shared
fixtures proving parity between the two, are cross-repository follow-up
work, not claimed here.
