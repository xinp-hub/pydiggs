# SPDX-FileCopyrightText: Xin Peng and the pyDIGGS contributors
# SPDX-License-Identifier: Apache-2.0

"""Downhole seismic tests: processed travel times and shear wave velocities in a boring.

A seeded, synthetic programme of two borings, each with one downhole seismic test: a
source at the surface, a receiver lowered down the hole. For every receiver depth the
processed results state the travel time and the shear wave velocity, as the test report
gives them; and for each boring the record names the geophysical method of the field
survey and of the processing. The data is written for the suite and is not from any
project. Every value is carried as reported: the suite works out no velocity from travel
times, no average velocity and no layer, and checks no value against another.

Traps a correct exporter passes without noticing: depths in feet and velocities in feet
per second for about half the seeds, metres and metres per second for the others; travel
times in milliseconds for about half the seeds and in seconds for the others; the top
receiver of each boring, which has a travel time and no velocity (the cell stays empty,
it is not a zero and nothing is worked out for it); one depth that was shot twice, whose
two readings both stay (they are not averaged, and neither is dropped); and a boring name
with a space.

DIGGS 3.0.0 shapes the file: the processed results of a boring are one ``Test`` on its
``Borehole``, whose result has one row per reading at the receiver's depth along the hole
and whose procedure is a ``GeophysicalProcessing`` with its ``geophysicalMethod``. The
columns are the properties ``TT`` and ``shear_velocity`` of the DIGGS geophysics
dictionary (``gp_properties.xml``). The field work is a ``GeophysicalFieldSurvey`` on the
same boring, with the same ``geophysicalMethod``, whose
``processedGeophysicalResultsRef`` names the ``Test``. The method is ``borehole seismic
surface source``: one of the few names the DIGGS schema and the DIGGS dictionary both
have, and the only borehole method among them that the dictionary allows a shear wave
velocity under. The
field data itself is not in DIGGS: a survey refers to files, which the suite does not
grade.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import replace
from decimal import Decimal
from typing import Final

from lxml import etree

from pydiggs.conformance import _facts
from pydiggs.conformance._facts import Fact, Observed, Question
from pydiggs.conformance._insitu import _NSMAP, _SCHEMA_LOCATION, _count_question, _test
from pydiggs.conformance._piles import _add, _place, _qname, _records, _units
from pydiggs.conformance._rng import Rng
from pydiggs.conformance._scenario import Dataset, Field, Table, _fixed, _locations, _project
from pydiggs.model import Measurement, Model

__all__ = [
    "METHOD",
    "METHOD_KEY",
    "MIN_GAP",
    "PROCESSING",
    "RESULTS",
    "RESULTS_KEY",
    "SCENARIO",
    "SURVEY",
    "build",
    "facts",
    "observe",
    "questions",
    "reading_key",
    "reference_xml",
]

#: The scenario's name, as a :class:`Dataset` states it.
SCENARIO: Final = "geophysics"
#: The DIGGS element of the processing (the procedure of the ``Test`` that holds the
#: processed results), and what the results are observed under.
PROCESSING: Final = "GeophysicalProcessing"
#: The DIGGS element of the field survey, and what its own values are observed under.
SURVEY: Final = "GeophysicalFieldSurvey"
#: The geophysical method of every test of the scenario, as DIGGS 3.0.0 names it
#: (``geophysicalMethodEnumType``) and as the geophysics dictionary's conditions name it.
METHOD: Final = "borehole seismic surface source"
#: The key the method is observed under, of the survey and of the processing.
METHOD_KEY: Final = "@geophysicalMethod"
#: The key a survey's reference to its processed results is observed under, and the
#: relation the reader gives that reference.
RESULTS_KEY: Final = "@processedGeophysicalResultsRef"
_RESULTS_RELATION: Final = "processedGeophysicalResults"
_METHOD_PARAM: Final = "geophysicalMethod"

#: Results-table column -> its property in the DIGGS geophysics dictionary, in file order.
RESULTS: Final = (("travel_time", "TT"), ("shear_velocity", "shear_velocity"))

_GP: Final = "https://diggsml.org/def/codes/DIGGS/0.1/gp_properties.xml"
#: Source unit -> (factor to SI, SI unit). Exact by definition (the international foot).
_SI: Final = {
    "": (1.0, ""),
    "m": (1.0, "m"),
    "ft": (0.3048, "m"),
    "s": (1.0, "s"),
    "ms": (0.001, "s"),
    "m/s": (1.0, "m/s"),
    "ft/s": (0.3048, "m/s"),
}
#: Source unit -> the other unit a question asks for it in.
_ASKED: Final = {"ms": "s", "s": "ms", "m/s": "ft/s", "ft/s": "m/s"}


def reading_key(number: int, key: str) -> str:
    """The key the ``number``-th reading of a property at one depth is observed under.

    The readings of one property at one depth are numbered from the lowest value: a
    depth shot once has reading 1, a depth shot twice has readings 1 and 2.

    Examples:
        >>> reading_key(2, "TT")
        'reading[2]:TT'
    """
    return f"reading[{number}]:{key}"


# --- the dataset ------------------------------------------------------------------------


def _profile(rng: Rng, name: str, feet: bool, seconds: bool) -> list[tuple[str, ...]]:
    """The readings of one boring: (boring, depth, travel time, shear wave velocity).

    The travel time grows with depth; every velocity is drawn, as a report states it,
    and none is worked out from the travel times. The top receiver has no velocity.
    """
    step = rng.choice((Decimal("2.5"), Decimal(5)) if feet else (Decimal(1), Decimal("1.5")))
    low, high = (400, 2200) if feet else (120, 680)
    places = 5 if seconds else 2
    swing = (high - low) // 16
    speed = rng.integer(low, low + 4 * swing)
    time = 0
    rows: list[tuple[str, ...]] = []
    for i in range(1, rng.integer(8, 14) + 1):
        # In hundredths of a millisecond: 2 to 9 ms more at each receiver.
        time += rng.integer(200, 900)
        travel = _fixed(Decimal(time).scaleb(-places), places)
        if i > 1:
            # Stiffer with depth on the whole, as ground is; each value is still a draw.
            speed = min(high, max(low, speed + rng.integer(-swing, 2 * swing)))
        velocity = "" if i == 1 else str(speed)
        rows.append((name, _fixed(step * i, 2), travel, velocity))
    return rows


#: The two shots at one depth differ by at least this many units of the last place, in
#: travel time and in velocity: their mean is then a full unit from both, outside the
#: half unit a reading is matched within.
MIN_GAP: Final = 2


def _repeated(rng: Rng, row: tuple[str, ...], seconds: bool) -> tuple[str, ...]:
    """A second shot at the depth of ``row``: another travel time and another velocity."""
    name, depth, travel, velocity = row
    places = 5 if seconds else 2
    late = Decimal(travel) + Decimal(rng.integer(MIN_GAP, 30)).scaleb(-places)
    shift = rng.integer(MIN_GAP, 15) * rng.choice((-1, 1))
    return (name, depth, _fixed(late, places), str(int(velocity) + shift))


def build(seed_stream: str, token: str) -> Dataset:
    """The downhole seismic dataset for ``seed_stream``; the same arguments give the same data.

    Examples:
        >>> data = build("1.0-beta.4|geophysics|demo", "ABC123")
        >>> [t.name for t in data.tables]
        ['project', 'locations', 'surveys', 'downhole']
        >>> data == build("1.0-beta.4|geophysics|demo", "ABC123")
        True
    """
    rng = Rng(seed_stream)
    feet = rng.integer(0, 1) == 1
    seconds = rng.integer(0, 1) == 1
    length, speed = ("ft", "ft/s") if feet else ("m", "m/s")
    time = "s" if seconds else "ms"
    number = rng.integer(1, 60)
    names = (f"DH {number}A", f"BH-{number + 1:02d}")
    profiles = {name: _profile(rng.fork("profile/" + name), name, feet, seconds) for name in names}
    # One depth of the programme was shot twice; never the top receiver.
    again = rng.fork("repeat")
    twice = names[again.integer(0, 1)]
    at = again.integer(1, len(profiles[twice]) - 1)
    profiles[twice].insert(at + 1, _repeated(again, profiles[twice][at], seconds))
    extra = Decimal(10) if feet else Decimal(3)
    located = _locations(rng.fork("loc"), names, "borehole", length)
    fields = (*located.fields, Field("total_depth", length, "Final depth of the hole"))
    rows = tuple((*r, _fixed(Decimal(profiles[r[0]][-1][1]) + extra, 2)) for r in located.rows)
    surveys = Table(
        "surveys",
        (
            Field("location_id", "", "The boring the downhole seismic test was made in"),
            Field(
                "method",
                "",
                "Geophysical method, as DIGGS names it (geophysicalMethod of the"
                " GeophysicalFieldSurvey and of the GeophysicalProcessing)",
            ),
        ),
        tuple((name, METHOD) for name in names),
    )
    downhole = Table(
        "downhole",
        (
            Field("location_id", "", "The boring the reading is from"),
            Field("depth", length, "Depth of the receiver along the boring"),
            Field(
                "travel_time",
                time,
                "Travel time from the source at the surface to the receiver, as reported"
                " (property TT)",
            ),
            Field(
                "shear_velocity",
                speed,
                "Shear wave velocity reported at the receiver depth (property"
                " shear_velocity); empty where the report gives none. It is not worked out"
                " from the travel times",
            ),
        ),
        tuple(row for name in names for row in profiles[name]),
    )
    return Dataset(
        SCENARIO,
        token,
        (_project(rng.fork("proj"), token), Table("locations", fields, rows), surveys, downhole),
    )


# --- the answer key ---------------------------------------------------------------------


def _number(text: str, unit: str) -> tuple[float, float]:
    factor = _SI[unit][0]
    return float(Decimal(text)) * factor, _facts._half_last_place(text, factor)


def _by_depth(dataset: Dataset) -> dict[tuple[str, str], list[dict[str, str]]]:
    """(boring, depth as written) -> the readings there, in the table's order."""
    out: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in _records(dataset.table("downhole")):
        out[(row["location_id"], row["depth"])].append(row)
    return out


