# SPDX-FileCopyrightText: Xin Peng and the pyDIGGS contributors
# SPDX-License-Identifier: Apache-2.0

"""Stage grouting: grout holes, their stages and injection logs, a scenario of the suite.

A seeded, synthetic curtain of two or three grout holes, rock or permeation grouting,
each grouted in three to five stages. For every stage the grouting record states its top
and base, whether the hole was grouted descending or ascending, the highest and lowest
injection pressure, when the injection started and ended, what ended it, the grout take
and the Lugeon value of the water test before it; and the injection log of the stage, a
reading every one, two or five minutes of the grout flow, the grout pressure and the
cumulative take. Each hole states its grouting interval and the total volume of grout it
took. The data is written for the suite and is not from any project. Every value is
carried as the grouting record states it: the suite works out no Lugeon value, no take
per metre, no GIN value and no total, and checks no value against another.

Traps a correct exporter passes without noticing: a hole name with a space; depths in
feet, pressures in psi and volumes in US gallons for about half the seeds, metres, bar
and litres for the others; times in UTC (``Z``) for about half the seeds and with an
offset from UTC for the others (a time is an instant, so dropping or changing the offset
moves every reading); one stage that took no grout at all (refusal), whose take of 0 is a
real zero, as are its flows; one stage with no water test, whose Lugeon value stays empty;
one stage whose pump stopped for a while (an exporter must not fill the stop with
readings that were never taken); one stage ended by grout at the surface.

DIGGS 3.0.0 shapes the file: each hole is a ``Borehole`` with its linear referencing
system, and its grouting is one ``LinearGroutingActivity`` that names it
(``samplingFeatureRef``, exactly one) with its ``groutingType`` (``Rock`` or
``Permeation``), its ``groutingInterval`` and one ``groutStage`` per stage. A
``GroutStage`` holds the stage's ``stageInterval`` along the hole and the values the
record states for it; its injection log is an ``InjectionTimeSeries``, a temporal result
(a ``timeDomain`` with one ``xs:dateTime`` per reading, and the results), whose columns
are the grout injection dictionary's ``grout_flow``, ``grout_pressure`` and ``take``
(``gr_inj_properties.xml``). The Lugeon value is on the stage only: DIGGS 3.0.0 gives the
``waterLugeonValue`` of an ``InjectionTimeSeries`` a measure type the Lugeon unit is not
valid for.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, replace
from decimal import Decimal
from itertools import pairwise
from typing import Final

from lxml import etree

from pydiggs.conformance import _facts
from pydiggs.conformance._facts import Fact, Observed, Question
from pydiggs.conformance._monitoring import (
    _NSMAP,
    _SCHEMA_LOCATION,
    _ZONES,
    _minutes,
    _series_readings,
    _stamp,
    _utc,
    _zone_minutes,
    _zone_of,
    instant,
)
from pydiggs.conformance._piles import (
    _MAX_NODES,
    _add,
    _Budget,
    _child,
    _float,
    _is,
    _path,
    _place,
    _qname,
    _records,
    _to_si,
    _units,
)
from pydiggs.conformance._rng import Rng
from pydiggs.conformance._scenario import Dataset, Field, Table, _fixed, _locations, _project
from pydiggs.model import ExtraNode, Model, Other

__all__ = [
    "ACTIVITY",
    "CHANNELS",
    "SCENARIO",
    "SERIES",
    "STAGE",
    "build",
    "facts",
    "observe",
    "questions",
    "reference_xml",
]

#: The scenario's name, as a :class:`Dataset` states it.
SCENARIO: Final = "grouting"
#: The DIGGS element of a hole's grouting, and what its own values are observed under.
ACTIVITY: Final = "LinearGroutingActivity"
#: The DIGGS element of a stage, and what a stage's values are observed under, at its top.
STAGE: Final = "GroutStage"
#: The DIGGS element of a stage's injection log, and what its readings are observed under,
#: at their instant.
SERIES: Final = "InjectionTimeSeries"

#: Injection log column -> what it holds. Each column's name is its key in the DIGGS grout
#: injection dictionary, which defines it for a ``GroutStage``.
CHANNELS: Final = {
    "grout_flow": "Grout flow at the reading",
    "grout_pressure": "Grout pressure at the reading",
    "take": "Grout injected in the stage up to the reading (cumulative take)",
}
#: Stage-table column -> the key its value is observed under (a stage's own element).
_STAGE_VALUES: Final = (
    ("stage_base", "@stageBase"),
    ("max_pressure", "@maxInjectionPressure"),
    ("min_pressure", "@minInjectionPressure"),
    ("grout_take", "@totalGroutTake"),
    ("lugeon", "@waterLugeonValue"),
)
#: Stage-table column -> the key its time is observed under.
_STAGE_TIMES: Final = (("start_time", "@startTimeFilling"), ("end_time", "@endTime"))
#: Stage-table column -> the key its words are observed under.
_STAGE_TEXTS: Final = (("stage_type", "@stageType"), ("terminated_by", "@injectionTerminatedBy"))
#: The stage's own elements whose numbers are read (keyed ``"@<element>"``), its times
#: and its words.
MEASURES: Final = (
    "maxInjectionPressure",
    "minInjectionPressure",
    "totalGroutTake",
    "waterLugeonValue",
)
_STAGE_INSTANTS: Final = ("startTimeFilling", "startTimePressurizing", "endTime")
_STAGE_WORDS: Final = ("stageType", "injectionTerminatedBy")
#: Keys of a hole's grouting interval.
INTERVAL_TOP: Final = "@groutingIntervalTop"
INTERVAL_BASE: Final = "@groutingIntervalBase"

_DIGGS: Final = "http://diggsml.org/schemas/3"
_GML: Final = "http://www.opengis.net/gml/3.2"
_GR_INJ: Final = "https://diggsml.org/def/codes/DIGGS/0.1/gr_inj_properties.xml"
#: Source unit -> (factor to SI, SI unit). Exact by definition: the international foot,
#: pound-force and inch, the US gallon (231 cubic inches), and the Lugeon unit (one litre
#: per minute per metre of stage under one megapascal).
_SI: Final = {
    "": (1.0, ""),
    "m": (1.0, "m"),
    "ft": (0.3048, "m"),
    "bar": (1e5, "Pa"),
    "psi": (float(Decimal("0.45359237") * Decimal("9.80665") / Decimal("0.0254") ** 2), "Pa"),
    "L": (0.001, "m3"),
    "gal[US]": (0.003785411784, "m3"),
    "L/min": (float(Decimal("0.001") / 60), "m3/s"),
    "gal[US]/min": (float(Decimal("0.003785411784") / 60), "m3/s"),
    "Lu": (float(Decimal("0.001") / 60 / Decimal(10) ** 6), "m2/(Pa.s)"),
}
#: Source unit -> the other unit a question asks for it in.
_ASKED: Final = {
    "m": "ft",
    "ft": "m",
    "bar": "psi",
    "psi": "bar",
    "L": "gal[US]",
    "gal[US]": "L",
    "L/min": "gal[US]/min",
    "gal[US]/min": "L/min",
}
#: What ends an ordinary stage, as DIGGS 3.0.0 names it (``TerminationCriteriaEnumType``).
_ENDINGS: Final = (
    "GIN value (pressure x volume limit)",
    "grout volume limit",
    "pressure limit, measured at gauge",
    "apparent lugeon",
)
REFUSAL: Final = "pressure limit"
SURFACE: Final = "grout at surface"
#: Minutes between two readings of an injection log.
_INTERVALS: Final = (1, 2, 5)


# --- the dataset ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _System:
    """The units of one dataset and the ranges its numbers are drawn from."""

    length: str
    pressure: str
    volume: str
    flow: str
    #: Stage lengths, in the length unit.
    stages: tuple[Decimal, ...]
    #: First stage top: step, and the lowest and highest count of steps.
    top: tuple[Decimal, int, int]
    #: The hole runs on below the last stage: lowest and highest count of top steps.
    sump: tuple[int, int]
    #: Highest pressure of a stage, in units of the last place: lowest, highest, places.
    pressure_span: tuple[int, int, int]
    #: First flow of a stage, in units of the last place: lowest, highest, places.
    flow_span: tuple[int, int, int]
    #: Places of a volume.
    volume_places: int


_METRIC: Final = _System(
    "m",
    "bar",
    "L",
    "L/min",
    (Decimal(3), Decimal(5)),
    (Decimal("0.5"), 6, 24),
    (1, 4),
    (50, 250, 1),
    (100, 600, 1),
    1,
)
_IMPERIAL: Final = _System(
    "ft",
    "psi",
    "gal[US]",
    "gal[US]/min",
    (Decimal(10), Decimal(15)),
    (Decimal(1), 10, 40),
    (2, 6),
    (70, 360, 0),
    (250, 1500, 2),
    2,
)


@dataclass(frozen=True, slots=True)
class _Plan:
    """What is special about one stage: the traps the dataset puts on it."""

    refusal: bool = False
    surface: bool = False
    stop: bool = False
    dry: bool = False


def _scaled(value: int, places: int) -> Decimal:
    return Decimal(value).scaleb(-places)


def _log(
    rng: Rng, system: _System, start: int, interval: int, plan: _Plan
) -> tuple[list[tuple[int, str, str, str]], str, str]:
    """The injection log of one stage: (minutes, flow, pressure, take) per reading.

    Also the stage's highest and lowest pressure. The pressure climbs towards the highest
    and the flow falls, as a stage is brought to its end; the take is the cumulative
    volume the logger reports. A refusal stage takes nothing: every flow and take is 0.
    A stopped pump leaves no reading for two to five intervals.
    """
    low, high, places = system.pressure_span
    peak = rng.integer(low, high)
    pressure = rng.integer(peak // 5, peak // 2)
    lowest = pressure
    count = rng.integer(3, 5) if plan.refusal else rng.integer(6, 16)
    stop_at = rng.integer(2, count - 3) if plan.stop else -1
    f_low, f_high, f_places = system.flow_span
    flow = 0 if plan.refusal else rng.integer(f_low, f_high)
    take = Decimal(0)
    minutes = start
    rows: list[tuple[int, str, str, str]] = []
    for i in range(count):
        if i:
            minutes += interval * (rng.integer(3, 6) if i == stop_at + 1 else 1)
            rise = max(1, (peak - pressure) // max(1, count - i))
            pressure = min(peak, pressure + rng.integer(1, rise + 1))
            if not plan.refusal:
                flow = max(f_low // 10, flow - rng.integer(0, max(1, flow // 6)))
                take += _scaled(flow, f_places) * interval
        rows.append(
            (
                minutes,
                _fixed(_scaled(flow, f_places), f_places),
                _fixed(_scaled(pressure, places), places),
                _fixed(take, system.volume_places),
            )
        )
    return rows, _fixed(_scaled(peak, places), places), _fixed(_scaled(lowest, places), places)


def _plans(rng: Rng, stages: list[tuple[str, int]]) -> dict[tuple[str, int], _Plan]:
    """Four different stages of the dataset, one per trap."""
    pool = list(stages)
    refusal, surface, stop, dry = (pool.pop(rng.integer(0, len(pool) - 1)) for _ in range(4))
    return {
        refusal: _Plan(refusal=True),
        surface: _Plan(surface=True),
        stop: _Plan(stop=True),
        dry: _Plan(dry=True),
    }


def _lugeon(rng: Rng, plan: _Plan) -> str:
    if plan.dry:
        return ""
    return _fixed(_scaled(rng.integer(1, 9) if plan.refusal else rng.integer(5, 250), 1), 1)


def _ending(rng: Rng, plan: _Plan) -> str:
    if plan.refusal:
        return REFUSAL
    return SURFACE if plan.surface else rng.choice(_ENDINGS)


def _hole_stages(rng: Rng, system: _System) -> list[tuple[Decimal, Decimal]]:
    step, fewest, most = system.top
    length = rng.choice(system.stages)
    top = step * rng.integer(fewest, most)
    count = rng.integer(3, 5)
    return [(top + length * i, top + length * (i + 1)) for i in range(count)]


def build(seed_stream: str, token: str) -> Dataset:
    """The grouting dataset for ``seed_stream``; the same arguments give the same data.

    Examples:
        >>> data = build("1.0-beta.4|grouting|demo", "ABC123")
        >>> [t.name for t in data.tables]
        ['project', 'locations', 'holes', 'stages', 'injection']
        >>> data == build("1.0-beta.4|grouting|demo", "ABC123")
        True
    """
    rng = Rng(seed_stream)
    system = _IMPERIAL if rng.integer(0, 1) == 1 else _METRIC
    zone = rng.choice(_ZONES)
    interval = rng.choice(_INTERVALS)
    number = rng.integer(1, 60)
    names = (f"GH-{number:02d}", f"GH {number + 1}", f"GH-{number + 2}A")[: rng.integer(2, 3)]
    located = _locations(rng.fork("loc"), names, "borehole", system.length)
    shapes = {name: _hole_stages(rng.fork("stages/" + name), system) for name in names}
    plans = _plans(
        rng.fork("plans"), [(name, i) for name in names for i in range(len(shapes[name]))]
    )
    # From 2023 to 2025; each hole is started on a day of its own, between 07:00 and
    # 10:00 local time (the time the offset of the tables names).
    day = rng.integer(3 * 365, 6 * 365)
    shift = _zone_minutes(zone) or 0
    holes: list[tuple[str, ...]] = []
    stages: list[tuple[str, ...]] = []
    injection: list[tuple[str, ...]] = []
    totals: dict[str, str] = {}
    for n, name in enumerate(names):
        here = rng.fork("hole/" + name)
        kind = here.choice(("Rock", "Permeation"))
        order = here.choice(("descending", "ascending"))
        minutes = (day + 2 * n) * 1440 + here.integer(28, 40) * 15 - shift
        rows_of: dict[int, tuple[str, ...]] = {}
        logs: list[tuple[str, ...]] = []
        total = Decimal(0)
        sequence = list(range(len(shapes[name])))
        for i in sequence if order == "descending" else reversed(sequence):
            plan = plans.get((name, i), _Plan())
            stage_rng = here.fork(f"stage/{i}")
            top, base = shapes[name][i]
            log, peak, lowest = _log(stage_rng, system, minutes, interval, plan)
            total += Decimal(log[-1][3])
            rows_of[i] = (
                name,
                _fixed(top, 2),
                _fixed(base, 2),
                order,
                peak,
                lowest,
                _stamp(log[0][0], zone),
                _stamp(log[-1][0], zone),
                str(interval),
                _ending(stage_rng, plan),
                log[-1][3],
                _lugeon(stage_rng, plan),
            )
            logs.extend((name, _fixed(top, 2), _stamp(m, zone), *values) for m, *values in log)
            minutes = log[-1][0] + stage_rng.integer(4, 18) * 5
        stages.extend(rows_of[i] for i in sequence)
        injection.extend(logs)
        first, last = shapes[name][0][0], shapes[name][-1][1]
        totals[name] = _fixed(last + system.top[0] * here.integer(*system.sump), 2)
        holes.append(
            (name, kind, _fixed(first, 2), _fixed(last, 2), _fixed(total, system.volume_places))
        )
    fields = (*located.fields, Field("total_depth", system.length, "Final depth of the hole"))
    locations = Table(located.name, fields, tuple((*r, totals[r[0]]) for r in located.rows))
    return Dataset(
        SCENARIO,
        token,
        (
            _project(rng.fork("proj"), token),
            locations,
            _holes_table(holes, system),
            _stages_table(stages, system),
            _injection_table(injection, system),
        ),
    )


def _holes_table(rows: list[tuple[str, ...]], system: _System) -> Table:
    return Table(
        "holes",
        (
            Field("location_id", "", "The grout hole"),
            Field("grouting_type", "", "Rock or Permeation, as DIGGS names it (groutingType)"),
            Field(
                "interval_top",
                system.length,
                "Top of the grouted interval of the hole (groutingInterval)",
            ),
            Field(
                "interval_base",
                system.length,
                "Base of the grouted interval of the hole (groutingInterval)",
            ),
            Field(
                "total_grout_volume",
                system.volume,
                "Total volume of grout the hole took, as the grouting record states it"
                " (totalGroutVolumeAtFeature)",
            ),
        ),
        tuple(rows),
    )


def _stages_table(rows: list[tuple[str, ...]], system: _System) -> Table:
    return Table(
        "stages",
        (
            Field("location_id", "", "The grout hole"),
            Field("stage_top", system.length, "Top of the stage along the hole (stageInterval)"),
            Field("stage_base", system.length, "Base of the stage along the hole (stageInterval)"),
            Field("stage_type", "", "descending or ascending, as DIGGS names it (stageType)"),
            Field(
                "max_pressure",
                system.pressure,
                "Highest injection pressure, gauge (maxInjectionPressure)",
            ),
            Field(
                "min_pressure",
                system.pressure,
                "Lowest injection pressure, gauge (minInjectionPressure)",
            ),
            Field(
                "start_time",
                "",
                "When injection started (startTimeFilling; ISO 8601, with its offset from UTC)",
            ),
            Field(
                "end_time", "", "When injection ended (endTime; ISO 8601, with its offset from UTC)"
            ),
            Field("reading_interval", "min", "Time between two log readings while the pump runs"),
            Field(
                "terminated_by",
                "",
                "What ended the injection, as DIGGS names it (injectionTerminatedBy)",
            ),
            Field(
                "grout_take", system.volume, "Grout the stage took, its total take (totalGroutTake)"
            ),
            Field(
                "lugeon",
                "Lu",
                "Lugeon value of the water test before grouting (waterLugeonValue); empty when"
                " none was made",
            ),
        ),
        tuple(rows),
    )


def _injection_table(rows: list[tuple[str, ...]], system: _System) -> Table:
    return Table(
        "injection",
        (
            Field("location_id", "", "The grout hole"),
            Field("stage_top", system.length, "Top of the stage the reading is of"),
            Field("time", "", "When the reading was taken (ISO 8601, with its offset from UTC)"),
            Field("grout_flow", system.flow, CHANNELS["grout_flow"]),
            Field("grout_pressure", system.pressure, CHANNELS["grout_pressure"]),
            Field("take", system.volume, CHANNELS["take"]),
        ),
        tuple(rows),
    )


# --- the answer key ---------------------------------------------------------------------


def _number(text: str, unit: str) -> tuple[float, float]:
    factor = _SI[unit][0]
    return float(Decimal(text)) * factor, _facts._half_last_place(text, factor)


def _at_stage(where: tuple[str, str, str], column: str, shown: str, *, key: str) -> Fact:
    """A fact of a stage, found at the stage's top; ``shown`` is what the source says.

    ``where`` is (hole, stage top as written, length unit). The fact has no value yet.
    """
    hole, top, length = where
    depth, depth_tol = _number(top, length)
    return Fact(
        id=f"{SCENARIO}/{hole}/{top}/{column}",
        group="fidelity",
        kind="value",
        shown=f"{column} {shown} of the stage at {top} {length} in {hole!r}",
        feature=hole,
        procedure=STAGE,
        key=key,
        depth=depth,
        depth_tol=depth_tol,
    )


def _stage_facts(row: dict[str, str], units: dict[str, str]) -> Iterator[Fact]:
    """Every fact of one stage: its values, its times and its words.

    An empty cell (no water test, no Lugeon value) is an ``absent`` fact: a file that
    gives a value there invents it.
    """
    where = (row["location_id"], row["stage_top"], units["stage_top"])
    for column, key in _STAGE_VALUES:
        text, unit = row[column], units[column]
        if not text:
            fact = _at_stage(where, column, "", key=key)
            yield replace(
                fact, kind="absent", shown=f"no {fact.shown} (the source leaves it empty)"
            )
            continue
        value, tol = _number(text, unit)
        fact = _at_stage(where, column, f"{text} {unit}", key=key)
        yield replace(fact, value=value, tol=tol, si_unit=_SI[unit][1])
    for column, key in _STAGE_TIMES:
        fact = _at_stage(where, column, row[column], key=key)
        # The tables give a time to the second; it is compared as an instant.
        yield replace(fact, value=float(_minutes(row[column]) * 60), tol=0.5, si_unit="s")
    for column, key in _STAGE_TEXTS:
        fact = _at_stage(where, column, repr(row[column]), key=key)
        yield replace(fact, kind="text", text=row[column])


def _reading(hole: str, stamp: str, column: str, text: str, unit: str) -> Fact:
    """One cell of an injection log, found at its instant."""
    value, tol = _number(text or "0", unit)
    fact = Fact(
        id=f"{SCENARIO}/{hole}/{stamp}/{column}",
        group="fidelity",
        kind="value",
        shown=f"{column} {text} {unit} at {stamp} in {hole!r}",
        feature=hole,
        procedure=SERIES,
        key=column,
        depth=float(_minutes(stamp) * 60),
        depth_tol=0.5,
        value=value,
        tol=tol,
        si_unit=_SI[unit][1],
    )
    if text:
        return fact
    return replace(
        fact, kind="absent", shown=f"no {column} at {stamp} in {hole!r} (the pump was stopped)"
    )


def _stopped(
    readings: list[dict[str, str]], intervals: dict[tuple[str, str], int]
) -> Iterator[tuple[str, str]]:
    """(hole, time) of every reading a pump that never stopped would have been logged at.

    Only within a stage: between two stages the hole is not being grouted.
    """
    for before, after in pairwise(readings):
        stage = (before["location_id"], before["stage_top"])
        if stage != (after["location_id"], after["stage_top"]):
            continue
        zone = _zone_of(before["time"])
        minutes = _minutes(before["time"]) + intervals[stage]
        while minutes < _minutes(after["time"]):
            yield stage[0], _stamp(minutes, zone)
            minutes += intervals[stage]


def facts(dataset: Dataset) -> tuple[Fact, ...]:
    """The answer key of a grouting ``dataset``, from its tables alone.

    Core: the project's name, each hole and its depth. Fidelity: each hole's grouting
    type (words), grouting interval and total grout volume; each stage's base, stage type
    and what ended it (words), highest and lowest pressure, start and end time, take and
    Lugeon value, at the stage's top; and every reading of each injection log (grout
    flow, grout pressure, take) at its time. An empty Lugeon value is an ``absent`` fact,
    and so is every channel at each time the pump was stopped: a file that gives a value
    there invents it.

    Examples:
        >>> key = facts(build("1.0-beta.4|grouting|demo", "ABC123"))
        >>> key[0].id, key[0].group
        ('core/project', 'core')
        >>> sorted({f.kind for f in key if f.group == "fidelity"})
        ['absent', 'text', 'value']
    """
    out = _facts.core_facts(dataset)
    holes = dataset.table("holes")
    units = _units(holes)
    for row in _records(holes):
        name = row["location_id"]
        out.append(
            Fact(
                id=f"{SCENARIO}/{name}/grouting-type",
                group="fidelity",
                kind="text",
                shown=f"grouting type {row['grouting_type']!r} of {name!r}",
                feature=name,
                procedure=ACTIVITY,
                key="@groutingType",
                text=row["grouting_type"],
            )
        )
        for column, key in (
            ("interval_top", INTERVAL_TOP),
            ("interval_base", INTERVAL_BASE),
            ("total_grout_volume", "@totalGroutVolumeAtFeature"),
        ):
            value, tol = _number(row[column], units[column])
            out.append(
                Fact(
                    id=f"{SCENARIO}/{name}/{column}",
                    group="fidelity",
                    kind="value",
                    shown=f"{column} {row[column]} {units[column]} of {name!r}",
                    feature=name,
                    procedure=ACTIVITY,
                    key=key,
                    value=value,
                    tol=tol,
                    si_unit=_SI[units[column]][1],
                )
            )
    stages = dataset.table("stages")
    units = _units(stages)
    intervals: dict[tuple[str, str], int] = {}
    for row in _records(stages):
        intervals[(row["location_id"], row["stage_top"])] = int(row["reading_interval"])
        out.extend(_stage_facts(row, units))
    injection = dataset.table("injection")
    units = _units(injection)
    readings = _records(injection)
    for row in readings:
        out.extend(
            _reading(row["location_id"], row["time"], column, row[column], units[column])
            for column in CHANNELS
        )
    for hole, stamp in _stopped(readings, intervals):
        out.extend(_reading(hole, stamp, column, "", units[column]) for column in CHANNELS)
    return tuple(out)


# --- the import questions ---------------------------------------------------------------


def _number_question(qid: str, text: str, source: tuple[str, str], asked: str) -> Question:
    """A question whose answer is the source value ``(text, unit)`` in the unit ``asked``."""
    written, unit = source
    value = float(Decimal(written)) * _SI[unit][0] / _SI[asked][0]
    half = _facts._half_last_place(written, _SI[unit][0]) / _SI[asked][0]
    # An answer read off a screen is rounded: allow that, but never more than 0.5 %.
    tol = max(half, abs(value) * 0.005)
    return Question(qid, qid.partition(".")[0], "number", text, asked, _facts._fmt(value), tol)


def _text_question(qid: str, text: str, expected: str) -> Question:
    return Question(qid, qid.partition(".")[0], "text", text, "", expected)


def _count_question(qid: str, text: str, expected: int) -> Question:
    return Question(qid, qid.partition(".")[0], "count", text, "", str(expected), 0.0)


def _stage_name(row: dict[str, str], length: str) -> str:
    return (
        f"the stage from {row['stage_top']} to {row['stage_base']} {length} in {row['location_id']}"
    )


def _value_questions(dataset: Dataset, rng: Rng) -> list[Question]:
    holes = _records(dataset.table("holes"))
    units = _units(dataset.table("stages"))
    length, pressure, volume = units["stage_top"], units["max_pressure"], units["grout_take"]
    stages = _records(dataset.table("stages"))
    injection = _records(dataset.table("injection"))
    flow = _units(dataset.table("injection"))["grout_flow"]
    hole = rng.choice(holes)["location_id"]
    mine = [s for s in stages if s["location_id"] == hole]
    refusal = next(s for s in stages if s["terminated_by"] == REFUSAL)
    ordinary = [s for s in stages if s is not refusal and s["lugeon"]]
    stage = rng.choice(ordinary)
    ended = rng.choice([s for s in stages if s is not refusal])
    dry = next(s for s in stages if not s["lugeon"])
    reading = rng.choice([r for r in injection if Decimal(r["grout_flow"]) > 0])
    when = f"at {_utc(reading['time'])} (UTC) in {reading['location_id']}"
    other = rng.choice(holes)
    out = [
        _count_question("values.stages", f"How many grout stages does {hole} have?", len(mine)),
        _text_question(
            "values.stage-type",
            f"Was {hole} grouted in ascending or descending stages?",
            mine[0]["stage_type"],
        ),
        _number_question(
            "values.take",
            f"What is the grout take of {_stage_name(stage, length)}?",
            (stage["grout_take"], volume),
            _ASKED[volume],
        ),
        _number_question(
            "values.max-pressure",
            f"What is the highest injection pressure of {_stage_name(stage, length)}?",
            (stage["max_pressure"], pressure),
            _ASKED[pressure],
        ),
        _number_question(
            "values.lugeon",
            f"What is the Lugeon value of {_stage_name(stage, length)}?",
            (stage["lugeon"], "Lu"),
            "Lu",
        ),
        _text_question(
            "values.terminated-by",
            f"What ended the injection of {_stage_name(ended, length)}? Give it as the file"
            " names it.",
            ended["terminated_by"],
        ),
        _number_question(
            "values.refusal-take",
            f"What is the grout take of {_stage_name(refusal, length)}?",
            (refusal["grout_take"], volume),
            volume,
        ),
        _number_question(
            "values.no-water-test",
            "One stage of the file has no Lugeon value (no water test was made). At what"
            " depth is its top?",
            (dry["stage_top"], length),
            length,
        ),
        _number_question(
            "values.flow",
            f"What is the grout flow {when}?",
            (reading["grout_flow"], flow),
            _ASKED[flow],
        ),
        _number_question(
            "values.hole-volume",
            f"What total volume of grout did {other['location_id']} take?",
            (other["total_grout_volume"], volume),
            _ASKED[volume],
        ),
    ]
    out.append(_resumed(stages, injection, (length, pressure)))
    return out


def _resumed(
    stages: list[dict[str, str]], injection: list[dict[str, str]], units: tuple[str, str]
) -> Question:
    """The grout pressure at the first reading after the pump of the stopped stage restarted."""
    length, pressure = units
    for stage in stages:
        where = (stage["location_id"], stage["stage_top"])
        log = [r for r in injection if (r["location_id"], r["stage_top"]) == where]
        step = int(stage["reading_interval"])
        for before, after in pairwise(log):
            if _minutes(after["time"]) - _minutes(before["time"]) > step:
                return _number_question(
                    "values.resumed",
                    f"The pump of {_stage_name(stage, length)} logs a reading every {step}"
                    " minute(s) and was stopped once (readings are missing). What is the grout"
                    " pressure at the first reading after it started again?",
                    (after["grout_pressure"], pressure),
                    pressure,
                )
    raise ValueError("the dataset has no stage whose pump stopped")  # build() makes one


def questions(dataset: Dataset, stream: str) -> tuple[Question, ...]:
    """The questions of the import challenge for a grouting ``dataset``.

    Which holes, stages and readings are asked about, and which defect the second file
    has, depend on ``stream``; the last question is the defect, as in every scenario.

    Examples:
        >>> asked = questions(build("s", "ABC123"), "s")
        >>> asked[0].id, asked[-1].id
        ('core.project-name', 'robustness.defect')
        >>> [q.kind for q in asked if q.id in ("values.stage-type", "values.terminated-by")]
        ['text', 'text']
    """
    rng = Rng(stream + "/questions")
    out = _facts.core_questions(dataset, rng)
    out.extend(_value_questions(dataset, rng))
    out.append(_facts.defect_question(rng))
    return tuple(out)


# --- the reference file -----------------------------------------------------------------


def _result_set(parent: etree._Element, units: dict[str, str], rows: list[dict[str, str]]) -> None:
    """The injection log's ``ResultSet``: one grout injection property per channel."""
    result = _add(_add(parent, "results"), "ResultSet")
    properties = _add(_add(_add(result, "parameters"), "PropertyParameters"), "properties")
    for index, key in enumerate(CHANNELS, start=1):
        prop = _add(properties, "Property", index=str(index))
        _add(prop, "propertyName", key)
        _add(prop, "typeData", "double")
        _add(prop, "propertyClass", key, codeSpace=f"{_GR_INJ}#{key}")
        _add(prop, "uom", units[key])
    values = " ".join(",".join(row[key] for key in CHANNELS) for row in rows)
    _add(result, "dataValues", values, cs=",", ts=" ")


