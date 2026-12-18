"""The "Stay updated" sign-up form (docs hook) and the release newsletter draft script."""

from __future__ import annotations

import importlib.util
import io
import json
import urllib.error
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / "scripts" / "mkdocs_hooks.py"
DRAFT = ROOT / ".github" / "scripts" / "newsletter_draft.py"
WORKFLOW = ROOT / ".github" / "workflows" / "newsletter.yml"


def _load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def hooks() -> ModuleType:
    if not HOOKS.is_file():
        pytest.skip("scripts/ is not in this tree")
    return _load(HOOKS, "pydiggs_docs_hooks")


@pytest.fixture(scope="module")
def draft() -> ModuleType:
    if not DRAFT.is_file():
        pytest.skip(".github/ is not in this tree")
    return _load(DRAFT, "pydiggs_newsletter_draft")


# --- docs hook ------------------------------------------------------------------------


def test_stay_updated_page_carries_the_marker(hooks: ModuleType) -> None:
    page = (ROOT / "docs" / "stay-updated.md").read_text(encoding="utf-8")
    assert hooks.NEWSLETTER_MARKER in page


def test_empty_username_renders_a_note_not_a_form(hooks: ModuleType) -> None:
    out = hooks.on_page_markdown(
        f"x\n\n{hooks.NEWSLETTER_MARKER}\n", config={"extra": {"newsletter": {}}}
    )
    assert "<form" not in out
    assert "not open yet" in out


def test_username_renders_a_scriptless_form(hooks: ModuleType) -> None:
    out = hooks.on_page_markdown(
        hooks.NEWSLETTER_MARKER, config={"extra": {"newsletter": {"buttondown": "pydiggs"}}}
    )
    assert 'action="https://buttondown.com/api/emails/embed-subscribe/pydiggs"' in out
    assert 'method="post"' in out
    assert 'type="email"' in out
    assert "<script" not in out
    assert "unsubscribe" in out


def test_pages_without_the_marker_are_untouched(hooks: ModuleType) -> None:
    text = "# Title\n\nbody\n"
    assert hooks.on_page_markdown(text, config={}) == text


@pytest.mark.parametrize("bad", ['x" onfocus="alert(1)', "a/b", "a b", "x" * 65])
def test_a_bad_username_fails_the_build(hooks: ModuleType, bad: str) -> None:
    with pytest.raises(ValueError, match="Buttondown username"):
        hooks.newsletter_block(bad)


# --- newsletter draft script ---------------------------------------------------------

CHANGELOG = """\
# Changelog

## [Unreleased]

### Added
- Something unreleased.

## [1.6.0] - 2027-01-01

### Added
- Read API.

## [1.5.0] - 2026-11-09

### Added
- Older.
"""


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("v1.6.0", ("1.6.0", True)),
        ("v2.0.0", ("2.0.0", True)),
        ("v1.6.1", ("1.6.1", False)),
        ("v1.7.0rc1", ("1.7.0rc1", False)),
    ],
)
def test_parse_version(draft: ModuleType, tag: str, expected: tuple[str, bool]) -> None:
    assert draft.parse_version(tag) == expected


def test_parse_version_rejects_a_branch_name(draft: ModuleType) -> None:
    with pytest.raises(ValueError, match="not a release tag"):
        draft.parse_version("master")


def test_release_notes_is_one_section(draft: ModuleType) -> None:
    notes = draft.release_notes(CHANGELOG, "1.6.0")
    assert notes == "### Added\n- Read API."


def test_release_notes_missing_section(draft: ModuleType) -> None:
    with pytest.raises(LookupError):
        draft.release_notes(CHANGELOG, "9.9.9")


def test_email_without_a_time_is_a_draft(draft: ModuleType) -> None:
    email = draft.build_email("1.6.0", "### Added\n- Read API.")
    assert email["status"] == "draft"
    assert email["subject"] == "pyDIGGS 1.6.0 released"
    assert "- Read API." in email["body"]
    assert "releases/tag/v1.6.0" in email["body"]


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("docs/http-api.md", "https://xinp-hub.github.io/pydiggs/http-api/"),
        ("docs/usage.md#schema", "https://xinp-hub.github.io/pydiggs/usage/#schema"),
        ("docs/index.md", "https://xinp-hub.github.io/pydiggs/"),
        ("./SECURITY.md", "https://github.com/xinp-hub/pydiggs/blob/v1.6.0/SECURITY.md"),
        (
            "examples/browser-worker",
            "https://github.com/xinp-hub/pydiggs/blob/v1.6.0/examples/browser-worker",
        ),
        ("https://pypi.org/project/pydiggs/", "https://pypi.org/project/pydiggs/"),
        ("mailto:a@example.org", "mailto:a@example.org"),
        ("#added", "#added"),
    ],
)
def test_absolute_url(draft: ModuleType, target: str, expected: str) -> None:
    assert draft.absolute_url(target, "1.6.0") == expected