def _reading_facts(
    where: tuple[str, str, str], what: tuple[str, str], texts: list[str], unit: str
) -> Iterator[Fact]:
    """The facts of one property at one depth: each reading, and that there is no other.

    ``where`` is (boring, depth as written, depth unit), ``what`` (column, property key),
    ``texts`` the values the source gives there, lowest first. The last fact is
    ``absent``: a file that gives one more reading there invents it.
    """
    location, depth_text, depth_unit = where
    column, key = what
    depth, depth_tol = _number(depth_text, depth_unit)
    place = f"at {depth_text} {depth_unit} in {location!r}"
    base = Fact(
        id="",
        group="fidelity",
        kind="value",
        shown="",
        feature=location,
        procedure=PROCESSING,
        depth=depth,
        depth_tol=depth_tol,
        si_unit=_SI[unit][1],
    )
    count = len(texts)
    for number, text in enumerate(texts, start=1):
        value, tol = _number(text, unit)
        which = f" (reading {number} of {count}, lowest first)" if count > 1 else ""
        yield replace(
            base,
            id=f"{SCENARIO}/{location}/{depth_text}/{column}/{number}",
            shown=f"{column} {text} {unit} {place}{which}",
            key=reading_key(number, key),
            value=value,
            tol=tol,
        )
    has = "none" if count == 0 else f"{count}"
    yield replace(
        base,
        id=f"{SCENARIO}/{location}/{depth_text}/{column}/{count + 1}",
        kind="absent",
        shown=f"no {'' if count == 0 else 'further '}{column} {place} (the source has {has})",
        key=reading_key(count + 1, key),
    )


