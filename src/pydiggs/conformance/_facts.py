# SPDX-FileCopyrightText: Xin Peng and the pyDIGGS contributors
# SPDX-License-Identifier: Apache-2.0

"""The answer key of a challenge, and what a DIGGS file is observed to hold.

The key is built from the source tables alone, never from pyDIGGS's own DIGGS output, so
the converter and the reader are checked by the suite like any other software.

A *fact* is one thing the source says: the project's name, a location and its depth, a
value of a property at a depth. An export is graded by looking each fact up in what
:func:`observe` reads from the submitted file. Values are compared in SI units, so an
export may state any unit it declares. The tolerance of a fact is half a unit in the last
place of the source value: a value must agree with the source to the precision the source
gives it.

A *question* is a fact turned round for an import challenge: the vendor reads the DIGGS
file into their software and answers from what it shows.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from functools import cache
from typing import Final

from pydiggs.conformance._rng import Rng
from pydiggs.conformance._scenario import Dataset
from pydiggs.model import Feature, Measurement, Model, Procedure, Quantity, ResultTable
from pydiggs.model._values import Column

__all__ = [
    "GRADING_KEY",
    "Fact",
    "Observed",
    "Outcome",
    "Question",
    "core_facts",
    "core_questions",
    "defect_question",
    "facts",
    "match",
    "observe",
    "questions",
    "value_fact",
]

#: Source unit -> factor to its SI unit. Exact by definition (the international foot and inch).
SI_FACTOR = {
    "": 1.0,
    "m": 1.0,
    "ft": 0.3048,
    "mm": 0.001,
    "in": 0.0254,
    "MPa": 1e6,
    "kPa": 1e3,
    "%": 0.01,
    "Mg/m3": 1000.0,
    "kg/m3": 1.0,
}

_PROCEDURE = {"spt": "DrivenPenetrationTest", "cpt": "StaticConePenetrationTest"}
#: Two numbers that differ by less than this share of the larger one are the same number.
_REL_TOL = 1e-9
#: The defects planted in the second file of an import challenge.
DEFECTS = ("broken-reference", "unknown-property", "invalid-unit")


@dataclass(frozen=True, slots=True)
class Fact:
    """One thing the source says, and how closely an export must agree with it."""

    id: str
    group: str
    kind: str
    shown: str
    feature: str = ""
    procedure: str = ""
    key: str = ""
    depth: float = 0.0
    depth_tol: float = 0.0
    value: float = 0.0
    tol: float = 0.0
    text: str = ""
    #: The SI unit a matching value must be in ("" for a plain number).
    si_unit: str = ""


@dataclass(frozen=True, slots=True)
class Outcome:
    """What grading found for one fact or one question.

    ``status`` is ``found``, ``missing`` or ``differs``; ``check`` is the id of the check
    that failed (None when found); ``got`` is what the file or the answer gave.
    """

    id: str
    group: str
    status: str
    shown: str
    check: str | None = None
    expected: str | None = None
    got: str | None = None


@dataclass(frozen=True, slots=True)
class Question:
    """One question of an import challenge."""

    id: str
    group: str
    kind: str
    text: str
    unit: str
    expected: str
    tol: float = 0.0


#: Source unit -> the SI unit its values are compared in.
SI_UNIT = {
    "": "",
    "m": "m",
    "ft": "m",
    "mm": "m",
    "in": "m",
    "MPa": "Pa",
    "kPa": "Pa",
    "%": "Euc",
    "Mg/m3": "kg/m3",
    "kg/m3": "kg/m3",
}


@dataclass(frozen=True, slots=True)
class Observed:
    """What a DIGGS file holds, as far as the classes of this suite look.

    Readings are kept once per feature, not once per name of a feature, so the work is
    linear in the size of the file however many names a feature has.
    """

    project_names: frozenset[str]
    #: Feature name -> the keys of the features so named.
    named: dict[str, list[str]]
    #: Feature key -> its total depth in metres (None when it gives none in a length unit).
    totals: dict[str, float | None]
    #: (feature key, procedure, property key) -> (depth in metres, SI value, SI unit),
    #: sorted by depth. A value with no unit has the SI unit "".
    readings: dict[tuple[str, str, str], list[tuple[float, float, str]]]
    #: Feature key -> the names of the feature it sits in (a well in its borehole), for
    #: the scenarios that look (monitoring, since suite 1.0-beta.4).
    parents: dict[str, frozenset[str]] = field(default_factory=dict)
    #: (feature key, procedure, key) -> (depth in metres, text): values DIGGS gives as
    #: words, not numbers (a grout stage's ``stageType``), sorted by depth, for the
    #: scenarios that grade them (``text`` facts; grouting).
    texts: dict[tuple[str, str, str], list[tuple[float, str]]] = field(default_factory=dict)


def _half_last_place(text: str, factor: float) -> float:
    exponent = Decimal(text).as_tuple().exponent
    places = -exponent if isinstance(exponent, int) and exponent < 0 else 0
    # Decimal, not 10.0 ** -places: exact on every platform.
    return float(Decimal(5).scaleb(-places - 1)) * factor


def _number(text: str, unit: str) -> tuple[float, float]:
    factor = SI_FACTOR[unit]
    return float(Decimal(text)) * factor, _half_last_place(text, factor)


def core_facts(dataset: Dataset) -> list[Fact]:
    """The core facts every scenario with a ``locations`` table shares.

    The project's name, each location by name, and each location's total depth.
    """
    out: list[Fact] = []
    project = dataset.table("project").rows[0][1]
    out.append(
        Fact(
            id="core/project",
            group="core",
            kind="project-name",
            shown=f"project named {project!r}",
            text=project,
        )
    )
    locations = dataset.table("locations")
    depth_unit = locations.fields[5].unit
    for row in locations.rows:
        name, total = row[0], row[5]
        out.append(
            Fact(
                id=f"core/{name}",
                group="core",
                kind="location",
                shown=f"location {name!r}",
                feature=name,
            )
        )
        value, tol = _number(total, depth_unit)
        out.append(
            Fact(
                id=f"core/{name}/total-depth",
                group="core",
                kind="total-depth",
                shown=f"total depth {total} {depth_unit} of {name!r}",
                feature=name,
                value=value,
                tol=tol,
                si_unit=SI_UNIT[depth_unit],
            )
        )
    return out


def value_fact(
    scenario: str,
    where: tuple[str, str, str],
    column: str,
    text: str,
    unit: str,
    *,
    procedure: str,
    key: str,
    exact: bool = False,
) -> Fact:
    """A fidelity fact: ``column`` = ``text`` ``unit`` on a location at a depth.

    ``where`` is (location, depth as written, depth unit). ``exact`` is for counts.
    """
    location, depth_text, depth_unit = where
    depth, depth_tol = _number(depth_text, depth_unit)
    value, tol = _number(text, unit)
    shown_unit = f" {unit}" if unit else ""
    return Fact(
        id=f"{scenario}/{location}/{depth_text}/{column}",
        group="fidelity",
        kind="value",
        shown=f"{column} {text}{shown_unit} at {depth_text} {depth_unit} in {location!r}",
        feature=location,
        procedure=procedure,
        key=key,
        depth=depth,
        depth_tol=depth_tol,
        value=value,
        tol=0.0 if exact else tol,
        si_unit=SI_UNIT[unit],
    )


def facts(dataset: Dataset) -> tuple[Fact, ...]:
    """The answer key of an SPT or CPT ``dataset``: core facts, then one per value."""
    out = core_facts(dataset)
    procedure = _PROCEDURE[dataset.scenario]
    if dataset.scenario == "spt":
        table = dataset.table("spt")
        units = {f.name: f.unit for f in table.fields}
        columns: tuple[tuple[str, str], ...] = (
            ("n_value", "n_value"),
            ("penetration", "@totalPenetration"),
            ("hammer_efficiency", "@hammerEfficiency"),
        )
        depth_field = "depth_top"
    else:
        table = dataset.table("cpt_data")
        units = {f.name: f.unit for f in table.fields}
        columns = tuple((n, n) for n in ("tip_resistance", "sleeve_friction", "pore_pressure_u2"))
        depth_field = "depth"
    names = [f.name for f in table.fields]
    for row in table.rows:
        record = dict(zip(names, row, strict=True))
        where = (record["location_id"], record[depth_field], units[depth_field])
        out.extend(
            value_fact(
                dataset.scenario,
                where,
                column,
                record[column],
                units[column],
                procedure=procedure,
                key=key,
                exact=column == "n_value",
            )
            for column, key in columns
        )
    return tuple(out)


@cache
def _length_factor(unit: str) -> float | None:
    """Metres per ``unit``, or None when ``unit`` is not a length."""
    if unit in ("m", "ft", "mm", "in"):
        return SI_FACTOR[unit]
    from pydiggs.units import UnitConverter  # noqa: PLC0415  # reads the unit dictionary once

    converter = UnitConverter()
    return converter.to_base(1.0, unit) if converter.base_unit(unit) == "m" else None


def _crs_factor(model: Model, crs: str | None) -> float | None:
    ref = model.crs.get(crs) if crs else None
    unit = ref.unit if ref is not None else None
    return _length_factor(unit) if unit else None


def _quantity_metres(quantity: Quantity | None, model: Model, crs: str | None) -> float | None:
    if quantity is None:
        return None
    if quantity.si is not None:
        return quantity.si.value if quantity.si.uom == "m" else None
    if quantity.value is None or quantity.uom is not None:
        return None  # a unit the reader could not convert is never read as metres
    factor = _crs_factor(model, crs)
    return quantity.value * factor if factor is not None else None


def _depths(model: Model, table: ResultTable) -> list[float | None]:
    """The depth of every row of ``table`` in metres, where the file gives one."""
    index = next((c for c in table.domain.index if c.name in ("position", "top")), None)
    if index is not None:
        if index.si_factor is not None:
            factor = index.si_factor if index.si_uom == "m" else None
        else:
            factor = None if index.uom else _crs_factor(model, table.domain.crs)
        numbers = [_number_of(v) for v in index.values]
        return [n * factor if n is not None and factor is not None else None for n in numbers]
    single: float | None = None
    if table.extent is not None and table.extent.top is not None:
        single = _quantity_metres(table.extent.top, model, table.extent.lrs)
    elif table.location is not None and table.location.dim == 1:
        factor = _crs_factor(model, table.location.crs)
        single = table.location.coordinates[0] * factor if factor is not None else None
    return [single] * max(table.row_count, 1)


def _number_of(value: object) -> float | None:
    """``value`` as a float when it is a finite number (never a bool), else None."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _feature_key(model: Model, measurement: Measurement) -> str | None:
    key = measurement.feature
    if key is None:
        for sample_key in measurement.samples:
            key = getattr(model.get(sample_key), "feature", None)
            if key:
                break
    return key