def test_email_has_no_relative_links(draft: ModuleType) -> None:
    notes = (
        "- See [HTTP API](docs/http-api.md) and [Stdio sidecar](docs/sidecar.md).\n"
        '- The [policy](SECURITY.md "Security") and [PyPI](https://pypi.org/).'
    )
    body = draft.build_email("1.6.0", notes)["body"]
    assert "[HTTP API](https://xinp-hub.github.io/pydiggs/http-api/)" in body
    assert "[Stdio sidecar](https://xinp-hub.github.io/pydiggs/sidecar/)" in body
    assert '(https://github.com/xinp-hub/pydiggs/blob/v1.6.0/SECURITY.md "Security")' in body
    assert "[PyPI](https://pypi.org/)" in body
    assert "](docs/" not in body


NOTES = """\
### Added

- **The `results` frame says where a
  test was made.** Detail.
- **A [guide](docs/agents.md) for agents.** Detail.
- **AGS4 files read faster.** Detail.

### Fixed

- A fix without a lead.
"""


def test_the_subject_names_the_first_change_as_plain_text(draft: ModuleType) -> None:
    email = draft.build_email("1.6.0", NOTES)
    assert email["subject"] == "pyDIGGS 1.6.0: The results frame says where a test was made"


def test_a_subject_too_long_for_an_inbox_or_without_a_lead_is_the_plain_one(
    draft: ModuleType,
) -> None:
    long = f"- **{'word ' * 30}.** Detail."
    assert draft.subject("1.6.0", long) == "pyDIGGS 1.6.0 released"
    assert draft.subject("1.6.0", "### Added\n- Read API.") == "pyDIGGS 1.6.0 released"
    assert len(draft.subject("1.6.0", NOTES)) <= draft.SUBJECT_LIMIT


def test_a_first_entry_without_a_lead_keeps_the_plain_subject(draft: ModuleType) -> None:
    notes = "### Added\n\n- `x` (preview): no lead.\n\n### Changed\n\n- **A later change.** y\n"
    email = draft.build_email("1.6.0", notes)
    assert email["subject"] == "pyDIGGS 1.6.0 released"
    # The lead the subject does not name is in the preview instead.
    assert email["body"].startswith(
        "pyDIGGS 1.6.0 is on PyPI. Also in this release: a later change."
    )


def test_a_lead_too_long_for_the_subject_goes_in_the_preview(draft: ModuleType) -> None:
    lead = "Word " + "word " * 25
    assert draft.opening("1.6.0", f"- **{lead}.** Detail.") == (
        f"pyDIGGS 1.6.0 is on PyPI. Also in this release: {draft.plain(lead.lower())}."
    )


def test_the_preview_line_adds_the_other_changes_without_markdown(draft: ModuleType) -> None:
    first = draft.build_email("1.6.0", NOTES)["body"].split("\n\n", 1)[0]
    assert first == (
        "pyDIGGS 1.6.0 is on PyPI. Also in this release: "
        "a guide for agents; AGS4 files read faster."
    )
    assert draft.opening("1.6.0", "### Added\n- Read API.") == "pyDIGGS 1.6.0 is on PyPI."


def test_the_body_reads_as_news_not_a_changelog(draft: ModuleType) -> None:
    body = draft.build_email("1.6.0", NOTES)["body"]
    assert "```\npip install --upgrade pydiggs==1.6.0\n```" in body
    assert "## What changed in 1.6.0" in body
    assert "### New\n" in body
    assert "### Added" not in body
    assert "### Fixed\n" in body
    assert "[guide](https://xinp-hub.github.io/pydiggs/agents/)" in body


