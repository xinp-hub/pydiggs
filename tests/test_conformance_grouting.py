"""The grouting scenario: grout holes, their stages and the stages' injection logs."""

from __future__ import annotations

import csv
import dataclasses
import doctest
import hashlib
import io
import json
import math
import re
from collections.abc import Callable
from decimal import Decimal
from importlib import resources
from itertools import pairwise
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from lxml import etree

import pydiggs
from pydiggs import conformance
from pydiggs.conformance import _challenge, _facts, _registry, _requirements
from pydiggs.conformance import _grouting as grt
from pydiggs.conformance._monitoring import _minutes, _stamp, _utc, _zone_of
from pydiggs.conformance._requirements import defined_properties
from pydiggs.conformance._scenario import Dataset
from pydiggs.model import ExtraNode, Model
from pydiggs.units import UnitConverter

SEEDS = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=12)
DIGGS = "http://diggsml.org/schemas/3"
GML = "http://www.opengis.net/gml/3.2"
NS = {"d": DIGGS, "gml": GML}
EXPORT, IMPORT = "grouting-export", "grouting-import"
TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:Z|[+-]\d\d:\d\d)")
DEFECT_RULES = {
    "broken-reference": "context.xlink-href-resolves",
    "unknown-property": "dictionary.",
    "invalid-unit": "schema.",
}
Row = dict[str, str]


def _dataset(seed: str = "demo") -> Dataset:
    return grt.build(f"1.0-beta.4|grouting|{seed}", "ABC123")


def _seed_where(found: Callable[[Dataset], bool]) -> str:
    for n in range(200):
        if found(_dataset(f"s{n}")):
            return f"s{n}"
    raise AssertionError("no such seed")


def _rows(dataset: Dataset, table: str) -> list[Row]:
    found = dataset.table(table)
    return [dict(zip([f.name for f in found.fields], row, strict=True)) for row in found.rows]


def _unit(dataset: Dataset, table: str, column: str) -> str:
    return next(f.unit for f in dataset.table(table).fields if f.name == column)


def _metric(dataset: Dataset) -> bool:
    return _unit(dataset, "stages", "max_pressure") == "bar"


def _offset(dataset: Dataset) -> bool:
    return not _rows(dataset, "stages")[0]["start_time"].endswith("Z")


def _outcomes(dataset: Dataset, xml: bytes) -> dict[str, _facts.Outcome]:
    seen = grt.observe(pydiggs.read_bytes(xml))
    return {f.id: _facts.match(f, seen) for f in grt.facts(dataset)}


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


def _stage_element(root: etree._Element, hole: int, top: str) -> etree._Element:
    """The ``GroutStage`` of the ``hole``-th activity whose interval starts at ``top``."""
    activity = root.findall(f"d:constructionActivity/d:{grt.ACTIVITY}", NS)[hole]
    for stage in activity.iterfind(f"d:groutStage/d:{grt.STAGE}", NS):
        if (
            stage.findtext("d:stageInterval/d:LinearExtent/gml:posList", namespaces=NS).split()[0]
            == top
        ):
            return stage
    raise AssertionError("no such stage")


def _hole_index(dataset: Dataset, name: str) -> int:
    return [r["location_id"] for r in _rows(dataset, "holes")].index(name)


def _special(dataset: Dataset, test: Callable[[Row], bool]) -> Row:
    return next(r for r in _rows(dataset, "stages") if test(r))


def _changed(
    dataset: Dataset, change: Callable[[etree._Element], None]
) -> dict[str, _facts.Outcome]:
    """What a valid file, changed by ``change``, fails."""
    root = _tree(grt.reference_xml(dataset))
    change(root)
    xml = _bytes(root)
    assert not _errors(xml), _errors(xml)[:3]
    return _failed(_outcomes(dataset, xml))


def _stopped(dataset: Dataset) -> tuple[Row, Row, Row]:
    """The stage whose pump stopped, and its readings either side of the stop."""
    stages = {(r["location_id"], r["stage_top"]): r for r in _rows(dataset, "stages")}
    for before, after in pairwise(_rows(dataset, "injection")):
        where = (before["location_id"], before["stage_top"])
        step = int(stages[where]["reading_interval"])
        same = where == (after["location_id"], after["stage_top"])
        if same and _minutes(after["time"]) - _minutes(before["time"]) > step:
            return stages[where], before, after
    raise AssertionError("no stopped pump")


# --- the catalogue ----------------------------------------------------------------------


def test_the_grouting_classes_are_in_the_catalogue() -> None:
    ids = [c.id for c in conformance.classes()]
    assert ids[-6:-2] == [EXPORT, IMPORT, "monitoring-export", "monitoring-import"]
    assert len(ids) == 22
    family = next(f for f in conformance.families() if f.id == "grouting")
    assert family.testable and family.scenario == grt.SCENARIO
    # The title is unchanged: a class's title is written into its evidence.
    assert family.title == "Grouting and soil mixing" and not family.earlier_titles
    assert {grt.ACTIVITY, grt.STAGE} <= set(family.elements)
    assert family.note is not None and "not graded yet" in family.note
    assert "Continuous grouting" in family.note
    assert conformance.class_info(EXPORT).title == "Grouting and soil mixing: export"
    assert sum(f.testable for f in conformance.families()) == 11


def test_the_classes_joined_the_current_suite() -> None:
    assert conformance.SUITE_VERSION == "1.0-beta.4"
    assert conformance.GRADED_SUITES == ("1.0-beta.2", "1.0-beta.3", "1.0-beta.4")
    assert _challenge_for(EXPORT).manifest["suite_version"] == "1.0-beta.4"


def test_the_log_columns_are_properties_the_dictionary_defines_for_a_stage() -> None:
    defined = defined_properties("codes/gr_inj_properties.xml", grt.STAGE)
    assert set(grt.CHANNELS) <= defined
    assert {"apparent_lugeon_value", "packer_pressure", "time"} <= defined


def _enumeration(schema: str, name: str) -> set[str]:
    path = resources.files("pydiggs.schemas").joinpath(f"diggs-schema-3.0.0/{schema}")
    root = etree.fromstring(path.read_bytes())
    xs = "http://www.w3.org/2001/XMLSchema"
    (simple,) = root.findall(f"{{{xs}}}simpleType[@name='{name}']")
    return {e.get("value", "") for e in simple.iter(f"{{{xs}}}enumeration")}


