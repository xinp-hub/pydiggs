# SPDX-FileCopyrightText: Xin Peng and the pyDIGGS contributors
# SPDX-License-Identifier: Apache-2.0

"""Build the lxml tree of a DIGGS document from a model, one node kind at a time.

Every element is made through lxml's API and every value is set as text or as an
attribute, so nothing from the model can become markup. Each object's children are
collected as *parts* (a child tag and a function that fills the new child) and appended
in the order the layout gives, which is the order the schema wants. When the parts lack
a child the layout says the schema requires, the model is refused rather than written
as a document that is not valid.

The writer is the inverse of the reader for typed fields, ``params``, components (and
the ``extra`` elements of a component, written as given), links and result tables. What
the reader derives (keys, SI values, the CRS table, a sample's depth copied from its
sampling activity, a layer's shortcuts to its primary lithology) is never written; where
a derived field disagrees with what it is derived from, the model is refused, so nothing
is dropped silently.
"""

from __future__ import annotations

import dataclasses
import itertools
import math
import re
from collections import deque
from collections.abc import Callable, Collection, Iterator, Sequence
from functools import cache, partial
from typing import Final

from lxml import etree

from pydiggs import _xml
from pydiggs._bundled import _DEFAULT_DICTIONARY
from pydiggs._writer._layout import _NCNAME, ElementLayout, Ids, Layout
from pydiggs.crs import _lrm_units
from pydiggs.errors import ResourceError
from pydiggs.model import (
    Code,
    Column,
    Component,
    DocumentInfo,
    ExtraNode,
    Feature,
    Interval,
    Link,
    LithologyLayer,
    Measurement,
    Model,
    Node,
    Observation,
    Param,
    Position,
    Procedure,
    Project,
    Quantity,
    ResultTable,
    Sample,
    SamplingActivity,
    TimeSpan,
)
from pydiggs.model._values import coordinate_text

__all__ = ["build_tree"]

_XSI: Final = "http://www.w3.org/2001/XMLSchema-instance"
_GML_ID: Final = "{http://www.opengis.net/gml/3.2}id"
#: Prefixes declared on the root, in this order (``None`` is the default namespace).
_ROOT_PREFIXES: Final = ("diggs", "glr", "gml", "xlink")
#: ``xsi:schemaLocation`` of each target version: the published schema, as the examples.
_SCHEMA_LOCATION: Final = {
    "3.0.0": "http://diggsml.org/schemas/3 https://diggsml.org/schemas/3.0.0/Diggs.xsd",
}
#: Column type -> the ``typeData`` the reader maps back to it.
_TYPE_DATA: Final = {
    "number": "double",
    "string": "string",
    "boolean": "boolean",
    "datetime": "dateTime",
}
#: Typed reference fields and the link relation each is derived from (as the reader).
_TYPED_REFS: Final = (
    ("feature", "samplingFeature"),
    ("sampling_activity", "samplingActivity"),
    ("specimen", "specimen"),
    ("parent", "samplingFeature"),
)
#: The values of ``dataValues``: cells are separated by ``_CS``, rows by ``_TS``.
_CS: Final = ","
_TS: Final = " "
#: Lithology classification codes, in the order DIGGS lists them (as the reader).
_CLASSIFICATION: Final = ("classificationCode", "classificationSymbol", "legendCode")
#: Unit of a linear referencing system -> the DIGGS 3 name of its method (true distance
#: along the centerline). Other units have no name in ``LinearReferencingMethodNameEnum``,
#: except through its ``Other: <text>`` form, which the US survey foot uses.
_LRM_NAMES: Final = {
    "m": "trueMeters",
    "ft": "trueFootage",
    "ft[US]": "Other: trueUSSurveyFootage",
    "cm": "trueCentimeters",
    "in": "trueInches",
}
_LRM_TYPE: Final = "absolute"
#: What a feature keeps in ``extra`` that the writer writes: a planar feature's extent,
#: a station's time, its locality, and the uncertainty of its reference point, none of
#: which a typed field of the model reads.
_FEATURE_EXTRA: Final = ("featureExtent", "whenOccupied", "locality", "uncertainty")
#: ``codeSpace`` of the identifiers the writer gives the reference systems it makes.
_ID_CODE_SPACE: Final = "urn:x-pydiggs:id"

Fill = Callable[[etree._Element], None]
Part = tuple[str, Fill]


def _where(node: Node) -> str:
    return f"{node.element} {node.key!r}"


def _written(tag: str) -> str:
    """A child's tag as the layout names it: its local name, ``gml:`` for GML ones."""
    namespace, _, local = tag[1:].partition("}")
    return f"gml:{local}" if namespace == "http://www.opengis.net/gml/3.2" else local


#: Complement of XML 1.0 Char (https://www.w3.org/TR/xml/#charsets).
#: C0 controls except tab, LF and CR, lone surrogates and U+FFFE/U+FFFF.
NOT_XML: Final = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


#: Longest text the writer puts in one element. XML parsers with safe settings (libxml2
#: without ``huge_tree``, which pyDIGGS never sets) refuse a longer text node, so a file
#: holding one could not be read back, by pyDIGGS or by most other software. A result
#: table whose text would be longer is written in parts (see :meth:`_Emitter._split`).
MAX_TEXT_BYTES: Final = 10_000_000
#: A measurement's result table written in parts: part ``n`` (from 2) is a measurement
#: of its own, with the ``gml:id`` of the first and this suffix and ``n``.
PART_SUFFIX: Final = ".part"
#: Measurement element -> the result object its ``outcome`` holds (DIGGS 3.0.0 allows one).
OUTCOME: Final = {
    "Test": "TestResult",
    "Monitor": "TemporalResult",
    "MeasurementWhileDrilling": "MWDResult",
}
#: The names of a time index: a time per row, or the time elapsed since the start.
TIME_INDEX: Final = ("time", "elapsed_time")
#: Unit of an ``elapsed_time`` index -> the ``unit`` of a ``TimeIntervalList`` (as the reader).
TIME_UNITS: Final = {
    "s": "second",
    "min": "minute",
    "h": "hour",
    "d": "day",
    "month": "month",
    "year": "year",
}


def _bounded(text: str, count: int, where: str) -> str:
    """``text`` when it fits in one readable text node; else a refusal that says why."""
    size = len(text.encode("utf-8"))
    if size > MAX_TEXT_BYTES:
        raise ValueError(
            f"{where}: {count} values make {size:,} bytes of text in one element, over the"
            f" {MAX_TEXT_BYTES:,} a DIGGS file can hold and still be read back"
        )
    return text


def _checked(value: str, where: str) -> str:
    """``value`` when reading it back returns it unchanged (the reader strips text)."""
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(
            f"{where}: text {value!r:.80} is empty or has surrounding white space, which"
            " reading back would not return"
        )
    if NOT_XML.search(value):
        raise ValueError(f"{where}: text {value!r:.80} holds a character XML cannot hold")
    return value


def _token(value: str, where: str) -> str:
    """``value`` when it is one token of a white-space separated list."""
    if not isinstance(value, str) or not value or len(value.split()) != 1 or value != value.strip():
        raise ValueError(f"{where}: {value!r:.80} is not a single value without white space")
    return value


def _number(value: object, where: str) -> str:
    """A finite number in plain decimal or exponent form (what the reader parses)."""
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ValueError(f"{where}: {value!r:.80} is not a finite number")
    number = float(value)
    if number.is_integer() and abs(number) < 1e15:  # noqa: PLR2004 - exact as an integer
        return str(int(number))
    return repr(number)


def _set_text(text: str, where: str, el: etree._Element) -> None:
    el.text = _checked(text, where)


def _unknown_time(el: etree._Element) -> None:
    el.set("indeterminatePosition", "unknown")


def _set_code(code: Code, where: str, el: etree._Element) -> None:
    el.text = _checked(code.value, where)
    if code.code_space is not None:
        el.set("codeSpace", code.code_space)


def _set_quantity(quantity: Quantity, where: str, el: etree._Element) -> None:
    el.text = _checked(quantity.text, where)
    if quantity.uom is not None:
        el.set("uom", quantity.uom)


def _set_param(value: Param, where: str, el: etree._Element) -> None:
    if isinstance(value, Quantity):
        if value.uom is None:
            raise ValueError(f"{where}: a quantity in params needs a uom (else it reads as text)")
        _set_quantity(value, where, el)
    elif isinstance(value, Code):
        if value.code_space is None:
            raise ValueError(f"{where}: a code in params needs a code_space (else it is text)")
        _set_code(value, where, el)
    else:
        _set_text(value, where, el)


