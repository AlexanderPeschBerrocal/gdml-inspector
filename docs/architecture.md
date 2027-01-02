# Architecture

[Documentation index](README.md) · [Export formats](export-formats.md)

GDML Inspector separates shared geometry interpretation from output formats and
browser interaction. No COCOA or ROOT Explorer installation is required.

## Data flow

```mermaid
flowchart TD
    GDML[GDML XML] --> Parse[Definitions, units and expressions]
    Parse --> Walk[Placement traversal and transforms]
    Walk --> Mesh[Cached solid meshes]
    Mesh --> Python[Bundled Python mesher]
    Mesh --> Optional[Optional pyg4ometry mesher]
    Walk --> Outputs[Exporter and API builders]
    Mesh --> Outputs
    Outputs --> Single[Standalone HTML]
    Outputs --> Lazy[Lazy HTML, chunks and metadata]
    Walk --> Semantic[Semantic model of every placement]
    Semantic --> Diff[Comparison report]
    Outputs --> GLTF[glTF / GLB hierarchy]
    Outputs --> API[Public Geometry API]
    Single --> Browser[Shared browser controls and rendering]
    Lazy --> Browser
```

The traversal requests meshes as it visits placements. Definitions and meshes
are reusable; placement transforms and identities are distinct. Diagnostics
travel with the build into exports and API results. The comparison uses the same
parser and traversal but no meshes: `semantic.py` records every placement with its
declared solid and material, so mesh omissions and budgets don't affect it.

## Python responsibilities

| Module | Responsibility |
| --- | --- |
| `geometry.py` | Definitions, units, transforms, primitive meshing, cached meshes, shared traversal, diagnostics and scene records |
| `expressions.py` | Evaluates numeric expressions with the grammar of Geant4's evaluator |
| `loops.py` | Expands `<loop>` elements while evaluating expression attributes in document order |
| `placements.py` | Expands replicas, divisions, parameterised volumes and external files into ordinary placements before traversal |
| `csg.py` | Union, subtraction and intersection of closed meshes for the Python mesher |
| `solid_checks.py` | Finds primitive solids that Geant4 cannot load, following its constructors |
| `units.py` | Geant4's units and the names its expressions predefine |
| `xmlfile.py` | Reads the XML; opens the local files that external entities name |
| `pyg4ometry_backend.py` | Optional solid tessellation and fallback diagnostics; retains local traversal; gives pyg4ometry's reader a copy written from the checked tree, never the original file |
| `hierarchy.py` | Placement-tree metadata, compact records and declared solid parameters |
| `grouping.py` | Maps objects to subsystem/layer using a strategy and optional rules |
| `feature_edges.py` | Classifies mesh boundary/crease edges |
| `standalone.py` | Embeds scene, hierarchy and assets into one HTML file |
| `lazy.py` | Builds chunk parts, spills geometry arrays, writes manifests/metadata, bundles and checks reused assets |
| `materials.py` | Finds the material, element or isotope definition that Geant4 uses for each reference |
| `nist.py` | Names in Geant4's database of elements and materials |
| `semantic.py` | Records every placement without meshing and describes solids, materials and optical surfaces by content |
| `surfaces.py` | Finds the optical surface that Geant4 uses for each volume and pair of placements |
| `diff.py` | Matches placements of two semantic models and classifies differences |
| `compare.py` | Comparison page: two standalone viewers side by side or one overlay viewer, reading the two scenes the page carries once (`assets/overlay.js` merges them for the overlay) |
| `gltf.py` | Emits nested nodes, shared meshes and metre-based glTF/GLB output |
| `api.py` | Public `Geometry`, `Placement`, `Mesh`, `Bounds` and world-triangle access |
| `viewstate.py` | Python-side validation/loading of initial saved views |
| `_assets.py` | Loads packaged HTML/JS and substitutes template tokens once |
| `server.py` | Local HTTP server for one exported page and its assets; default output paths |
| `cli.py` | Mode dispatch and concise exception/exit handling |
| `_options.py` | Options shared by the export modes, value checks and warnings about options without effect |
| `_outputs.py` | Refuses output paths that would replace an input or another output, before anything is written |

## Shared traversal and builder hooks

`GDMLSceneBuilder.traverse()` / `place_physvols()` implement nesting, assemblies,
cycle limits, transforms and unsupported-daughter diagnostics. Optional meshing
does not replace those rules.

Builders adapt the traversal through a few hooks:

| Hook | Use |
| --- | --- |
| `add_volume()` | Accumulate admitted geometry; specialized for chunks and API mesh/placement records; the semantic model records the placement here without meshing it |
| `_budget_exceeded()` / `_record_budget_exceeded()` | Check the relevant accumulator and report whole-object truncation |
| `_on_object_added()` | Associate admitted lazy objects with hierarchy metadata |
| `_on_placement()` | Record each placement's local transform and position in the tree |
| `_on_volume()` | Record volume/container/render decisions |

The glTF builder and standalone hierarchy mixin both consume the placement/volume
hooks. glTF needs local transforms to preserve nesting; the HTML viewers also
need composed world transforms for inspection and rendering. Lazy hierarchy
metadata is shared through `hierarchy.py`.

The semantic model and the API builder specialize accumulation without changing
traversal. The API caches one local-space `Mesh` per used solid reference and
records each placement's world matrix. Consumers should use that
[public API](api.md), not internal `ObjectDict`/`SceneDict` shapes.

