# SPDX-FileCopyrightText: Xin Peng and the pyDIGGS contributors
# SPDX-License-Identifier: Apache-2.0

"""Questions only the exporter's file answers: the ``source-file`` stage of a pairwise challenge.

The questions of an import challenge follow from its seed, so their answers need no DIGGS
file at all. A pairwise import challenge (one made from another product's export) asks a
few more, the ``file.*`` questions, about what that export itself writes where it differs
from the suite's own file of the same seed:

- the ``gml:id`` the file gives a location named in the challenge;
- the unit the file states for a location's total depth, or for a result column of the
  tests or series on it;
- a location's total depth as the file writes it, in the unit the file gives it in.

Every answer is a read-back of the file: no conversion and no calculation. A number
is judged with the tolerance of every other answer.

Which facts are asked follows from the suite version, the SHA-256 of the export and the
importing product's name and version, drawn with the suite's own :class:`Rng`: the same
challenge always asks the same questions, so grading reproduces. Only a fact whose
answer differs from the suite's own file is asked, at most five; with fewer than three
the stage is ``not-run``. The manifest records which facts were drawn, by candidate id
(``source_file``), so a later release that reads files differently asks the same ones; a
challenge made before that record existed (pyDIGGS 1.20.0) is drawn again. No answer is
stored: grading works the answers out again from ``challenge.xml``, which loading has
checked by its digest.

The stage is advisory: it never changes the verdict. It shows the answers came from this
file; it does not show which software opened it.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from typing import Final

from pydiggs.conformance import _facts, _registry
from pydiggs.conformance._facts import Question
from pydiggs.conformance._rng import Rng
from pydiggs.conformance._scenario import Dataset
from pydiggs.errors import PydiggsError
from pydiggs.model import Feature, Model

__all__ = [
    "FEWEST",
    "MOST",
    "NOT_RUN",
    "STAGE",
    "asked",
    "candidates",
    "drawn",
    "questions",
    "recorded",
]

#: The stage id.
STAGE: Final = "source-file"
#: The group of every ``file.*`` question.
GROUP: Final = "source-file"
#: With fewer facts to ask than this, the stage is not run.
FEWEST: Final = 3
#: At most this many facts are asked.
MOST: Final = 5
#: Why the stage was not run.
NOT_RUN: Final = "the export does not differ from the suite's own file in what can be asked"


def _number(text: str) -> Decimal | None:
    try:
        number = Decimal(text.strip())
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _features_by_name(model: Model) -> dict[str, list[Feature]]:
    found: dict[str, list[Feature]] = defaultdict(list)
    for feature in model.features:
        for name in dict.fromkeys(feature.names):
            found[name].append(feature)
    return found


def _column_units(model: Model, feature: Feature) -> dict[tuple[str, str], set[str]]:
    """(procedure, column key) -> every unit the file states for it on ``feature``."""
    units: dict[tuple[str, str], set[str]] = defaultdict(set)
    for measurement in model.measurements:
        if _facts._feature_key(model, measurement) != feature.key:
            continue
        procedure = measurement.procedure.type if measurement.procedure else measurement.element
        for table in measurement.results:
            for column in table.columns:
                if column.uom:
                    units[(procedure, column.key or column.name)].add(column.uom)
    return units


def candidates(model: Model, names: Iterable[str]) -> dict[str, Question]:
    """Every fact of ``model`` a ``file.*`` question can ask, by a stable candidate id.

    ``names`` are the locations the challenge names. A location that more than one
    feature of the file is named after is not asked about: the question would not say
    which. The questions have no id yet (:func:`drawn` gives them one).
    """
    by_name = _features_by_name(model)
    out: dict[str, Question] = {}
    for name in names:
        found = by_name.get(name, [])
        if len(found) != 1:
            continue
        feature = found[0]
        if feature.gml_id:
            out[f"gml-id/{name}"] = Question(
                "",
                GROUP,
                "exact",
                f"What gml:id does the file give the location named {name}?",
                "",
                feature.gml_id,
            )
        depth = feature.total_depth
        if depth is not None and depth.uom:
            out[f"depth-unit/{name}"] = Question(
                "",
                GROUP,
                "exact",
                f"In what unit does the file give the total depth of {name}?",
                "",
                depth.uom,
            )
        written = _number(depth.text) if depth is not None and depth.text else None
        if depth is not None and written is not None:
            text = depth.text.strip()
            # An answer read off a screen is rounded: allow that, never more than 0.5 %.
            tol = max(_facts._half_last_place(text, 1.0), abs(float(written)) * 0.005)
            out[f"depth-as-written/{name}"] = Question(
                "",
                GROUP,
                "number",
                f"What is the total depth of {name} as the file writes it, in the unit the"
                " file gives it in?",
                "",
                text,
                tol,
            )
        for (procedure, key), units in _column_units(model, feature).items():
            if len(units) == 1:
                out[f"column-unit/{name}/{procedure}/{key}"] = Question(
                    "",
                    GROUP,
                    "exact",
                    f"In what unit does the file give {key} in the {procedure} results of {name}?",
                    "",
                    next(iter(units)),
                )
    return out


def _differs(question: Question, ours: Question | None) -> bool:
    """Whether the suite's own answer to ``question`` would be judged wrong."""
    from pydiggs.conformance._grade import _judge  # noqa: PLC0415  # grading loads on demand

    return ours is None or _judge(question, ours.expected).status != "found"