def _prefixes(extra: ExtraNode) -> Iterator[tuple[str, str]]:
    """The ``(prefix, namespace)`` pairs the element names of an ``extra`` tree show."""
    prefix, _, _ = extra.qname.rpartition(":")
    if prefix and extra.ns is not None:
        yield prefix, extra.ns
    for child in extra.children:
        yield from _prefixes(child)


def _scope(extra: ExtraNode) -> dict[str, str]:
    """Each prefix of an ``extra`` tree and its namespace, the first one met where two."""
    scope: dict[str, str] = {}
    for prefix, uri in _prefixes(extra):
        scope.setdefault(prefix, uri)
    return scope


class _Emitter:
    """One write: ``gml:id`` assignment, then the tree, member by member."""

    def __init__(self, model: Model, layout: Layout) -> None:
        self.model = model
        self.layout = layout
        self.ids = Ids()
        self.node_id: dict[str, str | None] = {}
        self.links: dict[str, list[Link]] = {}
        for link in model.links:
            self.links.setdefault(link.source, []).append(link)
        self.gml_id = layout.tag("gml:id")
        self.href = layout.tag("xlink:href")
        #: Feature key -> the id of its centerline (what its lrs is measured along).
        self.line_id: dict[str, str] = {}
        #: Sample key -> the id of the SampleProduced its sampling activity holds for it.
        self.produced_id: dict[str, str] = {}
        #: Sampling activity key -> the SampleProduced ids to write in it, in sample order.
        self.produced: dict[str, list[str]] = {}
        #: A feature's lrs -> the unit reading back gives bare depths along it.
        self.lrs_unit: dict[str, str | None] = {}
        #: Measurement key -> its first result table in parts, and the ids of parts 2 on.
        self.parts: dict[str, list[ResultTable]] = {}
        self.part_ids: dict[str, list[str]] = {}
        #: The text of each row of a result table (by ``id``), made once when it is split.
        self.row_texts: dict[int, list[str]] = {}
        #: The result tables the procedure of the measurement being written holds, in the
        #: order its result objects are written (None outside a measurement).
        self.held: deque[ResultTable] | None = None
        #: Prefix -> the namespaces the model's ``extra`` elements give it in their source.
        self.source_prefixes: dict[str, set[str]] = {}
        for node in model.nodes():
            for extra in node.extra:
                for prefix, uri in _prefixes(extra):
                    self.source_prefixes.setdefault(prefix, set()).add(uri)

    # --- ids ------------------------------------------------------------------------

    def _assign_ids(self) -> str:
        """Take every id the model gives, then make up the missing required ones."""
        nodes = list(self.model.nodes())
        for node in nodes:
            where = _where(node)
            if node.extra and not isinstance(node, Component):
                self._check_feature_extra(node, where)
            for extra in node.extra:
                self._claim_extra(extra, _scope(extra), where)
            if node.gml_id is not None:
                if self.layout.element(node.element).id is None:
                    raise ValueError(f"{where}: {node.element} takes no gml:id")
                self.ids.claim(node.gml_id, where)
        for feature in self.model.features:
            self._claim_lrs(feature)
        for sample in self.model.samples:
            given = self._own_link(sample, "sampleProduced", sample.sampling_activity)
            if given is not None:
                self.ids.claim(given, f"{_where(sample)} sampleProduced link")
                self.produced_id[sample.key] = given
        root_id = self.ids.new("Diggs")
        for node in nodes:
            made = None
            if node.gml_id is None and self.layout.element(node.element).id == "required":
                made = self.ids.new(node.element)
            self.node_id[node.key] = node.gml_id or made
        self._make_helper_ids()
        for feature in self.model.features:
            if feature.lrs is not None:
                self.lrs_unit[feature.lrs] = self._lrs_unit(feature)
        return root_id

    def _lrs_unit(self, feature: Feature) -> str | None:
        """The unit of the system written for ``feature.lrs``, as reading derives it."""
        registry = self._registry_method(feature)
        if registry is not None:
            return _lrm_units(registry.href)
        ref = self.model.crs.get(feature.lrs or "")
        return None if ref is None else ref.unit

    def _make_helper_ids(self) -> None:
        """Ids of the centerlines and ``SampleProduced`` elements no link has named."""
        for feature in self.model.features:
            if feature.centerline is not None and feature.key not in self.line_id:
                self.line_id[feature.key] = self.ids.new(f"{self._base(feature)}.centerLine")
        for sample in self.model.samples:
            activity = self.model.get(sample.sampling_activity or "")
            if not isinstance(activity, SamplingActivity):
                raise ValueError(
                    f"{_where(sample)}: DIGGS {self.layout.diggs_version} requires a sample"
                    " to name its sampling activity"
                )
            if sample.key not in self.produced_id:
                made_id = self.ids.new(f"{self._base(activity)}.sampleProduced")
                self.produced_id[sample.key] = made_id
            self.produced.setdefault(activity.key, []).append(self.produced_id[sample.key])

    def _own_link(self, node: Node, relation: str, target: str | None) -> str | None:
        """The id a ``relation`` link of ``node`` names inside ``target``, when it has one.

        Such a link points at an element the writer makes inside the target node (a
        feature's centerline, a sampling activity's ``SampleProduced``), so its ``href``
        gives that element's id rather than the target's own.
        """
        found = [link for link in self.links.get(node.key, ()) if link.relation == relation]
        if not found:
            return None
        link = found[0]
        if len(found) > 1 or link.target is None or link.target != target:
            raise ValueError(
                f"{_where(node)}: its {relation!r} link must be one link to {target!r}"
            )
        if not link.href.startswith("#"):
            raise ValueError(f"{_where(node)}: its {relation!r} link must have a '#id' href")
        return link.href[1:]

    def _claim_lrs(self, feature: Feature) -> None:
        if feature.lrs is None:
            return
        where = _where(feature)
        if not feature.lrs.startswith("#"):
            raise ValueError(f"{where}: lrs {feature.lrs!r:.80} must be '#' and an id")
        if feature.centerline is None:
            raise ValueError(f"{where}: a linear referencing system (lrs) needs a centerline")
        self.ids.claim(feature.lrs[1:], f"{where} lrs")
        given = self._own_link(feature, "linearElement", feature.key)
        if given is not None:
            self.ids.claim(given, f"{where} linearElement link")
            self.line_id[feature.key] = given

    def _check_feature_extra(self, node: Node, where: str) -> None:
        """Refuse a node's ``extra``, but for what a feature keeps there and nowhere else.

        The reader has no typed field for a planar feature's ``featureExtent``, a
        station's ``whenOccupied``, a feature's ``locality``, or the ``uncertainty`` of
        its reference point, and the writer derives none of them, so each is written as
        given, once.
        """
        names = [extra.qname.rpartition(":")[2] for extra in node.extra]
        if (
            not isinstance(node, Feature)
            or any(name not in _FEATURE_EXTRA for name in names)
            or len(set(names)) != len(names)
        ):
            raise ValueError(
                f"{where}: `extra` is not empty; this writer writes a component's `extra`,"
                f" and of a feature's only one {' and one '.join(_FEATURE_EXTRA)}"
            )

    def _claim_extra(self, extra: ExtraNode, scope: dict[str, str], where: str) -> None:
        """Take the ``gml:id`` values a component's ``extra`` elements give (any prefix)."""
        for name, given in extra.attrs.items():
            if self._attr_tag(name, extra, scope, where) == self.gml_id:
                self.ids.claim(given, f"{where} extra {extra.qname!r:.80}")
        for child in extra.children:
            self._claim_extra(child, scope, where)

    def _attr_tag(self, name: str, extra: ExtraNode, scope: dict[str, str], where: str) -> str:
        """An ``extra`` attribute name in Clark notation, by namespace, not by prefix.

        Reading keeps the prefix the source used (``geom:id`` where a document binds
        ``geom`` to GML), or Clark notation when the namespace had no prefix. A prefix is
        resolved by the element that carries it, then by the ``extra`` tree it is in, then
        by the other ``extra`` elements of the model, then as the writer's own prefixes.
        """
        if name.startswith("{") or ":" not in name:
            return name
        prefix, _, local = name.partition(":")
        own_prefix, _, _ = extra.qname.rpartition(":")
        uri = extra.ns if own_prefix == prefix else scope.get(prefix)
        if uri is None:
            found = self.source_prefixes.get(prefix, set())
            uri = next(iter(found)) if len(found) == 1 else None
        if uri is None:
            uri = self.layout.namespaces.get(prefix)
        if uri is None:
            raise ValueError(
                f"{where}: extra {extra.qname!r:.80} has an attribute {name!r:.80} whose prefix"
                " names no namespace the model gives"
            )
        return f"{{{uri}}}{local}"

    def _made(self, lay: ElementLayout, base: str) -> str | None:
        return self.ids.new(base) if lay.id == "required" else None

    # --- building blocks ------------------------------------------------------------

    def _child(self, lay: ElementLayout, local: str, where: str) -> str:
        tag = lay.by_local.get(local)
        if tag is None:
            raise ValueError(
                f"{where}: DIGGS {self.layout.diggs_version} {lay.name} has no child"
                f" element {local!r}"
            )
        return tag

    def _fill(
        self, obj: etree._Element, lay: ElementLayout, parts: Sequence[Part], where: str
    ) -> None:
        """Append ``parts`` to ``obj`` in the layout's order (stable within one child).

        Raises:
            ValueError: ``parts`` lack a child the schema requires: written, the
                document would not be valid.
        """
        groups: dict[str, list[Fill]] = {}
        for tag, fill in parts:
            groups.setdefault(tag, []).append(fill)
        self._check_required(lay, groups.keys(), where)
        for tag in lay.children:
            if not groups:
                break
            for fill in groups.pop(tag, ()):
                fill(etree.SubElement(obj, tag))
        if groups:  # only when a part was not made with _child
            raise ValueError(f"{where}: {lay.name} has no child element {next(iter(groups))}")

    def _check_required(self, lay: ElementLayout, present: Collection[str], where: str) -> None:
        """Refuse what lacks a child the schema requires (``required`` and ``when``)."""
        rules: list[tuple[tuple[str, ...], tuple[tuple[str, ...], ...]]] = [((), lay.required)]
        rules += [(shows, needs) for shows, needs in lay.when if any(t in present for t in shows)]
        for shows, needs in rules:
            for need in needs:
                if any(tag in present for tag in need):
                    continue
                wanted = " or ".join(_written(tag) for tag in need)
                with_ = (
                    f" with {' or '.join(_written(t) for t in shows if t in present)}"
                    if shows
                    else ""
                )
                raise ValueError(
                    f"{where}: DIGGS {self.layout.diggs_version} requires {lay.name}{with_} to"
                    f" have {wanted}, which the model does not give"
                )

    def _object(
        self,
        name: str,
        base: str,
        parts: Sequence[Part],
        where: str,
        parent: etree._Element,
    ) -> etree._Element:
        """Append object ``name`` to ``parent``, with a made-up id when it needs one."""
        lay = self.layout.element(name)
        obj = etree.SubElement(parent, lay.tag)
        made = self._made(lay, base)
        if made is not None:
            obj.set(self.gml_id, made)
        self._fill(obj, lay, parts, where)
        return obj

    def _coordinates(self, position: Position, where: str) -> list[str]:
        if position.dim != len(position.coordinates) or position.dim < 1:
            raise ValueError(f"{where}: a position's dim must be its number of coordinates")
        tokens = coordinate_text(position)
        if tokens is None:
            return [_number(value, where) for value in position.coordinates]
        if len(tokens) != position.dim:
            raise ValueError(f"{where}: a position's coordinate text must match its dimension")
        written = [_token(token, where) for token in tokens]
        for token, value in zip(written, position.coordinates, strict=True):
            _number(value, where)
            if float(token) != value:
                raise ValueError(
                    f"{where}: coordinate text {token!r:.80} is not the number {value!r:.80}"
                )
        return written

    def _geometry(
        self,
        element: str,
        tokens: Sequence[str],
        prop: etree._Element,
        *,
        srs: str | None,
        dim: int,
        gml_id: str,
        where: str,
        uom_labels: Sequence[str] = (),
    ) -> etree._Element:
        """``<prop><element gml:id srsName srsDimension><gml:pos or gml:posList>``.

        The CRS and dimension go on the geometry object, which is DIGGS best practice
        (the reader finds them on the object or on the coordinate element), and so do
        ``uomLabels`` when the units of a result location must be stated.
        """
        lay = self.layout.element(element)
        obj = etree.SubElement(prop, lay.tag)
        obj.set(self.gml_id, gml_id)
        if srs is not None:
            obj.set("srsName", srs)
        obj.set("srsDimension", str(dim))
        if uom_labels:
            obj.set("uomLabels", " ".join(uom_labels))
        child = "pos" if element == "PointLocation" else "posList"
        text = _bounded(" ".join(tokens), len(tokens), where)
        etree.SubElement(obj, self._child(lay, child, where)).text = text
        return obj

    def _point(
        self,
        position: Position,
        base: str,
        where: str,
        prop: etree._Element,
        uncertainty: ExtraNode | None = None,
    ) -> None:
        obj = self._geometry(
            "PointLocation",
            self._coordinates(position, where),
            prop,
            srs=position.crs,
            dim=position.dim,
            gml_id=self.ids.new(base),
            where=where,
        )
        if uncertainty is not None:
            local = uncertainty.qname.rpartition(":")[2]
            tag = self._child(self.layout.element("PointLocation"), local, where)
            fill = self._extra_part(
                self.layout.element("PointLocation"), uncertainty, f"{base}.uncertainty", where
            )
            fill[1](etree.SubElement(obj, tag))

    def _interval(
        self,
        interval: Interval,
        base: str,
        where: str,
        prop: etree._Element,
        *,
        result: bool = False,
    ) -> None:
        """A depth interval as a one-dimensional ``LinearExtent`` of its top and base.

        Its ends are bare numbers: reading back gives them the unit of their system.
        Only a result location (``result``) may state another unit, as ``uomLabels``.
        """
        if interval.top is None or interval.base is None:
            raise ValueError(f"{where}: an interval needs both a top and a base")
        if interval.top.uom != interval.base.uom:
            raise ValueError(f"{where}: an interval has its top and base in different units")
        tokens = [_token(interval.top.text, where), _token(interval.base.text, where)]
        implied = self.lrs_unit.get(interval.lrs or "")
        unit = interval.top.uom
        if not result and unit != implied:
            raise ValueError(
                f"{where}: an interval in {unit!r:.40} along {interval.lrs!r:.80}, but"
                f" reading back gives {implied!r:.40}"
            )
        self._geometry(
            "LinearExtent",
            tokens,
            prop,
            srs=interval.lrs,
            dim=1,
            gml_id=self.ids.new(base),
            where=where,
            uom_labels=_uom_labels([unit], implied, where),
        )

    def _sampled(self, interval: Interval, base: str, where: str, prop: etree._Element) -> None:
        """Where a sample was taken: an interval, or, with a top and no base, one depth.

        The one depth is a one-dimensional ``PointLocation`` along the same system; it
        is a bare number, as an interval's ends are.
        """
        top = interval.top
        if top is None or interval.base is not None:
            self._interval(interval, base, where, prop)
            return
        implied = self.lrs_unit.get(interval.lrs or "")
        if top.uom != implied:
            raise ValueError(
                f"{where}: a depth in {top.uom!r:.40} along {interval.lrs!r:.80}, but"
                f" reading back gives {implied!r:.40}"
            )
        self._geometry(
            "PointLocation",
            [_token(top.text, where)],
            prop,
            srs=interval.lrs,
            dim=1,
            gml_id=self.ids.new(base),
            where=where,
        )

    def _time(self, span: TimeSpan, base: str, where: str, prop: etree._Element) -> None:
        """``<prop><TimeInterval><start/><end/>``.

        DIGGS requires ``start``; when only the end is known it is written empty, as the
        official examples do, and reads back as no start.
        """
        if span.start is None and span.end is None:
            raise ValueError(f"{where}: a time needs a start or an end")
        lay = self.layout.element("TimeInterval")

        def start(el: etree._Element) -> None:
            if span.start is not None:
                _set_text(span.start, where, el)

        parts: list[Part] = [(self._child(lay, "start", where), start)]
        if span.end is not None:
            parts.append((self._child(lay, "end", where), partial(_set_text, span.end, where)))
        self._object("TimeInterval", base, parts, where, prop)

    def _remark(self, text: str, where: str, prop: etree._Element) -> None:
        lay = self.layout.element("Remark")
        part = (self._child(lay, "content", where), partial(_set_text, text, where))
        self._object("Remark", "Remark", [part], where, prop)

    def _link(self, link: Link, where: str, el: etree._Element) -> None:
        if link.target is None:
            href = _checked(link.href, where)
            if href.startswith("#"):
                # Reading back would resolve it to whatever element has that id, and an
                # id the writer makes up could be the one: refused, not retargeted.
                raise ValueError(
                    f"{where}: link {link.relation!r} has href {href!r:.80}, a '#id' that"
                    " resolves to no node of the model"
                )
            el.set(self.href, href)
            return
        target = self.model.get(link.target)
        written = self.node_id.get(link.target)
        if target is None or written is None:
            raise ValueError(f"{where}: the target of link {link.relation!r} has no gml:id")
        if target.gml_id is not None and link.href != f"#{target.gml_id}":
            raise ValueError(
                f"{where}: link {link.relation!r} has href {link.href!r:.80}, not the"
                f" gml:id of its target {link.target!r:.80}"
            )
        el.set(self.href, f"#{written}")

    # --- nodes ----------------------------------------------------------------------

    def _header(self, node: Node, lay: ElementLayout, where: str) -> list[Part]:
        """The parts every node has: description, names, remarks, params and links."""
        parts: list[Part] = []
        if node.description is not None and not isinstance(node, LithologyLayer):
            tag = self._child(lay, "description", where)
            parts.append((tag, partial(_set_text, node.description, where)))
        names = node.names or (() if node.name is None else (node.name,))
        if (node.name is None) != (not names) or (names and node.name != names[0]):
            raise ValueError(f"{where}: name must be the first of names")
        parts.extend(
            (self._child(lay, "name", where), partial(_set_text, name, where)) for name in names
        )
        parts.extend(
            (self._child(lay, "remark", where), partial(self._remark, remark, where))
            for remark in node.remarks
        )
        parts.extend(self._param(lay, name, value, where) for name, value in node.params.items())
        self._check_refs(node, where)
        for link in self.links.get(node.key, ()):
            if (
                isinstance(node, Feature) and node.lrs and link.relation in ("linearElement", "lrm")
            ) or (isinstance(node, Sample) and link.relation == "sampleProduced"):
                continue  # written with the element it names (see _own_link, _lrs)
            holder = lay.by_local.get(f"{link.relation}Ref") or lay.by_local.get(link.relation)
            if holder is None:
                raise ValueError(
                    f"{where}: {lay.name} has no child element for link {link.relation!r}"
                )
            parts.append((holder, partial(self._link, link, where)))
        return parts

    def _param(self, lay: ElementLayout, name: str, value: Param, where: str) -> Part:
        at = f"{where} params[{name!r:.80}]"
        return self._child(lay, name, at), partial(_set_param, value, at)

    def _check_refs(self, node: Node, where: str) -> None:
        """Typed references must be what reading derives from the links (which are written).

        A scalar reference is the target of the node's first link of its relation that
        resolves; ``samples`` is the targets of its ``sample`` links, in order, once each.
        """
        targets: dict[str, list[str]] = {}
        for link in self.links.get(node.key, ()):
            if link.target is not None:
                targets.setdefault(link.relation, []).append(link.target)
        for name, relation in _TYPED_REFS:
            if not hasattr(node, name):
                continue
            value = getattr(node, name)
            first = next(iter(targets.get(relation, ())), None)
            if value == first or (isinstance(node, Sample) and name == "feature" and first is None):
                continue  # a sample's feature is then copied from its activity (see _sample)
            raise ValueError(
                f"{where}: {name} {value!r:.80} is not the first {relation!r} link's target"
                f" ({first!r:.80}), which reading back gives"
            )
        if hasattr(node, "samples"):
            linked = tuple(dict.fromkeys(targets.get("sample", ())))
            if tuple(node.samples) != linked:
                raise ValueError(
                    f"{where}: samples {node.samples!r:.80} are not the targets of its 'sample'"
                    f" links in order and once each ({linked!r:.80}), which reading back gives"
                )

    def _node(
        self, node: Node, parts: list[Part], where: str, prop: etree._Element
    ) -> etree._Element:
        """Append ``node``'s object element to ``prop`` and fill it with ``parts``."""
        lay = self.layout.element(node.element)
        obj = etree.SubElement(prop, lay.tag)
        written = self.node_id[node.key]
        if written is not None:
            obj.set(self.gml_id, written)
        self._fill(obj, lay, parts, where)
        return obj

    def _component_part(self, lay: ElementLayout, component: Component, where: str) -> Part:
        return self._child(lay, component.role, where), partial(self._component, component)

    def _component(self, component: Component, prop: etree._Element) -> None:
        lay = self.layout.element(component.element)
        where = _where(component)
        base = self.node_id[component.key] or f"{component.element}"
        parts = self._header(component, lay, where)
        both = component.interval is not None and component.location is not None
        if both and lay.interval == lay.location:
            raise ValueError(
                f"{where}: {lay.name} holds its interval and its location in the same child"
                " element; give one of them"
            )
        for value, tag, fill in (
            (component.interval, lay.interval, self._interval),
            (component.location, lay.location, self._point),
            (component.time, lay.time, self._time),
        ):
            if value is None:
                continue
            if tag is None:
                raise ValueError(
                    f"{where}: {lay.name} has no child element for its"
                    f" {type(value).__name__.lower()}"
                )
            suffix = tag.rpartition("}")[2]
            parts.append((tag, partial(fill, value, f"{base}.{suffix}", where)))  # type: ignore[arg-type]
        if _holds_results(lay):
            parts.extend(self._coverage_parts(lay, self._held(component, where), base, where))
        parts.extend(self._component_part(lay, child, where) for child in component.components)
        parts.extend(self._extra_part(lay, extra, base, where) for extra in component.extra)
        self._node(component, parts, where, prop)

    def _held(self, component: Component, where: str) -> ResultTable:
        """The result table a result object in a measurement's procedure holds: the next."""
        if not self.held:
            raise ValueError(
                f"{where}: a {component.element} holds a result table, and the measurement"
                " has none left for it (its result tables after the first are held, in order,"
                " by the result objects of its procedure)"
            )
        return self.held.popleft()

    def _extra_part(self, lay: ElementLayout, extra: ExtraNode, base: str, where: str) -> Part:
        """An ``extra`` element of a component, written as given (it must be a child of it)."""
        local = extra.qname.rpartition(":")[2]
        tag = self._child(lay, local, where)
        if etree.QName(tag).namespace != extra.ns:
            raise ValueError(f"{where}: extra {extra.qname!r:.80} is not in the namespace of {tag}")
        return tag, partial(self._extra, extra, _scope(extra), f"{base}.{local}", where)

    def _extra(
        self, extra: ExtraNode, scope: dict[str, str], base: str, where: str, el: etree._Element
    ) -> None:
        """Fill ``el`` from ``extra``: its attributes, text and child elements, as given.

        An object element the layout says takes a required ``gml:id`` gets a new one when
        ``extra`` gives none.
        """
        for name, value in extra.attrs.items():
            el.set(self._attr_tag(name, extra, scope, where), value)
        local = extra.qname.rpartition(":")[2]
        found = self.layout.elements.get(local)
        if el.get(self.gml_id) is None and found is not None and found.id == "required":
            el.set(self.gml_id, self.ids.new(base))
        if extra.text is not None:
            el.text = _checked(extra.text, where)
        for child in extra.children:
            name = child.qname.rpartition(":")[2]
            tag = name if child.ns is None else f"{{{child.ns}}}{name}"
            self._extra(child, scope, f"{base}.{name}", where, etree.SubElement(el, tag))

    def _document(self, node: DocumentInfo, prop: etree._Element) -> None:
        """The document information; no creation date is written as an unknown one.

        DIGGS requires ``creationDate``. With none in the model it is written as
        ``<creationDate indeterminatePosition="unknown"/>``, which reading back gives as
        no date again.
        """
        lay, where = self.layout.element(node.element), _where(node)
        parts = self._header(node, lay, where)
        tag = self._child(lay, "creationDate", where)
        if node.creation_date is None:
            parts.append((tag, _unknown_time))
        else:
            parts.append((tag, partial(_set_text, node.creation_date, where)))
        self._node(node, parts, where, prop)

    def _project(self, node: Project, prop: etree._Element) -> None:
        lay, where = self.layout.element(node.element), _where(node)
        if node.client is not None:
            raise ValueError(f"{where}: client has no DIGGS element the reader fills it from")
        parts = self._header(node, lay, where)
        if node.locality is not None:
            tag = self._child(lay, "locality", where)
            parts.append((tag, partial(self._locality, node.locality, self._base(node), where)))
        self._node(node, parts, where, prop)

    def _locality(self, text: str, base: str, where: str, prop: etree._Element) -> None:
        lay = self.layout.element("Locality")
        part = (self._child(lay, "description", where), partial(_set_text, text, where))
        self._object("Locality", f"{base}.locality", [part], where, prop)

    def _base(self, node: Node) -> str:
        """The stem of the ids made up for ``node``'s own sub-objects."""
        return self.node_id[node.key] or node.element

    def _feature(self, node: Feature, prop: etree._Element) -> None:
        lay, where, base = self.layout.element(node.element), _where(node), self._base(node)
        linked = any(link.relation == "referencePoint" for link in self.links.get(node.key, ()))
        if (node.location is None) != linked:
            raise ValueError(
                f"{where}: DIGGS {self.layout.diggs_version} requires a location, its one"
                " referencePoint: give a location or a 'referencePoint' link, not both"
            )
        parts = self._header(node, lay, where)
        uncertainty = next(
            (extra for extra in node.extra if extra.qname.rpartition(":")[2] == "uncertainty"),
            None,
        )
        if uncertainty is not None and node.location is None:
            raise ValueError(f"{where}: an uncertainty needs a location to describe")
        if node.location is not None:
            tag = self._child(lay, "referencePoint", where)
            fill = partial(
                self._point,
                node.location,
                f"{base}.referencePoint",
                where,
                uncertainty=uncertainty,
            )
            parts.append((tag, fill))
        if node.centerline is not None:
            line_id = self.line_id[node.key]
            tag = self._child(lay, "centerLine", where)
            parts.append((tag, partial(self._centerline, node.centerline, line_id, where)))
            if node.lrs is not None:
                tag = self._child(lay, "linearReferencing", where)
                parts.append((tag, partial(self._lrs, node, line_id, where)))
        if node.when_constructed is not None:
            tag = self._child(lay, "whenConstructed", where)
            fill = partial(self._time, node.when_constructed, f"{base}.whenConstructed", where)
            parts.append((tag, fill))
        if node.total_depth is not None:
            tag = self._child(lay, "totalMeasuredDepth", where)
            parts.append((tag, partial(_set_quantity, node.total_depth, where)))
        for component in (*node.construction, *node.water_strikes):
            parts.append(self._component_part(lay, component, where))
        parts.extend(
            self._extra_part(lay, extra, base, where)
            for extra in node.extra
            if extra.qname.rpartition(":")[2] != "uncertainty"
        )
        self._node(node, parts, where, prop)

    def _centerline(
        self, positions: Sequence[Position], line_id: str, where: str, prop: etree._Element
    ) -> None:
        if not positions:
            raise ValueError(f"{where}: a centerline needs at least one position")
        first = positions[0]
        tokens: list[str] = []
        for position in positions:
            if position.crs != first.crs or position.dim != first.dim:
                raise ValueError(f"{where}: a centerline's positions must share one crs and dim")
            tokens.extend(self._coordinates(position, where))
        self._geometry(
            "LinearExtent", tokens, prop, srs=first.crs, dim=first.dim, gml_id=line_id, where=where
        )

    def _lrs(self, node: Feature, line_id: str, where: str, prop: etree._Element) -> None:
        """The feature's linear referencing system: measured along its centerline.

        Its method is the one an external ``lrm`` link of the feature names (the DIGGS
        registry, as the official examples do); without such a link the method is written
        in place, with the unit the model's CRS table gives for ``lrs`` (which is where
        the reader puts it).
        """
        assert node.lrs is not None  # noqa: S101 - the caller checked
        system = self.layout.element("LinearSpatialReferenceSystem")
        lrs_id = node.lrs[1:]
        registry = self._registry_method(node)

        def identifier(el: etree._Element) -> None:
            el.text = lrs_id
            el.set("codeSpace", _ID_CODE_SPACE)

        parts: list[Part] = [
            (self.layout.tag("gml:identifier"), identifier),
            (self.layout.tag("glr:linearElement"), partial(self._set_href, line_id)),
        ]
        if registry is not None:
            parts.append((self.layout.tag("lrm"), partial(self._link, registry, where)))
        else:
            parts.append((self.layout.tag("lrm"), partial(self._method_in_place, node, where)))
        obj = etree.SubElement(prop, system.tag)
        obj.set(self.gml_id, lrs_id)
        self._fill(obj, system, parts, where)

    def _registry_method(self, node: Feature) -> Link | None:
        """The feature's link to a linear referencing method defined outside the file."""
        if node.lrs is None:
            return None
        found = [link for link in self.links.get(node.key, ()) if link.relation == "lrm"]
        if len(found) > 1 or any(link.target is not None for link in found):
            raise ValueError(f"{_where(node)}: its 'lrm' link must be one external link")
        return found[0] if found else None

    def _method_in_place(self, node: Feature, where: str, prop: etree._Element) -> None:
        ref = self.model.crs.get(node.lrs or "")
        if ref is None or ref.unit is None:
            raise ValueError(f"{where}: model.crs[{node.lrs!r}] must give the unit of its lrs")
        name = ref.name if ref.name in _LRM_NAMES.values() else _LRM_NAMES.get(ref.unit)
        if name is None:
            raise ValueError(
                f"{where}: DIGGS {self.layout.diggs_version} names no linear referencing"
                f" method for unit {ref.unit!r:.40} (it has {', '.join(_LRM_NAMES)})"
            )
        method_id = f"{(node.lrs or '#')[1:]}.lrm"

        def identifier(el: etree._Element) -> None:
            el.text = method_id
            el.set("codeSpace", _ID_CODE_SPACE)

        parts: list[Part] = [
            (self.layout.tag("gml:identifier"), identifier),
            (self.layout.tag("name"), partial(_set_text, name, where)),
            (self.layout.tag("type"), partial(_set_text, _LRM_TYPE, where)),
            (self.layout.tag("units"), partial(_set_text, ref.unit, where)),
        ]
        self._object("LinearReferencingMethod", method_id, parts, where, prop)

    def _activity(self, node: SamplingActivity, prop: etree._Element) -> None:
        lay, where, base = self.layout.element(node.element), _where(node), self._base(node)
        parts = self._header(node, lay, where)
        if node.interval is not None:
            tag = self._child(lay, "samplingLocation", where)
            fill = partial(self._sampled, node.interval, f"{base}.samplingLocation", where)
            parts.append((tag, fill))
        if node.method is not None:
            tag = self._child(lay, "samplingMethod", where)
            parts.append((tag, partial(self._method, node.method, f"{base}.samplingMethod", where)))
        if node.recovery is not None:
            tag = self._child(lay, "totalSampleRecoveryLength", where)
            parts.append((tag, partial(_set_quantity, node.recovery, where)))
        if node.date is not None:
            tag = self._child(lay, "samplingDate", where)
            parts.append((tag, partial(self._time, node.date, f"{base}.samplingDate", where)))
        for produced in self.produced.get(node.key, ()):
            tag = self._child(lay, "sampleProduced", where)
            parts.append((tag, partial(self._produced, node, produced, where)))
        self._node(node, parts, where, prop)

    def _produced(
        self, activity: SamplingActivity, produced: str, where: str, prop: etree._Element
    ) -> None:
        """``<sampleProduced><SampleProduced gml:id>``: what a sample's reference names.

        DIGGS wants it to say where or when the sample was taken: the activity's interval,
        or failing that its date.
        """
        lay = self.layout.element("SampleProduced")
        obj = etree.SubElement(prop, lay.tag)
        obj.set(self.gml_id, produced)
        if activity.interval is not None:
            fill = partial(self._sampled, activity.interval, f"{produced}.location", where)
            part = (self._child(lay, "location", where), fill)
        elif activity.date is not None:
            fill = partial(self._time, activity.date, f"{produced}.sampleTime", where)
            part = (self._child(lay, "sampleTime", where), fill)
        else:
            raise ValueError(
                f"{where}: a sampling activity that produces a sample needs an interval or a date"
            )
        self._fill(obj, lay, [part], where)

    def _set_href(self, gml_id: str, el: etree._Element) -> None:
        el.set(self.href, f"#{gml_id}")

    def _method(self, code: Code, base: str, where: str, prop: etree._Element) -> None:
        """A method as a ``Specification`` named by the code (what the reader reads)."""
        lay = self.layout.element("Specification")
        part = (self._child(lay, "name", where), partial(_set_code, code, where))
        self._object("Specification", base, [part], where, prop)

    def _sample(self, node: Sample, prop: etree._Element) -> None:
        lay, where = self.layout.element(node.element), _where(node)
        activity = self.model.get(node.sampling_activity or "")
        for name in ("interval", "method", "recovery", "feature"):
            value = getattr(node, name)
            if value is not None and getattr(activity, name, None) != value:
                raise ValueError(
                    f"{where}: DIGGS {self.layout.diggs_version} records a sample's {name} on"
                    " its sampling activity, whose value is different or missing"
                )
        parts = self._header(node, lay, where)
        tag = self._child(lay, "sampleProducedRef", where)
        parts.append((tag, partial(self._set_href, self.produced_id[node.key])))
        if node.type is not None:
            tag = self._child(lay, "classification", where)
            parts.append((tag, partial(_set_code, node.type, where)))
        self._node(node, parts, where, prop)

    def _observation(self, node: Observation, prop: etree._Element) -> None:
        lay, where = self.layout.element(node.element), _where(node)
        if node.system != node.element:
            raise ValueError(f"{where}: system must be the element name")
        parts = self._header(node, lay, where)
        for layer in node.layers:
            tag = self._child(lay, "lithologyObservation", where)
            parts.append((tag, partial(self._layer, layer)))
        self._node(node, parts, where, prop)

    def _layer(self, layer: LithologyLayer, prop: etree._Element) -> None:
        lay, where, base = self.layout.element(layer.element), _where(layer), self._base(layer)
        self._check_layer(layer, where)
        parts = self._header(layer, lay, where)
        if layer.interval is not None:
            tag = self._child(lay, "location", where)
            parts.append((tag, partial(self._interval, layer.interval, f"{base}.location", where)))
        if layer.geologic_unit is not None:
            tag = self._child(lay, "unitName", where)
            parts.append((tag, partial(_set_text, layer.geologic_unit, where)))
        parts.extend(self._component_part(lay, c, where) for c in layer.components)
        obj = self._node(layer, parts, where, prop)
        if layer.colour != _layer_colour(obj):
            raise ValueError(
                f"{where}: colour is not the one reading back gives: the first colorCode in"
                " its primary lithology, else the first colorName"
            )

    def _check_layer(self, layer: LithologyLayer, where: str) -> None:
        """A layer's shortcuts must be what the reader derives from its primary lithology."""
        primary = next((c for c in layer.components if c.role == "primaryLithology"), None)
        params = {} if primary is None else primary.params
        described = params.get("lithDescription")
        if layer.description is not None and layer.description != described:
            raise ValueError(f"{where}: description is not its primary lithology's lithDescription")
        codes = tuple(
            value if isinstance(value, Code) else Code(value=value)
            for name in _CLASSIFICATION
            if isinstance(value := params.get(name), Code | str)
        )
        if layer.classification != codes:
            raise ValueError(
                f"{where}: classification is not its primary lithology's classification codes"
            )

    def _measurement(self, node: Measurement, prop: etree._Element) -> None:
        """A measurement: its first result table in its outcome, the others in its procedure.

        DIGGS 3.0.0 gives a measurement one outcome. Its other result tables are held, in
        order, by the result objects of its procedure (a ``TemporalResult`` in a
        ``dissipationTimeSeries``, say), as the official examples have them.
        """
        lay, where, base = self.layout.element(node.element), _where(node), self._base(node)
        parts = self._header(node, lay, where)
        if node.result_time is not None:
            tag = self._child(lay, "resultTime", where)
            parts.append((tag, partial(self._time, node.result_time, f"{base}.resultTime", where)))
        first = self.parts[node.key][0]
        tag = self._child(lay, "outcome", where)
        parts.append((tag, partial(self._coverage, OUTCOME[node.element], first, base, where)))
        if node.procedure is not None:
            tag = self._child(lay, "procedure", where)
            parts.append((tag, partial(self._procedure, node.procedure, base, where)))
        self.held = deque(node.results[1:])
        self._node(node, parts, where, prop)
        left, self.held = self.held, None
        if left:
            raise ValueError(
                f"{where}: {len(node.results)} result tables, and its procedure has a result"
                f" object for {len(node.results) - 1 - len(left)} of the"
                f" {len(node.results) - 1} after the first (DIGGS 3.0.0 gives a measurement"
                " one outcome)"
            )

    def _continuation(self, node: Measurement, number: int, prop: etree._Element) -> None:
        """Part ``number`` (from 2) of a measurement's first result table, as a measurement.

        It is the same element, with the same references (project, feature, sample …),
        and only the rows of its part in its outcome: no name, parameter or procedure.
        """
        lay, where = self.layout.element(node.element), f"{_where(node)} part {number}"
        gml_id = self.part_ids[node.key][number - 2]
        parts: list[Part] = []
        for link in self.links.get(node.key, ()):
            holder = lay.by_local.get(f"{link.relation}Ref") or lay.by_local.get(link.relation)
            if holder is None:
                raise ValueError(
                    f"{where}: {lay.name} has no child element for link {link.relation!r}"
                )
            parts.append((holder, partial(self._link, link, where)))
        table = self.parts[node.key][number - 1]
        tag = self._child(lay, "outcome", where)
        parts.append((tag, partial(self._coverage, OUTCOME[node.element], table, gml_id, where)))
        obj = etree.SubElement(prop, lay.tag)
        obj.set(self.gml_id, gml_id)
        self._fill(obj, lay, parts, where)

    def _plan_parts(self) -> None:
        """Split each measurement's first result table, and claim the ids of its parts."""
        for node in self.model.measurements:
            where = _where(node)
            if node.element not in OUTCOME:
                raise ValueError(
                    f"{where}: this writer writes a {', a '.join(OUTCOME)}, not a {node.element}"
                )
            if not node.results:
                raise ValueError(
                    f"{where}: DIGGS {self.layout.diggs_version} requires a measurement to have"
                    " an outcome, so it needs a result table (it may have no rows)"
                )
            parts = self._split(node.results[0], f"{where} results")
            self.parts[node.key] = parts
            base = self._base(node)
            self.part_ids[node.key] = []
            for number in range(2, len(parts) + 1):
                made = f"{base}{PART_SUFFIX}{number}"
                self.ids.claim(made, f"{where} part {number}")
                self.part_ids[node.key].append(made)

    def _procedure(self, procedure: Procedure, base: str, where: str, prop: etree._Element) -> None:
        lay = self.layout.element(procedure.type)
        where = f"{where} procedure {procedure.type}"
        if procedure.extra:
            raise ValueError(f"{where}: `extra` is not empty; this writer does not write it")
        parts = [self._param(lay, name, value, where) for name, value in procedure.params.items()]
        parts.extend(self._component_part(lay, c, where) for c in procedure.components)
        self._object(procedure.type, f"{base}.procedure", parts, where, prop)

    # --- result tables --------------------------------------------------------------

    def _coverage(
        self, name: str, table: ResultTable, base: str, where: str, prop: etree._Element
    ) -> None:
        """``<outcome><TestResult><location/><results><ResultSet>…`` (or another result)."""
        lay = self.layout.element(name)
        parts = self._coverage_parts(lay, table, base, where)
        self._object(name, f"{base}.outcome", parts, where, prop)

    def _coverage_parts(
        self, lay: ElementLayout, table: ResultTable, base: str, where: str
    ) -> list[Part]:
        """The parts of a result object: where (or when) its rows are, then its result set.

        A time index (``time`` or ``elapsed_time``) is written as the ``timeDomain``; any
        other place as the ``location``. A result object with a time domain and a table
        with no rows gets an empty list of times.
        """
        where = f"{where} results"
        _check_table(table, where)
        parts: list[Part] = []
        index = table.domain.index
        timed = [column.name for column in index] in ([name] for name in TIME_INDEX)
        location = None if timed else self._table_location(table, f"{base}.location", where)
        if timed:
            if table.location is not None or table.extent is not None:
                raise ValueError(f"{where}: give a time index or a place, not both")
            tag = self._time_domain_tag(lay, where)
            parts.append((tag, partial(self._time_domain, index[0], where)))
        elif location is not None:
            if "location" not in lay.by_local:
                raise ValueError(
                    f"{where}: a DIGGS {lay.name} has no location; its rows need a time index"
                    f" ({' or '.join(TIME_INDEX)})"
                )
            parts.append((self._child(lay, "location", where), location))
        elif "timeDomain" in lay.by_local and table.row_count == 0:
            parts.append(
                (self._child(lay, "timeDomain", where), partial(self._time_domain, None, where))
            )
        elif "location" in lay.by_local:
            raise ValueError(
                f"{where}: a DIGGS {lay.name} needs a location: a row index, a location or an"
                " extent"
                + (
                    f", or a time index ({' or '.join(TIME_INDEX)})"
                    if "timeDomain" in lay.by_local
                    else ""
                )
            )
        else:
            raise ValueError(
                f"{where}: a DIGGS {lay.name} needs a time index ({' or '.join(TIME_INDEX)})"
                " on every row"
            )
        parts.append(
            (self._child(lay, "results", where), partial(self._results, table, base, where))
        )
        return parts

    def _time_domain_tag(self, lay: ElementLayout, where: str) -> str:
        if "timeDomain" not in lay.by_local:
            raise ValueError(
                f"{where}: a DIGGS {lay.name} has no time domain, so its rows cannot be"
                f" indexed by {' or '.join(TIME_INDEX)}"
            )
        return self._child(lay, "timeDomain", where)

    def _time_domain(self, index: Column | None, where: str, prop: etree._Element) -> None:
        """The time domain: a ``TimePositionList`` or a ``TimeIntervalList``.

        ``time`` is written as the times as reported, ``elapsed_time`` as the numbers of
        a ``TimeIntervalList`` whose ``unit`` is the column's.

        Reading back gives the same column: ``time`` holds each time as its text,
        ``elapsed_time`` each number with the unit the list names.
        """
        if index is not None and index.name == "elapsed_time":
            unit = TIME_UNITS.get(index.uom or "")
            if unit is None:
                raise ValueError(
                    f"{where}: elapsed_time in {index.uom!r:.40}; DIGGS writes elapsed times"
                    f" in {', '.join(TIME_UNITS)}"
                )
            name, child = "TimeIntervalList", "timeIntervalList"
            tokens = [_number(value, where) for value in index.values]
        else:
            name, child = "TimePositionList", "timePositionList"
            values = () if index is None else index.values
            tokens = []
            for value in values:
                if not isinstance(value, str):
                    raise ValueError(f"{where}: time {value!r:.80} is not text as reported")
                tokens.append(_token(value, f"{where} time"))
        lay = self.layout.element(name)
        obj = etree.SubElement(prop, lay.tag)
        if name == "TimeIntervalList":
            obj.set("unit", unit)
        text = _bounded(" ".join(tokens), len(tokens), where)
        holder = etree.SubElement(obj, self._child(lay, child, where))
        if text:
            holder.text = text

    def _split(self, table: ResultTable, where: str) -> list[ResultTable]:
        """``table`` in consecutive parts whose every text fits in one element.

        Each text of the table (its ``dataValues``, the ``posList`` of a row index, the
        list of its times) grows by row; a part ends before the row that would take one
        of them over :data:`MAX_TEXT_BYTES`. The rows keep their order and every part has
        the table's columns, units and place. Almost every table is one part.

        Raises:
            ValueError: One row alone is longer than the limit, or a part of a table
                placed by top and base would have one row (it would read back as an extent).
        """
        _check_table(table, where)
        texts = list(self._rows(table, where)) if table.row_count else []
        streams = [[len(text.encode("utf-8")) + 1 for text in texts]]
        for column in table.domain.index:
            if column.name == "time":
                sizes = [len(str(value).encode("utf-8")) + 1 for value in column.values]
            else:
                sizes = [len(_number(value, where)) + 1 for value in column.values]
            streams.append(sizes)
        if len(table.domain.index) > 1:  # one posList: all axes of a row together
            streams = [streams[0], [sum(axes) for axes in zip(*streams[1:], strict=True)]]
        bounds = [0]
        totals = [0] * len(streams)
        for row in range(table.row_count):
            sizes = [stream[row] for stream in streams]
            if any(size - 1 > MAX_TEXT_BYTES for size in sizes):
                raise ValueError(
                    f"{where}: row {row + 1} alone makes {max(sizes) - 1:,} bytes of text in one"
                    f" element, over the {MAX_TEXT_BYTES:,} a DIGGS file can hold and still be"
                    " read back"
                )
            if row > bounds[-1] and any(
                total + size - 1 > MAX_TEXT_BYTES for total, size in zip(totals, sizes, strict=True)
            ):
                bounds.append(row)
                totals = [0] * len(streams)
            totals = [total + size for total, size in zip(totals, sizes, strict=True)]
        bounds.append(table.row_count)
        if len(bounds) == 2:  # noqa: PLR2004 - one part: the table as it is
            self.row_texts[id(table)] = texts
            return [table]
        paired = [column.name for column in table.domain.index] == ["top", "base"]
        if paired and bounds[-1] - bounds[-2] == 1:
            bounds[-2] -= 1  # a lone top and base would read back as the table's extent
            if bounds[-2] - bounds[-3] < 2:  # noqa: PLR2004
                raise ValueError(f"{where}: its rows cannot be split in parts of two rows or more")
        parts = []
        for start, end in itertools.pairwise(bounds):
            part = dataclasses.replace(
                table,
                domain=dataclasses.replace(
                    table.domain,
                    index=tuple(_sliced(column, start, end) for column in table.domain.index),
                ),
                columns=tuple(_sliced(column, start, end) for column in table.columns),
                row_count=end - start,
            )
            self.row_texts[id(part)] = texts[start:end]
            parts.append(part)
        return parts

    def _table_location(self, table: ResultTable, base: str, where: str) -> Fill | None:
        """Where the table was measured: one place per row, one point or one interval."""
        index = table.domain.index
        names = [column.name for column in index]
        given = sum(x is not None for x in (index or None, table.location, table.extent))
        if given > 1:
            raise ValueError(f"{where}: give a row index, a location or an extent, not several")
        if table.location is not None:
            return partial(self._point, table.location, base, where)
        if table.extent is not None:
            extent = table.extent
            if extent.lrs != table.domain.crs:
                raise ValueError(f"{where}: domain.crs must be the extent's lrs")
            return partial(self._interval, extent, base, where, result=True)
        if not index:
            return None
        rows = range(table.row_count)
        dim = len(index)
        positions = ["position"] if dim == 1 else [f"position_{i + 1}" for i in range(dim)]
        if names == ["top", "base"]:
            if table.row_count < 2:  # noqa: PLR2004 - one row reads back as an extent
                raise ValueError(f"{where}: a top/base index needs two rows or more; use extent")
            element, dim = "LinearExtent", 1
        elif names == positions:
            if table.row_count < 1:
                raise ValueError(f"{where}: a row index needs at least one row")
            element = "MultiPointLocation"
        else:
            raise ValueError(f"{where}: this writer has no location for a row index of {names}")
        tokens = [_number(column.values[row], where) for row in rows for column in index]
        units = [column.uom for column in index]
        if element == "LinearExtent":  # top and base: one axis, so one label for both
            if units[0] != units[1]:
                raise ValueError(f"{where}: a top/base index has top and base in different units")
            units = units[:1]
        implied = self.lrs_unit.get(table.domain.crs or "")
        return partial(
            self._geometry,
            element,
            tokens,
            srs=table.domain.crs,
            dim=dim,
            gml_id=self.ids.new(base),
            where=where,
            uom_labels=_uom_labels(units, implied, where),
        )

    def _results(self, table: ResultTable, base: str, where: str, prop: etree._Element) -> None:
        result_set = self.layout.element("ResultSet")
        parameters = self.layout.element("PropertyParameters")

        def properties(el: etree._Element) -> None:
            for number, column in enumerate(table.columns, start=1):
                self._property(column, number, base, where, el)

        def holder(el: etree._Element) -> None:
            part = (self._child(parameters, "properties", where), properties)
            self._object("PropertyParameters", f"{base}.parameters", [part], where, el)

        def values(el: etree._Element) -> None:
            el.set("cs", _CS)
            el.set("ts", _TS)
            if table.row_count:
                texts = self.row_texts.pop(id(table), None)
                if texts is None:
                    texts = list(self._rows(table, where))
                el.text = _bounded(_TS.join(texts), table.row_count, where)

        parts = [
            (self._child(result_set, "parameters", where), holder),
            (self._child(result_set, "dataValues", where), values),
        ]
        self._object("ResultSet", f"{base}.results", parts, where, prop)

    def _property(
        self, column: Column, number: int, base: str, where: str, holder: etree._Element
    ) -> None:
        lay = self.layout.element("Property")
        where = f"{where} column {column.name!r:.80}"
        type_data = _TYPE_DATA.get(column.type)
        if type_data is None:
            raise ValueError(f"{where}: unknown column type {column.type!r:.80}")
        if column.type == "number" and column.key in integer_properties():
            type_data = "integer"  # the dictionary check wants the property's own data type
        key, definition = column.key, column.definition
        if key is None or definition is None:
            raise ValueError(
                f"{where}: DIGGS requires a propertyClass with a codeSpace, so a column needs"
                " a key and a definition"
            )
        if "#" in definition and definition.rpartition("#")[2] not in ("", key):
            raise ValueError(f"{where}: key must be the fragment of its definition")

        def property_class(el: etree._Element) -> None:
            el.text = _checked(key, where)
            el.set("codeSpace", definition)

        parts: list[Part] = [
            (self._child(lay, "typeData", where), partial(_set_text, type_data, where)),
            (self._child(lay, "propertyClass", where), property_class),
        ]
        if column.name:  # the reader gives "" to a property without a name
            tag = self._child(lay, "propertyName", where)
            parts.append((tag, partial(_set_text, column.name, where)))
        if column.uom is not None:
            parts.append((self._child(lay, "uom", where), partial(_set_text, column.uom, where)))
        if column.null_value is not None:
            tag = self._child(lay, "nullValue", where)
            parts.append((tag, partial(_set_text, column.null_value, where)))
        obj = self._object("Property", f"{base}.p{number}", parts, where, holder)
        obj.set("index", str(number))

    def _rows(self, table: ResultTable, where: str) -> Iterator[str]:
        """Each row of ``table`` as the text of one tuple."""
        columns = [
            [_cell(value, column, where) for value in column.values] for column in table.columns
        ]
        for row in range(table.row_count):
            text = _CS.join(cells[row] for cells in columns)
            if not text:
                raise ValueError(
                    f"{where}: row {row + 1} of a one-column table is null, which a"
                    " white-space separated list cannot hold"
                )
            yield text

    # --- the document ---------------------------------------------------------------

    def run(self) -> etree._Element:
        model, layout = self.model, self.layout
        if model.associates or model.others:
            raise ValueError(
                "this writer writes no top-level business associates or untyped members"
                " (`associates` and `others` must be empty)"
            )
        if model.document is None:
            raise ValueError("DIGGS requires document information (model.document)")
        root_id = self._assign_ids()
        lay = layout.element("Diggs")
        nsmap: dict[str | None, str] = {
            (None if prefix == "diggs" else prefix): layout.namespaces[prefix]
            for prefix in _ROOT_PREFIXES
        }
        nsmap["xsi"] = _XSI
        root = etree.Element(lay.tag, nsmap=nsmap)
        root.set(f"{{{_XSI}}}schemaLocation", _SCHEMA_LOCATION[layout.diggs_version])
        root.set(self.gml_id, root_id)
        members: list[tuple[str, Fill]] = [
            ("documentInformation", partial(self._document, model.document))
        ]
        members += [("project", partial(self._project, n)) for n in model.projects]
        members += [("samplingFeature", partial(self._feature, n)) for n in model.features]
        members += [
            ("samplingActivity", partial(self._activity, n)) for n in model.sampling_activities
        ]
        members += [("sample", partial(self._sample, n)) for n in model.samples]
        members += [("observation", partial(self._observation, n)) for n in model.observations]
        self._plan_parts()
        for node in model.measurements:
            members.append(("measurement", partial(self._measurement, node)))
            members += [
                ("measurement", partial(self._continuation, node, number))
                for number in range(2, len(self.parts[node.key]) + 1)
            ]
        parts = [(self._child(lay, name, "Diggs"), fill) for name, fill in members]
        self._fill(root, lay, parts, "Diggs")
        return root


