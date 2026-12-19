"""Exercise privileged workflow decisions with synthetic events and an offline GitHub stub."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
pytestmark = pytest.mark.skipif(not WORKFLOWS.exists(), reason="repository workflows only")


def _step(workflow: str, job: str, name: str) -> str:
    yaml = pytest.importorskip("yaml")
    data = yaml.safe_load((WORKFLOWS / workflow).read_text(encoding="utf-8"))
    return next(step["run"] for step in data["jobs"][job]["steps"] if step.get("name") == name)


def _shell(script: str, tmp_path: Path, **values: str) -> int:
    # On Windows use Git Bash, whose MSYS runtime translates the native PATH.
    # The Windows system bash launcher can point at an unconfigured WSL distro.
    git = shutil.which("git")
    bash = shutil.which("bash")
    if os.name == "nt" and git:
        bash = shutil.which("bash", path=str(Path(git).parents[1] / "bin"))
    jq = shutil.which("jq")
    if not bash or not jq:
        pytest.skip("workflow simulation needs bash and jq")
    search = [str(Path(jq).parent), str(Path(bash).parent), os.defpath]
    if os.name == "nt":
        search.insert(0, str(Path(bash).parents[1] / "usr" / "bin"))
    # Only trusted, in-tree shell fragments. No GitHub credentials or network access.
    return subprocess.run(  # noqa: S603
        [bash, "-c", script],
        cwd=tmp_path,
        env={
            **{key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ},
            "PATH": os.pathsep.join(search),
            "RUNNER_TEMP": ".",
            "GH_REPO": "owner/package",
            **values,
        },
        check=False,
    ).returncode


@pytest.mark.parametrize(
    ("tag", "commit", "sha", "immutable", "success"),
    [
        ("v1.2.0", "a" * 40, "a" * 40, True, True),
        ("v1.2.0", "a" * 40, "b" * 40, True, False),
        ("v1.2.0", "a" * 40, "a" * 40, False, False),
        ("v1.2.0", "z" * 40, "z" * 40, True, False),
        ("v1.2.0/other", "a" * 40, "a" * 40, True, False),
    ],
)
def test_newsletter_release_identity(tmp_path, *, tag, commit, sha, immutable, success):
    script = _step("newsletter.yml", "announce", "Read the immutable release changelog")
    stub = r"""
    gh() {
      case "$2" in
        */releases/tags/"$TAG") echo "$RELEASE" ;;
        */commits/refs/tags/"$TAG") echo "$COMMIT" ;;
        */contents/CHANGELOG.md\?ref="$COMMIT") echo '{"type":"file","encoding":"base64","path":"CHANGELOG.md","content":"b2\r\ns=\r\n"}' ;;
        *) return 1 ;;
      esac
    }
    """
    status = _shell(
        stub + script,
        tmp_path,
        RELEASE=json.dumps({"tag_name": tag, "draft": False, "immutable": immutable}),
        GITHUB_EVENT_NAME="workflow_run",
        COMMIT=commit,
        TAG=tag,
        RELEASE_SHA=sha,
    )
    assert (status == 0) == success
    result = tmp_path / "release-changelog.md"
    assert result.exists() == success
    if success:
        assert result.read_bytes() == b"ok"


@pytest.mark.parametrize(
    "change",
    [
        {},
        {"draft": True},
        {"labels": None},
        {"head": {}},
        {"base": {"sha": "base", "ref": "different"}},
        {"state": "closed"},
        {"labels": [{"name": "Hold"}]},
        {"base": {"sha": "old", "ref": "master"}},
        {"head": {"sha": "head", "repo": {"full_name": "other/fork"}}},
    ],
)
def test_revalidate_policy_before_and_after_approval(tmp_path, change):
    script = _step(
        "merge-policy.yml",
        "decide",
        "Approve the judged commit and enable auto-merge, or withdraw both",
    )
    start = script.index("still_eligible()")
    end = script.index('if [ "$eligible"', start)
    assert script.count("! still_eligible") == 2
    event = {
        "state": "open",
        "draft": False,
        "base": {"sha": "base", "ref": "master"},
        "head": {"sha": "head", "repo": {"full_name": "owner/package"}},
        "labels": [],
        **change,
    }
    status = _shell(
        'gh() { echo "$EVENT"; }\n' + script[start:end] + "\nstill_eligible",
        tmp_path,
        PR="1",
        EVENT=json.dumps(event),
        TARGET="master",
        POLICY_SHA="base",
        HEAD_SHA="head",
    )
    assert (status == 0) == (not change)


def test_only_base_is_checked_out_for_policy_and_review():
    yaml = pytest.importorskip("yaml")
    jobs = yaml.safe_load((WORKFLOWS / "merge-policy.yml").read_text(encoding="utf-8"))["jobs"]
    for key in ("classify", "review"):
        job = jobs[key]
        assert set(job["permissions"].values()) == {"read"}
        checkouts = [
            s["with"] for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@")
        ]
        assert len(checkouts) == 1
        assert checkouts[0]["ref"] == "${{ github.sha }}"
        assert checkouts[0]["persist-credentials"] is False
        assert "FETCH_HEAD^{commit}" in str(job)
    assert "secrets." not in str(jobs["classify"])
    assert "--no-inspection" in str(jobs["classify"])
    assert '--base-ref "$HEAD_SHA"' in str(jobs["classify"])


@pytest.mark.parametrize(
    ("tier", "classified", "reviewed", "approved", "expected"),
    [
        ("1", "success", "success", "true", True),
        ("1", "success", "failure", "true", False),
        ("1", "success", "skipped", "true", False),
        ("1", "success", "cancelled", "true", False),
        ("1", "success", "success", "false", False),
        ("1", "failure", "success", "true", False),
        ("0", "success", "skipped", "", True),
        ("2", "success", "success", "true", False),
    ],
)
def test_review_job_must_succeed(tmp_path, *, tier, classified, reviewed, approved, expected):
    yaml = pytest.importorskip("yaml")
    jobs = yaml.safe_load((WORKFLOWS / "merge-policy.yml").read_text(encoding="utf-8"))["jobs"]
    act = next(s for s in jobs["decide"]["steps"] if s.get("id") == "act")
    assert act["env"]["REVIEWED"] == "${{ needs.review.result }}"
    script = act["run"]
    decision = script[script.index("eligible=false") : script.index('if [ -z "${GH_TOKEN')]
    status = _shell(
        decision + '\n[ "$eligible" = "$EXPECTED" ]',
        tmp_path,
        TIER=tier,
        CLASSIFIED=classified,
        REVIEWED=reviewed,
        APPROVED=approved,
        EXPECTED=str(expected).lower(),
    )
    assert status == 0
