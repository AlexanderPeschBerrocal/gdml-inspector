"""scripts/check_ci.py stops a release unless CI passed for its commit."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "check_ci.py"
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
REQUIRED = ("ci.yml", "mypy.yml", "pyg4ometry.yml")
needs_workflows = pytest.mark.skipif(
    not WORKFLOWS.exists(), reason="an sdist does not contain the workflows"
)

# The fields that matter of GitHub's answer for a run on main that was
# cancelled because a newer commit was waiting.
RECORDED_CANCELLED = {
    "id": 51598382668,
    "path": ".github/workflows/ci.yml",
    "event": "push",
    "head_branch": "main",
    "head_sha": "1f4b072b76b6830a79994650759dd522a9e0e1de",
    "status": "completed",
    "conclusion": "cancelled",
    "run_attempt": 1,
    "created_at": "2026-12-24T13:50:18Z",
    "run_started_at": "2026-12-24T13:50:18Z",
    "html_url": "https://github.com/o/r/actions/runs/51598382668",
}

FAKE_GH = f"""#!{sys.executable}
import json, os, pathlib, re, sys
folder = pathlib.Path(os.environ["FAKE_GH"])
if sys.argv[2:] == ["repos/{{owner}}/{{repo}}/commits/refs/heads/main", "--jq", ".sha"]:
    main = folder / "main"
    sys.exit("gh: HTTP 500" if not main.exists() else print(main.read_text()))
name, commit = re.fullmatch(
    r"repos/{{owner}}/{{repo}}/actions/workflows/([^/]+)/runs"
    r"\\?head_sha=([0-9a-f]{{40}})&per_page=100",
    sys.argv[2],
).groups()
answer = folder / name
if not answer.exists():
    sys.exit("gh: Not Found (HTTP 404)")
