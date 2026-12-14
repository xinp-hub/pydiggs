"""The workflow that follows pyDIGGS with the npm client opens a pull request and no more.

``js-follow-pydiggs.yml`` prepares the client release after a pyDIGGS release and opens
one pull request for it with the workflow's own token. These tests hold what keeps that
safe: the job that writes has only the two permissions it uses, no step that runs the
repository's scripts has the token, no secret is read, and nothing merges or tags.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "js-follow-pydiggs.yml"

pytestmark = pytest.mark.skipif(not WORKFLOW.is_file(), reason="not a repository checkout")


@pytest.fixture(scope="module")
def workflow() -> dict[str, Any]:
    yaml = pytest.importorskip("yaml")
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _step(job: dict[str, Any], name: str) -> dict[str, Any]:
    return next(step for step in job["steps"] if step.get("name") == name)


def test_the_workflow_has_read_access_unless_a_job_says_more(workflow: dict[str, Any]) -> None:
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["jobs"]["check"]["permissions"] == {"contents": "read", "issues": "write"}
    assert workflow["jobs"]["prepare"]["permissions"] == {
        "contents": "write",
        "pull-requests": "write",
    }


def test_the_pull_request_is_opened_only_when_ready_and_from_the_default_branch(
    workflow: dict[str, Any],
) -> None:
    job = workflow["jobs"]["prepare"]
    assert job["needs"] == "check"
    assert "needs.check.outputs.ready == 'true'" in job["if"]
    assert "github.event.repository.default_branch" in job["if"]
    assert job["env"]["BRANCH"] == "follow/pydiggs-${{ needs.check.outputs.latest }}"


def test_no_secret_is_read_and_the_checkout_keeps_no_credential(workflow: dict[str, Any]) -> None:
    assert "secrets." not in WORKFLOW.read_text(encoding="utf-8")
    for job in workflow["jobs"].values():
        checkouts = [
            s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/checkout@")
        ]
        assert checkouts, job["name"]
        for step in checkouts:
            assert step["with"]["persist-credentials"] is False


def test_the_step_that_runs_the_scripts_has_no_token(workflow: dict[str, Any]) -> None:
    step = _step(workflow["jobs"]["prepare"], "Prepare the release")
    assert "follow-pydiggs.mjs --release" in step["run"]
    assert "follow-commit.mjs" in step["run"]
    assert set(step.get("env", {})) == {"REPOSITORY"}
    assert "github.token" not in str(step)


def test_one_pull_request_per_release_and_nothing_is_merged_or_tagged(
    workflow: dict[str, Any],
) -> None:
    job = workflow["jobs"]["prepare"]
    before = _step(job, "Was a pull request for this release opened before?")
    assert "--state all" in before["run"]
    last = _step(job, "Commit through the API and open the pull request")
    assert last["if"] == "steps.release.outputs.commit == 'true'"
    assert "--label release" in last["run"]
    text = "\n".join(str(step.get("run", "")) for step in job["steps"])
    for refused in ("pr merge", "--auto", "git push", "git tag", "npm publish", "pr review"):
        assert refused not in text, refused
