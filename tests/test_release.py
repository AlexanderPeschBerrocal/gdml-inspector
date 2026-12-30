"""scripts/release.py and scripts/check_release.py, exercised against a
disposable copy of this repository's current working tree (never the real
repo's own git history/remote) -- a fresh git history is built in tmp_path
so each test's commits/tags can never reach the real repo. Every rejection
case asserts the copy is left with zero trace: HEAD unchanged, clean
working tree, no stray tag."""

import datetime
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    not (REPO_ROOT / ".git").exists(),
    reason="the release scripts only run in a git checkout, not in an sdist",
)
_EXCLUDE = {
    ".git",
    "exports",
    "dist",
    "build",
    "__pycache__",
    ".pytest_cache",
    ".venv",
    ".ruff_cache",
    ".mypy_cache",
    # pytest-playwright deletes it when a parallel test worker starts.
    "test-results",
}


def _ignore(_directory: str, names: list[str]) -> list[str]:
    return [n for n in names if n in _EXCLUDE or n.endswith(".egg-info")]


def _env() -> dict[str, str]:
    """PATH explicitly prefixed with this project's own .venv and the
    local uv install, so git/bump-my-version/uv resolve the same way
    regardless of how pytest itself was invoked."""
    env = dict(os.environ)
    search_path = [
        str(REPO_ROOT / ".venv" / "bin"),
        str(Path.home() / ".local" / "bin"),
        env.get("PATH", ""),
    ]
    env["PATH"] = os.pathsep.join(search_path)
    return env


def this_month() -> str:
    today = datetime.date.today()
    return f"{today.year}.{today.month}"


def next_version(repo: Path) -> str:
    result = subprocess.run(
        [sys.executable, str(repo / "scripts" / "release.py"), "--next"],
        cwd=repo,
        env=_env(),
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def add_changelog_section(repo: Path, version: str) -> None:
    changelog = repo / "CHANGELOG.md"
    text = changelog.read_text(encoding="utf-8")
    marker = "## [Unreleased]\n"
    assert marker in text, "CHANGELOG.md has no Unreleased section; update this test"
    section = f"{marker}\n## [{version}] - {datetime.date.today()}\n\n- Test.\n"
    changelog.write_text(text.replace(marker, section, 1), encoding="utf-8")


def commit_all(repo: Path, message: str) -> None:
    for args in (("git", "add", "-A"), ("git", "commit", "-q", "-m", message)):
        subprocess.run(args, cwd=repo, env=_env(), check=True, capture_output=True)


@pytest.fixture
def bare_release_repo(tmp_path) -> Path:
    """A copy of the working tree as a fresh repo, as if the last release was
    0.3.0 and the CHANGELOG had no section for the next version. The tests must
    not depend on what this repository itself has released this month."""
    if shutil.which("bump-my-version", path=_env()["PATH"]) is None:
        pytest.fail(
            "bump-my-version is not installed: run `uv sync --locked` (it is in "
            "the release group, which the default dev group includes)"
        )
    repo = tmp_path / "repo"
    shutil.copytree(REPO_ROOT, repo, ignore=_ignore)
    current = project_version(repo)
    for name, before in (
        ("pyproject.toml", ""),
        ("uv.lock", 'name = "gdml-inspector"\n'),
    ):
        text = (repo / name).read_text(encoding="utf-8")
        old = f'{before}version = "{current}"\n'
        assert text.count(old) == 1, f"{name}: version not found; update this fixture"
        text = text.replace(old, f'{before}version = "0.3.0"\n')
        (repo / name).write_text(text, encoding="utf-8")
    (repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [Unreleased]\n", encoding="utf-8"
    )

    def run(*args: str) -> None:
        subprocess.run(args, cwd=repo, env=_env(), check=True, capture_output=True)

    run("git", "init", "-q", "-b", "main")
    run("git", "config", "user.email", "test@example.invalid")
    run("git", "config", "user.name", "Test")
    run("git", "add", "-A")
    run("git", "commit", "-q", "-m", "Initial commit for release testing")
    return repo


@pytest.fixture
def release_repo(bare_release_repo) -> Path:
    """bare_release_repo with the next version's CHANGELOG section committed."""
    add_changelog_section(bare_release_repo, next_version(bare_release_repo))
    commit_all(bare_release_repo, "Changelog for the next release")
    return bare_release_repo


def release(
    repo: Path, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(repo / "scripts" / "release.py"), *args],
        cwd=repo,
        env=env or _env(),
        capture_output=True,
        text=True,
    )