def _interval(parent: etree._Element, name: str, ident: str, lrs: str, span: str) -> None:
    """A property ``name`` that holds a ``LinearExtent`` ``span`` ("top base") along ``lrs``."""
    extent = _add(_add(parent, name), "LinearExtent", gml__id=ident)
    extent.set("srsName", f"#{lrs}")
    extent.set("srsDimension", "1")
    _add(extent, "gml:posList", span)


def _instant(parent: etree._Element, name: str, ident: str, stamp: str) -> None:
    moment = _add(_add(parent, name), "gml:TimeInstant", gml__id=ident)
    _add(moment, "gml:timePosition", stamp)


def _write_stage(
    activity: etree._Element,
    ident: str,
    stage: dict[str, str],
    log: list[dict[str, str]],
    context: tuple[str, dict[str, str], dict[str, str]],
) -> None:
    lrs, units, log_units = context
    element = _add(_add(activity, "groutStage"), STAGE, gml__id=ident)
    _add(element, "stageType", stage["stage_type"])
    span = f"{stage['stage_top']} {stage['stage_base']}"
    _interval(element, "stageInterval", f"{ident}.interval", lrs, span)
    _add(
        element,
        "maxInjectionPressure",
        stage["max_pressure"],
        uom=units["max_pressure"],
        type="gauge",
    )
    _add(
        element,
        "minInjectionPressure",
        stage["min_pressure"],
        uom=units["min_pressure"],
        type="gauge",
    )
    _instant(element, "startTimeFilling", f"{ident}.start", stage["start_time"])
    _instant(element, "endTime", f"{ident}.end", stage["end_time"])
    _add(element, "injectionTerminatedBy", stage["terminated_by"])
    series = _add(_add(element, "injectionTimeSeries"), SERIES, gml__id=f"{ident}.log")
    times = _add(_add(series, "timeDomain"), "TimePositionList", gml__id=f"{ident}.times")
    _add(times, "timePositionList", " ".join(r["time"] for r in log))
    _result_set(series, log_units, log)
    _add(element, "totalGroutTake", stage["grout_take"], uom=units["grout_take"])
    if stage["lugeon"]:
        _add(element, "waterLugeonValue", stage["lugeon"], uom=units["lugeon"])


