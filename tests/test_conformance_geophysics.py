"""The geophysics scenario: processed downhole seismic results and their field survey."""

from __future__ import annotations

import copy
import csv
import dataclasses
import doctest
import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Callable
from decimal import Decimal
from importlib import resources
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from lxml import etree

import pydiggs
from pydiggs import conformance
from pydiggs.conformance import _challenge, _facts, _registry, _requirements
from pydiggs.conformance import _geophysics as geo
from pydiggs.conformance._scenario import Dataset
from pydiggs.model import Link, Model
from pydiggs.units import UnitConverter

SEEDS = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=12)
DIGGS = "http://diggsml.org/schemas/3"
GML = "http://www.opengis.net/gml/3.2"
XLINK = "http://www.w3.org/1999/xlink"
NS = {"d": DIGGS, "gml": GML}
EXPORT, IMPORT = "geophysics-export", "geophysics-import"
HREF = f"{{{XLINK}}}href"
GML_ID = f"{{{GML}}}id"
DEFECT_RULES = {
    "broken-reference": "context.xlink-href-resolves",
    "unknown-property": "dictionary.",
    "invalid-unit": "schema.",
}
#: The method names the DIGGS 3.0.0 schema and the DIGGS geophysics dictionary both have.
AGREED = {
    "borehole crosshole seismic",
    "borehole image log",
    "borehole seismic downhole source",
    "borehole seismic surface source",
    "magnetometry",
    "seismic reflection",
    "seismic refraction",
}
Row = dict[str, str]


def _dataset(seed: str = "demo") -> Dataset:
    return geo.build(f"1.0-beta.4|geophysics|{seed}", "ABC123")


def _seed_where(found: Callable[[Dataset], bool]) -> str:
    for n in range(200):
        if found(_dataset(f"s{n}")):
            return f"s{n}"
    raise AssertionError("no such seed")


def _rows(dataset: Dataset, table: str = "downhole") -> list[Row]:
    found = dataset.table(table)
    return [dict(zip([f.name for f in found.fields], row, strict=True)) for row in found.rows]


def _unit(dataset: Dataset, column: str) -> str:
    return next(f.unit for f in dataset.table("downhole").fields if f.name == column)


def _feet(dataset: Dataset) -> bool:
    return _unit(dataset, "depth") == "ft"


def _seconds(dataset: Dataset) -> bool:
    return _unit(dataset, "travel_time") == "s"


def _twice(dataset: Dataset) -> tuple[Row, Row]:
    """The two readings of the depth that was shot twice, in the table's order."""
    by_depth: dict[tuple[str, str], list[Row]] = defaultdict(list)
    for row in _rows(dataset):
        by_depth[(row["location_id"], row["depth"])].append(row)
    (pair,) = [rows for rows in by_depth.values() if len(rows) > 1]
    first, second = pair
    return first, second


def _outcomes(dataset: Dataset, xml: bytes) -> dict[str, _facts.Outcome]:
    seen = geo.observe(pydiggs.read_bytes(xml))
    return {f.id: _facts.match(f, seen) for f in geo.facts(dataset)}


def _failed(outcomes: dict[str, _facts.Outcome]) -> dict[str, _facts.Outcome]:
    return {k: o for k, o in outcomes.items() if o.status != "found"}


def _errors(xml: bytes) -> list[str]:
    report = pydiggs.validate_bytes(xml)
    return [f"{f.rule_id}: {f.message}" for f in report.findings if f.severity.value == "error"]


def _challenge_for(class_id: str, seed: str = "demo") -> conformance.Challenge:
    return conformance.new(class_id, product="Demo", version="1", seed=seed)


def _tree(xml: bytes) -> etree._Element:
    return etree.fromstring(xml)


def _bytes(root: etree._Element) -> bytes:
    return bytes(etree.tostring(root, xml_declaration=True, encoding="UTF-8"))


def _q(local: str) -> str:
    return f"{{{DIGGS}}}{local}"


def _test_of(root: etree._Element, dataset: Dataset, name: str) -> etree._Element:
    """The ``Test`` of the boring ``name``: tests are written in the order of ``surveys``."""
    index = [r["location_id"] for r in _rows(dataset, "surveys")].index(name)
    return root.findall("d:measurement/d:Test", NS)[index]


def _cells(
    test: etree._Element,
) -> tuple[list[str], list[list[str]], etree._Element, etree._Element]:
    """The depths and the rows of cells of ``test``, and the elements that hold them."""
    positions = test.find(".//gml:posList", NS)
    values = test.find(".//d:dataValues", NS)
    assert positions is not None and values is not None
    depths = (positions.text or "").split()
    rows = [row.split(",") for row in (values.text or "").split(" ")]
    assert len(depths) == len(rows)
    return depths, rows, positions, values


def _rewritten(
    dataset: Dataset, name: str, change: Callable[[list[str], list[list[str]]], None]
) -> bytes:
    """The reference file with the depths and rows of ``name``'s test changed in place."""
    root = _tree(geo.reference_xml(dataset))
    depths, rows, positions, values = _cells(_test_of(root, dataset, name))
    change(depths, rows)
    positions.text = " ".join(depths)
    values.text = " ".join(",".join(row) for row in rows)
    return _bytes(root)


# --- the catalogue ----------------------------------------------------------------------


def test_the_geophysics_classes_are_in_the_catalogue() -> None:
    ids = [c.id for c in conformance.classes()]
    assert ids[-2:] == [EXPORT, IMPORT]
    assert len(ids) == 22
    family = next(f for f in conformance.families() if f.id == "geophysics")
    assert family.testable and family.scenario == geo.SCENARIO
    # The title is unchanged: a class's title is written into its evidence.
    assert family.title == "Geophysical surveys" and not family.earlier_titles
    assert family.elements == (geo.SURVEY, geo.PROCESSING)
    assert conformance.class_info(EXPORT).title == "Geophysical surveys: export"
    assert sum(f.testable for f in conformance.families()) == 11


def test_the_note_says_how_little_of_geophysics_is_graded() -> None:
    family = next(f for f in conformance.families() if f.id == "geophysics")
    note = family.note or ""
    assert note.startswith("Graded: processed downhole seismic results only")
    assert geo.METHOD in note and "No other geophysical method is graded yet" in note
    assert "field data files" in note and "are not graded" in note


def test_the_classes_joined_the_current_suite() -> None:
    assert conformance.SUITE_VERSION == "1.0-beta.4"
    assert conformance.GRADED_SUITES == ("1.0-beta.2", "1.0-beta.3", "1.0-beta.4")
    assert _challenge_for(EXPORT).manifest["suite_version"] == "1.0-beta.4"


def _methods_of_the_schema() -> set[str]:
    path = resources.files("pydiggs.schemas").joinpath(
        "diggs-schema-3.0.0/specialty/Geophysics.xsd"
    )
    root = etree.fromstring(path.read_bytes())
    xs = "http://www.w3.org/2001/XMLSchema"
    (simple,) = root.findall(f"{{{xs}}}simpleType[@name='geophysicalMethodEnumType']")
    return {e.get("value", "") for e in simple.iter(f"{{{xs}}}enumeration")}


def test_the_method_is_a_name_the_schema_and_the_dictionary_both_have() -> None:
    schema = _methods_of_the_schema()
    dictionary = set(_requirements._properties_by_method())
    assert len(schema) == 31 and len(dictionary) == 20
    assert schema & dictionary == AGREED
    assert geo.METHOD in AGREED
    # The names of the dictionary the schema does not have are not accepted anywhere.
    assert "MASW - active" in dictionary - schema
    assert _requirements.method_properties("multichannel analysis of surface waves (MASW)") == set()


