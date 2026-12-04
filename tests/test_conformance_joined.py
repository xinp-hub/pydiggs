"""A challenge that names a suite its class was not in yet is refused.

The ``dissipation``, ``in-situ-strength``, ``mwd``, ``pressuremeter`` and ``monitoring``
classes joined suite 1.0-beta.3 and the ``grouting`` and
``geophysics`` classes suite 1.0-beta.4. pyDIGGS never made a challenge of an earlier suite
for them, so a ``challenge.json`` that names one was written by hand: it is not loaded,
graded or verified. Every challenge pyDIGGS can make still loads.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pydiggs import _service, conformance
from pydiggs._service import Code, ConformanceRequest
from pydiggs.conformance import _catalogue, _challenge, _cli
from pydiggs.errors import DocumentError

#: The families that were in suite 1.0-beta.2, the earliest suite this release grades.
#: A family added to the suite later is not one of them: it gets its line in
#: ``_catalogue.JOINED``, or the test below fails.
FROM_THE_START = {
    "spt",
    "cpt",
    "lab-index",
    "deep-foundations",
}
#: Every (family, suite) a hand-made manifest could name and no release ever made.
NEVER_MADE = [
    ("dissipation", "1.0-beta.2"),
    ("in-situ-strength", "1.0-beta.2"),
    ("mwd", "1.0-beta.2"),
    ("pressuremeter", "1.0-beta.2"),
    ("monitoring", "1.0-beta.2"),
    ("grouting", "1.0-beta.2"),
    ("grouting", "1.0-beta.3"),
    ("geophysics", "1.0-beta.2"),
    ("geophysics", "1.0-beta.3"),
]
MADE = [
    (info.id, suite)
    for info in conformance.classes()
    for suite in conformance.GRADED_SUITES
    if (info.family, suite) not in NEVER_MADE
]


def _forged(family: str, direction: str, suite: str, folder: Path) -> Path:
    """A folder as a hand would make it: every file consistent, of a suite never released."""
    info = conformance.class_info(f"{family}-{direction}")
    return _challenge._make(info, "Demo", "1", "demo", suite).write(folder)


def test_every_family_says_when_it_joined() -> None:
    testable = {c.family for c in conformance.classes()}
    assert set(_catalogue.JOINED) == testable - FROM_THE_START
    assert _catalogue.JOINED == {
        "dissipation": "1.0-beta.3",
        "in-situ-strength": "1.0-beta.3",
        "mwd": "1.0-beta.3",
        "pressuremeter": "1.0-beta.3",
        "monitoring": "1.0-beta.3",
        "grouting": "1.0-beta.4",
        "geophysics": "1.0-beta.4",
    }
    assert set(_catalogue.JOINED.values()) <= set(conformance.GRADED_SUITES)
    assert conformance.GRADED_SUITES == ("1.0-beta.2", "1.0-beta.3", "1.0-beta.4")
    made = {(c.family, s) for c in conformance.classes() for s in conformance.GRADED_SUITES}
    never = {(f, s) for f, s in made if not _challenge.in_suite(f, s)}
    assert never == set(NEVER_MADE)


@pytest.mark.parametrize("direction", _catalogue.DIRECTIONS)
@pytest.mark.parametrize(("family", "suite"), NEVER_MADE)
def test_a_challenge_of_a_suite_its_class_was_not_in_is_refused(
    family: str, suite: str, direction: str, tmp_path: Path
) -> None:
    folder = _forged(family, direction, suite, tmp_path / "c")
    joined = _catalogue.JOINED[family]
    for source in (folder, folder / "challenge.json"):
        with pytest.raises(DocumentError) as caught:
            conformance.load(source)
        assert caught.value.kind == "suite-version"
        message = str(caught.value)
        assert f"class {family}-{direction}" in message
        assert f"suite {suite!r}" in message and f"suite {joined!r}" in message
        assert "make a new challenge" in message


def test_the_refusal_says_which_suite_the_class_joined(tmp_path: Path) -> None:
    folder = _forged("grouting", "import", "1.0-beta.2", tmp_path / "c")
    with pytest.raises(DocumentError) as caught:
        conformance.load(folder)
    assert str(caught.value) == (
        "the challenge names suite '1.0-beta.2' and class grouting-import, and the"
        " grouting classes joined in suite '1.0-beta.4': no pyDIGGS release"
        " makes that challenge, so it is not graded; make a new challenge"
    )


@pytest.mark.parametrize(("family", "suite"), NEVER_MADE)
def test_it_is_neither_graded_nor_verified(family: str, suite: str, tmp_path: Path) -> None:
    info = conformance.class_info(f"{family}-export")
    forged = _challenge._make(info, "Demo", "1", "demo", suite)
    folder = forged.write(tmp_path / "c")
    submission = forged.reference()
    with pytest.raises(DocumentError) as caught:
        conformance.grade(folder, submission)
    assert caught.value.kind == "suite-version"
    # Evidence that an earlier release wrote for such a folder no longer verifies.
    evidence = conformance.grade(forged, submission).to_dict()
    with pytest.raises(DocumentError) as caught:
        conformance.verify(evidence, folder, submission)
    assert caught.value.kind == "suite-version"


def test_a_manifest_edited_to_an_earlier_suite_is_refused_for_the_suite(tmp_path: Path) -> None:
    made = conformance.new("monitoring-export", product="Demo", version="1", seed="demo")
    folder = made.write(tmp_path / "c")
    manifest = json.loads((folder / "challenge.json").read_text("utf-8"))
    (folder / "challenge.json").write_text(
        json.dumps(manifest | {"suite_version": "1.0-beta.2"}), "utf-8"
    )
    with pytest.raises(DocumentError) as caught:
        conformance.load(folder)
    assert caught.value.kind == "suite-version"


def test_the_service_refuses_it_too() -> None:
    info = conformance.class_info("grouting-export")
    forged = _challenge._make(info, "Demo", "1", "demo", "1.0-beta.3")
    request = ConformanceRequest(
        challenge=forged.files["challenge.json"], submission=forged.reference()
    )
    for operation in (_service.conformance_grade, _service.conformance_reference):
        outcome = operation(request)
        assert (outcome.code, outcome.kind) == (Code.INVALID_DOCUMENT, "suite-version")
        assert "grouting classes joined in suite '1.0-beta.4'" in outcome.detail
    evidence = conformance.grade(forged, forged.reference()).to_json().encode()
    outcome = _service.conformance_verify(
        ConformanceRequest(
            challenge=forged.files["challenge.json"],
            submission=forged.reference(),
            evidence=evidence,
        )
    )
    assert (outcome.code, outcome.kind) == (Code.INVALID_DOCUMENT, "suite-version")


def test_the_command_line_refuses_it_too(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    info = conformance.class_info("monitoring-export")
    forged = _challenge._make(info, "Demo", "1", "demo", "1.0-beta.2")
    folder = forged.write(tmp_path / "c")
    export = tmp_path / "export.xml"
    export.write_bytes(forged.reference())
    evidence = tmp_path / "evidence.json"
    evidence.write_text(conformance.grade(forged, forged.reference()).to_json(), "utf-8")
    for argv in (
        ["grade", str(folder), str(export)],
        ["verify", str(evidence), str(folder), str(export)],
    ):
        assert _cli.main(argv) == 2
        captured = capsys.readouterr()
        assert captured.out == ""
        assert "monitoring classes joined in suite '1.0-beta.3'" in captured.err
    assert not (folder / "evidence.json").exists()


@pytest.mark.parametrize(("class_id", "suite"), MADE)
def test_every_challenge_pydiggs_makes_still_loads(
    class_id: str, suite: str, tmp_path: Path
) -> None:
    made = _challenge._make(conformance.class_info(class_id), "Demo", "1", "demo", suite)
    loaded = conformance.load(made.write(tmp_path / "c"))
    assert (loaded.id, loaded.sha256, loaded.suite_version) == (made.id, made.sha256, suite)
    assert loaded.files == made.files


def test_the_current_suite_has_every_class() -> None:
    for info in conformance.classes():
        assert _challenge.in_suite(info.family, conformance.SUITE_VERSION)