def test_the_words_are_the_names_diggs_3_0_0_gives() -> None:
    endings = _enumeration("core/Common.xsd", "TerminationCriteriaEnumType")
    assert {*grt._ENDINGS, grt.REFUSAL, grt.SURFACE} <= endings
    assert _enumeration("specialty/Grouting.xsd", "stageTypeEnnumType") == {
        "ascending",
        "descending",
    }
    kinds = _enumeration("specialty/Grouting.xsd", "GroutingTypesEnumType")
    assert {"Rock", "Permeation"} <= kinds


@pytest.mark.parametrize("unit", sorted(grt._SI))
def test_every_unit_is_converted_as_the_unit_dictionary_converts_it(unit: str) -> None:
    factor, si = grt._SI[unit]
    if not unit:
        return
    converter = UnitConverter()
    assert converter.base_unit(unit) == si
    assert converter.to_base(1.0, unit) == pytest.approx(factor, rel=1e-12)


# --- the dataset ------------------------------------------------------------------------


def test_every_dataset_has_its_traps() -> None:
    systems, zones = set(), set()
    for n in range(40):
        dataset = _dataset(f"t{n}")
        stages, holes = _rows(dataset, "stages"), _rows(dataset, "holes")
        names = [r["location_id"] for r in holes]
        assert 2 <= len(names) <= 3 and any(" " in name for name in names)
        refusal = [s for s in stages if s["terminated_by"] == grt.REFUSAL]
        assert len(refusal) == 1
        assert Decimal(refusal[0]["grout_take"]) == 0
        mine = [
            r
            for r in _rows(dataset, "injection")
            if (r["location_id"], r["stage_top"])
            == (refusal[0]["location_id"], refusal[0]["stage_top"])
        ]
        assert mine and all(Decimal(r["grout_flow"]) == 0 == Decimal(r["take"]) for r in mine)
        assert sum(not s["lugeon"] for s in stages) == 1
        assert sum(s["terminated_by"] == grt.SURFACE for s in stages) == 1
        stopped, _, _ = _stopped(dataset)
        assert stopped is not refusal[0] and stopped["terminated_by"] != grt.REFUSAL
        for hole in holes:
            own = [s for s in stages if s["location_id"] == hole["location_id"]]
            assert 3 <= len(own) <= 5
            assert hole["interval_top"] == own[0]["stage_top"]
            assert hole["interval_base"] == own[-1]["stage_base"]
            assert len({s["stage_type"] for s in own}) == 1
        systems.add(_metric(dataset))
        zones.add(_offset(dataset))
    assert systems == {True, False} and zones == {True, False}


def test_the_lugeon_value_is_never_on_the_injection_log() -> None:
    # DIGGS 3.0.0 types InjectionTimeSeries/waterLugeonValue so that "Lu" is not valid
    # there; the stage carries it.
    xml = grt.reference_xml(_dataset()).decode()
    assert 'uom="Lu"' in xml
    for series in re.findall(r"<InjectionTimeSeries .*?</InjectionTimeSeries>", xml, re.S):
        assert "Lu" not in series and "waterLugeonValue" not in series


def test_the_key_comes_from_the_tables_alone() -> None:
    dataset = _dataset()
    key = grt.facts(dataset)
    stages, injection = _rows(dataset, "stages"), _rows(dataset, "injection")
    holes = _rows(dataset, "holes")
    stage, before, after = _stopped(dataset)
    step = int(stage["reading_interval"])
    gap = (_minutes(after["time"]) - _minutes(before["time"])) // step - 1
    texts = [f for f in key if f.kind == "text"]
    assert len(texts) == len(holes) + 2 * len(stages)
    absent = [f for f in key if f.kind == "absent"]
    assert len(absent) == 1 + 3 * gap
    dry = _special(dataset, lambda r: not r["lugeon"])
    assert any(f.key == "@waterLugeonValue" and dry["stage_top"] in f.id for f in absent)
    zero = next(
        f for f in key if f.key == "@totalGroutTake" and f.kind == "value" and f.value == 0.0
    )
    assert "grout_take 0" in zero.shown
    readings = [f for f in key if f.procedure == grt.SERIES and f.kind == "value"]
    assert len(readings) == 3 * len(injection)
    assert len({f.id for f in key}) == len(key)


# --- the reference file -----------------------------------------------------------------


@settings(max_examples=12, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=SEEDS)
def test_the_reference_of_any_seed_is_valid_and_holds_every_fact(seed: str) -> None:
    dataset = _dataset(seed)
    xml = grt.reference_xml(dataset)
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
    assert grt.reference_xml(_dataset()) == grt.reference_xml(_dataset())
    assert grt.reference_xml(_dataset()) != grt.reference_xml(_dataset("other"))


@pytest.mark.parametrize("metric", [True, False])
def test_the_reference_carries_the_values_in_the_tables_units(metric: bool) -> None:
    dataset = _dataset(_seed_where(lambda d: _metric(d) == metric))
    xml = grt.reference_xml(dataset).decode()
    pressure, volume, flow = ("bar", "L", "L/min") if metric else ("psi", "gal[US]", "gal[US]/min")
    stage = _rows(dataset, "stages")[0]
    assert f'<maxInjectionPressure uom="{pressure}" type="gauge">{stage["max_pressure"]}<' in xml
    assert f'<totalGroutTake uom="{volume}">{stage["grout_take"]}<' in xml
    assert f"<uom>{flow}</uom>" in xml and "galUS" not in xml
    hole = _rows(dataset, "holes")[0]
    assert f'<totalGroutVolumeAtFeature uom="{volume}">{hole["total_grout_volume"]}<' in xml
    assert f"<timePosition>{stage['start_time']}</" in xml.replace("gml:", "")


