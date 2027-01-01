#!/usr/bin/env python3
"""Tell a push to master whether the merged pull request passed CI on the same files.

    python3 .github/scripts/ci_reuse.py record         # pull_request: publish the tested tree
    python3 .github/scripts/ci_reuse.py check JOB...   # push: covered=yes|no to $GITHUB_OUTPUT

A pull request run tests the merge of its head into its base. When nothing else landed in
between, the squash commit on master holds the same files, and running the same jobs again
answers nothing new. `record` publishes the id of the tested git tree as a notice on each job
that calls it. `check` (REPO, SHA and GH_TOKEN in the environment) answers yes only when

  - the pushed commit is the merge commit of a pull request from this repository, and
  - one successful pull_request run on that pull request's final head passed every JOB, and
  - each of those jobs published the pushed commit's own tree for that pull request.

The tree id covers every tracked file, so this needs no list of inputs to keep up to date.
It is for jobs whose answer depends on the files alone: keep secret scans, advisory audits
and anything else that changes with the day out of it. Any doubt (a direct push, another
tree, an API error) answers no, and the job runs. Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

TITLE = "Tested tree"


def notice(number: int, tree: str) -> str:
    """The annotation text `record` publishes and `check` looks for."""
    return f"PR #{number} tree {tree}"


def api(path: str) -> Any:
    """One GET request to the GitHub REST API."""
    request = urllib.request.Request(
        f"https://api.github.com/{path}",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {os.environ['GH_TOKEN']}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - fixed https URL
        return json.load(response)


def covered(repo: str, sha: str, names: list[str]) -> tuple[bool, str]:
    """Whether the merged pull request passed every named job on this tree, and why."""
    if not names:
        return False, "no job was named"
    merged = [p for p in api(f"repos/{repo}/commits/{sha}/pulls") if p["merge_commit_sha"] == sha]
    if not merged:
        return False, "not the merge commit of a pull request"
    pull = merged[0]
    if (pull["head"].get("repo") or {}).get("full_name") != repo:
        return False, "the pull request came from another repository"
    want = notice(pull["number"], api(f"repos/{repo}/git/commits/{sha}")["tree"]["sha"])
    runs = api(
        f"repos/{repo}/actions/runs"
        f"?event=pull_request&head_sha={pull['head']['sha']}&status=success&per_page=50"
    )["workflow_runs"]
    for run in runs:
        if (run.get("head_repository") or {}).get("full_name") != repo:
            continue
        jobs = f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100&filter="
        passed = {j["name"] for j in api(f"{jobs}latest")["jobs"] if j["conclusion"] == "success"}
        if not passed.issuperset(names):
            continue
        # "Re-run failed jobs" lists the jobs that had passed under new ids, without their
        # notices, so look for the notice on every attempt of this run. All of them test the
        # same commit. A job's id is its check run's id, and a notice is its annotation.
        noted = {
            job["name"]
            for job in api(f"{jobs}all")["jobs"]
            if job["name"] in names
            and job["conclusion"] == "success"
            and any(
                note.get("title") == TITLE and note.get("message") == want
                for note in api(f"repos/{repo}/check-runs/{job['id']}/annotations?per_page=100")
            )
        }
        if noted.issuperset(names):
            return True, f"passed in PR #{pull['number']} on the same files: {run['html_url']}"
    return False, f"no successful run of PR #{pull['number']} tested these exact files"


def record() -> int:
    """Publish the tree of the merge commit that a pull request run tests."""
    ref = re.fullmatch(r"refs/pull/(\d+)/merge", os.environ.get("GITHUB_REF", ""))
    if not ref:
        print("record runs on a pull_request event only", file=sys.stderr)
        return 1
    command = ["git", "rev-parse", "HEAD^{tree}"]
    tree = subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603
    print(f"::notice title={TITLE}::{notice(int(ref[1]), tree)}")
    return 0


def check(names: list[str]) -> int:
    """Write whether the pushed commit is covered. A failed lookup is a no, never an error."""
    try:
        yes, why = covered(os.environ["REPO"], os.environ["SHA"], names)
    except (OSError, KeyError, TypeError, ValueError) as error:  # OSError covers URLError
        yes, why = False, f"the lookup failed: {type(error).__name__}"
    print(f"::notice title={'Reused from the pull request' if yes else 'Every job runs'}::{why}")
    if path := os.environ.get("GITHUB_OUTPUT"):
        with Path(path).open("a", encoding="utf-8") as f:
            f.write(f"covered={'yes' if yes else 'no'}\n")
    return 0


def main(argv: list[str]) -> int:
    """Run one of the two commands."""
    match argv:
        case ["record"]:
            return record()
        case ["check", *names]:
            return check(names)
        case _:
            print(__doc__, file=sys.stderr)
            return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
