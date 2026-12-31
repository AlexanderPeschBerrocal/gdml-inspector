# Testing

[Documentation index](README.md) · [Development setup](contributing.md#development-setup)

Run commands from the repository root. Tests use synthetic fixtures and the bundled
example rather than private detector downloads. A passing suite is evidence for
the checked cases, not full GDML conformance or physical overlap validation.

## Run the Python suite

For the complete non-browser suite:

```bash
uv sync --locked --no-default-groups --group test --group release --group build
uv run --no-sync pytest
```

Release-script and packaging tests need the `release`/`build` groups. Without
Playwright, browser modules are skipped at collection. Optional pyg4ometry tests
skip unless the extra is installed. Restore the full development environment
with `uv sync --locked` afterwards.

For a focused numerical check:

```bash
uv run --no-sync pytest tests/test_units.py tests/test_transforms.py tests/test_meshes.py tests/test_invariants.py
```

## Browser smoke tests and screenshots

```bash
uv sync --locked --no-default-groups --group test --group browser
uv run --no-sync playwright install chromium
uv run --no-sync pytest tests/test_*browser*.py -n auto -v --maxfail=1 --tb=short \
  --screenshot only-on-failure --tracing retain-on-failure --output test-results
```

`-n auto` runs the cases in parallel on one worker per CPU core (pytest-xdist,
part of the `browser` group). Every case starts its own loopback server on a free
port and writes only below its own temporary directory, so cases need no ordering.
Run one at a time, the suite takes 30–40 minutes on software WebGL. While working
on one feature, run just the modules you touched, and `--lf` to rerun only the
last failures.

CI splits the suite over two jobs with `--part 1/2` and `--part 2/2`. To repeat
one of them, add the same option to the command above. It works for every test
selection: each test is in exactly one part.

Linux may also need browser system libraries. CI installs them with
`playwright install --with-deps chromium`; that option can require system package
installation privileges. The browser suite uses headless Chromium and loopback
HTTP servers. Without a hardware GPU, Chromium can use SwiftShader. Failure to
create a WebGL context is a test failure, not a skipped rendering check.

Tests wait on observable state rather than arbitrary sleeps. The watched-page
fixture detects JavaScript errors, failed requests and shader/GL problems.
Browser cases cover both viewers, clipping/picking, hierarchy visibility, filters,
appearance, screenshots, saved views, transparency, instancing and lazy failure
recovery. Pixel assertions check selected properties, not universal screenshot
identity across graphics drivers.

Failure screenshots/traces/logs are under `test-results/`; review screenshots are
under `test-results/screenshots/`. Each CI browser job uploads
`browser-failure-artifacts-N` on failure or cancellation and
`viewer-screenshots-N` when available (`N` is 0 or 1), retained for 14 days.

## Choose checks by responsibility

| Area | Representative checks | What they establish |
| --- | --- | --- |
| Parsing and geometry | `test_parser.py`, `test_units.py`, `test_geant4_expressions.py`, `test_transforms.py`, `test_meshes.py`, `test_invariants.py` | Analytic dimensions, transform conventions, expressions, references and selected mesh properties |
| Solids and Booleans | `test_solid_orientation.py`, `test_booleans.py` | Closed outward-wound primitives, exact planar volumes, Geant4 length conventions, exact Boolean volumes with transformed operands, and fallbacks |
| Camera | `test_camera_browser.py`, `test_navigation_browser.py`, `test_fit_zoom_browser.py`, `test_depth_browser.py` | Projection, input, framing, zoom limits and depth, judged by projected positions and pixels |
| Redraws | `test_redraw_browser.py` | The canvas is up to date after every control and action, and an idle or hidden view draws nothing |
| Budgets and diagnostics | `test_limits.py`, `test_diagnostics.py`, `test_known_limitations.py`, `test_completeness.py` | Whole-object caps, warnings, aggregation, unit fallbacks and per-placement completeness |
| Export storage | `test_chunks.py`, `test_instancing.py`, `test_spill.py`, `test_compact_metadata.py` | Independent binary decoding, layout equivalence and bounded open arrays |
| Sharing and reuse | `test_provenance.py`, `test_reuse_validation.py`, `test_viewstate.py` | Deterministic output, invalid reuse refusal and initial saved-state validation |
| API and comparison | `test_api.py`, `test_diff.py`, `test_diff_missed_changes.py`, `test_diff_units.py`, `test_compare.py`, `test_compare_browser.py`, `test_visual_diff_browser.py` | Public contract, matching/classification and comparison limits |
| Interchange | `test_gltf.py` | Independent GLB decoding, node transforms, mesh reuse, units and emitted schema subset |
| Local server | `test_server.py` | Only the export is served, to local host names; private default folder of every export |
| CLI and packaging | `test_cli.py`, `test_exports.py`, `test_version.py`, `test_release.py`, `test_check_release.py`, `test_check_ci.py`, `test_release_workflows.py` | Errors, portable exports, versions and release scripts in disposable repositories |
| Documentation | `test_readme.py`, `test_documented_commands.py`, `test_documentation_site.py` | README links, that the commands in the README and user guide run as written, and what the site changes in the pages |
| Browser interaction | `test_*browser*.py` | Actual rendered state and interactive behaviour across layouts |
| JavaScript models | `test_appearance.py` | Appearance/presentation state and GPU-call models without a browser |
| Package metadata | `test_package_metadata.py` | Classifiers, project URLs, the `py.typed` marker and the public API's types, read from the installed package |
| Optional backend | `test_pyg4ometry_backend.py` | Real backend identity, analytic bounds and Boolean meshing |

Test files live in [tests](../tests/). JavaScript model checks use Node from PATH
or Playwright's bundled Node, and skip when neither is available. They complement,
not replace, actual WebGL tests.

## Static type checking

```bash
uv sync --locked --no-default-groups --group typing
uv run --no-sync mypy
```

Mypy covers `src/gdml_inspector` **and `scripts`**, as configured in
`pyproject.toml`; tests are outside that scope. Untyped definitions, `Any` returns
and unused ignores are checked. Core scene records use TypedDicts, while some
manifest/report dictionaries remain broadly typed. The pyg4ometry import override
does not install the optional backend. Type checking is not full schema validation.

## Optional pyg4ometry backend

```bash
uv sync --locked --extra pyg4ometry
uv run --no-sync pytest --fail-on-skip tests/test_pyg4ometry_backend.py tests/test_solid_orientation.py
```

The dedicated CI job runs these files on Ubuntu using the development
interpreter and records the installed backend version. `--fail-on-skip` makes a
skipped test an error, so missing coverage is noticed. The first file checks
backend identity, box bounds, a Boolean subtraction whose volume agrees with the
Python mesher's, the mesh resolution, Booleans with a transformed first operand,
reader failures caused by dangling references, and both HTML CLI entry points.
The second compares the volumes and bounds of our primitive meshes with
pyg4ometry's. Base tests separately cover missing-backend errors and diagnostic
shape without requiring pyg4ometry. No cross-platform/backend-wide certification
is implied.

## Independent expectations and known gaps

Fixtures calculate expected transforms, bounds and surface properties analytically,
not by calling the implementation twice. Hypothesis uses bounded inputs, at most
40 examples per property, deterministic generation and no persistent database.
Mesh tests use explicit resolution/tolerances; closed edges in those fixtures do
not prove correct winding, CSG or a valid detector globally.

Chunk/GLB tests decode independently of production encoders. They verify the
emitted format subset rather than substituting for an external glTF validator.
The [ROOT reference comparison](reference-validation.md) is a separate, one-time
manual check with its own script and documented scope; ROOT is not required by
the standard suite.

Former expected failures for budget overshoot and unknown units are ordinary
regressions. There are currently no expected-failure markers. For future gaps,
use strict expected failures only with an independently specified expectation;
remove the marker when fixed and retain the regression. Remaining
[limitations](limitations.md) apply even when all tests pass.

## Coverage and historical baseline

```bash
uv run --no-sync pytest --cov=gdml_inspector --cov-report=term-missing \
  --cov-report=xml --cov-report=html
```

Run after installing the intended test environment. Reports are `coverage.xml`
and `htmlcov/index.html`. CI uploads package/branch coverage per Python version
as `coverage-python-<version>`, including on failures when reports exist, retained
for 14 days. Use uncovered paths to find meaningful tests; coverage does not prove
geometry fidelity and there is no configured coverage failure threshold.

<details>
<summary>Historical initial-suite baseline — not current coverage</summary>

The original recorded run used Python 3.12.16 and reported **88 passed, 6 expected
failures**. Its exact run date and commit were not recorded in this document.
Those expected failures were subsequently resolved; do not use these numbers as
current test counts or a coverage target.

| Scope | Combined statement/branch coverage |
| --- | ---: |
| Complete package | 58.3% |
| `geometry.py` | 98.2% |
| `lazy.py` | 81.0% |
| `standalone.py` | 80.2% |

Recorded totals: 693/1094 statements (63.3%) and 162/372 branches (43.5%), including
lines executed by expected-failure tests. The optional backend and server were
largely unexercised in that run. Generate a fresh report for today's code.

</details>

## CI responsibilities

| Workflow | Trigger | Checks or action |
| --- | --- | --- |
| `ci.yml` | PR, push to `main`, manual | Non-browser suite and coverage on Python 3.10–3.14; separate browser, lint, documentation and build jobs; the build job checks the wheel and runs the non-browser suite from the unpacked sdist |
| `mypy.yml` | PR, push to `main`, manual | Package and script type checks |
| `pyg4ometry.yml` | PR, push to `main`, manual | Optional backend tests, comparison of primitive meshes |
| `release.yml` | Manual dispatch, as a dry run by default | Require green CI for the current commit of `main`, prepare the release commit and tag, build and try the packages; with `mode=publish`, also push them |
| `publish-release.yml` | `v*` tag push, `release.yml`, or manual on a tag | Validate the release, require green CI for the commit before it, build, smoke-test and publish GitHub Release artifacts |

Branch pushes run only through their pull request, so each commit is tested
once; a newer push to the same pull request cancels the run it replaces. A push to
`main` never cancels or replaces another run, so every push is tested, also when
several follow each other quickly. The exception is the release commit: GitHub
starts no push workflows for a commit pushed by `release.yml`. Runs on `main` can
overlap; jobs beyond GitHub's limit for the account wait for a free runner.

Workflow files under [.github/workflows](../.github/workflows/) are authoritative
for tool versions and job details. Ordinary CI does not push commits or publish
packages. Publication and recovery procedures belong to [releasing](releasing.md).
