"""``pydiggs conformance accept``: the owner's check of one delivered DIGGS file."""

from __future__ import annotations

import doctest
import hashlib
import json
import re
from pathlib import Path

import jsonschema
import pytest
from lxml import etree

import pydiggs
from pydiggs import cli, conformance
from pydiggs.conformance import _accept, _mwd, _requirements
from pydiggs.errors import InstanceReadError

#: Every family with a scenario, in catalogue order.
FAMILIES = {
    "spt": "spt-export",
    "cpt": "cpt-export",
    "dissipation": "dissipation-export",
    "in-situ-strength": "in-situ-strength-export",
    "pressuremeter": "pressuremeter-export",
    "mwd": "mwd-export",
    "lab-index": "lab-index-export",
    "deep-foundations": "deep-foundations-export",
    "grouting": "grouting-export",
    "monitoring": "monitoring-export",
    "geophysics": "geophysics-export",
}
FIRST_TEST = 'gml:id="ISPT-1">'
#: In the first SPT test: its reference to the boring, and its one result value. The
#: names and numbers are the seed's, and change with the suite version, so they are found.
FEATURE_REF = re.compile(r'<samplingFeatureRef xlink:href="#B-\d+"/>')
DATA_VALUES = re.compile(r'<dataValues cs="," ts=" ">\d+</dataValues>')


@pytest.fixture(scope="module")
def spt() -> str:
    return (
        conformance.new("spt-export", product="Demo", version="1", seed="demo").reference().decode()
    )


def _first_test(xml: str, old: str | re.Pattern[str], new: str) -> bytes:
    """``xml`` with ``old`` replaced by ``new`` inside the first SPT test only."""
    start = xml.index(FIRST_TEST)
    end = xml.index("</Test>", start)
    block = xml[start:end]
    if isinstance(old, re.Pattern):
        found = old.search(block)
        assert found is not None
        old = found.group(0)
    assert old in block
    return (xml[:start] + block.replace(old, new, 1) + xml[end:]).encode()


def _statuses(result: conformance.Acceptance) -> dict[str, str]:
    return {o.requirement.id: o.status for o in result.outcomes}


# --- the requirements -----------------------------------------------------------------


@pytest.mark.parametrize("family", sorted(FAMILIES))
def test_every_family_publishes_its_requirements_with_a_diggs_source(family: str) -> None:
    found = conformance.requirements(family)
    ids = [r.id for r in found]
    assert ids[:3] == ["accept.diggs-3", "accept.valid", "accept.present"]
    assert len(ids) == len(set(ids))
    assert all(r.text and "DIGGS" in r.source for r in found)


def test_the_families_are_those_with_a_scenario() -> None:
    assert [f.id for f in conformance.acceptance_families()] == list(FAMILIES)
    assert len(FAMILIES) == 11
    with pytest.raises(ValueError, match="the families are: " + ", ".join(FAMILIES)):
        conformance.requirements("wireline")


def test_the_docs_name_every_family_accept_takes() -> None:
    page = (Path(__file__).parent.parent / "docs" / "conformance.md").read_text("utf-8")
    start = page.index("`--class` is one of")
    sentence = " ".join(page[start : page.index(".", start)].split())
    assert sorted(sentence.split("`")[3::2]) == sorted(FAMILIES)


def test_dictionary_properties_come_from_the_bundled_dictionaries() -> None:
    spt = _requirements.defined_properties("properties.xml", "DrivenPenetrationTest")
    assert "n_value" in spt and "tip_resistance" not in spt
    cpt = _requirements.defined_properties("properties.xml", "StaticConePenetrationTest")
    assert {"tip_resistance", "sleeve_friction", "pore_pressure_u2"} <= cpt
    piles = _requirements.defined_properties("codes/pil_properties.xml", "PileDrivingRecord")
    assert {"blow_count", "pen_increment", "stroke"} <= piles


# --- passing files ------------------------------------------------------------------


@pytest.mark.parametrize(("family", "class_id"), sorted(FAMILIES.items()))
@pytest.mark.parametrize("seed", ["demo", "other"])
def test_a_reference_export_is_accepted(family: str, class_id: str, seed: str) -> None:
    data = conformance.new(class_id, product="Demo", version="1", seed=seed).reference()
    result = conformance.accept(data, family)
    assert result.accepted, [(o.requirement.id, o.items[:2]) for o in result.outcomes]
    assert result.file_sha256 == hashlib.sha256(data).hexdigest()
    assert result.file_diggs_version == "3.0.0"
    assert all(o.total >= 1 for o in result.outcomes)


