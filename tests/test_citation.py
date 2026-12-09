"""CITATION.cff describes the newest release, and the docs point at what exists.

GitHub's "Cite this repository" and Zenodo read ``CITATION.cff``. A release that bumps
``__version__`` and the changelog but not this file would hand out a citation for the
previous version, so the three are compared here.
"""

from __future__ import annotations

import re
from pathlib import Path

import pydiggs

ROOT = Path(__file__).resolve().parents[1]
CITATION = ROOT / "CITATION.cff"


def _field(name: str) -> str:
    """The value of a top-level scalar field of CITATION.cff, without its quotes."""
    found = re.search(
        rf"^{re.escape(name)}:[ \t]*(.+?)[ \t]*$", CITATION.read_text(encoding="utf-8"), re.M
    )
    assert found, f"CITATION.cff has no top-level {name!r}"
    return found.group(1).strip("\"'")


def test_citation_names_the_current_version():
    assert _field("version") == pydiggs.__version__, (
        "CITATION.cff: set version (and date-released) to the release being made"
    )


def test_citation_date_is_the_release_date_in_the_changelog():
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    heading = re.search(
        rf"^## \[{re.escape(pydiggs.__version__)}\] - (\d{{4}}-\d{{2}}-\d{{2}})$", changelog, re.M
    )
    assert heading, f"CHANGELOG.md has no dated heading for {pydiggs.__version__}"
    assert _field("date-released") == heading.group(1)


def test_citation_has_what_github_and_zenodo_need():
    text = CITATION.read_text(encoding="utf-8")
    assert _field("cff-version") == "1.2.0"
    assert _field("type") == "software"
    assert _field("title") == "pyDIGGS"
    assert _field("license") == "Apache-2.0"
    assert _field("repository-code") == "https://github.com/xinp-hub/pydiggs"
    assert re.search(r"^authors:\n  - family-names: Peng\n    given-names: Xin$", text, re.M)


def test_the_badges_the_credit_page_links_to_exist():
    page = (ROOT / "docs" / "credit.md").read_text(encoding="utf-8")
    names = set(re.findall(r"assets/badges/([\w-]+\.svg)", page))
    assert names == {"built-with-pydiggs.svg", "validated-with-pydiggs.svg"}
    for name in names:
        svg = (ROOT / "docs" / "assets" / "badges" / name).read_text(encoding="utf-8")
        assert svg.startswith("<svg ") and "<title>" in svg