def check_release(repo: Path) -> subprocess.CompletedProcess:
    # As after a fetch from a remote where all but the last commit is merged.
    subprocess.run(
        ["git", "update-ref", "refs/remotes/origin/main", "HEAD~1"],
        cwd=repo,
        env=_env(),
        check=True,
    )
    return subprocess.run(
        [sys.executable, str(repo / "scripts" / "check_release.py")],
        cwd=repo,
        env=_env(),
        capture_output=True,
        text=True,
    )


def head(repo: Path) -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True
    ).stdout.strip()


def is_clean(repo: Path) -> bool:
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True
    ).stdout
    return status == ""


def tags(repo: Path) -> list[str]:
    return subprocess.run(
        ["git", "tag", "-l"], cwd=repo, capture_output=True, text=True
    ).stdout.split()


def test_release_then_check_release_succeeds(release_repo):
    result = release(release_repo)
    assert result.returncode == 0, result.stderr

    check = check_release(release_repo)
    assert check.returncode == 0, check.stderr
    assert "valid release commit" in check.stdout

    assert (
        subprocess.run(
            ["git", "log", "-1", "--format=%s"],
            cwd=release_repo,
            capture_output=True,
            text=True,
        )
        .stdout.strip()
        .startswith("Release: ")
    )
    assert tags(release_repo)[-1].startswith("v")


def test_release_rejects_a_dirty_working_tree(release_repo):
    (release_repo / "README.md").write_text("dirty\n", encoding="utf-8")
    start = head(release_repo)

    result = release(release_repo)

    assert result.returncode != 0
    assert "working tree is not clean" in result.stderr
    assert head(release_repo) == start
    assert tags(release_repo) == []


def test_release_rejects_a_non_main_branch(release_repo):
    subprocess.run(
        ["git", "checkout", "-q", "-b", "not-main"],
        cwd=release_repo,
        env=_env(),
        check=True,
    )
    start = head(release_repo)

    result = release(release_repo)

    assert result.returncode != 0
    assert "must be run from main" in result.stderr
    assert head(release_repo) == start
    assert is_clean(release_repo)
    assert tags(release_repo) == []


def test_release_rejects_an_existing_tag_with_zero_trace(release_repo):
    first = release(release_repo)
    assert first.returncode == 0, first.stderr
    prepared_tag = tags(release_repo)[-1]

    # Simulate a previously prepared release whose commit was discarded
    # (e.g. after review) but whose tag was left dangling.
    subprocess.run(
        ["git", "reset", "--hard", "HEAD~1"], cwd=release_repo, env=_env(), check=True
    )
    start = head(release_repo)

    second = release(release_repo)

    assert second.returncode != 0
    assert f"tag {prepared_tag} already exists" in second.stderr
    assert head(release_repo) == start
    assert is_clean(release_repo)
    assert tags(release_repo) == [prepared_tag]


def test_check_release_detects_a_tampered_committed_version(release_repo):
    prepared = release(release_repo)
    assert prepared.returncode == 0, prepared.stderr
    prepared_tag = tags(release_repo)[-1]
    prepared_version = prepared_tag.removeprefix("v")

    # Tamper with the *committed* release: bump pyproject.toml's version
    # without touching uv.lock or the tag, breaking every cross-check.
    pyproject = release_repo / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    tampered = text.replace(f'version = "{prepared_version}"', 'version = "9.9.9"', 1)
    assert tampered != text, "fixture's version literal didn't match; update this test"
    pyproject.write_text(tampered, encoding="utf-8")
    subprocess.run(
        ["git", "commit", "-q", "-a", "--amend", "--no-edit"],
        cwd=release_repo,
        env=_env(),
        check=True,
    )

    result = check_release(release_repo)

    assert result.returncode != 0
    assert "uv.lock records gdml-inspector" in result.stderr
    assert "is not an annotated tag" in result.stderr


def project_version(repo: Path) -> str:
    text = (repo / "pyproject.toml").read_text(encoding="utf-8")
    line = next(line for line in text.splitlines() if line.startswith("version = "))
    return line.split('"')[1]


def test_next_prints_this_months_first_version_and_changes_nothing(
    bare_release_repo,
):
    start = head(bare_release_repo)

    assert next_version(bare_release_repo) == f"{this_month()}.0"
    assert head(bare_release_repo) == start
    assert is_clean(bare_release_repo)