def _text_fact(name: str, what: str, shown: str, *, procedure: str, key: str, text: str) -> Fact:
    return Fact(
        id=f"{SCENARIO}/{name}/{what}",
        group="fidelity",
        kind="text",
        shown=shown,
        feature=name,
        procedure=procedure,
        key=key,
        text=text,
    )


def facts(dataset: Dataset) -> tuple[Fact, ...]:
    """The answer key of a downhole seismic ``dataset``, from its tables alone.

    Core: the project's name, every boring and its depth. Fidelity, of each boring: the
    geophysical method its field survey names and the one its processing names (words),
    and that the survey's ``processedGeophysicalResultsRef`` names a test of that boring
    whose procedure is a ``GeophysicalProcessing``; and at each receiver depth every
    travel time and every shear wave velocity. The readings of one property at one depth
    are numbered from the lowest value, so a depth shot twice has two of each. An empty
    cell is an ``absent`` fact, and so is one reading more than the source has at a
    depth: a file that gives a value there invents it.

    Examples:
        >>> key = facts(build("1.0-beta.4|geophysics|demo", "ABC123"))
        >>> key[0].id, sum(f.key == "reading[2]:TT" and f.kind == "value" for f in key)
        ('core/project', 1)
        >>> sorted({f.kind for f in key if f.group == "fidelity"})
        ['absent', 'text', 'value']
    """
    out = _facts.core_facts(dataset)
    for row in _records(dataset.table("surveys")):
        name, method = row["location_id"], row["method"]
        out.append(
            _text_fact(
                name,
                "survey-method",
                f"method {method!r} of the field survey in {name!r}",
                procedure=SURVEY,
                key=METHOD_KEY,
                text=method,
            )
        )
        out.append(
            _text_fact(
                name,
                "processing-method",
                f"method {method!r} of the processed results in {name!r}",
                procedure=PROCESSING,
                key=METHOD_KEY,
                text=method,
            )
        )
        out.append(
            _text_fact(
                name,
                "processed-results",
                f"the field survey in {name!r} names its processed results: a test of the"
                f" same boring whose procedure is a {PROCESSING}",
                procedure=SURVEY,
                key=RESULTS_KEY,
                text=PROCESSING,
            )
        )
    units = _units(dataset.table("downhole"))
    for (name, depth), rows in _by_depth(dataset).items():
        where = (name, depth, units["depth"])
        for column, key in RESULTS:
            texts = sorted((r[column] for r in rows if r[column]), key=Decimal)
            out.extend(_reading_facts(where, (column, key), texts, units[column]))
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


