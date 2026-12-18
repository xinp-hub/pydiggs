"""Release tags must be signed: the release workflow verifies them against release-signers."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SIGNERS = ROOT / ".github" / "release-signers"
PUBLISH = ROOT / ".github" / "workflows" / "publish.yml"

pytestmark = pytest.mark.skipif(not PUBLISH.is_file(), reason=".github/ is not in this tree")

# principal, namespaces="git", key type, base64 key (an optional comment is not allowed:
# keep the file minimal so a review sees exactly which keys can release).
_LINE = re.compile(
    r'(?P<principal>[^\s"]+) namespaces="git" '
    r"(?P<type>ssh-ed25519|sk-ssh-ed25519@openssh\.com|ecdsa-sha2-nistp256|"
    r"sk-ecdsa-sha2-nistp256@openssh\.com) (?P<key>[A-Za-z0-9+/]+={0,2})"
)


def _keys() -> list[str]:
    lines = SIGNERS.read_text(encoding="utf-8").splitlines()
    return [line for line in lines if line.strip() and not line.startswith("#")]


def test_signers_file_lists_at_least_one_git_key():
    keys = _keys()
    assert keys, ".github/release-signers lists no keys"
    for line in keys:
        assert _LINE.fullmatch(line), f"not an allowed-signers line for git: {line!r}"
    assert len({line.split()[-1] for line in keys}) == len(keys), "a key is listed twice"


def test_release_workflow_verifies_the_tag_before_anything_else():
    text = PUBLISH.read_text(encoding="utf-8")
    guard = text.split("\n  guard:\n", 1)[1].split("\n  already-published:", 1)[0]
    verify = guard.index("verify-tag")
    assert 'gpg.ssh.allowedSignersFile="${signers}"' in guard
    # the signers come from the default branch, not from the commit being released
    assert 'git show "FETCH_HEAD:.github/release-signers"' in guard
    assert "DEFAULT_BRANCH: ${{ github.event.repository.default_branch }}" in guard
    assert 'git cat-file -t "refs/tags/${TAG}")" != "tag"' in guard
    assert verify < guard.index("id: check"), "verify the signature before the version checks"
    assert "TAG: ${{ github.ref_name }}" in guard, "pass the tag through env, not inline"


def test_release_workflow_never_edits_a_published_release():
    """Releases are immutable: a re-run fails instead of uploading to an existing one."""
    text = PUBLISH.read_text(encoding="utf-8")
    assert "gh release upload" not in text
    assert "--clobber" not in text
    create = text.index("gh release create")
    refuse = text.index('gh release view "$GITHUB_REF_NAME"')
    assert refuse < create
    assert "exit 1" in text[refuse:create], "an existing release must stop the run"


def test_only_a_tag_push_publishes_to_pypi():
    """A manual run skips the signature check, so it must never reach PyPI."""
    text = PUBLISH.read_text(encoding="utf-8")
    pypi = text.split("\n  pypi:\n", 1)[1].split("\n  github-release:", 1)[0]
    condition = next(line for line in pypi.splitlines() if line.strip().startswith("if:"))
    assert "github.event_name == 'push'" in condition


def test_rebuild_and_signed_inventory_are_part_of_the_release():
    text = PUBLISH.read_text(encoding="utf-8")
    rebuild = text.split("\n  rebuild:\n", 1)[1].split("\n  testpypi:\n", 1)[0]
    assert rebuild.index("uv build") < rebuild.index("actions/download-artifact@")
    assert "sha256sum dist/* | diff -u" in rebuild
    assert "needs: [guard, build, rebuild]" in text.split("\n  testpypi:\n", 1)[1]
    assert "uv export --locked --no-default-groups --all-extras --format cyclonedx1.5" in text
    assert "./sbom/*.cdx.json" in text.split("inputs: ./dist/", 1)[1].splitlines()[0]
    assert "sbom/*" in text.split("gh release create", 1)[1]


@pytest.mark.parametrize(
    ("workflow", "job", "command"),
    [
        ("js-browser", "vite", "node ../scripts/lock-test-client.mjs"),
        ("js-browser", "nextjs", "node ../scripts/lock-test-client.mjs"),
        ("js-publish", "publish", "npm stage publish"),
    ],
)
def test_npm_consumers_verify_the_packed_tarball(workflow: str, job: str, command: str):
    text = (PUBLISH.parent / f"{workflow}.yml").read_text(encoding="utf-8")
    producer, consumer = text.split(f"\n  {job}:\n", 1)
    assert "tarball: ${{ steps.pack.outputs.tarball }}" in producer
    before, after = consumer.split(command, 1)
    assert "EXPECTED_SHA256: ${{ needs." in before
    if workflow == "js-browser":
        assert after.splitlines()[1].strip() == "npm ci --ignore-scripts"
    else:
        assert '[[ "${digest%% *}" == "$EXPECTED_SHA256" ]]' in before
    assert "${files[0]}" in after.splitlines()[0]


def test_release_audits_and_exports_cannot_update_the_tagged_lock():
    text = PUBLISH.read_text(encoding="utf-8")
    build = text.split("\n  build:\n", 1)[1].split("\n  rebuild:\n", 1)[0]
    commands = [
        line.split()
        for line in build.splitlines()
        if line.strip().startswith(("uv run ", "uv export "))
    ]
    assert len(commands) >= 4
    for command in commands:
        assert command[2] == "--locked", command


def test_manual_dry_run_rebuilds_published_versions_without_publishing():
    """A rehearsal must run both builders even when master still has the last tag's version."""
    yaml = pytest.importorskip("yaml")
    workflow = yaml.load(PUBLISH.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    jobs = workflow["jobs"]
    assert workflow["on"]["workflow_dispatch"]["inputs"]["dry_run"]["default"] == "true"
    assert jobs["build"]["if"] == (
        "needs.guard.outputs.already_published == 'false' "
        "|| (github.event_name == 'workflow_dispatch' && inputs.dry_run)"
    )
    assert jobs["rebuild"]["needs"] == "build"
    assert "if" not in jobs["rebuild"]
    assert workflow["permissions"] == {"contents": "read"}
    for name in ("build", "rebuild"):
        assert "environment" not in jobs[name]
        assert "permissions" not in jobs[name]
    assert jobs["testpypi"]["if"] == (
        "needs.guard.outputs.already_published != 'true' "
        "&& (github.event_name == 'push' || !inputs.dry_run)"
    )
    assert "github.event_name == 'push'" in jobs["pypi"]["if"]
    for name in ("github-release", "container", "mcp-registry"):
        assert "pypi" in jobs[name]["needs"]


def test_release_rehearsal_skips_downstream_writes():
    """A manual Release completion must not deploy Pages, change issues or send mail."""
    yaml = pytest.importorskip("yaml")

    def jobs(filename: str):
        text = (PUBLISH.parent / filename).read_text(encoding="utf-8")
        return yaml.load(text, Loader=yaml.BaseLoader)["jobs"]

    pushed = "github.event.workflow_run.event == 'push'"
    direct = "github.event_name != 'workflow_run'"
    docs = jobs("docs.yml")
    assert docs["build"].get("if") == f"{direct} || {pushed}"
    assert docs["deploy"]["needs"] == "build"
    follow = jobs("js-follow-pydiggs.yml")
    assert follow["check"]["if"] == (
        f"{direct} || ({pushed} && github.event.workflow_run.conclusion == 'success')"
    )
    assert follow["prepare"]["needs"] == "check"
    assert pushed in jobs("newsletter.yml")["announce"]["if"]


@pytest.mark.parametrize(
    ("filename", "job", "group"),
    [
        ("docs.yml", "build", "pages"),
        ("js-follow-pydiggs.yml", "check", "js-follow-pydiggs"),
        ("newsletter.yml", "announce", "newsletter"),
    ],
)
def test_ignored_release_completions_cannot_displace_pending_work(filename, job, group):
    """Concurrency is acquired before a skipped job can protect the real queue."""
    yaml = pytest.importorskip("yaml")
    workflow = yaml.load(
        (PUBLISH.parent / filename).read_text(encoding="utf-8"), Loader=yaml.BaseLoader
    )
    condition = " ".join(workflow["jobs"][job]["if"].split())
    expected = "${{ (" + condition + ") && '" + group + "' || '" + group + "-ignored' }}"
    assert " ".join(workflow["concurrency"]["group"].split()) == expected
    assert workflow["concurrency"]["cancel-in-progress"] == "false"


def test_rehearsal_on_a_tag_cannot_displace_a_pending_release():
    yaml = pytest.importorskip("yaml")
    workflow = yaml.load(PUBLISH.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert workflow["concurrency"]["group"] == (
        "${{ github.event_name == 'workflow_dispatch' && inputs.dry_run "
        "&& 'rehearsal' || 'release' }}-${{ github.ref }}"
    )