print(answer.read_text().replace("COMMIT", commit))
"""


def ci_run(conclusion="success", **fields):
    return {
        **RECORDED_CANCELLED,
        "head_sha": "COMMIT",
        "conclusion": conclusion,
        **fields,
    }


def unfinished(status, **fields):
    return ci_run(None, status=status, **fields)


class Checkout:
    """A repository with the script, one commit, and a `gh` that answers from
    files."""

    def __init__(self, folder: Path):
        self.folder = folder / "repo"
        (self.folder / "scripts").mkdir(parents=True)
        shutil.copy(SCRIPT, self.folder / "scripts")
        self.answers = folder / "answers"
        self.answers.mkdir()
        tools = folder / "bin"
        tools.mkdir()
        (tools / "gh").write_text(FAKE_GH, encoding="utf-8")
        (tools / "gh").chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": os.pathsep.join([str(tools), os.environ["PATH"]]),
            "FAKE_GH": str(self.answers),
        }
        self.env.pop("GITHUB_ACTIONS", None)
        identity = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git(*identity, "commit", "-q", "-m", "Tested commit")
        self.write("main", self.git("rev-parse", "HEAD"))
        for workflow in REQUIRED:
            self.answer(workflow, ci_run())

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=self.folder, check=True, capture_output=True, text=True
        ).stdout.strip()

    def answer(self, workflow: str, *runs, total=None) -> None:
        answer = {
            "total_count": len(runs) if total is None else total,
            "workflow_runs": runs,
        }
        self.write(workflow, json.dumps(answer))

    def write(self, workflow: str, text: str) -> None:
        (self.answers / workflow).write_text(text, encoding="utf-8")

    def check(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "scripts/check_ci.py", *args],
            cwd=self.folder,
            env=self.env,
            capture_output=True,
            text=True,
        )


@pytest.fixture
def checkout(tmp_path) -> Checkout:
    return Checkout(tmp_path)


def test_passes_if_every_workflow_succeeded(checkout):
    result = checkout.check()
    assert result.returncode == 0, result.stderr
    assert checkout.git("rev-parse", "HEAD") in result.stdout


@pytest.mark.parametrize("workflow", REQUIRED)
def test_every_workflow_is_required(checkout, workflow):
    checkout.answer(workflow)
    result = checkout.check()
    assert result.returncode == 1
    assert f"{workflow}: no run for this commit" in result.stderr
    assert f"gh workflow run {workflow} --ref main" in result.stderr
    assert result.stderr.count("  - ") == 1


@pytest.mark.parametrize("main", ["0" * 40, None])
def test_a_missing_run_of_an_older_commit_needs_a_branch(checkout, main):
    """As in publish-release.yml, or if GitHub does not say where main ends."""
    if main is None:
        (checkout.answers / "main").unlink()
    else:
        checkout.write("main", main)
    checkout.answer("ci.yml")
    result = checkout.check()
    commit = checkout.git("rev-parse", "HEAD")
    assert result.returncode == 1
    assert f"git push origin {commit}:refs/heads/ci-check && " in result.stderr
    assert "gh workflow run ci.yml --ref ci-check" in result.stderr
    assert "--ref main" not in result.stderr
    assert "docs/releasing.md" in result.stderr


@pytest.mark.parametrize(
    "conclusion",
    [
        "failure",
        "cancelled",
        "skipped",
        "timed_out",
        "neutral",
        "stale",
        "action_required",
        "startup_failure",
        None,
    ],
)
def test_any_conclusion_but_success_stops(checkout, conclusion):
    checkout.answer("ci.yml", ci_run(conclusion))
    result = checkout.check()
    assert result.returncode == 1
    assert f"did not succeed ({conclusion})" in result.stderr
    assert "gh run rerun 51598382668" in result.stderr


@pytest.mark.parametrize(
    "status", ["queued", "in_progress", "waiting", "pending", "requested"]
)
def test_an_unfinished_run_stops_even_beside_a_successful_one(checkout, status):
    checkout.answer(
        "mypy.yml",
        ci_run(id=2, run_started_at="2026-12-24T15:00:00Z"),
        unfinished(status, id=1, run_started_at=None),
    )
    result = checkout.check()
    assert result.returncode == 1
    assert f"a run is not finished ({status})" in result.stderr
    assert "gh run watch 1 " in result.stderr


def test_a_run_started_by_hand_replaces_a_cancelled_one(checkout):
    by_hand = ci_run(
        id=2, event="workflow_dispatch", run_started_at="2026-12-24T14:00:00Z"
    )
    checkout.answer("ci.yml", ci_run("cancelled", id=1), by_hand)
    assert checkout.check().returncode == 0


@pytest.mark.parametrize(("conclusion", "code"), [("failure", 1), ("success", 0)])
def test_the_newest_attempt_counts_not_the_newest_id(checkout, conclusion, code):
    other = "success" if conclusion == "failure" else "failure"
    rerun = ci_run(
        conclusion, id=1, run_attempt=2, run_started_at="2026-12-24T16:00:00Z"
    )
    later = ci_run(other, id=2, run_started_at="2026-12-24T15:00:00Z")
    checkout.answer("ci.yml", later, rerun)
    assert checkout.check().returncode == code


@pytest.mark.parametrize(
    "fields",
    [
        {"event": "pull_request"},  # tests the merge result
        {"event": "pull_request", "head_branch": "main"},  # from a fork's main
        {"head_sha": RECORDED_CANCELLED["head_sha"]},  # another commit
    ],
)
def test_runs_that_did_not_test_the_commit_do_not_count(checkout, fields):
    checkout.answer("ci.yml", ci_run(**fields))
    result = checkout.check()
    assert result.returncode == 1
    assert "ci.yml: no run for this commit" in result.stderr


def test_an_unusable_answer_stops(checkout):
    (checkout.answers / "ci.yml").unlink()
    checkout.write("mypy.yml", "<html>")
    checkout.write("pyg4ometry.yml", '{"message": "Server Error"}')
    result = checkout.check()
    assert result.returncode == 1
    assert "HTTP 404" in result.stderr
    assert "answer for mypy.yml is not JSON" in result.stderr
    assert "answer for pyg4ometry.yml has an unexpected form" in result.stderr
    assert "Traceback" not in result.stderr


def test_more_runs_than_one_page_stops(checkout):
    checkout.answer("ci.yml", ci_run(), total=101)
    assert checkout.check().returncode == 1


def test_a_missing_gh_stops(checkout, tmp_path):
    (tmp_path / "bin" / "gh").unlink()
    git = shutil.which("git")
    assert git is not None
    (tmp_path / "bin" / "git").symlink_to(git)
    checkout.env["PATH"] = str(tmp_path / "bin")
    result = checkout.check()
    assert result.returncode == 1
    assert "cannot run `gh api" in result.stderr
    assert "Traceback" not in result.stderr


def test_the_commit_can_be_named(checkout):
    tested = checkout.git("rev-parse", "HEAD")
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid")
    checkout.git(*identity, "commit", "-q", "--allow-empty", "-m", "Release")
    assert tested in checkout.check("HEAD~1").stdout
    unknown = checkout.check("no-such-commit")
    assert unknown.returncode == 1
    assert "no-such-commit" in unknown.stderr


def test_problems_are_annotations_in_a_workflow(checkout):
    checkout.answer("ci.yml", ci_run("failure"))
    checkout.env["GITHUB_ACTIONS"] = "true"
    lines = checkout.check().stdout.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("::error title=CI has not passed::ci.yml: ")


@needs_workflows
def test_all_workflows_that_test_main_are_required():
    testing = {
        path.name
        for path in WORKFLOWS.glob("*.yml")
        if re.search(
            r"^  push:\n(    .*\n)*?    branches:.*\bmain\b",
            path.read_text("utf-8"),
            re.MULTILINE,
        )
    }
    assert testing == set(REQUIRED)
    # The scripts are not a package, so the list is read from the text.
    listed = re.search(r"REQUIRED_WORKFLOWS = \((.*?)\)", SCRIPT.read_text("utf-8"))
    assert listed is not None
    assert tuple(re.findall(r'"([^"]+)"', listed[1])) == REQUIRED
    for name in REQUIRED:  # the advice for a missing run
        text = (WORKFLOWS / name).read_text("utf-8")
        assert re.search(r"^  workflow_dispatch:", text, re.MULTILINE), name


@needs_workflows
@pytest.mark.parametrize("name", ["release.yml", "publish-release.yml"])
def test_release_jobs_with_write_access_run_no_project_code(name):
    text = (WORKFLOWS / name).read_text("utf-8")
    jobs = re.split(r"^  (?=[a-z-]+:$)", text.split("\njobs:\n")[1], flags=re.MULTILINE)
    writing = [job for job in jobs if re.search(r"^      \w+: write", job, re.M)]
    reading = [job for job in jobs if job not in writing]
    assert len(writing) == 1
    assert not re.search(r"\buv\s|setup-uv|python|\bpip\b|scripts/", writing[0])
    assert any("scripts/check_ci.py" in job for job in reading)