def test_the_columns_are_properties_the_dictionary_defines_for_the_method() -> None:
    defined = _requirements.method_properties(geo.METHOD)
    assert defined == {"TT", "TWT", "shear_velocity"}
    assert {key for _, key in geo.RESULTS} <= defined
    borehole = {m for m in AGREED if m.startswith("borehole")}
    with_velocity = {m for m in borehole if "shear_velocity" in _requirements.method_properties(m)}
    assert with_velocity == {geo.METHOD}


@pytest.mark.parametrize("unit", sorted(geo._SI))
def test_every_unit_is_converted_as_the_unit_dictionary_converts_it(unit: str) -> None:
    factor, si = geo._SI[unit]
    if not unit:
        return
    converter = UnitConverter()
    assert converter.base_unit(unit) == si
    assert converter.to_base(1.0, unit) == pytest.approx(factor, rel=1e-12)


# --- the dataset ------------------------------------------------------------------------


def test_every_dataset_has_its_traps() -> None:
    systems = set()
    for n in range(40):
        dataset = _dataset(f"t{n}")
        surveys = _rows(dataset, "surveys")
        names = [r["location_id"] for r in surveys]
        assert len(names) == 2 and sum(" " in name for name in names) == 1
        assert names == [r["location_id"] for r in _rows(dataset, "locations")]
        assert {r["method"] for r in surveys} == {geo.METHOD}
        rows = _rows(dataset)
        for name in names:
            own = [r for r in rows if r["location_id"] == name]
            assert 8 <= len(own) <= 15
            # The top receiver has a travel time and no velocity; every other has both.
            assert own[0]["travel_time"] and not own[0]["shear_velocity"]
            assert all(r["travel_time"] and r["shear_velocity"] for r in own[1:])
            depths = [Decimal(r["depth"]) for r in own]
            assert depths == sorted(depths) and depths[0] > 0
            assert all(Decimal(r["travel_time"]) > 0 for r in own)
        first, second = _twice(dataset)
        assert first["shear_velocity"] and second["shear_velocity"]
        assert first["travel_time"] != second["travel_time"]
        assert first["shear_velocity"] != second["shear_velocity"]
        systems.add((_feet(dataset), _seconds(dataset)))
        assert _unit(dataset, "shear_velocity") == ("ft/s" if _feet(dataset) else "m/s")
    assert systems == {(True, True), (True, False), (False, True), (False, False)}


def test_the_same_seed_gives_the_same_data() -> None:
    assert _dataset() == _dataset()
    assert _dataset() != _dataset("other")
    assert [t.name for t in _dataset().tables] == ["project", "locations", "surveys", "downhole"]


def test_the_key_comes_from_the_tables_alone() -> None:
    dataset = _dataset()
    key = geo.facts(dataset)
    rows = _rows(dataset)
    assert len({f.id for f in key}) == len(key)
    texts = [f for f in key if f.kind == "text"]
    assert len(texts) == 3 * len(_rows(dataset, "surveys"))
    assert {f.text for f in texts} == {geo.METHOD, geo.PROCESSING}
    values = [f for f in key if f.kind == "value" and f.procedure == geo.PROCESSING]
    assert len(values) == sum(bool(r["travel_time"]) + bool(r["shear_velocity"]) for r in rows)
    places = {(r["location_id"], r["depth"]) for r in rows}
    absent = [f for f in key if f.kind == "absent"]
    # At every depth: no reading more than the source has, of either property.
    assert len(absent) == 2 * len(places)
    second = [f for f in values if f.key.startswith("reading[2]:")]
    assert sorted(f.key for f in second) == ["reading[2]:TT", "reading[2]:shear_velocity"]
    first, later = _twice(dataset)
    higher = max(Decimal(first["travel_time"]), Decimal(later["travel_time"]))
    travel = next(f for f in second if f.key == "reading[2]:TT")
    factor = 1.0 if _seconds(dataset) else 0.001
    assert travel.value == pytest.approx(float(higher) * factor) and travel.si_unit == "s"
    assert "reading 2 of 2, lowest first" in travel.shown
    top = next(f for f in absent if f.key == "reading[1]:shear_velocity")
    assert "the source has none" in top.shown


# --- the reference file -----------------------------------------------------------------


@settings(max_examples=12, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=SEEDS)
def test_the_reference_of_any_seed_is_valid_and_holds_every_fact(seed: str) -> None:
    dataset = _dataset(seed)
    xml = geo.reference_xml(dataset)
    report = pydiggs.validate_bytes(xml)
    assert report.ok and not _errors(xml)
    assert set(report.steps.values()) == {"passed"}
    # The only warnings: no srsName on the site-grid positions, as for the other scenarios.
    assert {f.rule_id for f in report.findings} <= {"geometry.srs-attributes"}
    assert not _failed(_outcomes(dataset, xml))


@settings(max_examples=6, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=SEEDS)
def test_the_reference_export_of_any_seed_passes(seed: str) -> None:
    challenge = _challenge_for(EXPORT, seed)
    result = conformance.grade(challenge, challenge.reference())
    assert result.passed, result.to_text()


def test_the_reference_file_is_the_same_for_the_same_dataset() -> None:
    assert geo.reference_xml(_dataset()) == geo.reference_xml(_dataset())
    assert geo.reference_xml(_dataset()) != geo.reference_xml(_dataset("other"))


@pytest.mark.parametrize(("feet", "seconds"), [(True, True), (False, False)])
def test_the_reference_carries_the_values_in_the_tables_units(feet: bool, seconds: bool) -> None:
    dataset = _dataset(_seed_where(lambda d: (_feet(d), _seconds(d)) == (feet, seconds)))
    xml = geo.reference_xml(dataset).decode()
    assert f"<uom>{'s' if seconds else 'ms'}</uom>" in xml
    assert f"<uom>{'ft/s' if feet else 'm/s'}</uom>" in xml
    assert f"<units>{'ft' if feet else 'm'}</units>" in xml
    rows = _rows(dataset)
    # Written as the tables state them; the top receiver's velocity is an empty cell.
    assert (
        f">{rows[0]['travel_time']}, {rows[1]['travel_time']},{rows[1]['shear_velocity']} " in xml
    )


def test_the_reference_file_is_shaped_as_diggs_3_0_0_shapes_a_processed_survey() -> None:
    dataset = _dataset()
    root = _tree(geo.reference_xml(dataset))
    tests = root.findall("d:measurement/d:Test", NS)
    surveys = root.findall(f"d:measurement/d:{geo.SURVEY}", NS)
    borings = root.findall("d:samplingFeature/d:Borehole", NS)
    assert len(tests) == len(surveys) == len(borings) == 2
    ident = f"{{{GML}}}id"
    for test, survey, boring in zip(tests, surveys, borings, strict=True):
        name = boring.findtext("gml:name", namespaces=NS)
        own = [r for r in _rows(dataset) if r["location_id"] == name]
        depths, rows, _, _ = _cells(test)
        assert depths == [r["depth"] for r in own]
        assert rows == [[r["travel_time"], r["shear_velocity"]] for r in own]
        classes = [e.text for e in test.iter(_q("propertyClass"))]
        assert classes == ["TT", "shear_velocity"]
        assert all(
            "gp_properties.xml#" in e.get("codeSpace", "") for e in test.iter(_q("propertyClass"))
        )
        processing = test.find(f"d:procedure/d:{geo.PROCESSING}", NS)
        assert processing is not None
        assert processing.findtext("d:geophysicalMethod", namespaces=NS) == geo.METHOD
        assert survey.findtext("d:geophysicalMethod", namespaces=NS) == geo.METHOD
        # Each names the other, and both name the boring.
        there = "#" + boring.get(ident, "")
        for record in (test, survey):
            feature = record.find("d:samplingFeatureRef", NS)
            assert feature is not None and feature.get(HREF) == there
        back = processing.find("d:geophysicalFieldSurveyRef", NS)
        forth = survey.find("d:processedGeophysicalResultsRef", NS)
        assert back is not None and back.get(HREF) == "#" + survey.get(ident, "")
        assert forth is not None and forth.get(HREF) == "#" + test.get(ident, "")
        # A survey's outcome is required; the suite writes no field data file in it.
        outcome = survey.find("d:outcome/d:GP_SurveyResult", NS)
        assert outcome is not None and len(outcome) == 0
    assert b"dataPackage" not in geo.reference_xml(dataset)


