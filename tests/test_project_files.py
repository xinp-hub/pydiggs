"""The project files exist, point at each other correctly, and do not contradict the scope.

GOVERNANCE.md, SUPPORT.md, ROADMAP.md and CODE_OF_CONDUCT.md are what an owner or a vendor
reads before depending on pyDIGGS. A link that leads nowhere, or a roadmap that drops one
of the standing decisions, would mislead exactly those readers.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FILES = ("GOVERNANCE.md", "SUPPORT.md", "ROADMAP.md", "CODE_OF_CONDUCT.md", "SECURITY.md")
LINK = re.compile(r"\]\(([^)\s]+)\)")

pytestmark = pytest.mark.skipif(
    not (ROOT / "GOVERNANCE.md").is_file(), reason="not a repository checkout"
)


def _anchors(markdown: str) -> set[str]:
    """The anchors GitHub gives the headings of a Markdown file."""
    anchors = set()
    for heading in re.findall(r"^#{1,6} +(.+?) *$", markdown, re.M):
        slug = re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
        anchors.add(slug)
    return anchors


@pytest.mark.parametrize("name", FILES)
def test_relative_links_lead_to_a_file_and_a_heading_that_exist(name: str) -> None:
    text = (ROOT / name).read_text(encoding="utf-8")
    for target in LINK.findall(text):
        if target.startswith(("https://", "http://", "mailto:")):
            continue
        path, _, anchor = target.partition("#")
        linked = ROOT / path
        assert linked.is_file(), f"{name} links to {path}, which does not exist"
        if anchor:
            assert anchor in _anchors(linked.read_text(encoding="utf-8")), (
                f"{name} links to {target}, but {path} has no such heading"
            )


def test_the_roadmap_repeats_every_standing_decision() -> None:
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    scope = agents.partition("## Scope and standing decisions")[2].partition("\n## ")[0]
    decisions = re.findall(r"^- \*\*(.+?)\*\*", scope, re.M)
    roadmap = (ROOT / "ROADMAP.md").read_text(encoding="utf-8")
    listed = len(
        re.findall(
            r"^- \*\*", roadmap.partition("## Standing decisions")[2].partition("\n## ")[0], re.M
        )
    )
    assert decisions, "AGENTS.md has no standing decisions to compare with"
    assert listed == len(decisions), (
        "ROADMAP.md's standing decisions differ in number from AGENTS.md's: "
        f"{listed} against {len(decisions)}; change both in the same pull request"
    )


def test_support_and_security_agree_on_which_releases_are_fixed() -> None:
    support = (ROOT / "SUPPORT.md").read_text(encoding="utf-8")
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "**Only the newest release.**" in support
    assert "Security fixes land on the latest minor release." in security
    # A version number here goes stale at the next release.
    assert not re.search(r"currently \d+\.\d+", security)


def test_the_code_of_conduct_says_where_to_report() -> None:
    conduct = (ROOT / "CODE_OF_CONDUCT.md").read_text(encoding="utf-8")
    assert "contributor-covenant.org/version/3/0/" in conduct
    assert "xin_peng@outlook.com" in conduct