def _write_activity(
    root: etree._Element, ident: str, hole: dict[str, str], dataset: Dataset, refs: tuple[str, str]
) -> None:
    project, boring = refs
    lrs = f"{boring}-lrs"
    holes = dataset.table("holes")
    units = _units(dataset.table("stages"))
    log_units = _units(dataset.table("injection"))
    name = hole["location_id"]
    activity = _add(_add(root, "constructionActivity"), ACTIVITY, gml__id=ident)
    _add(activity, "gml:name", f"{name} grouting")
    _add(activity, "projectRef", xlink__href=f"#{project}")
    _add(activity, "samplingFeatureRef", xlink__href=f"#{boring}")
    _add(activity, "groutingType", hole["grouting_type"])
    span = f"{hole['interval_top']} {hole['interval_base']}"
    _interval(activity, "groutingInterval", f"{ident}.interval", lrs, span)
    injection = _records(dataset.table("injection"))
    stages = [s for s in _records(dataset.table("stages")) if s["location_id"] == name]
    for j, stage in enumerate(stages, start=1):
        log = [
            r for r in injection if (r["location_id"], r["stage_top"]) == (name, stage["stage_top"])
        ]
        _write_stage(activity, f"{ident}-stage-{j}", stage, log, (lrs, units, log_units))
    volume = _units(holes)["total_grout_volume"]
    _add(activity, "totalGroutVolumeAtFeature", hole["total_grout_volume"], uom=volume)