@pytest.mark.parametrize("defect", _facts.DEFECTS)
def test_every_defect_of_the_suite_can_be_planted_and_is_reported(defect: str) -> None:
    xml = geo.reference_xml(_dataset())
    rule = DEFECT_RULES[defect]
    planted = pydiggs.validate_bytes(_challenge._defective(xml, defect))
    assert any(f.rule_id.startswith(rule) for f in planted.findings)
    assert not any(f.rule_id.startswith(rule) for f in pydiggs.validate_bytes(xml).findings)


# --- grading an export: the traps -------------------------------------------------------


def _where(row: Row) -> str:
    return f"geophysics/{row['location_id']}/{row['depth']}"


def test_a_second_shot_dropped_is_missing() -> None:
    dataset = _dataset()
    first, second = _twice(dataset)

    def drop(depths: list[str], rows: list[list[str]]) -> None:
        at = rows.index([second["travel_time"], second["shear_velocity"]])
        del depths[at], rows[at]

    xml = _rewritten(dataset, first["location_id"], drop)
    assert not _errors(xml)
    failed = _failed(_outcomes(dataset, xml))
    # In this seed the second shot has the higher travel time and the higher velocity:
    # the first reading of each is still there, the second is not, and nothing else fails.
    assert Decimal(second["travel_time"]) > Decimal(first["travel_time"])
    assert Decimal(second["shear_velocity"]) > Decimal(first["shear_velocity"])
    assert sorted(failed) == [f"{_where(first)}/shear_velocity/2", f"{_where(first)}/travel_time/2"]
    assert {o.check for o in failed.values()} == {"conformance.fact-missing"}


COLUMNS = ("travel_time", "shear_velocity")


def _gap(dataset: Dataset, column: str) -> int:
    """How far apart the two shots are in ``column``, in units of its last place."""
    first, second = _twice(dataset)
    unit = Decimal(1).scaleb(-len(first[column].partition(".")[2]))
    return int(abs(Decimal(first[column]) - Decimal(second[column])) / unit)


def test_the_two_shots_are_never_closer_than_two_last_places() -> None:
    # One unit apart, the mean of the two would be within half a unit of both: it would
    # be graded as either reading, and as the answer to the question about the longer.
    gaps = {c: [_gap(_dataset(f"g{n}"), c) for n in range(400)] for c in COLUMNS}
    assert geo.MIN_GAP == 2
    for column in COLUMNS:
        assert min(gaps[column]) == geo.MIN_GAP, column  # the edge is drawn, and tested below
        assert max(gaps[column]) <= 30


@pytest.mark.parametrize("column", COLUMNS)
def test_two_shots_averaged_are_neither_reading(column: str) -> None:
    # The seed whose two shots are as close as they get in ``column``.
    data = _dataset(_seed_where(lambda d: _gap(d, column) == geo.MIN_GAP))
    first, second = _twice(data)

    def average(depths: list[str], rows: list[list[str]]) -> None:
        at = rows.index([first["travel_time"], first["shear_velocity"]])
        rows[at] = [str((Decimal(first[c]) + Decimal(second[c])) / 2) for c in COLUMNS]
        del depths[at + 1], rows[at + 1]

    xml = _rewritten(data, first["location_id"], average)
    assert not _errors(xml)
    failed = _failed(_outcomes(data, xml))
    assert sorted(failed) == sorted(f"{_where(first)}/{c}/{n}" for c in COLUMNS for n in (1, 2))
    for column_name in COLUMNS:
        assert failed[f"{_where(first)}/{column_name}/1"].check == "conformance.value-differs"
        assert failed[f"{_where(first)}/{column_name}/2"].check == "conformance.fact-missing"


@pytest.mark.parametrize("where", ["above the top receiver", "below the last receiver"])
def test_a_reading_at_a_depth_the_tables_do_not_have_is_not_caught(where: str) -> None:
    # A known limit, as in every class that grades by depth: the tables say nothing of
    # those depths, so the key has no fact there (docs/conformance.md, known limits).
    dataset = _dataset()
    name = _rows(dataset)[0]["location_id"]

    def add(depths: list[str], rows: list[list[str]]) -> None:
        if where.startswith("above"):
            depths.insert(0, str(Decimal(depths[0]) / 2))
            rows.insert(0, ["0.001", "99"])
        else:
            depths.append(str(Decimal(depths[-1]) + 1))
            rows.append([str(Decimal(rows[-1][0]) * 2), "99"])

    xml = _rewritten(dataset, name, add)
    assert xml != geo.reference_xml(dataset) and not _errors(xml)
    assert not _failed(_outcomes(dataset, xml))
    # The added row is read, a travel time and a velocity; no fact looks at its depth.
    held = sum(len(v) for v in geo.observe(pydiggs.read_bytes(xml)).readings.values())
    plain = geo.observe(pydiggs.read_bytes(geo.reference_xml(dataset)))
    assert held == sum(len(v) for v in plain.readings.values()) + 2


def test_the_two_shots_in_the_other_order_are_found() -> None:
    dataset = _dataset()
    first, _second = _twice(dataset)

    def swap(depths: list[str], rows: list[list[str]]) -> None:
        at = rows.index([first["travel_time"], first["shear_velocity"]])
        rows[at], rows[at + 1] = rows[at + 1], rows[at]

    xml = _rewritten(dataset, first["location_id"], swap)
    assert xml != geo.reference_xml(dataset)
    assert not _failed(_outcomes(dataset, xml))


def test_a_velocity_at_the_top_receiver_is_invented() -> None:
    dataset = _dataset()
    top = _rows(dataset)[0]

    def zero(depths: list[str], rows: list[list[str]]) -> None:
        assert rows[0][1] == ""
        rows[0][1] = "0"

    xml = _rewritten(dataset, top["location_id"], zero)
    assert not _errors(xml)
    failed = _failed(_outcomes(dataset, xml))
    assert list(failed) == [f"{_where(top)}/shear_velocity/1"]
    (outcome,) = failed.values()
    assert outcome.check == "conformance.value-invented" and outcome.expected == "no value"


def test_a_velocity_marked_as_null_at_the_top_receiver_is_empty() -> None:
    dataset = _dataset()
    top = _rows(dataset)[0]
    root = _tree(geo.reference_xml(dataset))
    test = _test_of(root, dataset, top["location_id"])
    declared = test.findall(".//d:Property", NS)[1]
    etree.SubElement(declared, _q("nullValue")).text = "-9999"
    _, rows, _, values = _cells(test)
    rows[0][1] = "-9999"
    values.text = " ".join(",".join(row) for row in rows)
    xml = _bytes(root)
    assert not _errors(xml)
    assert not _failed(_outcomes(dataset, xml))


def test_a_reading_given_twice_is_one_reading() -> None:
    dataset = _dataset()
    row = _rows(dataset)[2]

    def again(depths: list[str], rows: list[list[str]]) -> None:
        depths.insert(2, depths[2])
        rows.insert(2, list(rows[2]))

    xml = _rewritten(dataset, row["location_id"], again)
    assert not _errors(xml)
    assert not _failed(_outcomes(dataset, xml))