def test_the_footer_links_say_where_they_go_and_why_the_email_came(draft: ModuleType) -> None:
    footer = draft.build_email("1.6.0", NOTES)["body"].rsplit("---\n", 1)[1]
    assert (
        "[Release notes for pyDIGGS 1.6.0 on GitHub]"
        "(https://github.com/xinp-hub/pydiggs/releases/tag/v1.6.0)"
    ) in footer
    assert "[pyDIGGS documentation](https://xinp-hub.github.io/pydiggs/)" in footer
    assert (
        "[Ask a question or report a problem](https://github.com/xinp-hub/pydiggs/issues)"
    ) in footer
    # No URL stands as its own link text.
    assert ": https://" not in footer
    assert "because you signed up for pyDIGGS release emails" in footer
    assert "unsubscribe" in footer


@pytest.mark.parametrize(
    "earlier", ["pyDIGGS 1.6.0 released", "pyDIGGS 1.6.0: The results frame says where"]
)
def test_a_rerun_finds_the_announcement_under_either_subject(
    draft: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, earlier: str
) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(
        "## [1.6.0] - 2027-01-01\n\n### Added\n\n- **The results frame says where.** x\n",
        encoding="utf-8",
    )
    page = {"results": [{"subject": earlier}], "next": None}
    sent = _buttondown(monkeypatch, draft, [], [page])
    assert draft.main(["v1.6.0", "--send-after", "12", "--changelog", str(changelog)]) == 0
    assert sent == []