#: How far up a feature's parent chain :func:`_foreign_owner` looks. A well in a boring is
#: one step; the limit bounds the work a file of features nested without end can cause.
#: Past it the search is not finished, so no feature is reported as unrelated.
_MAX_PARENTS: Final = 32


def _lrs_owners(model: Model) -> dict[str, frozenset[str]]:
    """Which features own each linear referencing system: ``#<gml:id>`` -> feature keys.

    A feature owns the system the model records for it (:attr:`Feature.lrs`, the first
    one it holds). A system no feature records (a feature's second one, one defined
    outside every feature) has no owner and no entry. One pass over the features.
    """
    owners: dict[str, set[str]] = {}
    for feature in model.features:
        if feature.lrs:
            owners.setdefault(feature.lrs, set()).add(feature.key)
    return {lrs: frozenset(keys) for lrs, keys in owners.items()}


def _foreign_owner(
    model: Model, owners: dict[str, frozenset[str]], srs: str | None, feature: str | None
) -> str | None:
    """The key of the unrelated feature whose linear referencing system ``srs`` names.

    ``feature`` is the key of the feature a position belongs to, and ``owners`` is
    :func:`_lrs_owners` of the model. None, which is the usual answer, when the system
    is the feature's own, or that of a feature up its parent chain (a well in a boring
    may give depths along the boring), or one no feature owns (a feature's second
    system, a project-wide one, a CRS that is not a system of the file), or when the
    feature is not known. Otherwise the system belongs only to features the position
    has nothing to do with, and the first of them by key is returned.

    Only ``pydiggs conformance accept`` asks this. A challenge is graded without it:
    what :func:`observe` reads is part of a suite version.
    """
    if not srs or feature is None:
        return None
    ref = model.crs.get(srs)
    system = f"#{ref.local}" if ref is not None and ref.form == "local" and ref.local else srs
    owned_by = owners.get(system)
    if not owned_by:
        return None
    seen: set[str] = set()
    key: str | None = feature
    while key is not None and key not in seen:
        if key in owned_by:
            return None
        if len(seen) >= _MAX_PARENTS:
            return None  # not searched to the end: no one is called unrelated on a guess
        seen.add(key)
        node = model.get(key)
        key = node.parent if isinstance(node, Feature) else None
    return min(owned_by)