def test_another_value_at_a_depth_shot_once_is_invented() -> None:
    dataset = _dataset()
    row = _rows(dataset)[2]
    assert row not in _twice(dataset)

    def more(depths: list[str], rows: list[list[str]]) -> None:
        depths.insert(3, depths[2])
        rows.insert(3, [str(Decimal(rows[2][0]) * 2), rows[2][1]])

    xml = _rewritten(dataset, row["location_id"], more)
    assert not _errors(xml)
    failed = _failed(_outcomes(dataset, xml))
    # The velocity is the same in both rows: one reading. The travel time is not.
    assert list(failed) == [f"{_where(row)}/travel_time/2"]
    assert failed[f"{_where(row)}/travel_time/2"].check == "conformance.value-invented"


@pytest.mark.parametrize("seconds", [True, False])
def test_a_travel_time_in_the_other_declared_unit_is_found(seconds: bool) -> None:
    dataset = _dataset(_seed_where(lambda d: _seconds(d) == seconds))
    root = _tree(geo.reference_xml(dataset))
    for test in root.findall("d:measurement/d:Test", NS):
        unit = test.find(".//d:Property/d:uom", NS)
        assert unit is not None and unit.text == ("s" if seconds else "ms")
        unit.text = "ms" if seconds else "s"
        _, rows, _, values = _cells(test)
        for row in rows:
            row[0] = str(Decimal(row[0]) * 1000 if seconds else Decimal(row[0]) / 1000)
        values.text = " ".join(",".join(row) for row in rows)
    xml = _bytes(root)
    assert not _errors(xml)
    assert not _failed(_outcomes(dataset, xml))


def test_a_velocity_in_metres_per_second_is_found_for_a_table_in_feet() -> None:
    dataset = _dataset(_seed_where(_feet))
    root = _tree(geo.reference_xml(dataset))
    for test in root.findall("d:measurement/d:Test", NS):
        unit = test.findall(".//d:Property/d:uom", NS)[1]
        assert unit.text == "ft/s"
        unit.text = "m/s"
        _, rows, _, values = _cells(test)
        for row in rows:
            row[1] = str(Decimal(row[1]) * Decimal("0.3048")) if row[1] else ""
        values.text = " ".join(",".join(row) for row in rows)
    xml = _bytes(root)
    assert not _errors(xml)
    assert not _failed(_outcomes(dataset, xml))


def test_a_unit_mislabelled_fails() -> None:
    dataset = _dataset(_seed_where(lambda d: not _seconds(d)))
    xml = geo.reference_xml(dataset).replace(b"<uom>ms</uom>", b"<uom>s</uom>")
    assert not _errors(xml)
    failed = _failed(_outcomes(dataset, xml))
    rows = _rows(dataset)
    assert len(failed) == len(rows)
    assert {o.check for o in failed.values()} == {"conformance.value-differs"}


def test_a_unit_of_the_wrong_kind_is_not_read_as_right() -> None:
    dataset = _dataset(_seed_where(lambda d: not _feet(d)))
    xml = geo.reference_xml(dataset).replace(b"<uom>m/s</uom>", b"<uom>m</uom>")
    failed = _failed(_outcomes(dataset, xml))
    velocities = [r for r in _rows(dataset) if r["shear_velocity"]]
    assert len(failed) == len(velocities)
    assert all("/shear_velocity/" in i for i in failed)
    assert {o.check for o in failed.values()} == {"conformance.value-differs"}


@pytest.mark.parametrize(
    ("element", "fact"),
    [(geo.SURVEY, "survey-method"), (geo.PROCESSING, "processing-method")],
)
def test_another_method_differs(element: str, fact: str) -> None:
    dataset = _dataset()
    name = _rows(dataset, "surveys")[0]["location_id"]
    root = _tree(geo.reference_xml(dataset))
    holder = next(root.iter(_q(element)))
    method = holder.find("d:geophysicalMethod", NS)
    assert method is not None
    method.text = "borehole seismic downhole source"
    xml = _bytes(root)
    # Valid: pyDIGGS's dictionary check does not look at the method a property is under.
    assert not _errors(xml)
    failed = _failed(_outcomes(dataset, xml))
    assert list(failed) == [f"geophysics/{name}/{fact}"]
    (outcome,) = failed.values()
    assert outcome.check == "conformance.value-differs"
    assert (outcome.expected, outcome.got) == (geo.METHOD, method.text)


def test_the_method_is_compared_as_written_but_for_white_space_around_it() -> None:
    dataset = _dataset()
    name = _rows(dataset, "surveys")[0]["location_id"]
    root = _tree(geo.reference_xml(dataset))
    method = next(root.iter(_q(geo.SURVEY))).find("d:geophysicalMethod", NS)
    assert method is not None
    method.text = f"\n   {geo.METHOD}\n  "
    assert not _failed(_outcomes(dataset, _bytes(root)))
    method.text = geo.METHOD.title()  # not a name of the schema: the reader is fed it anyway
    failed = _failed(_outcomes(dataset, _bytes(root)))
    assert list(failed) == [f"geophysics/{name}/survey-method"]


def test_a_survey_that_names_no_processed_results_is_missing_them() -> None:
    dataset = _dataset()
    name = _rows(dataset, "surveys")[0]["location_id"]
    root = _tree(geo.reference_xml(dataset))
    survey = next(root.iter(_q(geo.SURVEY)))
    ref = survey.find("d:processedGeophysicalResultsRef", NS)
    assert ref is not None
    survey.remove(ref)
    xml = _bytes(root)
    assert not _errors(xml)
    failed = _failed(_outcomes(dataset, xml))
    assert list(failed) == [f"geophysics/{name}/processed-results"]
    assert failed[f"geophysics/{name}/processed-results"].check == "conformance.fact-missing"


def test_a_survey_that_names_the_test_of_another_boring_is_missing_its_own() -> None:
    dataset = _dataset()
    names = [r["location_id"] for r in _rows(dataset, "surveys")]
    root = _tree(geo.reference_xml(dataset))
    first, second = root.findall(f"d:measurement/d:{geo.SURVEY}", NS)
    one = first.find("d:processedGeophysicalResultsRef", NS)
    other = second.find("d:processedGeophysicalResultsRef", NS)
    assert one is not None and other is not None
    one.set(HREF, other.get(HREF, ""))
    xml = _bytes(root)
    assert not _errors(xml)
    assert list(_failed(_outcomes(dataset, xml))) == [f"geophysics/{names[0]}/processed-results"]


@pytest.mark.parametrize("part", ["d:outcome/d:TestResult", "d:procedure/*"])
def test_a_survey_that_names_a_part_of_the_test_is_missing_its_results(part: str) -> None:
    # The reference names the Test. One to the test's result or its procedure resolves
    # to something inside the same test, and is not a reference to the test.
    dataset = _dataset()
    name = _rows(dataset, "surveys")[0]["location_id"]
    root = _tree(geo.reference_xml(dataset))
    survey = next(root.iter(_q(geo.SURVEY)))
    ref = survey.find("d:processedGeophysicalResultsRef", NS)
    assert ref is not None
    test = next(
        t for t in root.findall("d:measurement/d:Test", NS) if f"#{t.get(GML_ID)}" == ref.get(HREF)
    )
    inner = test.find(part, NS)
    assert inner is not None
    inner_id = inner.get(GML_ID) or f"{test.get(GML_ID)}.part"
    inner.set(GML_ID, inner_id)
    ref.set(HREF, f"#{inner_id}")
    xml = _bytes(root)
    model = pydiggs.read_bytes(xml)
    assert any(
        link.relation == "processedGeophysicalResults" and link.target is not None
        for link in model.links
    )
    failed = _failed(_outcomes(dataset, xml))
    assert list(failed) == [f"geophysics/{name}/processed-results"]


