"""Compare two issues of a DIGGS file and list what changed.

    python compare_revisions.py

The script writes two revisions of a made-up file, rev1.xml and rev2.xml, in which one
blow count was corrected, then compares them. The comparison is of what the files
describe, so element order, number formatting and gml:ids do not count.

Exit status: 0 when the files describe the same data, 1 when they differ.
"""

from __future__ import annotations

import sys

import pydiggs
from pydiggs import diff, tables

OSGB = "http://www.opengis.net/def/crs/EPSG/0/27700"


def write_revision(path: str, blows: dict[str, int]) -> None:
    """Write one borehole with SPT results ``blows`` (test key to N value)."""
    data: dict[str, list[dict[str, object]]] = {
        "document": [{"creation_date": "2026-11-22"}],
        "projects": [{"key": "P1", "name": "Riverside"}],
        "features": [
            {
                "key": "BH-1",
                "project": "P1",
                "x": 1,
                "y": 2,
                "crs": OSGB,
                "total_depth": 12.0,
                "depth_uom": "m",
            }
        ],
        "measurements": [
            {"key": k, "feature": "BH-1", "procedure": "DrivenPenetrationTest", "depth": 3.0 * i}
            for i, k in enumerate(blows, start=1)
        ],
        "params": [
            {"node": k, "scope": "procedure", "name": "penetrationTestType", "value": "SPT"}
            for k in blows
        ],
        "results_DrivenPenetrationTest": [
            {"measurement": k, "n_value": n} for k, n in blows.items()
        ],
    }
    pydiggs.write(tables.to_model(data).model, path)


def main() -> int:
    """Write the two revisions, compare them and print the changes."""
    write_revision("rev1.xml", {"SPT-1": 14, "SPT-2": 22})
    write_revision("rev2.xml", {"SPT-1": 14, "SPT-2": 24})

    result = diff.compare("rev1.xml", "rev2.xml")  # first is the earlier issue
    print("identical" if result.identical else "the files differ")
    for change in result.changes:
        print(change.op, change.collection, change.new_key or change.old_key)
        for value in change.values:
            print(f"    {value.path}: {value.old} -> {value.new}")
    return 0 if result.identical else 1


if __name__ == "__main__":
    sys.exit(main())