def _depth_system(table: ResultTable) -> str | None:
    """The ``srsName`` the depths of ``table`` are along: the one :func:`_depths` reads by."""
    if any(c.name in ("position", "top") for c in table.domain.index):
        return table.domain.crs
    if table.extent is not None and table.extent.top is not None:
        return table.extent.lrs
    if table.location is not None and table.location.dim == 1:
        return table.location.crs
    return None


def _column_si(column: Column) -> tuple[float, float, str] | None:
    """How a cell of ``column`` becomes SI: factor, offset and SI unit; None if it cannot.

    A column with no unit is a plain number. A column whose unit the reader could not
    convert is left out: its numbers are never compared as if they were SI.
    """
    if column.si_factor is not None:
        return column.si_factor, column.si_offset or 0.0, column.si_uom or ""
    return None if column.uom else (1.0, 0.0, "")


def _null(column: Column) -> float | None:
    """The number ``column`` marks a missing value with (its ``nullValue``), if any."""
    if column.null_value is None:
        return None
    try:
        number = float(column.null_value)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _cell_number(column: Column, cell: object, null: float | None) -> float | None:
    """The number a cell of ``column`` reports, or None when it reports none.

    ``null`` is :func:`_null` of the column. An empty cell, text, and a cell that equals
    the column's declared ``nullValue`` report nothing: DIGGS 3.0.0 lets a property name
    the value "to be interpreted as null" in its data values. A boolean is a number
    (1 or 0) only in a flag column (:data:`FLAG_KEYS`).
    """
    if isinstance(cell, bool):
        return float(cell) if (column.key or column.name) in FLAG_KEYS else None
    number = _number_of(cell)
    return None if number is None or number == null else number


