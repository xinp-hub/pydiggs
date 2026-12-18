"""Compare a published Scorecard report on stdin with the weekly security policy.

Review these floors quarterly against the public results for the exact commit.
Investigate a change in the checks or their definitions before adjusting the policy.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime, timedelta

# Compare each control independently. An increase elsewhere must not mask a drop.
FLOORS = {
    "Dangerous-Workflow": 10,
    "Fuzzing": 10,
    "Pinned-Dependencies": 10,
    "Signed-Releases": 10,
    "Token-Permissions": 10,
}
MAX_SCORE = 10
# The signed publisher runs weekly and on pushes. Allow for scheduling delays.
MAX_AGE = timedelta(days=10)


def check(raw: bytes, head: str, now: datetime) -> list[str]:
    """Return fixed diagnostics only. Remote text must never become Actions commands."""
    try:
        report = json.loads(raw)
        repo = report["repo"]
        if repo["name"] != "github.com/xinp-hub/pydiggs" or repo["commit"] != head:
            return [
                "No matching public report for this master commit. Check the publisher and retry."
            ]
        age = now - datetime.fromisoformat(report["date"])
        if not timedelta(minutes=-5) <= age <= MAX_AGE:
            return ["Report is stale or future dated. Check the weekly Scorecard workflow."]
        entries = report["checks"]
        if not isinstance(entries, list):
            return ["Missing check list."]
        problems = []
        for name, minimum in FLOORS.items():
            values = [item["score"] for item in entries if item["name"] == name]
            if len(values) != 1 or type(values[0]) is not int or not 0 <= values[0] <= MAX_SCORE:
                problems.append(f"{name} has no unique usable score.")
            elif values[0] < minimum:
                problems.append(f"{name} scored {values[0]}/10, below the required {minimum}/10.")
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
        return ["Invalid Scorecard report. Check the public API format."]
    return problems


if __name__ == "__main__":
    findings = check(sys.stdin.buffer.read(), os.environ["GITHUB_SHA"], datetime.now(UTC))
    for finding in findings:
        print(f"::error::{finding}")
    sys.exit(int(bool(findings)))