def _holds_results(lay: ElementLayout) -> bool:
    """True for a result object: a result set, and where or when its rows are."""
    has = lay.by_local
    return (
        "results" in has and ("timeDomain" in has or "location" in has) and "domainSet" not in has
    )


def _check_table(table: ResultTable, where: str) -> None:
    """Refuse a table with no column, or a column without one value per row."""
    if not table.columns:
        raise ValueError(f"{where}: a result table needs at least one column")
    for column in (*table.domain.index, *table.columns):
        if len(column.values) != table.row_count:
            raise ValueError(
                f"{where}: column {column.name!r:.80} has {len(column.values)} values"
                f" for {table.row_count} rows"
            )
        if column.type not in _TYPE_DATA:
            raise ValueError(
                f"{where} column {column.name!r:.80}: unknown column type {column.type!r:.80}"
            )


def _sliced(column: Column, start: int, end: int) -> Column:
    return dataclasses.replace(column, values=column.values[start:end])


def _uom_labels(units: Sequence[str | None], implied: str | None, where: str) -> list[str]:
    """The ``uomLabels`` that make reading back give each axis its unit, or none.

    Without labels, reading back gives every axis ``implied``: the unit of the linear
    referencing system the place is measured along, or None (no local system states one;
    an EPSG system's units are not looked up). Labels are NCNames, so a unit that is
    not one, or no unit at all, cannot be given another way and is refused.
    """
    if all(unit == implied for unit in units):
        return []
    for unit in units:
        if unit is None or not _NCNAME.fullmatch(unit):
            raise ValueError(
                f"{where}: unit {unit!r:.40} cannot be a uomLabel, and without labels reading"
                f" back gives {implied!r:.40}"
            )
    return [unit for unit in units if unit is not None]


