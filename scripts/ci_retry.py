#!/usr/bin/env python3
"""Re-run CI after confirmed runner capacity or checkout connectivity failures.

GitHub-hosted macOS arm64 runners are sometimes short of capacity. A job that waits too
long is cancelled with the annotation "The job was not acquired by Runner of type hosted
even after multiple attempts": it never started, so it says nothing about the code, yet
`all green` fails on it and the pull request needs a person to press "Re-run failed jobs".

``.github/workflows/ci-retry.yml`` runs this after every failed CI run. It re-runs the
failed jobs only when every failure is of that kind or a recognised connection failure
during initial checkout (#583, #584 and #586), and the run has had fewer than
``MAX_ATTEMPTS`` attempts; any other failure is left for a person to read.

    python3 scripts/ci_retry.py decide --run RUN_ID --repo OWNER/NAME

prints ``rerun=true`` or ``rerun=false`` (for ``$GITHUB_OUTPUT``) and the reason on
stderr. It reads the GitHub REST API with ``GITHUB_TOKEN`` and never writes; the workflow
does the re-run. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from typing import Any

#: The run attempts after which a person decides: the original and two automatic re-runs.
MAX_ATTEMPTS = 3
# A full first page could hide unrelated errors on later pages.
ANNOTATION_PAGE_SIZE = 30
#: GitHub's annotation on a job it could not place on a hosted runner.
NOT_ACQUIRED = "was not acquired by Runner"
#: Jobs that only report the others' results: they fail because a job they need failed.
SUMMARY_JOBS = frozenset({"all green"})
API = "https://api.github.com"

Fetch = Callable[[str], Any]


def never_started(job: Mapping[str, Any], annotations: Iterable[Mapping[str, Any]]) -> bool:
    """True when ``job`` failed only because no hosted runner ever took it."""
    if job.get("conclusion") not in ("cancelled", "failure"):
        return False
    if job.get("runner_name") or job.get("steps"):
        return False  # it ran (or began to): its failure may be real
    return any(NOT_ACQUIRED in str(a.get("message", "")) for a in annotations)


_CHECKOUT = re.compile(r"Run actions/checkout@[0-9a-f]{40}")
_GIT_EXIT = "The process '/usr/bin/git' failed with exit code 128"
_CONNECTION = re.compile(
    r"unable to access 'https://github\.com/xinp-hub/pydiggs/': "
    r"(?:Failed to connect to github\.com port 443 after [0-9]+ ms: Could not connect to server"
    r"|The requested URL returned error: 503)"
)
# A later fetch attempt can receive a partial response after a connection failure.
# These messages alone cannot justify a retry.
_INTERRUPTED = re.compile(
    r"RPC failed; curl 56 GnuTLS recv error \(-9\): Error decoding the received TLS packet\."
    r"|[0-9]+ bytes of body are still expected|early EOF|fetch-pack: invalid index-pack output"
)


def checkout_interrupted(job: Mapping[str, Any], annotations: Iterable[Mapping[str, Any]]) -> bool:
    """Only allow a failed initial checkout with matching git and network evidence."""
    if job.get("conclusion") != "failure" or not job.get("runner_name"):
        return False
    steps = [
        (s.get("name"), s.get("conclusion"))
        for s in job.get("steps") or []
        if s.get("conclusion") != "skipped"
    ]
    if len(steps) <= 1 or not _CHECKOUT.fullmatch(steps[1][0] or ""):
        return False
    action = steps[1][0]
    if steps != [
        ("Set up job", "success"),
        (action, "failure"),
        ("Post " + action, "success"),
        ("Complete job", "success"),
    ]:
        return False
    errors = set()
    for note in annotations:
        if note.get("annotation_level") != "failure":
            return False
        errors.add(str(note.get("message", "")))
    if _GIT_EXIT not in errors:
        return False
    errors.remove(_GIT_EXIT)
    return any(_CONNECTION.fullmatch(m) for m in errors) and all(
        _CONNECTION.fullmatch(m) or _INTERRUPTED.fullmatch(m) for m in errors
    )


def decide(
    run: Mapping[str, Any],
    jobs: Iterable[Mapping[str, Any]],
    annotations_of: Callable[[Mapping[str, Any]], Iterable[Mapping[str, Any]]],
) -> tuple[bool, str]:
    """Whether to re-run the failed jobs of ``run``, and why."""
    if run.get("conclusion") != "failure":
        return False, f"run concluded {run.get('conclusion')!r}, not failure"
    attempt = run.get("run_attempt")
    if type(attempt) is not int or attempt < 1:
        return False, "unknown run attempt"
    if attempt >= MAX_ATTEMPTS:
        return False, f"attempt {attempt} of {MAX_ATTEMPTS}: a person decides now"
    failed = [
        j
        for j in jobs
        if j.get("conclusion") not in ("success", "skipped", "neutral")
        and j.get("name") not in SUMMARY_JOBS
    ]
    if not failed:
        return False, "no failed job besides the summary"
    same_repo = all(
        (run.get(key) or {}).get("full_name") == "xinp-hub/pydiggs"
        for key in ("repository", "head_repository")
    )
    real = []
    for j in failed:
        notes = list(annotations_of(j))
        if len(notes) >= ANNOTATION_PAGE_SIZE or (
            not never_started(j, notes) and not (same_repo and checkout_interrupted(j, notes))
        ):
            real.append(j["name"])
    if real:
        return False, "needs review: " + ", ".join(sorted(real))
    names = ", ".join(sorted(j["name"] for j in failed))
    return True, f"runner or checkout unavailable: {names} (attempt {attempt})"


def _fetch(token: str) -> Fetch:
    def get(path: str) -> Any:
        request = urllib.request.Request(  # noqa: S310 - a fixed https API host
            API + path,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            return json.load(response)

    return get


def _jobs(get: Fetch, repo: str, run_id: int) -> list[dict[str, Any]]:
    """Every job of the run at its latest attempt.

    ``filter=latest`` gives each job's most recent result whichever attempt ran it, so a
    failure from an earlier attempt that a partial re-run left alone is still seen. The
    per-attempt endpoint lists only the jobs that attempt ran.
    """
    jobs: list[dict[str, Any]] = []
    page = 1
    while True:
        data = get(
            f"/repos/{repo}/actions/runs/{run_id}/jobs?filter=latest&per_page=100&page={page}"
        )
        jobs.extend(data.get("jobs", []))
        if len(jobs) == data.get("total_count"):
            return jobs
        if not data.get("jobs") or len(jobs) > data.get("total_count", 0):
            return []  # never decide from a partial list
        page += 1


def main(argv: list[str] | None = None) -> int:
    """Run the ``decide`` subcommand; see the module docstring."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    cmd = commands.add_parser("decide", help="print rerun=true|false")
    cmd.add_argument("--run", type=int, required=True)
    cmd.add_argument("--repo", required=True, help="OWNER/NAME")
    args = parser.parse_args(argv)
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        print("error: GITHUB_TOKEN is not set", file=sys.stderr)
        return 2
    get = _fetch(token)
    run = get(f"/repos/{args.repo}/actions/runs/{args.run}")
    jobs = _jobs(get, args.repo, args.run)

    def annotations_of(job: Mapping[str, Any]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = get(f"/repos/{args.repo}/check-runs/{job['id']}/annotations")
        return result

    rerun, reason = decide(run, jobs, annotations_of)
    print(reason, file=sys.stderr)
    print(f"rerun={'true' if rerun else 'false'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