def reference_xml(dataset: Dataset) -> bytes:
    """A grouting ``dataset`` as a valid DIGGS 3.0.0 document, values in their units.

    Each hole is a ``Borehole`` with its own linear referencing system, and has one
    ``LinearGroutingActivity`` that names it, with its grouting type, grouting interval,
    one ``GroutStage`` per stage (each with its ``InjectionTimeSeries``) and its total
    grout volume. The same dataset always gives the same bytes.

    Examples:
        >>> import pydiggs
        >>> xml = reference_xml(build("1.0-beta.4|grouting|demo", "ABC123"))
        >>> pydiggs.validate_bytes(xml).ok
        True
    """
    project_row = dataset.table("project").rows[0]
    project = f"project-{project_row[0]}"
    root = etree.Element(_qname("Diggs"), nsmap=_NSMAP)
    root.set(_qname("xsi:schemaLocation"), _SCHEMA_LOCATION)
    root.set(_qname("gml:id"), "Diggs")
    info = _add(_add(root, "documentInformation"), "DocumentInformation")
    _add(info, "creationDate", indeterminatePosition="unknown")
    holder = _add(_add(root, "project"), "Project", gml__id=project)
    _add(holder, "gml:name", project_row[0])
    _add(holder, "gml:name", project_row[1])
    locations = dataset.table("locations")
    unit = _units(locations)["total_depth"]
    idents: dict[str, str] = {}
    for i, row in enumerate(_records(locations), start=1):
        ident = idents[row["location_id"]] = f"hole-{i}"
        boring = _add(_add(root, "samplingFeature"), "Borehole", gml__id=ident)
        _add(boring, "gml:name", row["location_id"])
        _add(boring, "projectRef", xlink__href=f"#{project}")
        _place(boring, ident, row, unit)
        _add(boring, "totalMeasuredDepth", row["total_depth"], uom=unit)
    for i, hole in enumerate(_records(dataset.table("holes")), start=1):
        refs = (project, idents[hole["location_id"]])
        _write_activity(root, f"grouting-{i}", hole, dataset, refs)
    return bytes(etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True))


