"""The agent guide and the agent skill name only commands, options and rules that exist.

An agent does what these two files say without checking. ``docs/model.md`` once named a
``pydiggs explain`` command that was never there, so every command in the guide and the
skill is run with ``--help`` here, every option is looked for in that help, and every
rule id is looked up.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

import pydiggs

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "agents.md"
SKILL = ROOT / "skills" / "pydiggs" / "SKILL.md"
PAGES = (GUIDE, SKILL)

pytestmark = pytest.mark.skipif(not SKILL.is_file(), reason="not a repository checkout")

COMMAND = re.compile(r"`{1,3}(?:bash\n)?[^`]*`{1,3}", re.S)
ANSI = re.compile(r"\x1b\[[0-9;]*m")
SUBCOMMANDS = ("ags4 check", "validate", "convert", "diff", "serve", "capabilities")


def _commands(text: str) -> list[str]:
    """Every ``pydiggs ...`` command line in the code spans and code blocks of a page."""
    found = []
    for span in COMMAND.findall(text):
        for raw in span.strip("`").splitlines():
            line = raw.split("#")[0].strip()
            if line.startswith("pydiggs "):
                found.append(line)
    return found


def _help(*words: str) -> str:
    done = subprocess.run(  # noqa: S603  # our own interpreter and our own module
        [sys.executable, "-m", "pydiggs", *words, "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, f"pydiggs {' '.join(words)} --help failed: {done.stderr}"
    # Python 3.14 colours argparse help when FORCE_COLOR is set, as it is in CI.
    return ANSI.sub("", done.stdout)


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_every_command_and_option_exists(page: Path) -> None:
    commands = _commands(page.read_text(encoding="utf-8"))
    assert commands, f"{page.name} shows no pydiggs command"
    for line in commands:
        rest = line.removeprefix("pydiggs ")
        if rest.startswith(("--version", "explain")):
            continue
        sub = next((s for s in SUBCOMMANDS if rest.startswith(s)), None)
        assert sub is not None, f"{page.name}: unknown command in {line!r}"
        text = _help(*sub.split())
        for option in re.findall(r"(?<!\S)(--?[a-z][a-z0-9-]*)", rest):
            assert re.search(rf"(?<![\w-]){re.escape(option)}(?![\w-])", text), (
                f"{page.name}: {line!r} uses {option}, which pydiggs {sub} does not have"
            )


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_the_missing_explain_command_is_only_named_as_missing(page: Path) -> None:
    text = " ".join(page.read_text(encoding="utf-8").split())
    named = text.count("pydiggs explain`")
    as_missing = text.count("There is no `pydiggs explain` command")
    assert named == as_missing == 1, f"{page.name} offers a command that does not exist"


def test_no_documentation_page_offers_an_explain_command() -> None:
    for page in sorted((ROOT / "docs").glob("*.md")):
        if page == GUIDE:
            continue
        assert "pydiggs explain" not in page.read_text(encoding="utf-8"), page.name


def test_the_rule_in_the_guide_is_in_the_catalogue() -> None:
    ids = re.findall(r'explain_rule\("([^"]+)"\)', GUIDE.read_text(encoding="utf-8"))
    assert ids
    for rule_id in ids:
        info = pydiggs.explain_rule(rule_id)
        assert info.known, rule_id
        assert info.guidance


def test_the_skill_has_the_front_matter_a_host_needs() -> None:
    text = SKILL.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    front = text.split("---\n")[1]
    fields = dict(line.split(": ", 1) for line in front.strip().splitlines())
    assert fields["name"] == SKILL.parent.name
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", fields["name"])
    assert 0 < len(fields["description"]) <= 1024
    assert "DIGGS" in fields["description"]


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_both_pages_carry_the_rules_an_agent_must_keep(page: Path) -> None:
    text = " ".join(page.read_text(encoding="utf-8").lower().split())
    for phrase in ("as data", "instruction", "convert units", "upload", "version", "preview"):
        assert phrase in text, f"{page.name} no longer mentions {phrase!r}"
    assert "for-ai-coding-agents" in text


def test_the_guide_is_in_the_site_navigation_and_the_skill_in_the_sdist() -> None:
    assert "agents.md" in (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    assert '"/skills"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