def questions(dataset: Dataset, stream: str) -> tuple[Question, ...]:
    """The questions of the import challenge for a downhole seismic ``dataset``.

    Which borings and depths are asked about, and which defect the second file has,
    depend on ``stream``; the last question is the defect, as in every scenario.

    Examples:
        >>> asked = questions(build("s", "ABC123"), "s")
        >>> asked[0].id, asked[-1].id
        ('core.project-name', 'robustness.defect')
        >>> next(q.kind for q in asked if q.id == "values.method")
        'text'
    """
    rng = Rng(stream + "/questions")
    out = _facts.core_questions(dataset, rng)
    units = _units(dataset.table("downhole"))
    length, time, speed = units["depth"], units["travel_time"], units["shear_velocity"]
    grouped = _by_depth(dataset)
    once = [rows[0] for rows in grouped.values() if len(rows) == 1]
    twice = next(rows for rows in grouped.values() if len(rows) > 1)

    def at(row: dict[str, str]) -> str:
        return f"at {row['depth']} {length} in {row['location_id']}"

    held = [
        r
        for r in _records(dataset.table("downhole"))
        if r["location_id"] == twice[0]["location_id"]
    ]
    out.append(
        _count_question(
            "values.readings",
            "How many travel time readings does the downhole seismic test in"
            f" {twice[0]['location_id']} hold?",
            str(len(held)),
        )
    )
    travel = rng.choice(once)
    out.append(
        _number_question(
            "values.travel-time",
            f"What is the travel time {at(travel)}?",
            (travel["travel_time"], time),
            _ASKED[time],
        )
    )
    fast = rng.choice([r for r in once if r["shear_velocity"]])
    out.append(
        _number_question(
            "values.velocity",
            f"What is the shear wave velocity {at(fast)}?",
            (fast["shear_velocity"], speed),
            _ASKED[speed],
        )
    )
    top = rng.choice([r for r in once if not r["shear_velocity"]])
    out.append(
        _number_question(
            "values.no-velocity",
            f"One receiver depth in {top['location_id']} has a travel time and no shear wave"
            " velocity. At what depth is it?",
            (top["depth"], length),
            length,
        )
    )
    longer = max(twice, key=lambda r: Decimal(r["travel_time"]))
    out.append(
        Question(
            "values.repeated",
            "values",
            "number",
            f"The test in {longer['location_id']} was shot twice at {longer['depth']} {length}."
            " What is the longer of the two travel times there? Give it as the file states"
            " it: the two are closer than 0.5 %, so that allowance does not apply to this"
            " question.",
            time,
            _facts._fmt(float(Decimal(longer["travel_time"]))),
            # The two readings are close: only the value itself answers the question.
            _facts._half_last_place(longer["travel_time"], 1.0),
        )
    )
    survey = rng.choice(_records(dataset.table("surveys")))
    out.append(
        Question(
            "values.method",
            "values",
            "text",
            f"Which geophysical method does the file name for the test in"
            f" {survey['location_id']}? Give it as the file names it.",
            "",
            survey["method"],
        )
    )
    out.append(_facts.defect_question(rng))
    return tuple(out)


# --- the reference file -----------------------------------------------------------------