# --- failing files, one per requirement ---------------------------------------------


def test_a_file_that_is_not_diggs_fails_and_nothing_else_is_looked_at() -> None:
    result = conformance.accept(b"<not-diggs/>", "spt")
    assert not result.accepted
    statuses = _statuses(result)
    assert statuses.pop("accept.diggs-3") == "fail"
    assert set(statuses.values()) == {"skipped"}
    assert result.to_dict()["file"]["diggs_version"] is None


def test_a_file_cut_short_by_the_reader_limits_fails(spt: str) -> None:
    result = conformance.accept(spt.encode(), "spt", time_budget=1e-9)
    assert _statuses(result)["accept.diggs-3"] == "fail"
    assert not result.accepted


@pytest.mark.parametrize("family", ["spt", "cpt", "mwd", "deep-foundations"])
def test_nothing_is_said_of_the_content_of_a_file_read_in_part(spt: str, family: str) -> None:
    # Found in review: on a model cut short the content checks ran on the part that was
    # read, and reported "no test" or "15/15" as if of the whole file.
    result = conformance.accept(spt.encode(), family, time_budget=1e-9)
    statuses = _statuses(result)
    assert statuses.pop("accept.diggs-3") == "fail"
    statuses.pop("accept.valid")
    assert statuses and set(statuses.values()) == {"skipped"}
    content = [o for o in result.outcomes if o.status == "skipped"]
    assert all((o.passed, o.total, o.failed, o.items) == (0, 0, 0, ()) for o in content)
    assert not result.accepted
    _schema_check(json.loads(result.to_json()))
    assert "SKIPPED  accept.present" in result.to_text()
    assert "could not be read to its end" in result.to_text()


def test_an_invalid_file_fails_validation(spt: str) -> None:
    data = _first_test(spt, "<penetrationTestType>SPT</penetrationTestType>", "<bogus/>")
    result = conformance.accept(data, "spt")
    statuses = _statuses(result)
    assert statuses["accept.diggs-3"] == "pass"
    assert statuses["accept.valid"] == "fail"
    assert result.outcome("accept.valid").items
    assert not result.accepted


def test_a_file_of_another_family_fails_present(spt: str) -> None:
    result = conformance.accept(spt.encode(), "cpt")
    assert _statuses(result)["accept.present"] == "fail"
    assert result.outcome("accept.present").items == (
        ("file", "no test whose procedure is StaticConePenetrationTest"),
    )


def test_a_test_on_no_feature_fails_located(spt: str) -> None:
    result = conformance.accept(_first_test(spt, FEATURE_REF, ""), "spt")
    located = result.outcome("accept.located")
    assert located.status == "fail"
    assert (located.failed, located.total - located.passed) == (1, 1)
    assert located.items[0][0] == "ISPT-1"


def test_a_test_with_no_dictionary_property_fails_result(spt: str) -> None:
    data = _first_test(spt, DATA_VALUES, '<dataValues cs="," ts=" "></dataValues>')
    result = conformance.accept(data, "spt")
    assert result.outcome("accept.result").status == "fail"
    assert result.outcome("accept.result").items[0][0] == "ISPT-1"


def test_a_value_with_no_position_fails_position(spt: str) -> None:
    start = spt.index("<location>", spt.index(FIRST_TEST))
    end = spt.index("</location>", start) + len("</location>")
    result = conformance.accept((spt[:start] + spt[end:]).encode(), "spt")
    position = result.outcome("accept.position")
    assert position.status == "fail"
    assert position.items[0][0] == "ISPT-1"


def _all_null(xml: bytes, record: str) -> bytes:
    """``xml`` with every cell of the first ``record``'s result -999, declared as nullValue."""
    ns = {"d": "http://diggsml.org/schemas/3"}
    root = etree.fromstring(xml)
    holder = root.find(f".//d:{record}", ns)
    assert holder is not None
    result = holder.find(".//d:ResultSet", ns)
    assert result is not None
    values = result.find("d:dataValues", ns)
    assert values is not None and values.text
    for prop in result.iterfind(".//d:Property", ns):
        etree.SubElement(prop, "{http://diggsml.org/schemas/3}nullValue").text = "-999"
    rows = [row.split(",") for row in values.text.split()]
    values.text = " ".join(",".join("-999" for _ in row) for row in rows)
    return bytes(etree.tostring(root, xml_declaration=True, encoding="UTF-8"))


