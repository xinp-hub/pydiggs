"""Read a DIGGS file into pandas data frames and write them as CSV.

    python to_frames.py            # reads a sample file the script writes itself
    python to_frames.py site.xml   # reads your file

Needs the frames extra: uv add "pydiggs[frames]"

pyDIGGS carries the values as the file states them. This script adds no calculation,
no correlation and no unit conversion; units stay in the model, not in the frame.
"""

from __future__ import annotations

import sys

import pydiggs
from pydiggs import frames, tables


def write_sample(path: str) -> None:
    """Write a made-up file: one borehole with three SPT results."""
    blows = {"SPT-1": 14, "SPT-2": 22, "SPT-3": 31}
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
                "crs": "http://www.opengis.net/def/crs/EPSG/0/27700",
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


def main(argv: list[str]) -> int:
    """Print the frames of a file and write the SPT results to spt.csv."""
    if argv:
        path = argv[0]
    else:
        path = "sample.xml"
        write_sample(path)

    model = pydiggs.read(path)

    boreholes = frames.to_pandas(model, "features", kind="borehole")
    print(boreholes[["key", "name", "total_depth", "total_depth_uom"]].to_string(index=False))

    tests = frames.to_pandas(model, "measurements", procedure="DrivenPenetrationTest")
    print(tests[["key", "feature", "procedure"]].to_string(index=False))

    # One tidy table for one test type: filter by procedure.
    spt = frames.to_pandas(model, "results", procedure="DrivenPenetrationTest")

    # A test measured at one depth keeps that depth on its result table, not in the frame.
    # Read it from the model and join it on the test's key: a lookup, not a calculation.
    depth = {
        m.key: table.location.coordinates[0]
        for m in model.measurements
        for table in getattr(m, "results", ())
        if table.location is not None
    }
    spt["depth"] = spt["measurement"].map(depth)
    print(spt[["measurement", "feature", "depth", "n_value"]].to_string(index=False))
    spt.to_csv("spt.csv", index=False)

    # Units are not in the frame; they are in the model, beside the values.
    for feature in model.features:
        print(feature.key, "total depth as written:", feature.total_depth)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
