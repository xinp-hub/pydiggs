"""Feature location: coordinate text, locality and positional uncertainty."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from lxml import etree

import pydiggs
from pydiggs import tables

OFFICIAL = Path(__file__).resolve().parent / "fixtures" / "official" / "3.0"
CRS = "http://www.opengis.net/def/crs/EPSG/0/4326"
NS = {"d": "http://diggsml.org/schemas/3", "gml": "http://www.opengis.net/gml/3.2"}
Tables = dict[str, list[dict[str, Any]]]


def site(**feature: Any) -> Tables:
    row = {
        "key": "BH-1",
        "project": "P1",
        "name": "BH-1",
        "x": 30.4515,
        "y": -91.187,
        "z": 45.2,
        "crs": CRS,
        "depth_uom": "m",
        **feature,
    }
    return {
        "document": [{"creation_date": "2026-12-30"}],
        "projects": [{"key": "P1", "name": "Riverside"}],
        "features": [row],
    }


def written(data: Tables, *, keep_coordinate_text: bool = False) -> bytes:
    return pydiggs.write_bytes(
        tables.to_model(data, keep_coordinate_text=keep_coordinate_text).model
    )


def pos_of(xml: bytes) -> str:
    root = etree.fromstring(xml)
    text = root.findtext(".//d:referencePoint/d:PointLocation/gml:pos", namespaces=NS)
    assert text is not None
    return text


def test_string_coordinates_keep_trailing_zeros_when_asked() -> None:
    data = site(x="30.451500", y="-91.187000", z="45.20")
    xml = written(data, keep_coordinate_text=True)
    assert pos_of(xml) == "30.451500 -91.187000 45.20"
    assert tables.round_trip(data, keep_coordinate_text=True).ok


def test_string_coordinates_drop_trailing_zeros_by_default() -> None:
    xml = written(site(x="30.451500", y="-91.187000", z="45.20"))
    assert pos_of(xml) == "30.4515 -91.187 45.2"


def test_numeric_coordinates_keep_the_form_they_had() -> None:
    assert pos_of(written(site())) == "30.4515 -91.187 45.2"


def test_rows_without_the_new_columns_write_the_same_bytes() -> None:
    plain = written(site())
    empty = written(
        site(
            location_method=None,
            horizontal_uncertainty="",
            route="",
            station=None,
        )
    )
    assert empty == plain
    root = etree.fromstring(plain)
    assert root.find(".//d:locality", NS) is None
    assert root.find(".//d:uncertainty", NS) is None


def located() -> Tables:
    return site(
        x="30.451500",
        y="-91.187000",
        z="45.20",
        location_method="gnssDifferential",
        horizontal_uncertainty="0.50",
        vertical_uncertainty="1.0",
        route="SR-315",
        station="1250.00",
        station_uom="ft",
        offset="12.5",
        offset_uom="ft",
        offset_direction="right",
    )


def test_location_columns_write_schema_valid_diggs_and_round_trip() -> None:
    data = located()
    xml = written(data, keep_coordinate_text=True)
    report = pydiggs.validate_bytes(xml)
    assert report.verdict == "valid", [f.message for f in report.findings]
    root = etree.fromstring(xml)
    feature = root.find(".//d:Borehole", NS)
    assert feature is not None
    children = [etree.QName(child).localname for child in feature]
    assert children.index("locality") < children.index("referencePoint")
    locality = feature.find("d:locality/d:Locality", NS)
    assert locality is not None and locality.get("{http://www.opengis.net/gml/3.2}id")
    assert locality.findtext("d:route", namespaces=NS) == "SR-315"
    station = locality.find("d:station", NS)
    assert station is not None and station.text == "1250.00" and station.get("uom") == "ft"
    offset = locality.find("d:offset", NS)
    assert offset is not None and offset.text == "12.5" and offset.get("uom") == "ft"
    assert locality.findtext("d:offsetDirection", namespaces=NS) == "right"
    point = feature.find("d:referencePoint/d:PointLocation", NS)
    assert point is not None
    point_children = [etree.QName(child).localname for child in point]
    assert point_children.index("pos") < point_children.index("uncertainty")
    held = point.find("d:uncertainty/d:LocationUncertainty", NS)
    assert held is not None
    assert held.findtext("d:locationMethod", namespaces=NS) == "gnssDifferential"
    horizontal = held.find("d:horizontalUncertainty/d:Uncertainty", NS)
    assert horizontal is not None
    plus = horizontal.find("d:plusUncertaintyValue", NS)
    minus = horizontal.find("d:minusUncertaintyValue", NS)
    assert plus is not None and minus is not None
    assert plus.text == minus.text == "0.50"
    assert plus.get("uom") is None and minus.get("uom") is None
    assert horizontal.findtext("d:uncertaintyRepresentation", namespaces=NS) == "plus-minus"
    checked = tables.round_trip(data, keep_coordinate_text=True)
    assert checked.ok, (checked.findings, checked.differences)
    (row,) = tables.from_model(pydiggs.read_bytes(xml)).rows("features")
    assert row["location_method"] == "gnssDifferential"
    assert row["route"] == "SR-315"
    assert row["offset_direction"] == "right"
    assert row["station"] == 1250.0
    assert row["horizontal_uncertainty"] == 0.5


@pytest.mark.parametrize(
    "shape",
    [
        {"element": "Station"},
        {"element": "Station", "start": "2026-05-01"},
        {
            "element": "TrenchWall",
            "extent": "POLYGON ((0 0, 18 0, 14 5, 0 0))",
            "extent_crs": CRS,
        },
    ],
    ids=["station", "occupied-station", "trench-wall"],
)
def test_features_without_a_depth_axis_keep_their_location(shape: dict[str, str]) -> None:
    from pydiggs.conformance import _challenge

    data = site(depth_uom=None, location_method="gnss", route="SR-315", **shape)
    xml = written(data)
    assert pydiggs.validate_bytes(xml).verdict == "valid"
    (row,) = tables.from_model(pydiggs.read_bytes(xml)).rows("features")
    assert (row["location_method"], row["route"]) == ("gnss", "SR-315")
    checked = tables.round_trip(data)
    assert checked.ok, (checked.findings, checked.differences)
    assert b"uncertainty" not in _challenge._profile_package(xml)["extra.csv"]


def test_equal_positions_keep_their_own_text() -> None:
    data = site(x="30.451500", y="-91.187000", z="45.20")
    other = {**data["features"][0], "key": "BH-2", "name": "BH-2", "x": "30.45150"}
    data["features"].append(other)
    held = tables.to_model(data, keep_coordinate_text=True).model
    root = etree.fromstring(pydiggs.write_bytes(held))
    found = [p.text for p in root.iterfind(".//d:referencePoint/d:PointLocation/gml:pos", NS)]
    assert found == ["30.451500 -91.187000 45.20", "30.45150 -91.187000 45.20"]
    assert pos_of(written(data)) == "30.4515 -91.187 45.2"


def test_uncertainty_without_coordinates_is_named_and_left_out() -> None:
    data = site(x=None, y=None, z=None, crs=None, location_method="gnss")
    result = tables.to_model(data)
    found = [f for f in result.findings if f.rule_id == "tables.not-carried"]
    assert [f.path for f in found] == ["features/1/location_method"]
    assert b"locationMethod" not in pydiggs.write_bytes(result.model)


def test_conformance_challenges_keep_their_earlier_columns() -> None:
    from pydiggs.conformance import _challenge

    files = _challenge._profile_package(written(located()))
    assert b"route" not in files["features.csv"]
    assert b"location_method" not in files["datapackage.json"]
    assert b"locality" in files["extra.csv"] and b"uncertainty" not in files["extra.csv"]


def test_an_other_location_method_and_offset_direction_are_written() -> None:
    data = site(location_method="Other: rtk", offset_direction="Other: ahead")
    xml = written(data)
    assert pydiggs.validate_bytes(xml).verdict == "valid"
    root = etree.fromstring(xml)
    assert root.findtext(".//d:locationMethod", namespaces=NS) == "Other: rtk"
    assert root.findtext(".//d:offsetDirection", namespaces=NS) == "Other: ahead"


@pytest.mark.parametrize("direction", ["left", "right", "port", "starboard"])
def test_every_diggs_offset_direction_round_trips(direction: str) -> None:
    data = site(offset=12.5, offset_uom="m", offset_direction=direction)
    xml = written(data)
    assert pydiggs.validate_bytes(xml).verdict == "valid"
    (row,) = tables.from_model(pydiggs.read_bytes(xml)).rows("features")
    assert row["offset_direction"] == direction
    assert tables.round_trip(data).ok


@pytest.mark.parametrize(
    ("plus", "minus", "expected"),
    [
        ("0.50", "0.5", 0.5),
        ("0.50", "5e-1", 0.5),
        ("0.5", "0.6", None),
        ("0.10000000000000000001", "0.1", None),
    ],
)
def test_plus_and_minus_uncertainty_are_compared_as_numbers(
    plus: str, minus: str, expected: float | None
) -> None:
    root = etree.fromstring(written(site(horizontal_uncertainty=1)))
    (up,) = root.iterfind(".//d:plusUncertaintyValue", NS)
    (down,) = root.iterfind(".//d:minusUncertaintyValue", NS)
    up.text, down.text = plus, minus
    back = tables.from_model(pydiggs.read_bytes(etree.tostring(root)))
    (row,) = back.rows("features")
    assert row["horizontal_uncertainty"] == expected
    kept = [item for item in back.rows("extra") if item["path"] == "uncertainty"]
    assert bool(kept) == (expected is None)


def test_invalid_location_values_are_named_and_left_out() -> None:
    data = site(
        location_method="gps",
        horizontal_uncertainty="wide",
        station="12+50",
        offset_direction="up",
        route="SR-315",
    )
    result = tables.to_model(data)
    rules = {(f.rule_id, f.path) for f in result.findings}
    assert ("tables.value-unparsed", "features/1/location_method") in rules
    assert ("tables.value-unparsed", "features/1/horizontal_uncertainty") in rules
    assert ("tables.value-unparsed", "features/1/station") in rules
    assert ("tables.value-unparsed", "features/1/offset_direction") in rules
    xml = pydiggs.write_bytes(result.model)
    root = etree.fromstring(xml)
    assert root.findtext(".//d:route", namespaces=NS) == "SR-315"
    assert root.find(".//d:locationMethod", NS) is None
    assert root.find(".//d:station", NS) is None
    assert pydiggs.validate_bytes(xml).verdict == "valid"


def test_the_profile_lists_the_new_columns() -> None:
    fields = {
        field["name"]
        for resource in tables.profile()["resources"]
        if resource["name"] == "features"
        for field in resource["schema"]["fields"]
    }
    for name in (
        "location_method",
        "horizontal_uncertainty",
        "vertical_uncertainty",
        "route",
        "station",
        "station_uom",
        "offset",
        "offset_uom",
        "offset_direction",
    ):
        assert name in fields
    assert tables.PROFILE_VERSION == "1.0-beta.1"


def test_an_existing_file_reads_route_station_and_offset() -> None:
    source = pydiggs.read(OFFICIAL / "PorePressureDissipation_Example.xml")
    (row,) = tables.from_model(source).rows("features")
    assert row["route"] == "State Route 1"
    assert row["station"] == 185420.0
    assert row["station_uom"] == "ft"
    assert row["offset"] == 12.5
    assert row["offset_uom"] == "ft"
    assert row["offset_direction"] == "right"
    extra = [
        item
        for item in tables.from_model(source).rows("extra")
        if item["node"] == row["key"] and item["path"] == "locality"
    ]
    assert extra
    content = extra[0]["content"]
    assert "Highway 1" in content
    assert "State Route 1" not in content
