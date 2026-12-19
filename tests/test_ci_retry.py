"""CI retries only confirmed pre-test infrastructure failures."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("ci_retry", ROOT / "scripts" / "ci_retry.py")
assert _SPEC is not None and _SPEC.loader is not None
ci_retry = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ci_retry)

NOT_ACQUIRED = [
    {"message": "The job was not acquired by Runner of type hosted even after multiple attempts"},
    {
        "message": "Due to capacity constraints, jobs targeting macOS arm64 runners may experience longer queue times."
    },
]


def job(name: str, conclusion: str, *, started: bool = True, jid: int = 1) -> dict[str, Any]:
    return {
        "id": jid,
        "name": name,
        "conclusion": conclusion,
        "runner_name": "GitHub Actions 1" if started else "",
        "steps": [{"name": "Set up job"}] if started else [],
    }


def annotations(job_: dict[str, Any]) -> list[dict[str, Any]]:
    return (
        NOT_ACQUIRED if not job_["steps"] else [{"message": "Process completed with exit code 1."}]
    )


MACOS = job("test (macos-latest, 3.13)", "cancelled", started=False, jid=2)
SUMMARY = job("all green", "failure", jid=3)
OK = job("lint & types", "success", jid=4)


def run(attempt: int = 1, conclusion: str = "failure") -> dict[str, Any]:
    return {
        "conclusion": conclusion,
        "run_attempt": attempt,
        "repository": {"full_name": "xinp-hub/pydiggs"},
        "head_repository": {"full_name": "xinp-hub/pydiggs"},
    }


def test_a_run_failed_only_by_a_job_without_a_runner_is_re_run() -> None:
    rerun, reason = ci_retry.decide(run(), [OK, MACOS, SUMMARY], annotations)
    assert rerun is True
    assert "test (macos-latest, 3.13)" in reason


def test_a_real_failure_is_left_for_a_person() -> None:
    broken = job("test (3.12)", "failure", jid=5)
    rerun, reason = ci_retry.decide(run(), [OK, MACOS, broken, SUMMARY], annotations)
    assert rerun is False
    assert "test (3.12)" in reason


def test_a_job_that_timed_out_after_starting_is_a_real_failure() -> None:
    slow = job("test (3.11)", "cancelled", jid=6)
    assert ci_retry.decide(run(), [slow, SUMMARY], annotations)[0] is False


def test_a_job_cancelled_before_starting_for_another_reason_is_not_re_run() -> None:
    def no_annotation(job_: dict[str, Any]) -> list[dict[str, Any]]:
        return []

    assert ci_retry.decide(run(), [MACOS, SUMMARY], no_annotation)[0] is False


@pytest.mark.parametrize("attempt", [3, 4])
def test_after_two_automatic_re_runs_a_person_decides(attempt: int) -> None:
    rerun, reason = ci_retry.decide(run(attempt), [MACOS, SUMMARY], annotations)
    assert rerun is False
    assert "person" in reason


@pytest.mark.parametrize("conclusion", ["success", "cancelled"])
def test_only_failed_runs_are_considered(conclusion: str) -> None:
    assert ci_retry.decide(run(conclusion=conclusion), [MACOS], annotations)[0] is False


def test_a_failed_summary_alone_is_not_re_run() -> None:
    assert ci_retry.decide(run(), [OK, SUMMARY], annotations)[0] is False


def test_the_workflow_only_re_runs_and_never_runs_the_inspected_code() -> None:
    text = (ROOT / ".github" / "workflows" / "ci-retry.yml").read_text(encoding="utf-8")
    assert "workflows: [CI]" in text
    assert "ref:" not in text  # checks out the default branch, never the run's head
    assert "sparse-checkout: scripts/ci_retry.py" in text
    assert "persist-credentials: false" in text
    assert "permissions: {}" in text
    assert "--failed" in text
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "\nname: CI\n" in ci  # the name workflow_run listens for


def test_jobs_are_read_at_their_latest_attempt_across_attempts() -> None:
    """A partial re-run must not hide an earlier attempt's real failure (#366 review)."""
    asked: list[str] = []
    lint = job("lint & types", "failure", jid=7)  # failed in attempt 1, not re-run

    def get(path: str) -> dict[str, Any]:
        asked.append(path)
        return {"total_count": 3, "jobs": [lint, MACOS, SUMMARY]}

    jobs = ci_retry._jobs(get, "o/r", 5)
    assert all("filter=latest" in p and "/attempts/" not in p for p in asked)
    rerun, reason = ci_retry.decide(run(2), jobs, annotations)
    assert rerun is False
    assert "lint & types" in reason