def test_a_reference_to_a_test_that_is_no_processing_differs() -> None:
    dataset = _dataset()
    name = _rows(dataset, "surveys")[0]["location_id"]
    model = pydiggs.read_bytes(geo.reference_xml(dataset))
    test = next(m for m in model.measurements if geo.is_processed(m))
    assert test.procedure is not None
    other = dataclasses.replace(
        test, procedure=dataclasses.replace(test.procedure, type="StaticConePenetrationTest")
    )
    measurements = tuple(other if m is test else m for m in model.measurements)
    seen = geo.observe(dataclasses.replace(model, measurements=measurements))
    outcomes = {f.id: _facts.match(f, seen) for f in geo.facts(dataset)}
    link = outcomes[f"geophysics/{name}/processed-results"]
    assert (link.status, link.got) == ("differs", "StaticConePenetrationTest")


def test_a_renamed_boring_is_missing() -> None:
    dataset = _dataset()
    name = _rows(dataset, "surveys")[0]["location_id"]
    xml = geo.reference_xml(dataset).replace(
        f"<gml:name>{name}</gml:name>".encode(), b"<gml:name>Elsewhere</gml:name>"
    )
    failed = _failed(_outcomes(dataset, xml))
    mine = [f.id for f in geo.facts(dataset) if f.feature == name and f.kind != "absent"]
    assert sorted(failed) == sorted(mine)


def test_the_results_split_over_two_tests_are_found() -> None:
    # A file may give the travel times in one Test and the velocities in another.
    dataset = _dataset()
    first, _second = _twice(dataset)
    root = _tree(geo.reference_xml(dataset))
    test = _test_of(root, dataset, first["location_id"])
    holder = test.getparent()
    assert holder is not None
    twin = copy.deepcopy(holder)
    ident = f"{{{GML}}}id"
    for element in twin.iter():
        if element.get(ident):
            element.set(ident, element.get(ident, "") + ".b")
    for kept, tree in ((0, test), (1, twin[0])):
        properties = tree.findall(".//d:Property", NS)
        dropped = properties[1 - kept]
        parent = dropped.getparent()
        assert parent is not None
        parent.remove(dropped)
        properties[kept].set("index", "1")
        depths, rows, positions, values = _cells(tree)
        # A row of one empty cell cannot be written: the top receiver has no velocity row.
        held = [(depth, row[kept]) for depth, row in zip(depths, rows, strict=True) if row[kept]]
        positions.text = " ".join(depth for depth, _ in held)
        values.text = " ".join(cell for _, cell in held)
    holder.addnext(twin)
    xml = _bytes(root)
    assert not _errors(xml)
    assert not _failed(_outcomes(dataset, xml))


def test_garbage_in_a_cell_is_left_out() -> None:
    dataset = _dataset()
    row = _rows(dataset)[1]

    def spoil(depths: list[str], rows: list[list[str]]) -> None:
        rows[1][0] = "nan"  # not valid DIGGS: the reader is fed it anyway

    seen = geo.observe(pydiggs.read_bytes(_rewritten(dataset, row["location_id"], spoil)))
    assert all(math.isfinite(v) for found in seen.readings.values() for _, v, _ in found)
    failed = _failed({f.id: _facts.match(f, seen) for f in geo.facts(dataset)})
    assert list(failed) == [f"{_where(row)}/travel_time/1"]


def test_a_test_of_another_procedure_keeps_its_plain_keys() -> None:
    # Only the results of a GeophysicalProcessing are numbered at their depths.
    spt = conformance.new("spt-export", product="Demo", version="1", seed="demo").reference()
    model = pydiggs.read_bytes(spt)
    assert geo.observe(model).readings == _facts.observe(model).readings
    assert geo.observe(model).texts == {}


# --- the cost of reading ----------------------------------------------------------------


def _grown(model: Model, times: int) -> Model:
    """``model`` with every test and survey, and their links, held ``times`` times over."""
    measurements = []
    links = [link for link in model.links if link.source not in {m.key for m in model.measurements}]
    own = [link for link in model.links if link.source in {m.key for m in model.measurements}]
    keys = {m.key for m in model.measurements}
    for n in range(times):
        measurements.extend(dataclasses.replace(m, key=f"{m.key}/{n}") for m in model.measurements)
        for link in own:
            target = f"{link.target}/{n}" if link.target in keys else link.target
            links.append(dataclasses.replace(link, source=f"{link.source}/{n}", target=target))
    return dataclasses.replace(model, measurements=tuple(measurements), links=tuple(links))


@pytest.mark.scaling
def test_observing_and_accepting_are_linear_in_the_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    model = pydiggs.read_bytes(geo.reference_xml(_dataset()))
    work = [0]

    def counted(module: object, name: str) -> None:
        original = getattr(module, name)

        def counting(*args: object, **kwargs: object) -> object:
            work[0] += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(module, name, counting)

    # Everything the reader and the checks do per measurement, per row and per reading
    # goes through one of these.
    for name in ("_feature_key", "_close", "_depths", "_filled", "_cell_number"):
        counted(_facts, name)
    counted(geo, "is_processed")
    family = next(f for f in conformance.families() if f.id == "geophysics")
    checks = _registry.acceptance(family).checks
    spent: dict[str, list[int]] = {"observe": [], **{r.id: [] for r, _ in checks}}
    for times in (100, 200):
        grown = _grown(model, times)
        assert len(grown.measurements) == 4 * times
        work[0] = 0
        seen = geo.observe(grown)
        spent["observe"].append(work[0])
        boring = model.features[0].key
        assert len(seen.texts[(boring, geo.SURVEY, geo.RESULTS_KEY)]) == times
        assert len(seen.texts[(boring, geo.PROCESSING, geo.METHOD_KEY)]) == times
        for requirement, check in checks:
            work[0] = 0
            found = check(grown)
            assert found.failed == 0
            spent[requirement.id].append(work[0])
    for what, (small, large) in spent.items():
        # Twice the tests is twice the work, with nothing that grows faster.
        assert small > 0 and large <= 2.05 * small, (what, small, large)


@pytest.mark.scaling
def test_observing_and_accepting_are_linear_in_the_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    dataset = _dataset()
    name = _rows(dataset)[0]["location_id"]
    work = [0]

    def counted(name: str) -> None:
        original = getattr(_facts, name)

        def counting(*args: object, **kwargs: object) -> object:
            work[0] += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(_facts, name, counting)

    for counter in ("_close", "_cell_number"):
        counted(counter)
    family = next(f for f in conformance.families() if f.id == "geophysics")
    checks = _registry.acceptance(family).checks
    spent: dict[str, list[int]] = {"observe": []}
    cells: dict[str, list[int]] = {r.id: [] for r, _ in checks if r.id == "accept.position"}
    for count in (4_000, 8_000):

        def grow(depths: list[str], rows: list[list[str]], count: int = count) -> None:
            depths[:] = [str(Decimal(n) / 4) for n in range(1, count + 1)]
            # Every fourth depth holds two readings, as a depth shot twice does.
            depths[3::4] = depths[2::4]
            rows[:] = [[str(n), str(100 + n)] for n in range(1, count + 1)]

        model = pydiggs.read_bytes(_rewritten(dataset, name, grow))
        work[0] = 0
        seen = geo.observe(model)
        spent["observe"].append(work[0])
        boring = model.features[0].key
        assert len(seen.readings[(boring, geo.PROCESSING, "reading[1]:TT")]) == count * 3 // 4
        assert len(seen.readings[(boring, geo.PROCESSING, "reading[2]:TT")]) == count // 4
        for requirement, check in checks:
            found = check(model)
            assert found.failed == 0
            if requirement.id == "accept.position":
                filled = sum(
                    sum(_facts._filled(column))
                    for test in model.measurements
                    for table in test.results
                    for column in table.columns
                )
                cells[requirement.id].append(filled)
    small, large = spent["observe"]
    # Twice the rows is twice the work: each cell is read once and compared a few times.
    assert small >= 2 * 4_000 and large <= 2.05 * small, (small, large)
    assert cells["accept.position"][1] <= 2.05 * cells["accept.position"][0]


