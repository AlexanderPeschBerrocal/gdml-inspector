# Geometry tests and coverage

The base suite exercises the bundled Python backend with original synthetic
GDML inputs and standard Python numerical checks. It needs no ROOT, Geant4,
pyg4ometry, detector downloads, or browser. Dependencies are in the local `test`
group (plus `release`/`build` for the release-script and packaging tests); none
are runtime requirements of the viewer. The browser tests are a separate
`browser` group, described [below](#browser-smoke-tests-and-screenshots); without
it they are skipped at collection time.
[`reference-validation.md`](reference-validation.md) documents a separate,
manual, one-time comparison of the placement conventions below against ROOT's
GDML importer, using a script that is not part of this suite for the same
reason.

```bash
uv sync --locked --no-default-groups --group test --group release --group build
uv run --no-sync pytest
uv run --no-sync pytest --cov=gdml_inspector --cov-report=term-missing --cov-report=xml --cov-report=html
```

The second test invocation also writes `coverage.xml` and
`htmlcov/index.html`. For ordinary development, `uv sync --locked` includes the
same test group alongside the other development tools. To run just the
numerical checks, use `uv run --no-sync pytest tests/test_units.py
tests/test_transforms.py tests/test_meshes.py tests/test_invariants.py`.

## Browser smoke tests and screenshots

Python tests cannot see generated JavaScript fail, a shader fail to link, or a
lazy chunk fail to fetch, so `tests/test_*browser*.py` drive both viewers in
headless Chromium via Playwright, using only the bundled synthetic
`examples/detector.gdml` and a loopback server each test owns and shuts down
(no private files, no CDN assets). This is the exact command CI's `browser`
job runs:

```bash
uv sync --locked --no-default-groups --group test --group browser
uv run --no-sync playwright install chromium   # CI adds --with-deps
uv run --no-sync pytest tests/test_*browser*.py \
    --screenshot only-on-failure --tracing retain-on-failure --output test-results
```

- **What is covered:** `test_feature_edges.py` checks a tessellated box has exactly
  12 feature edges, a tube keeps its rims without shallow axial seams, and open
  boundaries remain visible. `test_lazy_presentation_browser.py` checks feature
  mode omits a box-face diagonal, all-edge mode restores it, saved modes cross
  viewers, and legacy lazy exports show all edges with a compatibility notice.
  `test_background_presets_browser.py` checks all three presets in
  standalone, baked, instanced and CPU fallback modes, preserved inspection
  state, wireframe-only pixels/screenshots and cross-viewer restoration;  `test_background_browser.py` checks custom background
  pixels, theme independence, wireframe/highlight contrast, cross-viewer saved
  state, screenshot defaults and transparent alpha recovery;  `test_appearance_browser.py` checks edited colours and
  opacity in rendered pixels, OIT and legacy drawing, later chunks, reload,
  instancing and CPU fallback, picking, cross-viewer saved states, invalid-state
  rejection and screenshot legend colours; both programs' shaders link with no GL error; the
  camera presets, opacity, wireframe, axes, dark-mode, clipping, material and
  hierarchy/picking/diagnostics controls (standalone); lazy picking
  (`test_oit_browser.py` checks that transparency is order independent in both viewers and that the fallback works; `test_screenshot_browser.py` decodes the downloaded PNGs (with a small reader in
  `tests/png.py`) to check size, framing, scale bar, alpha and the shown state in
  both viewers; `test_camera_browser.py` runs the same projection, scale-bar, fit and reset
  checks against both viewers; `test_grouping.py` / `test_grouping_browser.py` cover each strategy, rule
  matching and validation, reuse checks, hash-seed independence and the viewer's
  layer tree; `test_spill.py` checks spilled output is byte-identical to the in-memory export,
  that only open parts hold arrays, the budget's bound, reuse and cleanup;
  `test_lazy_shards_browser.py` proves the tree and filters never fetch a shard, a
  pick fetches only its chunk's shard, "loading…" until it arrives, focus
  scope, corrupt-shard recovery and the single-file fallback;
  `test_instancing.py` decodes v3 chunks independently and compares them with the
  baked layout; `test_lazy_instancing_browser.py` compares pixels, picks,
  highlight, hide/isolate, filters, clipping and the CPU fallback across
  layouts; `test_lazy_loading_browser.py`: held and altered chunk responses prove the
  download bound, queued and in-flight cancellation, buffer accounting under
  rapid toggling, local failures with retry, corrupt chunks and eviction;
  `test_benchmarks.py` keeps the stress generator and runner working;
  `test_filters_browser.py`: one filter, same placements in both viewers,
  unloaded layers without chunk fetches, empty-selection explanation, reset,
  stale picks, saved filters; `test_lazy_visibility_browser.py`: hide/isolate pixels and picking, tri-state
  checkboxes, unload/reload, layers loaded later, saved views, same hidden set
  as standalone; `test_lazy_hierarchy_browser.py`: on-demand tree from placements.json,
  unloaded layers listed, keyboard, search, focus, saved-view round trip;
  `test_lazy_picking_browser.py`: occlusion, clipping, unloaded layers,
  highlight, selection surviving unload/reload, same placement as standalone
  for the same view, saved-view round trip, corrupt placements file, v1
  export); layer selection fetching
  chunks over real HTTP, unloading, keeping hidden chunks loaded, a reload round
  trip, and deselecting while a chunk is still loading, which must never leave
  stale visible geometry (lazy).
- **Waiting:** tests wait on observable state (a linked program, a loaded chunk,
  a finished frame), not fixed sleeps.
- **Failures are loud:** the `watched_page` fixture records console errors,
  uncaught exceptions, failed requests and HTTP errors; the harness's own tests
  inject a script error, an uncompilable shader and a deleted chunk to prove
  they are detected. If headless Chromium cannot create a WebGL context at all,
  the suite fails up front naming that cause. On a GPU-less machine Chromium
  uses software rendering (SwiftShader); the renderer string is printed.
- **Artifacts:** on a failure Playwright's screenshot and trace plus
  `browser-log.txt` are written under `test-results/` and uploaded by CI. The
  overview and phi-cutaway screenshots of both modes are always written to
  `test-results/screenshots/` (override with `GDML_SCREENSHOT_DIR`) and
  uploaded by CI as `viewer-screenshots`. They are for human review: the tests
  assert only that they exist and that the cutaway differs from the overview,
  never pixel equality. Nothing is committed or pushed; publishing screenshots
  (for example into documentation) stays a reviewed, manual step.

## JavaScript model checks without a browser

`tests/test_appearance.py` runs both the presentation and appearance models.
The presentation model checks theme/custom backgrounds, 4,096 contrast cases,
capture overrides, preset opacity/colour policy, pending-preset cancellation
and saved-state validation. The appearance model checks the
real shared appearance/state validators and
colour upload/instance attribute functions in Node with recording controls and
GPU calls. It checks override precedence, deterministic palettes, state round
trips, stale identities, invalid values, encoded IDs, attribute divisors and
buffer release. It uses `node` on PATH or Playwright's bundled Node, and skips
when neither is installed. It does not replace the real browser pixel tests.

## Static type checking

```bash
uv sync --locked --no-default-groups --group typing
uv run --no-sync mypy
```

Scope is explicitly `files = ["src/gdml_inspector"]` in `[tool.mypy]`
(`pyproject.toml`) -- not `tests/`. `disallow_untyped_defs`/`warn_return_any`/
`warn_unused_ignores` are on, and the only suppression is a single
`[[tool.mypy.overrides]]` for `pyg4ometry.*` (it ships no inline types or
stubs); installing the `typing` group alone never installs pyg4ometry
itself. This is a gradual rollout, not full coverage: `geometry.py`'s
`ObjectDict`/`SceneDict`/`DiagnosticDict` TypedDicts type the core scene
model precisely (catching, for example, a `str`-typed field being passed
an `int`), and `diff.py`'s consumption of that same shape is typed with
it; `lazy.py`'s manifest/chunk-entry dict and `diff.py`'s own comparison-
report dict are a different, separate shape and remain `dict`/
`dict[str, object]`, explicitly deferred rather than left as a silent gap
(see [limitations](limitations.md)).

## Optional pyg4ometry backend

```bash
uv sync --locked --extra pyg4ometry
uv run --no-sync pytest tests/test_pyg4ometry_backend.py
```

A dedicated CI job (`.github/workflows/pyg4ometry.yml`) installs the extra
and runs this file alone, separately from the base-package matrix in
`ci.yml` — the extra is never installed merely to obtain this job's own
coverage, and `tests/test_pyg4ometry_backend.py` itself starts with
`pytest.importorskip("pyg4ometry")` so the base-package matrix (and
ordinary local development without the extra) cleanly skips it rather
than failing. Tested combination: CPython 3.12.16 (the committed
`.python-version`) on `ubuntu-latest` (Linux x86_64); pyg4ometry also
publishes macOS and Windows wheels, but only Linux is exercised in CI,
matching every other workflow's runner.

What it checks: backend identity (`meta["backend"] == "pyg4ometry"`) and
analytic bounds for a plain box, so an unexpected silent fallback to the
Python mesher would change the numbers or add a warning either way; a
Boolean-solid (`<subtraction>`) fixture shared with `test_parser.py`'s own
Python-backend approximation test, asserting pyg4ometry produces more
triangle data and no approximation warning for the exact case where the
Python backend is known to just return the first operand unchanged — the
concrete, reproducible reason this backend exists; and that `--backend
pyg4ometry` actually engages the backend through both the `standalone` and
`--lazy` CLI entry points, not just the builder class directly. The
absence-of-pyg4ometry CLI failure path (`--backend pyg4ometry` without the
package installed) is already covered by the base-package suite
(`tests/test_api.py`, the standalone/diff/gltf/lazy CLI exit-code-3 tests)
without needing the package at all. `tests/test_diagnostics.py`'s own
`_diagnose_fallback()` test is a different, narrower layer: it checks the
diagnostic's shape via `Pyg4ometrySceneBuilder.__new__()`, with no real
pyg4ometry involved.

## Independent expectations

| Test module | Contract checked |
| --- | --- |
| `test_units.py` | Explicit length/angle conversion factors, positions, full box lengths, unitless length/angle defaults, and safe GDML expression evaluation |
| `test_transforms.py` | Active basis-vector rotations, composition order, Euler helper order, nested placement bounds, named/inline scale reflection |
| `test_meshes.py` | Box area, tube/cone radii and extents, cut-plane equations, nondegenerate triangles and closed edges |
| `test_invariants.py` | Rotation distance preservation, affine composition, unit-equivalent boxes |
| `test_parser.py` | Small analytic scenes, repeated placements, namespaces, selection flags, named transform references, constant/variable expression chains, assembly placement, Boolean first-operand transforms, duplicate-definition and cyclic-reference diagnostics, unsupported-daughter-construct warnings, missing references and approximation warnings |
| `test_chunks.py` | Independently decoded little-endian payloads, translated vertices, packing, asset reuse |
| `test_limits.py` | Object caps, complete-object vertex boundaries, empty budgets, lazy overshoot rejection |
| `test_diagnostics.py` | Diagnostic aggregation by code/construct/identifier, severity/category summaries, every emitted code's shape in both export modes |
| `test_diff.py` | Placement matching (raw-path, sole-leftover, repeated-path ambiguity), independent translation/orientation/scale/dimension/material/solid-type classification, reordered-definition and address-suffix-rename non-changes, Boolean-solid limitations, `--diff` CLI exit codes and `--report` |
| `test_gltf.py` | An independently decoded GLB container (header, JSON/BIN chunk framing and padding) and hand-written structural glTF checks; millimetre-to-metre unit conversion for vertices and node translations, mesh-index sharing across repeated placements, a hidden container's empty pivot node with correctly nested children, reflected-placement `doubleSided` materials, alpha-mode selection, `.gltf`+`.bin` external output, unsupported-solid diagnostics surviving into `--report`, `--gltf` CLI exit codes |
| `test_api.py` | `gdml_inspector.api`: placement path/material/matrix identity, mesh-object sharing by solid ref, bounds, unsupported-solid and budget-limit diagnostics, `include_containers`/`include_world` parity with other export modes, `backend="pyg4ometry"` raising `ModuleNotFoundError` (not a wrapped `RuntimeError`) when missing, silent `backend="auto"` fallback, and that importing the module pulls in no optional dependency |
| `test_cli.py`, `test_version.py`, `test_exports.py` | Error/absence paths, launcher version options, portable HTML, script escaping, `--strict`/`--fail-on`/`--report`/`--validate-only` |
| `test_viewstate.py` | `--view-state` loading and refusals, embedding in both exports (and across `--reuse-assets`), the stale-geometry warning, and GDML names that look like template tokens being inserted verbatim |
| `test_provenance.py`, `test_reuse_validation.py` | Provenance block contents, `--redact-paths`, byte-for-byte reproducibility across directories and working directories, deterministic zip bundles, and every way `--reuse-assets` must refuse (edited same-name source, changed option, missing/truncated/bit-flipped chunk, old/newer schema) |
| `test_release.py` | `scripts/release.py`/`scripts/check_release.py` exercised against a disposable copy of this repo's own working tree: a clean release round trip, dirty-tree/wrong-branch/duplicate-tag rejections (each asserted to leave zero trace), and a tampered-committed-version detection |
| `test_pyg4ometry_backend.py` | Skipped unless the optional pyg4ometry extra is installed (dedicated CI job only): backend identity, analytic bounds, real Boolean-solid tessellation vs. the Python backend's approximation, and `--backend pyg4ometry` through both CLI entry points |
| `test_known_limitations.py` | Regression for the formerly silent unknown-unit fallback |

`conftest.py` generates small self-contained files in pytest's temporary
directories. `helpers.py` supplies builder setup and independent geometric
measurements; expected bounds and dimensions are calculated from the fixtures,
not from a second invocation of the production transform functions. The
existing example detector remains an export/packaging regression fixture.

Hypothesis checks use at most 40 examples per property, bounded integer inputs,
`derandomize=True`, `database=None`, and no timing deadline. They do not create
an example database or depend on the contents of a developer's previous runs.
The three properties complement the fixed analytic examples; they do not prove
general GDML compliance.

Curved surfaces use an explicit 24-segment resolution in the fixed mesh tests.
Full-tube bounds include cardinal-angle samples. Surface equations use explicit
units and millimetre-scale dimensions, and floating-point comparisons state
their tolerances. Edge closure uses nine-decimal seam matching for those
fixtures. It does not establish outward triangle winding, exact CSG behaviour,
or a globally valid detector geometry.

The chunk tests decode the v1/v2/v4 baked and v3/v5 instanced protocols
independently of the production header constant. Baked formats use `<8s6I>`;
instanced formats use `<8s8I>` followed by a mesh table. Formats v4/v5 append
one edge-mask byte per baked/unique-mesh vertex after the IDs or positions,
respectively. Position triples are little-endian float32 and colours are RGBA
bytes. Packing tests deliberately use coincident placements to exercise a common
layer; that fixture is not a physical detector overlap check.

## Regressions for known limitations

An active rotation matrix helper and a GDML physical placement have different
roles. The active-helper tests use ordinary right-handed point rotations.
For a physical placement, Geant4's
[GDML structure reader](https://github.com/Geant4/geant4/blob/master/source/persistency/gdml/src/G4GDMLReadStructure.cc)
uses the inverse of the supplied rotation. Its
[solid reader](https://github.com/Geant4/geant4/blob/master/source/persistency/gdml/src/G4GDMLReadSolids.cc)
also provides the reference for unitless solid angles. These conventions were
checked against the reference source, without copying its implementation or
requiring Geant4 during testing.

The former expected failures for complete-object vertex budgets and unknown
length units are now ordinary passing regressions. `test_limits.py` checks the
budget contract; `test_known_limitations.py`, `test_diagnostics.py` and
`test_cli.py` check unit diagnostics (including angle units, named/inline
transforms, Boolean operands and strict validation in both export modes).
There are currently no expected-failure markers in the suite.

For future tracked gaps, use strict expected failures only when the desired
behaviour can be stated independently. Remove the marker when fixed, retaining
the regression. The limitations in [limitations.md](limitations.md) still
apply; a passing suite does not establish general GDML conformance.

## Initial coverage baseline

Measured for this test-suite addition on Python 3.12.16 with the locked test
dependencies: **88 passed, 6 expected failures**. The pytest case count includes
each property test once, rather than counting each generated example.

| Scope | Combined statement/branch coverage |
| --- | ---: |
| Complete Python package | 58.3% |
| `geometry.py` | 98.2% |
| `lazy.py` | 81.0% |
| `standalone.py` | 80.2% |

Package totals are 693/1094 executable statements (63.3%) and 162/372 branches
(43.5%). Coverage includes every Python package module, including the mostly
unexercised optional backend and local HTTP server. Nothing is omitted to raise
the total. Executed lines from expected-failure tests also count as coverage;
high execution coverage does not establish correct physics or geometry.

The baseline is informational, not a fail-under threshold. Use the missing-line
report to select meaningful regressions. Native backend tests belong to
[#24](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/24), browser
rendering/interaction checks to
[#18](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/18), and
broader version consistency to
[#20](https://github.com/AlexanderPeschBerrocal/gdml-inspector/issues/20).

CI reports package/branch coverage for every matrix interpreter and uploads
`coverage.xml` and the HTML report as `coverage-python-<version>` artifacts,
including on test failure when reports exist. Artifacts are retained for
14 days. The independent source/wheel build and installed-wheel export checks
remain separate from the unit tests.