def test_the_reference_file_is_shaped_as_diggs_3_0_0_shapes_stage_grouting() -> None:
    dataset = _dataset()
    root = _tree(grt.reference_xml(dataset))
    activities = root.findall(f"d:constructionActivity/d:{grt.ACTIVITY}", NS)
    holes = _rows(dataset, "holes")
    assert len(activities) == len(holes) == len(root.findall("d:samplingFeature/d:Borehole", NS))
    for activity, hole in zip(activities, holes, strict=True):
        assert len(activity.findall("d:samplingFeatureRef", NS)) == 1
        assert activity.findtext("d:groutingType", namespaces=NS) == hole["grouting_type"]
        stages = activity.findall(f"d:groutStage/d:{grt.STAGE}", NS)
        own = [s for s in _rows(dataset, "stages") if s["location_id"] == hole["location_id"]]
        assert len(stages) == len(own)
        for element, row in zip(stages, own, strict=True):
            assert (
                element.find(f"d:injectionTimeSeries/d:{grt.SERIES}/d:timeDomain", NS) is not None
            )
            assert (element.find("d:waterLugeonValue", NS) is None) == (not row["lugeon"])
            assert (
                element.findtext("d:injectionTerminatedBy", namespaces=NS) == row["terminated_by"]
            )


@pytest.mark.parametrize("defect", _facts.DEFECTS)
def test_every_defect_of_the_suite_can_be_planted_and_is_reported(defect: str) -> None:
    xml = grt.reference_xml(_dataset())
    rule = DEFECT_RULES[defect]
    planted = pydiggs.validate_bytes(_challenge._defective(xml, defect))
    assert any(f.rule_id.startswith(rule) for f in planted.findings)
    assert not any(f.rule_id.startswith(rule) for f in pydiggs.validate_bytes(xml).findings)


# --- grading an export: the traps -------------------------------------------------------


def test_a_take_of_zero_is_a_value_that_must_be_there() -> None:
    dataset = _dataset()
    refusal = _special(dataset, lambda r: r["terminated_by"] == grt.REFUSAL)
    hole = _hole_index(dataset, refusal["location_id"])

    def drop(root: etree._Element) -> None:
        stage = _stage_element(root, hole, refusal["stage_top"])
        taken = stage.find("d:totalGroutTake", NS)
        assert taken is not None and Decimal(taken.text or "") == 0
        stage.remove(taken)

    failed = _changed(dataset, drop)
    assert [(o.id.rsplit("/", 1)[1], o.check) for o in failed.values()] == [
        ("grout_take", "conformance.fact-missing")
    ]


def test_a_lugeon_value_where_no_water_test_was_made_is_invented() -> None:
    dataset = _dataset()
    dry = _special(dataset, lambda r: not r["lugeon"])
    hole = _hole_index(dataset, dry["location_id"])

    def invent(root: etree._Element) -> None:
        stage = _stage_element(root, hole, dry["stage_top"])
        lugeon = etree.SubElement(stage, _q("waterLugeonValue"), uom="Lu")
        lugeon.text = "0"

    failed = _changed(dataset, invent)
    assert [o.check for o in failed.values()] == ["conformance.value-invented"]
    assert "no lugeon" in next(iter(failed.values())).shown


def test_a_reading_while_the_pump_was_stopped_is_invented() -> None:
    dataset = _dataset()
    stage, before, _after = _stopped(dataset)
    hole = _hole_index(dataset, stage["location_id"])
    when = _stamp(
        _minutes(before["time"]) + int(stage["reading_interval"]), _zone_of(before["time"])
    )

    def fill(root: etree._Element) -> None:
        element = _stage_element(root, hole, stage["stage_top"])
        times = element.find(".//d:timePositionList", NS)
        values = element.find(".//d:dataValues", NS)
        assert times is not None and values is not None
        stamps, rows = (times.text or "").split(), (values.text or "").split()
        at = stamps.index(before["time"]) + 1
        times.text = " ".join([*stamps[:at], when, *stamps[at:]])
        values.text = " ".join([*rows[:at], rows[at - 1], *rows[at:]])

    failed = _changed(dataset, fill)
    assert {o.check for o in failed.values()} == {"conformance.value-invented"}
    assert {o.id for o in failed.values()} == {
        f"grouting/{stage['location_id']}/{when}/{column}" for column in grt.CHANNELS
    }


def test_the_same_instants_written_in_utc_are_found() -> None:
    dataset = _dataset(_seed_where(_offset))
    xml = grt.reference_xml(dataset).decode()
    assert "Z<" not in xml
    utc = TIME.sub(lambda m: _utc(m.group(0)), xml).encode()
    assert not _errors(utc)
    assert not _failed(_outcomes(dataset, utc))


def test_times_with_no_offset_name_no_instant() -> None:
    dataset = _dataset()
    xml = grt.reference_xml(dataset).decode()
    local = TIME.sub(lambda m: m.group(0)[:19], xml).encode()
    assert not _errors(local)
    failed = _failed(_outcomes(dataset, local))
    keys = {f.id: f.key for f in grt.facts(dataset)}
    missing = {keys[i] for i, o in failed.items() if o.check == "conformance.fact-missing"}
    assert missing == {*grt.CHANNELS, "@startTimeFilling", "@endTime"}


@pytest.mark.parametrize(
    ("source", "written", "factor"), [("bar", "kPa", 100), ("psi", "kPa", 6.894757293168361)]
)
def test_a_pressure_in_another_declared_unit_is_found(
    source: str, written: str, factor: float
) -> None:
    dataset = _dataset(_seed_where(lambda d: _metric(d) == (source == "bar")))

    def convert(root: etree._Element) -> None:
        for element in root.iter(_q("maxInjectionPressure"), _q("minInjectionPressure")):
            assert element.get("uom") == source
            element.set("uom", written)
            element.text = f"{float(element.text or '') * factor:.4f}"

    assert not _changed(dataset, convert)


def test_a_volume_in_cubic_metres_is_found() -> None:
    dataset = _dataset(_seed_where(lambda d: not _metric(d)))

    def convert(root: etree._Element) -> None:
        for element in root.iter(_q("totalGroutTake"), _q("totalGroutVolumeAtFeature")):
            element.set("uom", "m3")
            element.text = f"{float(element.text or '') * 0.003785411784:.9f}"

    assert not _changed(dataset, convert)


