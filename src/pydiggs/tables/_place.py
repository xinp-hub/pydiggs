# SPDX-FileCopyrightText: Xin Peng and the pyDIGGS contributors
# SPDX-License-Identifier: Apache-2.0

"""A feature's locality and positional uncertainty, as profile columns and as DIGGS.

DIGGS 3.0.0 gives a sampling feature a ``locality`` (route, station, offset) and its
``PointLocation`` an ``uncertainty``. The model keeps both in the feature's ``extra``;
the profile gives them columns. This module turns one into the other. Values are
carried as given: a number keeps the text it was written with, and a unit is never
converted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from pydiggs.convert._values import parse_number
from pydiggs.model import ExtraNode

__all__ = [
    "COLUMNS",
    "LOCALITY_COLUMNS",
    "LOCATION_METHODS",
    "OFFSET_DIRECTIONS",
    "UNCERTAINTY_COLUMNS",
    "locality_node",
    "locality_of",
    "method_ok",
    "offset_direction_ok",
    "uncertainty_node",
    "uncertainty_of",
]

_DIGGS_NS: Final = "http://diggsml.org/schemas/3"
#: DIGGS 3.0.0 LocationMethodEnumType.
LOCATION_METHODS: Final = (
    "surveyed",
    "gnss",
    "gnssDifferential",
    "digitized",
    "interpreted",
    "estimated",
    "reported",
)
#: DIGGS 3.0.0 OffsetDirectionEnumType of a Locality.
OFFSET_DIRECTIONS: Final = ("left", "right", "port", "starboard")
#: OtherNameType: ``Other:`` plus a space and at least two characters.
_OTHER_NAME: Final = re.compile(r"Other: .{2,}")
#: Locality children the profile has columns for, in schema order.
_LOCALITY_FIELDS: Final = ("route", "station", "offset", "offsetDirection")
LOCALITY_COLUMNS: Final = (
    "route",
    "station",
    "station_uom",
    "offset",
    "offset_uom",
    "offset_direction",
)
UNCERTAINTY_COLUMNS: Final = ("location_method", "horizontal_uncertainty", "vertical_uncertainty")
COLUMNS: Final = frozenset((*UNCERTAINTY_COLUMNS, *LOCALITY_COLUMNS))
_PLUS_MINUS: Final = "plus-minus"


def method_ok(value: str) -> bool:
    """True when ``value`` is a DIGGS location method or an OtherNameType."""
    return value in LOCATION_METHODS or _OTHER_NAME.fullmatch(value) is not None


def offset_direction_ok(value: str) -> bool:
    """True when ``value`` is a DIGGS offset direction or an OtherNameType."""
    return value in OFFSET_DIRECTIONS or _OTHER_NAME.fullmatch(value) is not None


def _el(
    name: str,
    *,
    text: str | None = None,
    uom: str | None = None,
    children: tuple[ExtraNode, ...] = (),
) -> ExtraNode:
    attrs = {"uom": uom} if uom is not None else {}
    return ExtraNode(qname=name, ns=_DIGGS_NS, attrs=attrs, text=text, children=children)


def locality_node(
    *,
    route: str | None,
    station: str | None,
    station_uom: str | None,
    offset: str | None,
    offset_uom: str | None,
    offset_direction: str | None,
) -> ExtraNode | None:
    """The ``locality`` of a feature, or None when every column is empty."""
    children: list[ExtraNode] = []
    if route is not None:
        children.append(_el("route", text=route))
    if station is not None:
        children.append(_el("station", text=station, uom=station_uom))
    if offset is not None:
        children.append(_el("offset", text=offset, uom=offset_uom))
    if offset_direction is not None:
        children.append(_el("offsetDirection", text=offset_direction))
    if not children:
        return None
    locality = ExtraNode(qname="Locality", ns=_DIGGS_NS, children=tuple(children))
    return ExtraNode(qname="locality", ns=_DIGGS_NS, children=(locality,))


def _uncertainty_value(value: str) -> ExtraNode:
    # DIGGS 3.0.0 DescriptorValueType has no uom: uncertainty is in the CRS axis units.
    plus = _el("plusUncertaintyValue", text=value)
    minus = _el("minusUncertaintyValue", text=value)
    representation = _el("uncertaintyRepresentation", text=_PLUS_MINUS)
    return ExtraNode(qname="Uncertainty", ns=_DIGGS_NS, children=(plus, minus, representation))


def uncertainty_node(
    *,
    method: str | None,
    horizontal: str | None,
    vertical: str | None,
) -> ExtraNode | None:
    """The ``uncertainty`` of a PointLocation, or None when every column is empty."""
    children: list[ExtraNode] = []
    if method is not None:
        children.append(_el("locationMethod", text=method))
    if horizontal is not None:
        children.append(
            ExtraNode(
                qname="horizontalUncertainty",
                ns=_DIGGS_NS,
                children=(_uncertainty_value(horizontal),),
            )
        )
    if vertical is not None:
        children.append(
            ExtraNode(
                qname="verticalUncertainty",
                ns=_DIGGS_NS,
                children=(_uncertainty_value(vertical),),
            )
        )
    if not children:
        return None
    held = ExtraNode(qname="LocationUncertainty", ns=_DIGGS_NS, children=tuple(children))
    return ExtraNode(qname="uncertainty", ns=_DIGGS_NS, children=(held,))


def _local(extra: ExtraNode) -> str | None:
    return extra.qname.rpartition(":")[2] if extra.ns == _DIGGS_NS else None


def _is_id(name: str) -> bool:
    return name.rpartition(":")[2] == "id" or name.endswith("}id")


def _object(extra: ExtraNode, name: str) -> ExtraNode | None:
    """The one object ``name`` a property holds, when the property holds nothing else."""
    if (extra.text or "").strip() or len(extra.children) != 1:
        return None
    if any(not _is_id(key) for key in extra.attrs):
        return None
    child = extra.children[0]
    return child if _local(child) == name else None


def _leaf(extra: ExtraNode, *, uom: bool = False) -> tuple[str, str | None] | None:
    """Text and optional ``uom`` of a leaf element, or None when it holds more."""
    if extra.children or (extra.text or "").strip() == "":
        return None
    allowed = {"uom"} if uom else set()
    if any(not _is_id(key) and key not in allowed for key in extra.attrs):
        return None
    return (extra.text or "").strip(), extra.attrs.get("uom") if uom else None


def _copy(extra: ExtraNode, children: tuple[ExtraNode, ...]) -> ExtraNode:
    return ExtraNode(
        qname=extra.qname,
        ns=extra.ns,
        attrs=extra.attrs,
        text=extra.text,
        children=children,
        line=extra.line,
    )


@dataclass(frozen=True, slots=True)
class Taken:
    """Columns read from an extra element, and what of it the columns do not hold."""

    columns: dict[str, str | None]
    rest: ExtraNode | None


def locality_of(extra: ExtraNode) -> Taken | None:
    """Route, station, offset and direction of a ``locality``, when any is representable.

    Anything else the locality holds (an address, a description) stays in ``rest``.
    A locality with none of the four gives None: it stays in ``extra`` as before.
    """
    if _local(extra) != "locality":
        return None
    locality = _object(extra, "Locality")
    if locality is None:
        return None
    columns: dict[str, str | None] = dict.fromkeys(LOCALITY_COLUMNS)
    kept: list[ExtraNode] = []
    seen: set[str] = set()
    found = False
    for child in locality.children:
        taken = _take_locality(child, seen, columns)
        if taken:
            found = True
        else:
            kept.append(child)
    if not found:
        return None
    rest = None
    if kept or _other_locality(locality):
        rest = _copy(extra, (_copy(locality, tuple(kept)),))
    return Taken(columns, rest)


def _take_locality(child: ExtraNode, seen: set[str], columns: dict[str, str | None]) -> bool:
    """Fill one locality column from ``child``; False when the child stays in extra."""
    name = _local(child)
    if name in seen or name not in _LOCALITY_FIELDS:
        return False
    seen.add(name)
    leaf = _leaf(child, uom=name in ("station", "offset"))
    if leaf is None:
        return False
    if name in ("station", "offset") and parse_number(leaf[0]) is None:
        return False
    if name == "offsetDirection" and not offset_direction_ok(leaf[0]):
        return False
    if name == "route":
        columns["route"] = leaf[0]
    elif name == "station":
        columns["station"], columns["station_uom"] = leaf
    elif name == "offset":
        columns["offset"], columns["offset_uom"] = leaf
    else:
        columns["offset_direction"] = leaf[0]
    return True


def _other_locality(locality: ExtraNode) -> bool:
    """True when the Locality holds text or attributes the columns do not carry."""
    if (locality.text or "").strip():
        return True
    return any(not _is_id(key) for key in locality.attrs)


def _same_number(one: str, other: str) -> bool:
    """True when both are numbers of exactly the same value, however written."""
    if parse_number(one) is None or parse_number(other) is None:
        return False
    return Decimal(one) == Decimal(other)


def _plus_minus(held: ExtraNode) -> str | None:
    """The shared plus/minus value of an Uncertainty written as plus-minus, or None.

    When the two are written differently (``0.50`` and ``0.5``), the plus text is kept.
    """
    obj = _object(held, "Uncertainty")
    if obj is None:
        return None
    plus = minus = representation = None
    for child in obj.children:
        name = _local(child)
        if name == "plusUncertaintyValue":
            plus = _leaf(child)
        elif name == "minusUncertaintyValue":
            minus = _leaf(child)
        elif name == "uncertaintyRepresentation":
            representation = _leaf(child)
        else:
            return None
    matched = (
        plus is not None
        and minus is not None
        and _same_number(plus[0], minus[0])
        and (representation is None or representation[0] == _PLUS_MINUS)
        and not (obj.text or "").strip()
        and all(_is_id(key) for key in obj.attrs)
    )
    return plus[0] if matched and plus is not None else None


def uncertainty_of(extra: ExtraNode) -> Taken | None:
    """Location method and plus-minus horizontal and vertical uncertainty, when representable.

    Axis uncertainties, a confidence, or a representation other than plus-minus stay
    in ``rest``. An uncertainty with none of the three columns gives None.
    """
    if _local(extra) != "uncertainty":
        return None
    held = _object(extra, "LocationUncertainty")
    if held is None:
        return None
    columns: dict[str, str | None] = dict.fromkeys(UNCERTAINTY_COLUMNS)
    kept: list[ExtraNode] = []
    seen: set[str] = set()
    found = False
    for child in held.children:
        if _take_uncertainty(child, seen, columns):
            found = True
        else:
            kept.append(child)
    if not found:
        return None
    rest = None
    if kept or (held.text or "").strip() or any(not _is_id(key) for key in held.attrs):
        rest = _copy(extra, (_copy(held, tuple(kept)),))
    return Taken(columns, rest)


def _take_uncertainty(child: ExtraNode, seen: set[str], columns: dict[str, str | None]) -> bool:
    """Fill one uncertainty column from ``child``; False when the child stays in extra."""
    name = _local(child)
    if name in seen:
        return False
    if name == "locationMethod":
        seen.add(name)
        leaf = _leaf(child)
        if leaf is None or not method_ok(leaf[0]):
            return False
        columns["location_method"] = leaf[0]
        return True
    if name not in ("horizontalUncertainty", "verticalUncertainty"):
        return False
    seen.add(name)
    value = _plus_minus(child)
    if value is None:
        return False
    prefix = "horizontal" if name == "horizontalUncertainty" else "vertical"
    columns[f"{prefix}_uncertainty"] = value
    return True