@pytest.mark.parametrize(
    ("family", "record", "requirement"),
    [
        ("spt", "Test", "accept.result"),
        ("cpt", "Test", "accept.result"),
        ("mwd", "MeasurementWhileDrilling", "accept.result"),
        ("deep-foundations", "PileDrivingRecord", "accept.result"),
    ],
)
def test_a_result_that_is_all_null_values_is_no_result(
    family: str, record: str, requirement: str
) -> None:
    # Found in review: a cell equal to its column's declared nullValue counted as a
    # value, so an SPT file whose every result was -999 was accepted.
    reference = conformance.new(FAMILIES[family], product="D", version="1", seed="demo").reference()
    result = conformance.accept(_all_null(reference, record), family)
    statuses = _statuses(result)
    assert statuses["accept.valid"] == "pass", result.outcome("accept.valid").items
    assert statuses[requirement] == "fail"
    assert result.outcome(requirement).failed == 1
    if "accept.position" in statuses:
        # A null cell is not a result value, so it is not asked for a position either.
        position, results = result.outcome("accept.position"), result.outcome("accept.result")
        assert position.status == "pass" and position.total == results.total - 1


def test_a_null_value_cell_with_no_position_is_not_asked_for_one(spt: str) -> None:
    start = spt.index("<location>", spt.index(FIRST_TEST))
    end = spt.index("</location>", start) + len("</location>")
    unplaced = (spt[:start] + spt[end:]).encode()
    assert conformance.accept(unplaced, "spt").outcome("accept.position").status == "fail"
    position = conformance.accept(_all_null(unplaced, "Test"), "spt").outcome("accept.position")
    assert position.status == "pass"


def test_a_pile_file_without_piles_fails_present() -> None:
    spt = conformance.new("spt-export", product="Demo", version="1", seed="demo").reference()
    result = conformance.accept(spt, "deep-foundations")
    present = result.outcome("accept.present")
    assert present.status == "fail"
    assert present.failed == 2


def test_a_driving_record_on_no_pile_fails_located() -> None:
    challenge = conformance.new("deep-foundations-export", product="D", version="1", seed="demo")
    xml = challenge.reference().decode()
    start = xml.index("<PileDrivingActivity")
    ref = xml.index("<samplingFeatureRef", start)
    end = xml.index("/>", ref) + 2
    # The activity names the test boring instead of its pile: valid DIGGS, wrong pile.
    boring = next(line.split('"')[1] for line in xml.splitlines() if "<Borehole gml:id=" in line)
    data = (xml[:ref] + f'<samplingFeatureRef xlink:href="#{boring}"/>' + xml[end:]).encode()
    result = conformance.accept(data, "deep-foundations")
    assert result.outcome("accept.located").status == "fail"


def test_a_driving_record_with_no_values_fails_result() -> None:
    challenge = conformance.new("deep-foundations-export", product="D", version="1", seed="demo")
    xml = challenge.reference().decode()
    start = xml.index("<pileDrivingRecordResults")
    values = xml.index("<dataValues", start)
    end = xml.index("</dataValues>", values)
    opened = xml.index(">", values) + 1
    data = (xml[:opened] + xml[end:]).encode()
    result = conformance.accept(data, "deep-foundations")
    assert result.outcome("accept.result").status == "fail"


def test_an_unknown_family_is_refused() -> None:
    with pytest.raises(ValueError, match="no acceptance requirements"):
        conformance.accept(b"<a/>", "wireline")


def test_a_missing_or_large_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(InstanceReadError):
        conformance.accept(tmp_path / "none.xml", "spt")
    with pytest.raises(InstanceReadError):
        conformance.accept(b"x" * 20, "spt", max_bytes=10)


# --- whose linear referencing system a depth is along --------------------------------

DIGGS_NS = "http://diggsml.org/schemas/3"
GML_NS = "http://www.opengis.net/gml/3.2"
XLINK_NS = "http://www.w3.org/1999/xlink"
XML_NS = {"d": DIGGS_NS, "gml": GML_NS}