def test_releases_are_calver_and_count_up_within_a_month(release_repo):
    first = release(release_repo)
    assert first.returncode == 0, first.stderr
    assert project_version(release_repo) == f"{this_month()}.0"
    assert tags(release_repo) == [f"v{this_month()}.0"]

    add_changelog_section(release_repo, f"{this_month()}.1")
    commit_all(release_repo, "Changelog for the second release")
    second = release(release_repo)
    assert second.returncode == 0, second.stderr
    assert project_version(release_repo) == f"{this_month()}.1"

    check = check_release(release_repo)
    assert check.returncode == 0, check.stderr


def test_a_new_month_restarts_the_counter(bare_release_repo):
    pyproject = bare_release_repo / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    old = f'version = "{project_version(bare_release_repo)}"'
    pyproject.write_text(text.replace(old, 'version = "2020.3.7"', 1), "utf-8")
    add_changelog_section(bare_release_repo, f"{this_month()}.0")
    commit_all(bare_release_repo, "Pretend the last release was 2020.3.7")

    result = release(bare_release_repo)

    assert result.returncode == 0, result.stderr
    assert project_version(bare_release_repo) == f"{this_month()}.0"


def test_release_rejects_a_missing_changelog_section_with_zero_trace(
    bare_release_repo,
):
    start = head(bare_release_repo)

    result = release(bare_release_repo)

    assert result.returncode != 0
    assert f"CHANGELOG.md has no '## [{this_month()}.0]' section" in result.stderr
    assert head(bare_release_repo) == start
    assert is_clean(bare_release_repo)
    assert tags(bare_release_repo) == []


def env_with_failing(folder: Path, tool: str, when: str) -> dict[str, str]:
    """_env(), but `tool` fails if its first argument is `when`. A failing
    `uv lock` has already changed uv.lock."""
    env = _env()
    real = shutil.which(tool, path=env["PATH"])
    assert real is not None
    folder.mkdir()
    fake = folder / tool
    fake.write_text(
        "#!/bin/sh\n"
        f'if [ "$1" = {when} ]; then\n'
        '  [ "$1" = lock ] && echo "# half-written" >> uv.lock\n'
        '  echo "the reason" >&2\n'
        "  exit 2\n"
        "fi\n"
        f'exec "{real}" "$@"\n',
        encoding="utf-8",
    )
    fake.chmod(0o755)
    env["PATH"] = os.pathsep.join([str(folder), env["PATH"]])
    return env


@pytest.mark.parametrize(
    ("tool", "when"),
    [
        ("bump-my-version", "show"),
        ("bump-my-version", "bump"),
        ("uv", "lock"),
        ("git", "add"),
        ("git", "commit"),
        ("git", "tag"),
    ],
)
def test_a_failed_step_says_why_and_is_undone(release_repo, tmp_path, tool, when):
    start = head(release_repo)

    result = release(release_repo, env=env_with_failing(tmp_path / "bin", tool, when))

    assert result.returncode == 1
    assert f"release.py: error: `{tool} {when}" in result.stderr
    assert "failed with exit code 2: the reason" in result.stderr
    assert "Traceback" not in result.stderr
    assert head(release_repo) == start
    assert is_clean(release_repo)
    assert tags(release_repo) == []

    # Nothing is left behind that stops the next attempt.
    again = release(release_repo)
    assert again.returncode == 0, again.stderr


def test_next_says_why_it_failed(bare_release_repo, tmp_path):
    env = env_with_failing(tmp_path / "bin", "bump-my-version", "show")

    result = release(bare_release_repo, "--next", env=env)

    assert result.returncode == 1
    assert result.stdout == ""
    assert "failed with exit code 2: the reason" in result.stderr
    assert "Traceback" not in result.stderr


def test_a_missing_tool_is_named(bare_release_repo, tmp_path):
    env = _env()
    env["PATH"] = str(tmp_path)

    result = release(bare_release_repo, "--next", env=env)

    assert result.returncode == 1
    assert "cannot run `bump-my-version show" in result.stderr
    assert "Traceback" not in result.stderr


def test_workflows_started_by_others_can_be_started():
    folder = REPO_ROOT / ".github" / "workflows"
    started = {
        name
        for path in folder.glob("*.yml")
        for name in re.findall(r"gh workflow run (\S+)", path.read_text("utf-8"))
    }
    assert "publish-release.yml" in started
    for name in started:
        # The trigger itself, indented under "on:", not a mention in a comment.
        text = (folder / name).read_text("utf-8")
        assert re.search(r"^  workflow_dispatch:", text, re.MULTILINE), name