CHECKOUT = "Run actions/checkout@" + "a" * 40
PREFIX = "unable to access 'https://github.com/xinp-hub/pydiggs/': "
CONNECT = (
    PREFIX + "Failed to connect to github.com port 443 after 16 ms: Could not connect to server"
)
UNAVAILABLE = PREFIX + "The requested URL returned error: 503"
EXIT = "The process '/usr/bin/git' failed with exit code 128"
TRUNCATED = [
    "RPC failed; curl 56 GnuTLS recv error (-9): Error decoding the received TLS packet.",
    "30 bytes of body are still expected",
    "early EOF",
    "fetch-pack: invalid index-pack output",
]


def checkout() -> dict[str, Any]:
    failed = job("lint", "failure")
    failed["steps"] = [
        {"name": "Set up job", "conclusion": "success"},
        {"name": CHECKOUT, "conclusion": "failure"},
        {"name": "Run pytest", "conclusion": "skipped"},
        {"name": "Post " + CHECKOUT, "conclusion": "success"},
        {"name": "Complete job", "conclusion": "success"},
    ]
    return failed


def failures(*messages: str) -> list[dict[str, str]]:
    return [{"annotation_level": "failure", "message": m} for m in messages]


@pytest.mark.parametrize(
    "errors", [[CONNECT] * 3, [UNAVAILABLE] * 3, [CONNECT, CONNECT, *TRUNCATED]]
)
def test_only_transient_checkout_failures_are_retried(errors: list[str]) -> None:
    notes = failures(EXIT, *errors)
    assert ci_retry.decide(run(), [checkout(), OK, SUMMARY], lambda _: notes)[0]
    assert not ci_retry.decide(run(3), [checkout()], lambda _: notes)[0]
    assert not ci_retry.decide(run(), [checkout(), job("test", "failure")], lambda _: notes)[0]


@pytest.mark.parametrize(
    "errors",
    [
        [],
        [EXIT],
        [CONNECT],
        [EXIT, *TRUNCATED],
        [EXIT, CONNECT, "Permission denied"],
        [EXIT, CONNECT, PREFIX + "The requested URL returned error: 403"],
        [EXIT, CONNECT.replace("xinp-hub/pydiggs", "another/repo")],
    ],
)
def test_ambiguous_checkout_failures_need_review(errors: list[str]) -> None:
    assert not ci_retry.decide(run(), [checkout()], lambda _: failures(*errors))[0]


@pytest.mark.parametrize("step", ["Run pytest", "Run actions/checkout@main", "Checkout"])
def test_network_errors_outside_pinned_checkout_are_not_retried(step: str) -> None:
    failed = checkout()
    failed["steps"][1]["name"] = step
    assert not ci_retry.decide(run(), [failed], lambda _: failures(EXIT, CONNECT))[0]


def test_another_failed_step_prevents_checkout_retry() -> None:
    failed = checkout()
    failed["steps"][2]["conclusion"] = "failure"
    assert not ci_retry.decide(run(), [failed], lambda _: failures(EXIT, CONNECT))[0]


@pytest.mark.parametrize("attempt", [None, 0, -1, True])
def test_missing_or_invalid_attempt_prevents_retries(attempt: Any) -> None:
    assert not ci_retry.decide(run(attempt), [checkout()], lambda _: failures(EXIT, CONNECT))[0]


def test_unknown_job_conclusion_prevents_retries() -> None:
    jobs = [checkout(), job("test", "action_required")]
    assert not ci_retry.decide(run(), jobs, lambda _: failures(EXIT, CONNECT))[0]


def test_incomplete_jobs_and_annotations_cannot_authorise_checkout_retry() -> None:
    def incomplete(path: str) -> dict[str, Any]:
        return {"total_count": 2, "jobs": [checkout()] if path.endswith("page=1") else []}

    assert not ci_retry._jobs(incomplete, "xinp-hub/pydiggs", 1)
    assert not ci_retry.decide(run(), [checkout()], lambda _: failures(EXIT, *[CONNECT] * 29))[0]


@pytest.mark.parametrize("head", [None, {}, {"full_name": "a-fork/pydiggs"}])
def test_only_same_repository_checkout_is_retried(head: Any) -> None:
    event = run() | {"head_repository": head}
    assert not ci_retry.decide(event, [checkout()], lambda _: failures(EXIT, CONNECT))[0]
    assert ci_retry.decide(event, [MACOS], annotations)[0]