def _serialised(root: etree._Element) -> bytes:
    return bytes(etree.tostring(root, xml_declaration=True, encoding="UTF-8"))


def _holes_and_first_location(root: etree._Element) -> tuple[list[etree._Element], etree._Element]:
    """The boreholes of an SPT reference file, and where its first test's value is."""
    holes = root.findall("d:samplingFeature/d:Borehole", XML_NS)
    location = root.find(".//d:Test/d:outcome/d:TestResult/d:location/d:PointLocation", XML_NS)
    assert len(holes) >= 2 and location is not None
    assert location.get("srsName") == f"#{holes[0].get(f'{{{GML_NS}}}id')}-lrs"
    return holes, location


def _sits_in(feature: etree._Element, parent: etree._Element) -> None:
    """Make ``feature`` name ``parent`` as the feature it sits in (its samplingFeatureRef)."""
    ref = etree.Element(f"{{{DIGGS_NS}}}samplingFeatureRef")
    ref.set(f"{{{XLINK_NS}}}href", f"#{parent.get(f'{{{GML_NS}}}id')}")
    systems = feature.find("d:linearReferencing", XML_NS)
    assert systems is not None
    systems.addnext(ref)


def _second_system(feature: etree._Element) -> str:
    """Give ``feature`` a second linear referencing system, a copy of its first; its id."""
    first = feature.find("d:linearReferencing", XML_NS)
    assert first is not None
    second = etree.fromstring(etree.tostring(first))
    for element in second.iter():
        ident = element.get(f"{{{GML_NS}}}id")
        if ident:
            element.set(f"{{{GML_NS}}}id", ident.replace("-lrs", "-lrs2"))
        if element.tag == f"{{{GML_NS}}}identifier" and element.text:
            element.text = element.text.replace("-lrs", "-lrs2")
    first.addnext(second)
    system = second.find("d:LinearSpatialReferenceSystem", XML_NS)
    assert system is not None
    return str(system.get(f"{{{GML_NS}}}id"))


def test_a_depth_along_another_holes_system_fails_position(spt: str) -> None:
    # Both systems have the same unit, so the depth reads as the same number of metres:
    # only whose system it is tells the two apart.
    root = etree.fromstring(spt.encode())
    holes, location = _holes_and_first_location(root)
    own, other = (hole.findtext("gml:name", namespaces=XML_NS) for hole in holes[:2])
    location.set("srsName", f"#{holes[1].get(f'{{{GML_NS}}}id')}-lrs")
    result = conformance.accept(_serialised(root), "spt")
    statuses = _statuses(result)
    assert statuses.pop("accept.position") == "fail"
    assert set(statuses.values()) == {"pass"}
    position = result.outcome("accept.position")
    assert (position.failed, position.total - position.passed) == (1, 1)
    assert position.items == (
        (
            "ISPT-1",
            "1 result value(s) are placed along the linear referencing system of another"
            f" feature, {other}, not that of {own}, the feature the test was made in",
        ),
    )


def test_a_depth_along_another_holes_system_is_still_graded_as_before() -> None:
    # Grading reads a depth in the unit of the system it names and no more; that is part
    # of the suite version, so only `accept` asks whose system it is.
    challenge = conformance.new("spt-export", product="Demo", version="1", seed="demo")
    reference = challenge.reference()
    root = etree.fromstring(reference)
    holes, location = _holes_and_first_location(root)
    location.set("srsName", f"#{holes[1].get(f'{{{GML_NS}}}id')}-lrs")
    moved = _serialised(root)
    assert not conformance.accept(moved, "spt").accepted
    expected = conformance.grade(challenge, reference).to_dict()
    found = conformance.grade(challenge, moved).to_dict()
    assert expected["verdict"] == "pass"
    assert {k: v for k, v in found.items() if k != "submission"} == {
        k: v for k, v in expected.items() if k != "submission"
    }