def _filled(column: Column) -> Iterator[bool]:
    """For each cell of ``column``: whether it holds a value.

    An empty cell does not, and neither does one equal to the column's declared
    ``nullValue``, as text or as a number (``-999`` and ``-999.0`` are the same mark).
    """
    text, null = column.null_value, _null(column)
    for cell in column.values:
        if cell is None or cell == "":
            yield False
        elif text is None:
            yield True
        elif isinstance(cell, str):
            yield cell.strip() != text.strip()
        elif isinstance(cell, bool):
            yield True
        else:
            yield _number_of(cell) is None or _number_of(cell) != null


def _param_si(held: object) -> tuple[float, str] | None:
    if not isinstance(held, Quantity):
        return None
    if held.si is not None:
        number, unit = _number_of(held.si.value), held.si.uom
    else:
        number, unit = (None if held.uom else _number_of(held.value)), ""
    return None if number is None else (number, unit)


def _measurement_readings(
    model: Model, measurement: Measurement, placing: _Placing, nulls: bool
) -> list[tuple[str, float, float, str]]:
    """Every numeric result and procedure parameter: (key, depth, SI value, SI unit).

    A procedure parameter applies to every depth the measurement has a row at, so one
    test per drive and one test with a row per drive read the same; ``placing`` bounds
    how many readings that makes. With ``nulls``, a cell that is its column's declared
    ``nullValue`` is not a reading (see :func:`observe`).
    """
    procedure = measurement.procedure
    if procedure is None:
        return []
    out: list[tuple[str, float, float, str]] = []
    row_depths: dict[float, None] = {}
    for table in measurement.results:
        depths = _depths(model, table)
        row_depths.update((d, None) for d in depths if d is not None)
        for column in table.columns:
            how = _column_si(column)
            if how is None:
                continue
            factor, offset, unit = how
            key = column.key or column.name
            null = _null(column) if nulls else None
            for depth, cell in zip(depths, column.values, strict=False):
                # A flag reads as 1 or 0; a boolean anywhere else is not a number.
                value = _cell_number(column, cell, null)
                if value is not None and depth is not None:
                    out.append((key, depth, value * factor + offset, unit))
    params = []
    for param, held in procedure.params.items():
        found = _param_si(held)
        if found is not None:
            params.append(("@" + param, found[0], found[1]))
    out.extend(placing.spread(params, row_depths))
    out.extend(_grading(procedure))
    return out