def test_patch_and_pre_releases_are_skipped(
    draft: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(CHANGELOG, encoding="utf-8")
    for tag in ("v1.6.1", "v1.7.0rc1"):
        assert draft.main([tag, "--changelog", str(changelog)]) == 0
    out = capsys.readouterr().out
    assert "patch release" in out
    assert "pre-release" in out


def test_dry_run_prints_the_draft(
    draft: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(CHANGELOG, encoding="utf-8")
    assert draft.main(["v1.6.0", "--dry-run", "--changelog", str(changelog)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "draft"


def test_missing_api_key_fails(
    draft: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(CHANGELOG, encoding="utf-8")
    monkeypatch.delenv("BUTTONDOWN_API_KEY", raising=False)
    assert draft.main(["v1.6.0", "--changelog", str(changelog)]) == 2


def test_a_scheduled_email_names_the_minute_in_utc(draft: ModuleType) -> None:
    when = datetime(2026, 12, 3, 11, 6, 42, tzinfo=UTC)
    email = draft.build_email("1.6.0", "### Added\n- Read API.", when)
    assert email["status"] == "scheduled"
    assert email["publish_date"] == "2026-12-03T11:06:00Z"


class _Reply(io.BytesIO):
    def __enter__(self) -> _Reply:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _buttondown(
    monkeypatch: pytest.MonkeyPatch,
    draft: ModuleType,
    replies: list[object],
    pages: list[object] | None = None,
) -> list[dict[str, str]]:
    """Answer each POST with the next reply: a status to echo, or an exception to raise.

    Each GET of the email list gets the next of ``pages`` (by default one empty page): a
    page to return, or an exception to raise.
    """
    sent: list[dict[str, str]] = []
    listing = [{"results": [], "next": None}] if pages is None else pages

    def urlopen(request: object, timeout: float) -> _Reply:
        if request.get_method() == "GET":  # type: ignore[attr-defined]
            page = listing.pop(0)
            if isinstance(page, Exception):
                raise page
            return _Reply(json.dumps(page).encode())
        body = json.loads(request.data)  # type: ignore[attr-defined]
        sent.append(body)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return _Reply(json.dumps({"id": f"e{len(sent)}", "status": reply}).encode())

    monkeypatch.setattr(draft.urllib.request, "urlopen", urlopen)
    monkeypatch.setenv("BUTTONDOWN_API_KEY", "test")
    return sent


def _changelog(tmp_path: Path) -> str:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(CHANGELOG, encoding="utf-8")
    return str(changelog)


def test_send_after_schedules_and_says_when(
    draft: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sent = _buttondown(monkeypatch, draft, ["scheduled"])
    args = ["v1.6.0", "--send-after", "12", "--changelog", _changelog(tmp_path)]
    assert draft.main(args) == 0
    assert [email["status"] for email in sent] == ["scheduled"]
    due = datetime.fromisoformat(sent[0]["publish_date"])
    assert 11.9 < (due - datetime.now(UTC)).total_seconds() / 3600 <= 12
    assert f"go out at {sent[0]['publish_date']}" in capsys.readouterr().out


def test_a_refused_schedule_falls_back_to_a_draft(
    draft: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    refused = urllib.error.HTTPError("u", 400, "Bad Request", {}, io.BytesIO(b"{}"))  # type: ignore[arg-type]
    sent = _buttondown(monkeypatch, draft, [refused, "draft"])
    args = ["v1.6.0", "--send-after", "12", "--changelog", _changelog(tmp_path)]
    assert draft.main(args) == 0
    assert [email["status"] for email in sent] == ["scheduled", "draft"]
    assert "publish_date" not in sent[1]
    out = capsys.readouterr().out
    assert "::warning::" in out
    assert "Created Buttondown draft" in out


@pytest.mark.parametrize("status", ["about_to_send", "draft"])
def test_any_other_status_than_asked_fails_loudly(
    draft: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    sent = _buttondown(monkeypatch, draft, [status])
    args = ["v1.6.0", "--send-after", "12", "--changelog", _changelog(tmp_path)]
    with pytest.raises(RuntimeError, match="check it in Buttondown now"):
        draft.main(args)
    assert len(sent) == 1  # never a second email


@pytest.mark.parametrize("hours", ["0", "0.5", "169", "-3"])
def test_send_after_must_leave_time_to_stop_it(
    draft: ModuleType, tmp_path: Path, hours: str
) -> None:
    with pytest.raises(SystemExit):
        draft.main(["v1.6.0", "--send-after", hours, "--changelog", _changelog(tmp_path)])


@pytest.mark.parametrize("send_after", [["--send-after", "12"], []])
def test_a_rerun_creates_nothing_when_the_announcement_exists(
    draft: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    send_after: list[str],
) -> None:
    pages: list[object] = [
        {"results": [{"subject": "pyDIGGS 1.5.0 released"}], "next": f"{draft.API}?page=2"},
        {"results": [{"subject": "pyDIGGS 1.6.0 released", "status": "sent"}], "next": None},
    ]
    sent = _buttondown(monkeypatch, draft, [], pages)
    assert draft.main(["v1.6.0", *send_after, "--changelog", _changelog(tmp_path)]) == 0
    assert sent == []
    assert "nothing created" in capsys.readouterr().out


@pytest.mark.parametrize(
    "page",
    [
        urllib.error.URLError("unreachable"),
        {"emails": []},
        {"results": [], "next": "https://example.org/v1/emails?page=2"},
    ],
    ids=["unreachable", "unexpected shape", "next page elsewhere"],
)
def test_an_unknown_history_only_ever_gives_a_draft(
    draft: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, page: object
) -> None:
    sent = _buttondown(monkeypatch, draft, ["draft"], [page])
    args = ["v1.6.0", "--send-after", "12", "--changelog", _changelog(tmp_path)]
    assert draft.main(args) == 0
    assert [email["status"] for email in sent] == ["draft"]
    assert "publish_date" not in sent[0]


def test_a_patch_release_is_not_scheduled(
    draft: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = _buttondown(monkeypatch, draft, [])
    args = ["v1.6.1", "--send-after", "12", "--changelog", _changelog(tmp_path)]
    assert draft.main(args) == 0
    assert sent == []


def test_workflow_schedules_never_sends_and_keeps_the_secret_in_an_environment() -> None:
    if not WORKFLOW.is_file():
        pytest.skip(".github/ is not in this tree")
    text = WORKFLOW.read_text(encoding="utf-8")
    # After a release the email waits 12 hours; nothing asks for an immediate send.
    assert "github.event_name == 'workflow_run' && '12'" in text
    assert "about_to_send" not in text
    assert "environment: newsletter" in text
    assert "permissions:\n  contents: read" in text
    assert "persist-credentials: false" in text
    assert "--dry-run" not in text
    assert "send-draft" not in text
    # The changelog comes from the release commit, not the default branch.
    assert "github.event.workflow_run.head_sha" in text
    assert text.count("actions/checkout@") == 1
    assert "ref: ${{ github.sha }}" in text
    assert "contents/CHANGELOG.md?ref=$commit" in text
    assert '--changelog "$RUNNER_TEMP/release-changelog.md"' in text
