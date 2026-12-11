"""Convert an AGS4 file to DIGGS 3.0.0 and read what did not make it across.

    python convert_ags4.py

The script writes its own small AGS4 file, site.ags, with made-up data (pyDIGGS bundles
no AGS file), converts it to site.xml, validates the result and prints every loss.
Nothing is converted from one unit to another: a value is written in the unit the AGS4
file states, or reported.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence

from pydiggs import ags4, convert

Spec = Sequence[tuple[str, str, str]]  # (heading, unit, type)


def group(name: str, spec: Spec, rows: Sequence[Sequence[str]]) -> ags4.Group:
    """One AGS4 group from its headings and rows of text."""
    return ags4.Group(
        name=name,
        headings=tuple(h for h, _, _ in spec),
        units=tuple(u for _, u, _ in spec),
        types=tuple(t for _, _, t in spec),
        rows=[tuple(row) for row in rows],
    )


def write_sample(path: str) -> None:
    """Write a small AGS4 4.1.1 file: one project, one borehole, two SPT results."""
    proj = group("PROJ", [("PROJ_ID", "", "ID"), ("PROJ_NAME", "", "X")], [("P1", "Riverside")])
    tran = group(
        "TRAN",
        [("TRAN_DATE", "yyyy-mm-dd", "DT"), ("TRAN_AGS", "", "X")],
        [("2026-11-12", "4.1.1")],
    )
    loca = group(
        "LOCA",
        [
            ("LOCA_ID", "", "ID"),
            ("LOCA_TYPE", "", "PA"),
            ("LOCA_NATE", "m", "2DP"),
            ("LOCA_NATN", "m", "2DP"),
            ("LOCA_GREF", "", "PA"),
            ("LOCA_GL", "m", "2DP"),
            ("LOCA_FDEP", "m", "2DP"),
            ("LOCA_XCOL", "", "X"),  # a column of your own: the mapping table has no home for it
        ],
        [("BH01", "CP", "451200.00", "206500.00", "OSGB", "12.50", "15.00", "site note")],
    )
    ispt = group(
        "ISPT",
        [("LOCA_ID", "", "ID"), ("ISPT_TOP", "m", "2DP"), ("ISPT_NVAL", "", "0DP")],
        [("BH01", "3.00", "14"), ("BH01", "6.00", "22")],
    )
    ags4.write(ags4.File(groups=[proj, tran, loca, ispt]), path)


def main() -> int:
    """Convert site.ags to site.xml; exit 1 when the output has errors."""
    write_sample("site.ags")

    result = convert.ags4_to_diggs("site.ags")
    result.save("site.xml")
    print(f"wrote site.xml ({len(result.xml)} bytes), complete: {result.complete}")
    print(f"output validates: {result.validation.ok}")

    print(f"lossless: {result.lossless}")
    for finding in result.losses:  # every value that was dropped, assumed or reshaped
        print(f"  {finding.severity} {finding.rule_id}: {finding.message}")

    # What was not converted, as an AGS4 file you can keep beside the DIGGS file.
    ags4.write(result.residual, "site.residual.ags")
    return 0 if result.validation.ok else 1


if __name__ == "__main__":
    sys.exit(main())
