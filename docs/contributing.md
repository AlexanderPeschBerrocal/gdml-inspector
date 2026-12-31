# Contributing

[Documentation index](README.md) · [Testing](testing.md) · [Architecture](architecture.md)

## Branches and review

Work on a dedicated branch and merge through a reviewed pull request rather than
committing directly to `main`. Publishing a branch or opening a PR is a separate,
explicit step. Commit messages and PR descriptions should explain the problem,
resulting behaviour, relevant verification and related issue.

## Development setup

The reference toolchain is **uv 0.13.6** and **Python 3.12.16**. Install uv using
its [installation guide](https://docs.astral.sh/uv/getting-started/installation/)
or `python -m pip install 'uv==0.13.6'` in an environment for development tools.
From the repository root:

```bash
uv sync --locked
uv run --no-sync playwright install chromium
uv run --no-sync pytest
uv run --no-sync python -m ruff check .
uv run --no-sync python -m ruff format --check .
uv run --no-sync mypy
uv run --no-sync python -m build --no-isolation
```

uv uses `.python-version`, installs the package editable in `.venv`, and resolves
from the committed lockfile. `--locked` refuses stale metadata; `--no-sync` runs
against the environment already installed. Chromium is a separate download;
Linux system prerequisites and targeted checks are in [testing](testing.md).

The development pin does not narrow public Python 3.10+ support. CI tests Python
3.10, 3.11, 3.12.16, 3.13 and 3.14. For a local compatibility check, use
`uv sync --locked --python 3.10`, then run the relevant checks. Restore the normal
environment with `uv sync --locked` afterwards.

## Dependency groups

The base package has no runtime dependencies. `pyg4ometry` is the only published
runtime extra; development tools are local groups in `pyproject.toml`:

| Group | Purpose |
| --- | --- |
| `test` | pytest, coverage, Hypothesis and compatibility helpers |
| `browser` | Playwright and pytest integration |
| `lint` | Pinned Ruff |
| `typing` | Mypy and typing/import compatibility helpers |
| `release` | Version-bump tooling |
| `build` | Build frontend, setuptools and wheel |
| `docs` | Sphinx, its theme and extensions for the documentation site |
| `hooks` | pre-commit plus the lint group |
| `dev` | All groups above; installed by default |

Use `uv sync --locked --no-default-groups --group NAME` for one group, repeating
`--group` as needed. The complete non-browser test suite needs `test`, `release`
and `build`, not just `test`; [testing](testing.md#run-the-python-suite) gives the
exact command. A normal sync removes unselected packages, so restore with
`uv sync --locked` when finished.

For optional meshing:

```bash
uv sync --locked --extra pyg4ometry
uv run --no-sync pytest --fail-on-skip tests/test_pyg4ometry_backend.py tests/test_solid_orientation.py
```

The extra asks for the oldest pyg4ometry version that passes these tests. CI runs
them only with the locked version. If the backend needs something newer, raise the
bound in `pyproject.toml`, then run `uv lock`.

Wheel availability depends on platform and release; a universal lock is not a
promise that a native wheel exists everywhere. The dedicated optional-backend CI
job runs on Ubuntu, separately from base-package testing.

## Documentation screenshots

If a change alters what the pictures in the README and the user guide show, take them
again; see [docs/scripts](scripts/README.md).

## Documentation site

The files in `docs/` are also the pages of a [Sphinx](https://www.sphinx-doc.org/)
site, which Read the Docs builds as `.readthedocs.yaml` says. Build it and open
`docs/_build/html/index.html`:

```bash
uv sync --locked
uv run --no-sync python -m sphinx -n -W --keep-going -b html docs docs/_build/html
```

Warnings are errors, also in CI: a link to a missing file or heading fails. Write
links as for GitHub, in the form `[text](path)`; `docs/conf.py` adapts those to files
outside the site. Copy the form of an existing `<picture>` for a new one. Add a new
page to `docs/index.md` and to `docs/README.md`, the index on GitHub. The README links
to `https://gdml-inspector.readthedocs.io/page/<name>.html`, which leads to the default
version of the site.

## Updating dependencies

```bash
uv lock --check
uv lock --upgrade-package pytest
uv sync --locked
```

Use `uv lock --upgrade` instead for an intentional broad update. Review the diff
and commit `pyproject.toml` with `uv.lock` whenever metadata changes. Use public
package sources; do not commit credentials, private mirrors or local paths.

Coordinate these pins when changing tools:

- Explicit tool versions in `pyproject.toml` and the lockfile.
- Setuptools/wheel in both the build group and build constraints.
- uv in the workflows, `.readthedocs.yaml` and documented installation.
  `tool.uv.required-version` is only the minimum: Dependabot uses its own, newer uv.
  Raise it when the lockfile or the configuration needs a newer version.
- Python in `.python-version`, the CI matrix and development instructions.

Run checks appropriate to the affected tooling. Build with `--no-isolation` inside
the locked environment so build dependencies come from that environment.
Dependabot groups weekly development-tool and Actions updates, with pyg4ometry
separate, once a new version is a week old. Actions are pinned to a commit with the
version in a comment; Dependabot updates both. It does not replace coordinated pin
updates or review, and no auto-merge or release publication is configured for
those PRs.

Package version changes follow [releasing](releasing.md); do not manually change
the version outside that process. The [changelog](../CHANGELOG.md) owns versioning
and public API compatibility policy.

## Formatting and hooks

Ruff configuration lives in `pyproject.toml`. To apply its safe fixes and format:

```bash
uv run --no-sync python -m ruff check --fix .
uv run --no-sync python -m ruff format .
```

Optional local hooks use the same locked tools:

```bash
uv run --no-sync pre-commit install
uv run --no-sync pre-commit run --all-files
```

Hooks run offline without syncing or installing an independent environment. uv
must be on PATH. If a hook changes files, review and stage them before retrying.
If tooling is missing, repair the environment with a sync outside the hook.
`uv run --no-sync pre-commit uninstall` removes the local hook. Generated exports,
builds and distributions are excluded. CI checks rather than rewriting files.

## Development with pip

pip installations resolve public metadata independently of `uv.lock`. For a
non-locked development environment with dependency-group support:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade 'pip>=25.1'
python -m pip install -e . --group dev
python -m playwright install chromium
python -m pytest
python -m ruff check .
python -m ruff format --check .
python -m mypy
python -m build --no-isolation
```

Use the PowerShell activation command on Windows. The local pre-commit hooks
require uv; pip-only contributors can run checks manually. End users install the
package without development groups, or use `.[pyg4ometry]` for optional meshing.

## Documentation changes

Usage belongs in the [user guide](user-guide.md), fidelity caveats in
[limitations](limitations.md), internal contracts in [architecture](architecture.md)
and [export formats](export-formats.md), and measurements in
[benchmarks](benchmarks.md). Historical results retain their original scope; they are
not current performance or conformance guarantees.
The top-level `README.md` is also the package's page on PyPI, so it needs full URLs
for links and images; a test checks this.
Keep current behaviour separate from planned work and dated measurements. Update
links when moving sections, check example commands against the CLI/API, and retain
fidelity caveats when shortening prose. GitHub issues own feature proposals;
avoid copying their bodies into a second maintained roadmap.