#: A test's own values (procedure parameters, the torques of a vane test) are placed at
#: each depth the test has a row at. The first value of a test is always placed (one
#: reading per row); at most this many more readings are made that way in one
#: observation. A correct submission needs a few thousand; a file with thousands of such
#: values on a test with thousands of rows is not read past the limit, so the work a
#: file can cause stays linear in its size.
MAX_PLACED: Final = 1_000_000


class _Placing:
    """Places a test's own values at its depths, within :data:`MAX_PLACED` readings."""

    def __init__(self) -> None:
        self.left = MAX_PLACED

    def spread(
        self, values: Iterable[tuple[str, float, str]], depths: Collection[float]
    ) -> Iterator[tuple[str, float, float, str]]:
        """Each distinct (key, SI value, SI unit) of ``values`` at each of ``depths``.

        The first is always placed. A later one that would take the observation past
        the limit, and every value after it, is not: its facts show as missing, as for
        any content not read.
        """
        for index, (key, value, unit) in enumerate(dict.fromkeys(values)):
            if index:
                if len(depths) > self.left:
                    self.left = 0
                    return
                self.left -= len(depths)
            for depth in depths:
                yield key, depth, value, unit


#: Result properties that are flags (true or false), read as 1 or 0.
FLAG_KEYS: Final = frozenset({"non_plastic"})

#: The key a grading curve's points are read under. Their "depth" is the particle size,
#: in metres: a curve is percent passing against size, and the scenarios give one curve
#: per location.
GRADING_KEY: Final = "grading:percent_passing"


def _grading(procedure: Procedure) -> list[tuple[str, float, float, str]]:
    """The points of a particle-size curve: (key, size in metres, passing, unit)."""
    out = []
    # Gradings sit inside a sieve analysis, which sits in the procedure: walk the nested
    # records without recursion, so a deep (untrusted) tree cannot exhaust the stack.
    stack = list(procedure.components)
    while stack:
        component = stack.pop()
        stack.extend(component.components)
        size = _param_si(component.params.get("particleSize"))
        passing = _param_si(component.params.get("percentPassing"))
        if size is not None and passing is not None and size[1] == "m":
            out.append((GRADING_KEY, size[0], passing[0], passing[1]))
    return out


def observe(model: Model, *, nulls: bool = True) -> Observed:
    """Read from ``model`` everything the answer keys of this suite look up.

    With ``nulls`` (the default), a result cell equal to the ``nullValue`` its column
    declares is a missing value, as DIGGS 3.0.0 defines it, and is not read. Every class
    reads a file that way since suite 1.0-beta.3. Suite 1.0-beta.2 read such a cell as a
    value in the SPT, CPT and laboratory scenarios, and a file is graded the same way for
    as long as the suite version is the same: a challenge of that suite is graded with
    ``nulls=False``.
    """
    project_names = frozenset(name for project in model.projects for name in project.names)
    named: dict[str, list[str]] = defaultdict(list)
    totals: dict[str, float | None] = {}
    for feature in model.features:
        totals[feature.key] = _quantity_metres(feature.total_depth, model, feature.lrs)
        for name in dict.fromkeys(feature.names):
            named[name].append(feature.key)
    readings: dict[tuple[str, str, str], list[tuple[float, float, str]]] = defaultdict(list)
    placing = _Placing()
    for measurement in model.measurements:
        feature_key = _feature_key(model, measurement)
        if feature_key is None or measurement.procedure is None:
            continue
        procedure = measurement.procedure.type
        for key, depth, value, unit in _measurement_readings(model, measurement, placing, nulls):
            readings[(feature_key, procedure, key)].append((depth, value, unit))
    for found in readings.values():
        found.sort()
    return Observed(project_names, dict(named), totals, dict(readings))


def _close(a: float, b: float, tol: float) -> bool:
    return abs(a - b) <= max(tol, _REL_TOL * max(abs(a), abs(b)))


def _fmt(value: float, unit: str = "") -> str:
    return f"{value:.9g} {unit}".rstrip()


