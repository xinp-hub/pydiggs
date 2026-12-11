"""The issue forms are valid, ask for what a report needs, and keep data out of public view.

GitHub shows no error for a form it cannot read: the form is just missing from the "New
issue" page. These checks are what GitHub's form schema requires, plus the two things the
project wants every reporter to see.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / ".github" / "ISSUE_TEMPLATE"
FORMS = sorted(p for p in TEMPLATES.glob("*.yml") if p.name != "config.yml")
#: Labels that exist in the repository; a form naming any other label is filed without it.
LABELS = frozenset({"bug", "enhancement", "question", "documentation"})
INPUT_TYPES = frozenset({"input", "textarea", "dropdown", "checkboxes"})

pytestmark = pytest.mark.skipif(not FORMS, reason="not a repository checkout")


def _load(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"{path.name} is not a mapping"
    return data


def test_there_is_a_form_for_each_kind_of_report() -> None:
    assert {p.stem for p in FORMS} == {"bug", "finding", "feature", "question"}


@pytest.mark.parametrize("path", FORMS, ids=lambda p: p.name)
def test_form_has_what_github_requires(path: Path) -> None:
    form = _load(path)
    assert form["name"] and form["description"]
    assert set(form["labels"]) <= LABELS
    body = form["body"]
    ids = [item["id"] for item in body if item["type"] in INPUT_TYPES]
    assert ids, "a form needs at least one field that is not markdown"
    assert len(ids) == len(set(ids)), "field ids must be unique within a form"
    for item in body:
        assert item["type"] in INPUT_TYPES | {"markdown"}
        if item["type"] == "markdown":
            assert item["attributes"]["value"].strip()
        else:
            assert item["attributes"]["label"].strip()
        if item["type"] == "dropdown":
            options = item["attributes"]["options"]
            assert len(options) == len(set(options)) >= 2


@pytest.mark.parametrize("path", FORMS, ids=lambda p: p.name)
def test_form_warns_against_confidential_data_where_a_file_may_be_pasted(path: Path) -> None:
    form = _load(path)
    if path.stem == "feature":
        return
    intro = " ".join(
        item["attributes"]["value"] for item in form["body"] if item["type"] == "markdown"
    )
    assert "confidential project data" in intro
    assert "public" in intro


def test_a_report_about_pydiggs_asks_for_its_version() -> None:
    for stem in ("bug", "finding"):
        form = _load(TEMPLATES / f"{stem}.yml")
        version = next(item for item in form["body"] if item.get("id") == "version")
        assert version["validations"]["required"] is True


def test_blank_issues_are_off_and_security_reports_go_to_advisories() -> None:
    config = _load(TEMPLATES / "config.yml")
    assert config["blank_issues_enabled"] is False
    urls = [link["url"] for link in config["contact_links"]]
    assert "https://github.com/xinp-hub/pydiggs/security/advisories/new" in urls
    for link in config["contact_links"]:
        assert link["name"] and link["about"] and link["url"].startswith("https://")
