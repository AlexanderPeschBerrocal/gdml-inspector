#!/usr/bin/env python3
"""Check that the CI workflows passed for one commit. Read-only.

Usage: python scripts/check_ci.py [COMMIT]   # default: HEAD

Asks GitHub, through `gh`, for the runs of each workflow in
REQUIRED_WORKFLOWS for exactly this commit, and fails unless the newest run of
every one succeeded and none is unfinished. A missing run or an answer that
cannot be read also fails. Runs for pull requests do not count: they test the
result of a merge, not the commit itself. Needs only the standard library.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
# Every workflow that tests a push to main; tests/test_check_ci.py compares
# this list with the workflow files.
REQUIRED_WORKFLOWS = ("ci.yml", "mypy.yml", "pyg4ometry.yml")
# These test the commit itself: a push to main, or a run started by hand.
COUNTED_EVENTS = ("push", "workflow_dispatch")
PAGE_SIZE = 100


class CheckFailed(Exception):
    """The CI result could not be determined; the message says why."""


def run(*args: str) -> str:
    command = " ".join(args)
    try:
        result = subprocess.run(
            args, cwd=ROOT, capture_output=True, text=True, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CheckFailed(f"cannot run `{command}`: {error}") from error
    if result.returncode != 0:
        reason = result.stderr.strip() or result.stdout.strip() or "no output"
        raise CheckFailed(f"`{command}` failed: {reason}")
    return result.stdout.strip()


def workflow_runs(workflow: str, commit: str) -> Any:
    """GitHub's answer; `gh` fills in the repository."""
    answer = run(
        "gh",
        "api",
        f"repos/{{owner}}/{{repo}}/actions/workflows/{workflow}/runs"
        f"?head_sha={commit}&per_page={PAGE_SIZE}",
    )
    try:
        return json.loads(answer)
    except ValueError as error:
        raise CheckFailed(f"GitHub's answer for {workflow} is not JSON") from error


def newest_of_main() -> str | None:
    """The commit main ends at on GitHub now; None if that is unknown."""
    try:
        return run(
            "gh", "api", "repos/{owner}/{repo}/commits/refs/heads/main", "--jq", ".sha"
        )
    except CheckFailed:
        return None


def advice_for_missing_run(workflow: str, commit: str) -> str:
    """GitHub starts runs on branches only, for the commit the branch ends at."""
    if newest_of_main() == commit:
        return f"Start one: gh workflow run {workflow} --ref main"
    return (
        f"It is not the newest commit of main, so start one on a temporary "
        f"branch: git push origin {commit}:refs/heads/ci-check && "
        f"gh workflow run {workflow} --ref ci-check"
    )


def problem(workflow: str, commit: str, answer: Any) -> str | None:
    """Why this answer does not show that the workflow passed, and what to do."""
    try:
        runs = [
            (
                r["run_started_at"] or r["created_at"],
                r["id"],
                r["status"],
                r["conclusion"],
                r["html_url"],
            )
            for r in answer["workflow_runs"]
            if r["head_sha"] == commit and r["event"] in COUNTED_EVENTS
        ]
        if answer["total_count"] > PAGE_SIZE:
            return f"{workflow}: more than {PAGE_SIZE} runs, cannot find the newest"
        # A rerun keeps its id and gets a new start time.
        runs.sort(key=lambda r: (r[0], r[1]))
    except (KeyError, TypeError) as error:
        raise CheckFailed(
            f"GitHub's answer for {workflow} has an unexpected form ({error!r})"
        ) from error

    if not runs:
        advice = advice_for_missing_run(workflow, commit)
        return f"{workflow}: no run for this commit. {advice}"
    for _, run_id, status, _, url in runs:
        if status != "completed":
            return (
                f"{workflow}: a run is not finished ({status}). Wait for it: "
                f"gh run watch {run_id}  {url}"
            )
    _, run_id, _, conclusion, url = runs[-1]
    if conclusion != "success":
        return (
            f"{workflow}: the newest run did not succeed ({conclusion}). Fix the "
            f"cause on main, or repeat the run if the code is not to blame: "
            f"gh run rerun {run_id}  {url}"
        )
    return None


def check(commit: str) -> list[str]:
    problems = []
    for workflow in REQUIRED_WORKFLOWS:
        try:
            found = problem(workflow, commit, workflow_runs(workflow, commit))
        except CheckFailed as error:
            found = str(error)
        if found is not None:
            problems.append(found)
    return problems


def main(argv: list[str]) -> int:
    if len(argv) > 1 or any(arg.startswith("-") for arg in argv):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        name = argv[0] if argv else "HEAD"
        commit = run("git", "rev-parse", "--verify", f"{name}^{{commit}}")
        problems = check(commit)
    except CheckFailed as error:
        print(f"check_ci.py: error: {error}", file=sys.stderr)
        return 1
    if not problems:
        print(f"CI passed for {commit}: {', '.join(REQUIRED_WORKFLOWS)}.")
        return 0
    print(f"CI has not passed for {commit}:", file=sys.stderr)
    for text in problems:
        print(f"  - {text}", file=sys.stderr)
    print(
        'What to do then: see "The CI requirement" in docs/releasing.md.',
        file=sys.stderr,
    )
    if os.environ.get("GITHUB_ACTIONS") == "true":
        # Also shown on the summary page of the run.
        for text in problems:
            message = text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
            print(f"::error title=CI has not passed::{message}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
