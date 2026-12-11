"""Write a small sample delivery: three DIGGS files, one of each outcome.

    python make_sample_delivery.py delivery/

BH-01.xml is valid and holds standard penetration tests.
BH-02.xml has an element DIGGS does not define, so validation fails.
BH-03.xml is valid DIGGS but holds no test at all.

The data is made up. The files are written with the pyDIGGS writer.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pydiggs
from pydiggs import tables

OSGB = "http://www.opengis.net/def/crs/EPSG/0/27700"


def sample_tables(*, with_tests: bool) -> dict[str, list[dict[str, object]]]:
    """Plain tables for one borehole, with two SPT results when ``with_tests``."""
    data: dict[str, list[dict[str, object]]] = {
        "document": [{"creation_date": "2026-11-22"}],
        "projects": [{"key": "P1", "name": "Riverside"}],
        "features": [
            {
                "key": "BH-1",
                "name": "BH-1",
                "project": "P1",
                "x": 1,
                "y": 2,
                "crs": OSGB,
                "total_depth": 12.0,
                "depth_uom": "m",
            }
        ],
    }
    if with_tests:
        depths = {"SPT-1": 3.0, "SPT-2": 6.0}
        blows = {"SPT-1": 14, "SPT-2": 22}
        data["measurements"] = [
            {"key": k, "feature": "BH-1", "procedure": "DrivenPenetrationTest", "depth": d}
            for k, d in depths.items()
        ]
        data["params"] = [
            {"node": k, "scope": "procedure", "name": "penetrationTestType", "value": "SPT"}
            for k in depths
        ]
        data["results_DrivenPenetrationTest"] = [
            {"measurement": k, "n_value": n} for k, n in blows.items()
        ]
    return data


def main(folder: Path) -> None:
    """Write the three files into ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    good = folder / "BH-01.xml"
    pydiggs.write(tables.to_model(sample_tables(with_tests=True)).model, good)

    text = good.read_text(encoding="utf-8")
    broken = text.replace("<projectRef", "<notDiggs/><projectRef", 1)
    if broken == text:
        raise RuntimeError("the sample file has no projectRef to break")
    (folder / "BH-02.xml").write_text(broken, encoding="utf-8")

    pydiggs.write(tables.to_model(sample_tables(with_tests=False)).model, folder / "BH-03.xml")
    print(f"wrote 3 files to {folder}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("delivery"))
