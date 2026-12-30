"""check_release.py: the release is on main and contains only tested code."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

from .test_release import (
    REPO_ROOT,
    _env,
    bare_release_repo,  # noqa: F401 (needed by release_repo)
    commit_all,
    project_version,
    release,
    release_repo,  # noqa: F401
    tags,
)

pytestmark = pytest.mark.skipif(
    not (REPO_ROOT / ".git").exists(),
    reason="the release scripts only run in a git checkout, not in an sdist",
)


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, env=_env(), check=True, capture_output=True, text=True
    ).stdout.strip()


def set_main(repo: Path, commit: str) -> None:
    """Pretend that main on GitHub ended at this commit at the last fetch."""
    git(repo, "update-ref", "refs/remotes/origin/main", commit)


def check(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(repo / "scripts" / "check_release.py"), *args],
        cwd=repo,
        env=_env(),
        capture_output=True,
        text=True,
    )


@pytest.fixture
def prepared(release_repo):  # noqa: F811
    result = release(release_repo)
    assert result.returncode == 0, result.stderr
    return release_repo


def amend(repo: Path, *args: str) -> None:
    """Change the release commit and move its tag along."""
    git(repo, "commit", "-q", "-a", "--amend", "--no-edit", *args)
    tag = tags(repo)[-1]
    git(repo, "tag", "-f", "-a", tag, "-m", "moved")


def test_before_the_push_only_the_commit_before_must_be_on_main(prepared):
    set_main(prepared, "HEAD~1")
    assert check(prepared).returncode == 0

    result = check(prepared, "--published")
    assert result.returncode == 1
    assert "the release commit is not on origin/main" in result.stderr


def test_a_published_release_may_be_followed_by_other_commits(prepared):
    released = git(prepared, "rev-parse", "HEAD")
    commit_all_text(prepared, "Later work")
    set_main(prepared, "HEAD")
    git(prepared, "checkout", "-q", released)

    result = check(prepared, "--published")
    assert result.returncode == 0, result.stderr


def commit_all_text(repo: Path, text: str) -> None:
    (repo / "later.txt").write_text(text, encoding="utf-8")
    commit_all(repo, text)


def test_a_commit_that_was_never_merged_is_refused(prepared):
    set_main(prepared, "HEAD~2")
    result = check(prepared)
    assert result.returncode == 1
    assert "the commit before the release is not on origin/main" in result.stderr


def test_an_unknown_main_is_refused(prepared):
    result = check(prepared)
    assert result.returncode == 1
    assert "not on origin/main" in result.stderr


@pytest.mark.parametrize(
    ("name", "old", "new"),
    [
        ("pyproject.toml", "dependencies = []", 'dependencies = ["tomli"]'),
        ("uv.lock", 'name = "pytest"\nversion = "', 'name = "pytest"\nversion = "1'),
    ],
)
def test_a_release_that_changes_more_than_the_version_is_refused(
    prepared, name, old, new
):
    set_main(prepared, "HEAD~1")
    text = (prepared / name).read_text(encoding="utf-8")
    assert old in text, "update this test"
    (prepared / name).write_text(text.replace(old, new, 1), encoding="utf-8")
    amend(prepared)

    result = check(prepared)
    assert result.returncode == 1
    assert f"changes more than the version in {name}" in result.stderr


def test_another_revision_of_the_lock_format_is_accepted(prepared):
    """A newer uv may have written the lock file before the release."""
    set_main(prepared, "HEAD~1")
    lock = prepared / "uv.lock"
    text = lock.read_text(encoding="utf-8")
    changed = re.sub(r"(?m)^revision = \d+$", "revision = 0", text, count=1)
    assert changed != text, "update this test"
    lock.write_text(changed, encoding="utf-8")
    amend(prepared)

    result = check(prepared)
    assert "changes more than the version" not in result.stderr


def test_a_merge_commit_is_refused(prepared):
    # A side branch that a comparison with the first parent does not show.
    tree = git(prepared, "rev-parse", "HEAD^{tree}")
    first = git(prepared, "rev-parse", "HEAD~1")
    side = git(prepared, "commit-tree", f"{first}^{{tree}}", "-m", "side")
    message = f"Release: {project_version(prepared)}"
    merge = git(prepared, "commit-tree", tree, "-p", first, "-p", side, "-m", message)
    git(prepared, "reset", "-q", "--hard", merge)
    amend(prepared)
    set_main(prepared, "HEAD")

    result = check(prepared, "--published")
    assert result.returncode == 1
    assert "does not have exactly one parent" in result.stderr


@pytest.mark.parametrize(
    ("before", "ok"), [("{}.dev0", True), ("9999.1.0.dev0", False), ("odd", False)]
)
def test_a_development_version_comes_before_its_release(prepared, before, ok):
    """Main may carry X.Y.Z.devN between releases."""
    version = project_version(prepared)
    before = before.format(version)
    release_tree = git(prepared, "rev-parse", "HEAD^{tree}")
    git(prepared, "reset", "-q", "--hard", "HEAD~1")
    old = project_version(prepared)
    for name in ("pyproject.toml", "uv.lock"):
        text = (prepared / name).read_text(encoding="utf-8")
        head, _, tail = text.partition('name = "gdml-inspector"\n')
        tail = tail.replace(f'version = "{old}"', f'version = "{before}"', 1)
        (prepared / name).write_text(
            f'{head}name = "gdml-inspector"\n{tail}', encoding="utf-8"
        )
    commit_all(prepared, "Development version")
    set_main(prepared, "HEAD")
    commit = git(
        prepared,
        *("commit-tree", release_tree, "-p", "HEAD", "-m", f"Release: {version}"),
    )
    git(prepared, "reset", "-q", "--hard", commit)
    git(prepared, "tag", "-f", "-a", f"v{version}", "-m", "moved")

    result = check(prepared)
    assert (result.returncode == 0) is ok, result.stderr
    assert "Traceback" not in result.stderr