def _result(
    test: etree._Element, ident: str, lrs: str, rows: list[dict[str, str]], units: dict[str, str]
) -> None:
    """The ``TestResult``: one row per reading at its receiver depth, lowest depth first."""
    outcome = _add(_add(test, "outcome"), "TestResult", gml__id=f"{ident}.result")
    points = _add(_add(outcome, "location"), "MultiPointLocation", gml__id=f"{ident}.location")
    points.set("srsName", f"#{lrs}")
    points.set("srsDimension", "1")
    _add(points, "gml:posList", " ".join(row["depth"] for row in rows))
    result = _add(_add(outcome, "results"), "ResultSet")
    properties = _add(_add(_add(result, "parameters"), "PropertyParameters"), "properties")
    for index, (column, key) in enumerate(RESULTS, start=1):
        prop = _add(properties, "Property", index=str(index))
        _add(prop, "propertyName", column)
        _add(prop, "typeData", "double")
        _add(prop, "propertyClass", key, codeSpace=f"{_GP}#{key}")
        _add(prop, "uom", units[column])
    values = " ".join(",".join(row[column] for column, _ in RESULTS) for row in rows)
    _add(result, "dataValues", values, cs=",", ts=" ")


def _write_survey(
    root: etree._Element, idents: tuple[str, str], refs: tuple[str, str], method: str
) -> None:
    """The ``GeophysicalFieldSurvey`` the test ``idents[1]`` was processed from.

    DIGGS 3.0.0 requires a survey's ``outcome``; what it may hold (where the receivers
    were, the field data files) is optional, and the suite writes none of it.
    """
    ident, test = idents
    project, feature = refs
    survey = _add(_add(root, "measurement"), SURVEY, gml__id=ident)
    _add(survey, "projectRef", xlink__href=f"#{project}")
    _add(survey, "samplingFeatureRef", xlink__href=f"#{feature}")
    _add(survey, "processedGeophysicalResultsRef", xlink__href=f"#{test}")
    _add(_add(survey, "outcome"), "GP_SurveyResult", gml__id=f"{ident}.result")
    _add(survey, _METHOD_PARAM, method)


def reference_xml(dataset: Dataset) -> bytes:
    """A downhole seismic ``dataset`` as a valid DIGGS 3.0.0 document, values in their units.

    Each boring is a ``Borehole`` with its own linear referencing system. Its processed
    results are one ``Test`` with a row per reading and a ``GeophysicalProcessing``
    procedure, and its field work a ``GeophysicalFieldSurvey``; each names the other.
    The same dataset always gives the same bytes.

    Examples:
        >>> import pydiggs
        >>> xml = reference_xml(build("1.0-beta.4|geophysics|demo", "ABC123"))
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
        ident = idents[row["location_id"]] = f"location-{i}"
        feature = _add(_add(root, "samplingFeature"), "Borehole", gml__id=ident)
        _add(feature, "gml:name", row["location_id"])
        _add(feature, "projectRef", xlink__href=f"#{project}")
        _place(feature, ident, row, unit)
        _add(feature, "totalMeasuredDepth", row["total_depth"], uom=unit)
    downhole = dataset.table("downhole")
    readings = _records(downhole)
    for i, row in enumerate(_records(dataset.table("surveys")), start=1):
        name, method = row["location_id"], row["method"]
        ident, survey = f"downhole-{i}", f"survey-{i}"
        refs = (project, idents[name])
        test = _test(root, ident, refs)
        rows = [r for r in readings if r["location_id"] == name]
        _result(test, ident, f"{refs[1]}-lrs", rows, _units(downhole))
        procedure = _add(_add(test, "procedure"), PROCESSING, gml__id=f"{ident}.procedure")
        _add(procedure, "geophysicalFieldSurveyRef", xlink__href=f"#{survey}")
        _add(procedure, _METHOD_PARAM, method)
        _write_survey(root, (survey, ident), refs, method)
    return bytes(etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True))


# --- what a file is observed to hold ----------------------------------------------------


def _numbered(
    found: list[tuple[float, float, str]],
) -> Iterator[tuple[int, tuple[float, float, str]]]:
    """Each distinct reading of a depth-sorted list, with its number at its depth.

    Readings at one depth are numbered from the lowest value. One depth may be spelled
    as two numbers a rounding apart (20.00 ft and its value in metres): they are one
    depth, and its readings are put in order of value before they are numbered. A value
    the file gives there more than once (the same number in the same unit) is one
    reading, as in every class: only a value that differs is another reading.
    """
    start = 0
    while start < len(found):
        end = start + 1
        while end < len(found) and _facts._close(found[end][0], found[start][0], 0.0):
            end += 1
        number = 0
        last: tuple[float, str] | None = None
        for depth, value, unit in sorted(found[start:end], key=lambda r: (r[1], r[2])):
            if last is not None and unit == last[1] and _facts._close(value, last[0], 0.0):
                continue
            number += 1
            last = (value, unit)
            yield number, (depth, value, unit)
        start = end


def _method(held: object) -> str | None:
    """The method a ``geophysicalMethod`` gives; white space around it is not part of it."""
    return held.strip() if isinstance(held, str) else None


def is_processed(measurement: Measurement) -> bool:
    """Whether ``measurement`` holds processed results: its procedure is the processing."""
    return measurement.procedure is not None and measurement.procedure.type == PROCESSING


def _words(model: Model) -> dict[tuple[str, str, str], list[tuple[float, str]]]:
    """The words :func:`observe` reads: each method, and what each survey's reference names."""
    texts: dict[tuple[str, str, str], list[tuple[float, str]]] = defaultdict(list)
    placed: dict[str, tuple[str, Measurement]] = {}
    for measurement in model.measurements:
        feature = _facts._feature_key(model, measurement)
        if feature is None:
            continue
        placed[measurement.key] = (feature, measurement)
        procedure = measurement.procedure
        if procedure is not None and procedure.type == PROCESSING:
            method = _method(procedure.params.get(_METHOD_PARAM))
            if method is not None:
                texts[(feature, PROCESSING, METHOD_KEY)].append((0.0, method))
        if measurement.element == SURVEY:
            method = _method(measurement.params.get(_METHOD_PARAM))
            if method is not None:
                texts[(feature, SURVEY, METHOD_KEY)].append((0.0, method))
    for link in model.links:
        if link.relation != _RESULTS_RELATION or link.target is None:
            continue
        source, target = placed.get(link.source), placed.get(link.target)
        if source is None or target is None or source[1].element != SURVEY:
            continue
        # A link's target is the record that holds the element the href names, so a
        # reference to a test's result or procedure has the test as its target too. The
        # reference must name the test itself.
        if link.href.rpartition("#")[2] != target[1].gml_id:
            continue
        named = target[1].procedure
        if named is not None and target[0] == source[0]:
            texts[(source[0], SURVEY, RESULTS_KEY)].append((0.0, named.type))
    for words in texts.values():
        words.sort()
    return dict(texts)


