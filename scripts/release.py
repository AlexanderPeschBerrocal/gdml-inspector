#!/usr/bin/env python3
"""Prepare a release and the development version after it. Never pushes.

Usage:
  uv run --no-sync python scripts/release.py --next   # print the next version
  uv run --no-sync python scripts/release.py          # prepare the release
  uv run --no-sync python scripts/release.py --dev    # then: development version

Versions are CalVer, YYYY.M.PATCH: the year and month of the release, then
a counter that restarts at 0 each month (2026.12.0, 2026.12.1, 2027.1.0).
The script checks the branch and working tree, checks that CHANGELOG.md
already has a section for the new version, bumps pyproject.toml's version
via bump-my-version, regenerates uv.lock, and commits exactly those two
files as "Release: {version}" with an annotated "v{version}" tag. If a step
fails, it prints why and undoes the steps before it.

Between releases, main has a development version: the last release with the
counter increased by one and ".dev0", e.g. 2026.12.1.dev0 after 2026.12.0.
It sorts after that release and before every later one. Review the release
and run check_release.py, then set the development version with --dev, which
makes a second commit, and push both; see docs/releasing.md.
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
DEV_PATTERN = re.compile(r"([0-9]+\.[0-9]+)\.([1-9][0-9]*)\.dev0")


class StepFailed(Exception):
    """A command the release needs did not work; the message says why."""


def run(*args: str) -> str:
    """The command's output, or StepFailed with what it printed."""
    command = " ".join(args)
    try:
        result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
    except OSError as error:
        raise StepFailed(f"cannot run `{command}`: {error}") from error
    if result.returncode != 0:
        reason = result.stderr.strip() or result.stdout.strip() or "no output"
        raise StepFailed(
            f"`{command}` failed with exit code {result.returncode}: {reason}"
        )
    return result.stdout.strip()


def git(*args: str) -> str:
    return run("git", *args)


def git_or_none(*args: str) -> str | None:
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def project_version() -> str:
    with (ROOT / "pyproject.toml").open("rb") as handle:
        version = _toml.load(handle)["project"]["version"]
    if not isinstance(version, str):
        raise TypeError(
            f"pyproject.toml's project.version is not a string: {version!r}"
        )
    return version


def last_release(version: str) -> str:
    """The release that a development version follows; a release is itself."""
    dev = DEV_PATTERN.fullmatch(version)
    return f"{dev[1]}.{int(dev[2]) - 1}" if dev else version


def next_version(released: str) -> str:
    """The version of a release made now, if the last one was `released`."""
    return run(
        *("bump-my-version", "show", "--current-version", released),
        *("--increment", "patch", "new_version"),
    )


def development_version(released: str) -> str:
    month, _, patch = released.rpartition(".")
    return f"{month}.{int(patch) + 1}.dev0"


def commit_version(version: str, message: str) -> None:
    """Commit the version in pyproject.toml and uv.lock, and nothing else."""
    run("bump-my-version", "replace", "--new-version", version)
    if project_version() != version:
        raise StepFailed(
            f"bump-my-version wrote {project_version()}, not the expected {version}"
        )
    run("uv", "lock")
    git("add", "pyproject.toml", "uv.lock")
    git("commit", "-m", message)


def undo(start: str) -> None:
    """Put the branch and the two release files back to the commit `start`."""
    git("reset", "--quiet", "--soft", start)
    git("checkout", "--quiet", start, "--", "pyproject.toml", "uv.lock")


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def changelog_has_section(version: str) -> bool:
    heading = f"## [{version}]"
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    return any(line.startswith(heading) for line in text.splitlines())


def start_development(parser: argparse.ArgumentParser) -> int:
    released = project_version()
    if not CALVER_PATTERN.fullmatch(released):
        parser.error(f"--dev needs a released version, not {released}")
    if git("status", "--porcelain"):
        parser.error("working tree is not clean")
    version = development_version(released)
    start = git("rev-parse", "HEAD")
    try:
        commit_version(version, f"Start development after {released}: {version}")
    except BaseException:  # also Ctrl+C
        undo(start)
        raise
    print(f"Set the development version {version}.")
    return 0


def prepare(argv: list[str] | None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--next",
        action="store_true",
        help="print the version a release made now would get, and change nothing",
    )
    mode.add_argument(
        "--dev",
        action="store_true",
        help="commit the development version that follows the release",
    )
    args = parser.parse_args(argv)
    if args.dev:
        return start_development(parser)

    old_version = last_release(project_version())
    predicted = next_version(old_version)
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

    start = git("rev-parse", "HEAD")
    try:
        commit_version(predicted, f"Release: {predicted}")
        git("tag", "-a", tag, "-m", f"gdml-inspector {predicted}")
    except BaseException:  # also Ctrl+C
        # The checks above made sure that the tag did not exist before.
        git_or_none("tag", "-d", tag)
        undo(start)
        raise

    print(f"Prepared release {predicted} locally. Review it, then run:")
    print("  uv run --no-sync python scripts/check_release.py")
    print("  uv run --no-sync python scripts/release.py --dev")
    print(f"  git push --atomic origin HEAD:refs/heads/main refs/tags/{tag}")
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return prepare(argv)
    except StepFailed as error:
        print(f"release.py: error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