# --- what a file is observed to hold ----------------------------------------------------


def _positions(model: Model, node: ExtraNode | None) -> tuple[float, float] | None:
    """Top and base, in metres, of a one-dimensional ``LinearExtent`` along a feature.

    The positions are in the unit of the linear referencing system they name; one whose
    unit is unknown, or a position that is not a number, places nothing.
    """
    extent = _child(node, "LinearExtent")
    pos_list = _path(extent, "gml:posList")
    if extent is None or pos_list is None or extent.attrs.get("srsDimension", "1") != "1":
        return None
    factor = _facts._crs_factor(model, extent.attrs.get("srsName"))
    numbers = [_float(t) for t in (pos_list.text or "").split()]
    if factor is None or len(numbers) != 2 or numbers[0] is None or numbers[1] is None:  # noqa: PLR2004  # a top and a base
        return None
    return numbers[0] * factor, numbers[1] * factor


def _time_of(node: ExtraNode) -> float | None:
    """The instant a ``gml:TimeInstant`` property gives (see :func:`instant`)."""
    position = _path(node, "gml:TimeInstant", "gml:timePosition")
    return None if position is None else instant((position.text or "").strip())


@dataclass(frozen=True, slots=True)
class _Stage:
    """What a file gives of one ``GroutStage``: its top in metres, numbers and words."""

    top: float
    values: tuple[tuple[str, float, str], ...]
    texts: tuple[tuple[str, str], ...]


