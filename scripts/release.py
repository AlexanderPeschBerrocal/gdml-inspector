#!/usr/bin/env python3
"""Prepare a release commit and annotated tag locally. Never pushes.

Usage:
  uv run --no-sync python scripts/release.py --next   # print the next version
  uv run --no-sync python scripts/release.py          # prepare the release

Versions are CalVer, YYYY.M.PATCH: the year and month of the release, then
a counter that restarts at 0 each month (2026.12.0, 2026.12.1, 2027.1.0).
The script checks the branch and working tree, checks that CHANGELOG.md
already has a section for the new version, bumps pyproject.toml's version
via bump-my-version, regenerates uv.lock, and commits exactly those two
files as "Release: {version}" with an annotated "v{version}" tag. Review
the result (and run check_release.py) before pushing; see
docs/releasing.md for the full process.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib as _toml
else:
    import tomli as _toml

ROOT = Path(__file__).resolve().parents[1]
CALVER_PATTERN = re.compile(r"[1-9][0-9]{3}\.(?:1[0-2]|[1-9])\.(?:0|[1-9][0-9]*)")


def git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def git_or_none(*args: str) -> str | None:
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def run(*args: str) -> None:
    subprocess.run(args, cwd=ROOT, check=True)


def project_version() -> str:
    with (ROOT / "pyproject.toml").open("rb") as handle:
        version = _toml.load(handle)["project"]["version"]
    if not isinstance(version, str):
        raise TypeError(
            f"pyproject.toml's project.version is not a string: {version!r}"
        )
    return version


def next_version() -> str:
    """The version bump-my-version would write now, without writing it."""
    result = subprocess.run(
        ["bump-my-version", "show", "--increment", "patch", "new_version"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def changelog_has_section(version: str) -> bool:
    heading = f"## [{version}]"
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    return any(line.startswith(heading) for line in text.splitlines())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--next",
        action="store_true",
        help="print the version a release made now would get, and change nothing",
    )
    args = parser.parse_args(argv)

    old_version = project_version()
    predicted = next_version()
    if args.next:
        print(predicted)
        return 0

    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    if branch != "main":
        parser.error(f"must be run from main, not {branch!r}")
    if git("status", "--porcelain"):
        parser.error("working tree is not clean")
    if not CALVER_PATTERN.fullmatch(predicted):
        parser.error(f"next version {predicted!r} is not CalVer YYYY.M.PATCH")
    if version_key(predicted) <= version_key(old_version):
        parser.error(f"next version {predicted} does not increase {old_version}")
    if not changelog_has_section(predicted):
        parser.error(
            f"CHANGELOG.md has no '## [{predicted}]' section -- add it (through "
            "a reviewed PR) before preparing the release"
        )
    tag = f"v{predicted}"
    if git_or_none("rev-parse", "--verify", "--quiet", tag) is not None:
        parser.error(
            f"tag {tag} already exists -- delete it first if this release was "
            "already prepared, or check why this version is already used"
        )

    run("bump-my-version", "bump", "patch")
    new_version = project_version()

    # Everything from here on must leave a clean working tree (no commit, no
    # tag) on any failure: bump-my-version already wrote pyproject.toml.
    if new_version != predicted:
        # Only possible if the month changed between the two calls.
        git("checkout", "--", "pyproject.toml")
        parser.error(
            f"bump-my-version wrote {new_version}, not the expected {predicted}; "
            "run the script again"
        )

    run("uv", "lock")
    git("add", "pyproject.toml", "uv.lock")
    git("commit", "-m", f"Release: {new_version}")
    git("tag", "-a", tag, "-m", f"gdml-inspector {new_version}")

    print(f"Prepared release {new_version} locally. Review it, then run:")
    print(f"  git push --atomic origin HEAD:refs/heads/main refs/tags/{tag}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
