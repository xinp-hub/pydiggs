"""Challenges and evidence of suite 1.0-beta.3 are still graded as that suite graded them.

The fixtures under ``fixtures/conformance/suite-1.0-beta.3`` were written by pyDIGGS 1.19.0,
whose suite was 1.0-beta.3, before suite 1.0-beta.4: for every family, the evidence of the
reference file graded as an export and of the right answers to the import challenge (seed
``demo``), and for three families the evidence of a pairwise import challenge made from
that export, with the export itself. Suite 1.0-beta.4 changed three things a 1.0-beta.3
grading must not see: the ``in-situ-strength`` title, monitoring on wells, and the
``file.*`` questions of a pairwise challenge.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from pydiggs import conformance
from pydiggs.conformance import _challenge

FIXTURES = Path(__file__).parent / "fixtures" / "conformance" / "suite-1.0-beta.3"
SUITE = "1.0-beta.3"
#: The families of pyDIGGS 1.19.0. The grouting and geophysics classes joined suite
#: 1.0-beta.4 later and have no fixture of 1.0-beta.3.
FAMILIES = sorted({c.family for c in conformance.classes()} - {"grouting", "geophysics"})
PAIRWISE = ("in-situ-strength", "monitoring", "spt")
#: What a later release writes differently in the same evidence: its own name and the
#: evidence schema it writes.
RELEASE_PARTS = ("$schema", "schema_version", "tool")


def _fixture(name: str) -> dict[str, Any]:
    loaded = json.loads((FIXTURES / name).read_text("utf-8"))
    assert loaded["suite_version"] == SUITE and loaded["tool"]["version"] == "1.19.0"
    return dict(loaded)


def _challenge_of(family: str, direction: str) -> conformance.Challenge:
    info = conformance.class_info(f"{family}-{direction}")
    return _challenge._make(info, "Demo", "1", "demo", SUITE)


def _same(fresh: dict[str, Any], written: dict[str, Any]) -> None:
    """``fresh`` is ``written`` but for what names the release that wrote it."""
    assert {k: v for k, v in fresh.items() if k not in RELEASE_PARTS} == {
        k: v for k, v in written.items() if k not in RELEASE_PARTS
    }


def test_every_family_has_its_fixtures() -> None:
    assert len(FAMILIES) == 9
    for family in FAMILIES:
        for kind in ("export.evidence.json", "import.evidence.json", "import.answers.csv"):
            assert (FIXTURES / f"{family}-{kind}").is_file()


@pytest.mark.parametrize("family", FAMILIES)
def test_export_evidence_of_suite_1_0_beta_3_is_reproduced(family: str) -> None:
    evidence = _fixture(f"{family}-export.evidence.json")
    challenge = _challenge_of(family, "export")
    assert challenge.manifest["suite_version"] == challenge.suite_version == SUITE
    outcome = conformance.verify(evidence, challenge, challenge.reference())
    # The submission is a file pyDIGGS writes, and a later release may write the same data
    # with other bytes; everything graded is compared.
    assert set(outcome.differences) <= {"submission"}, outcome.differences
    assert outcome.result.suite_version == SUITE
    assert outcome.result.challenge_id == evidence["challenge"]["id"]
    assert outcome.result.to_dict()["class"] == evidence["class"]


@pytest.mark.parametrize("family", PAIRWISE)
def test_an_export_of_suite_1_0_beta_3_grades_to_the_same_document(family: str) -> None:
    xml = (FIXTURES / f"{family}-export.xml").read_bytes()
    evidence = _fixture(f"{family}-export.evidence.json")
    challenge = _challenge_of(family, "export")
    assert conformance.verify(evidence, challenge, xml).ok
    _same(conformance.grade(challenge, xml).to_dict(), evidence)


def test_the_monitoring_file_of_suite_1_0_beta_3_is_unchanged() -> None:
    # Suite 1.0-beta.3 puts its piezometers on boreholes; 1.0-beta.4 on wells.
    challenge = _challenge_of("monitoring", "export")
    assert challenge.reference() == (FIXTURES / "monitoring-export.xml").read_bytes()
    assert b"<Well " not in challenge.reference()
    assert [t.name for t in challenge.dataset().tables] == [
        "project",
        "locations",
        "piezometers",
        "readings",
    ]
    current = conformance.new("monitoring-export", product="Demo", version="1", seed="demo")
    assert b"<Well " in current.reference()


@pytest.mark.parametrize("family", FAMILIES)
def test_import_evidence_of_suite_1_0_beta_3_is_reproduced(family: str) -> None:
    evidence = _fixture(f"{family}-import.evidence.json")
    answers = (FIXTURES / f"{family}-import.answers.csv").read_bytes()
    challenge = _challenge_of(family, "import")
    assert conformance.verify(evidence, challenge, answers).ok
    _same(conformance.grade(challenge, answers).to_dict(), evidence)


def _pairwise_folder(family: str, folder: Path) -> Path:
    """The pairwise import challenge of suite 1.0-beta.3, with the export it was made from."""
    evidence = _fixture(f"{family}-import.pairwise.evidence.json")
    source = conformance.SourceExport.from_dict(evidence["source_export"])
    xml = (FIXTURES / f"{family}-export.xml").read_bytes()
    info = conformance.class_info(f"{family}-import")
    made = _challenge._make(info, "Viewer", "7", "demo", SUITE, source=source, exported=xml)
    return made.write(folder)


@pytest.mark.parametrize("family", PAIRWISE)
def test_pairwise_evidence_of_suite_1_0_beta_3_is_reproduced(family: str, tmp_path: Path) -> None:
    evidence = _fixture(f"{family}-import.pairwise.evidence.json")
    answers = (FIXTURES / f"{family}-import.pairwise.answers.csv").read_bytes()
    folder = _pairwise_folder(family, tmp_path / "pair")
    loaded = conformance.load(folder)  # the export is graded again, by 1.0-beta.3's rules
    assert "file." not in loaded.files["answers.csv"].decode()
    assert conformance.verify(evidence, folder, answers).ok
    fresh = conformance.grade(folder, answers).to_dict()
    assert [s["id"] for s in fresh["stages"]] == ["core", "values", "robustness"]
    _same(fresh, evidence)


def test_the_in_situ_strength_title_of_suite_1_0_beta_3_is_kept() -> None:
    old = "Vane, pressuremeter, dilatometer and penetrometer tests"
    for direction in ("export", "import"):
        evidence = _fixture(f"in-situ-strength-{direction}.evidence.json")
        assert evidence["class"]["title"] == f"{old}: {direction}"
        assert _challenge_of("in-situ-strength", direction).info.title == f"{old}: {direction}"
    current = conformance.class_info("in-situ-strength-export")
    assert current.title == "Vane, dilatometer and penetrometer tests: export"
    family = next(f for f in conformance.families() if f.id == "in-situ-strength")
    assert "pressuremeter" not in family.title.casefold()
    assert "PressuremeterTest" not in family.elements
    made = conformance.new("in-situ-strength-export", product="Demo", version="1", seed="demo")
    assert made.info.title == current.title


def test_a_new_challenge_is_of_suite_1_0_beta_4_and_both_older_suites_still_grade() -> None:
    assert conformance.SUITE_VERSION == "1.0-beta.4"
    assert conformance.GRADED_SUITES == ("1.0-beta.2", "1.0-beta.3", "1.0-beta.4")
    assert conformance.CONFORMANCE_SCHEMA_VERSION == "1.0-beta.4"
    made = conformance.new("spt-export", product="Demo", version="1", seed="demo")
    assert made.manifest["suite_version"] == "1.0-beta.4"
