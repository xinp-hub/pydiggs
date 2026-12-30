"""Grid coordinates follow the axis order of their CRS, in both directions.

AGS4 names the easting (LOCA_NATE) and the northing (LOCA_NATN); DIGGS writes them in the
order of the CRS's axes. Before this was fixed the converter took the first coordinate
for the easting in every CRS, so a northing-first grid came out with the two swapped.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import pydiggs
from pydiggs import ags4, convert, crs, tables
from pydiggs.convert._axes import grid_headings
from pydiggs.convert._mapping import load_mapping
from tests.test_convert_review import GRID, PROJ, feature, loca, losses, tran

EPSG = "http://www.opengis.net/def/crs/EPSG/0/"
EAST, NORTH, LEVEL = 790335, 4644600, 21
NSRI = ("LOCA_NSRI", "", "0DP")
GL = ("LOCA_GL", "m", "0DP")

EAST_FIRST = [
    pytest.param(27700, id="listed-in-code-table"),
    pytest.param(25832, id="in-subset"),
    pytest.param(28356, id="outside-subset"),
]
NORTH_FIRST = [
    pytest.param(3044, id="in-subset"),
    pytest.param(21607, id="spcs2022"),
    pytest.param(2193, id="outside-subset"),
    pytest.param(2036, id="deprecated"),
    pytest.param(3901, id="compound"),
]
NO_ORDER = [
    pytest.param(3408, id="polar"),
    pytest.param(2046, id="west-south"),
    pytest.param(4326, id="geographic"),
    pytest.param(999999, id="unknown"),
]


def diggs(code: int, *coordinates: float) -> bytes:
    x, y, *z = coordinates
    row = {"key": "BH1", "project": "P1", "x": x, "y": y, "crs": f"{EPSG}{code}"}
    row |= {"depth_uom": "m", "total_depth": 10, "total_depth_uom": "m"}
    if z:
        row["z"] = z[0]
    made = tables.to_model(
        {
            "document": [{"creation_date": "2026-12-30"}],
            "projects": [{"key": "P1", "name": "Site"}],
            "features": [row],
        }
    )
    return pydiggs.write_bytes(made.model)


def run(group: ags4.Group, *, validate: bool = False) -> convert.Conversion:
    return convert.ags4_to_diggs(ags4.File(groups=[PROJ, tran(), group]), validate=validate)


def written(c: convert.Conversion) -> tuple[float, ...]:
    location = feature(c).location
    assert location is not None
    return location.coordinates


def record(c: convert.Conversion) -> dict[str, str]:
    assert c.ags4 is not None
    return dict(c.ags4.groups["LOCA"].records()[0])


@pytest.mark.parametrize("code", NORTH_FIRST)
@pytest.mark.parametrize("by", ["LOCA_GREF", "LOCA_NSRI"])
def test_ags4_to_diggs_writes_northing_first_where_the_crs_does(code, by):
    gref, nsri = (f"EPSG:{code}", "") if by == "LOCA_GREF" else ("", str(code))
    row = ("BH1", "CP", str(EAST), str(NORTH), gref, nsri, str(LEVEL))
    c = run(loca([row], *GRID, NSRI, GL), validate=True)
    assert c.validation is not None and c.validation.ok
    assert written(c) == (NORTH, EAST, LEVEL)
    assert feature(c).location.crs == f"{EPSG}{code}"


@pytest.mark.parametrize("code", EAST_FIRST)
def test_ags4_to_diggs_writes_easting_first_where_the_crs_does(code):
    c = run(loca([("BH1", "CP", str(EAST), str(NORTH), f"EPSG:{code}")], *GRID))
    assert written(c) == (EAST, NORTH)


@pytest.mark.parametrize("version", ["4.2", "4.1.1"])
@pytest.mark.parametrize("code", [3044, 21607])
def test_diggs_to_ags4_reads_northing_first_where_the_crs_does(code, version):
    c = convert.diggs_to_ags4(diggs(code, NORTH, EAST, LEVEL), ags_version=version)
    found = record(c)
    assert (found["LOCA_NATE"], found["LOCA_NATN"], found["LOCA_GL"]) == ("790335", "4644600", "21")
    assert found["LOCA_GREF"] == f"EPSG:{code}"
    assert c.lossless
    assert c.ags4 is not None
    assert c.ags4.groups["LOCA"].headings[1:3] == ("LOCA_NATE", "LOCA_NATN")


def test_the_same_grid_in_either_axis_order_gives_the_same_ags4_coordinates():
    # EPSG:3044 and EPSG:25832 are one grid, northing first and easting first.
    north = record(convert.diggs_to_ags4(diggs(3044, NORTH, EAST)))
    east = record(convert.diggs_to_ags4(diggs(25832, EAST, NORTH)))
    assert north["LOCA_NATE"] == east["LOCA_NATE"] == str(EAST)
    assert north["LOCA_NATN"] == east["LOCA_NATN"] == str(NORTH)


@pytest.mark.parametrize("code", NO_ORDER)
@pytest.mark.parametrize("by", ["LOCA_GREF", "LOCA_NSRI"])
def test_ags4_grid_coordinates_with_no_known_order_are_reported(code, by):
    gref, nsri = (f"EPSG:{code}", "") if by == "LOCA_GREF" else ("", str(code))
    row = ("BH1", "CP", str(EAST), str(NORTH), gref, nsri)
    c = run(loca([row], *GRID, NSRI), validate=True)
    assert c.validation is not None and c.validation.ok
    assert written(c) == (0.0,)  # the top of the hole along its own depth axis
    assert "easting and one northing axis" in losses(c, "convert.unmapped-code")[f"LOCA/1/{by}"]
    left = losses(c, "convert.unmapped-heading")
    assert "none is guessed" in left["LOCA/1/LOCA_NATE"]
    assert "none is guessed" in left["LOCA/1/LOCA_NATN"]
    assert c.residual is not None
    assert c.residual.groups["LOCA"].column("LOCA_NATE") == (str(EAST),)


def test_a_refused_grid_falls_back_to_latitude_and_longitude():
    geo = [("LOCA_LAT", "", "X"), ("LOCA_LON", "", "X"), ("LOCA_LLZ", "", "X")]
    row = ("BH1", "CP", str(EAST), str(NORTH), "EPSG:3408", "52.5", "-1.25", "WGS84")
    c = run(loca([row], *GRID, *geo))
    assert written(c) == (52.5, -1.25)


def test_diggs_coordinates_in_a_polar_grid_are_reported():
    c = convert.diggs_to_ags4(diggs(3408, NORTH, EAST))
    assert "LOCA_NATE" not in record(c) and "LOCA_NATN" not in record(c)
    assert any("no axis order" in f.message for f in c.losses)
    assert not c.lossless


def test_coordinates_with_no_crs_stay_easting_first():
    c = run(loca([("BH1", "CP", str(EAST), str(NORTH), "")], *GRID))
    assert written(c) == (EAST, NORTH)
    found = record(convert.model_to_ags4(c.model))
    assert (found["LOCA_NATE"], found["LOCA_NATN"]) == (str(EAST), str(NORTH))


def test_every_grid_of_the_code_table_is_easting_first():
    mapping = load_mapping()
    for srs in mapping.crs_units:
        assert grid_headings(srs) == ("LOCA_NATE", "LOCA_NATN"), srs


def test_the_axis_orders_outside_the_subset_do_not_repeat_it():
    others = crs._other_grid_axes()
    assert others and not {str(code) for code in others} & crs._subset()[1].keys()
    assert crs.epsg(2193) is None  # what pydiggs.read reports about these is unchanged


def test_only_the_form_the_converter_writes_has_an_order():
    assert grid_headings("urn:ogc:def:crs:EPSG::3044") is None


@settings(max_examples=20, deadline=None)
@given(
    code=st.sampled_from([32615, 25832, 3044, 21607]),
    east=st.integers(1, 9_999_999),
    north=st.integers(1, 9_999_999),
)
def test_grid_coordinates_survive_a_round_trip(code, east, north):
    c = run(loca([("BH1", "CP", str(east), str(north), f"EPSG:{code}")], *GRID))
    axes = (crs.epsg(code).axis_order or "").split(",")
    assert dict(zip(axes, written(c), strict=True)) == {"east": east, "north": north}
    found = record(convert.model_to_ags4(c.model, check=False))
    assert (found["LOCA_NATE"], found["LOCA_NATN"]) == (str(east), str(north))