def test_a_depth_along_the_system_of_the_feature_its_feature_sits_in_passes(spt: str) -> None:
    # A well in a boring may give its depths along the boring.
    root = etree.fromstring(spt.encode())
    holes, location = _holes_and_first_location(root)
    _sits_in(holes[0], holes[1])
    location.set("srsName", f"#{holes[1].get(f'{{{GML_NS}}}id')}-lrs")
    xml = _serialised(root)
    model = pydiggs.read_bytes(xml)
    assert model.features[0].parent == model.features[1].key
    result = conformance.accept(xml, "spt")
    assert result.outcome("accept.position").status == "pass"
    # The other way round is not a parent: a value in the outer feature along the system
    # of a feature inside it fails.
    root = etree.fromstring(spt.encode())
    holes, location = _holes_and_first_location(root)
    _sits_in(holes[1], holes[0])
    location.set("srsName", f"#{holes[1].get(f'{{{GML_NS}}}id')}-lrs")
    assert conformance.accept(_serialised(root), "spt").outcome("accept.position").status == "fail"


def test_features_that_sit_in_each_other_do_not_loop(spt: str) -> None:
    root = etree.fromstring(spt.encode())
    holes, location = _holes_and_first_location(root)
    assert len(holes) >= 3  # two that name each other, and a third
    _sits_in(holes[0], holes[1])
    _sits_in(holes[1], holes[0])
    location.set("srsName", f"#{holes[2].get(f'{{{GML_NS}}}id')}-lrs")
    position = conformance.accept(_serialised(root), "spt").outcome("accept.position")
    assert position.status == "fail" and position.failed == 1


def test_a_depth_along_a_system_no_feature_owns_passes(spt: str) -> None:
    # The model records one system per feature, its first. A second one is not known to
    # be any feature's own, so a depth along it is not said to be on another feature.
    root = etree.fromstring(spt.encode())
    holes, location = _holes_and_first_location(root)
    location.set("srsName", f"#{_second_system(holes[1])}")
    xml = _serialised(root)
    result = conformance.accept(xml, "spt")
    assert result.accepted, [(o.requirement.id, o.items[:2]) for o in result.outcomes]
    position = result.outcome("accept.position")
    assert position.passed == position.total >= 1


@pytest.mark.parametrize("depth", [1, 5, 31, 32, 33, 60])
def test_an_owner_past_the_parent_limit_is_not_called_unrelated(spt: str, depth: int) -> None:
    # A chain of features each sitting in the next: the top one owns the system. Within
    # the limit the search finds it; past the limit the search is not finished, and a
    # feature it did not reach is not reported as another, unrelated one.
    from dataclasses import replace

    from pydiggs.conformance import _facts

    model = pydiggs.read_bytes(spt.encode())
    first = model.features[0]
    chain = {
        f"f{i}": replace(first, key=f"f{i}", parent=f"f{i + 1}" if i < depth else None, lrs=None)
        for i in range(depth + 1)
    }

    class Chain:
        crs = model.crs

        @staticmethod
        def get(key: str) -> object:
            return chain.get(key)

    owners = {"#top-lrs": frozenset({f"f{depth}"})}
    assert _facts._foreign_owner(Chain(), owners, "#top-lrs", "f0") is None  # type: ignore[arg-type]
    # A feature that is not in the chain at all is still found to be unrelated.
    stranger = {"#top-lrs": frozenset({"elsewhere"})}
    if depth < _facts._MAX_PARENTS:
        assert _facts._foreign_owner(Chain(), stranger, "#top-lrs", "f0") == "elsewhere"  # type: ignore[arg-type]


OFFICIAL = Path(__file__).parent / "fixtures" / "official" / "3.0"


@pytest.mark.parametrize(
    ("name", "accepted"),
    [
        ("Aeromag.xml", set()),
        ("Borehole-CPT_Example_Annotated.xml", {"spt", "cpt", "in-situ-strength", "lab-index"}),
        ("GeophysicalFieldSurveyExamples.xml", set()),
        ("MWDExample.xml", {"mwd"}),
        ("Piezometer_Example.xml", {"lab-index", "monitoring"}),
        ("PorePressureDissipation_Example.xml", set()),
        ("TrenchWallExample.xml", set()),
    ],
)
def test_no_official_example_places_a_depth_on_another_feature(
    name: str, accepted: set[str]
) -> None:
    # The examples DIGGS publishes are accepted for the families they were before the
    # check, and none fails it: the geophysical one has a feature with two systems.
    for family in FAMILIES:
        result = conformance.accept(OFFICIAL / name, family)
        assert result.accepted == (family in accepted), (name, family)
        for outcome in result.outcomes:
            assert not any("another feature" in message for _, message in outcome.items)