def _outcome(fact: Fact, status: str, check: str | None = None, got: str | None = None) -> Outcome:
    expected = None
    if check:
        named = fact.kind in ("project-name", "parent", "text")
        expected = fact.text if named else _fmt(fact.value, fact.si_unit)
    return Outcome(fact.id, fact.group, status, fact.shown, check, expected, got)


def _among(fact: Fact, values: list[tuple[float, str]]) -> Outcome:
    """``fact`` against every value the file gives where the fact belongs.

    All of them must agree with the source, in the right kind of unit: a file that holds
    the right value and a wrong one at the same place does not pass.
    """
    if not values:
        return _outcome(fact, "missing", "conformance.fact-missing")
    for value, unit in values:
        given, given_unit = value, unit
        if fact.si_unit == "Euc" and unit == "":
            # A percentage DIGGS writes as a plain number (liquid_limit 48) is a percent.
            given, given_unit = value / 100, "Euc"
        if given_unit != fact.si_unit or not _close(given, fact.value, fact.tol):
            return _outcome(fact, "differs", "conformance.value-differs", _fmt(value, unit))
    return _outcome(fact, "found")


def _at_depth(
    found: list[tuple[float, float, str]], depth: float, tol: float
) -> list[tuple[float, str]]:
    """The readings of a depth-sorted list within ``tol`` of ``depth``."""
    reach = max(tol, _REL_TOL * abs(depth))
    start = bisect_left(found, (depth - reach, -math.inf, ""))
    out = []
    for reading_depth, value, unit in found[start:]:
        if reading_depth > depth + reach:
            break
        out.append((value, unit))
    return out


def _project_name(fact: Fact, seen: Observed) -> Outcome:
    if fact.text in seen.project_names:
        return _outcome(fact, "found")
    got = ", ".join(sorted(seen.project_names)[:5]) or None
    return _outcome(fact, "differs" if got else "missing", "conformance.project-name", got)


def match(fact: Fact, seen: Observed) -> Outcome:
    """Look ``fact`` up in ``seen``."""
    if fact.kind == "project-name":
        return _project_name(fact, seen)
    keys = seen.named.get(fact.feature, [])
    if fact.kind == "location":
        if keys:
            return _outcome(fact, "found")
        return _outcome(fact, "missing", "conformance.fact-missing")
    if fact.kind == "total-depth":
        totals = [seen.totals.get(key) for key in keys]
        return _among(fact, [(total, "m") for total in totals if total is not None])
    if fact.kind in ("parent", "text"):
        return _worded(fact, seen, keys)
    here: list[tuple[float, str]] = []
    # A fact may name several procedures it can be reported under ("A|B"): a water
    # content belongs on a water content test or on a density test.
    for procedure in fact.procedure.split("|"):
        for key in keys:
            found = seen.readings.get((key, procedure, fact.key), [])
            here.extend(_at_depth(found, fact.depth, fact.depth_tol))
    return _judge(fact, here)


def _worded(fact: Fact, seen: Observed, keys: list[str]) -> Outcome:
    """A fact whose value is words: the feature a feature sits in, or a ``text`` fact."""
    if fact.kind == "parent":
        return _in(fact, [seen.parents.get(key, frozenset()) for key in keys])
    return _same_text(fact, _texts_here(fact, seen, keys))


def _texts_here(fact: Fact, seen: Observed, keys: list[str]) -> list[str]:
    """Every text the file gives where ``fact`` belongs: its procedures, keys and depth."""
    reach = max(fact.depth_tol, _REL_TOL * abs(fact.depth))
    here: list[str] = []
    for procedure in fact.procedure.split("|"):
        for key in keys:
            found = seen.texts.get((key, procedure, fact.key), [])
            start = bisect_left(found, (fact.depth - reach, ""))
            for depth, text in found[start:]:
                if depth > fact.depth + reach:
                    break
                here.append(text)
    return here