def _layer_colour(layer: etree._Element) -> Code | None:
    """A written layer's colour as reading derives it from its primary lithology."""
    holder = next((el for el in layer if etree.QName(el).localname == "primaryLithology"), None)
    primary = None if holder is None else next(iter(holder), None)
    if primary is None:
        return None
    for name in ("colorCode", "colorName"):
        for el in primary.iter(f"{{*}}{name}"):
            if el.text:
                return Code(value=el.text, code_space=el.get("codeSpace"))
    return None


@cache
def integer_properties() -> frozenset[str]:
    """Keys of the bundled DIGGS property dictionary whose data type is ``integer``.

    A number column of such a property is declared ``integer``, not ``double``: the
    dictionary check of :func:`pydiggs.validate` compares ``typeData`` with the
    dictionary, and the model only says "number".

    Raises:
        ResourceError: The bundled property dictionary is missing or broken.
    """
    try:
        root = _xml.parse(_DEFAULT_DICTIONARY).getroot()
    except (OSError, etree.XMLSyntaxError) as exc:
        raise ResourceError(f"bundled property dictionary is unreadable: {exc}") from exc
    keys = set()
    for definition in root.iter("{*}Definition"):
        data_type = next(definition.iter("{*}dataType"), None)
        key = definition.get(_GML_ID)
        if key and data_type is not None and (data_type.text or "").strip().lower() == "integer":
            keys.add(key)
    return frozenset(keys)


def _cell(value: object, column: Column, where: str) -> str:
    """One cell as ``dataValues`` text; a missing cell is empty."""
    if value is None:
        return ""
    if column.type == "number":
        return _number(value, where)
    if column.type == "boolean":
        if not isinstance(value, bool):
            raise ValueError(f"{where}: {value!r:.80} is not a boolean")
        return "true" if value else "false"
    if not isinstance(value, str) or _CS in value:
        raise ValueError(f"{where}: cell {value!r:.80} is not text without a comma")
    return _token(value, where)


def build_tree(model: Model, layout: Layout) -> etree._Element:
    """The root ``Diggs`` element of ``model``, laid out by ``layout``.

    Raises:
        ValueError: The model holds something this writer cannot write so that reading
            it back returns it (see :func:`pydiggs._writer.write_model`).
    """
    return _Emitter(model, layout).run()