# --- reports ------------------------------------------------------------------------

HOSTILE = "<script>alert(1)</script>"


@pytest.fixture(scope="module")
def hostile(spt: str) -> conformance.Acceptance:
    # A test named with markup, on no feature: its name is shown in the failures.
    named = _first_test(spt, FEATURE_REF, "").decode()
    escaped = HOSTILE.replace("<", "&lt;").replace(">", "&gt;")
    data = named.replace(FIRST_TEST, FIRST_TEST + f"<gml:name>{escaped}</gml:name>", 1)
    result = conformance.accept(data.encode(), "spt")
    assert result.outcome("accept.located").items[0][0] == HOSTILE
    return result


def test_the_html_report_escapes_file_text_and_names_the_digest(
    hostile: conformance.Acceptance,
) -> None:
    page = hostile.to_html()
    assert HOSTILE not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert hostile.file_sha256 in page
    assert "NOT ACCEPTED" in page
    assert "does not show" in page and "engineering" in page


def test_the_text_report_spells_out_control_characters(spt: str) -> None:
    named = _first_test(spt, FEATURE_REF, "").decode()
    data = named.replace(FIRST_TEST, FIRST_TEST + "<gml:name>a&#x1b;[31mb</gml:name>", 1)
    text = conformance.accept(data.encode(), "spt").to_text()
    assert "\x1b" not in text
    assert "NOT ACCEPTED" in text


def test_the_json_document_keeps_file_text_and_says_what_it_does_not_show(
    hostile: conformance.Acceptance,
) -> None:
    document = json.loads(hostile.to_json())
    assert document["format"] == "diggs-conformance-acceptance"
    assert document["verdict"] == "fail"
    assert document["statement"] == conformance.ACCEPTANCE_STATEMENT
    assert document["not_shown"]
    located = next(r for r in document["requirements"] if r["id"] == "accept.located")
    assert located["items"][0]["id"] == HOSTILE
    assert located["source"].startswith("DIGGS 3.0.0")


# --- the command --------------------------------------------------------------------


def test_cli_exit_codes_and_outputs(
    tmp_path: Path, spt: str, capsys: pytest.CaptureFixture[str]
) -> None:
    good = tmp_path / "good.xml"
    good.write_text(spt, encoding="utf-8")
    bad = tmp_path / "bad.xml"
    bad.write_bytes(_first_test(spt, FEATURE_REF, ""))
    report = tmp_path / "report.html"
    accept = ["conformance", "accept"]
    assert cli.main([*accept, str(good), "--class", "spt", "--report", str(report)]) == 0
    assert "ACCEPTED" in capsys.readouterr().out
    assert hashlib.sha256(good.read_bytes()).hexdigest() in report.read_text("utf-8")
    assert cli.main([*accept, str(bad), "--class", "spt", "--format", "json"]) == 1
    assert json.loads(capsys.readouterr().out)["verdict"] == "fail"
    assert cli.main([*accept, str(good), "--class", "cpt", "--format", "html"]) == 1
    assert capsys.readouterr().out.startswith("<!doctype html>")
    not_diggs = tmp_path / "notes.txt"
    not_diggs.write_text("hello", encoding="utf-8")
    assert cli.main([*accept, str(not_diggs), "--class", "spt"]) == 1
    capsys.readouterr()
    assert cli.main([*accept, str(tmp_path / "none.xml"), "--class", "spt"]) == 2
    nowhere = tmp_path / "no-folder" / "report.html"
    assert cli.main([*accept, str(good), "--class", "spt", "--report", str(nowhere)]) == 2
    assert "cannot write the report" in capsys.readouterr().err
    with pytest.raises(SystemExit) as exited:
        cli.main([*accept, str(good), "--class", "wireline"])
    assert exited.value.code == 2


def test_docstring_examples_run() -> None:
    for module in (_accept, _requirements):
        failed, attempted = doctest.testmod(module, optionflags=doctest.ELLIPSIS)
        assert attempted and failed == 0, module.__name__


# --- the schema ---------------------------------------------------------------------


def _schema_check(document: dict[str, object]) -> None:
    schema = conformance.conformance_schema("acceptance")
    jsonschema.Draft202012Validator(schema).validate(document)


