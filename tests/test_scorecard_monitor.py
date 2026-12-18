"""Synthetic public results exercise the monitor without network or GitHub access."""

from __future__ import annotations

import json
import runpy
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MONITOR = runpy.run_path(str(ROOT / "scripts" / "scorecard_monitor.py"))
NOW = datetime(2026, 12, 18, tzinfo=UTC)
HEAD = "a" * 40


@pytest.fixture
def report():
    return {
        "repo": {"name": "github.com/xinp-hub/pydiggs", "commit": HEAD},
        "date": "2026-12-11T00:00:00Z",
        "checks": [
            {"name": name, "score": 10}
            for name in (
                "Pinned-Dependencies",
                "Token-Permissions",
                "Signed-Releases",
                "Dangerous-Workflow",
                "Fuzzing",
            )
        ],
    }


def check(report):
    return MONITOR["check"](json.dumps(report).encode(), HEAD, NOW)


def test_unchanged_report_and_new_checks(report):
    report["checks"].append({"name": "Future", "score": 0})
    assert check(report) == []


@pytest.mark.parametrize("index", range(5))
def test_a_drop_in_any_monitored_check_fails_even_if_the_aggregate_rises(report, index):
    report["score"] = 10
    item = report["checks"][index]
    item["score"] -= 1
    [message] = check(report)
    assert item["name"] in message


@pytest.mark.parametrize(
    "date", ["2026-12-07T00:00:00Z", "2026-12-19T00:00:00Z", "2026-12-17", "bad"]
)
def test_freshness(report, date):
    report["date"] = date
    assert check(report)


@pytest.mark.parametrize("field", ["name", "commit"])
def test_repository_and_commit_must_match(report, field):
    report["repo"][field] = "unexpected"
    assert check(report)


@pytest.mark.parametrize("score", [None, True, -1, 11, "10", 10.0, "::warning::fake"])
def test_unusable_scores_cannot_pass_or_inject_commands(report, score):
    report["checks"][0]["score"] = score
    problems = check(report)
    assert problems and "::" not in str(problems)


def test_missing_duplicate_and_malformed_results(report):
    report["checks"].append(report["checks"][0])
    assert check(report)
    del report["checks"][:2]
    assert check(report)
    for value in [None, [], {}, {"checks": None}]:
        assert check(value)
    assert MONITOR["check"](b"{", HEAD, NOW)