@pytest.mark.scaling
def test_many_readings_at_one_depth_are_numbered_in_one_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = [0]
    original = _facts._close

    def counting(a: float, b: float, tol: float) -> bool:
        calls[0] += 1
        return original(a, b, tol)

    monkeypatch.setattr(_facts, "_close", counting)
    spent = []
    for count in (20_000, 40_000):
        found = [(6.0, float(n), "s") for n in range(count)]
        calls[0] = 0
        numbered = list(geo._numbered(found))
        spent.append(calls[0])
        assert [n for n, _ in numbered] == list(range(1, count + 1))
    assert spent[1] <= 2.05 * spent[0] and spent[0] <= 3 * 20_000


def test_readings_are_numbered_at_each_depth_lowest_first() -> None:
    found = [
        (2.0, 0.01, "s"),
        (4.0, 0.02, "s"),
        (4.0, 0.02, "s"),  # given twice: one reading
        (4.0, 0.03, "s"),
        (4.0000000000001, 0.04, "s"),  # the same depth, written in another unit
        (6.0, 0.05, ""),
        (6.0, 0.05, "s"),  # another unit is another reading
    ]
    assert [n for n, _ in geo._numbered(found)] == [1, 1, 2, 3, 1, 2]
    assert list(geo._numbered([])) == []


def test_one_depth_spelled_two_ways_is_still_numbered_lowest_first() -> None:
    # Sorted by depth, the higher value comes first: 20.00 ft, and the same depth as a
    # float a rounding above it. They are one depth, and the lower value is reading 1.
    found = sorted([(20.000000000001, 0.3, "s"), (20.0, 0.5, "s"), (20.0, 0.5, "s")])
    assert [value for _, value, _ in found] == [0.5, 0.5, 0.3]
    assert list(geo._numbered(found)) == [
        (1, (20.000000000001, 0.3, "s")),
        (2, (20.0, 0.5, "s")),
    ]
    # Three spellings and a value given twice: still one depth, three readings in order.
    more = sorted(
        [
            (20.0, 0.5, "s"),
            (20.000000000001, 0.3, "s"),
            (20.000000000002, 0.5, "s"),
            (19.999999999999, 0.7, "s"),
        ]
    )
    assert [(n, value) for n, (_, value, _) in geo._numbered(more)] == [
        (1, 0.3),
        (2, 0.5),
        (3, 0.7),
    ]


def test_a_link_to_nothing_and_a_test_on_no_feature_are_not_read() -> None:
    dataset = _dataset()
    model = pydiggs.read_bytes(geo.reference_xml(dataset))
    survey = next(m for m in model.measurements if m.element == geo.SURVEY)
    relation = "processedGeophysicalResults"
    dangling = Link(source=survey.key, relation=relation, target=None, href="#gone", resolved=False)
    boring = model.features[0].key  # no survey: a reference from it is not a survey's
    stray = Link(source=boring, relation=relation, target=survey.key, href="#x", resolved=True)
    grown = dataclasses.replace(model, links=(*model.links, dangling, stray))
    assert geo.observe(grown).texts == geo.observe(model).texts
    unplaced = tuple(
        dataclasses.replace(m, feature=None) if m is survey else m for m in model.measurements
    )
    seen = geo.observe(dataclasses.replace(model, measurements=unplaced))
    assert len(seen.texts[(model.features[1].key, geo.SURVEY, geo.RESULTS_KEY)]) == 1
    assert (model.features[0].key, geo.SURVEY, geo.RESULTS_KEY) not in seen.texts


# --- the export challenge ---------------------------------------------------------------


def test_a_wrong_export_fails_the_class_with_its_checks() -> None:
    challenge = _challenge_for(EXPORT)
    dataset = challenge.dataset()
    first, second = _twice(dataset)

    def drop(depths: list[str], rows: list[list[str]]) -> None:
        at = rows.index([second["travel_time"], second["shear_velocity"]])
        del depths[at], rows[at]

    result = conformance.grade(challenge, _rewritten(dataset, first["location_id"], drop))
    assert not result.passed
    assert result.stage("validation").status == "pass" and result.stage("core").status == "pass"
    items = result.stage("fidelity").items
    assert len(items) == 2 and all(i.id.startswith(_where(first)) for i in items)


def test_an_export_challenge_is_plain_tables(tmp_path: Path) -> None:
    challenge = _challenge_for(EXPORT)
    folder = challenge.write(tmp_path / "challenge")
    names = {p.name for p in folder.iterdir()}
    assert names == {
        "project.csv",
        "locations.csv",
        "surveys.csv",
        "downhole.csv",
        "columns.csv",
        "README.md",
        "challenge.json",
    }
    with (folder / "downhole.csv").open(newline="", encoding="utf-8") as handle:
        written = list(csv.DictReader(handle))
    assert written == _rows(challenge.dataset())
    assert written[0]["shear_velocity"] == ""
    readme = (folder / "README.md").read_text("utf-8")
    assert "`GeophysicalProcessing`" in readme and "shot twice" in readme
    assert "no velocity is worked out" in readme
    # The field data files are not graded, and the challenge names none.
    everything = b"".join(challenge.files.values()).decode("utf-8")
    assert "dataPackage" not in everything and "data file" not in everything


def test_the_challenge_names_the_element_of_every_value() -> None:
    challenge = _challenge_for(EXPORT)
    columns = challenge.files["columns.csv"].decode("utf-8")
    readme = challenge.files["README.md"].decode("utf-8")
    for named in ("geophysicalMethod", geo.SURVEY, geo.PROCESSING, "TT", "shear_velocity"):
        assert named in columns and named in readme, named
    assert "processedGeophysicalResultsRef" in readme


#: SHA-256 of the README of seed ``demo`` under suite 1.0-beta.4, as pyDIGGS 1.22.0 wrote it.
READMES_OF_1_22_0 = {
    "deep-foundations-export": "6de1117c49fa4c996d70a1687edee970b3cb0c38543f470315fa8280f65c2604",
    "grouting-export": "f63a9dccfb6860e51c2c33eb2b45513bda6eed573080781841094effc339ed01",
    "monitoring-import": "e49e94666c7bca0eb115f9398ef23d22c2c8af5cbff1c21b1398084bb1495481",
}