def test_a_unit_mislabelled_fails() -> None:
    dataset = _dataset(_seed_where(_metric))

    def relabel(root: etree._Element) -> None:
        element = next(root.iter(_q("maxInjectionPressure")))
        element.set("uom", "psi")

    failed = _changed(dataset, relabel)
    assert [o.check for o in failed.values()] == ["conformance.value-differs"]


def test_a_log_unit_of_the_wrong_kind_is_not_read_as_right() -> None:
    dataset = _dataset(_seed_where(_metric))
    root = _tree(grt.reference_xml(dataset))
    flow = next(uom for uom in root.iter(_q("uom")) if uom.text == "L/min")
    flow.text = "L"  # a volume, where the dictionary asks for a volume per time
    xml = _bytes(root)
    assert any(e.startswith("dictionary.") for e in _errors(xml))
    failed = _failed(_outcomes(dataset, xml))
    assert failed and {o.check for o in failed.values()} == {"conformance.value-differs"}
    assert all(i.endswith("/grout_flow") for i in failed)


@pytest.mark.parametrize(
    ("element", "written"),
    [
        ("stageType", "Descending"),
        ("injectionTerminatedBy", "cross communication"),
        ("groutingType", "Compaction"),
    ],
)
def test_a_word_changed_differs(element: str, written: str) -> None:
    dataset = _dataset()
    root = _tree(grt.reference_xml(dataset))
    first = next(root.iter(_q(element)))
    was = first.text
    first.text = written if written != was else "Jet"
    xml = _bytes(root)
    failed = _failed(_outcomes(dataset, xml))
    assert [(o.check, o.expected, o.got) for o in failed.values()] == [
        ("conformance.value-differs", was, first.text)
    ]
    # Letter case is part of the name: "Descending" is not valid DIGGS either.
    if written == "Descending":
        assert _errors(xml)
    else:
        assert not _errors(xml)


def test_a_word_left_out_is_missing() -> None:
    dataset = _dataset()

    def drop(root: etree._Element) -> None:
        element = next(root.iter(_q("injectionTerminatedBy")))
        parent = element.getparent()
        assert parent is not None
        parent.remove(element)

    failed = _changed(dataset, drop)
    assert [(o.id.rsplit("/", 1)[1], o.check) for o in failed.values()] == [
        ("terminated_by", "conformance.fact-missing")
    ]


def test_a_stage_at_another_top_is_missing_there() -> None:
    dataset = _dataset()
    stage = _rows(dataset, "stages")[0]

    def move(root: etree._Element) -> None:
        element = _stage_element(root, 0, stage["stage_top"])
        pos = element.find("d:stageInterval/d:LinearExtent/gml:posList", NS)
        assert pos is not None
        pos.text = f"{Decimal(stage['stage_top']) + 1} {stage['stage_base']}"

    failed = _changed(dataset, move)
    assert {o.check for o in failed.values()} == {"conformance.fact-missing"}
    assert len(failed) == 9  # every value and word of the stage; its log is by time


def test_a_renamed_hole_is_missing() -> None:
    dataset = _dataset()
    name = _rows(dataset, "holes")[1]["location_id"]

    def rename(root: etree._Element) -> None:
        for element in root.iter(f"{{{GML}}}name"):
            if element.text == name:
                element.text = name.replace(" ", "")

    failed = _changed(dataset, rename)
    assert f"core/{name}" in failed
    assert all(name in o.shown for o in failed.values())


def test_a_reading_is_found_by_its_hole_and_time_not_by_its_stage() -> None:
    # A known limit, documented: the stage that holds a reading is not looked at.
    dataset = _dataset()
    root = _tree(grt.reference_xml(dataset))
    activity = root.find(f"d:constructionActivity/d:{grt.ACTIVITY}", NS)
    assert activity is not None
    first, second = activity.findall(f"d:groutStage/d:{grt.STAGE}", NS)[:2]
    one, two = first.find("d:injectionTimeSeries", NS), second.find("d:injectionTimeSeries", NS)
    assert one is not None and two is not None
    first.replace(one, two)
    second.insert(list(second).index(second.find("d:injectionTerminatedBy", NS)) + 1, one)
    xml = _bytes(root)
    assert not _errors(xml)
    assert not _failed(_outcomes(dataset, xml))


def _with_others(model: Model, change: Callable[[ExtraNode], ExtraNode | None]) -> Model:
    other = model.others[0]
    extra = tuple(n for n in (change(node) for node in other.extra) if n is not None)
    return dataclasses.replace(
        model, others=(dataclasses.replace(other, extra=extra), *model.others[1:])
    )


def test_a_stage_that_cannot_be_placed_is_not_read() -> None:
    dataset = _dataset()
    model = pydiggs.read_bytes(grt.reference_xml(dataset))

    def unplace(node: ExtraNode) -> ExtraNode:
        if node.qname != "groutStage":
            return node
        (stage,) = node.children
        kept = tuple(c for c in stage.children if c.qname != "stageInterval")
        return dataclasses.replace(node, children=(dataclasses.replace(stage, children=kept),))

    seen = grt.observe(_with_others(model, unplace))
    hole = model.features[0].key
    assert not any(where[1] == grt.STAGE and where[0] == hole for where in seen.texts)
    assert not any(where[1] == grt.STAGE and where[0] == hole for where in seen.readings)
    assert any(where[1] == grt.SERIES for where in seen.readings)


def test_garbage_in_a_stage_is_left_out() -> None:
    dataset = _dataset()
    stage = _rows(dataset, "stages")[0]
    root = _tree(grt.reference_xml(dataset))
    element = _stage_element(root, 0, stage["stage_top"])
    taken = element.find("d:totalGroutTake", NS)
    assert taken is not None
    taken.text = "nan"  # not valid DIGGS: the reader is fed it anyway
    seen = grt.observe(pydiggs.read_bytes(_bytes(root)))
    assert all(math.isfinite(v) for found in seen.readings.values() for _, v, _ in found)
    failed = _failed({f.id: _facts.match(f, seen) for f in grt.facts(dataset)})
    assert list(failed) == [f"grouting/{stage['location_id']}/{stage['stage_top']}/grout_take"]
    pos = element.find("d:stageInterval/d:LinearExtent/gml:posList", NS)
    assert pos is not None
    pos.text = f"{stage['stage_top']} {stage['stage_base']} 1"  # three positions place nothing
    seen = grt.observe(pydiggs.read_bytes(_bytes(root)))
    failed = _failed({f.id: _facts.match(f, seen) for f in grt.facts(dataset)})
    assert len(failed) == 9 and all(stage["stage_top"] in i for i in failed)


