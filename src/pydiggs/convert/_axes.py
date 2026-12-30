# SPDX-FileCopyrightText: Xin Peng and the pyDIGGS contributors
# SPDX-License-Identifier: Apache-2.0

"""Which grid coordinate of a position is the easting and which the northing.

AGS4 names them: ``LOCA_NATE`` is always the easting and ``LOCA_NATN`` the northing.
GML, and so DIGGS, records the coordinates of a ``gml:pos`` in the order of the axes of
its CRS, and many EPSG grids put northing first. Both directions of the conversion ask
here, so that each value goes to the place its CRS gives it. Values are only reordered,
never changed.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from pydiggs.crs import _grid_axes

__all__ = ["EASTING", "NORTHING", "grid_headings"]

EASTING: Final = "LOCA_NATE"
NORTHING: Final = "LOCA_NATN"
#: The only ``srsName`` form the converter writes and reads grid coordinates in.
_EPSG_URI: Final = re.compile(r"http://www\.opengis\.net/def/crs/EPSG/0/(\d{1,6})")
#: Easting first: the order of coordinates with no CRS, which states none.
_NO_CRS: Final = (EASTING, NORTHING)
#: The first two axes of a grid -> the headings that hold them.
_ORDERS: Final[Mapping[str, tuple[str, str]]] = MappingProxyType(
    {"east,north": (EASTING, NORTHING), "north,east": (NORTHING, EASTING)}
)


def grid_headings(srs: str | None) -> tuple[str, str] | None:
    """The AGS4 headings of the first two coordinates in ``srs``, in the CRS's axis order.

    None when ``srs`` is no grid with one easting and one northing axis, or is not
    known: a polar grid, a grid whose axes point west or south, a geographic CRS, or a
    code the EPSG Dataset does not have. The order is never guessed.
    """
    if srs is None:
        return _NO_CRS
    match = _EPSG_URI.fullmatch(srs)
    axes = None if match is None else _grid_axes(int(match.group(1)))
    return None if axes is None else _ORDERS.get(",".join(axes.split(",")[:2]))
