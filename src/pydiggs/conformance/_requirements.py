# SPDX-FileCopyrightText: Xin Peng and the pyDIGGS contributors
# SPDX-License-Identifier: Apache-2.0

"""What a delivered DIGGS file of one family must hold: the published acceptance requirements.

Every requirement has an id (``accept.*``), a sentence, and the part of DIGGS 3.0.0 or of
its dictionaries it comes from. None is engineering judgement: a requirement says that a
file holds what DIGGS defines for the family (its elements, the properties the DIGGS
dictionary defines for its procedures, the features DIGGS ties them to), never that a value
is plausible or enough.

A family plugs in through :func:`pydiggs.conformance._registry.acceptance`: a family whose
catalogue elements are test procedures gets :func:`test_profile`; a family with its own
shape (piles and driving records, drilling logs, monitoring series, grout stages,
geophysical results) has its own profile here.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Final

from pydiggs.conformance import _facts, _geophysics, _grouting, _piles
from pydiggs.conformance._catalogue import Family
from pydiggs.model import ExtraNode, Feature, Measurement, Model, Other
from pydiggs.model._values import Column

__all__ = [
    "COMMON",
    "Check",
    "Profile",
    "Requirement",
    "defined_properties",
    "geophysics_profile",
    "grouting_profile",
    "method_properties",
    "monitoring_profile",
    "pile_profile",
    "test_profile",
]

#: At most this many failures are listed per requirement (all are counted).
MAX_ITEMS: Final = 200

_PROPERTIES: Final = "properties.xml"
_PILE_PROPERTIES: Final = "codes/pil_properties.xml"
_GROUT_PROPERTIES: Final = "codes/gr_inj_properties.xml"
_GEOPHYSICS_PROPERTIES: Final = "codes/gp_properties.xml"
_DIGGS_NS: Final = "http://diggsml.org/schemas/3"
_GML_NS: Final = "http://www.opengis.net/gml/3.2"


@dataclass(frozen=True, slots=True)
class Requirement:
    """One published requirement: its id, what must hold, and where DIGGS says so."""

    id: str
    text: str
    source: str

    def to_dict(self) -> dict[str, str]:
        """The requirement as plain data."""
        return {"id": self.id, "text": self.text, "source": self.source}


@dataclass(frozen=True, slots=True)
class Check:
    """What one requirement found in a file: how many things held, and the ones that did not.

    ``items`` is (what, message) per failure, at most :data:`MAX_ITEMS`; ``failed`` counts
    them all.
    """

    passed: int
    total: int
    items: tuple[tuple[str, str], ...] = ()
    failed: int = 0


#: A content check: the model read from the file -> what it found.
Checker = Callable[[Model], Check]


@dataclass(frozen=True, slots=True)
class Profile:
    """The requirements of one family, each with its check on a read file."""

    family: Family
    checks: tuple[tuple[Requirement, Checker], ...]

    @property
    def requirements(self) -> tuple[Requirement, ...]:
        """Every requirement of the family, the file-level ones (:data:`COMMON`) first."""
        return (*COMMON, *(requirement for requirement, _ in self.checks))


#: The requirements every family shares; :func:`pydiggs.conformance.accept` checks them.
COMMON: Final = (
    Requirement(
        "accept.diggs-3",
        "The file is a DIGGS 3 document, read to its end within the reader's limits.",
        "DIGGS 3.0.0: the root element Diggs in the namespace http://diggsml.org/schemas/3.",
    ),
    Requirement(
        "accept.valid",
        "The file has no validation error: XML Schema, dictionaries, Schematron business"
        " rules and cross-references (warnings are allowed).",
        "DIGGS 3.0.0 XML Schema (Diggs.xsd), the DIGGS dictionaries (properties, units of"
        " measure, codes) and the DIGGS Schematron rules.",
    ),
)


def _check(failures: list[tuple[str, str]], total: int) -> Check:
    return Check(total - len(failures), total, tuple(failures[:MAX_ITEMS]), len(failures))


def _name(node: Measurement | Feature) -> str:
    return node.name or node.gml_id or node.key


def _feature_name(model: Model, key: str) -> str:
    node = model.get(key)
    return _name(node) if isinstance(node, Feature) else key


# ---------------------------------------------------------------------------- dictionary


@cache
def defined_properties(resource: str, element: str) -> frozenset[str]:
    """The properties a bundled DIGGS dictionary defines for ``element``.

    A property is defined for an element when one of its ``Occurrence`` entries has a
    ``conditionalElementXpath`` that ends in ``diggs:<element>``: on a procedure
    (``ancestor::diggs:measurement//diggs:procedure/diggs:DrivenPenetrationTest``) or on
    an ancestor (``ancestor::diggs:PileDrivingRecord``).

    Examples:
        >>> sorted(defined_properties("properties.xml", "DrivenPenetrationTest"))[:3]
        ['n1_60', 'n60', 'n_value']
    """
    from pydiggs import _xml  # noqa: PLC0415  # lxml loads on demand

    data = resources.files("pydiggs.dictionaries").joinpath(resource).read_bytes()
    root = _xml.parse_bytes(data, None).getroot()
    ending = re.compile(rf"diggs:{re.escape(element)}\s*$")
    found = set()
    gml_id = f"{{{_GML_NS}}}id"
    for definition in root.iter(f"{{{_DIGGS_NS}}}Definition"):
        ident = definition.get(gml_id)
        if not ident:
            continue
        for xpath in definition.iter(f"{{{_DIGGS_NS}}}conditionalElementXpath"):
            if ending.search(xpath.text or ""):
                found.add(ident)
                break
    return frozenset(found)


# ---------------------------------------------------------------------------- test families


def _tests(model: Model, procedures: frozenset[str]) -> list[Measurement]:
    return [m for m in model.measurements if m.procedure and m.procedure.type in procedures]


def _reports(column: Column) -> bool:
    """Whether ``column`` holds a value: a cell neither empty nor its declared nullValue."""
    return any(_facts._filled(column))


def test_profile(family: Family) -> Profile:
    """The requirements of a family whose catalogue elements are DIGGS test procedures."""
    procedures = frozenset(family.elements)
    shown = ", ".join(family.elements)
    which = f"one of {shown}" if len(family.elements) > 1 else shown

    def present(model: Model) -> Check:
        found = bool(_tests(model, procedures))
        failures = [] if found else [("file", f"no test whose procedure is {which}")]
        return _check(failures, 1)

    def located(model: Model) -> Check:
        failures = []
        tests = _tests(model, procedures)
        for test in tests:
            key = _facts._feature_key(model, test)
            if not isinstance(model.get(key) if key else None, Feature):
                failures.append(
                    (
                        _name(test),
                        f"the {test.procedure.type if test.procedure else ''} test names no"
                        " borehole, sounding or other sampling feature in the file, directly"
                        " or through its sample",
                    )
                )
        return _check(failures, len(tests))

    def results(model: Model) -> Check:
        failures = []
        tests = _tests(model, procedures)
        for test in tests:
            procedure = test.procedure.type if test.procedure else ""
            defined = defined_properties(_PROPERTIES, procedure)
            if not any(
                (column.key or column.name) in defined and _reports(column)
                for table in test.results
                for column in table.columns
            ):
                failures.append(
                    (
                        _name(test),
                        f"the {procedure} test reports no value of a property the DIGGS"
                        f" properties dictionary defines for {procedure}",
                    )
                )
        return _check(failures, len(tests))

    def positioned(model: Model) -> Check:
        failures = []
        total = 0
        owners = _facts._lrs_owners(model)
        for test in _tests(model, procedures):
            defined = defined_properties(_PROPERTIES, test.procedure.type if test.procedure else "")
            feature = _facts._feature_key(model, test)
            unplaced = 0
            elsewhere: dict[str, int] = {}  # the other feature -> values along its system
            counted = False
            for table in test.results:
                columns = [c for c in table.columns if (c.key or c.name) in defined]
                if not columns:
                    continue
                depths = _facts._depths(model, table)
                other = _facts._foreign_owner(model, owners, _facts._depth_system(table), feature)
                for column in columns:
                    for index, filled in enumerate(_facts._filled(column)):
                        if not filled:
                            continue
                        counted = True
                        if index >= len(depths) or depths[index] is None:
                            unplaced += 1
                        elif other is not None:
                            elsewhere[other] = elsewhere.get(other, 0) + 1
            total += counted
            found = []
            if unplaced:
                found.append(
                    f"{unplaced} result value(s) have no position along the feature in a"
                    " length unit DIGGS can convert"
                )
            found.extend(
                f"{count} result value(s) are placed along the linear referencing system of"
                f" another feature, {_feature_name(model, other)}, not that of"
                f" {_feature_name(model, feature or '')}, the feature the test was made in"
                for other, count in sorted(elsewhere.items())
            )
            if found:
                failures.append((_name(test), "; ".join(found)))
        return _check(failures, total)

    title = family.title.lower()
    return Profile(
        family,
        (
            (
                Requirement(
                    "accept.present",
                    f"The file holds at least one test of {title}: a measurement whose"
                    f" procedure is {which}.",
                    f"DIGGS 3.0.0 procedure elements {shown} (the suite's class catalogue).",
                ),
                present,
            ),
            (
                Requirement(
                    "accept.located",
                    "Every such test names the sampling feature (borehole, sounding) it was"
                    " made in, directly or through the sample it was made on, and that"
                    " feature is in the file.",
                    "DIGGS 3.0.0 AbstractMeasurementType: samplingFeatureRef and sampleRef;"
                    " SampleType: samplingFeatureRef.",
                ),
                located,
            ),
            (
                Requirement(
                    "accept.result",
                    "Every such test reports at least one value of a property that the DIGGS"
                    " properties dictionary defines for its procedure. A cell that is empty,"
                    " or is the nullValue its property declares, is not a value.",
                    "DIGGS 3.0.0 TestType: outcome (required); DIGGS properties dictionary"
                    " (properties.xml): each property's Occurrence conditionalElementXpath"
                    " naming the procedure.",
                ),
                results,
            ),
            (
                Requirement(
                    "accept.position",
                    "Every such result value is placed along its feature: a depth or"
                    " position in a length unit DIGGS can convert. A depth along a linear"
                    " referencing system is along the feature's own, or that of the"
                    " feature it sits in, never another feature's.",
                    "DIGGS 3.0.0 TestType: outcome holds 'the associated locations that the"
                    " measurement results relate to'; DIGGS units of measure dictionary.",
                ),
                positioned,
            ),
        ),
    )


# ---------------------------------------------------------------------------- drilling logs

#: The element a measurement-while-drilling log's procedure is, and its property dictionary.
_MWD_PROCEDURE: Final = "MWDProcedure"
_MWD_PROPERTIES: Final = "codes/mwd_properties.xml"
#: The MWD dictionary's properties that place a reading (where, when): not drilling channels.
_MWD_PLACES: Final = frozenset({"depth", "time"})


def mwd_profile(family: Family) -> Profile:
    """The requirements of the measurement-while-drilling family.

    A drilling log is a measurement element of its own (``MeasurementWhileDrilling``), not a
    test with one of the catalogue's procedures, and its channels are defined in the DIGGS
    MWD dictionary. DIGGS lets a log be placed by depth or by time, so no position is asked;
    for the same reason the dictionary's ``depth`` and ``time`` are not counted as results.
    """
    elements = frozenset(family.elements)
    shown = ", ".join(family.elements)

    def logs(model: Model) -> list[Measurement]:
        return [m for m in model.measurements if m.element in elements]

    def present(model: Model) -> Check:
        failures = [] if logs(model) else [("file", f"no {shown} measurement")]
        return _check(failures, 1)

    def located(model: Model) -> Check:
        found = logs(model)
        failures = []
        for log in found:
            key = _facts._feature_key(model, log)
            if not isinstance(model.get(key) if key else None, Feature):
                failures.append(
                    (_name(log), "the drilling log names no borehole or sounding in the file")
                )
        return _check(failures, len(found))

    def results(model: Model) -> Check:
        defined = defined_properties(_MWD_PROPERTIES, _MWD_PROCEDURE) - _MWD_PLACES
        found = logs(model)
        message = (
            "the drilling log reports no value of a drilling channel: a property the DIGGS"
            " MWD dictionary defines, other than depth and time"
        )
        failures = [
            (_name(log), message)
            for log in found
            if not any(
                (column.key or column.name) in defined and _reports(column)
                for table in log.results
                for column in table.columns
            )
        ]
        return _check(failures, len(found))

    return Profile(
        family,
        (
            (
                Requirement(
                    "accept.present",
                    f"The file holds at least one drilling log: a {shown} measurement.",
                    f"DIGGS 3.0.0 Core.xsd: the measurement element {shown}.",
                ),
                present,
            ),
            (
                Requirement(
                    "accept.located",
                    "Every drilling log names the borehole or sounding it was recorded in,"
                    " and that feature is in the file.",
                    "DIGGS 3.0.0 AbstractMeasurementType: samplingFeatureRef.",
                ),
                located,
            ),
            (
                Requirement(
                    "accept.result",
                    "Every drilling log reports at least one value of a drilling channel: a"
                    " property that the DIGGS MWD dictionary defines, other than depth and"
                    " time, which say where and when a reading was taken.",
                    "DIGGS 3.0.0 MeasurementWhileDrillingType: outcome (required); DIGGS MWD"
                    " dictionary (mwd_properties.xml): each property's Occurrence"
                    " conditionalElementXpath naming MWDProcedure.",
                ),
                results,
            ),
        ),
    )


# ---------------------------------------------------------------------------- monitoring

#: The measurement element of a monitoring series.
_MONITOR: Final = "Monitor"


def monitoring_profile(family: Family) -> Profile:
    """The requirements of the wells, instruments and monitoring family.

    A monitoring series is a measurement element of its own (``Monitor``), whose results
    are placed by time and whose procedure DIGGS leaves optional. So the profile asks for
    a time per result row where a test profile asks for a depth, and it asks for a
    property of the procedure's dictionary only when the dictionary defines some for
    that procedure (it does for ``WaterLevelMonitoring``).
    """

    def series(model: Model) -> list[Measurement]:
        return [m for m in model.measurements if m.element == _MONITOR]

    def present(model: Model) -> Check:
        failures = [] if series(model) else [("file", f"no {_MONITOR} measurement")]
        return _check(failures, 1)

    def located(model: Model) -> Check:
        found = series(model)
        failures = []
        for monitor in found:
            key = _facts._feature_key(model, monitor)
            if not isinstance(model.get(key) if key else None, Feature):
                failures.append(
                    (
                        _name(monitor),
                        "the monitoring series names no well, borehole, station or other"
                        " sampling feature in the file",
                    )
                )
        return _check(failures, len(found))

    def results(model: Model) -> Check:
        found = series(model)
        failures = []
        for monitor in found:
            procedure = monitor.procedure.type if monitor.procedure else ""
            defined = defined_properties(_PROPERTIES, procedure) if procedure else frozenset()
            columns = [
                column
                for table in monitor.results
                for column in table.columns
                if not defined or (column.key or column.name) in defined
            ]
            if any(_reports(column) for column in columns):
                continue
            what = (
                f"a property the DIGGS properties dictionary defines for {procedure}"
                if defined
                else "any property"
            )
            failures.append((_name(monitor), f"the monitoring series reports no value of {what}"))
        return _check(failures, len(found))

    def timed(model: Model) -> Check:
        failures = []
        total = 0
        for monitor in series(model):
            tables = [t for t in monitor.results if any(_reports(c) for c in t.columns)]
            if not tables:
                continue
            total += 1
            if any(t.domain.shape != "temporal" for t in tables):
                failures.append(
                    (
                        _name(monitor),
                        "the result's time domain does not give one time (or elapsed time)"
                        " for each result row",
                    )
                )
        return _check(failures, total)

    return Profile(
        family,
        (
            (
                Requirement(
                    "accept.present",
                    f"The file holds at least one monitoring series: a {_MONITOR} measurement.",
                    f"DIGGS 3.0.0 Core.xsd: the measurement element {_MONITOR}.",
                ),
                present,
            ),
            (
                Requirement(
                    "accept.located",
                    "Every monitoring series names the well, borehole, station or other"
                    " sampling feature it was recorded in, and that feature is in the file.",
                    "DIGGS 3.0.0 AbstractMeasurementType: samplingFeatureRef.",
                ),
                located,
            ),
            (
                Requirement(
                    "accept.result",
                    "Every monitoring series reports at least one value. Where the DIGGS"
                    " properties dictionary defines properties for the series' procedure (it"
                    " does for WaterLevelMonitoring), the value is of one of them. A cell"
                    " that is empty, or is the nullValue its property declares, is not a"
                    " value.",
                    "DIGGS 3.0.0 MonitorType: outcome (required), procedure (optional); DIGGS"
                    " properties dictionary (properties.xml): each property's Occurrence"
                    " conditionalElementXpath naming the procedure.",
                ),
                results,
            ),
            (
                Requirement(
                    "accept.time",
                    "Every monitoring series that reports a value places its result rows in"
                    " time: its time domain gives one time, or one elapsed time, for each"
                    " row.",
                    "DIGGS 3.0.0 MonitorType: outcome is a TemporalResult, whose timeDomain"
                    " is required (TimePositionList, TimeIntervalList).",
                ),
                timed,
            ),
        ),
    )


# ---------------------------------------------------------------------------- piles


def _pile_records(model: Model) -> list[tuple[str, ExtraNode, list[str]]]:
    """Every PileDrivingRecord: (the activity's name, the record node, the piles it names)."""
    piles = {f.key: f for f in model.features if f.element.endswith("Pile")}
    _, refs = _piles._owners(model, piles)
    budget = _piles._Budget(_piles._MAX_NODES)
    out: list[tuple[str, ExtraNode, list[str]]] = []
    for other in model.others:
        out.extend(
            (other.name or other.gml_id or other.key, node, refs.get(other.key, []))
            for node in _piles._walk(other.extra, budget)
            if _piles._is(node, _piles.RECORD)
        )
    return out


def pile_profile(family: Family) -> Profile:
    """The requirements of the piles and driving records family."""
    pile_elements = tuple(e for e in family.elements if e.endswith("Pile"))
    shown = ", ".join(pile_elements)
    record = _piles.RECORD

    def present(model: Model) -> Check:
        failures = []
        if not any(f.element in pile_elements for f in model.features):
            failures.append(("file", f"no pile: none of {shown}"))
        if not _pile_records(model):
            failures.append(("file", f"no {record}"))
        return _check(failures, 2)

    def belongs(model: Model) -> Check:
        piles = {f.key: f for f in model.features if f.element in pile_elements}
        lrs_owners, _ = _piles._owners(model, piles)
        failures = []
        records = _pile_records(model)
        for activity, node, refs in records:
            # Strict: the activity itself must name the pile (the reader may also place a
            # record by its tip locations' frame; a deliverable must say it).
            if len(refs) != 1 or _piles._pile_of(node, refs, lrs_owners) != refs[0]:
                failures.append(
                    (
                        activity,
                        f"a {record} whose activity names no single pile of the file, or"
                        " whose tip locations are on another pile",
                    )
                )
        return _check(failures, len(records))

    def results(model: Model) -> Check:
        defined = defined_properties(_PILE_PROPERTIES, record)
        budget = _piles._Budget(_piles._MAX_NODES)
        failures = []
        records = _pile_records(model)
        for activity, node, _ in records:
            keys = {r[0] for r in _piles._record_readings(model, node, budget, nulls=True)}
            if not keys & defined:
                failures.append(
                    (
                        activity,
                        f"a {record} with no value of a property the DIGGS pile-driving"
                        f" dictionary defines for {record}, placed at a pile tip depth",
                    )
                )
        return _check(failures, len(records))

    return Profile(
        family,
        (
            (
                Requirement(
                    "accept.present",
                    f"The file holds at least one pile ({shown}) and at least one {record}.",
                    "DIGGS 3.0.0 DeepFoundation.xsd: the pile elements and PileDrivingRecord.",
                ),
                present,
            ),
            (
                Requirement(
                    "accept.located",
                    f"Every {record} belongs to one pile of the file: the PileDrivingActivity"
                    " that holds it names that pile, and its tip locations are on no other pile.",
                    "DIGGS 3.0.0 PileDrivingActivityType ('the process of installing a pile by"
                    " driving'): samplingFeatureRef, exactly one"
                    " (AbstractConstructionActivityType).",
                ),
                belongs,
            ),
            (
                Requirement(
                    "accept.result",
                    f"Every {record} reports at least one value of a property the DIGGS"
                    f" pile-driving dictionary defines for {record}, at a pile tip depth. A"
                    " cell that is empty, or is the nullValue its property declares, is not"
                    " a value.",
                    "DIGGS pile-driving dictionary (pil_properties.xml): Occurrence"
                    f" conditionalElementXpath ancestor::diggs:{record}; DIGGS 3.0.0"
                    " PileDrivingRecord pileTipLocation.",
                ),
                results,
            ),
        ),
    )


# ---------------------------------------------------------------------------- grouting


def _activities(model: Model) -> list[tuple[str, Other]]:
    """Every ``LinearGroutingActivity``: (its name, the activity)."""
    return [
        (other.name or other.gml_id or other.key, other)
        for other in model.others
        if other.element == _grouting.ACTIVITY
    ]


def _grout_stages(model: Model, budget: _piles._Budget) -> list[tuple[str, ExtraNode]]:
    """Every ``GroutStage`` of a ``LinearGroutingActivity``: (the activity's name, the stage).

    ``budget`` is the one budget of the check that asks: everything the check looks at
    is charged to it, so the work of a check is bounded however the file is shaped.
    """
    return [
        (name, stage)
        for name, activity in _activities(model)
        for stage in _grouting.stages(activity.extra, budget)
    ]


def _stage_reports(stage: ExtraNode, defined: frozenset[str], budget: _piles._Budget) -> bool:
    """Whether a ``GroutStage`` reports a value: a measure of its own, or a logged value.

    A measure is one of the stage's own elements with a number in a unit DIGGS can
    convert (its take, an injection pressure, its Lugeon value). A logged value is a
    cell of its ``InjectionTimeSeries`` that holds a number of a property in ``defined``
    and is not the ``nullValue`` its property declares. Where the stage is does not
    matter here (``accept.position`` asks that). Every node and cell looked at is charged
    to ``budget``.
    """
    measures = {"@" + local for local in _grouting.MEASURES}
    values, _texts = _grouting.stage_content(stage, budget)
    if any(key in measures for key, _, _ in values):
        return True
    for holder in stage.children:
        if not budget.spend():
            return False
        series = (
            _piles._child(holder, _grouting.SERIES)
            if _piles._is(holder, "injectionTimeSeries")
            else None
        )
        result = _piles._path(series, "results", "ResultSet")
        if result is None:
            continue
        columns = _piles._columns(result, budget)
        for row in _piles._rows(_piles._child(result, "dataValues")):
            for (key, _uom, null), cell in zip(columns, row, strict=False):
                if not budget.spend():
                    return False
                number = _piles._float(cell)
                if key in defined and number is not None and number != null:
                    return True
    return False


def grouting_profile(family: Family) -> Profile:
    """The requirements of the grouting family: stage grouting along a hole.

    A grouting record is a construction activity (``LinearGroutingActivity``), not a
    test, so its stages are asked for where a test profile asks for tests: each in its
    hole, placed along it, and reporting a value.
    """
    activity, stage = _grouting.ACTIVITY, _grouting.STAGE

    def present(model: Model) -> Check:
        found = _grout_stages(model, _piles._Budget(_piles._MAX_NODES))
        failures = [] if found else [("file", f"no {activity} with a {stage}")]
        return _check(failures, 1)

    def located(model: Model) -> Check:
        holes = _grouting._holes(model)
        found = _activities(model)
        failures = [
            (name, f"the {activity} names no single borehole or other sampling feature of the file")
            for name, other in found
            if len(holes.get(other.key, [])) != 1
        ]
        return _check(failures, len(found))

    def results(model: Model) -> Check:
        defined = defined_properties(_GROUT_PROPERTIES, stage)
        budget = _piles._Budget(_piles._MAX_NODES)
        found = _grout_stages(model, budget)
        failures = [
            (
                name,
                f"a {stage} that reports no value: no measure of its own (take, injection"
                " pressure, Lugeon value) and no value in its injection log of a property"
                f" the DIGGS grout injection dictionary defines for {stage}",
            )
            for name, node in found
            if not _stage_reports(node, defined, budget)
        ]
        return _check(failures, len(found))

    def positioned(model: Model) -> Check:
        budget = _piles._Budget(_piles._MAX_NODES)
        holes = _grouting._holes(model)
        owners = _facts._lrs_owners(model)
        failures = []
        # Every stage is found first, as the other checks find them: reading a stage
        # is charged to the same budget, and must not leave later stages unseen.
        found: list[tuple[str, str | None, ExtraNode]] = []
        for name, other in _activities(model):
            # The hole is the one feature the activity names (``accept.located`` asks
            # for it); without it there is no hole to compare a stage's system with.
            named = holes.get(other.key, [])
            hole = named[0] if len(named) == 1 else None
            found.extend((name, hole, node) for node in _grouting.stages(other.extra, budget))
        for name, hole, node in found:
            if _grouting.stage_of(model, node, budget) is None:
                failures.append(
                    (
                        name,
                        f"a {stage} with no stageInterval along its hole in a length"
                        " unit DIGGS can convert",
                    )
                )
                continue
            # The system named on the coordinates themselves comes before the one on
            # the extent that holds them, as when the file is read.
            extent = _piles._path(node, "stageInterval", "LinearExtent")
            pos_list = _piles._path(extent, "gml:posList")
            srs = (pos_list.attrs.get("srsName") if pos_list is not None else None) or (
                extent.attrs.get("srsName") if extent is not None else None
            )
            owner = _facts._foreign_owner(model, owners, srs, hole)
            if owner is not None:
                failures.append(
                    (
                        name,
                        f"a {stage} whose stageInterval is along the linear referencing"
                        f" system of another feature, {_feature_name(model, owner)}, not"
                        f" that of {_feature_name(model, hole or '')}, the hole the"
                        f" {activity} names",
                    )
                )
        return _check(failures, len(found))

    return Profile(
        family,
        (
            (
                Requirement(
                    "accept.present",
                    f"The file holds at least one {activity} with at least one {stage}.",
                    f"DIGGS 3.0.0 Grouting.xsd: {activity} and its groutStage ({stage}).",
                ),
                present,
            ),
            (
                Requirement(
                    "accept.located",
                    f"Every {activity} names the borehole or other sampling feature it was"
                    " done in, and that feature is in the file.",
                    "DIGGS 3.0.0 AbstractConstructionActivityType: samplingFeatureRef,"
                    " exactly one.",
                ),
                located,
            ),
            (
                Requirement(
                    "accept.result",
                    f"Every {stage} reports at least one value: a measure of its own (its"
                    " take, an injection pressure, its Lugeon value) in a unit DIGGS can"
                    " convert, or a value in its injection log of a property the DIGGS grout"
                    f" injection dictionary defines for {stage}. A cell that is empty, or is"
                    " the nullValue its property declares, is not a value.",
                    f"DIGGS 3.0.0 {stage}Type; DIGGS grout injection dictionary"
                    " (gr_inj_properties.xml): Occurrence conditionalElementXpath"
                    f" ancestor::diggs:{stage}.",
                ),
                results,
            ),
            (
                Requirement(
                    "accept.position",
                    f"Every {stage} is placed along its hole: its stageInterval gives a top"
                    " and a base in a length unit DIGGS can convert, along the hole's own"
                    " linear referencing system or that of the feature the hole sits in,"
                    " never another feature's.",
                    f"DIGGS 3.0.0 {stage}Type: stageInterval ('the depth interval for the"
                    " stage (measured along the centerline of the borehole), where the grout"
                    " material was emplaced'); DIGGS units of measure dictionary.",
                ),
                positioned,
            ),
        ),
    )


# ---------------------------------------------------------------------------- geophysics

#: How a condition of the geophysics dictionary ends when it names a processing's method.
_BY_METHOD: Final = re.compile(
    r"diggs:GeophysicalProcessing/diggs:geophysicalMethod\[text\(\)=\"([^\"]*)\"\]\s*$"
)


@cache
def _properties_by_method() -> dict[str, frozenset[str]]:
    """Geophysical method -> the properties the DIGGS geophysics dictionary defines for it."""
    from pydiggs import _xml  # noqa: PLC0415  # lxml loads on demand

    data = resources.files("pydiggs.dictionaries").joinpath(_GEOPHYSICS_PROPERTIES).read_bytes()
    root = _xml.parse_bytes(data, None).getroot()
    found: dict[str, set[str]] = {}
    gml_id = f"{{{_GML_NS}}}id"
    for definition in root.iter(f"{{{_DIGGS_NS}}}Definition"):
        ident = definition.get(gml_id)
        if not ident:
            continue
        for xpath in definition.iter(f"{{{_DIGGS_NS}}}conditionalElementXpath"):
            named = _BY_METHOD.search(xpath.text or "")
            if named:
                found.setdefault(named.group(1), set()).add(ident)
    return {method: frozenset(keys) for method, keys in found.items()}


def method_properties(method: str) -> frozenset[str]:
    """The properties the DIGGS geophysics dictionary defines for a geophysical method.

    A property is defined for a method when one of its ``Occurrence`` entries has a
    ``conditionalElementXpath`` that ends in the ``geophysicalMethod`` of a
    ``GeophysicalProcessing`` with that text. The dictionary names most methods
    differently from the DIGGS 3.0.0 schema; a method only the schema names has no
    property here.

    Examples:
        >>> sorted(method_properties("borehole seismic surface source"))
        ['TT', 'TWT', 'shear_velocity']
        >>> method_properties("multichannel analysis of surface waves (MASW)")
        frozenset()
    """
    return _properties_by_method().get(method, frozenset())


def _method_of(test: Measurement) -> str:
    """The method the processing of ``test`` names ("" when it names none)."""
    held = test.procedure.params.get("geophysicalMethod") if test.procedure else None
    return held.strip() if isinstance(held, str) else ""


def geophysics_profile(family: Family) -> Profile:
    """The requirements of the geophysics family: processed results, placed along a feature.

    DIGGS keeps the field data of a survey in files it only refers to, so a
    ``GeophysicalFieldSurvey`` reports no value itself. What a file can report is the
    processed result: a test whose procedure is a ``GeophysicalProcessing``. Its
    properties are in the geophysics dictionary, each defined for named methods, not in
    the dictionary a test profile looks in; so the family has its own profile, which
    asks of such a test what a test profile asks of any test.
    """
    survey, processing = _geophysics.SURVEY, _geophysics.PROCESSING

    def processed(model: Model) -> list[Measurement]:
        return [m for m in model.measurements if _geophysics.is_processed(m)]

    def present(model: Model) -> Check:
        failures = (
            [] if processed(model) else [("file", f"no test whose procedure is {processing}")]
        )
        return _check(failures, 1)

    def located(model: Model) -> Check:
        found = processed(model)
        failures = []
        for test in found:
            key = _facts._feature_key(model, test)
            if not isinstance(model.get(key) if key else None, Feature):
                failures.append(
                    (
                        _name(test),
                        "the test names no borehole, trackline or other sampling feature in"
                        " the file",
                    )
                )
        return _check(failures, len(found))

    def results(model: Model) -> Check:
        failures = []
        tests = processed(model)
        for test in tests:
            method = _method_of(test)
            defined = method_properties(method)
            if not any(
                (column.key or column.name) in defined and _reports(column)
                for table in test.results
                for column in table.columns
            ):
                message = (
                    "the test reports no value of a property the DIGGS geophysics"
                    f" dictionary defines for the method {method!r}"
                    if defined
                    else "the DIGGS geophysics dictionary defines no property for the"
                    f" method {method!r}, so the test can report no value of one"
                )
                failures.append((_name(test), message))
        return _check(failures, len(tests))

    def positioned(model: Model) -> Check:
        failures = []
        total = 0
        owners = _facts._lrs_owners(model)
        for test in processed(model):
            defined = method_properties(_method_of(test))
            feature = _facts._feature_key(model, test)
            unplaced = 0
            elsewhere: dict[str, int] = {}  # the other feature -> values along its system
            counted = False
            for table in test.results:
                columns = [c for c in table.columns if (c.key or c.name) in defined]
                if not columns:
                    continue
                depths = _facts._depths(model, table)
                other = _facts._foreign_owner(model, owners, _facts._depth_system(table), feature)
                for column in columns:
                    for index, filled in enumerate(_facts._filled(column)):
                        if not filled:
                            continue
                        counted = True
                        if index >= len(depths) or depths[index] is None:
                            unplaced += 1
                        elif other is not None:
                            elsewhere[other] = elsewhere.get(other, 0) + 1
            total += counted
            found = []
            if unplaced:
                found.append(
                    f"{unplaced} result value(s) have no position along the feature in a"
                    " length unit DIGGS can convert"
                )
            found.extend(
                f"{count} result value(s) are placed along the linear referencing system of"
                f" another feature, {_feature_name(model, other)}, not that of"
                f" {_feature_name(model, feature or '')}, the feature the test was made in"
                for other, count in sorted(elsewhere.items())
            )
            if found:
                failures.append((_name(test), "; ".join(found)))
        return _check(failures, total)

    return Profile(
        family,
        (
            (
                Requirement(
                    "accept.present",
                    "The file holds at least one set of processed geophysical results: a test"
                    f" whose procedure is a {processing}. A {survey} alone holds none: DIGGS"
                    " keeps a survey's field data in the files it refers to.",
                    f"DIGGS 3.0.0 Geophysics.xsd: the procedure {processing}, and the"
                    f" dataPackage of a {survey}'s outcome.",
                ),
                present,
            ),
            (
                Requirement(
                    "accept.located",
                    "Every such test names the sampling feature (borehole, trackline) its"
                    " results are along, and that feature is in the file.",
                    "DIGGS 3.0.0 AbstractMeasurementType: samplingFeatureRef.",
                ),
                located,
            ),
            (
                Requirement(
                    "accept.result",
                    "Every such test reports at least one value of a property that the DIGGS"
                    " geophysics dictionary defines for the geophysical method its"
                    " processing names. A cell that is empty, or is the nullValue its"
                    " property declares, is not a value.",
                    "DIGGS 3.0.0 TestType: outcome (required); DIGGS geophysics dictionary"
                    " (gp_properties.xml): each property's Occurrence conditionalElementXpath"
                    f" naming the geophysicalMethod of a {processing}.",
                ),
                results,
            ),
            (
                Requirement(
                    "accept.position",
                    "Every such result value is placed along its feature: a depth or"
                    " position in a length unit DIGGS can convert. A depth along a linear"
                    " referencing system is along the feature's own, or that of the"
                    " feature it sits in, never another feature's.",
                    "DIGGS 3.0.0 TestType: outcome holds 'the associated locations that the"
                    " measurement results relate to'; DIGGS units of measure dictionary.",
                ),
                positioned,
            ),
        ),
    )