def test_an_activity_that_names_no_single_hole_is_not_read() -> None:
    dataset = _dataset()
    xml = grt.reference_xml(dataset)
    model = pydiggs.read_bytes(xml)
    activity = model.others[0].key
    links = tuple(
        link
        for link in model.links
        if not (link.source == activity and link.relation == "samplingFeature")
    )
    seen = grt.observe(dataclasses.replace(model, links=links))
    assert not any(
        where[1] in (grt.STAGE, grt.SERIES) and where[0] == "hole-1" for where in seen.readings
    )
    assert any(where[1] == grt.STAGE for where in seen.readings)  # the other holes


def test_observing_is_bounded_by_the_node_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    dataset = _dataset()
    model = pydiggs.read_bytes(grt.reference_xml(dataset))
    monkeypatch.setattr(grt, "_MAX_NODES", 5)
    seen = grt.observe(model)
    stage_values = [k for k in seen.readings if k[1] == grt.STAGE]
    assert stage_values  # the first stage, at least in part
    outcomes = {f.id: _facts.match(f, seen) for f in grt.facts(dataset)}
    assert any(o.status == "missing" for o in outcomes.values())


def test_a_deep_tree_is_not_descended_and_a_wide_one_is_cut_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = pydiggs.read_bytes(grt.reference_xml(_dataset()))
    hole = model.features[0].key
    real = next(n for n in model.others[0].extra if n.qname == "groutStage").children[0]
    # A real stage 100,000 levels down: a stage is the child of an activity's groutStage,
    # so it is not looked for there, and nothing recurses on the way.
    deep = real
    for _ in range(100_000):
        deep = ExtraNode(qname="groutStage", ns=DIGGS, children=(deep,))
    buried = _with_others(model, lambda node: deep if node.qname == "groutStage" else node)
    seen = grt.observe(buried)
    assert not any(where[:2] == (hole, grt.STAGE) for where in (*seen.readings, *seen.texts))
    assert any(where[:2] == (hole, grt.SERIES) for where in seen.readings)
    # More nodes than the budget: the stages past it are not read, and nothing fails.
    monkeypatch.setattr(grt, "_MAX_NODES", 50)
    wide = dataclasses.replace(
        model.others[0],
        extra=tuple(ExtraNode(qname="x", ns=DIGGS) for _ in range(60)) + model.others[0].extra,
    )
    seen = grt.observe(dataclasses.replace(model, others=(wide, *model.others[1:])))
    assert not any(where[:2] == (hole, grt.STAGE) for where in seen.readings)
    assert not any(
        where[:2] == (hole, grt.ACTIVITY) and "Interval" in where[2] for where in seen.readings
    )


def _repeated(model: Model, times: int) -> Model:
    """``model`` with the first hole's stages held ``times`` times over."""
    other = model.others[0]
    return dataclasses.replace(
        model, others=(dataclasses.replace(other, extra=other.extra * times), *model.others[1:])
    )


@pytest.mark.scaling
def test_observing_and_accepting_are_linear_in_the_stages(monkeypatch: pytest.MonkeyPatch) -> None:
    model = pydiggs.read_bytes(grt.reference_xml(_dataset()))
    spent, granted = [0], [0]
    original = grt._Budget.spend

    def counting(self: grt._Budget) -> bool:
        spent[0] += 1
        allowed = original(self)
        granted[0] += allowed
        return allowed

    monkeypatch.setattr(grt._Budget, "spend", counting)
    family = next(f for f in conformance.families() if f.id == "grouting")
    checks = _registry.acceptance(family).checks
    work: dict[str, list[int]] = {"observe": [], **{r.id: [] for r, _ in checks}}
    for times in (200, 400):
        grown = _repeated(model, times)
        stages = sum(n.qname == "groutStage" for n in grown.others[0].extra)
        spent[0] = 0
        seen = grt.observe(grown)
        work["observe"].append(spent[0])
        hole = model.features[0].key
        assert len(seen.readings[(hole, grt.STAGE, "@stageBase")]) == stages
        for requirement, check in checks:
            spent[0] = 0
            found = check(grown)
            assert found.failed == 0
            work[requirement.id].append(spent[0])
    for what, (small, large) in work.items():
        # Every node and cell looked at is charged once or twice: twice the stages is
        # twice the work, with nothing that grows faster.
        if what == "accept.located":  # read from the model's links: no node is walked
            assert (small, large) == (0, 0)
            continue
        assert small > 0 and large <= 2.05 * small, (what, small, large)
    # One budget per check: past the limit nothing more is looked at. A stage already
    # found is still asked once or twice and refused, so the attempts stay linear too.
    monkeypatch.setattr(_requirements._piles, "_MAX_NODES", 500)
    for requirement, check in checks:
        spent[0] = granted[0] = 0
        check(_repeated(model, 400))
        assert granted[0] <= 500 and spent[0] <= 4 * 500, requirement.id


def test_a_wrong_export_fails_the_class_with_its_checks() -> None:
    challenge = _challenge_for(EXPORT)
    root = _tree(challenge.reference())
    stage = next(root.iter(_q("stageType")))
    stage.text = "ascending" if stage.text == "descending" else "descending"
    result = conformance.grade(challenge, _bytes(root))
    assert not result.passed
    assert result.stage("validation").status == "pass" and result.stage("core").status == "pass"
    (item,) = result.stage("fidelity").items
    assert item.check == "conformance.value-differs" and item.got == stage.text


# --- the export challenge ---------------------------------------------------------------


def test_an_export_challenge_is_plain_tables(tmp_path: Path) -> None:
    challenge = _challenge_for(EXPORT)
    folder = challenge.write(tmp_path / "challenge")
    names = {p.name for p in folder.iterdir()}
    assert {
        "project.csv",
        "locations.csv",
        "holes.csv",
        "stages.csv",
        "injection.csv",
        "columns.csv",
        "README.md",
    } <= names
    assert "datapackage.json" not in names
    with (folder / "stages.csv").open(newline="", encoding="utf-8") as handle:
        written = [row["terminated_by"] for row in csv.DictReader(handle)]
    # A name with a comma ("pressure limit, measured at gauge") is one cell.
    assert written == [r["terminated_by"] for r in _rows(challenge.dataset(), "stages")]
    readme = (folder / "README.md").read_text("utf-8")
    assert "`GroutStage`" in readme and "no Lugeon value" in readme and "instant" in readme