def stage_of(model: Model, node: ExtraNode, budget: _Budget) -> _Stage | None:
    """A ``GroutStage`` as the file gives it, or None when it is not placed along its hole.

    Its own measures become SI only through the units the file states; a value whose
    unit cannot be converted, a time with no zone, and a number that is no number are
    left out. Each child looked at is charged to ``budget``.
    """
    where = _positions(model, _child(node, "stageInterval"))
    if where is None:
        return None
    values, texts = stage_content(node, budget)
    return _Stage(where[0], (("@stageBase", where[1], "m"), *values), tuple(texts))


def stage_content(
    node: ExtraNode, budget: _Budget
) -> tuple[list[tuple[str, float, str]], list[tuple[str, str]]]:
    """A ``GroutStage``'s own measures and times, and its words, wherever the stage is.

    What :func:`stage_of` reads of a stage besides its place: (key, SI value, SI unit)
    of each measure and time, and (key, words). White space around the words is not
    part of them. Each child looked at is charged to ``budget``.
    """
    values: list[tuple[str, float, str]] = []
    texts: list[tuple[str, str]] = []
    for child in node.children:
        if not budget.spend():
            break
        if child.ns != _DIGGS:
            continue
        local = child.qname.rpartition(":")[2]
        if local in MEASURES:
            number = _float(child.text or "")
            found = None if number is None else _to_si(number, child.attrs.get("uom"))
            if found is not None and child.attrs.get("uom"):
                values.append(("@" + local, found[0], found[1]))
        elif local in _STAGE_INSTANTS:
            when = _time_of(child)
            if when is not None:
                values.append(("@" + local, when, "s"))
        elif local in _STAGE_WORDS:
            texts.append(("@" + local, (child.text or "").strip()))
    return values, texts