def _same_text(fact: Fact, here: list[str]) -> Outcome:
    """A ``text`` fact: the file gives the source's words exactly, wherever it gives them.

    The words are compared as they are, letter case included: they are the values of a
    DIGGS enumeration (``descending``, ``grout at surface``), which a schema compares
    exactly too. Every text the file gives at the place must agree. A scenario's reader
    leaves out the white space around a text before it is kept (XML tools commonly leave
    some), so what is compared here is the words themselves.

    Examples:
        >>> fact = Fact("f", "fidelity", "text", "stage type", feature="H", text="ascending")
        >>> seen = Observed(frozenset(), {"H": ["h"]}, {}, {}, texts={})
        >>> match(fact, seen).status
        'missing'
        >>> seen.texts[("h", "", "")] = [(0.0, "ascending")]
        >>> match(fact, seen).status
        'found'
        >>> seen.texts[("h", "", "")].append((0.0, "Ascending"))
        >>> match(fact, seen).got
        'Ascending'
    """
    if not here:
        return _outcome(fact, "missing", "conformance.fact-missing")
    for text in here:
        if text != fact.text:
            return _outcome(fact, "differs", "conformance.value-differs", text)
    return _outcome(fact, "found")


def _in(fact: Fact, parents: list[frozenset[str]]) -> Outcome:
    """A feature that sits in the feature named ``fact.text`` (a well in its borehole).

    Every feature of the fact's name must say so: one placed in another feature, or in
    none, does not pass.
    """
    named = [names for names in parents if names]
    if not named:
        return _outcome(fact, "missing", "conformance.fact-missing")
    for names in named:
        if fact.text not in names:
            got = ", ".join(sorted(names)[:5])
            return _outcome(fact, "differs", "conformance.value-differs", got)
    if len(named) < len(parents):
        return _outcome(fact, "differs", "conformance.value-differs", "none")
    return _outcome(fact, "found")


def _judge(fact: Fact, here: list[tuple[float, str]]) -> Outcome:
    """``fact`` against the readings found where it belongs, by the fact's kind."""
    if fact.kind == "absent":
        return _absent(fact, here)
    if fact.kind == "not-flagged":
        # A flag the source does not raise: absent, or every reading false (0).
        return _absent(fact, [h for h in here if h[0] != 0])
    return _among(fact, here)


def _absent(fact: Fact, here: list[tuple[float, str]]) -> Outcome:
    """A value the source leaves empty: a file that invents one (a zero) is wrong."""
    if not here:
        return _outcome(fact, "found")
    value, unit = here[0]
    return Outcome(
        fact.id,
        fact.group,
        "differs",
        fact.shown,
        "conformance.value-invented",
        "no value",
        _fmt(value, unit),
    )


def _convert(text: str, unit: str, asked: str) -> tuple[str, float]:
    """A source value in the unit a question asks for, and the tolerance of an answer."""
    value = float(Decimal(text)) * SI_FACTOR[unit] / SI_FACTOR[asked]
    half = _half_last_place(text, SI_FACTOR[unit]) / SI_FACTOR[asked]
    # An answer read off a screen is rounded: allow that, but never more than 0.5 %.
    return _fmt(value), max(half, abs(value) * 0.005)