def observe(model: Model) -> Observed:
    """What a DIGGS file holds of downhole seismic tests, for :func:`_facts.match`.

    Everything the generic observation reads (project names, features by name, total
    depths, and the results of every test at their depths), with the results of a test
    whose procedure is a ``GeophysicalProcessing`` numbered at each depth: the readings
    of one property at one depth, lowest value first, are keyed ``reading[1]:<property>``,
    ``reading[2]:<property>`` and so on (:func:`reading_key`), so a depth shot twice
    holds two readings. A value given twice at a depth is one reading. Which travel time
    goes with which velocity at such a depth is not looked at.

    And as words, at depth 0: the ``geophysicalMethod`` of each such processing, keyed
    ``(boring, "GeophysicalProcessing", "@geophysicalMethod")``; the ``geophysicalMethod``
    of each ``GeophysicalFieldSurvey``, keyed ``(boring, "GeophysicalFieldSurvey",
    "@geophysicalMethod")``; and, for each ``processedGeophysicalResultsRef`` of a survey
    that names a test of the survey's own boring, the element of that test's procedure,
    keyed ``(boring, "GeophysicalFieldSurvey", "@processedGeophysicalResultsRef")``. A
    reference to anything else is not read.

    Numbers become SI only through the units the file states; a cell that is its
    column's declared ``nullValue`` is empty. The model is untrusted: every measurement
    and every link is looked at once.

    Examples:
        >>> import pydiggs
        >>> data = build("1.0-beta.4|geophysics|demo", "ABC123")
        >>> seen = observe(pydiggs.read_bytes(reference_xml(data)))
        >>> all(_facts.match(f, seen).status == "found" for f in facts(data))
        True
    """
    seen = _facts.observe(model, nulls=True)
    readings: dict[tuple[str, str, str], list[tuple[float, float, str]]] = defaultdict(list)
    for where, found in seen.readings.items():
        feature, procedure, key = where
        if procedure != PROCESSING or key.startswith("@"):
            readings[where].extend(found)
            continue
        for number, reading in _numbered(found):
            readings[(feature, PROCESSING, reading_key(number, key))].append(reading)
    return Observed(
        seen.project_names, seen.named, seen.totals, dict(readings), texts=_words(model)
    )