#: SHA-256 of the README of seed ``demo`` under suite 1.0-beta.4, as pyDIGGS 1.21.0 wrote it.
READMES_OF_1_21_0 = {
    "deep-foundations-export": "6de1117c49fa4c996d70a1687edee970b3cb0c38543f470315fa8280f65c2604",
    "pressuremeter-export": "b89b5163f519ca271adffd6db76d130d2cb23d443731baede19ad6d81ed87535",
    "monitoring-import": "e49e94666c7bca0eb115f9398ef23d22c2c8af5cbff1c21b1398084bb1495481",
}


@pytest.mark.parametrize("class_id", sorted(READMES_OF_1_21_0))
def test_the_readme_of_another_class_is_as_it_was(
    class_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The pile challenge is plain tables too, on the path the grouting notes were added to.
    readme = _challenge_for(class_id).files["README.md"]
    assert conformance.SUITE_VERSION == "1.0-beta.4"
    assert hashlib.sha256(readme).hexdigest() == READMES_OF_1_21_0[class_id]
    without = {k: v for k, v in _challenge._GRADED_TOO.items() if k != grt.SCENARIO}
    monkeypatch.setattr(_challenge, "_GRADED_TOO", without)
    assert _challenge_for(class_id).files["README.md"] == readme
    assert _challenge_for(EXPORT).files["README.md"] != _challenge_for(class_id).files["README.md"]


def test_the_challenge_names_the_element_of_every_value() -> None:
    # Found in review: nothing said a stage's start is its startTimeFilling, so a file
    # with startTimePressurizing lost the start of every stage without being told why.
    challenge = _challenge_for(EXPORT)
    readme = challenge.files["README.md"].decode()
    columns = {
        (row["file"], row["column"]): row["meaning"]
        for row in csv.DictReader(io.StringIO(challenge.files["columns.csv"].decode(), newline=""))
    }
    named = {
        ("holes.csv", "grouting_type"): "groutingType",
        ("holes.csv", "interval_top"): "groutingInterval",
        ("holes.csv", "interval_base"): "groutingInterval",
        ("holes.csv", "total_grout_volume"): "totalGroutVolumeAtFeature",
        ("stages.csv", "stage_top"): "stageInterval",
        ("stages.csv", "stage_base"): "stageInterval",
        ("stages.csv", "stage_type"): "stageType",
        ("stages.csv", "max_pressure"): "maxInjectionPressure",
        ("stages.csv", "min_pressure"): "minInjectionPressure",
        ("stages.csv", "start_time"): "startTimeFilling",
        ("stages.csv", "end_time"): "endTime",
        ("stages.csv", "terminated_by"): "injectionTerminatedBy",
        ("stages.csv", "grout_take"): "totalGroutTake",
        ("stages.csv", "lugeon"): "waterLugeonValue",
    }
    for where, element in named.items():
        assert element in columns[where], where
        assert f"`{element}`" in readme, element
    assert "`startTimePressurizing`" in readme
    # The elements named are the ones the key is looked up under.
    keys = {f.key for f in grt.facts(challenge.dataset()) if f.key.startswith("@")}
    read_as = {"@" + e for e in named.values()} - {"@groutingInterval", "@stageInterval"}
    assert read_as <= keys
    for column in grt.CHANNELS:
        assert f"`{column}`" in readme


def test_a_start_written_as_another_element_is_missing() -> None:
    dataset = _dataset()

    def rename(root: etree._Element) -> None:
        for element in root.iter(_q("startTimeFilling")):
            element.tag = _q("startTimePressurizing")

    failed = _changed(dataset, rename)
    assert len(failed) == len(_rows(dataset, "stages"))
    assert all(i.endswith("/start_time") for i in failed)


def test_white_space_around_a_word_is_not_part_of_it() -> None:
    # Not valid DIGGS (an enumeration is compared as written), but what an XML tool may
    # hand over; the words are what is graded, and their letter case is part of them.
    dataset = _dataset()
    root = _tree(grt.reference_xml(dataset))
    for local in ("stageType", "injectionTerminatedBy"):
        element = next(root.iter(_q(local)))
        element.text = f"\n      {element.text}  "
    assert not _failed(_outcomes(dataset, _bytes(root)))
    inner = next(root.iter(_q("injectionTerminatedBy")))
    inner.text = (inner.text or "").strip().replace(" ", "  ", 1)
    assert [o.check for o in _failed(_outcomes(dataset, _bytes(root))).values()] == [
        "conformance.value-differs"
    ]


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


def test_the_questions_are_answered_by_the_tables() -> None:
    for seed in ("demo", "s1", "s2", "s3"):
        dataset = _dataset(seed)
        asked = {q.id: q for q in grt.questions(dataset, seed)}
        assert list(asked) == [
            "core.project-name",
            "core.locations",
            "core.total-depth",
            "values.stages",
            "values.stage-type",
            "values.take",
            "values.max-pressure",
            "values.lugeon",
            "values.terminated-by",
            "values.refusal-take",
            "values.no-water-test",
            "values.flow",
            "values.hole-volume",
            "values.resumed",
            "robustness.defect",
        ]
        stages = _rows(dataset, "stages")
        assert float(asked["values.refusal-take"].expected) == 0
        dry = _special(dataset, lambda r: not r["lugeon"])
        assert Decimal(asked["values.no-water-test"].expected) == Decimal(dry["stage_top"])
        assert asked["values.stage-type"].kind == "text"
        assert asked["values.stage-type"].expected in {"ascending", "descending"}
        ended = asked["values.terminated-by"]
        assert ended.kind == "text" and ended.expected in {s["terminated_by"] for s in stages}
        assert ended.expected != grt.REFUSAL
        assert "(UTC)" in asked["values.flow"].text and "Z" in asked["values.flow"].text
        metric = _metric(dataset)
        assert asked["values.max-pressure"].unit == ("psi" if metric else "bar")
        assert asked["values.take"].unit == ("gal[US]" if metric else "L")
        assert asked["values.flow"].unit == ("gal[US]/min" if metric else "L/min")
        assert asked["values.lugeon"].unit == "Lu"
        _stage, _before, after = _stopped(dataset)
        assert Decimal(asked["values.resumed"].expected) == Decimal(after["grout_pressure"])
        assert asked["robustness.defect"].expected in _facts.DEFECTS


def test_a_question_asks_for_a_source_value_in_the_other_unit() -> None:
    dataset = _dataset(_seed_where(_metric))
    asked = {q.id: q for q in grt.questions(dataset, "demo")}
    question = asked["values.take"]
    row = next(
        r
        for r in _rows(dataset, "stages")
        if f"from {r['stage_top']} to {r['stage_base']} m in {r['location_id']}?" in question.text
    )
    assert float(question.expected) == pytest.approx(float(row["grout_take"]) / 3.785411784)
    assert question.tol >= abs(float(question.expected)) * 0.00499  # 0.5 %, as written


def test_a_word_is_answered_in_any_letter_case() -> None:
    challenge = _challenge_for(IMPORT)
    answers = _right_answers(challenge)
    answers["values.stage-type"] = answers["values.stage-type"].upper()
    answers["values.terminated-by"] = f"  {answers['values.terminated-by']}  "
    assert conformance.grade(challenge, json.dumps(answers).encode()).passed


@pytest.mark.parametrize(
    "question",
    [
        "values.stages",
        "values.stage-type",
        "values.terminated-by",
        "values.refusal-take",
        "values.flow",
    ],
)
def test_a_wrong_import_answer_is_named(question: str) -> None:
    challenge = _challenge_for(IMPORT)
    answers = _right_answers(challenge) | {question: "123456"}
    result = conformance.grade(challenge, json.dumps(answers).encode())
    assert not result.passed
    assert [i.id for i in result.stage("values").items] == [question]


# --- the shared text fact ---------------------------------------------------------------


def _text_fact(text: str = "descending", depth: float = 3.0) -> _facts.Fact:
    return _facts.Fact(
        "t",
        "fidelity",
        "text",
        "stage type",
        feature="H 1",
        procedure="P",
        key="@k",
        depth=depth,
        depth_tol=0.005,
        text=text,
    )


def _seen(*texts: tuple[float, str]) -> _facts.Observed:
    return _facts.Observed(
        frozenset(), {"H 1": ["h"]}, {}, {}, texts={("h", "P", "@k"): list(texts)}
    )


def test_a_text_fact_is_found_where_the_file_gives_the_same_words() -> None:
    outcome = _facts.match(_text_fact(), _seen((3.004, "descending")))
    assert (outcome.status, outcome.check, outcome.expected) == ("found", None, None)


def test_a_text_fact_elsewhere_or_nowhere_is_missing() -> None:
    for seen in (_seen(), _seen((3.1, "descending"))):
        outcome = _facts.match(_text_fact(), seen)
        assert (outcome.status, outcome.check) == ("missing", "conformance.fact-missing")


def test_every_text_at_the_place_must_agree() -> None:
    outcome = _facts.match(_text_fact(), _seen((3.0, "descending"), (3.0, "ascending")))
    assert (outcome.status, outcome.check) == ("differs", "conformance.value-differs")
    assert (outcome.expected, outcome.got) == ("descending", "ascending")


def test_a_text_fact_compares_letter_case_and_inner_spaces() -> None:
    for written in ("Descending", "de scending"):
        assert _facts.match(_text_fact(), _seen((3.0, written))).status == "differs"


def test_no_other_kind_looks_at_texts() -> None:
    # The kinds every other class uses read numbers only: words in the file change nothing.
    value = dataclasses.replace(_text_fact(), kind="value", value=1.0)
    seen = _seen((3.0, "descending"))
    assert _facts.match(value, seen).status == "missing"
    observed = _facts.Observed(frozenset(), {}, {}, {})
    assert observed.texts == {} and observed.parents == {}


# --- acceptance -------------------------------------------------------------------------


def _statuses(result: conformance.Acceptance) -> dict[str, str]:
    return {o.requirement.id: o.status for o in result.outcomes}


def test_the_family_has_its_own_requirements() -> None:
    found = conformance.requirements("grouting")
    assert [r.id for r in found] == [
        "accept.diggs-3",
        "accept.valid",
        "accept.present",
        "accept.located",
        "accept.result",
        "accept.position",
    ]
    present = next(r for r in found if r.id == "accept.present")
    assert grt.ACTIVITY in present.text and grt.STAGE in present.text
    result = next(r for r in found if r.id == "accept.result")
    assert "gr_inj_properties.xml" in result.source


def test_the_reference_file_is_accepted_as_a_grouting_delivery() -> None:
    result = conformance.accept(_challenge_for(EXPORT).reference(), "grouting")
    assert result.accepted
    assert set(_statuses(result).values()) == {"pass"}


def test_a_file_of_another_family_is_not_a_grouting_delivery() -> None:
    piles = _challenge_for("deep-foundations-export").reference()
    statuses = _statuses(conformance.accept(piles, "grouting"))
    assert statuses["accept.valid"] == "pass" and statuses["accept.present"] == "fail"
    grouting = _challenge_for(EXPORT).reference()
    assert _statuses(conformance.accept(grouting, "deep-foundations"))["accept.present"] == "fail"


@pytest.mark.parametrize("with_log", [True, False])
def test_a_stage_with_no_interval_fails_its_position_only(with_log: bool) -> None:
    # Found in review: without its log, such a stage was also said to report no value,
    # though it states its take, pressures and Lugeon value.
    root = _tree(_challenge_for(EXPORT).reference())
    stage = next(
        s for s in root.iter(_q(grt.STAGE)) if s.find("d:waterLugeonValue", NS) is not None
    )
    for local in ("stageInterval", *(() if with_log else ("injectionTimeSeries",))):
        element = stage.find(f"d:{local}", NS)
        assert element is not None
        stage.remove(element)
    xml = _bytes(root)
    assert not _errors(xml)
    result = conformance.accept(xml, "grouting")
    statuses = _statuses(result)
    assert statuses.pop("accept.position") == "fail"
    assert set(statuses.values()) == {"pass"}
    position = next(o for o in result.outcomes if o.requirement.id == "accept.position")
    assert position.failed == 1


def test_a_stage_that_reports_only_null_marks_reports_nothing() -> None:
    root = _tree(_challenge_for(EXPORT).reference())
    stage = next(root.iter(_q(grt.STAGE)))
    for local in grt.MEASURES:
        for element in stage.findall(f"d:{local}", NS):
            stage.remove(element)
    result = stage.find(".//d:ResultSet", NS)
    assert result is not None
    for declared in result.iter(_q("Property")):
        etree.SubElement(declared, _q("nullValue")).text = "-999"
    values = result.find("d:dataValues", NS)
    assert values is not None
    values.text = " ".join("-999,-999,-999" for _ in (values.text or "").split())
    xml = _bytes(root)
    assert not _errors(xml)
    statuses = _statuses(conformance.accept(xml, "grouting"))
    assert statuses["accept.present"] == "pass" and statuses["accept.result"] == "fail"


def test_docstring_examples_run() -> None:
    from pydiggs.conformance import _requirements

    for module in (grt, _facts, _requirements):
        failed, attempted = doctest.testmod(module, optionflags=doctest.ELLIPSIS)
        assert failed == 0 and attempted


# --- acceptance: whose linear referencing system a stage is along ------------------------

XLINK = "http://www.w3.org/1999/xlink"


def _holes_and_first_interval(root: etree._Element) -> tuple[list[etree._Element], etree._Element]:
    """The boreholes of a reference file, and the interval of its first stage (in the first)."""
    holes = root.findall("d:samplingFeature/d:Borehole", NS)
    interval = root.find(f".//d:{grt.STAGE}/d:stageInterval/d:LinearExtent", NS)
    assert len(holes) >= 2 and interval is not None  # two holes to mix up
    assert interval.get("srsName") == f"#{holes[0].get(f'{{{GML}}}id')}-lrs"
    return holes, interval


def test_a_stage_along_another_holes_system_fails_its_position() -> None:
    # The holes of a challenge share a unit, so the stage reads as the same depths: only
    # whose system it is tells them apart.
    challenge = _challenge_for(EXPORT)
    root = _tree(challenge.reference())
    holes, interval = _holes_and_first_interval(root)
    own, other = (hole.findtext("gml:name", namespaces=NS) for hole in holes[:2])
    interval.set("srsName", f"#{holes[1].get(f'{{{GML}}}id')}-lrs")
    xml = _bytes(root)
    assert not _errors(xml)
    result = conformance.accept(xml, "grouting")
    statuses = _statuses(result)
    assert statuses.pop("accept.position") == "fail"
    assert set(statuses.values()) == {"pass"}
    position = next(o for o in result.outcomes if o.requirement.id == "accept.position")
    assert position.failed == 1
    assert position.items == (
        (
            f"{own} grouting",
            f"a {grt.STAGE} whose stageInterval is along the linear referencing system of"
            f" another feature, {other}, not that of {own}, the hole the {grt.ACTIVITY} names",
        ),
    )
    # Grading does not ask whose system it is: that is part of the suite version.
    assert conformance.grade(challenge, xml).to_dict()["verdict"] == "pass"


def test_a_system_named_on_the_coordinates_comes_before_the_extents() -> None:
    # gml:posList may name its own system, and that one is the coordinates' system
    # whatever the extent around it says. The extent stays on the hole's own system here.
    root = _tree(_challenge_for(EXPORT).reference())
    holes, interval = _holes_and_first_interval(root)
    pos_list = interval.find("gml:posList", NS)
    assert pos_list is not None
    pos_list.set("srsName", f"#{holes[1].get(f'{{{GML}}}id')}-lrs")
    pos_list.set("srsDimension", "1")
    xml = _bytes(root)
    assert not _errors(xml)
    result = conformance.accept(xml, "grouting")
    statuses = _statuses(result)
    assert statuses.pop("accept.position") == "fail"
    assert set(statuses.values()) == {"pass"}
    position = next(o for o in result.outcomes if o.requirement.id == "accept.position")
    assert position.failed == 1
    assert "linear referencing system of another feature" in position.items[0][1]


def test_a_stage_along_the_system_of_the_feature_its_hole_sits_in_passes() -> None:
    root = _tree(_challenge_for(EXPORT).reference())
    holes, interval = _holes_and_first_interval(root)
    ref = etree.Element(_q("samplingFeatureRef"))
    ref.set(f"{{{XLINK}}}href", f"#{holes[1].get(f'{{{GML}}}id')}")
    systems = holes[0].find("d:linearReferencing", NS)
    assert systems is not None
    systems.addnext(ref)
    interval.set("srsName", f"#{holes[1].get(f'{{{GML}}}id')}-lrs")
    xml = _bytes(root)
    model = pydiggs.read_bytes(xml)
    assert model.features[0].parent == model.features[1].key
    result = conformance.accept(xml, "grouting")
    assert _statuses(result)["accept.position"] == "pass"


def test_a_stage_along_a_system_no_feature_owns_passes() -> None:
    # The model records one system per feature, its first: a hole's second system is not
    # known to be any feature's own.
    root = _tree(_challenge_for(EXPORT).reference())
    holes, interval = _holes_and_first_interval(root)
    first = holes[1].find("d:linearReferencing", NS)
    assert first is not None
    second = etree.fromstring(etree.tostring(first))
    for element in second.iter():
        ident = element.get(f"{{{GML}}}id")
        if ident:
            element.set(f"{{{GML}}}id", ident.replace("-lrs", "-lrs2"))
        if element.tag == f"{{{GML}}}identifier" and element.text:
            element.text = element.text.replace("-lrs", "-lrs2")
    first.addnext(second)
    interval.set("srsName", f"#{holes[1].get(f'{{{GML}}}id')}-lrs2")
    xml = _bytes(root)
    assert not _errors(xml)
    result = conformance.accept(xml, "grouting")
    assert result.accepted, [(o.requirement.id, o.items[:2]) for o in result.outcomes]
