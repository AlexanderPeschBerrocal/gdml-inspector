"""The shell steps of the release workflows that write to the repository, run
as they are in the workflow files, with a local remote and a fake `gh`."""

import os
import re
import subprocess
import textwrap
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
pytestmark = pytest.mark.skipif(
    not WORKFLOWS.exists(), reason="the workflows are not part of an sdist"
)
TAG = "v2026.12.1"


def shell_step(workflow: str, command: str) -> str:
    """The script of the one `run: |` step that contains the command."""
    text = (WORKFLOWS / workflow).read_text("utf-8")
    scripts = re.findall(r"^        run: \|\n((?:          .*\n|\n)+)", text, re.M)
    found = [script for script in scripts if command in script]
    assert len(found) == 1
    return textwrap.dedent(found[0])


def run_step(script: str, folder: Path, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", "--noprofile", "--norc", "-e", "-c", script],
        cwd=folder,
        env={**os.environ, **env},
        capture_output=True,
        text=True,
    )


def git(folder: Path, *args: str) -> str:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid")
    return subprocess.run(
        ["git", *identity, *args],
        cwd=folder,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


class Release:
    """A remote whose main ends at a tested commit, and a clone of it."""

    def __init__(self, folder: Path):
        self.remote = folder / "remote.git"
        self.clone = folder / "clone"
        self.temp = folder
        git(folder, "init", "-q", "--bare", "-b", "main", str(self.remote))
        git(folder, "init", "-q", "-b", "main", str(self.clone))
        git(self.clone, "remote", "add", "origin", str(self.remote))
        self.tested = self.commit("pyproject.toml", "uv.lock", "code.py")
        git(self.clone, "push", "-q", "origin", "main")
        self.before = self.refs()

    def commit(self, *names: str) -> str:
        """Change these files in a new commit on main."""
        for name in names:
            with (self.clone / name).open("a", encoding="utf-8") as file:
                file.write("changed\n")
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-q", "-m", f"Change {names}")
        return git(self.clone, "rev-parse", "HEAD")

    def version_commit(self) -> str:
        return self.commit("pyproject.toml", "uv.lock")

    def tag(self) -> None:
        git(self.clone, "tag", "-a", TAG, "-m", TAG)

    def refs(self) -> str:
        return git(self.remote, "for-each-ref")

    def push(self) -> subprocess.CompletedProcess:
        """What the `push` job does with the bundle from the `prepare` job."""
        bundle = str(self.temp / "release.bundle")
        refs = ("refs/heads/main", f"refs/tags/{TAG}", f"^{self.tested}")
        git(self.clone, "bundle", "create", bundle, *refs)
        job = self.temp / "job"
        if not job.exists():
            git(self.temp, "clone", "-q", str(self.remote), str(job))
        return run_step(
            shell_step("release.yml", "git push --atomic"),
            job,
            TAG=TAG,
            GITHUB_SHA=self.tested,
            RUNNER_TEMP=str(self.temp),
        )

    def assert_refused(self, reason: str) -> None:
        result = self.push()
        assert result.returncode != 0
        assert reason in result.stdout + result.stderr
        assert self.refs() == self.before


def test_a_release_run_is_a_dry_run_unless_publish_is_chosen():
    text = (WORKFLOWS / "release.yml").read_text("utf-8")
    assert "        options: [dry-run, publish]\n        default: dry-run\n" in text
    prepare, push = text.split("\n  prepare:\n")[1].split("\n  push:\n")
    assert "\n    if: inputs.mode == 'publish'\n" in push.split("    steps:\n")[0]
    # The dry run does everything that a release does before the push.
    assert not re.search(r"^ +(- )?if:", prepare, re.M)
    permissions = re.search(r"^    permissions:\n((?:      .*\n)+)", prepare, re.M)
    assert permissions is not None
    assert [line.split("#")[0].strip() for line in permissions[1].splitlines()] == [
        "contents: read",
        "actions: read",
    ]
    assert "\npermissions:\n  contents: read\njobs:\n" in text


def test_the_packages_are_built_from_the_release_commit():
    text = (WORKFLOWS / "release.yml").read_text("utf-8")
    assert "\n        run: uv run --no-sync python -m build --no-isolation\n" in text
    assert "continue-on-error" not in text


def test_all_workflows_verify_the_wheel_in_the_same_way():
    """Otherwise a fault can show up only after the tag has been pushed."""
    checks = []
    for name in ("ci.yml", "release.yml", "publish-release.yml"):
        script = shell_step(name, "uv venv /tmp/inspector-wheel")
        check = script.split("uv venv /tmp/inspector-wheel\n")[1]
        checks.append(re.sub(r"^#.*\n", "", check, flags=re.M))
    assert checks[0] == checks[1] == checks[2]
    for part in ("dist/*.whl", "uv pip check", "package.version ==", "--lazy"):
        assert part in checks[0]


@pytest.mark.parametrize(("version", "passes"), [("2026.12.1", True), ("9", False)])
def test_a_wheel_with_another_version_stops_the_release(tmp_path, version, passes):
    """With a fake `uv` that installs programs instead of the wheel."""
    wheel = tmp_path / "inspector-wheel"
    (wheel / "bin").mkdir(parents=True)
    (tmp_path / "bin").mkdir()
    for path, script in {
        tmp_path / "bin" / "uv": "exit 0",
        wheel / "bin" / "python": "cat > /dev/null",
        wheel / "bin" / "gdml-inspector": f"echo gdml-inspector {version}",
    }.items():
        path.write_text(f"#!/bin/sh\n{script}\n")
        path.chmod(0o755)
    script = shell_step("release.yml", "uv venv /tmp/inspector-wheel")
    result = run_step(
        re.sub(r"/tmp\b", str(tmp_path), script),
        tmp_path,
        TAG=TAG,
        GITHUB_WORKSPACE=str(tmp_path),
        PATH=f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
    )
    assert (result.returncode == 0) == passes, result.stdout + result.stderr


@pytest.mark.parametrize(
    ("mode", "title"),
    [
        ("dry-run", f"# {TAG} (dry run, nothing is pushed)"),
        ("publish", f"# {TAG} (prepared, see the push job for the result)"),
    ],
)
@pytest.mark.parametrize("notes", ["- A change.", ""])
def test_the_summary_shows_the_release_notes(tmp_path, mode, title, notes):
    uv = tmp_path / "bin" / "uv"
    uv.parent.mkdir()
    uv.write_text(f"#!/bin/sh\nprintf '%s' '{notes}'\n")
    uv.chmod(0o755)
    summary = tmp_path / "summary.md"
    result = run_step(
        shell_step("release.yml", "GITHUB_STEP_SUMMARY"),
        tmp_path,
        MODE=mode,
        TAG=TAG,
        RUNNER_TEMP=str(tmp_path),
        GITHUB_STEP_SUMMARY=str(summary),
        PATH=f"{uv.parent}{os.pathsep}{os.environ['PATH']}",
    )
    if notes:
        assert result.returncode == 0, result.stderr
        assert summary.read_text("utf-8") == f"{title}\n\n{notes}"
    else:
        assert result.returncode != 0
        assert "is empty" in result.stdout
        assert not summary.exists()


@pytest.fixture
def prepared(tmp_path) -> Release:
    return Release(tmp_path)


@pytest.mark.parametrize("development_version", [False, True])
def test_a_release_is_pushed_and_the_job_can_be_repeated(prepared, development_version):
    last = release = prepared.version_commit()
    prepared.tag()
    if development_version:
        last = prepared.version_commit()
    for _ in range(2):
        result = prepared.push()
        assert result.returncode == 0, result.stdout + result.stderr
        assert git(prepared.remote, "rev-parse", "main") == last
        assert git(prepared.remote, "rev-parse", f"{TAG}^{{commit}}") == release


def test_an_extra_commit_and_its_revert_are_refused(prepared):
    """All changes together look like those of a release."""
    prepared.commit("code.py")
    prepared.tag()
    git(prepared.clone, "revert", "--no-edit", "HEAD")
    prepared.version_commit()
    prepared.assert_refused("main would not end at")


def test_a_commit_before_the_release_is_refused(prepared):
    prepared.version_commit()
    prepared.version_commit()
    prepared.tag()
    prepared.assert_refused("is not on the commit directly after")


def test_two_commits_after_the_release_are_refused(prepared):
    prepared.version_commit()
    prepared.tag()
    prepared.version_commit()
    prepared.version_commit()
    prepared.assert_refused("main would not end at")


@pytest.mark.parametrize("position", ["release", "after"])
def test_a_commit_with_other_files_is_refused(prepared, position):
    if position == "after":
        prepared.version_commit()
        prepared.tag()
    prepared.commit("pyproject.toml", "uv.lock", "code.py")
    if position == "release":
        prepared.tag()
    prepared.assert_refused("changes 'code.py pyproject.toml uv.lock'")


def test_a_merge_after_the_release_is_refused(prepared):
    prepared.version_commit()
    prepared.tag()
    tree = git(prepared.clone, "rev-parse", "HEAD^{tree}")
    side = git(prepared.clone, "commit-tree", tree, "-m", "Unrelated")
    prepared.version_commit()
    tree = git(prepared.clone, "rev-parse", "HEAD^{tree}")
    parents = ("-p", f"{TAG}^{{commit}}", "-p", side)
    merge = git(prepared.clone, "commit-tree", tree, *parents, "-m", "Merge")
    git(prepared.clone, "reset", "-q", "--hard", merge)
    prepared.assert_refused("main would not end at")


def test_a_lightweight_tag_is_refused(prepared):
    prepared.version_commit()
    git(prepared.clone, "tag", TAG)
    prepared.assert_refused("is not an annotated tag")


def test_nothing_is_pushed_if_main_has_moved(prepared, tmp_path):
    prepared.version_commit()
    prepared.tag()
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(prepared.remote), str(other))
    git(other, "commit", "-q", "--allow-empty", "-m", "Merged meanwhile")
    git(other, "push", "-q", "origin", "main")
    prepared.before = prepared.refs()
    prepared.assert_refused("rejected")