def questions(dataset: Dataset, seed: str) -> tuple[Question, ...]:
    """The questions of the import challenge for ``dataset``.

    They ask for counts, for values at a depth (some in a unit the file does not use),
    for the project's name, and which defect the second file has. Which borings, depths
    and defect are asked about depends on ``seed``.
    """
    rng = Rng(seed + "/questions")
    locations = dataset.table("locations")
    names = locations.column("location_id")
    depth_unit = locations.fields[5].unit
    other_length = "m" if depth_unit == "ft" else "ft"
    out = core_questions(dataset, rng)
    if dataset.scenario == "spt":
        table = dataset.table("spt")
        fields = [f.name for f in table.fields]
        rows = [dict(zip(fields, row, strict=True)) for row in table.rows]
        drive_unit = table.fields[3].unit
        other_drive = "mm" if drive_unit == "in" else "in"
        out.append(
            Question(
                "values.tests",
                "values",
                "count",
                "How many SPT tests does the file hold?",
                "",
                str(len(rows)),
            )
        )
        ordinary = rng.choice([r for r in rows if not r["remark"]])
        woh = rng.choice([r for r in rows if r["remark"] == "Weight of hammer"])
        refusal = rng.choice([r for r in rows if r["remark"] == "Refusal"])
        for label, row in (("n-value", ordinary), ("n-value-low", woh)):
            where = f"at {row['depth_top']} {depth_unit} in {row['location_id']}"
            out.append(
                Question(
                    f"values.{label}",
                    "values",
                    "count",
                    f"What is the SPT N value {where}?",
                    "",
                    row["n_value"],
                    0.0,
                )
            )
        expected, tol = _convert(refusal["penetration"], drive_unit, other_drive)
        where = f"at {refusal['depth_top']} {depth_unit} in {refusal['location_id']}"
        out.append(
            Question(
                "values.penetration",
                "values",
                "number",
                f"What is the total penetration of the test {where}?",
                other_drive,
                expected,
                tol,
            )
        )
        expected, tol = _convert(refusal["depth_top"], depth_unit, other_length)
        out.append(
            Question(
                "values.deepest",
                "values",
                "number",
                f"At what depth is the deepest SPT test in {refusal['location_id']}?",
                other_length,
                expected,
                tol,
            )
        )
        out.append(
            Question(
                "values.hammer-efficiency",
                "values",
                "number",
                f"What is the hammer efficiency in {ordinary['location_id']}?",
                "%",
                ordinary["hammer_efficiency"],
                0.5,
            )
        )
    else:
        table = dataset.table("cpt_data")
        fields = [f.name for f in table.fields]
        rows = [dict(zip(fields, row, strict=True)) for row in table.rows]
        sounding = rng.choice(names)
        mine = [r for r in rows if r["location_id"] == sounding]
        out.append(
            Question(
                "values.readings",
                "values",
                "count",
                f"How many readings does the cone test in {sounding} hold?",
                "",
                str(len(mine)),
            )
        )
        row = rng.choice(mine)
        where = f"at {row['depth']} {depth_unit} in {sounding}"
        expected, tol = _convert(row["tip_resistance"], "MPa", "kPa")
        out.append(
            Question(
                "values.tip-resistance",
                "values",
                "number",
                f"What is the cone resistance qc {where}?",
                "kPa",
                expected,
                tol,
            )
        )
        expected, tol = _convert(row["sleeve_friction"], "kPa", "kPa")
        out.append(
            Question(
                "values.sleeve-friction",
                "values",
                "number",
                f"What is the sleeve friction fs {where}?",
                "kPa",
                expected,
                tol,
            )
        )
        lowest = min(mine, key=lambda r: Decimal(r["pore_pressure_u2"]))
        expected, tol = _convert(lowest["pore_pressure_u2"], "kPa", "kPa")
        out.append(
            Question(
                "values.lowest-u2",
                "values",
                "number",
                f"What is the lowest pore pressure u2 in {sounding}?",
                "kPa",
                expected,
                tol,
            )
        )
        expected, tol = _convert(mine[-1]["depth"], depth_unit, other_length)
        out.append(
            Question(
                "values.deepest",
                "values",
                "number",
                f"At what depth is the last reading in {sounding}?",
                other_length,
                expected,
                tol,
            )
        )
    out.append(defect_question(rng))
    return tuple(out)


def defect_question(rng: Rng) -> Question:
    """The last question of every import challenge: which defect ``defective.xml`` has."""
    choices = ", ".join((*DEFECTS, "none"))
    return Question(
        "robustness.defect",
        "robustness",
        "choice",
        f"defective.xml has one planted defect. Which does your software report? ({choices})",
        "",
        rng.choice(DEFECTS),
    )


def core_questions(dataset: Dataset, rng: Rng) -> list[Question]:
    """The core questions of an import challenge whose dataset has a ``locations`` table."""
    locations = dataset.table("locations")
    names = locations.column("location_id")
    depth_unit = locations.fields[5].unit
    other_length = "m" if depth_unit == "ft" else "ft"
    out = [
        Question(
            "core.project-name",
            "core",
            "text",
            "What is the project's name?",
            "",
            dataset.table("project").rows[0][1],
        ),
        Question(
            "core.locations",
            "core",
            "count",
            "How many borings or soundings does the file hold?",
            "",
            str(len(names)),
        ),
    ]
    chosen = rng.choice(names)
    total = dict(zip(names, locations.column("total_depth"), strict=True))[chosen]
    expected, tol = _convert(total, depth_unit, other_length)
    out.append(
        Question(
            "core.total-depth",
            "core",
            "number",
            f"What is the total depth of {chosen}?",
            other_length,
            expected,
            tol,
        )
    )
    return out
