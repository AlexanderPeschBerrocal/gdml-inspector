# Releasing

[Documentation index](README.md) · [Contribution workflow](contributing.md#branches-and-review)

## Version scheme

Releases use calendar versioning (CalVer), `YYYY.M.PATCH`:

- `YYYY.M` is the year and month the release is made, with the month not
  zero-padded (`2027.1.0`, not `2027.01.0`), so the tag, the wheel and
  PEP 440 all spell the version the same way.
- `PATCH` counts releases within that month, starting at 0: `2026.12.0`,
  `2026.12.1`, then `2027.1.0`.
- Tags are `v` plus the version, e.g. `v2026.12.0`.
- Between releases, `main` has a development version: the last release with
  `PATCH` increased by one and `.dev0`, e.g. `2026.12.1.dev0` after `2026.12.0`.
  Exports made from a checkout record it, so they are not taken for exports of the
  release. It sorts after that release and before every later one, and does not say
  what the next release is called: that can be `2026.12.1` or `2027.1.0`. All
  commits between two releases have the same development version.

The version says when a release was made, not how compatible it is. Breaking
changes are announced in `CHANGELOG.md` instead (see its
"Versioning policy"). The last SemVer release was 0.3.0; the first CalVer
release follows it directly.

`pyproject.toml`'s `version` field is the one authoritative value;
`gdml_inspector.__version__` is always derived from the installed
distribution, never a second hand-maintained literal. The version is only
ever changed by `scripts/release.py`, never by hand.

## Tooling

`scripts/release.py` uses [bump-my-version](https://github.com/callowayproject/bump-my-version),
configured under `[tool.bumpversion]` in `pyproject.toml`. It is in the
`release` dependency group, which the default `dev` group includes, so a
plain `uv sync --locked` installs it. To see which version a release would get now:

```bash
uv run --no-sync python scripts/release.py --next   # e.g. 2026.12.1
```

`release.py` bumps the `patch` part of the last release. That moves `YYYY.M` to
the current month and restarts the counter when the month has changed. Do not run
`bump-my-version bump` yourself: from a development version it would skip a number.

## Preparing a release

1. **Find the next version** with `release.py --next` and **add a
   `## [YYYY.M.PATCH] - YYYY-MM-DD` section to `CHANGELOG.md`**, moving the
   `Unreleased` entries into it. The section becomes the text of the GitHub
   Release, so use full URLs in links and leave out fixes for bugs that no
   release had. Merge it into `main` through the normal
   reviewed PR workflow. The release commit itself is restricted to
   `pyproject.toml` and `uv.lock`, so the section must already be on `main`;
   `release.py` refuses to run without it. If the month changes before the
   release is made, the version changes too: rename the section in a
   follow-up PR.
2. From an up-to-date, clean `main` checkout with `uv sync --locked`
   already run:
   ```bash
   uv run --no-sync python scripts/release.py
   uv run --no-sync python scripts/check_release.py
   uv run --no-sync python scripts/release.py --dev
   ```
   `release.py` bumps the version (via `bump-my-version`), regenerates
   `uv.lock`, and creates a commit ("Release: YYYY.M.PATCH") and an
   annotated tag ("vYYYY.M.PATCH") locally. **It never pushes.**
   `check_release.py` is a read-only second opinion confirming the result
   is well-formed; review `git show`/`git log` yourself too.
   `release.py --dev` then adds a second commit that sets the development version.
   Run it last, because `check_release.py` checks the newest commit.
3. Push, reviewed, with both commits and the tag landing together:
   ```bash
   git push --atomic origin HEAD:refs/heads/main refs/tags/vYYYY.M.PATCH
   ```

Alternatively, trigger the **Release** GitHub Actions workflow
(`workflow_dispatch`, no inputs) instead of steps 2-3 locally. It runs the
same three commands, then pushes the commits and the tag itself. It uses the
runner's clock (UTC), so a release started on the first or last day of a
month can land in a different month than a local run would; check
`--next` against the CHANGELOG section first.

## What happens after the tag is pushed

Pushing a `vYYYY.M.PATCH` tag yourself triggers the **Publish release**
workflow. The **Release** workflow starts it explicitly instead, because GitHub
does not trigger workflows for a tag pushed by another workflow. Publishing
independently re-validates the
release (a fresh checkout, not trusting whatever pushed the tag), builds
the wheel and sdist, runs the same install/CLI smoke checks as ordinary CI
against the built artifacts, and creates a GitHub Release with both files
attached — using the matching `CHANGELOG.md` section as the release notes,
with wrapped lines joined by `scripts/release_notes.py`
(falling back to GitHub's auto-generated notes, with a visible warning, if
no matching section exists).

Normal development CI (`ci.yml`, `mypy.yml`) never runs these scripts or
touches `gh release` — publication only ever happens via one of the two
routes above, both of which require a human to start the release workflow
or push a tag.

PyPI and container-registry publication are explicit future destinations,
not configured here; see issue #22 and the `Docker distribution` issue
(#23) for that follow-up work.

## If something goes wrong

- **`release.py` stops with an error**: the message contains the output of the
  command that failed, for example `uv lock` without a network connection. The
  script has undone its changes, so fix the cause and run it again.
- **`check_release.py` reports a problem locally**: fix the underlying
  issue (e.g. re-run with a clean tree, or on `main`) and start over —
  nothing has been pushed yet.
- **A test says "this is not the release ...: run scripts/release.py --dev"**: the
  release was pushed without the commit that sets the development version. Run that
  command on a branch and merge it as a normal pull request.
- **The tag was already pushed, but publication itself failed** (e.g. a
  transient build failure): rerun the existing **Publish release** workflow run in GitHub Actions,
  or find its run ID and rerun it with the GitHub CLI:

  ```bash
  gh run list --workflow publish-release.yml
  gh run rerun RUN_ID --failed
  ```

  Replace `RUN_ID` with the failed run for the intended tag. If there is no run
  to repeat, start one on the tag; the workflow refuses to run on a branch:

  ```bash
  gh workflow run publish-release.yml --ref vYYYY.M.PATCH
  ```

  Do not recreate or force-push the tag to retry publication.
- **A tag or release already exists for the version you're trying to
  prepare**: `release.py` refuses outright rather than overwriting
  anything; delete the stray local tag (`git tag -d vYYYY.M.PATCH`) if it was
  left over from an earlier, discarded attempt, or check whether that
  version was genuinely already released before trying again.