BUILT = "a" * 40


@pytest.mark.parametrize(
    ("answer", "published"),
    [
        (f"echo {BUILT}", True),
        (f"echo {'b' * 40}", False),  # the tag was moved
        ("echo 'HTTP 422' >&2; exit 1", False),  # the tag was deleted
        ("true", False),
    ],
)
def test_a_release_is_only_created_on_the_commit_that_was_built(
    tmp_path, answer, published
):
    log = tmp_path / "log"
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "gh").write_text(
        "#!/bin/sh\n"
        f'if [ "$*" = "api repos/o/r/commits/refs/tags/{TAG} --jq .sha" ]; then\n'
        f"  {answer}\n"
        "else\n"
        f'  echo "$@" >> "{log}"\n'
        "fi\n",
        encoding="utf-8",
    )
    (tools / "gh").chmod(0o755)
    packages = tmp_path / "release"
    packages.mkdir()
    for name in ("p.whl", "p.tar.gz", "notes.md"):
        (packages / name).write_text("content", encoding="utf-8")

    result = run_step(
        shell_step("publish-release.yml", "gh release create"),
        tmp_path,
        PATH=os.pathsep.join([str(tools), os.environ["PATH"]]),
        GITHUB_REPOSITORY="o/r",
        GITHUB_REF_NAME=TAG,
        GITHUB_SHA=BUILT,
    )

    assert (result.returncode == 0) is published, result.stdout + result.stderr
    assert log.exists() is published
    if published:
        assert log.read_text("utf-8").startswith(f"release create {TAG} ")
