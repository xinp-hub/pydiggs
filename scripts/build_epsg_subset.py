r"""Build ``src/pydiggs/crs/epsg-subset.json``: facts about EPSG coordinate systems.

pyDIGGS reads coordinates without pyproj, but it still needs to know what an EPSG code
is: a geographic system (and so which axis is latitude), a projected one and its unit,
a vertical one. This script extracts those facts, and nothing else (no WKT, no
transformation parameters), from the EPSG dataset in a pinned PROJ database, so the
file is reproducible. It is a maintainer tool, never a dependency.

No released pyproj wheel bundles PROJ 9.9.1 (EPSG v13.108) yet: pyproj 3.8.0 ships
PROJ 9.8.1. Build ``proj.db`` from the official PROJ 9.9.1 source tarball
(SHA-256 ``26b62002f5ab5c8b0ea77172b7dcff32e01a69b080e473f3a3b8bf2de5e23fc6``) with
SQLite, in the SQL order of ``data/sql_filelist.cmake`` (the MD5 of those files must
match ``data/sql/proj.db.sql.expected.md5``), put ``proj.ini`` beside it, point
``PROJ_DATA`` at that directory, then run::

    uv run --no-project --python 3.12 --with pyproj==3.8.0 --with lxml \
        python scripts/build_epsg_subset.py

The subset is every non-deprecated EPSG CRS that is

* geographic 2D or 3D, or vertical, anywhere (axis order and datum decide how pyDIGGS
  reads a position);
* projected, geocentric or compound with an area of use in the United States or its
  territories, where almost every DIGGS file comes from;
* a WGS 84 or ETRS89 UTM zone;
* used by an ``srsName`` in the conformance corpus, plus the components of every
  compound CRS above.

Codes already in the packaged subset stay even when a later EPSG release deprecates
them or the selection no longer returns them, so a file that named those codes still
resolves. The script re-extracts each retained code from the current database when
PROJ still knows it, and otherwise keeps the previous facts.

Beside the subset, ``grid_axes`` holds the axis order alone of every other projected CRS
in the world, and of every compound CRS built on one, deprecated codes included. The
AGS4 converter accepts any EPSG code and needs that order to place an easting and a
northing. These codes stay outside the subset, so what ``pydiggs.read`` reports about
them does not change.

The EPSG Dataset is owned by the International Association of Oil & Gas Producers
(IOGP) and used under its terms of use (https://epsg.org/terms-of-use.html); the file
records the dataset version and carries that acknowledgement.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from pyproj import CRS, __version__, proj_version_str
from pyproj.aoi import AreaOfInterest
from pyproj.database import get_database_metadata, query_crs_info
from pyproj.datadir import set_data_dir
from pyproj.enums import PJType

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "src" / "pydiggs" / "crs" / "epsg-subset.json"
sys.path.insert(0, str(ROOT / "src"))
#: EPSG dataset this subset is pinned to (PROJ 9.9.1).
EPSG_VERSION = "v13.108"

#: The United States and its territories (west, south, east, north in degrees).
US_AREAS = {
    "conterminous": (-125.0, 24.0, -66.9, 49.5),
    "alaska": (-179.9, 51.0, -129.9, 71.5),
    "hawaii": (-160.5, 18.8, -154.7, 22.3),
    "puerto-rico-virgin-islands": (-67.95, 17.6, -64.5, 18.6),
    "guam-northern-marianas": (144.5, 13.2, 146.1, 20.6),
    "american-samoa": (-171.1, -14.6, -168.1, -11.0),
}
EVERYWHERE = [PJType.GEOGRAPHIC_2D_CRS, PJType.GEOGRAPHIC_3D_CRS, PJType.VERTICAL_CRS]
US_TYPES = [
    PJType.PROJECTED_CRS,
    PJType.GEOCENTRIC_CRS,
    PJType.COMPOUND_CRS,
    PJType.GEOGRAPHIC_2D_CRS,
    PJType.GEOGRAPHIC_3D_CRS,
    PJType.VERTICAL_CRS,
]
#: PROJ's CRS type name -> the type pyDIGGS records.
TYPES = {
    "Geographic 2D CRS": "geographic_2d",
    "Geographic 3D CRS": "geographic_3d",
    "Geocentric CRS": "geocentric",
    "Projected CRS": "projected",
    "Vertical CRS": "vertical",
    "Compound CRS": "compound",
}
#: One subset entry: name, type, axis order, unit, datum, component codes.
Entry = tuple[str, str, str, str | None, str | None, list[int]]
#: Axis direction -> how pyDIGGS names it; geographic axes are latitude and longitude.
GEOGRAPHIC_AXES = {"north": "lat", "south": "lat", "east": "lon", "west": "lon", "up": "h"}


def corpus_codes() -> set[int]:
    """Every EPSG code an ``srsName`` in the conformance corpus uses."""
    from lxml import etree  # noqa: PLC0415 - only this script needs it

    from pydiggs._geo_checks import parse_srs_name  # noqa: PLC0415

    files = [
        *(ROOT / "tests" / "fixtures" / "official").rglob("*.xml"),
        *(ROOT / ".cache" / "conformance").rglob("*.xml"),
    ]
    codes: set[int] = set()
    for path in files:
        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
        for el in etree.parse(str(path), parser).iter(etree.Element):
            srs = el.get("srsName")
            if not srs:
                continue
            ref = parse_srs_name(srs)
            codes |= {c for c in (ref.horizontal, ref.vertical) if c is not None}
    return codes


def selected() -> set[int]:
    """The EPSG codes the subset holds (see the module docstring)."""
    codes: set[int] = set()
    for info in query_crs_info(auth_name="EPSG", pj_types=EVERYWHERE, allow_deprecated=False):
        codes.add(int(info.code))
    for box in US_AREAS.values():
        area = AreaOfInterest(*box)
        for info in query_crs_info(
            auth_name="EPSG", pj_types=US_TYPES, area_of_interest=area, allow_deprecated=False
        ):
            codes.add(int(info.code))
    for info in query_crs_info(
        auth_name="EPSG", pj_types=[PJType.PROJECTED_CRS], allow_deprecated=False
    ):
        if info.name.startswith(("WGS 84 / UTM zone", "ETRS89 / UTM zone")):
            codes.add(int(info.code))
    return codes | corpus_codes()


def facts(crs: CRS) -> Entry:
    """The facts pyDIGGS keeps about one CRS."""
    kind = TYPES.get(crs.type_name, crs.type_name.lower())
    # a compound CRS on a geographic one names its axes like that one: lat,lon,h
    horizontal = crs.sub_crs_list[0] if kind == "compound" and crs.sub_crs_list else crs
    geographic = TYPES.get(horizontal.type_name, "").startswith("geographic")
    axes = [
        GEOGRAPHIC_AXES.get(a.direction, a.direction) if geographic else a.direction
        for a in crs.axis_info
    ]
    units = list(dict.fromkeys(a.unit_name for a in crs.axis_info))
    datum = None if crs.datum is None else crs.datum.name
    components = [
        int(code)
        for part in (crs.sub_crs_list if kind == "compound" else [])
        if (code := part.to_epsg()) is not None
    ]
    return (
        crs.name,
        kind,
        ",".join(axes),
        units[0] if len(units) == 1 else None,
        datum,
        components,
    )


def _use_proj_data() -> None:
    """Read CRS facts from ``PROJ_DATA`` when that directory holds a ``proj.db``."""
    data = os.environ.get("PROJ_DATA") or os.environ.get("PROJ_LIB")
    if data:
        set_data_dir(data)


def _retain_previous(table: dict[str, Entry]) -> list[int]:
    """Keep codes the packaged subset already held; return those newly retained."""
    if not OUT.is_file():
        return []
    previous = json.loads(OUT.read_text(encoding="utf-8")).get("crs", {})
    retained: list[int] = []
    for code, entry in previous.items():
        if code in table:
            continue
        try:
            table[code] = facts(CRS.from_epsg(int(code)))
        except Exception:
            name, kind, axes, unit, datum, components = entry
            table[code] = (name, kind, axes, unit, datum, list(components))
        retained.append(int(code))
    return sorted(retained)


def grid_axes(table: dict[str, Entry]) -> dict[str, list[int]]:
    """Axis order -> the grid CRSs outside ``table`` that have it, in code order."""
    found: dict[str, list[int]] = {}
    for info in query_crs_info(
        auth_name="EPSG",
        pj_types=[PJType.PROJECTED_CRS, PJType.COMPOUND_CRS],
        allow_deprecated=True,
    ):
        if info.code in table:
            continue
        crs = CRS.from_epsg(int(info.code))
        horizontal = crs.sub_crs_list[0] if crs.sub_crs_list else crs
        if horizontal.is_projected:
            axes = ",".join(a.direction for a in crs.axis_info)
            found.setdefault(axes, []).append(int(info.code))
    return {axes: sorted(codes) for axes, codes in sorted(found.items())}


def main() -> None:
    """Write the subset, one CRS per line."""
    _use_proj_data()
    version = get_database_metadata("EPSG.VERSION")
    if version != EPSG_VERSION:
        raise SystemExit(
            f"expected EPSG {EPSG_VERSION} (PROJ 9.9.1 database), got {version}; "
            "set PROJ_DATA to a proj.db built from the official PROJ 9.9.1 source"
        )
    codes = selected()
    table: dict[str, Entry] = {}
    for code in sorted(codes):
        try:
            crs = CRS.from_epsg(code)
        except Exception as exc:
            print(f"skipped EPSG:{code}: {exc}", file=sys.stderr)
            continue
        table[str(code)] = facts(crs)
        for part in table[str(code)][5]:
            if str(part) not in table and part not in codes:
                table[str(part)] = facts(CRS.from_epsg(part))
    retained = _retain_previous(table)
    if retained:
        print(
            "retained previously included codes: " + ", ".join(str(c) for c in retained),
            file=sys.stderr,
        )
    source = {
        "dataset": "EPSG Geodetic Parameter Dataset",
        "version": get_database_metadata("EPSG.VERSION"),
        "date": get_database_metadata("EPSG.DATE"),
        "extracted_with": (
            f"PROJ {get_database_metadata('PROJ.VERSION')} database"
            f" (pyproj {__version__}, library {proj_version_str})"
        ),
        "owner": "International Association of Oil & Gas Producers (IOGP)",
        "terms": "https://epsg.org/terms-of-use.html",
        "notice": (
            "Facts (name, type, axis order, unit, datum, components) extracted"
            " unmodified from the EPSG Dataset, owned by IOGP and used under its terms"
            " of use. The full dataset is at https://epsg.org."
        ),
    }
    document: dict[str, object] = {
        "source": source,
        "fields": ["name", "type", "axis_order", "unit", "datum", "components"],
        "crs": dict(sorted(table.items(), key=lambda kv: int(kv[0]))),
        "grid_axes": grid_axes(table),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, ensure_ascii=False, separators=(",", ":"), indent=None)
    # one CRS per line: small diffs when the EPSG version moves
    text = text.replace('],"', '],\n"').replace(']]}},"', ']]}},\n"')
    OUT.write_text(text + "\n", encoding="utf-8")
    print(f"{len(table)} CRSs from EPSG {source['version']} -> {OUT}")


if __name__ == "__main__":
    main()