For exporter changes, preserve the common whole-object budget semantics. Lazy
parts spill when full or when the open-array budget is exceeded; XML and placement
metadata remain in memory. Grouping controls chunk membership, not transforms or
which placements are selected.

## Shared browser components

Both templates embed the same JavaScript modules; there is no CDN or browser
package-manager dependency. The templates adapt these components to embedded
standalone data or asynchronously loaded lazy data.

| Component | Responsibility |
| --- | --- |
| `camera.js` | Projection, camera matrices, near and far planes, camera-relative vertex positions, rotation, zoom limits, scale bar and framing |
| `navigation.js` | Mouse, touch and keyboard control of the camera; tells clicks from drags |
| `tree.js`, `picking.js`, `inspector.js` | Hierarchy, depth-tested ID picking, selection and details |
| `eta.js` | Lines of constant pseudorapidity and their labels |
| `filters.js` | Shared metadata-based filtering and control panel |
| `clipping.js` | State, controls, plane/wedge semantics and shader predicate |
| `appearance.js`, `presentation.js` | Material/placement appearance, background and presets |
| `oit.js` | Weighted blended transparency targets, passes and compositing |
| `shading.js` | Surface shading from screen-space face normals |
| `screenshot.js` | Explicit-size capture and annotations using the viewer's drawing path |
| `viewstate.js` | Saved-view schema validation, controls and restoration reporting |
| `common.js` | Schema compatibility and digest helpers, panel button, redraws when the view is resized or shown again, printing |

Picking has its own depth-tested object-ID pass. It shares visibility and clipping
rules with rendering, but does not select through transparent surfaces. Selection
updates the hierarchy, highlight and inspector together.

The camera's field of view spans the smaller side of the picture, so one distance
frames a target in every window shape. The near and far planes follow the camera and
enclose the scene's bounding box (`cameraRange` in `camera.js`). Everything drawn must
therefore lie in the box given to `cameraView`; axes and η lines have their own.

Clipping state is already captured/restored by saved views through
`getClipState()` / `setClipState()`. The shared GLSL predicate is used by colour
and picking passes in both viewers. Full-state validation precedes restoration;
each template supplies capture/apply adapters.

Lazy filters and the hierarchy use the compact placement index without downloading
meshes. Inspector transforms/bounds and focus operations fetch detail shards as
needed. Chunk requests are queued, cancelled or discarded when stale, and failed
layers can be retried independently. A click updates the selection, the checkboxes
and the visibility of loaded chunks before any request is awaited. A chunk that
arrives later takes its visibility from the current state, so the order of the
responses does not matter. Focus, **Fit all** and saved views have to wait for
metadata; they check afterwards that nothing newer has replaced them, saved views
for each section on its own. Baked and instanced geometry share identities
and control semantics, with a CPU expansion fallback for missing instancing support.

## Rendering and asset boundaries

The viewers draw a frame only after `requestRender()`; an idle page draws nothing.
Whatever changes the picture must call it, and the frame follows once the running
script is done. The standalone viewer also requests a frame for every `input`,
`change` and `click` in the page, so a new control needs no call of its own, but code
that runs later (after an `await`, a timer or a message) does. `watchView` in
`common.js` covers window size, pixel ratio and pages or panes that are shown again.
Hidden panes of a comparison draw nothing. `test_redraw_browser.py` uses every control
in the panel and compares the canvas with a forced redraw; add other kinds of actions
to it.

Standalone wireframe uses selected edge line buffers; lazy wireframe uses
barycentric coordinates and derivatives in its surface shader. Shared edge masks
select feature edges. Appearance overrides rewrite standalone/baked colour buffers
or add an instance colour attribute for instanced chunks.

Transparency renders opaque surfaces, accumulates translucent colour/revealage,
and composites; unsupported targets use the fallback draw path. The colour sums are
32-bit floats. Browsers that cannot blend those (`EXT_float_blend`) add whole numbers
in half floats instead, scaled per pixel and rounded at random, because plain
half-float sums overflow or stop growing with many surfaces; see `oit.js`. Change and
test both ways: the tests hide the extension for the second one. Screenshots borrow
the drawing buffer at the requested size and restore it, keeping layout unchanged.
Transparent capture uses black/white renders with identical foreground ink.

For printing, `watchPrinting` in `common.js` puts a copy of the canvas over it, because
the drawing buffer is not preserved. The view keeps its shape on paper, and nothing is
drawn for the new size. Anything placed over the canvas must therefore use positions
and lengths relative to the view.

`importlib.resources` loads assets from installed wheels. Template substitution
runs in one pass so inserted GDML text cannot become another template token.
Embedded JSON escapes script-ending sequences, and browser labels escape markup.
The server binds to `127.0.0.1`, serves only the exported page and its assets
without changing the working directory, and closes its socket on shutdown.

## Contracts and extension points

- Add geometry interpretation in the shared builder; add backend-specific meshing
  in the optional adapter. Verify analytic fixtures and emit structured diagnostics.
- Add controls in shared browser modules, then wire both templates and saved state.
  Verify pixels and interactions in both export modes, including instanced data.
- Change binary/metadata layouts deliberately, retaining compatibility checks and
  independent decoder tests. See [export formats](export-formats.md).
- Keep runtime dependencies optional and the public API separate from private
  exporter dictionaries. Mypy covers package code and scripts; details belong to
  [testing](testing.md#static-type-checking).

Material-budget computation belongs in external tools, not in this package;
the display meshes are for inspection and must not be used to infer physics
quantities. See the [roadmap](roadmap/README.md) for what is not planned.
