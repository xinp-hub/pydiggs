"""Check a DIGGS export from inside a product and get the findings as JSON.

    python embed.py            # checks a sample export the script writes itself
    python embed.py export.xml # checks your file

Prints a short summary and writes findings.json (diggs-findings 1.3). Exit status: 0 when
the file has no errors, 1 when it has, as `pydiggs validate` does.

Nothing leaves the machine: pyDIGGS makes no network call here.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pydiggs
from pydiggs import tables


def sample_export() -> bytes:
    """What your product might write: one borehole, as DIGGS 3.0.0 bytes."""
    data: dict[str, list[dict[str, object]]] = {
        "document": [{"creation_date": "2026-11-22"}],
        "projects": [{"key": "P1", "name": "Riverside"}],
        "features": [
            {
                "key": "BH-1",
                "project": "P1",
                "x": 1,
                "y": 2,
                "crs": "http://www.opengis.net/def/crs/EPSG/0/27700",
                "total_depth": 12.0,
                "depth_uom": "m",
            }
        ],
    }
    return pydiggs.write_bytes(tables.to_model(data).model)


def check_export(content: bytes, name: str) -> dict[str, Any]:
    """Validate a document held in memory; return the diggs-findings document as a dict."""
    report = pydiggs.validate_bytes(content, name=name, max_bytes=25 * 2**20, time_budget=30)
    return json.loads(pydiggs.findings_json([report]))


def main(argv: list[str]) -> int:
    """Check the named file, or the sample export; return the exit status."""
    if argv:
        content, name = Path(argv[0]).read_bytes(), Path(argv[0]).name
    else:
        content, name = sample_export(), "export.xml"

    document = check_export(content, name)
    Path("findings.json").write_text(json.dumps(document, indent=2), encoding="utf-8")

    entry = document["files"][0]
    print(f"{entry['path']}: {entry['verdict']}, counts {entry['counts']}")
    for finding in entry["findings"]:
        print(f"  {finding['rule_id']} {finding['severity']}")
    return 1 if entry["counts"]["error"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