def _names(dataset: Dataset) -> list[str]:
    """Every location the challenge's key names, in the key's order."""
    return list(dict.fromkeys(f.feature for f in _registry.facts(dataset) if f.feature))


def _read(data: bytes) -> Model | None:
    from pydiggs import read_bytes  # noqa: PLC0415  # lxml loads on demand

    try:
        return read_bytes(data, max_bytes=max(len(data), 1))
    except PydiggsError:
        return None


def drawn(
    dataset: Dataset, exported: bytes, *, suite: str, product: tuple[str, str]
) -> list[tuple[str, Question]]:
    """The facts asked of ``exported``, as (candidate id, question), in the order asked.

    Empty when fewer than :data:`FEWEST` facts differ from the suite's own file: the
    stage is then not run.
    """
    names = _names(dataset)
    theirs_model, ours_model = _read(exported), _read(_registry.reference_xml(dataset))
    if theirs_model is None or ours_model is None:
        return []
    theirs = candidates(theirs_model, names)
    ours = candidates(ours_model, names)
    pool = [cid for cid, question in theirs.items() if _differs(question, ours.get(cid))]
    if len(pool) < FEWEST:
        return []
    digest = hashlib.sha256(exported).hexdigest()
    seed = json.dumps([suite, digest, product[0], product[1]], ensure_ascii=False)
    rng = Rng(seed).fork(STAGE)
    chosen: list[str] = []
    while pool and len(chosen) < MOST:
        chosen.append(pool.pop(rng.integer(0, len(pool) - 1)))
    return [(cid, replace(theirs[cid], id=f"file.{n}")) for n, cid in enumerate(chosen, start=1)]


def recorded(ids: object) -> tuple[str, ...]:
    """The candidate ids a challenge manifest records as ``source_file``, checked.

    Raises:
        ValueError: ``ids`` is not a list of distinct candidate ids, none or
            :data:`FEWEST` to :data:`MOST` of them.
    """
    if not isinstance(ids, list) or not all(isinstance(cid, str) and cid for cid in ids):
        raise ValueError("source_file must be a list of question ids")
    if len(set(ids)) != len(ids) or not (len(ids) == 0 or FEWEST <= len(ids) <= MOST):
        raise ValueError(f"source_file must hold no ids, or {FEWEST} to {MOST} distinct ones")
    return tuple(ids)


def asked(dataset: Dataset, exported: bytes, ids: Iterable[str]) -> tuple[Question, ...] | None:
    """The facts ``ids`` name, asked of ``exported`` as ``file.1``, ``file.2``… in that order.

    A challenge records which facts it asks (:func:`drawn` chose them when it was made),
    so a later release that reads files differently asks the same ones and never draws
    again. None when ``exported`` no longer gives one of them, or when the suite's own
    file answers one of them as ``exported`` does (only such a fact can be drawn, so the
    record was not drawn): the stage is then not run.

    Examples:
        >>> from pydiggs.conformance import _challenge, _catalogue
        >>> mine = _challenge._make(
        ...     _catalogue.class_info("spt-export"), "D", "1", "d", "1.0-beta.4"
        ... )
        >>> asked(mine.dataset(), mine.reference(), [])
        ()
        >>> asked(mine.dataset(), mine.reference(), ["gml-id/no such location"]) is None
        True
    """
    wanted = list(ids)
    if not wanted:
        return ()
    names = _names(dataset)
    model, ours_model = _read(exported), _read(_registry.reference_xml(dataset))
    if model is None or ours_model is None:
        return None
    found, ours = candidates(model, names), candidates(ours_model, names)
    if any(cid not in found or not _differs(found[cid], ours.get(cid)) for cid in wanted):
        return None
    return tuple(replace(found[cid], id=f"file.{n}") for n, cid in enumerate(wanted, start=1))


def questions(
    dataset: Dataset, exported: bytes, *, suite: str, product: tuple[str, str]
) -> tuple[Question, ...]:
    """The ``file.*`` questions of a pairwise import challenge (see :func:`drawn`).

    Examples:
        >>> from pydiggs.conformance import _challenge, _catalogue
        >>> info = _catalogue.class_info("spt-export")
        >>> mine = _challenge._make(info, "Demo", "1", "demo", "1.0-beta.4")
        >>> questions(mine.dataset(), mine.reference(), suite="1.0-beta.4", product=("B", "1"))
        ()
    """
    return tuple(q for _cid, q in drawn(dataset, exported, suite=suite, product=product))