def _holes(model: Model) -> dict[str, list[str]]:
    """Activity key -> the keys of the features of the file its ``samplingFeatureRef`` names."""
    features = {f.key for f in model.features}
    named: dict[str, dict[str, None]] = defaultdict(dict)
    for link in model.links:
        if link.relation == "samplingFeature" and link.target in features:
            named[link.source][link.target] = None
    return {source: list(targets) for source, targets in named.items()}


def _stage_in(node: ExtraNode) -> ExtraNode | None:
    """The ``GroutStage`` a ``groutStage`` property holds; None for any other node."""
    return _child(node, STAGE) if _is(node, "groutStage") else None


def stages(nodes: tuple[ExtraNode, ...], budget: _Budget) -> Iterator[ExtraNode]:
    """Every ``GroutStage`` an activity holds (its ``groutStage`` properties).

    Each node looked at is charged to ``budget``; past the limit the rest is not given.
    """
    for node in nodes:
        if not budget.spend():
            return
        stage = _stage_in(node)
        if stage is not None:
            yield stage


def observe(model: Model) -> Observed:
    """What a DIGGS file holds of grout holes and stages, for :func:`_facts.match`.

    Everything the generic observation reads (project names, features by name, total
    depths), and of each ``LinearGroutingActivity`` that names exactly one feature of the
    file (its hole):

    - its ``groutingType`` (words) and other own values, keyed ``(hole,
      "LinearGroutingActivity", "@<element>")`` at depth 0, with the top and base of its
      ``groutingInterval`` as ``"@groutingIntervalTop"`` and ``"@groutingIntervalBase"``;
    - each ``GroutStage`` placed by its ``stageInterval``: its base, measures and times
      (as instants, in seconds since 2020-01-01T00:00:00Z) and its ``stageType`` and
      ``injectionTerminatedBy`` (words), keyed ``(hole, "GroutStage", "@<element>")`` at
      the stage's top, in metres;
    - every value of its injection logs, keyed ``(hole, "InjectionTimeSeries", <property
      key>)`` at its instant. A reading is found by its hole and time; which of the
      hole's stages holds it is not looked at. A time with no zone names no instant, and
      its row is not read.

    Numbers become SI only through the units the file states; a cell that is its
    column's declared ``nullValue`` is empty. The model is untrusted: at most
    ``_MAX_NODES`` unconsumed elements are looked at, without recursion.

    Examples:
        >>> import pydiggs
        >>> data = build("1.0-beta.4|grouting|demo", "ABC123")
        >>> seen = observe(pydiggs.read_bytes(reference_xml(data)))
        >>> all(_facts.match(f, seen).status == "found" for f in facts(data))
        True
    """
    seen = _facts.observe(model, nulls=True)
    into = _Into(defaultdict(list), defaultdict(list))
    for where, found in seen.readings.items():
        into.readings[where].extend(found)
    holes = _holes(model)
    budget = _Budget(_MAX_NODES)
    for activity in model.others:
        named = holes.get(activity.key, [])
        if activity.element == ACTIVITY and len(named) == 1:
            _observe_activity(model, activity, named[0], budget, into)
    for found in into.readings.values():
        found.sort()
    for words in into.texts.values():
        words.sort()
    return Observed(
        seen.project_names, seen.named, seen.totals, dict(into.readings), texts=dict(into.texts)
    )