@pytest.mark.parametrize("class_id", sorted(READMES_OF_1_22_0))
def test_the_readme_of_another_class_is_as_it_was(
    class_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The pile and grouting challenges are plain tables too, on the path the notes are on.
    readme = _challenge_for(class_id).files["README.md"]
    assert conformance.SUITE_VERSION == "1.0-beta.4"
    assert hashlib.sha256(readme).hexdigest() == READMES_OF_1_22_0[class_id]
    without = {k: v for k, v in _challenge._GRADED_TOO.items() if k != geo.SCENARIO}
    monkeypatch.setattr(_challenge, "_GRADED_TOO", without)
    monkeypatch.setattr(_challenge, "_SCOPE", {})
    assert _challenge_for(class_id).files["README.md"] == readme
    assert _challenge_for(EXPORT).files["README.md"] != _challenge_for(class_id).files["README.md"]


@pytest.mark.parametrize("class_id", [EXPORT, IMPORT])
def test_the_readme_says_first_how_little_of_geophysics_the_class_is(class_id: str) -> None:
    # The class list, a scorecard and the evidence show only the family's title.
    readme = _challenge_for(class_id).files["README.md"].decode("utf-8")
    scope = (
        "This class is processed downhole seismic results only. It is not a test of\n"
        "geophysics in general: no other geophysical method is graded.\n"
    )
    assert scope in readme
    assert readme.index(scope) < readme.index("## What to do")
    assert set(_challenge._SCOPE) == {geo.SCENARIO}


# --- the import challenge ---------------------------------------------------------------


def _right_answers(challenge: conformance.Challenge) -> dict[str, str]:
    asked = _registry.questions(challenge.dataset(), challenge.stream)
    return {q.id: q.expected for q in asked}


@settings(max_examples=6, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=SEEDS)
def test_the_right_answers_pass_and_the_defect_is_reported(seed: str) -> None:
    challenge = _challenge_for(IMPORT, seed)
    assert challenge.files["challenge.xml"] == challenge.reference()
    answers = _right_answers(challenge)
    result = conformance.grade(challenge, json.dumps(answers).encode())
    assert result.passed, result.to_text()
    assert result.stage("robustness").status == "pass"
    report = pydiggs.validate_bytes(challenge.files["defective.xml"])
    assert any(
        f.rule_id.startswith(DEFECT_RULES[answers["robustness.defect"]]) for f in report.findings
    )


def _asked_row(text: str, rows: list[Row], length: str) -> Row:
    """The one reading a question's text names by its depth and boring."""
    (found,) = [r for r in rows if f" at {r['depth']} {length} in {r['location_id']}?" in text]
    return found


def test_the_questions_are_answered_by_the_tables() -> None:
    for seed in ("demo", "s1", "s2", "s3"):
        dataset = _dataset(seed)
        asked = {q.id: q for q in geo.questions(dataset, seed)}
        assert list(asked) == [
            "core.project-name",
            "core.locations",
            "core.total-depth",
            "values.readings",
            "values.travel-time",
            "values.velocity",
            "values.no-velocity",
            "values.repeated",
            "values.method",
            "robustness.defect",
        ]
        rows = _rows(dataset)
        first, second = _twice(dataset)
        held = [r for r in rows if r["location_id"] == first["location_id"]]
        assert first["location_id"] in asked["values.readings"].text
        assert asked["values.readings"].expected == str(len(held))
        length = _unit(dataset, "depth")
        asked_text = {q: found.text for q, found in asked.items()}

        def row_of(
            question: str,
            texts: dict[str, str] = asked_text,
            length: str = length,
            rows: list[Row] = rows,
        ) -> Row:
            return _asked_row(texts[question], rows, length)

        # The depth with no velocity is the top receiver of the boring the question names.
        (top,) = [
            r
            for r in rows
            if not r["shear_velocity"]
            and f" in {r['location_id']} has " in asked["values.no-velocity"].text
        ]
        assert Decimal(asked["values.no-velocity"].expected) == Decimal(top["depth"])
        assert asked["values.no-velocity"].unit == length
        longer = max(Decimal(first["travel_time"]), Decimal(second["travel_time"]))
        repeated = asked["values.repeated"]
        assert Decimal(repeated.expected) == longer
        assert (
            f"in {first['location_id']} was shot twice at {first['depth']} {length}"
            in repeated.text
        )
        # Its allowance is half a last place, and the question says the 0.5 % is not given.
        assert "0.5 %" in repeated.text and "does not apply" in repeated.text
        unit = Decimal(1).scaleb(-len(first["travel_time"].partition(".")[2]))
        assert repeated.tol == pytest.approx(float(unit) / 2)
        assert repeated.tol < float(unit) * geo.MIN_GAP / 2
        assert asked["values.method"].kind == "text"
        assert asked["values.method"].expected == geo.METHOD
        seconds, feet = _seconds(dataset), _feet(dataset)
        travel, fast = row_of("values.travel-time"), row_of("values.velocity")
        assert asked["values.travel-time"].unit == ("ms" if seconds else "s")
        assert float(asked["values.travel-time"].expected) == pytest.approx(
            float(travel["travel_time"]) * (1000 if seconds else 0.001)
        )
        assert asked["values.velocity"].unit == ("m/s" if feet else "ft/s")
        assert float(asked["values.velocity"].expected) == pytest.approx(
            float(fast["shear_velocity"]) * 0.3048
            if feet
            else float(fast["shear_velocity"]) / 0.3048
        )
        assert repeated.unit == _unit(dataset, "travel_time")
        # Neither asks about the depth shot twice: its answer would be one of two.
        place = (first["location_id"], first["depth"])
        assert (travel["location_id"], travel["depth"]) != place
        assert (fast["location_id"], fast["depth"]) != place
        assert asked["robustness.defect"].expected in _facts.DEFECTS


def test_a_question_asks_for_a_source_value_in_the_other_unit() -> None:
    dataset = _dataset(_seed_where(_feet))
    question = {q.id: q for q in geo.questions(dataset, "demo")}["values.velocity"]
    row = next(
        r
        for r in _rows(dataset)
        if f"at {r['depth']} ft in {r['location_id']}?" in question.text and r["shear_velocity"]
    )
    assert float(question.expected) == pytest.approx(float(row["shear_velocity"]) * 0.3048)
    assert question.tol >= abs(float(question.expected)) * 0.00499  # 0.5 %, as written


def test_only_the_longer_travel_time_answers_the_question_about_the_two_shots() -> None:
    # The seed whose two travel times are as close as they get: two last places.
    seed = _seed_where(lambda d: _gap(d, "travel_time") == geo.MIN_GAP)
    challenge = _challenge_for(IMPORT, seed)
    assert challenge.dataset().tables[1:] == _dataset(seed).tables[1:]
    first, second = _twice(challenge.dataset())
    answers = _right_answers(challenge)
    shorter, longer = sorted((Decimal(first["travel_time"]), Decimal(second["travel_time"])))
    unit = (longer - shorter) / geo.MIN_GAP

    def passes(answer: Decimal) -> bool:
        given = answers | {"values.repeated": str(answer)}
        result = conformance.grade(challenge, json.dumps(given).encode())
        if not result.passed:
            assert [i.id for i in result.stage("values").items] == ["values.repeated"]
        return result.passed

    assert passes(longer)
    assert not passes(shorter)
    assert not passes((longer + shorter) / 2)  # the mean of the two is not the longer
    # Half a last place either way, and no more.
    assert passes(longer - unit * Decimal("0.4")) and passes(longer + unit * Decimal("0.4"))
    assert not passes(longer - unit * Decimal("0.6"))
    assert not passes(longer + unit * Decimal("0.6"))


def test_a_velocity_is_answered_within_half_a_percent() -> None:
    challenge = _challenge_for(IMPORT)
    answers = _right_answers(challenge)
    right = Decimal(answers["values.velocity"])
    for factor, passed in (("1.004", True), ("0.996", True), ("1.006", False), ("0.994", False)):
        given = answers | {"values.velocity": str(right * Decimal(factor))}
        result = conformance.grade(challenge, json.dumps(given).encode())
        assert result.passed is passed, factor


def test_the_method_is_answered_in_any_letter_case() -> None:
    challenge = _challenge_for(IMPORT)
    answers = _right_answers(challenge)
    answers["values.method"] = f"  {answers['values.method'].upper()}  "
    assert conformance.grade(challenge, json.dumps(answers).encode()).passed


@pytest.mark.parametrize(
    "question",
    [
        "values.readings",
        "values.travel-time",
        "values.velocity",
        "values.no-velocity",
        "values.repeated",
        "values.method",
    ],
)
def test_a_wrong_import_answer_is_named(question: str) -> None:
    challenge = _challenge_for(IMPORT)
    answers = _right_answers(challenge) | {question: "123456"}
    result = conformance.grade(challenge, json.dumps(answers).encode())
    assert not result.passed
    assert [i.id for i in result.stage("values").items] == [question]


# --- acceptance -------------------------------------------------------------------------


def _statuses(result: conformance.Acceptance) -> dict[str, str]:
    return {o.requirement.id: o.status for o in result.outcomes}


def test_the_family_has_its_own_requirements() -> None:
    found = conformance.requirements("geophysics")
    assert [r.id for r in found] == [
        "accept.diggs-3",
        "accept.valid",
        "accept.present",
        "accept.located",
        "accept.result",
        "accept.position",
    ]
    present = next(r for r in found if r.id == "accept.present")
    assert geo.PROCESSING in present.text and geo.SURVEY in present.text
    result = next(r for r in found if r.id == "accept.result")
    assert "gp_properties.xml" in result.source and "geophysicalMethod" in result.source


def test_the_reference_file_is_accepted_as_a_geophysics_delivery() -> None:
    result = conformance.accept(_challenge_for(EXPORT).reference(), "geophysics")
    assert result.accepted
    assert set(_statuses(result).values()) == {"pass"}
    counts = {o.requirement.id: (o.passed, o.total) for o in result.outcomes}
    assert counts["accept.located"] == counts["accept.result"] == (2, 2)


def test_the_generic_test_profile_would_not_fit() -> None:
    # The dictionary a test profile looks in defines no property for the processing.
    family = next(f for f in conformance.families() if f.id == "geophysics")
    model = pydiggs.read_bytes(_challenge_for(EXPORT).reference())
    generic = {
        requirement.id: check(model)
        for requirement, check in _requirements.test_profile(family).checks
    }
    assert generic["accept.result"].failed == 2
    assert _registry.acceptance(family).checks[2][1](model).failed == 0


def test_a_file_of_another_family_is_not_a_geophysics_delivery() -> None:
    piles = _challenge_for("deep-foundations-export").reference()
    statuses = _statuses(conformance.accept(piles, "geophysics"))
    assert statuses["accept.valid"] == "pass" and statuses["accept.present"] == "fail"
    geophysics = _challenge_for(EXPORT).reference()
    assert _statuses(conformance.accept(geophysics, "spt"))["accept.present"] == "fail"


def test_surveys_with_no_processed_result_are_not_a_delivery_of_results() -> None:
    root = _tree(_challenge_for(EXPORT).reference())
    for holder in root.findall("d:measurement", NS):
        if holder.find("d:Test", NS) is not None:
            root.remove(holder)
    for ref in list(root.iter(_q("processedGeophysicalResultsRef"))):
        parent = ref.getparent()
        assert parent is not None
        parent.remove(ref)
    xml = _bytes(root)
    assert not _errors(xml)
    statuses = _statuses(conformance.accept(xml, "geophysics"))
    assert statuses["accept.valid"] == "pass" and statuses["accept.present"] == "fail"


def test_a_property_the_dictionary_does_not_define_for_the_method_is_no_result() -> None:
    # Valid for pyDIGGS, whose dictionary check does not look at the method; the
    # requirement does, as the dictionary states it.
    xml = _challenge_for(EXPORT).reference()
    for method in (
        "borehole seismic downhole source",
        "multichannel analysis of surface waves (MASW)",
    ):
        other = xml.replace(geo.METHOD.encode(), method.encode())
        assert not _errors(other)
        result = conformance.accept(other, "geophysics")
        statuses = _statuses(result)
        # Under the downhole source the dictionary allows the travel time, not the velocity.
        expected = "pass" if method.startswith("borehole") else "fail"
        assert statuses["accept.result"] == expected, method
        assert statuses["accept.present"] == statuses["accept.located"] == "pass"
        # A method the dictionary names nothing for is said to be that, not a missing value.
        none_defined = f"defines no property for the method {method!r}"
        assert (none_defined in result.to_text()) == (expected == "fail")
        assert "reports no value of a property" not in result.to_text()


def test_a_test_that_reports_only_null_marks_reports_nothing() -> None:
    root = _tree(_challenge_for(EXPORT).reference())
    test = root.findall("d:measurement/d:Test", NS)[0]
    for declared in test.iter(_q("Property")):
        etree.SubElement(declared, _q("nullValue")).text = "-999"
    _, rows, _, values = _cells(test)
    values.text = " ".join("-999,-999" for _ in rows)
    xml = _bytes(root)
    assert not _errors(xml)
    result = conformance.accept(xml, "geophysics")
    statuses = _statuses(result)
    assert statuses["accept.present"] == "pass" and statuses["accept.result"] == "fail"
    failing = next(o for o in result.outcomes if o.requirement.id == "accept.result")
    assert (failing.passed, failing.total) == (1, 2)
    assert (
        f"reports no value of a property the DIGGS geophysics dictionary defines for the method {geo.METHOD!r}"
        in " ".join(result.to_text().split())
    )


def test_a_result_with_no_depth_fails_its_position_only() -> None:
    root = _tree(_challenge_for(EXPORT).reference())
    test = root.findall("d:measurement/d:Test", NS)[0]
    location = test.find(".//d:MultiPointLocation", NS)
    assert location is not None
    del location.attrib["srsName"]  # positions along nothing: no unit, no depth
    xml = _bytes(root)
    assert not _errors(xml)
    statuses = _statuses(conformance.accept(xml, "geophysics"))
    assert statuses.pop("accept.position") == "fail"
    assert set(statuses.values()) == {"pass"}


def test_depths_along_the_other_borings_system_fail_position_only() -> None:
    # Each boring has its own linear referencing system. Results of the first boring
    # placed along the second boring's system, in the same unit, read as the same depths;
    # accept says the system is another feature's.
    root = _tree(_challenge_for(EXPORT).reference())
    tests = root.findall("d:measurement/d:Test", NS)
    first = tests[0].find(".//d:MultiPointLocation", NS)
    second = tests[1].find(".//d:MultiPointLocation", NS)
    assert first is not None and second is not None
    assert first.get("srsName") != second.get("srsName")
    first.set("srsName", second.get("srsName"))
    xml = _bytes(root)
    assert not _errors(xml)
    result = conformance.accept(xml, "geophysics")
    statuses = _statuses(result)
    assert statuses.pop("accept.position") == "fail"
    assert set(statuses.values()) == {"pass"}
    items = result.outcome("accept.position").items
    assert len(items) == 1
    assert "linear referencing system of another feature" in items[0][1]


def test_a_test_on_no_feature_is_not_located() -> None:
    model = pydiggs.read_bytes(_challenge_for(EXPORT).reference())
    family = next(f for f in conformance.families() if f.id == "geophysics")
    test = next(m for m in model.measurements if geo.is_processed(m))
    adrift = tuple(
        dataclasses.replace(m, feature=None) if m is test else m for m in model.measurements
    )
    checks = {requirement.id: check for requirement, check in _registry.acceptance(family).checks}
    found = checks["accept.located"](dataclasses.replace(model, measurements=adrift))
    assert (found.passed, found.total, found.failed) == (1, 2, 1)


def test_docstring_examples_run() -> None:
    for module in (geo, _requirements):
        failed, attempted = doctest.testmod(module, optionflags=doctest.ELLIPSIS)
        assert failed == 0 and attempted
