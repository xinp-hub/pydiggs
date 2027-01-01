"""master reuses a pull request's CI only for exactly the files it tested (ci_reuse.py)."""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github" / "scripts" / "ci_reuse.py"
CI = ROOT / ".github" / "workflows" / "ci.yml"
REPO = "o/r"
JOB = "what to test"

pytestmark = pytest.mark.skipif(not SCRIPT.is_file(), reason=".github/ is not in this tree")


@pytest.fixture
def reuse() -> ModuleType:
    spec = importlib.util.spec_from_file_location("pydiggs_ci_reuse", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("change", "covered"),
    [
        ({}, True),
        ({"tree": "T2"}, False),
        ({"sha": "D"}, False),
        ({"source": "fork/r"}, False),
        ({"conclusion": "failure"}, False),
        ({"note": "PR #8 tree T"}, False),
        ({"title": "Other"}, False),
        ({"runs": 0}, False),
        ({"latest": {"id": 9}}, True),
        ({"latest": {"id": 9}, "note": "PR #7 tree T2"}, False),
        ({"latest": {"id": 9, "conclusion": "failure"}}, False),
    ],
    ids=[
        "same-files",
        "other-files-landed",
        "direct-push",
        "fork",
        "job-failed",
        "another-pull-request",
        "another-notice",
        "no-green-run",
        "failed-jobs-re-run",
        "failed-jobs-re-run-other-files",
        "passed-then-failed",
    ],
)
def test_only_the_tested_files_are_reused(reuse, monkeypatch, change, covered) -> None:
    repo = {"full_name": change.get("source", REPO)}

    def api(path: str) -> Any:
        if path.endswith("/pulls"):
            return [{"number": 7, "merge_commit_sha": "M", "head": {"sha": "H", "repo": repo}}]
        if "/git/commits/" in path:
            return {"tree": {"sha": change.get("tree", "T")}}
        if "/actions/runs?" in path:
            # The whole run must be green: that is what lets one job stand for all of them.
            assert "event=pull_request&head_sha=H&status=success" in path
            run = {"id": 1, "head_repository": repo, "html_url": "url"}
            return {"workflow_runs": [run] * change.get("runs", 1)}
        if "/runs/1/jobs?" in path:
            conclusion = change.get("conclusion", "success")
            job = {"name": JOB, "id": 5, "conclusion": conclusion}
            # After a re-run of failed jobs, the latest listing has new ids without notices.
            latest = job if "filter=all" in path else {**job, **change.get("latest", {})}
            return {"jobs": [latest]}
        assert "/check-runs/5/annotations" in path
        title, note = change.get("title", "Tested tree"), change.get("note", "PR #7 tree T")
        return [{"title": title, "message": note}]

    monkeypatch.setattr(reuse, "api", api)
    assert reuse.covered(REPO, change.get("sha", "M"), [JOB])[0] is covered


def test_a_failed_lookup_runs_every_job(reuse, monkeypatch, tmp_path) -> None:
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    for name in ("REPO", "SHA", "GH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    assert reuse.main(["check", JOB]) == 0
    assert output.read_text(encoding="utf-8") == "covered=no\n"


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_record_names_the_tested_tree(monkeypatch, tmp_path) -> None:
    identity = ["-c", "user.name=T", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false"]
    for args in (["init", "-q"], [*identity, "commit", "--allow-empty", "-qm", "x"]):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)  # noqa: S603, S607

    def record(ref: str) -> subprocess.CompletedProcess[str]:
        monkeypatch.setenv("GITHUB_REF", ref)
        command = [sys.executable, str(SCRIPT), "record"]
        return subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, check=False)  # noqa: S603

    done = record("refs/pull/7/merge")
    assert re.fullmatch(r"::notice title=Tested tree::PR #7 tree [0-9a-f]{40}\s*", done.stdout)
    assert record("refs/heads/master").returncode == 1


def test_the_workflow_looks_up_the_job_that_publishes() -> None:
    yaml = pytest.importorskip("yaml")
    workflow = yaml.safe_load(CI.read_text(encoding="utf-8"))
    scope = workflow["jobs"]["scope"]
    assert scope["name"] == JOB
    assert "write" not in scope["permissions"].values()
    steps = {
        step["run"].split("ci_reuse.py ")[1]: step
        for step in scope["steps"]
        if "ci_reuse.py" in step.get("run", "")
    }
    assert steps["record"]["if"] == "github.event_name == 'pull_request'"
    assert steps[f'check "{JOB}"']["if"] == "github.event_name == 'push'"
    # Something still tests everything, whatever was skipped or reused. (YAML reads `on` as True.)
    assert workflow[True]["schedule"]