def test_every_document_accept_writes_matches_its_schema(
    spt: str, hostile: conformance.Acceptance
) -> None:
    documents = [
        conformance.accept(spt.encode(), "spt"),  # pass
        hostile,  # fail, with file text in the items
        conformance.accept(spt.encode(), "deep-foundations"),  # fail, pile profile
        conformance.accept(b"<not-diggs/>", "cpt"),  # not DIGGS: skipped requirements
        conformance.accept(b"\xff\xfe", "lab-index"),  # not even XML
    ]
    for result in documents:
        document = json.loads(result.to_json())
        _schema_check(document)
        assert document["$schema"] == conformance.ACCEPTANCE_SCHEMA_URL


def test_the_acceptance_schema_is_in_step_with_the_code(spt: str) -> None:
    schema = conformance.conformance_schema("acceptance")
    assert schema["$id"] == conformance.ACCEPTANCE_SCHEMA_URL
    assert schema["$id"].endswith(
        f"/schemas/preview/diggs-conformance-acceptance-{conformance.ACCEPTANCE_SCHEMA_VERSION}"
        ".schema.json"
    )
    assert schema["properties"]["schema_version"]["const"] == conformance.ACCEPTANCE_SCHEMA_VERSION
    document = conformance.accept(spt.encode(), "spt").to_dict()
    assert set(schema["required"]) == set(schema["properties"]) == set(document)
    requirement = schema["properties"]["requirements"]["items"]
    assert set(requirement["required"]) == set(document["requirements"][0])
    for family in conformance.acceptance_families():
        for found in conformance.requirements(family.id):
            assert jsonschema.Draft202012Validator(
                {"pattern": requirement["properties"]["id"]["pattern"]}
            ).is_valid(found.id)
    with pytest.raises(ValueError, match="they are: evidence, acceptance, matrix"):
        conformance.conformance_schema("scorecard")


@pytest.mark.parametrize("family", ["mwd", "dissipation", "in-situ-strength"])
def test_the_reference_export_of_every_newer_family_is_accepted(family: str) -> None:
    # Found when the families were first combined: a drilling log is a measurement of its
    # own, not a test with a catalogue procedure, so the generic profile found none.
    for seed in ("a", "b"):
        challenge = conformance.new(f"{family}-export", product="Demo", version="1", seed=seed)
        result = conformance.accept(challenge.reference(), family).to_dict()
        assert result["verdict"] == "pass", result


def test_a_drilling_log_with_no_channel_of_the_mwd_dictionary_fails_result() -> None:
    challenge = conformance.new("mwd-export", product="Demo", version="1", seed="a")
    xml = challenge.reference().decode("utf-8")
    assert "mwd_properties.xml#" in xml
    result = conformance.accept(
        xml.replace("mwd_properties.xml#", "mwd_properties.xml#not_a_").encode(), "mwd"
    ).to_dict()
    by_id = {r["id"]: r for r in result["requirements"]}
    assert by_id["accept.present"]["status"] == "pass"
    assert by_id["accept.result"]["status"] == "fail"
    assert "accept.position" not in by_id


@pytest.mark.parametrize("renamed", ["not_a_thrust", "time"])
def test_a_drilling_log_with_only_depth_and_time_fails_result(renamed: str) -> None:
    # Found in review: depth and time are in the MWD dictionary, so a log that gave
    # where and when and no drilling channel passed accept.result.
    challenge = conformance.new("mwd-export", product="Demo", version="1", seed="a")
    xml = challenge.reference().decode("utf-8")
    assert "mwd_properties.xml#depth" in xml
    for key, _meaning in _mwd.CHANNELS.values():
        assert f"mwd_properties.xml#{key}" in xml
        new = renamed if key == "crowd_downward_thrust" else f"not_a_{key}"
        xml = xml.replace(f"mwd_properties.xml#{key}", f"mwd_properties.xml#{new}")
    by_id = {r["id"]: r for r in conformance.accept(xml.encode(), "mwd").to_dict()["requirements"]}
    assert by_id["accept.present"]["status"] == "pass"
    assert by_id["accept.located"]["status"] == "pass"
    assert by_id["accept.result"]["status"] == "fail"
    assert by_id["accept.result"]["failed"] == by_id["accept.result"]["total"] >= 2
