#!/usr/bin/env python3
"""Validate that HEAD is a well-formed release commit. Read-only.

Usage:
  uv run --no-sync python scripts/check_release.py              # before the push
  uv run --no-sync python scripts/check_release.py --published  # after the push

Checks that the version increased and is CalVer (YYYY.M.PATCH), the tag
matches pyproject.toml and uv.lock, HEAD is exactly the "Release: {version}"
commit and changes nothing but the version in pyproject.toml and uv.lock, the
tag is annotated and points at HEAD, the working tree is clean, and uv.lock
agrees with pyproject.toml. The commit before the release must be on
origin/main as last fetched; with --published, the release commit too.
Reports every problem found, not just the first.

CI never runs on a release commit that the Release workflow pushed. Because
only the version differs, the CI result of the commit before it (HEAD~1)
counts for the release; scripts/check_ci.py checks that one.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib as _toml
else:
    import tomli as _toml

ROOT = Path(__file__).resolve().parents[1]
TAG_PATTERN = re.compile(r"v[1-9][0-9]{3}\.(?:1[0-2]|[1-9])\.(?:0|[1-9][0-9]*)")


def git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def git_or_none(*args: str) -> str | None:
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def toml_at(ref: str, name: str) -> dict[str, Any] | None:
    text = git_or_none("show", f"{ref}:{name}")
    if text is None:
        return None
    try:
        return _toml.loads(text)
    except _toml.TOMLDecodeError:
        return None


def version_at(ref: str) -> str | None:
    data = toml_at(ref, "pyproject.toml") or {}
    version = data.get("project", {}).get("version")
    return version if isinstance(version, str) else None


def version_key(version: str) -> tuple[int, ...] | None:
    """For comparing versions; X.Y.Z.devN comes before X.Y.Z."""
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:\.dev(\d+))?", version)
    if match is None:
        return None
    *numbers, dev = match.groups()
    key = tuple(int(number) for number in numbers)
    return (*key, 1, 0) if dev is None else (*key, 0, int(dev))


def without_version(ref: str, name: str) -> dict[str, Any] | None:
    """What pyproject.toml or uv.lock says, except for this package's version."""
    data = toml_at(ref, name)
    if data is None:
        return None
    if name == "pyproject.toml":
        data.get("project", {}).pop("version", None)
    else:
        # Belongs to uv's file format: another version of uv can change it.
        data.pop("revision", None)
    for package in data.get("package", []):
        if package.get("name") == "gdml-inspector":
            package.pop("version", None)
    return data


def on_main(ref: str) -> bool:
    """Whether the commit is on origin/main; False if that is unknown."""
    return (
        git_or_none("merge-base", "--is-ancestor", ref, "refs/remotes/origin/main")
        is not None
    )


def locked_version() -> str | None:
    with (ROOT / "uv.lock").open("rb") as handle:
        data = _toml.load(handle)
    for package in data.get("package", []):
        if package.get("name") == "gdml-inspector":
            version = package.get("version")
            return version if isinstance(version, str) else None
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--published",
        action="store_true",
        help="the release has been pushed: HEAD itself must be on origin/main",
    )
    args = parser.parse_args(argv)
    problems: list[str] = []

    version = version_at("HEAD")
    if version is None:
        print(
            "check_release.py found problems:\n"
            "  - could not read pyproject.toml's version at HEAD",
            file=sys.stderr,
        )
        return 1

    previous = version_at("HEAD~1")
    if previous is None:
        problems.append("could not read pyproject.toml's version at HEAD~1")
    else:
        new_key, old_key = version_key(version), version_key(previous)
        if new_key is None or old_key is None or new_key <= old_key:
            problems.append(f"version {version} does not increase {previous}")

    tag = f"v{version}"
    if not TAG_PATTERN.fullmatch(tag):
        problems.append(f"{tag} is not a CalVer vYYYY.M.PATCH tag")

    locked = locked_version()
    if locked != version:
        problems.append(f"uv.lock records gdml-inspector {locked!r}, not {version!r}")

    if git("log", "-1", "--format=%s") != f"Release: {version}":
        problems.append(f'HEAD is not the release commit ("Release: {version}")')

    changed = set(git("diff", "--name-only", "HEAD~1", "HEAD").splitlines())
    if changed != {"pyproject.toml", "uv.lock"}:
        problems.append(
            f"release commit changes {sorted(changed)}, not exactly "
            "pyproject.toml and uv.lock"
        )
    for name in ("pyproject.toml", "uv.lock"):
        contents = without_version("HEAD", name)
        if contents is None or contents != without_version("HEAD~1", name):
            problems.append(f"release commit changes more than the version in {name}")

    if len(git("log", "-1", "--format=%P").split()) != 1:
        problems.append("release commit does not have exactly one parent")
    if not on_main("HEAD~1"):
        problems.append(
            "the commit before the release is not on origin/main "
            "(run `git fetch origin` if it was merged just now)"
        )
    if args.published and not on_main("HEAD"):
        problems.append("the release commit is not on origin/main")

    tag_type = git_or_none("cat-file", "-t", tag)
    if tag_type != "tag":
        problems.append(f"{tag} is not an annotated tag (or does not exist)")
    else:
        tag_commit = git_or_none("rev-parse", f"{tag}^{{commit}}")
        if tag_commit != git("rev-parse", "HEAD"):
            problems.append(f"{tag} does not point to HEAD")

    if git("status", "--porcelain"):
        problems.append("working tree is not clean")

    if subprocess.run(["uv", "lock", "--check"], cwd=ROOT).returncode != 0:
        problems.append("uv.lock does not match pyproject.toml")

    if problems:
        print("check_release.py found problems:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1

    print(f"HEAD is a valid release commit for {tag}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