@dataclass(frozen=True, slots=True)
class _Into:
    """Where one observation puts what it reads: numbers and words, by place."""

    readings: defaultdict[tuple[str, str, str], list[tuple[float, float, str]]]
    texts: defaultdict[tuple[str, str, str], list[tuple[float, str]]]


def _observe_activity(
    model: Model, activity: Other, hole: str, budget: _Budget, into: _Into
) -> None:
    """Everything :func:`observe` reads of one ``LinearGroutingActivity`` on ``hole``."""
    for name, held in activity.params.items():
        if isinstance(held, str):
            into.texts[(hole, ACTIVITY, "@" + name)].append((0.0, held.strip()))
        elif (found := _facts._param_si(held)) is not None:
            into.readings[(hole, ACTIVITY, "@" + name)].append((0.0, found[0], found[1]))
    # One pass over the activity's own elements, each charged to the budget: past the
    # limit the rest is not read, and its facts show as missing.
    for node in activity.extra:
        if not budget.spend():
            break
        if _is(node, "groutingInterval") and (where := _positions(model, node)) is not None:
            into.readings[(hole, ACTIVITY, INTERVAL_TOP)].append((0.0, where[0], "m"))
            into.readings[(hole, ACTIVITY, INTERVAL_BASE)].append((0.0, where[1], "m"))
        element = _stage_in(node)
        stage = None if element is None else stage_of(model, element, budget)
        if stage is None:
            continue
        for key, value, unit in stage.values:
            into.readings[(hole, STAGE, key)].append((stage.top, value, unit))
        for key, text in stage.texts:
            into.texts[(hole, STAGE, key)].append((stage.top, text))
    for table in activity.results:
        for key, when, value, unit in _series_readings(table):
            into.readings[(hole, SERIES, key)].append((when, value, unit))
